"""Attachment upload (design.md 5.12): a file in, its checked record out.

Tasks name uploaded files by name and SHA-256 only; the record a contract keeps
is rebuilt from the stored bytes, never taken from the client.
"""

from __future__ import annotations

import base64
import binascii
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from taw.domain.attachments import (
    MAX_IMAGE_BYTES,
    Attachment,
    AttachmentRefused,
    check_set,
)
from taw.i18n import t

if TYPE_CHECKING:
    from taw.adapters.attachment_store import AttachmentStore
    from taw.web.runner import TaskRunner

# base64 of the largest accepted file, with room for padding.
MAX_ENCODED = MAX_IMAGE_BYTES * 4 // 3 + 8


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=MAX_ENCODED)


class AttachmentRef(BaseModel):
    """How a task request names an uploaded file."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def resolve(store: AttachmentStore | None, refs: list[AttachmentRef]) -> tuple[Attachment, ...]:
    """The contract's records for `refs`, rebuilt from the stored bytes (422 when refused)."""
    if not refs:
        return ()
    if store is None:
        raise HTTPException(422, t("Attachments are not available here", "这里不能用附件"))
    try:
        found = tuple(store.again(ref.name, ref.sha256) for ref in refs)
        check_set(found)
    except AttachmentRefused as error:
        raise HTTPException(422, str(error)) from error
    return found


def mount_attachments(app: FastAPI, runner: TaskRunner, guarded: list[Any]) -> None:
    @app.post("/attachments", status_code=201, dependencies=guarded)
    def upload(request: UploadRequest) -> dict[str, Any]:
        store = runner.runtime.deps.attachments
        if store is None:
            raise HTTPException(422, t("Attachments are not available here", "这里不能用附件"))
        try:
            data = base64.b64decode(request.content_base64, validate=True)
        except (binascii.Error, ValueError) as error:
            raise HTTPException(
                422, t("content_base64 is not valid base64", "content_base64 不是有效的 base64")
            ) from error
        try:
            return store.add(request.name, data).model_dump()
        except AttachmentRefused as error:
            raise HTTPException(422, str(error)) from error
