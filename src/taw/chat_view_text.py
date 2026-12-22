"""The terminal's words for steps, help and summaries, in English and Chinese (design.md 9.74).

Kept apart from `chat_view.py`, which draws them; each text is worked out when shown, so
`/lang` takes effect on the next line.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from taw.i18n import t

HELP_EN = """/new              start a new conversation (forget the earlier questions)
/chats            saved conversations (shared by terminal and page); /history is the same
/switch N         load a conversation; /continue [N] load it and show the last question;
                  /delete N --yes remove it from the list
/workspace PATH   change the workspace; /workspace off works without one
/resume           continue the last interrupted task
/permissions MODE file access: observe read-only / propose changes need approval / execute-safe
/actions          file changes made in this workspace
/rollback ID      undo a change that was written
/memory           what is remembered; /memory on|off; /memory yes|no ID decides a pending one
/remember TEXT    remember a sentence (may start with global, and procedure|fact|episode)
/forget ID        forget a memory
/skills           skills; /skills on|off [pack]; /skills yes|no ID decides a pending one
/skills undo NAME roll a skill back to its previous version
/instructions     the project rules every task in this workspace carries
/work TASK        change files (with the software-engineering skills); /research TASK check
                  facts; /docs TASK write documents
/attach PATH      attach a file (text or image) to the next question
/attachments      attachments waiting to be sent; /attachments clear empties them
/model            models and how they have done; /model NAME pins one; /model auto routes again
/good  /bad       rate the last answer (it steers later automatic model choice)
/provider [use N] provider profiles; save N keeps the current settings; use N switches;
                  remove N --yes deletes
/files [WORD]     workspace files; /tools the tool list; /mcp show or change MCP servers;
                  /doctor environment check
/computer         the controlled browser's status and latest runs
/agents MODE      helpers for the next questions: auto the model decides / on always / off
/agents [A | B]   status and latest runs; with subtasks, up to 3 read-only helpers at once
/capsule [PATH]   pack the last question into a work capsule (no keys, with a checksum)
/rerun MODEL [C]  rerun the last question or a capsule on another model and compare
/context          how much of the context is used
/status           usage in this session
/lang [en|zh]     show or switch the interface language
/clear            clear the screen
/help             show these commands
/exit             leave"""

HELP_ZH = """/new              开始新对话（忘掉前面的问答）
/chats            看保存的对话（终端和网页共用）；/history 同
/switch 序号      载入对话；/continue [序号] 载入并显示上一问；/delete 序号 --yes 从列表删除
/workspace 路径    换工作区；/workspace off 不用工作区
/resume           继续上一个被打断的任务
/permissions 档位  文件权限：observe 只读 / propose 修改需批准 / execute-safe
/actions          看这个工作区的文件修改记录
/rollback 编号     撤销一处已写入的修改
/memory           看记住了什么；/memory on|off 开关；/memory yes|no 编号 决定待定的
/remember 文本     记住一句话（前面可加 全局、做法|知识|经历）
/forget 编号       忘掉一条记忆
/skills           看技能；/skills on|off [包名] 开关；/skills yes|no 编号 决定待定的
/skills undo 名字  撤销技能当前版本，回到上一版
/instructions     看这个工作区每个任务都会带上的项目规则
/work 任务        按改文件的方式做（带上软件工程技能）；/research 任务 查证；/docs 任务 写文档
/attach 路径       附一个文件（文本或图片），随下一个问题发出
/attachments      看待发送的附件；/attachments clear 清空
/model            看有哪些模型和各自的战绩；/model 名字 固定一个；/model auto 交回自动
/good  /bad       评价上一个回答（会影响以后自动选模型）
/provider [use 名] 看服务商档案；save 名 存当前设置；use 名 切换；remove 名 --yes 删除
/files [关键字]   看工作区文件；/tools 工具目录；/mcp 看或增删 MCP 服务；/doctor 环境诊断
/computer         看受控浏览器的状态和最近执行
/agents 档位       之后的问题派不派助手：auto 模型自己决定 / on 一定派 / off 不派
/agents [甲 | 乙]  看状态和最近几次；带子任务时分给最多 3 个只读助手同时做
/capsule [路径]   把上一个问题打包成工作胶囊（不含密钥，带校验码）
/rerun 模型 [胶囊] 用另一个模型重跑上一个问题或胶囊，并对比结果和花费
/context          看上下文用了多少
/status           看本次会话的用量
/lang [en|zh]     查看或切换界面语言
/clear            清屏
/help             显示这些命令
/exit             退出"""


def help_text() -> str:
    return t(HELP_EN, HELP_ZH)


def _read_label(args: Mapping[str, Any]) -> str:
    start, end = args.get("start_line", 1), args.get("end_line")
    path = args.get("path", "")
    if end:
        return t(f"Read {path} lines {start}-{end}", f"读取 {path} 第 {start}-{end} 行")
    if start != 1:
        return t(f"Read {path} from line {start}", f"读取 {path} 从第 {start} 行起")
    return t(f"Read {path}", f"读取 {path}")


def _aggregate(a: Mapping[str, Any]) -> str:
    path, op = a.get("path", ""), a.get("op", "")
    column = a.get("column") or t("rows", "行数")
    return t(f"Total {column} of {path} ({op})", f"汇总 {path} 的 {column}（{op}）")


def _helpers_sent(tasks: list[Mapping[str, Any]]) -> str:
    names = [str(task.get("title", "")) for task in tasks]
    return t(
        f"Send {len(names)} helper(s): {'; '.join(names)}",
        f"派出 {len(names)} 个助手：{'；'.join(names)}",
    )


def helpers_done(payload: Mapping[str, Any]) -> str:
    """How a round of helpers ended (design.md 5.27)."""
    each = payload.get("helpers") or []
    done = sum(h.get("status") == "completed" for h in each)
    used = tokens(int(payload.get("tokens_used", 0)))
    return t(
        f"Helpers reported back: {done} of {len(each)} finished · {used} tokens",
        f"助手都回来了：{len(each)} 个里完成 {done} 个 · 用了 {used} Token",
    )


_LABELS: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "list_workspace_files": lambda _a: t("List the workspace files", "查看工作区有哪些文件"),
    "read_workspace_file": _read_label,
    "aggregate_table": _aggregate,
    "count_lines": lambda a: t(
        f"Count lines in {a.get('path', '')} containing “{a.get('contains', '')}”",
        f"统计 {a.get('path', '')} 里含「{a.get('contains', '')}」的行数",
    ),
    "search_workspace": lambda a: t(
        f"Search “{a.get('query', '')}”", f"搜索「{a.get('query', '')}」"
    ),
    "read_artifact": lambda _a: t(
        "Page through an earlier long result", "翻看之前的长结果（下一页）"
    ),
    "propose_file_write": lambda a: t(
        f"Propose writing {a.get('path', '')}", f"提议写入 {a.get('path', '')}"
    ),
    "propose_file_edit": lambda a: t(
        f"Propose editing {a.get('path', '')}", f"提议修改 {a.get('path', '')}"
    ),
    "propose_memory": lambda a: t(
        f"Propose remembering: {str(a.get('content', ''))[:60]}",
        f"提议记住：{str(a.get('content', ''))[:60]}",
    ),
    "recall_memory": lambda a: t(
        f"Look up memory “{a.get('query', '')}”", f"查找记忆「{a.get('query', '')}」"
    ),
    "delegate": lambda a: _helpers_sent(a.get("tasks") or []),
    "propose_skill": lambda a: t(
        f"Propose skill “{a.get('name', '')}”: {str(a.get('title', ''))[:40]}",
        f"提议技能「{a.get('name', '')}」：{str(a.get('title', ''))[:40]}",
    ),
}


def tool_label(name: str, args: Mapping[str, Any]) -> str:
    """One line a person can read: what the agent is doing with which file."""
    if name in _LABELS:
        return _LABELS[name](args)
    if name.startswith("mcp_"):
        tool = name.removeprefix("mcp_")
        return t(f"Call external tool {tool}", f"调用外部工具 {tool}")
    return t(f"Call {name}", f"调用 {name}")


PHASES: dict[str, Callable[[Mapping[str, Any]], str]] = {
    "run.started": lambda p: (
        t("Continue from the checkpoint", "从断点继续")
        if p.get("resumed")
        else t("Start the task", "开始任务")
    ),
    "model.requested": lambda p: t(
        f"Ask the model (call {p.get('call', '?')})", f"请求模型（第 {p.get('call', '?')} 次）"
    ),
    "run.completed": lambda _p: t("Task done", "任务已完成"),
    "run.failed": lambda _p: t("Task failed", "任务失败"),
    "budget.exceeded": lambda _p: t("Over budget, stopped", "超出预算，已停止"),
    "approval.requested": lambda p: t(
        f"Waiting for you to approve {len(p.get('action_ids', []))} file change(s)",
        f"等待你批准 {len(p.get('action_ids', []))} 处文件修改",
    ),
}
_RESOLVED = {
    "verified": ("Written and checked", "已写入并核对"),
    "rejected": ("You rejected the change", "你拒绝了修改"),
    "stale": ("Not written (the file changed after the proposal)", "没写入（文件在提议后变了）"),
    "failed": ("Write failed", "写入失败"),
    "proposed": ("Not decided yet, not written", "还没决定，未写入"),
}


def resolved(status: str, path: str) -> str:
    said = t(*_RESOLVED[status]) if status in _RESOLVED else status
    return t(f"{said}: {path}", f"{said}：{path}")


def skills_line(payload: Mapping[str, Any]) -> str:
    parts = []
    names = [str(s.get("name", "")) for s in payload.get("skills", [])]
    if names:
        parts.append(t(f"Skills: {', '.join(names)}", f"带上技能：{'、'.join(names)}"))
    if payload.get("rules"):
        rules = payload["rules"]
        parts.append(
            t(f"Following project rules ({', '.join(rules)})", f"按项目规则（{'、'.join(rules)}）")
        )
    modes = {
        "work": ("change-files", "改文件"),
        "research": ("research", "查证"),
        "docs": ("docs", "写文档"),
    }
    mode = modes.get(str(payload.get("mode")))
    if mode:
        parts.insert(0, t(f"{mode[0]} mode", f"{mode[1]}模式"))
    return t("; ", "；").join(parts)


def tokens(value: int) -> str:
    return f"{value / 1000:.1f}k" if value >= 1000 else str(value)


def summary(status: str, counters: Mapping[str, int], seconds: float) -> str:
    """The grey line under an answer: calls, tokens (and cache share), time."""
    heads = {"completed": ("✓ Done", "✓ 完成"), "budget_exceeded": ("! Over budget", "! 超出预算")}
    head = t(*heads.get(status, ("✗ Failed", "✗ 失败")))
    used = counters.get("input_tokens", 0)
    cached = counters.get("cached_input_tokens", 0)
    share = (
        t(f", {cached * 100 // used}% cached", f"，缓存命中 {cached * 100 // used}%")
        if used
        else ""
    )
    models, tools = counters.get("model_calls", 0), counters.get("tool_calls", 0)
    out = tokens(counters.get("output_tokens", 0))
    lent = tokens(counters.get("helper_tokens", 0))  # apart: the rest is the task's own
    helped = "" if lent == "0" else t(f" · helpers {lent} tokens", f" · 助手 {lent} Token")
    return t(
        f"{head} · model {models} calls · tools {tools} calls"
        f" · input {tokens(used)} tokens{share} · output {out}{helped} · {seconds:.1f} s",
        f"{head} · 模型 {models} 次 · 工具 {tools} 次"
        f" · 输入 {tokens(used)} Token{share} · 输出 {out}{helped} · {seconds:.1f} 秒",
    )


def context_lines(share: float, last_input: int, limit: int, turns: int) -> tuple[str, list[str]]:
    """(health, detail lines) for the context meter."""
    health = (
        t("plenty of room", "空间充足")
        if share < 0.5
        else t("over half used", "用了一半以上")
        if share < 0.85
        else t("nearly full", "接近上限")
    )
    return health, [
        t(
            f"  latest request {tokens(last_input)} / {tokens(limit)} tokens",
            f"  最近一次请求 {tokens(last_input)} / {tokens(limit)} Token",
        ),
        t(
            f"  the conversation keeps {turns} turns (at most 8, questions and answers only)",
            f"  对话里记着 {turns} 轮问答（最多 8 轮，只带问题和回答）",
        ),
        t(
            "  when nearly full, old read-only tool results are folded away;"
            " the agent reads them again if needed",
            "  快满时安全网会收起旧的只读工具结果，需要时 Agent 会重新读取",
        ),
    ]
