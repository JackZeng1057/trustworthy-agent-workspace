"""A change asked for but never proposed is sent back once (design.md 9.79).

Seen with qwen-plus on SWE-bench (design.md 9.77): asked to fix an issue, with the edit
tools offered from the start, it searched, explained the fix (sometimes with the code
written out) and stopped without calling `propose_file_edit` in 9 of 17 tasks. Nothing
was changed, yet the task counted as completed. The same tasks on DeepSeek almost always
ended in a proposal.

So when the request asks for a change (the work mode, or the words that show the edit
tools) and the task made no proposal, the answer goes back once: make the change, or say
in a sentence why none is needed. The second answer stands either way, since a question
can use those words too ("what would fixing this change?").
"""

from __future__ import annotations

from typing import Any

from taw.domain.contract import TaskContract
from taw.domain.messages import user
from taw.harness.escalation import escalate
from taw.harness.state import AgentState, RunDeps
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.disclosure import INTENT

UNEDITED = "proposed no change"  # the output failure recorded in `answer.checked`
UNEDITED_NOTE = (
    "[automatic check] The request asks for a change to the files, but you have not proposed "
    "one, so nothing was changed. If a change is needed, make it now with propose_file_edit "
    "(or propose_file_write for a new file); the person approves it before anything is "
    "written. If no change is needed, say so in one sentence and why."
)


def asked_but_unedited(state: AgentState, deps: RunDeps, contract: TaskContract) -> bool:
    """True when this answer should go back: a change was asked for and none was proposed."""
    held = [name for names in state.get("deferred_tools", {}).values() for name in names]
    offered = {*state.get("active_tools", []), *held}  # a held-back tool unlocks when called
    if state.get("unedited_sent") or not set(ACTION_TOOLS) & offered:
        return False
    if contract.mode != "work" and not INTENT["edit"].search(contract.objective):
        return False
    return not any(
        event.type == "tool.called" and event.payload.get("name") in ACTION_TOOLS
        for event in deps.store.events(state["task_id"])
    )


def send_back(state: AgentState, deps: RunDeps) -> dict[str, Any]:
    """The state change that sends the answer back with the note."""
    return {
        "messages": [*state["messages"], user(UNEDITED_NOTE)],
        "unedited_sent": True,
        "check_retry": True,
        **escalate(state, deps, "no change proposed"),
    }
