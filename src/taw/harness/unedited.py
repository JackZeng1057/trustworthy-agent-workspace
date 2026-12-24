"""A change asked for but never proposed is sent back once (design.md 9.79).

Seen with qwen-plus on SWE-bench (design.md 9.77): asked to fix an issue, with the edit
tools offered from the start, it searched, explained the fix (sometimes with the code
written out) and stopped without calling `propose_file_edit` in 9 of 17 tasks. Nothing
was changed, yet the task counted as completed. The same tasks on DeepSeek almost always
ended in a proposal.

So when the request asks for a change (the work mode, or the words that show the edit
tools) and the task made no proposal, the answer goes back once: make the change, or say
in a sentence why none is needed. It goes back only once, since a question can use those
words too ("what would fixing this change?").

When none is needed the first answer is the real one, so it is kept with that sentence below
it (design.md 9.84): asked in the work mode to list a file's rules and change nothing, a task
listed them, was sent back, and ended with only "no edit needed".
"""

from __future__ import annotations

import re
from typing import Any

from taw.domain.checks import check_output
from taw.domain.contract import TaskContract
from taw.domain.messages import assistant, user
from taw.harness.escalation import escalate
from taw.harness.state import AgentState, RunDeps
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.disclosure import INTENT
from taw.tools.skill_tools import PROPOSE_SKILL

UNEDITED = "proposed no change"  # the output failure recorded in `answer.checked`
UNEDITED_NOTE = (
    "[automatic check] The request asks for a change to the files, but you have not proposed "
    "one, so nothing was changed. If a change is needed, make it now with propose_file_edit "
    "(or propose_file_write for a new file); the person approves it before anything is "
    "written, and your final answer then replaces this one. If no change is needed, say so in "
    "one sentence and why, without repeating this answer: it is kept and shown above it."
)


# The words that show the edit tools are loose on purpose: showing them too often is cheap.
# Sending an answer back costs a model call, so two kinds of match do not count here
# (design.md 9.86). Asking about the text: "what does line 2 say" (写了什么).
_ASKED_ABOUT = re.compile(
    "(?:修改|更改|调整|新增|增加|删除|替换|写)了(?=什么|啥|哪|多少|几)|写[着过的]|怎么写"
)
# Writing with no file or code in sight: "write this week's report" is answered in the chat.
_WRITING = re.compile("写|寫|生成|書い|書き|作成|लिख|(?<![a-z])(?:write|generat)", re.IGNORECASE)
_FILE_NAMED = re.compile(
    r"[\w-]+\.[a-z][a-z0-9]{0,5}(?![a-z0-9])|[\w-]+/[\w-]+|"
    "文件|檔案|代码|程式|程序|脚本|函数|接口|模块|组件|页面|测试|ファイル|コード|फ़ाइल|फाइल|कोड|"
    r"(?<![a-z])(?:files?|code|scripts?|functions?|class|modules?|tests?|readme|pages?|program)"
    r"(?![a-z])",
    re.IGNORECASE,
)


def wants_change(request: str) -> bool:
    """True when the request asks to change files, not only to be told or written something."""
    text = _ASKED_ABOUT.sub(" ", request)
    if not _FILE_NAMED.search(text):
        text = _WRITING.sub(" ", text)
    return INTENT["edit"].search(text) is not None


def asked_but_unedited(state: AgentState, deps: RunDeps, contract: TaskContract) -> bool:
    """True when this answer should go back: a change was asked for and none was proposed."""
    held = [name for names in state.get("deferred_tools", {}).values() for name in names]
    offered = {*state.get("active_tools", []), *held}  # a held-back tool unlocks when called
    if state.get("unedited_sent") or not set(ACTION_TOOLS) & offered:
        return False
    if contract.mode != "work" and not wants_change(contract.objective):
        return False
    return not _proposed(state, deps)


def _proposed(state: AgentState, deps: RunDeps) -> bool:
    """A file change was proposed, or a skill: "change the report format" may mean either."""
    return any(
        event.type == "tool.called" and event.payload.get("name") in (*ACTION_TOOLS, PROPOSE_SKILL)
        for event in deps.store.events(state["task_id"])
    )


def send_back(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    """The state change that sends the answer back with the note."""
    return {
        "messages": [*state["messages"], user(UNEDITED_NOTE)],
        "unedited_sent": True,
        "unedited_answer": state["messages"][-1].get("content") or "",
        "check_retry": True,
        **escalate(state, deps, "no change proposed"),
    }


def keep_answer(state: AgentState, deps: RunDeps, contract: TaskContract) -> dict[str, Any]:
    """After a reply to the note: put the answer that was sent back above it, unless a change
    was proposed after all. {} when nothing was sent back."""
    earlier = state.get("unedited_answer")
    if not earlier:
        return {}
    said = state["messages"][-1].get("content") or ""
    if _proposed(state, deps) or earlier.strip() in said:
        return {"unedited_answer": ""}
    whole = f"{earlier.rstrip()}\n\n{said}"
    if contract.output_checks:  # an exact format holds one answer, not two
        whole = said if check_output(earlier, contract.output_checks) else earlier
    return {"messages": [*state["messages"][:-1], assistant(whole)], "unedited_answer": ""}
