"""Anthropic Messages API adapter on the official `anthropic` SDK (design.md 5.21).

Ported from TAW's `AnthropicAdapter`, with three fixes: input tokens count the
cached part too; the assistant's raw content blocks (thinking with its signature,
text, tool calls) are kept and sent back unchanged within a task; and the cache
lifetime can be set to one hour. SDK types never leave this module.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from taw.adapters.openai_compatible import (
    CALL_DEADLINE_S,
    ProviderTimeout,
    cut_stream,
    transport_allowed,
)
from taw.adapters.provider_files import ANTHROPIC_FILES_BETA, DocumentUploads, uploads_documents
from taw.domain.messages import Message, ModelRequest, ModelResponse, ToolCall, Usage

DEFAULT_BASE_URL = "https://api.anthropic.com"
CACHE_TTLS = ("5m", "1h")
_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
           "tool_use": "tool_calls", "refusal": "content_filter"}  # fmt: skip
INSTALL_HINT = (
    "TAW_MODEL_PROTOCOL=anthropic-native needs: uv sync --extra anthropic"
    ' (or pip install "taw[anthropic]")'
)


class AnthropicModel:
    def __init__(  # noqa: PLR0913  (keyword-only settings; `client` lets tests stand in)
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = DEFAULT_BASE_URL,
        context_limit_tokens: int = 128_000,
        cache_ttl: str = "5m",
        timeout_s: float = 120.0,
        client: Any = None,
    ) -> None:
        if not transport_allowed(base_url):
            raise ValueError("Remote providers must use HTTPS (plain HTTP only for loopback)")
        if cache_ttl not in CACHE_TTLS:
            raise ValueError(f"TAW_ANTHROPIC_CACHE_TTL must be one of {', '.join(CACHE_TTLS)}")
        self._client = client or _client(base_url, api_key, timeout_s)
        self._uploads = (DocumentUploads(base_url, api_key, timeout_s)
                         if uploads_documents(base_url) else None)  # fmt: skip
        self._model = model
        self.deadline_s = CALL_DEADLINE_S
        self.base_url = base_url
        self._context_limit = context_limit_tokens
        self._cache: dict[str, str] = {"type": "ephemeral"}
        if cache_ttl != "5m":
            self._cache["ttl"] = cache_ttl
        # This protocol reads images and PDFs (TAW marks the same modalities).
        self.images = self.documents = "supported"

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def context_limit_tokens(self) -> int:
        return self._context_limit

    def generate(self, request: ModelRequest) -> ModelResponse:
        """Streamed underneath, only so that the deadline can stop it."""
        return self.generate_stream(request, _ignore)

    def generate_stream(
        self, request: ModelRequest, on_text: Callable[[str], None]
    ) -> ModelResponse:
        """The same call, with answer text handed to `on_text` as it arrives (design.md 5.9).

        The whole call has the OpenAI-compatible adapter's deadline (design.md 9.40): a
        provider that keeps the stream open with keep-alive bytes never trips the read
        timeout, so a timer shuts the socket instead."""
        expired = threading.Event()
        with self._client.messages.stream(**self.arguments(request)) as stream:

            def expire() -> None:
                expired.set()
                cut_stream(stream)

            timer = threading.Timer(self.deadline_s, expire)
            timer.daemon = True
            timer.start()
            try:
                for text in stream.text_stream:
                    on_text(text)
                if expired.is_set():  # the cut may end the stream quietly instead of failing
                    raise ProviderTimeout(self._late())
                return response_of(stream.get_final_message())
            except Exception as error:
                if expired.is_set() and not isinstance(error, ProviderTimeout):
                    raise ProviderTimeout(self._late()) from error
                raise
            finally:
                timer.cancel()

    def _late(self) -> str:
        return f"no complete reply within {self.deadline_s:.0f} s; the call was stopped"

    def arguments(self, request: ModelRequest) -> dict[str, Any]:
        system = "\n\n".join(m.get("content", "") for m in request.messages
                             if m["role"] == "system")  # fmt: skip
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": request.max_output_tokens,
            "messages": to_anthropic([m for m in request.messages if m["role"] != "system"]),
            # Automatic caching: the breakpoint follows the last block, so each call of a
            # task reads everything the previous one wrote.
            "cache_control": self._cache,
        }
        if system:
            kwargs["system"] = system
        if self._uploads and _cite_uploaded(kwargs["messages"], self._uploads):
            kwargs["extra_headers"] = {"anthropic-beta": ANTHROPIC_FILES_BETA}
        if request.tools:
            kwargs["tools"] = [{"name": t.name, "description": t.description,
                                "input_schema": t.parameters} for t in request.tools]  # fmt: skip
        return kwargs


def _cite_uploaded(messages: list[dict[str, Any]], uploads: DocumentUploads) -> bool:
    """Swap inline PDFs for uploaded ones, cited by file id; True when any was swapped."""
    swapped = False
    for message in messages:
        for block in message["content"] if isinstance(message["content"], list) else ():
            source = block.get("source", {})
            if block.get("type") == "document" and source.get("type") == "base64":
                url = f"data:{source['media_type']};base64,{source['data']}"
                file_id = uploads.file_id(block.get("title") or "document.pdf", url)
                block["source"] = {"type": "file", "file_id": file_id}
                swapped = True
    return swapped


def _client(base_url: str, api_key: str, timeout_s: float) -> Any:
    try:
        import anthropic  # noqa: PLC0415  (optional extra; only this protocol needs it)
    except ImportError as error:
        raise ValueError(INSTALL_HINT) from error
    return anthropic.Anthropic(api_key=api_key, base_url=base_url, timeout=timeout_s)


def _ignore(_text: str) -> None:
    return None


def to_anthropic(messages: list[Message]) -> list[dict[str, Any]]:
    """Domain messages as Anthropic turns; tool results of one round share one user turn."""
    turns: list[dict[str, Any]] = []
    for message in messages:
        role = message["role"]
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": message["tool_call_id"],
                     "content": message.get("content", "")}  # fmt: skip
            last = turns[-1] if turns else None
            if last and last["role"] == "user" and _only_results(last["content"]):
                last["content"].append(block)
            else:
                turns.append({"role": "user", "content": [block]})
        elif role == "assistant":
            turns.append({"role": "assistant", "content": _assistant_blocks(message)})
        else:
            turns.append({"role": "user", "content": _user_blocks(message)})
    return turns


def _only_results(content: Any) -> bool:
    return isinstance(content, list) and all(b.get("type") == "tool_result" for b in content)


def _assistant_blocks(message: Message) -> list[dict[str, Any]]:
    kept = message.get("provider_blocks")
    if kept:  # as the model returned them: thinking blocks must come back unchanged
        return [dict(block) for block in kept]
    blocks: list[dict[str, Any]] = []
    if message.get("content"):
        blocks.append({"type": "text", "text": message["content"]})
    blocks += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]}
               for c in message.get("tool_calls", [])]  # fmt: skip
    return blocks or [{"type": "text", "text": "(no answer)"}]


def _user_blocks(message: Message) -> list[dict[str, Any]] | str:
    images = [("image", url, None) for url in message.get("image_urls", [])]
    documents = [("document", url, name) for name, url in message.get("document_files", [])]
    files = [*documents, *images]
    text = message.get("content", "")
    if not files:
        return text
    blocks: list[dict[str, Any]] = []
    for kind, url, name in files:  # documents and images go before the text, as advised
        media, _, data = url.removeprefix("data:").partition(";base64,")
        source = {"type": "base64", "media_type": media, "data": data}
        block: dict[str, Any] = {"type": kind, "source": source}
        if name:
            block["title"] = name
        blocks.append(block)
    return [*blocks, {"type": "text", "text": text}] if text else blocks


def response_of(message: Any) -> ModelResponse:
    blocks = tuple(b.to_dict(mode="json", exclude_none=True) for b in message.content)
    text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
    calls: list[ToolCall] = [
        {"id": str(b["id"]), "name": str(b["name"]), "arguments": _arguments(b.get("input"))}
        for b in blocks if b.get("type") == "tool_use"
    ]  # fmt: skip
    return ModelResponse(
        content=text, tool_calls=tuple(calls), usage=usage_of(message.usage),
        finish_reason=_FINISH.get(str(message.stop_reason), "stop"), provider_blocks=blocks,
    )  # fmt: skip


def _arguments(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {"_value": value}


def usage_of(usage: Any) -> Usage:
    """Anthropic's `input_tokens` excludes cached tokens; the total here includes them."""
    if usage is None:
        return Usage(source="estimate")
    uncached = int(getattr(usage, "input_tokens", 0) or 0)
    read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    written = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    return Usage(input_tokens=uncached + read + written, cached_input_tokens=read,
                 output_tokens=int(getattr(usage, "output_tokens", 0) or 0))  # fmt: skip
