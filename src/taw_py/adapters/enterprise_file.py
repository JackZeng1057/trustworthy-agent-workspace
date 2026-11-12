"""The enterprise settings file, `~/.taw-py/enterprise.json` (agent.md 5.22.1).

No file: enterprise features are off. A file that is malformed or writable by
others stops the program rather than falling back to single-person mode. It is
read again whenever it changes, so removing a member or a token needs no restart.
Only SHA-256 hashes of tokens are stored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import threading
from pathlib import Path

from pydantic import ValidationError

from taw_py.domain.enterprise import EnterpriseConfig, Member


class EnterpriseFileError(ValueError):
    """The file exists but cannot be trusted; the message says why."""


def enterprise_path(home: Path | None = None) -> Path:
    """`TAW_PY_ENTERPRISE`, or `enterprise.json` in the runtime's home folder."""
    home = home or Path(os.environ.get("TAW_PY_HOME", Path.home() / ".taw-py"))
    return Path(os.environ.get("TAW_PY_ENTERPRISE", home / "enterprise.json"))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """A fresh random token and the hash line to put in the file."""
    token = "taw_" + secrets.token_urlsafe(32)
    return token, hash_token(token)


def read_config(path: Path) -> EnterpriseConfig:
    try:
        mode = path.stat().st_mode
    except OSError as error:
        raise EnterpriseFileError(f"{path}: {error.strerror}") from error
    if mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise EnterpriseFileError(f"{path} is writable by others; run: chmod 600 {path}")
    try:
        return EnterpriseConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValidationError) as error:
        raise EnterpriseFileError(f"{path}: {str(error)[:600]}") from error


class EnterpriseFile:
    """The settings as of the file's last change."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._stamp: tuple[float, int] = (-1.0, -1)
        self._config = self.current()

    def current(self) -> EnterpriseConfig:
        with self._lock:
            info = self.path.stat() if self.path.exists() else None
            stamp = (info.st_mtime, info.st_size) if info else (0.0, 0)
            if stamp != self._stamp:
                self._config, self._stamp = read_config(self.path), stamp
            return self._config

    def identify(self, token: str) -> Member | None:
        """The active member whose token this is; compared in constant time."""
        given = hash_token(token)
        found = None
        for member in self.current().members:
            if hmac.compare_digest(given, member.token_sha256):
                found = member
        return None if found is None or found.disabled else found


def load_enterprise(home: Path | None = None) -> EnterpriseFile | None:
    """None when the file is absent; raises EnterpriseFileError when it is present but bad."""
    path = enterprise_path(home)
    return EnterpriseFile(path) if path.exists() else None
