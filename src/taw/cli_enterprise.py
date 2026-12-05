"""`taw enterprise status | decide 权限 [资源] | token` (design.md 5.22.1, TAW `agent enterprise`).

Reads the enterprise file and the decision ledger directly, without starting
models or MCP servers. `decide` is a dry run for the terminal's member and is
not recorded; `token` prints a fresh token once, with the hash to put in the file.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from taw.adapters.enterprise_file import enterprise_path, load_enterprise, new_token
from taw.adapters.enterprise_store import SqliteDecisionStore
from taw.cli_audit import audit
from taw.cli_industry import pack, pack_usage
from taw.cli_probe import padded
from taw.domain.enterprise import PERMISSIONS
from taw.enterprise.service import Enterprise
from taw.i18n import t
from taw.runtime_settings import home_dir

_CODES = {
    "allowed": ("allowed", "允许"),
    "unknown_member": ("not a listed member", "不是在册成员"),
    "permission_denied": ("the role lacks this permission", "角色没有这项权限"),
    "policy_denied": ("the organization's policy does not allow it", "组织策略不允许"),
    "task_budget_exceeded": ("budget above the limit", "预算超过上限"),
}


def usage() -> str:
    return (
        t(
            "taw enterprise status | decide PERMISSION [RESOURCE] | token\n"
            "       taw enterprise audit export ABSOLUTE_PATH [--since DATE] | audit verify PATH\n",
            "taw enterprise status | decide 权限 [资源] | token\n"
            "       taw enterprise audit export 绝对路径 [--since 日期] | audit verify 路径\n",
        )
        + f"       {pack_usage()}"
    )


def enterprise(argv: list[str]) -> int:
    command, rest = (argv[0], argv[1:]) if argv else ("status", [])
    if command == "audit":
        return audit(rest)
    if command == "pack":
        return pack(rest)
    if command == "token" and not rest:
        token, digest = new_token()
        print(
            t(
                f"New token (shown this once only; give it to the member): {token}",
                f"新口令（只显示这一次，交给本人）：{token}",
            )
        )
        print(
            t("Write into that member in enterprise.json: ", "写进 enterprise.json 该成员的：")
            + f'"token_sha256": "{digest}"'
        )
        return 0
    if command not in {"status", "decide"} or (command == "decide" and not 1 <= len(rest) <= 2):
        listed = ", ".join(PERMISSIONS)
        print(f"usage: {usage()}\n" + t("permissions: ", "权限：") + listed, file=sys.stderr)
        return 2
    home = home_dir()
    file = load_enterprise(home)
    if file is None:
        where = enterprise_path(home)
        print(
            t(
                f"Enterprise features are off (no {where}): single-person mode.",
                f"企业功能未开启（没有 {where}），现在是单人模式。",
            )
        )
        return 0
    gate = Enterprise(file, SqliteDecisionStore(home / "taw.sqlite"))
    try:
        return _status(gate) if command == "status" else _decide(gate, rest)
    finally:
        gate.close()


def _status(gate: Enterprise) -> int:
    for label, value in _status_rows(gate.status(gate.local_actor)):
        print(f"{padded(t(*label), 12)}{value}")
    return 0


def _status_rows(found: dict[str, Any]) -> list[tuple[tuple[str, str], str]]:
    """(label pair, value) for each line of `taw enterprise status`."""
    you, policy = found["you"], found["policy"]
    sep, none = t(", ", "、"), t("none", "无")
    servers = sep.join(policy["allowed_mcp_servers"]) or none
    packs = (
        t("all built-in packs", "全部内置包")
        if policy["allowed_packs"] is None
        else sep.join(policy["allowed_packs"])
    )
    industries = sep.join(policy["allowed_industries"]) or t(
        "none (no industry packs)", "无（不用行业包）"
    )
    members, counts = found["members"], found["decisions"]
    network = t("allowed", "允许") if policy["external_network"] else t("not allowed", "不允许")
    return [
        (
            ("Organization", "组织"),
            t(f"{found['organization']} (deny by default)", f"{found['organization']}（默认拒绝）"),
        ),
        (
            ("This machine", "本机身份"),
            t(f"{you['id']}, roles ", f"{you['id']}，角色 ") + sep.join(you["roles"]),
        ),
        (("Permissions", "权限"), sep.join(you["permissions"])),
        (
            ("Members", "成员"),
            t(
                f"{members['active']} active, {members['disabled']} disabled",
                f"在用 {members['active']} 人，停用 {members['disabled']} 人",
            ),
        ),
        (("MCP servers", "MCP 服务"), servers),
        (("Packs", "能力包"), packs),
        (("Industries", "行业"), industries),
        (("Network", "联网"), network),
        (
            ("Data class", "数据密级"),
            t("up to ", "最高到 ") + policy["allowed_data_classifications"][-1],
        ),
        (("Task limit", "任务上限"), json.dumps(policy["max_task_budget"], ensure_ascii=False)),
        (
            ("Decisions", "已记判定"),
            t(
                f"{counts['total']} recorded, {counts['denied']} denied",
                f"{counts['total']} 次，其中拒绝 {counts['denied']} 次",
            ),
        ),
    ]


def _decide(gate: Enterprise, rest: list[str]) -> int:
    permission = rest[0]
    if permission not in PERMISSIONS:
        listed = ", ".join(PERMISSIONS)
        print(
            t(
                f"No such permission: {permission}. Choose from: {listed}",
                f"没有这项权限：{permission}。可选：{listed}",
            ),
            file=sys.stderr,
        )
        return 2
    resource = rest[1] if len(rest) > 1 else "-"
    decision = gate.check(gate.local_actor, permission, resource, record=False)
    reason = t(f" ({decision.reason})", f"（{decision.reason}）") if decision.reason else ""
    said = t(*_CODES[decision.code])
    print(f"{decision.principal} · {permission} · {resource}{t(': ', '：')}{said}{reason}")
    return 0 if decision.allowed else 1
