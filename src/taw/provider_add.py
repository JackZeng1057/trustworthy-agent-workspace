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
from taw.adapters.provider_presets import PRESET_BY_ID, PRESETS, preset_for
from taw.adapters.provider_profiles import ProfileError, names, save_profile, use_profile

YES = frozenset({"y", "yes", "是"})
NO = frozenset({"n", "no", "否", "不"})
SHOWN_MODELS = 12
REFUSED = frozenset({401, 403})
OK = 200
GAVE_UP = f"{round(WAIT_S / 60)} 分钟没有输入，已退出，什么都没保存。"


def _read_key() -> str | None:
    """The key typed unseen; None when nobody typed one in time."""
    return ask("API Key（输入时不显示）：", hidden=True)


def identify(key: str, agreed: bool, check: bool = True) -> Found | None:
    """The maker of `key`, with its model list when `check`; None when it cannot be told."""
    found = guess(key)
    if not found.candidates:
        print("认不出这个密钥是哪家的。", file=sys.stderr)
        return None
    labels = "、".join(str(PRESET_BY_ID[c]["label"]) for c in found.candidates)
    print(("密钥格式表明它属于：" if found.certain else "按格式，它可能属于：") + labels)
    if found.certain and len(found.candidates) == 1 and not check:
        preset = PRESET_BY_ID[found.candidates[0]]
        return Found(found.candidates[0], str(preset["base_url"]))
    if not found.certain and not (agreed or _agree(found.candidates)):
        print("没有核对。可以用 --base-url 和 --model 直接写明。", file=sys.stderr)
        return None
    result = confirm(key, found.candidates)
    if result is None:
        print("这几家都没认这个密钥（密钥错了、过期了，或者属于别的服务商）。", file=sys.stderr)
    return result


def _agree(candidates: tuple[str, ...]) -> bool:
    print(
        "要确认是哪家，需要把这个密钥发到下面这些官方地址（只调用免费的模型列表接口，认出来就停）："
    )
    for url in addresses(candidates):
        print(f"  {url}")
    if not sys.stdin.isatty():
        print("不在终端里运行时，要加 --yes 才会核对。", file=sys.stderr)
        return False
    return (ask("继续吗？y 继续 / 其他取消 › ") or "").lower() in YES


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
        print("没拿到模型列表，请用 --model 写明默认模型。", file=sys.stderr)
        return None
    if found.models:
        listed = ", ".join(_ranked(found, model)[:SHOWN_MODELS])
        more = f" 等 {len(found.models)} 个" if len(found.models) > SHOWN_MODELS else ""
        print(f"这个密钥能用的模型：{listed}{more}")
    print(f"默认模型：{model}（换一个：taw provider add 同名 --model 名称）")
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
        maker = PRESET_BY_ID[found.candidates[0]]["label"]
        print(
            f"注意：这个密钥看起来是 {maker} 的，地址却是 {preset['label']} 的。", file=sys.stderr
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taw provider add", description="新建一个服务商档案；只给密钥时自动识别是哪家"
    )
    parser.add_argument("name", nargs="?", default="", help="档案名；不写就用认出的服务商名")
    parser.add_argument("--base-url", default="", help="不写就按密钥自动识别")
    parser.add_argument("--model", default="", help="默认模型；不写就从这个密钥能用的模型里选")
    parser.add_argument("--models", default="", help="可用的全部模型，逗号分隔")
    parser.add_argument("--protocol", default="openai-compatible")
    parser.add_argument("--context", default="", help="上下文上限 token 数")
    parser.add_argument("--yes", action="store_true", help="同意把密钥发给候选服务商核对")
    switch = parser.add_mutually_exclusive_group()
    switch.add_argument("--use", action="store_true", help="建好后直接切换过去，不再问")
    switch.add_argument("--no-use", action="store_true", help="只建档案，不切换")
    return parser


def add(argv: list[str]) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.base_url and not args.model:
        parser.error("写了 --base-url 时也要写 --model")
    key = _read_key()
    if key is None:
        print(GAVE_UP, file=sys.stderr)
        return 1
    values = _given(args, key) if args.base_url else _found(args, key)
    if values is None:
        return 1
    args.name = args.name or _free_name(values["TAW_PROVIDER_BASE_URL"])
    try:
        path = save_profile(args.name, values)
    except ProfileError as error:
        print(f"没建成：{error}", file=sys.stderr)
        return 1
    print(f"已建档案 {args.name}：{path}")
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
        print(
            f"这个地址拒绝了密钥（{status}）：密钥错了、过期了，或者不是这家的。没有保存。",
            file=sys.stderr,
        )
        return None
    if status == OK:
        print(f"密钥核对通过：这个地址认了它，能看到 {len(models)} 个模型。")
        if models and args.model not in models:
            print(f"注意：模型列表里没有 {args.model}，请确认名字没写错。", file=sys.stderr)
    else:
        print(
            "没能核对密钥（地址连不上，或者它不提供模型列表）；先保存，之后可以用 taw probe 检查。"
        )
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
        print("可以用 --base-url 和 --model 直接写明地址和模型。", file=sys.stderr)
    return _settings(found, args, key) if found else None


def _pick(key: str) -> Found | None:
    """The person says which maker the key is from; only that one is asked."""
    choices = [p for p in PRESETS if p["kind"] != "local" and p["base_url"]]
    print("也可以直接选是哪家（只把密钥发给选中的那一家核对）：")
    for number, preset in enumerate(choices, start=1):
        print(f"  {number:>2}. {preset['label']}  {preset['base_url']}")
    answer = ask("编号（回车取消）› ")
    if answer is None:
        print(GAVE_UP, file=sys.stderr)
        return None
    if not answer.isdigit() or not 1 <= int(answer) <= len(choices):
        print("已取消，什么都没保存。", file=sys.stderr)
        return None
    preset = choices[int(answer) - 1]
    found = confirm(key, (str(preset["id"]),))
    if found is None:
        print(
            f"{preset['label']} 没认这个密钥。去这里看看密钥对不对：{preset['key_page']}",
            file=sys.stderr,
        )
    return found


def _switch(args: argparse.Namespace) -> int:
    """Put the new profile in force: at once with --use, never with --no-use, else asked."""
    name, later = args.name, f"之后要用它：taw provider use {args.name}"
    if args.no_use or (not args.use and not sys.stdin.isatty()):
        print(later)
        return 0
    if not args.use:
        answer = ask(f"现在就切换到 {name} 吗？回车=切换 / n=先不切 › ")
        if answer is None or answer.lower() in NO:
            print(("没有回答，先不切换。" if answer is None else "先不切换。") + later)
            return 0
    try:
        config = use_profile(name)
    except ProfileError as error:
        print(f"档案建好了，但没切换成：{error}", file=sys.stderr)
        return 1
    print(f"已切换到 {name}，默认模型 {config.model}。下一个任务就用它。")
    if fixed := [k for k in overridden() if k != "TAW_PROVIDER_PROFILE"]:
        print(f"注意：这些设置被环境变量固定，档案改不了它们：{'、'.join(fixed)}")
    return 0


def detect(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="taw provider detect", description="看一个密钥是哪家的（不保存）"
    )
    parser.add_argument("--check", action="store_true", help="到候选服务商核对，并列出能用的模型")
    parser.add_argument("--yes", action="store_true", help="同意把密钥发给候选服务商核对")
    args = parser.parse_args(argv)
    key = _read_key()
    if key is None:
        print(GAVE_UP, file=sys.stderr)
        return 1
    if not args.check:
        found = guess(key)
        if not found.candidates:
            print("认不出这个密钥是哪家的。")
            return 1
        labels = "、".join(str(PRESET_BY_ID[c]["label"]) for c in found.candidates)
        print(("属于：" if found.certain else "可能属于：") + labels)
        print("加 --check 可以到这些服务商核对并列出能用的模型。")
        return 0
    result = identify(key, args.yes)
    if result is None:
        return 1
    preset = PRESET_BY_ID[result.preset]
    print(f"是 {preset['label']}：{result.base_url}（{len(result.models)} 个模型）")
    return 0
