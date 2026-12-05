"""Attached files kept by their SHA-256 under `~/.taw/attachments` (design.md 5.12).

Content-addressed: saving the same bytes twice keeps one file, and a name can
only ever hold the bytes that hash to it. Files are readable by the owner only.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path

from taw.domain.attachments import Attachment, AttachmentRefused, inspect
from taw.i18n import t

_SHA = re.compile(r"^[0-9a-f]{64}$")


class AttachmentStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def add(self, name: str, data: bytes) -> Attachment:
        """Check the file, keep its bytes, and return what a contract records of it."""
        attachment = inspect(name, data)
        path = self.root / attachment.sha256
        if not path.exists():
            temporary = path.with_suffix(".part")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            temporary.replace(path)
        return attachment

    def read(self, sha256: str) -> bytes:
        if not _SHA.match(sha256):
            raise AttachmentRefused(t("Wrong attachment id", "附件编号不对"))
        path = self.root / sha256
        if not path.is_file():
            raise AttachmentRefused(
                t("The attachment is gone: add it again", "附件已经不在了，请重新添加")
            )
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise AttachmentRefused(
                t("The attachment was changed: add it again", "附件内容被改过，请重新添加")
            )
        return data

    def again(self, name: str, sha256: str) -> Attachment:
        """Rebuild an uploaded file's record from its stored bytes; never trust a client's."""
        return inspect(name, self.read(sha256))

    def data_url(self, attachment: Attachment) -> str:
        encoded = base64.b64encode(self.read(attachment.sha256)).decode("ascii")
        return f"data:{attachment.media_type};base64,{encoded}"
