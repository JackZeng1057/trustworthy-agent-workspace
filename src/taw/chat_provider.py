"""`/provider` and `taw provider`: keep several providers, switch with one word (agent.md 5.13).

Both run `run_provider`. The shell form needs no runtime, so it still works when the
provider in force is broken, which is when switching matters most; `taw provider add`
(shell only) asks for the key without echoing it, so it never lands in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys
from collections.abc import Callable

from taw.adapters.provider_file import overridden, restore_overlay, snapshot_overlay
from taw.adapters.provider_ledger import record_switch
from taw.adapters.provider_profiles import (
    ProfileError,
    active,
    current_settings,
    edited,
    names,
    read_profile,
    remove_profile,
    save_profile,
    summary,
    use_profile,
)
from taw.chat import ChatSession

Say = Callable[..., None]
Reload = Callable[[], None] | None
_SLASH = re.compile(r"(?<![\w./~-])/provider(?![\w./-])")  # the command, not a path
USAGE = "用法：/provider [list] · save 名称 · use 名称 · show 名称 · remove 名称 --yes"


def provider(session: ChatSession, arg: str) -> None:
    reload = session.runtime.reload_models if session.runtime.configured else None
    run_provider(session.say, arg, reload)


def run_provider(say: Say, arg: str, reload: Reload) -> bool:
    """One `/provider` command; False when it did not do what was asked."""
    words = arg.split()
    verb, rest = (words[0], words[1:]) if words else ("list", [])
    try:
        if verb == "list" and not rest:
            _list(say)
        elif verb == "save" and len(rest) == 1:
            path = save_profile(rest[0], current_settings())
            say(f"已把当前设置存成档案 {rest[0]}：{path}（含密钥，只有你本人能读）")
        elif verb == "use" and len(rest) == 1:
            _use(say, rest[0], reload)
        elif verb == "show" and len(rest) == 1:
            _show(say, rest[0])
        elif verb == "remove" and rest[1:] == ["--yes"]:
            remove_profile(rest[0])
            note = "；它的设置仍在使用，直到你切换到别的档案" if rest[0] == active() else ""
            say(f"已删除档案 {rest[0]}{note}")
        elif verb == "remove" and len(rest) == 1:
            read_profile(rest[0])
            say(f"确认删除档案 {rest[0]}：/provider remove {rest[0]} --yes", "amber")
        else:
            say(USAGE, "red")
            return False
    except ProfileError as error:
        say(f"没改成：{error}", "red")
        return False
    return True


def _list(say: Say) -> None:
    found, using = names(), active()
    if not found:
        say("还没有服务商档案。用 /provider save 名称 把当前设置存成第一个。")
        return
    say("服务商档案（▶ 正在用）：", "dim")
    for name in found:
        info = summary(name)
        mark = "▶" if name == using else " "
        changed = "，网页上改过、未存回" if name == using and edited(name) else ""
        key = "有密钥" if info.has_key else "无密钥"
        say(f" {mark} {name:<14} {info.host} · {info.protocol} · 默认 {info.default_model}"
            f" · {len(info.models)} 个模型 · {key}{changed}")  # fmt: skip
    if not using:
        say("当前设置不属于任何档案；/provider save 名称 可以把它存下来。", "dim")


def _use(say: Say, name: str, reload: Reload) -> None:
    before, saved = active(), snapshot_overlay()
    config = use_profile(name, record=reload is None)
    if reload:
        try:
            reload()
        except ValueError as error:
            restore_overlay(saved)
            say(f"模型没能重新加载，已恢复原配置：{error}", "red")
            return
        record_switch(before, name, "terminal")
    say(f"已切换到 {name}：{summary(name).host} · 默认模型 {config.model}")
    fixed = [key for key in overridden() if key != "TAW_PROVIDER_PROFILE"]
    if fixed:
        say(f"注意：这些设置被环境变量固定，档案改不了它们：{'、'.join(fixed)}", "amber")
    say("建议先跑一遍 taw probe，确认这家能用、缓存生效。", "dim")


def _show(say: Say, name: str) -> None:
    say(f"档案 {name}：", "dim")
    for key, value in read_profile(name).items():
        shown = "已保存（不显示）" if key == "TAW_API_KEY" else value
        say(f"  {key} = {shown}")


def shell(argv: list[str]) -> int:
    """`taw provider …`; `add` is the shell's own, for typing a new key unseen."""
    if argv[:1] == ["add"]:
        return _add(argv[1:])
    failed: list[bool] = []

    def say(text: str, tone: str | None = None) -> None:
        failed.append(tone == "red")
        print(_SLASH.sub("taw provider", text))

    return 0 if run_provider(say, " ".join(argv), None) and not any(failed) else 1


def _add(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="taw provider add", description="新建一个服务商档案")
    parser.add_argument("name")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True, help="默认模型")
    parser.add_argument("--models", default="", help="可用的全部模型，逗号分隔")
    parser.add_argument("--protocol", default="openai-compatible")
    parser.add_argument("--context", default="", help="上下文上限 token 数")
    args = parser.parse_args(argv)
    key = (getpass.getpass("API Key（输入时不显示）：") if sys.stdin.isatty()
           else sys.stdin.readline()).strip()  # fmt: skip
    values = {
        "TAW_PROVIDER_BASE_URL": args.base_url, "TAW_MODEL_PROTOCOL": args.protocol,
        "TAW_API_KEY": key, "TAW_MODEL": args.model, "TAW_HARNESS_MODEL": args.model,
        "TAW_MODELS": args.models or args.model, "TAW_MODEL_CONTEXT_LIMIT_TOKENS": args.context,
    }  # fmt: skip
    try:
        path = save_profile(args.name, values)
    except ProfileError as error:
        print(f"没建成：{error}", file=sys.stderr)
        return 1
    print(f"已建档案 {args.name}：{path}")
    print(f"先检查：taw probe --provider {args.name} · 再切换：taw provider use {args.name}")
    return 0
