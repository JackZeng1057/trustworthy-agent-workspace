"""A request written in Chinese is answered in Chinese (design.md 9.71).

On qwen-plus, every Chinese question in the terminal and on the page came back in
English: the rules and tool results are English, and "in the language of the user's
request" was not enough. The request itself now says which language to answer in.
"""

from __future__ import annotations

from taw.domain.contract import Turn, make_contract
from taw.harness.policy import first_messages, reply_language


def test_the_language_is_told_from_the_request() -> None:
    assert reply_language("这个项目的命令行入口在哪个文件") == "Chinese (简体中文)"
    assert reply_language("a.py 是做什么的") == "Chinese (简体中文)"
    assert reply_language("這個檔案是做什麼的") == "Chinese (繁體中文)"
    assert reply_language("このファイルは何ですか") == "Japanese"
    assert reply_language("이 파일은 무엇입니까") == "Korean"
    assert reply_language("Where is the retry logic?") == ""


def test_only_the_current_request_carries_the_line_and_the_prefix_stays_the_same() -> None:
    earlier = (Turn(question="上一个问题", answer="上一个回答"),)
    chinese = first_messages(make_contract("入口在哪", history=earlier), workspace_ready=True)
    english = first_messages(make_contract("Where is it?", history=earlier), workspace_ready=True)
    assert chinese[-1]["content"].endswith("[Write the answer in Chinese (简体中文).]")
    assert "Write the answer" not in english[-1]["content"]
    assert chinese[:-1] == english[:-1]  # system message and earlier turns: still cached
