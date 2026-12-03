"""How an answer check reads to a person, in the terminal and on the page (design.md 5.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

PROBLEMS = {
    "missing_file": "工作区里没有这个文件",
    "out_of_range": "行号超出文件长度",
    "quote_mismatch": "引用的原文不在这几行里",
    "not_read": "本次任务没读过这几行",
    "unread_file": "这次对话没打开过这个文件",
}


FAILURES = {"is empty": "回答是空的"}


def checked(payload: Mapping[str, Any]) -> tuple[str, str]:
    """(kind, text) for an `answer.checked` event: what passed, what did not (design.md 5.11)."""
    parts, kind = [], "tool"
    failures = payload.get("output_failures") or []
    if failures:
        said = (FAILURES.get(f, f) for f in failures)
        parts.append(f"输出检查没通过：{'；'.join(said)}")
        kind = "failed"
    cites = payload.get("citations") or []
    bad = [c for c in cites if c.get("problem")]
    if cites and not bad:
        parts.append(f"引用核对：{len(cites)} 处都对上了")
    elif bad:
        listed = "；".join(
            f"{c['label']} {PROBLEMS.get(c['problem'], c['problem'])}" for c in bad[:3]
        )
        more = f" 等 {len(bad)} 处" if len(bad) > 3 else ""
        parts.append(f"引用核对：{len(cites)} 处，{len(cites) - len(bad)} 处对上；{listed}{more}")
        if any(c["problem"] != "not_read" for c in bad):
            kind = "failed"
        elif kind == "tool":
            kind = "memory"
    if payload.get("retry"):
        parts.append("已让模型改一次")
    elif not cites and not failures:
        parts.append("输出检查通过")
    return kind, "；".join(parts)
