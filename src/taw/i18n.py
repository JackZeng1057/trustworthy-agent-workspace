"""The language people read TAW in: English or Simplified Chinese (design.md 9.74).

Every text a person reads is written in place as `t("English", "中文")`, so the two stay
side by side and neither can go missing. Prompts the model reads stay in English, and words
TAW recognises in a request (tools/disclosure.py, domain/checks.py) keep every language.

Which language: `taw --lang`, else `TAW_LANG`, else the choice saved by `taw lang` or `/lang`
(`~/.taw/ui.json`), else the system locale (zh* is Chinese, anything else English). The web
page sends its own choice with each request (`X-TAW-Lang` or `?lang=`), for that request only.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from taw.env import env, home_path

LANGS = ("en", "zh")
NAMES = {"en": "English", "zh": "简体中文"}
_request: ContextVar[str | None] = ContextVar("taw_lang", default=None)
_process: list[str] = []  # the resolved choice of this process, worked out once


def normalize(value: str | None) -> str | None:
    """Return "en", "zh" or None: accepts en_US.UTF-8, zh-CN, English, 中文 and the like."""
    text = (value or "").strip().lower()
    if text.startswith(("zh", "中", "简")) or text in {"cn", "chinese"}:
        return "zh"
    if text.startswith("en") or text == "english":
        return "en"
    return None


def system_lang() -> str:
    """The locale's language: the first of LC_ALL, LC_MESSAGES, LANG that says one."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name, "")
        if value and value not in {"C", "POSIX"} and not value.startswith("C."):
            return normalize(value) or "en"
    return "en"


def _ui_file() -> Path:
    return home_path() / "ui.json"


def saved_lang() -> str | None:
    """The language `taw lang` or `/lang` saved, if any."""
    try:
        data = json.loads(_ui_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return normalize(data.get("lang")) if isinstance(data, dict) else None


def save_lang(lang: str) -> Path:
    """Remember the language for later runs, and use it in this one."""
    path = _ui_file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    data["lang"] = lang
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    set_lang(lang)
    return path


def env_lang() -> str | None:
    """`TAW_LANG`, when it names a language: it wins over a saved choice."""
    return normalize(env("LANG"))


def _resolve() -> str:
    return env_lang() or saved_lang() or system_lang()


def set_lang(lang: str | None) -> None:
    """Fix this process's language (`--lang`, `/lang`); None works it out again."""
    _process.clear()
    if lang:
        _process.append(normalize(lang) or "en")


def lang() -> str:
    """The language to write in now: this request's, else this process's."""
    current = _request.get()
    if current:
        return current
    if not _process:
        _process.append(_resolve())
    return _process[0]


@contextmanager
def using(lang_: str | None) -> Iterator[None]:
    """Write in this language inside the block (a web request, a test); None changes nothing."""
    token = _request.set(normalize(lang_) if lang_ else _request.get())
    try:
        yield
    finally:
        _request.reset(token)


def t(en: str, zh: str) -> str:
    """The text in the current language."""
    return zh if lang() == "zh" else en
