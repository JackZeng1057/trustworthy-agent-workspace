"""Tools shown only when a task needs them (TAW's on-demand disclosure, agent.md 9.39).

Every offered tool's definition rides on every model call. Writing files, keeping
notes, saving skills and running commands are needed by few tasks, yet their four
definitions were about two thirds of a small task's tool text. A group is shown from
the start when the request plainly asks for it; otherwise the model sees one short
`more_tools` tool and unlocks the group with a single call when it turns out to
need it. Calling a hidden tool by name unlocks its group too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext
from taw.tools.memory_tools import PROPOSE_MEMORY
from taw.tools.shell_tool import RUN_SHELL
from taw.tools.skill_tools import PROPOSE_SKILL
from taw.tools.test_tool import RUN_TESTS

MORE_TOOLS = "more_tools"
Group = Literal["edit", "memory", "skill", "shell"]
GROUPS: dict[str, tuple[str, ...]] = {
    "edit": ACTION_TOOLS,
    "memory": (PROPOSE_MEMORY,),
    "skill": (PROPOSE_SKILL,),
    "shell": (RUN_SHELL, RUN_TESTS),
}
# Words that show a request needs the group, in the languages TAW is tested with.
# A miss costs one `more_tools` call; a false hit costs what showing it always did.
_ASCII = r"(?<![a-z])({})"
_EDIT_WORDS = (
    r"write|save|creat|edit|modif|chang|fix|updat|renam|replac|delet|remov|add\b|refactor|"
    r"implement|patch|generat"
)
_SHELL_WORDS = (
    r"run\b|test|pytest|build|compil|install|execut|command|shell|script|npm|pip\b|make\b"
)
INTENT: dict[str, re.Pattern[str]] = {
    "edit": re.compile(
        "写|寫|保存|存成|存为|存到|另存|修改|修好|改名|改成|改为|改一下|更改|创建|新建|新增|增加|实现|生成|删除|删掉|替换|"
        "重命名|修复|修正|补上|添加|导出|輸出|書い|書き|作成|変更|追加|削除|लिख|सहेज|बदल|"
        # agent.md 9.54: "加一行注释" hid the edit tools; a 3B model then claimed a change.
        "加上|加一|加个|加入|加进|插入|改掉|去掉|移除|调整|" + _ASCII.format(_EDIT_WORDS),
        re.IGNORECASE,
    ),
    "memory": re.compile(
        "记住|记下|記住|以后|下次|往后|偏好|覚え|今後|याद|"
        + _ASCII.format(r"remember|from now on|next time|prefer"),
        re.IGNORECASE,
    ),
    "skill": re.compile(
        "技能|流程|工作流|套路|手順|スキル|" + _ASCII.format(r"skill|workflow|procedure|playbook"),
        re.IGNORECASE,
    ),
    "shell": re.compile(
        "运行|執行|执行|跑一下|测试|編譯|编译|构建|安装|命令|终端|脚本|実行|テスト|चला|"
        + _ASCII.format(_SHELL_WORDS),
        re.IGNORECASE,
    ),
}
_GROUP_TEXT = {
    "edit": "edit = create or change workspace files (with approval)",
    "memory": "memory = keep a note for later tasks",
    "skill": "skill = save a reusable workflow",
    "shell": "shell = run commands in a sandbox",
}


@dataclass
class Disclosure:
    active: list[str]
    deferred: dict[str, list[str]] = field(default_factory=dict)


def disclose(offered: list[str], request: str) -> Disclosure:
    """Split the tools a task may use into those shown now and groups held back."""
    shown, held = list(offered), {}
    for group, names in GROUPS.items():
        present = [name for name in names if name in shown]
        if present and not INTENT[group].search(request):
            held[group] = present
            shown = [name for name in shown if name not in present]
    return Disclosure([*shown, MORE_TOOLS] if held else shown, held)


def unlock(group: str, active: list[str], deferred: dict[str, list[str]]) -> dict[str, Any]:
    """Move `group` into the shown tools (in place); what to tell the model."""
    names = deferred.pop(group, None)
    if names is None:
        available = sorted(deferred) or "none"
        raise ToolFailure(f"No hidden '{group}' tools in this task (still hidden: {available})")
    active.extend(name for name in names if name not in active)
    if not deferred and MORE_TOOLS in active:
        active.remove(MORE_TOOLS)
    return {"unlocked": group, "tools": names, "note": "They are available from your next call."}


def group_of(name: str, deferred: dict[str, list[str]]) -> str | None:
    return next((group for group, names in deferred.items() if name in names), None)


class MoreToolsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group: Group


def _input_for(groups: list[str]) -> type[BaseModel]:
    """`group` may name only groups this runtime has: with "shell" listed but no sandbox,
    the model asked for it on 5 of 6 code tasks, a wasted call each time."""
    if not groups:
        return MoreToolsInput
    only = Field(json_schema_extra={"enum": list(groups)})
    return create_model("MoreToolsInput", __config__=ConfigDict(extra="forbid"),
                        group=(str, only))  # fmt: skip


def _handled_by_the_tools_node(_args: BaseModel, _context: ToolContext) -> Any:
    raise ToolFailure("more_tools is handled by the run itself")


def register_more_tools(catalog: ToolCatalog) -> None:
    """Register after the grouped tools: only groups this runtime has are described, so the
    model never asks for one that cannot come (no sandbox: no shell)."""
    have = set(catalog.names())
    groups = [group for group in GROUPS if have & set(GROUPS[group])]
    description = ("Show tools this task does not have yet: "
                   + "; ".join(_GROUP_TEXT[group] for group in groups) + ".")  # fmt: skip
    manifest = ToolManifest(name=MORE_TOOLS, description=description, side_effect="none",
                            idempotent=False)  # fmt: skip
    catalog.register(RegisteredTool(manifest, _input_for(groups), _handled_by_the_tools_node))
