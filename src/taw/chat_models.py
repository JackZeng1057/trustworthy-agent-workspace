"""Models in the terminal: which one runs, why, how each has done, and a verdict (design.md 5.8)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taw.domain.events import Event
from taw.domain.models import MIN_SAMPLES, EvalProfile
from taw.models.fabric import ModelFabric

if TYPE_CHECKING:
    from taw.chat_session import Session

KINDS = {"chat": "闲聊问答", "workspace_read": "读工作区", "workspace_write": "改工作区"}
AUTO = "自动"


def routed_line(event: Event) -> str | None:
    """One line when the router picked a model; None unless there was a real choice."""
    payload = event.payload
    if event.type != "model.routed" or len(payload.get("candidates", [])) < 2:
        return None
    note = "（实测数据改变了选择）" if payload.get("adaptive") else ""
    return f"  · 选用模型 {payload.get('selected')}{note}"


def _stats(profile: EvalProfile) -> str:
    quality = "没人评过" if profile.mean_quality is None else f"好评 {profile.mean_quality:.0%}"
    counted = "" if profile.samples >= MIN_SAMPLES else f"（不满 {MIN_SAMPLES} 次，暂不参与选择）"
    done = f"完成 {profile.completion_rate:.0%}"
    return (
        f"{KINDS[profile.category]}：{profile.samples} 次{counted} · {done} · {quality}"
        f" · 综合分 {profile.utility:.2f}"
    )


def table(fabric: ModelFabric, pinned: str | None) -> list[str]:
    """Every model with what is known and measured about it."""
    lines = []
    evals = fabric.eval_profiles()
    for profile in fabric.profiles():
        marks = [
            m
            for m, on in (
                ("默认", profile.id == fabric.default_model),
                ("已固定", profile.id == pinned),
                ("暂时不可用", not profile.healthy),
            )
            if on
        ]
        where = "本机" if profile.location == "local" else "云端"
        tools = "" if profile.tool_calling == "supported" else " · 不支持工具"
        lines.append(
            f"  {profile.id}  {where} · 上下文 {profile.context_limit_tokens:,}{tools}"
            f"{'  [' + '，'.join(marks) + ']' if marks else ''}"
        )
        mine = [e for e in evals if e.model_id == profile.id]
        lines += [f"      {_stats(e)}" for e in mine] or ["      还没有运行记录"]
        for kind, value in fabric.regrets(profile.id).items():
            if value > 0:
                lines.append(f"      {KINDS[kind]}上比最好的模型低 {value:.2f} 分")
    return lines


def choose_model(session: Session, arg: str) -> None:
    """`/model` shows the choice; `/model 名字` fixes one; `/model auto` lets the router pick."""
    fabric = session.runtime.fabric
    if arg in {"auto", AUTO}:
        session.model = None
    elif arg:
        if arg not in fabric.model_ids():
            session.say(f"没有这个模型：{arg}。可用：{'、'.join(fabric.model_ids())}", "red")
            return
        session.model = arg
    how = f"固定用 {session.model}" if session.model else "自动选择（硬条件筛选后打分）"
    session.say(f"模型：{how}", "dim")
    for line in table(fabric, session.model):
        session.say(line)
    session.say(
        "固定一个：/model 名字；交回自动：/model auto；评价上一个回答：/good 或 /bad", "dim"
    )


def verdict(session: Session, good: bool) -> None:
    """`/good` and `/bad`: the person's judgement of the last answer feeds the router."""
    if session.last_task is None:
        session.say("还没有可以评价的回答。", "dim")
    elif session.runtime.fabric.judge(session.last_task, good):
        session.say("记下了。同类任务攒够 5 次记录后，会影响自动选模型。", "dim")
    else:
        session.say("这个任务没有留下运行记录（比如被打断了），没法评价。", "red")
