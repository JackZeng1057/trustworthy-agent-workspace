"""OpenAI-compatible Model Adapter (DeepSeek and similar), design.md 4.3 and 13.3.

The official `openai` SDK sends the request; everything it returns is turned
into domain types here, so SDK types never reach the harness.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit

from openai import OpenAI

from taw.adapters.cache_marks import mark_cache, marks_cache
from taw.adapters.provider_files import DocumentUploads, uploads_documents
from taw.adapters.provider_quirks import (
    REASONING,
    calls_in_text,
    output_limit_key,
    reasoning_block,
    reasoning_of,
    thinking_options,
    usage_of,
)
from taw.domain.messages import Message, ModelRequest, ModelResponse, ToolCall

__all__ = ["REASONING", "OpenAICompatibleModel", "from_wire_calls", "to_wire", "usage_of"]

CALL_DEADLINE_S = 600.0  # one whole call; 16,000 output tokens take about 5 minutes


class ProviderTimeout(TimeoutError):
    """The provider held the call open past the deadline without finishing it."""


class OpenAICompatibleModel:
    def __init__(  # noqa: PLR0913  (keyword-only settings of one endpoint)
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        context_limit_tokens: int = 128_000,
        timeout_s: float = 120.0,
        thinking: str = "",
    ) -> None:
        if not transport_allowed(base_url):
            raise ValueError("Remote providers must use HTTPS (plain HTTP only for loopback)")
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s)
        self._uploads = (
            DocumentUploads(base_url, api_key, timeout_s) if uploads_documents(base_url) else None
        )
        self._model = model
        self.deadline_s = CALL_DEADLINE_S
        self.base_url = base_url
        self._context_limit = context_limit_tokens
        self._limit_key = output_limit_key(base_url)  # OpenAI's reasoning models refuse max_tokens
        self._extra = thinking_options(base_url, thinking)  # TAW_THINKING, in this maker's words
        self._marks = marks_cache(base_url, model)  # 百炼's explicit cache (cache_marks)

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def context_limit_tokens(self) -> int:
        return self._context_limit

    def _arguments(self, request: ModelRequest) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": self.wire_messages(request.messages),
            self._limit_key: request.max_output_tokens,
        }
        if self._extra:
            kwargs["extra_body"] = self._extra
        if request.tools:
            kwargs["tools"] = [
                {"type": "function", "function": spec.model_dump()} for spec in request.tools
            ]
        return kwargs

    def wire_messages(self, messages: Sequence[Message]) -> list[dict[str, Any]]:
        """Messages as sent; a PDF goes inline, or by file id where the provider needs that;
        on 百炼 the cache marks go on last (cache_marks)."""
        wired = [to_wire(message) for message in messages]
        if self._uploads:
            for wire in wired:
                if isinstance(wire["content"], list):
                    wire["content"] = [self._by_id(part) for part in wire["content"]]
        return mark_cache(wired) if self._marks else wired

    def _by_id(self, part: dict[str, Any]) -> dict[str, Any]:
        """Each part uploads its own data: two PDFs with one file name are two documents."""
        if part.get("type") != "file" or self._uploads is None:
            return part
        file = part["file"]
        return {
            "type": "file",
            "file_id": self._uploads.file_id(file["filename"], file["file_data"]),
        }

    def generate_stream(
        self, request: ModelRequest, on_text: Callable[[str], None]
    ) -> ModelResponse:
        """The same call, with answer text handed to `on_text` as it arrives (design.md 5.9).

        Usage comes in a final chunk (`include_usage`). The whole call has a deadline
        (design.md 9.40): a queued DeepSeek request sends keep-alive bytes, so the
        read timeout never fires; one waited 78 minutes. A timer shuts the socket,
        which wakes a read that is waiting (closing the stream does not, measured).
        """
        chunks = self._client.chat.completions.create(
            **self._arguments(request), stream=True, stream_options={"include_usage": True}
        )
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            cut_stream(chunks)

        timer = threading.Timer(self.deadline_s, expire)
        timer.daemon = True
        timer.start()
        try:
            response = self._read(chunks, on_text)
        except Exception as error:
            if expired.is_set():
                raise ProviderTimeout(self._late()) from error
            raise
        finally:
            timer.cancel()
        if expired.is_set():  # the close may end the stream quietly instead of failing
            raise ProviderTimeout(self._late())
        return _with_text_calls(response, request)

    def _late(self) -> str:
        return f"no complete reply within {self.deadline_s:.0f} s; the call was stopped"

    def _read(self, chunks: Any, on_text: Callable[[str], None]) -> ModelResponse:
        text: list[str] = []
        thought: list[str] = []
        field = ""
        calls: dict[int, dict[str, str]] = {}
        usage, finish = None, "stop"
        for chunk in chunks:
            usage = getattr(chunk, "usage", None) or usage
            for choice in chunk.choices:
                finish = choice.finish_reason or finish
                if choice.delta.content:
                    text.append(choice.delta.content)
                    on_text(choice.delta.content)
                named, piece = reasoning_of(choice.delta)
                field = field or named
                thought.append(piece)
                _collect_calls(calls, choice.delta.tool_calls)
        return ModelResponse(
            content="".join(text),
            tool_calls=tuple(_finished_calls(calls)),
            usage=usage_of(usage),
            finish_reason=finish,
            provider_blocks=reasoning_block(field, "".join(thought)),
        )

    def generate(self, request: ModelRequest) -> ModelResponse:
        """Streamed underneath, only so that the deadline can stop it."""
        return self.generate_stream(request, _ignore)


def _ignore(_text: str) -> None:
    return None


def _with_text_calls(response: ModelResponse, request: ModelRequest) -> ModelResponse:
    """A tool call written as text becomes the call it means (provider_quirks)."""
    if response.tool_calls or not request.tools:
        return response
    found = calls_in_text(response.content, {spec.name for spec in request.tools})
    if not found:
        return response
    return response.model_copy(
        update={"content": "", "tool_calls": tuple(found), "finish_reason": "tool_calls"}
    )


def cut_stream(chunks: Any) -> None:
    """Shut the stream's socket from another thread, then close the stream (also Anthropic's)."""
    network = getattr(chunks, "response", None)
    stream = network.extensions.get("network_stream") if network is not None else None
    sock = stream.get_extra_info("socket") if stream is not None else None
    with contextlib.suppress(OSError):
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(Exception):  # closing a cut stream may complain; it is ending
        chunks.close()


def to_wire(message: Message) -> dict[str, Any]:
    wire: dict[str, Any] = {"role": message["role"], "content": message.get("content", "")}
    parts: list[dict[str, Any]] = [  # attached images and PDFs, as OpenAI-style content parts
        *({"type": "image_url", "image_url": {"url": u}} for u in message.get("image_urls", [])),
        *(
            {"type": "file", "file": {"filename": name, "file_data": url}}
            for name, url in message.get("document_files", [])
        ),
    ]
    if parts:
        wire["content"] = [{"type": "text", "text": wire["content"]}, *parts]
    if message.get("tool_calls"):
        wire["tool_calls"] = [
            {
                "id": call["id"],
                "type": "function",
                "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
            }
            for call in message["tool_calls"]
        ]
    if message["role"] == "tool":
        wire["tool_call_id"] = message["tool_call_id"]
    for block in message.get("provider_blocks", []):
        if block.get("type") == REASONING:  # back under the field it came in
            wire[block.get("field", REASONING)] = block["text"]
    return wire


def from_wire_calls(calls: Any) -> list[ToolCall]:
    result: list[ToolCall] = []
    for call in calls or []:
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            arguments = {"_unparsed": call.function.arguments}
        if not isinstance(arguments, dict):
            arguments = {"_value": arguments}
        result.append({"id": call.id, "name": call.function.name, "arguments": arguments})
    return result


def _collect_calls(calls: dict[int, dict[str, str]], deltas: Any) -> None:
    """Tool calls arrive in pieces keyed by index: the id and name once, arguments in parts."""
    for delta in deltas or []:
        call = calls.setdefault(delta.index, {"id": "", "name": "", "arguments": ""})
        function = delta.function
        call["id"] = delta.id or call["id"]
        call["name"] = (function.name if function else None) or call["name"]
        call["arguments"] += (function.arguments if function else None) or ""


def _finished_calls(calls: dict[int, dict[str, str]]) -> list[ToolCall]:
    result: list[ToolCall] = []
    for _index, call in sorted(calls.items()):
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except json.JSONDecodeError:
            arguments = {"_unparsed": call["arguments"]}
        if not isinstance(arguments, dict):
            arguments = {"_value": arguments}
        result.append({"id": call["id"], "name": call["name"], "arguments": arguments})
    return result


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def transport_allowed(base_url: str) -> bool:
    """HTTPS anywhere; plain HTTP only to this machine, so the key never crosses a network."""
    parts = urlsplit(base_url)
    if parts.scheme == "https":
        return bool(parts.hostname)
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS
