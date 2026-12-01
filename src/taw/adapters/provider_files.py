"""PDFs a provider takes only by reference: upload once, then cite the file id (design.md 5.20).

DeepSeek refuses an inline PDF on both of its interfaces (OpenAI-compatible: "file must have a
file_id or file_data"; Anthropic-compatible: "upload the document through the Files API"). It
reads one uploaded to its Files API with purpose `text_recognition` and cited by id (measured
2026-11-13, design.md 9.38). Each PDF is uploaded once per process (keyed by its SHA-256) and
the uploads are deleted when the process exits, so the provider keeps nothing afterwards.

`TAW_PDF_UPLOAD`: `on`, `off`, or `auto` (the default: on for providers known to need it).
"""

from __future__ import annotations

import atexit
import base64
import hashlib
import threading
from typing import Any
from urllib.parse import urlsplit

from taw.env import env

PURPOSE = "text_recognition"
NEEDS_UPLOAD = frozenset({"api.deepseek.com"})
ANTHROPIC_FILES_BETA = "files-api-2025-04-14"


def uploads_documents(base_url: str) -> bool:
    setting = env("PDF_UPLOAD", "auto").strip().lower()
    if setting in {"on", "off"}:
        return setting == "on"
    return urlsplit(base_url).hostname in NEEDS_UPLOAD


def files_base_url(base_url: str) -> str:
    """The Files API lives beside the chat API; DeepSeek's Anthropic interface is a sub-path."""
    return base_url.rstrip("/").removesuffix("/anthropic")


def decode(data_url: str) -> tuple[str, bytes]:
    media, _, data = data_url.removeprefix("data:").partition(";base64,")
    return media or "application/pdf", base64.b64decode(data)


class DocumentUploads:
    """Uploads PDFs to an OpenAI-style Files API and remembers their ids for this process."""

    def __init__(self, base_url: str, api_key: str, timeout_s: float = 120.0,
                 client: Any = None) -> None:  # fmt: skip
        if client is None:
            from openai import OpenAI  # noqa: PLC0415

            client = OpenAI(base_url=files_base_url(base_url), api_key=api_key, timeout=timeout_s)
        self._client = client
        self._ids: dict[str, str] = {}
        self._lock = threading.Lock()
        atexit.register(self.close)

    def file_id(self, name: str, data_url: str) -> str:
        media, raw = decode(data_url)
        key = hashlib.sha256(raw).hexdigest()
        with self._lock:  # one upload per document, also when workers share the model
            if key not in self._ids:
                created = self._client.files.create(file=(name, raw, media), purpose=PURPOSE)
                self._ids[key] = str(created.id)
            return self._ids[key]

    @property
    def uploaded(self) -> tuple[str, ...]:
        return tuple(self._ids.values())

    def close(self) -> None:
        """Delete this process's uploads; a failure here must not hide the real outcome."""
        with self._lock:
            ids, self._ids = list(self._ids.values()), {}
        for file_id in ids:
            try:
                self._client.files.delete(file_id)
            except Exception:  # noqa: S112 - best effort at exit
                continue
