"""`taw provider add` and `taw provider detect`: a profile from just a key (design.md 9.58).

The key is typed unseen (never in shell history). Without `--base-url`, the key's shape
says which maker it may be (`adapters/provider_keys.py`). A shape that names one maker is
taken at once; otherwise the person sees the official addresses the key would be sent to
and agrees first (`--yes` agrees in a script). The matching maker's free model list then
gives the address, the protocol and the models, so `--model` may be left out too.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from typing import Any

from taw.adapters.provider_keys import Found, addresses, confirm, guess
from taw.adapters.provider_presets import PRESET_BY_ID, preset_for
from taw.adapters.provider_profiles import ProfileError, save_profile

YES = frozenset({"y", "yes", "是"})
SHOWN_MODELS = 12


def _read_key() -> str:
    return (getpass.getpass("API Key（输入时不显示）：") if sys.stdin.isatty()
            else sys.stdin.readline()).strip()  # fmt: skip


def identify(key: str, agreed: bool, check: bool = True) -> Found | None:
    """The maker of `key`, with its model list when `check`; None when it cannot be told."""
    found = guess(key)
    if not found.candidates:
        print(
            "认不出这个密钥是哪家的。请用 --base-url 和 --model 写明地址和模型。", file=sys.stderr
        )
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
    print("要确认是哪家，需要把这个密钥发到下面这些官方地址（只调用免费的模型列表接口，"
          "认出来就停）：")  # fmt: skip
    for url in addresses(candidates):
        print(f"  {url}")
    if not sys.stdin.isatty():
        print("不在终端里运行时，要加 --yes 才会核对。", file=sys.stderr)
        return False
    return input("继续吗？y 继续 / 其他取消 › ").strip().lower() in YES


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
        listed = ", ".join(found.models[:SHOWN_MODELS])
        more = f" 等 {len(found.models)} 个" if len(found.models) > SHOWN_MODELS else ""
        print(f"这个密钥能用的模型：{listed}{more}")
    print(f"默认模型：{model}（换一个：taw provider add 同名 --model 名称）")
    protocol = str(PRESET_BY_ID[found.preset]["protocol"])
    return {
        "TAW_PROVIDER_BASE_URL": found.base_url, "TAW_MODEL_PROTOCOL": protocol,
        "TAW_API_KEY": key, "TAW_MODEL": model, "TAW_HARNESS_MODEL": model,
        "TAW_MODELS": args.models or model, "TAW_MODEL_CONTEXT_LIMIT_TOKENS": args.context,
    }  # fmt: skip


def _warn_mismatch(key: str, base_url: str) -> None:
    """A key whose own prefix names another maker than the address given."""
    found, preset = guess(key), preset_for(base_url)
    if found.certain and preset and preset["id"] not in found.candidates:
        maker = PRESET_BY_ID[found.candidates[0]]["label"]
        print(
            f"注意：这个密钥看起来是 {maker} 的，地址却是 {preset['label']} 的。", file=sys.stderr
        )


def add(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="taw provider add", description="新建一个服务商档案；"
                                     "只给密钥时自动识别是哪家")  # fmt: skip
    parser.add_argument("name")
    parser.add_argument("--base-url", default="", help="不写就按密钥自动识别")
    parser.add_argument("--model", default="", help="默认模型；不写就从这个密钥能用的模型里选")
    parser.add_argument("--models", default="", help="可用的全部模型，逗号分隔")
    parser.add_argument("--protocol", default="openai-compatible")
    parser.add_argument("--context", default="", help="上下文上限 token 数")
    parser.add_argument("--yes", action="store_true", help="同意把密钥发给候选服务商核对")
    args = parser.parse_args(argv)
    key = _read_key()
    values: dict[str, Any] | None
    if args.base_url:
        if not args.model:
            parser.error("写了 --base-url 时也要写 --model")
        _warn_mismatch(key, args.base_url)
        values = {"TAW_PROVIDER_BASE_URL": args.base_url, "TAW_MODEL_PROTOCOL": args.protocol,
                  "TAW_API_KEY": key, "TAW_MODEL": args.model, "TAW_HARNESS_MODEL": args.model,
                  "TAW_MODELS": args.models or args.model,
                  "TAW_MODEL_CONTEXT_LIMIT_TOKENS": args.context}  # fmt: skip
    else:
        found = identify(key, args.yes)
        values = _settings(found, args, key) if found else None
    if values is None:
        return 1
    try:
        path = save_profile(args.name, values)
    except ProfileError as error:
        print(f"没建成：{error}", file=sys.stderr)
        return 1
    print(f"已建档案 {args.name}：{path}")
    print(f"先检查：taw probe --provider {args.name} · 再切换：taw provider use {args.name}")
    return 0


def detect(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="taw provider detect",
                                     description="看一个密钥是哪家的（不保存）")  # fmt: skip
    parser.add_argument("--check", action="store_true", help="到候选服务商核对，并列出能用的模型")
    parser.add_argument("--yes", action="store_true", help="同意把密钥发给候选服务商核对")
    args = parser.parse_args(argv)
    key = _read_key()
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
