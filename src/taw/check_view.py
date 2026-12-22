"""How an answer check reads to a person, in the terminal and on the page (design.md 5.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from taw.i18n import t

PROBLEMS = {
    "missing_file": ("no such file in the workspace", "工作区里没有这个文件"),
    "out_of_range": ("line numbers past the end of the file", "行号超出文件长度"),
    "quote_mismatch": ("the quoted text is not in these lines", "引用的原文不在这几行里"),
    "not_read": ("this task did not read these lines", "本次任务没读过这几行"),
    "unread_file": ("this conversation never opened the file", "这次对话没打开过这个文件"),
}


FAILURES = {
    "is empty": ("the answer is empty", "回答是空的"),
    "proposed no change": ("no change was proposed", "没提出任何修改"),
    "sent no helpers": ("helpers were switched on but none was sent", "开了助手却没有派"),
}


def _said(table: Mapping[str, tuple[str, str]], key: str) -> str:
    return t(*table[key]) if key in table else key


def checked(payload: Mapping[str, Any]) -> tuple[str, str]:
    """(kind, text) for an `answer.checked` event: what passed, what did not (design.md 5.11)."""
    parts, kind = [], "tool"
    sep = t("; ", "；")
    failures = payload.get("output_failures") or []
    if failures:
        said = sep.join(_said(FAILURES, f) for f in failures)
        parts.append(t(f"Output check failed: {said}", f"输出检查没通过：{said}"))
        kind = "failed"
    cites = payload.get("citations") or []
    bad = [c for c in cites if c.get("problem")]
    if cites and not bad:
        n = len(cites)
        parts.append(t(f"Citations: all {n} match", f"引用核对：{n} 处都对上了"))
    elif bad:
        parts.append(_bad_line(cites, bad, sep))
        if any(c["problem"] != "not_read" for c in bad):
            kind = "failed"
        elif kind == "tool":
            kind = "memory"
    if payload.get("retry"):
        parts.append(t("asked the model to fix it once", "已让模型改一次"))
    elif not cites and not failures:
        parts.append(t("Output check passed", "输出检查通过"))
    return kind, sep.join(parts)


def _bad_line(cites: list[Any], bad: list[Any], sep: str) -> str:
    listed = sep.join(f"{c['label']} {_said(PROBLEMS, c['problem'])}" for c in bad[:3])
    n, ok = len(cites), len(cites) - len(bad)
    more = t(f" and {len(bad) - 3} more", f" 等 {len(bad)} 处") if len(bad) > 3 else ""
    return t(
        f"Citations: {n}, {ok} match; {listed}{more}",
        f"引用核对：{n} 处，{ok} 处对上；{listed}{more}",
    )
