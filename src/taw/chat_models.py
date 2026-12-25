"""Models in the terminal: which one runs, why, how each has done, and a verdict (design.md 5.8)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taw.domain.events import Event
from taw.domain.models import MIN_SAMPLES, EvalProfile, ModelProfile
from taw.i18n import t
from taw.models.fabric import ModelFabric

if TYPE_CHECKING:
    from taw.chat_session import Session

KINDS = {
    "chat": ("chat", "闲聊问答"),
    "workspace_read": ("reading the workspace", "读工作区"),
    "workspace_write": ("changing the workspace", "改工作区"),
}
AUTO = "自动"  # also accepted as input to /model, beside "auto"


def auto_label() -> str:
    return t("auto", AUTO)


def _kind(category: str) -> str:
    return t(*KINDS[category]) if category in KINDS else category


def routed_line(event: Event) -> str | None:
    """One line when the router picked a model; None unless there was a real choice."""
    payload = event.payload
    if event.type != "model.routed" or len(payload.get("candidates", [])) < 2:
        return None
    adaptive = payload.get("adaptive")
    note = t(" (measured results changed the choice)", "（实测数据改变了选择）") if adaptive else ""
    return t(
        f"  · Using model {payload.get('selected')}{note}",
        f"  · 选用模型 {payload.get('selected')}{note}",
    )


def _stats(profile: EvalProfile) -> str:
    q = profile.mean_quality
    quality = t("not rated", "没人评过") if q is None else t(f"rated good {q:.0%}", f"好评 {q:.0%}")
    few = profile.samples < MIN_SAMPLES
    counted = (
        t(
            f" (under {MIN_SAMPLES}, not used for choosing yet)",
            f"（不满 {MIN_SAMPLES} 次，暂不参与选择）",
        )
        if few
        else ""
    )
    rate, kind, n, score = (
        profile.completion_rate,
        _kind(profile.category),
        profile.samples,
        profile.utility,
    )
    return t(
        f"{kind}: {n} runs{counted} · {rate:.0%} done · {quality} · score {score:.2f}",
        f"{kind}：{n} 次{counted} · 完成 {rate:.0%} · {quality} · 综合分 {score:.2f}",
    )


def _head(fabric: ModelFabric, profile: ModelProfile, pinned: str | None) -> str:
    marks = [
        m
        for m, on in (
            (t("default", "默认"), profile.id == fabric.default_model),
            (t("pinned", "已固定"), profile.id == pinned),
            (t("unavailable for now", "暂时不可用"), not profile.healthy),
        )
        if on
    ]
    where = t("local", "本机") if profile.location == "local" else t("cloud", "云端")
    tools = "" if profile.tool_calling == "supported" else t(" · no tools", " · 不支持工具")
    limit = f"{profile.context_limit_tokens:,}"
    shown = "  [" + t(", ", "，").join(marks) + "]" if marks else ""
    return t(
        f"  {profile.id}  {where} · context {limit}{tools}{shown}",
        f"  {profile.id}  {where} · 上下文 {limit}{tools}{shown}",
    )


def table(fabric: ModelFabric, pinned: str | None) -> list[str]:
    """Every model with what is known and measured about it."""
    lines = []
    evals = fabric.eval_profiles()
    for profile in fabric.profiles():
        lines.append(_head(fabric, profile, pinned))
        mine = [e for e in evals if e.model_id == profile.id]
        lines += [f"      {_stats(e)}" for e in mine] or [
            t("      no runs yet", "      还没有运行记录")
        ]
        for kind, value in fabric.regrets(profile.id, evals).items():
            if value > 0:
                lines.append(
                    t(
                        f"      {value:.2f} below the best model at {_kind(kind)}",
                        f"      {_kind(kind)}上比最好的模型低 {value:.2f} 分",
                    )
                )
    return lines


def choose_model(session: Session, arg: str) -> None:
    """`/model` shows the choice; `/model NAME` fixes one; `/model auto` lets the router pick."""
    fabric = session.runtime.fabric
    if arg in {"auto", AUTO}:
        session.model = None
    elif arg:
        if arg not in fabric.model_ids():
            names = t(", ", "、").join(fabric.model_ids())
            session.say(
                t(
                    f"No such model: {arg}. Available: {names}",
                    f"没有这个模型：{arg}。可用：{names}",
                ),
                "red",
            )
            return
        session.model = arg
    how = (
        t(f"pinned to {session.model}", f"固定用 {session.model}")
        if session.model
        else t(
            "chosen automatically (filtered by hard needs, then scored)",
            "自动选择（硬条件筛选后打分）",
        )
    )
    session.say(t(f"Model: {how}", f"模型：{how}"), "dim")
    for line in table(fabric, session.model):
        session.say(line)
    session.say(
        t(
            "Pin one: /model NAME; back to automatic: /model auto;"
            " rate the last answer: /good or /bad",
            "固定一个：/model 名字；交回自动：/model auto；评价上一个回答：/good 或 /bad",
        ),
        "dim",
    )


def verdict(session: Session, good: bool) -> None:
    """`/good` and `/bad`: the person's judgement of the last answer feeds the router."""
    if session.last_task is None:
        session.say(t("No answer to rate yet.", "还没有可以评价的回答。"), "dim")
    elif session.runtime.fabric.judge(session.last_task, good):
        session.say(
            t(
                "Noted. Once a kind of task has 5 records, this steers automatic model choice.",
                "记下了。同类任务攒够 5 次记录后，会影响自动选模型。",
            ),
            "dim",
        )
    else:
        session.say(
            t(
                "This task left no run record (it may have been interrupted),"
                " so it cannot be rated.",
                "这个任务没有留下运行记录（比如被打断了），没法评价。",
            ),
            "red",
        )
