"""`taw provider add` and `taw provider detect`: a profile from just a key (design.md 9.58).

The key is typed unseen (never in shell history). Without `--base-url`, the key's shape
says which maker it may be (`adapters/provider_keys.py`). A shape that names one maker is
taken at once; otherwise the person sees the official addresses the key would be sent to
and agrees first (`--yes` agrees in a script). The matching maker's free model list then
gives the address, the protocol and the models, so `--model` may be left out too.

Like CC Switch's "add, then enable" (2026-12-01): a key the shape cannot place is matched
from a numbered list of makers; an address given by hand is asked for its free model list,
so a wrong key is caught before it is saved; and the new profile can be put in force at
once. Every prompt gives up after `WAIT_S` (adapters/prompt_input.py), saving nothing.
"""

from __future__ import annotations

import argparse
import sys

from taw.adapters.prompt_input import WAIT_S, ask
from taw.adapters.provider_file import overridden
from taw.adapters.provider_keys import Found, addresses, check_at, confirm, guess
from taw.adapters.provider_presets import PRESET_BY_ID, PRESETS, preset_for, preset_label
from taw.adapters.provider_profiles import ProfileError, names, save_profile, use_profile
from taw.provider_add_text import listed, say

YES = frozenset({"y", "yes", "是"})
NO = frozenset({"n", "no", "否", "不"})
SHOWN_MODELS = 12
REFUSED = frozenset({401, 403})
OK = 200


def _gave_up() -> str:
    return say("gave_up", minutes=round(WAIT_S / 60))


def _read_key() -> str | None:
    """The key typed unseen; None when nobody typed one in time."""
    return ask(say("key_prompt"), hidden=True)


def identify(key: str, agreed: bool, check: bool = True) -> Found | None:
    """The maker of `key`, with its model list when `check`; None when it cannot be told."""
    found = guess(key)
    if not found.candidates:
        print(say("unknown"), file=sys.stderr)
        return None
    labels = listed([preset_label(PRESET_BY_ID[c]) for c in found.candidates])
    print(say("belongs" if found.certain else "may_belong", labels=labels))
    if found.certain and len(found.candidates) == 1 and not check:
        preset = PRESET_BY_ID[found.candidates[0]]
        return Found(found.candidates[0], str(preset["base_url"]))
    if not found.certain and not (agreed or _agree(found.candidates)):
        print(say("not_checked"), file=sys.stderr)
        return None
    result = confirm(key, found.candidates)
    if result is None:
        print(say("none_took"), file=sys.stderr)
    return result


def _agree(candidates: tuple[str, ...]) -> bool:
    print(say("agree"))
    for url in addresses(candidates):
        print(f"  {url}")
    if not sys.stdin.isatty():
        print(say("needs_yes"), file=sys.stderr)
        return False
    return (ask(say("go_on")) or "").lower() in YES


def _default_model(found: Found, asked: str) -> str:
    """The model asked for, else the preset's first that the key can call, else the first."""
    if asked:
        return asked
    known = [str(m) for m in PRESET_BY_ID[found.preset]["models"]]
    return next((m for m in known if m in found.models), "") or (
        found.models[0] if found.models else (known[0] if known else "")
    )


def _settings(found: Found, args: argparse.Namespace, key: str) -> dict[str, str] | None:
    model = _default_model(found, args.model)
    if not model:
        print(say("no_list"), file=sys.stderr)
        return None
    if found.models:
        shown = ", ".join(_ranked(found, model)[:SHOWN_MODELS])
        more = say("more", n=len(found.models)) if len(found.models) > SHOWN_MODELS else ""
        print(say("usable", listed=shown, more=more))
    print(say("default", model=model))
    protocol = str(PRESET_BY_ID[found.preset]["protocol"])
    return {
        "TAW_PROVIDER_BASE_URL": found.base_url,
        "TAW_MODEL_PROTOCOL": protocol,
        "TAW_API_KEY": key,
        "TAW_MODEL": model,
        "TAW_HARNESS_MODEL": model,
        "TAW_MODELS": args.models or model,
        "TAW_MODEL_CONTEXT_LIMIT_TOKENS": args.context,
    }


def _family(model: str) -> str:
    """The name before its version and size: qwen3.6-plus is a qwen."""
    return model.rsplit("/", maxsplit=1)[-1].split("-", maxsplit=1)[0].rstrip("0123456789.").lower()


def _ranked(found: Found, model: str) -> list[str]:
    """The maker's own models first: a 百炼 key's list began with GLM and step models
    resold there, which read as if the key were someone else's (2026-12-03)."""
    known = {str(m) for m in PRESET_BY_ID[found.preset]["models"]}

    def rank(name: str) -> tuple[int, str]:
        own = 0 if name in known else 1 if _family(name) == _family(model) else 2
        return (own + (1 if "/" in name else 0), name.lower())

    return sorted(found.models, key=rank)


def _warn_mismatch(key: str, base_url: str) -> None:
    """A key whose own prefix names another maker than the address given."""
    found, preset = guess(key), preset_for(base_url)
    if found.certain and preset and preset["id"] not in found.candidates:
        maker = preset_label(PRESET_BY_ID[found.candidates[0]])
        print(say("mismatch", maker=maker, label=preset_label(preset)), file=sys.stderr)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw provider add", description=say("add_about"))
    parser.add_argument("name", nargs="?", default="", help=say("h_name"))
    parser.add_argument("--base-url", default="", help=say("h_base"))
    parser.add_argument("--model", default="", help=say("h_model"))
    parser.add_argument("--models", default="", help=say("h_models"))
    parser.add_argument("--protocol", default="openai-compatible")
    parser.add_argument("--context", default="", help=say("h_context"))
    parser.add_argument("--yes", action="store_true", help=say("h_yes"))
    switch = parser.add_mutually_exclusive_group()
    switch.add_argument("--use", action="store_true", help=say("h_use"))
    switch.add_argument("--no-use", action="store_true", help=say("h_no_use"))
    return parser


def add(argv: list[str]) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.base_url and not args.model:
        parser.error(say("need_model"))
    key = _read_key()
    if key is None:
        print(_gave_up(), file=sys.stderr)
        return 1
    values = _given(args, key) if args.base_url else _found(args, key)
    if values is None:
        return 1
    args.name = args.name or _free_name(values["TAW_PROVIDER_BASE_URL"])
    try:
        path = save_profile(args.name, values)
    except ProfileError as error:
        print(say("not_made", error=error), file=sys.stderr)
        return 1
    print(say("made", name=args.name, path=path))
    return _switch(args)


def _free_name(base_url: str) -> str:
    """A name for a profile left unnamed: its maker's, numbered when taken (2026-12-03)."""
    preset = preset_for(base_url)
    stem = str(preset["id"]) if preset else "custom"
    taken = set(names())
    return next(n for n in (stem, *(f"{stem}-{i}" for i in range(2, 100))) if n not in taken)


def _given(args: argparse.Namespace, key: str) -> dict[str, str] | None:
    """An address given by hand: the key is checked there first (the free model list)."""
    _warn_mismatch(key, args.base_url)
    status, models = check_at(key, args.base_url, args.protocol)
    if status in REFUSED:
        print(say("refused", status=status), file=sys.stderr)
        return None
    if status == OK:
        print(say("passed", n=len(models)))
        if models and args.model not in models:
            print(say("not_listed", model=args.model), file=sys.stderr)
    else:
        print(say("unchecked"))
    return {
        "TAW_PROVIDER_BASE_URL": args.base_url,
        "TAW_MODEL_PROTOCOL": args.protocol,
        "TAW_API_KEY": key,
        "TAW_MODEL": args.model,
        "TAW_HARNESS_MODEL": args.model,
        "TAW_MODELS": args.models or args.model,
        "TAW_MODEL_CONTEXT_LIMIT_TOKENS": args.context,
    }


def _found(args: argparse.Namespace, key: str) -> dict[str, str] | None:
    found = identify(key, args.yes)
    if found is None and sys.stdin.isatty():
        found = _pick(key)
    elif found is None:
        print(say("by_hand"), file=sys.stderr)
    return _settings(found, args, key) if found else None


def _pick(key: str) -> Found | None:
    """The person says which maker the key is from; only that one is asked."""
    choices = [p for p in PRESETS if p["kind"] != "local" and p["base_url"]]
    print(say("pick"))
    for number, preset in enumerate(choices, start=1):
        print(f"  {number:>2}. {preset_label(preset)}  {preset['base_url']}")
    answer = ask(say("number"))
    if answer is None:
        print(_gave_up(), file=sys.stderr)
        return None
    if not answer.isdigit() or not 1 <= int(answer) <= len(choices):
        print(say("cancelled"), file=sys.stderr)
        return None
    preset = choices[int(answer) - 1]
    found = confirm(key, (str(preset["id"]),))
    if found is None:
        print(
            say("rejected_by", label=preset_label(preset), page=preset["key_page"]), file=sys.stderr
        )
    return found


def _switch(args: argparse.Namespace) -> int:
    """Put the new profile in force: at once with --use, never with --no-use, else asked."""
    name, later = args.name, say("later", name=args.name)
    if args.no_use or (not args.use and not sys.stdin.isatty()):
        print(later)
        return 0
    if not args.use:
        answer = ask(say("switch_now", name=name))
        if answer is None or answer.lower() in NO:
            print(say("no_answer" if answer is None else "not_yet") + later)
            return 0
    try:
        config = use_profile(name)
    except ProfileError as error:
        print(say("not_switched", error=error), file=sys.stderr)
        return 1
    print(say("switched", name=name, model=config.model))
    if fixed := [k for k in overridden() if k != "TAW_PROVIDER_PROFILE"]:
        print(say("fixed", keys=listed(fixed)))
    return 0


def detect(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="taw provider detect", description=say("detect_about"))
    parser.add_argument("--check", action="store_true", help=say("h_check"))
    parser.add_argument("--yes", action="store_true", help=say("h_yes"))
    args = parser.parse_args(argv)
    key = _read_key()
    if key is None:
        print(_gave_up(), file=sys.stderr)
        return 1
    if not args.check:
        found = guess(key)
        if not found.candidates:
            print(say("unknown"))
            return 1
        labels = listed([preset_label(PRESET_BY_ID[c]) for c in found.candidates])
        print(say("is" if found.certain else "may_be", labels=labels))
        print(say("add_check"))
        return 0
    result = identify(key, args.yes)
    if result is None:
        return 1
    preset = PRESET_BY_ID[result.preset]
    print(say("found", label=preset_label(preset), url=result.base_url, n=len(result.models)))
    return 0
