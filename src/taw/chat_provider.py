"""`/provider` and `taw provider`: keep several providers, switch with one word (design.md 5.13).

Both run `run_provider`. The shell form needs no runtime, so it still works when the
provider in force is broken, which is when switching matters most; `taw provider add`
(shell only, provider_add.py) asks for the key without echoing it, so it never lands in
shell history, and can tell from the key alone which maker it is (design.md 9.58).
"""

from __future__ import annotations

import re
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
from taw.chat_session import Session
from taw.i18n import t
from taw.provider_add import add, detect

Say = Callable[..., None]
Reload = Callable[[], None] | None
_SLASH = re.compile(r"(?<![\w./~-])/provider(?![\w./-])")  # the command, not a path


def _usage() -> str:
    return t(
        "Usage: /provider [list] · save NAME · use NAME · show NAME · remove NAME --yes",
        "用法：/provider [list] · save 名称 · use 名称 · show 名称 · remove 名称 --yes",
    )


def provider(session: Session, arg: str) -> None:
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
            say(
                t(
                    f"Saved the current settings as profile {rest[0]}: {path}"
                    " (the key is inside; only you can read it)",
                    f"已把当前设置存成档案 {rest[0]}：{path}（含密钥，只有你本人能读）",
                )
            )
        elif verb == "use" and len(rest) == 1:
            _use(say, rest[0], reload)
        elif verb == "show" and len(rest) == 1:
            _show(say, rest[0])
        elif verb == "remove" and rest[1:] == ["--yes"]:
            remove_profile(rest[0])
            note = (
                t(
                    "; its settings stay in use until you switch to another profile",
                    "；它的设置仍在使用，直到你切换到别的档案",
                )
                if rest[0] == active()
                else ""
            )
            say(t(f"Deleted profile {rest[0]}{note}", f"已删除档案 {rest[0]}{note}"))
        elif verb == "remove" and len(rest) == 1:
            read_profile(rest[0])
            say(
                t(
                    f"To delete profile {rest[0]}: /provider remove {rest[0]} --yes",
                    f"确认删除档案 {rest[0]}：/provider remove {rest[0]} --yes",
                ),
                "amber",
            )
        else:
            say(_usage(), "red")
            return False
    except ProfileError as error:
        say(t(f"Not changed: {error}", f"没改成：{error}"), "red")
        return False
    return True


def _list(say: Say) -> None:
    found, using = names(), active()
    if not found:
        say(
            t(
                "No provider profiles yet. Run taw provider add and paste a key to make the first;"
                " settings you already have can be kept with /provider save NAME.",
                "还没有服务商档案。用 taw provider add 输入密钥建第一个；"
                "已有设置可以用 /provider save 名称 存下来。",
            )
        )
        return
    say(t("Provider profiles (▶ in use):", "服务商档案（▶ 正在用）："), "dim")
    for name in found:
        say(_row(name, using))
    if not using:
        say(
            t(
                "The current settings belong to no profile; /provider save NAME keeps them.",
                "当前设置不属于任何档案；/provider save 名称 可以把它存下来。",
            ),
            "dim",
        )


def _row(name: str, using: str | None) -> str:
    info = summary(name)
    mark = "▶" if name == using else " "
    changed = (
        t(", changed on the page and not saved back", "，网页上改过、未存回")
        if name == using and edited(name)
        else ""
    )
    key = t("key", "有密钥") if info.has_key else t("no key", "无密钥")
    head, n = f" {mark} {name:<14} {info.host} · {info.protocol}", len(info.models)
    return t(
        f"{head} · default {info.default_model} · {n} models · {key}{changed}",
        f"{head} · 默认 {info.default_model} · {n} 个模型 · {key}{changed}",
    )


def _use(say: Say, name: str, reload: Reload) -> None:
    before, saved = active(), snapshot_overlay()
    config = use_profile(name, record=reload is None)
    if reload:
        try:
            reload()
        except ValueError as error:
            restore_overlay(saved)
            say(
                t(
                    f"The models did not reload; the earlier settings are back: {error}",
                    f"模型没能重新加载，已恢复原配置：{error}",
                ),
                "red",
            )
            return
        record_switch(before, name, "terminal")
    host = summary(name).host
    say(
        t(
            f"Switched to {name}: {host} · default model {config.model}",
            f"已切换到 {name}：{host} · 默认模型 {config.model}",
        )
    )
    fixed = [key for key in overridden() if key != "TAW_PROVIDER_PROFILE"]
    if fixed:
        say(
            t(
                "Note: these are fixed by environment variables, so the profile cannot change"
                f" them: {', '.join(fixed)}",
                f"注意：这些设置被环境变量固定，档案改不了它们：{'、'.join(fixed)}",
            ),
            "amber",
        )
    say(
        t(
            "Run taw probe first to check this provider works and its cache takes effect.",
            "建议先跑一遍 taw probe，确认这家能用、缓存生效。",
        ),
        "dim",
    )


def _show(say: Say, name: str) -> None:
    say(t(f"Profile {name}:", f"档案 {name}："), "dim")
    for key, value in read_profile(name).items():
        shown = t("saved (not shown)", "已保存（不显示）") if key == "TAW_API_KEY" else value
        say(f"  {key} = {shown}")


def shell(argv: list[str]) -> int:
    """`taw provider …`; `add` is the shell's own, for typing a new key unseen."""
    if argv[:1] == ["add"]:
        return add(argv[1:])
    if argv[:1] == ["detect"]:
        return detect(argv[1:])
    failed: list[bool] = []

    def say(text: str, tone: str | None = None) -> None:
        failed.append(tone == "red")
        print(_SLASH.sub("taw provider", text))

    return 0 if run_provider(say, " ".join(argv), None) and not any(failed) else 1
