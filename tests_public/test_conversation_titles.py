"""A conversation is named after its first question, shortened without breaking a word."""

import pytest

from taw.adapters.conversations import TITLE_CHARS, title_from


@pytest.mark.parametrize(
    ("question", "title"),
    [
        ("Fix the bug", "Fix the bug"),
        ("  Fix\n  the   bug ", "Fix the bug"),
        ("a" * 40, "a" * 40),
        (
            "apply_discount takes far too much off. Find the cause and fix it.",
            "apply_discount takes far too much off…",
        ),
        (
            "Look at this project from three sides, each on its own: totals, tests, inputs.",
            "Look at this project from three sides…",
        ),
        # Written without spaces: cut at any character, but not inside an English word.
        ("字" * 50, "字" * 39 + "…"),
        ("请" * 33 + "看 README.md 的安装说明", "请" * 33 + "看…"),
        # One long word (a path, a link) has no better place to cut.
        ("https://example.com/" + "x" * 60, "https://example.com/" + "x" * 19 + "…"),
        ("", ""),
    ],
)
def test_a_title_is_cut_between_words(question: str, title: str) -> None:
    assert title_from(question) == title
    assert len(title_from(question)) <= TITLE_CHARS
