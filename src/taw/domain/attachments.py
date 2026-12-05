"""Attachments: files a person hands a task directly, outside any workspace (design.md 5.12).

Ported from TAW's `inspectAttachment`. A file is accepted only when its name,
size and bytes agree: the extension decides the type, images must start with
their format's signature, PDFs with `%PDF-`, and text must be UTF-8 without NUL
bytes. Content is kept by its SHA-256, so a contract names exactly the bytes it
was given. Text reaches the model as untrusted data; images only reach models
that can see, PDFs only models that read documents (design.md 5.20).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from taw.i18n import t

AttachmentKind = Literal["text", "image", "document"]

MAX_ATTACHMENTS = 4
MAX_TEXT_BYTES = 1_048_576
MAX_IMAGE_BYTES = 5 * 1_048_576
MAX_DOCUMENT_BYTES = 10 * 1_048_576
# What the model sees of attached text up front; the rest stays one read_artifact away.
INLINE_CHARS_EACH = 6_000
INLINE_CHARS_TOTAL = 12_000
# A rough per-image token estimate for context accounting (providers count 85-1,500).
IMAGE_TOKENS = 1_000
# PDFs are estimated by page (providers render each page; roughly 1,500-3,000 tokens).
PAGE_TOKENS = 2_000

TEXT_TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".log": "text/plain",
    ".csv": "text/csv",
    ".json": "application/json",
    ".yaml": "text/yaml",
    ".yml": "text/yaml",
    ".toml": "text/plain",
    ".xml": "text/xml",
    ".html": "text/html",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".ts": "text/plain",
    ".sql": "text/plain",
    ".ini": "text/plain",
}
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
DOCUMENT_TYPES = {".pdf": "application/pdf"}
_SIGNATURES = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
}


class AttachmentRefused(Exception):
    """A file that cannot be attached; the message says why, for a person."""


class Attachment(BaseModel):
    """What a contract records of an attached file; the bytes live in the attachment store."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    media_type: str
    kind: AttachmentKind
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)


def inspect(name: str, data: bytes) -> Attachment:
    """Accept `data` as the file `name` or refuse it with a reason."""
    base = PurePath(name.replace("\\", "/")).name.strip()
    if not base or len(base) > 255:
        raise AttachmentRefused(
            t(
                "The file name must not be empty or longer than 255 characters",
                "文件名不能为空，也不能超过 255 个字符",
            )
        )
    suffix = PurePath(base).suffix.lower()
    if suffix in IMAGE_TYPES:
        media, kind, limit = IMAGE_TYPES[suffix], "image", MAX_IMAGE_BYTES
    elif suffix in DOCUMENT_TYPES:
        media, kind, limit = DOCUMENT_TYPES[suffix], "document", MAX_DOCUMENT_BYTES
    elif suffix in TEXT_TYPES:
        media, kind, limit = TEXT_TYPES[suffix], "text", MAX_TEXT_BYTES
    else:
        raise AttachmentRefused(
            t(
                f"{suffix or 'Files without an extension'} not supported; attach text files, PDFs"
                " or PNG / JPEG / WebP images",
                f"不支持 {suffix or '没有扩展名的'} 文件；"
                "可以附文本文件、PDF 或 PNG / JPEG / WebP 图片",
            )
        )
    if len(data) > limit:
        raise AttachmentRefused(
            t(
                f"{base} is {len(data):,} bytes, over the limit of {limit:,}",
                f"{base} 有 {len(data):,} 字节，超过上限 {limit:,}",
            )
        )
    if kind == "image" and not _is_image(media, data):
        raise AttachmentRefused(
            t(f"{base} is not a {media} image", f"{base} 的内容不是 {media} 图片")
        )
    if kind == "document" and not data.startswith(b"%PDF-"):
        raise AttachmentRefused(t(f"{base} is not a PDF", f"{base} 的内容不是 PDF"))
    if kind == "text":
        decode_text(data, base)
    digest = hashlib.sha256(data).hexdigest()
    return Attachment(name=base, media_type=media, kind=kind, sha256=digest, size=len(data))  # type: ignore[arg-type]


def decode_text(data: bytes, name: str = "file") -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise AttachmentRefused(
            t(f"{name} is not UTF-8 text", f"{name} 不是 UTF-8 文本")
        ) from error
    if "\x00" in text:
        raise AttachmentRefused(
            t(f"{name} holds binary content, not plain text", f"{name} 含有二进制内容，不是纯文本")
        )
    return text


def _is_image(media: str, data: bytes) -> bool:
    if media == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(_SIGNATURES[media])


def document_tokens(data: bytes) -> int:
    """A token estimate for a PDF: its page objects, else one page per 100 KB."""
    pages = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data))
    return max(1, pages or len(data) // 100_000) * PAGE_TOKENS


def check_set(attachments: tuple[Attachment, ...]) -> None:
    """At most four files, each once."""
    if len(attachments) > MAX_ATTACHMENTS:
        raise AttachmentRefused(
            t(f"At most {MAX_ATTACHMENTS} files at a time", f"一次最多附 {MAX_ATTACHMENTS} 个文件")
        )
    if len({a.sha256 for a in attachments}) != len(attachments):
        raise AttachmentRefused(t("The same file is attached twice", "同一个文件附了两次"))
