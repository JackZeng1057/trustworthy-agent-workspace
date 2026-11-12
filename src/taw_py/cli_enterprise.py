"""`taw enterprise status | decide 权限 [资源] | token` (agent.md 5.22.1, TAW `agent enterprise`).

Reads the enterprise file and the decision ledger directly, without starting
models or MCP servers. `decide` is a dry run for the terminal's member and is
not recorded; `token` prints a fresh token once, with the hash to put in the file.
"""

from __future__ import annotations

import json
import sys

from taw_py.adapters.enterprise_file import enterprise_path, load_enterprise, new_token
from taw_py.adapters.enterprise_store import SqliteDecisionStore
from taw_py.cli_audit import audit
from taw_py.cli_industry import USAGE as PACK_USAGE
from taw_py.cli_industry import pack
from taw_py.domain.enterprise import PERMISSIONS
from taw_py.enterprise.service import Enterprise
from taw_py.runtime import home_dir

USAGE = (
    "taw enterprise status | decide 权限 [资源] | token\n"
    "       taw enterprise audit export 绝对路径 [--since 日期] | audit verify 路径\n"
    f"       {PACK_USAGE}"
)
_CODES = {"allowed": "允许", "unknown_member": "不是在册成员",
          "permission_denied": "角色没有这项权限", "policy_denied": "组织策略不允许",
          "task_budget_exceeded": "预算超过上限"}  # fmt: skip


def enterprise(argv: list[str]) -> int:
    command, rest = (argv[0], argv[1:]) if argv else ("status", [])
    if command == "audit":
        return audit(rest)
    if command == "pack":
        return pack(rest)
    if command == "token" and not rest:
        token, digest = new_token()
        print(f"新口令（只显示这一次，交给本人）：{token}")
        print(f'写进 enterprise.json 该成员的："token_sha256": "{digest}"')
        return 0
    if command not in {"status", "decide"} or (command == "decide" and not 1 <= len(rest) <= 2):
        print(f"usage: {USAGE}\n权限：{', '.join(PERMISSIONS)}", file=sys.stderr)
        return 2
    home = home_dir()
    file = load_enterprise(home)
    if file is None:
        print(f"企业功能未开启（没有 {enterprise_path(home)}），现在是单人模式。")
        return 0
    gate = Enterprise(file, SqliteDecisionStore(home / "taw.sqlite"))
    try:
        return _status(gate) if command == "status" else _decide(gate, rest)
    finally:
        gate.close()


def _status(gate: Enterprise) -> int:
    found = gate.status(gate.local_actor)
    you, policy = found["you"], found["policy"]
    servers = "、".join(policy["allowed_mcp_servers"]) or "无"
    packs = "全部内置包" if policy["allowed_packs"] is None else "、".join(policy["allowed_packs"])
    print(f"组织        {found['organization']}（默认拒绝）")
    print(f"本机身份    {you['id']}，角色 {'、'.join(you['roles'])}")
    print(f"权限        {'、'.join(you['permissions'])}")
    print(
        f"成员        在用 {found['members']['active']} 人，停用 {found['members']['disabled']} 人"
    )
    print(f"MCP 服务    {servers}")
    print(f"能力包      {packs}")
    print(f"行业        {'、'.join(policy['allowed_industries']) or '无（不用行业包）'}")
    print(f"联网        {'允许' if policy['external_network'] else '不允许'}")
    print(f"数据密级    最高到 {policy['allowed_data_classifications'][-1]}")
    print(f"任务上限    {json.dumps(policy['max_task_budget'], ensure_ascii=False)}")
    counts = found["decisions"]
    print(f"已记判定    {counts['total']} 次，其中拒绝 {counts['denied']} 次")
    return 0


def _decide(gate: Enterprise, rest: list[str]) -> int:
    permission = rest[0]
    if permission not in PERMISSIONS:
        print(f"没有这项权限：{permission}。可选：{', '.join(PERMISSIONS)}", file=sys.stderr)
        return 2
    resource = rest[1] if len(rest) > 1 else "-"
    decision = gate.check(gate.local_actor, permission, resource, record=False)
    reason = f"（{decision.reason}）" if decision.reason else ""
    print(f"{decision.principal} · {permission} · {resource}：{_CODES[decision.code]}{reason}")
    return 0 if decision.allowed else 1
