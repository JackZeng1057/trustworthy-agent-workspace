"""Which requests show the file-change tools from the start (agent.md 9.39, 9.54)."""

from __future__ import annotations

import pytest

from taw.tools.action_tools import ACTION_TOOLS
from taw.tools.disclosure import MORE_TOOLS, disclose

OFFERED = ["read_workspace_file", *ACTION_TOOLS]


@pytest.mark.parametrize(
    "request_text",
    ["在 TAX_RATE 上方加一行注释", "给 Line 加上校验", "加个参数", "把这段插入到开头",
     "去掉没用的 import", "移除旧接口", "调整一下缩进", "修改 README", "fix the typo"],
)  # fmt: skip
def test_an_edit_request_sees_the_write_tools(request_text: str) -> None:
    shown = disclose(OFFERED, request_text).active
    assert set(ACTION_TOOLS) <= set(shown) and MORE_TOOLS not in shown


@pytest.mark.parametrize(
    "request_text", ["这些金额加起来是多少", "TAX_RATE 在哪里定义", "解释一下这个函数"]
)
def test_a_question_keeps_them_behind_more_tools(request_text: str) -> None:
    shown = disclose(OFFERED, request_text).active
    assert not set(ACTION_TOOLS) & set(shown) and MORE_TOOLS in shown
