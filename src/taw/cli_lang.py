"""`taw lang [en|zh]`, `/lang [en|zh]` and `--lang` (design.md 9.74)."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from taw.i18n import LANGS, NAMES, env_lang, lang, normalize, save_lang, set_lang, t

if TYPE_CHECKING:
    from taw.chat_session import Session


def take_flag(argv: list[str]) -> list[str]:
    """`--lang en|zh` anywhere on the command line: this run only, removed from argv."""
    if "--lang" not in argv:
        return argv
    at = argv.index("--lang")
    chosen = normalize(argv[at + 1]) if at + 1 < len(argv) else None
    if chosen is None:
        raise SystemExit("--lang must be one of: en, zh")
    set_lang(chosen)
    return argv[:at] + argv[at + 2 :]


def _choose(arg: str) -> tuple[bool, str]:
    """(saved, what to tell the person) for `taw lang ARG` and `/lang ARG`."""
    if not arg:
        names = " · ".join(f"{code} ({NAMES[code]})" for code in LANGS)
        return False, t(
            f"Language: {NAMES[lang()]}. Switch with /lang en or /lang zh ({names}).",
            f"界面语言：{NAMES[lang()]}。切换：/lang en 或 /lang zh（{names}）。",
        )
    chosen = normalize(arg)
    if chosen is None:
        return False, t(
            f"Unknown language: {arg}. Use en or zh.", f"不认识的语言：{arg}。可选 en 或 zh。"
        )
    path = save_lang(chosen)
    said = t(
        f"Language set to {NAMES[chosen]} (saved in {path}).",
        f"界面语言已改为{NAMES[chosen]}（存在 {path}）。",
    )
    if env_lang() and env_lang() != chosen:
        said += t(
            " TAW_LANG is set in your environment and wins in new runs; unset it to keep this.",
            " 但环境变量 TAW_LANG 设了别的语言，新开的 taw 仍以它为准；要长期生效请去掉它。",
        )
    return True, said


def main(argv: list[str]) -> int:
    """`taw lang`: show the language; `taw lang en|zh`: switch and remember it."""
    if len(argv) > 1:
        print("usage: taw lang [en|zh]", file=sys.stderr)
        return 2
    _saved, said = _choose(argv[0] if argv else "")
    print(said.replace("/lang", "taw lang"))
    return 0


def command(session: Session, arg: str) -> None:
    """`/lang` in the conversation: takes effect from the next line on."""
    saved, said = _choose(arg)
    session.say(said, "dim" if saved or not arg else "red")
