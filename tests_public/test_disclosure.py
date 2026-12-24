"""Which requests show the file-change tools from the start (design.md 9.39, 9.54)."""

from __future__ import annotations

import pytest

from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.disclosure import MORE_TOOLS, disclose, unlock
from taw.tools.shell_tool import RUN_SHELL
from taw.tools.test_tool import RUN_TESTS

OFFERED = ["read_workspace_file", *ACTION_TOOLS]


@pytest.mark.parametrize(
    "request_text",
    [
        "在 TAX_RATE 上方加一行注释",
        "给 Line 加上校验",
        "加个参数",
        "把这段插入到开头",
        "去掉没用的 import",
        "移除旧接口",
        "调整一下缩进",
        "修改 README",
        "fix the typo",
    ],
)
def test_an_edit_request_sees_the_write_tools(request_text: str) -> None:
    shown = disclose(OFFERED, request_text).active
    assert set(ACTION_TOOLS) <= set(shown) and MORE_TOOLS not in shown


@pytest.mark.parametrize(
    "request_text", ["这些金额加起来是多少", "TAX_RATE 在哪里定义", "解释一下这个函数"]
)
def test_a_question_keeps_them_behind_more_tools(request_text: str) -> None:
    shown = disclose(OFFERED, request_text).active
    assert not set(ACTION_TOOLS) & set(shown) and MORE_TOOLS in shown


SERVERS = {"github": ("mcp_github_create_issue", "mcp_github_list_prs")}
WITH_MCP = ["read_workspace_file", *SERVERS["github"]]


@pytest.mark.parametrize("request_text", ["在 GitHub 上开个 issue", "list my GITHUB PRs"])
def test_a_request_naming_an_mcp_server_sees_its_tools(request_text: str) -> None:
    shown = disclose(WITH_MCP, request_text, SERVERS)
    assert set(SERVERS["github"]) <= set(shown.active) and MORE_TOOLS not in shown.active


def test_other_requests_keep_a_big_mcp_server_behind_more_tools() -> None:
    shown = disclose(WITH_MCP, "TAX_RATE 在哪里定义", SERVERS)
    assert shown.active == ["read_workspace_file", MORE_TOOLS]
    assert shown.deferred == {"mcp_github": list(SERVERS["github"])}
    assert disclose(
        WITH_MCP, "the githubber said", SERVERS
    ).deferred  # a longer word is not the name


def test_more_tools_names_only_what_this_task_holds_back() -> None:
    from taw.tools.disclosure import offered_specs  # noqa: PLC0415
    from taw.tools.setup import build_catalog  # noqa: PLC0415

    catalog, *_ = build_catalog(lambda _key: "")
    held = {"mcp_github": list(SERVERS["github"])}
    (spec,) = [s for s in offered_specs(catalog, [MORE_TOOLS], held) if s.name == MORE_TOOLS]
    assert "mcp_github = MCP server github (2 tools: create_issue, list_prs)" in spec.description
    assert "edit =" not in spec.description  # not held in this task, so not offered
    assert spec.parameters["properties"]["group"]["enum"] == ["mcp_github"]


COMMANDS = {RUN_SHELL, RUN_TESTS}
WITH_COMMANDS = [*OFFERED, RUN_SHELL, RUN_TESTS]


def test_commands_come_with_file_changes_so_the_list_does_not_change_midway() -> None:
    assert set(disclose(WITH_COMMANDS, "修改 README").active) >= COMMANDS
    held = disclose(WITH_COMMANDS, "解释一下这个函数")
    assert not COMMANDS & set(held.active)  # a question still starts with the short list
    assert set(unlock("edit", held.active, held.deferred)["tools"]) == {*ACTION_TOOLS, *COMMANDS}
    assert held.deferred == {} and MORE_TOOLS not in held.active  # one change, not two


def test_a_read_only_task_is_not_shown_commands_for_an_edit_word() -> None:
    shown = disclose(["read_workspace_file", RUN_SHELL], "修改 README 要注意什么").active
    assert RUN_SHELL not in shown and MORE_TOOLS in shown


def test_tools_the_conversation_used_are_shown_from_the_start() -> None:
    shown = disclose(WITH_COMMANDS, "解释一下这个函数", used=[RUN_SHELL])
    assert set(shown.active) >= COMMANDS and set(shown.deferred) == {"edit"}
    server = disclose(WITH_MCP, "还有别的吗", SERVERS, used=["mcp_github_list_prs"])
    assert set(SERVERS["github"]) <= set(server.active)
