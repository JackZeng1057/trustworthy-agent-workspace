"""Tools shown only when a task needs them (TAW's on-demand disclosure, design.md 9.39).

Every offered tool's definition rides on every model call. Writing files, keeping
notes, saving skills and running commands are needed by few tasks, yet their four
definitions were about two thirds of a small task's tool text. A group is shown from
the start when the request plainly asks for it; otherwise the model sees one short
`more_tools` tool and unlocks the group with a single call when it turns out to
need it. Calling a hidden tool by name unlocks its group too.

MCP servers are grouped the same way, one group per server: a server with many tools
(dozens of definitions, thousands of tokens) rode on every call of every task before.
A server is shown from the start when the request names it, or when its tools are so
few that the extra `more_tools` call would cost more than showing them.

The definitions sit at the very start of a request, so showing a group midway makes a
provider's prefix cache miss everything after them: in a six-question project five
requests were sent again almost whole at full price (design.md 9.85). So groups that go
together come together: commands with file changes, since a change is usually run or
tested next, and whatever earlier questions of the conversation used.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from taw.domain.context import tool_tokens
from taw.domain.messages import ToolSpec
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
        # design.md 9.54: "加一行注释" hid the edit tools; a 3B model then claimed a change.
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


def disclose(
    offered: list[str],
    request: str,
    servers: Mapping[str, tuple[str, ...]] | None = None,
    used: Collection[str] = (),
) -> Disclosure:
    """Split the tools a task may use into those shown now and groups held back.

    `servers`: MCP server -> its tools, only servers big enough to hold back (`mcp_groups`).
    `used`: tools earlier questions of the conversation called; their groups are shown."""
    shown, held = list(offered), {}
    wanted = {group: INTENT[group].search(request) is not None for group in GROUPS}
    wanted |= {server_group(s): named(s, request) for s in servers or {}}
    groups = {**GROUPS, **{server_group(s): names for s, names in (servers or {}).items()}}
    wanted = {group: wanted[group] or _any(names, used) for group, names in groups.items()}
    if wanted["edit"] and _any(GROUPS["edit"], offered):  # not in a read-only task
        wanted["shell"] = True
    for group, names in groups.items():
        present = [name for name in names if name in shown]
        if present and not wanted[group]:
            held[group] = present
            shown = [name for name in shown if name not in present]
    return Disclosure([*shown, MORE_TOOLS] if held else shown, held)


def _any(names: Collection[str], among: Collection[str]) -> bool:
    return any(name in among for name in names)


# Below this many estimated tokens a server's tools are cheaper shown than asked for.
SMALL_SERVER_TOKENS = 300
_SERVER_TOOLS_LISTED = 4


def server_group(server: str) -> str:
    return "mcp_" + re.sub(r"[^a-z0-9_]", "_", server.lower())


def named(server: str, request: str) -> bool:
    """The request names the server: `my-crm` is named by "my crm", "My_CRM" or "mycrm"."""
    words = [re.escape(w) for w in re.split(r"[-_\s]+", server.lower()) if w]
    pattern = r"(?<![a-z0-9])" + r"[-_\s]?".join(words) + r"(?![a-z0-9])"
    return bool(words) and re.search(pattern, request.lower()) is not None


def mcp_groups(catalog: ToolCatalog, owners: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    """Server -> its tools, for the servers worth holding back behind `more_tools`."""
    by_server: dict[str, list[str]] = {}
    for name, server in owners.items():
        by_server.setdefault(server, []).append(name)
    return {
        server: tuple(names)
        for server, names in by_server.items()
        if tool_tokens(catalog.specs(names)) > SMALL_SERVER_TOKENS
    }


def unlock(group: str, active: list[str], deferred: dict[str, list[str]]) -> dict[str, Any]:
    """Move `group` into the shown tools (in place); what to tell the model. Commands come
    with file changes, so the list changes once, not twice."""
    names = deferred.pop(group, None)
    if names is None:
        available = sorted(deferred) or "none"
        raise ToolFailure(f"No hidden '{group}' tools in this task (still hidden: {available})")
    if group == "edit":
        names = [*names, *deferred.pop("shell", [])]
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
    return create_model("MoreToolsInput", __config__=ConfigDict(extra="forbid"), group=(str, only))


def _handled_by_the_tools_node(_args: BaseModel, _context: ToolContext) -> Any:
    raise ToolFailure("more_tools is handled by the run itself")


def register_more_tools(catalog: ToolCatalog) -> None:
    """Register after the grouped tools: only groups this runtime has are described, so the
    model never asks for one that cannot come (no sandbox: no shell). Each task is shown
    its own description instead (`offered_specs`); this one is the fallback."""
    have = set(catalog.names())
    groups = [group for group in GROUPS if have & set(GROUPS[group])]
    description = _describe({group: list(GROUPS[group]) for group in groups})
    manifest = ToolManifest(
        name=MORE_TOOLS, description=description, side_effect="none", idempotent=False
    )
    catalog.register(RegisteredTool(manifest, _input_for(groups), _handled_by_the_tools_node))


def offered_specs(
    catalog: ToolCatalog, active: list[str], deferred: Mapping[str, list[str]]
) -> list[ToolSpec]:
    """The definitions a model call carries. `more_tools` names only the groups this task
    still holds back: with six MCP servers listed, a read-only task was offered servers it
    could never use, and every task paid for all of them (2026-12-01)."""
    specs = catalog.specs(active)
    if MORE_TOOLS not in active or not deferred:
        return specs
    groups = sorted(deferred)
    shown = ToolSpec(
        name=MORE_TOOLS,
        description=_describe(deferred),
        parameters={
            "type": "object",
            "properties": {"group": {"type": "string", "enum": groups}},
            "required": ["group"],
        },
    )
    return [shown if spec.name == MORE_TOOLS else spec for spec in specs]


def _describe(groups: Mapping[str, list[str]]) -> str:
    texts = [
        _GROUP_TEXT.get(group) or _server_text(group, names)
        for group, names in sorted(groups.items())
    ]
    return ("Show tools this task does not have yet: " + "; ".join(texts) + ".")[:2_000]


def _server_text(group: str, names: list[str]) -> str:
    """`mcp_github = MCP server github (40 tools: create_issue, ...)`: enough to choose by."""
    short = [name.removeprefix(group + "_") for name in names[:_SERVER_TOOLS_LISTED]]
    more = ", ..." if len(names) > _SERVER_TOOLS_LISTED else ""
    listed = ", ".join(short) + more
    return f"{group} = MCP server {group.removeprefix('mcp_')} ({len(names)} tools: {listed})"
