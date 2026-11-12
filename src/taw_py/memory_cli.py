"""`taw memory ...`: review and manage notes outside a conversation (agent.md 5.7).

For tasks started with `taw -p --memory`: what they proposed waits here.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from taw_py.chat_memory import KINDS, kind_of
from taw_py.domain.memory import USER_SCOPE, MemoryDraft, MemoryRefused, workspace_scope
from taw_py.memory.service import MemoryService
from taw_py.runtime import open_runtime


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taw memory", description="Review and manage memory")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Active notes and proposals waiting for a decision")
    for name, text in (
        ("approve", "Make a proposed note take effect"),
        ("reject", "Decline a proposed note"),
        ("forget", "Revoke an active note"),
    ):
        commands.add_parser(name, help=text).add_argument("id")
    add = commands.add_parser("add", help="Write a note yourself; it takes effect at once")
    add.add_argument("text")
    add.add_argument("--kind", default="procedural", help="procedural, semantic or episodic")
    add.add_argument("--workspace", help="Only for this workspace (default: everywhere)")
    return parser


def _list(memory: MemoryService) -> None:
    for item in memory.memories():
        if item.status == "active":
            print(f"{item.id[:8]}  {KINDS[item.kind]}  {item.scope}  {item.content}")
    for proposal in memory.proposals(status="proposed"):
        draft = proposal.draft
        print(f"{proposal.id[:8]}  待定·{KINDS[draft.kind]}  {draft.scope}  {draft.content}"
              f"  （来源：{draft.source}）")  # fmt: skip


def _proposal_id(memory: MemoryService, prefix: str) -> tuple[str, str]:
    matches = [p for p in memory.proposals(status="proposed") if p.id.startswith(prefix)]
    if len(matches) != 1:
        raise MemoryRefused("not_found", f"No single waiting proposal starts with {prefix!r}")
    return matches[0].id, matches[0].proposal_hash


def _run(memory: MemoryService, args: argparse.Namespace, actor: str) -> None:
    if args.command == "list":
        _list(memory)
    elif args.command == "approve":
        saved = memory.approve(*_proposal_id(memory, args.id), actor)
        print("已记住：", saved.content)
    elif args.command == "reject":
        memory.reject(_proposal_id(memory, args.id)[0], actor)
        print("没有记。")
    elif args.command == "forget":
        matches = [
            m for m in memory.memories() if m.status == "active" and m.id.startswith(args.id)
        ]
        if len(matches) != 1:
            raise MemoryRefused("not_found", f"No single active note starts with {args.id!r}")
        print("已忘掉：", memory.revoke(matches[0].id, actor).content)
    else:
        kind = kind_of(args.kind)
        if kind is None:
            raise MemoryRefused("invalid", "--kind must be procedural, semantic or episodic")
        root = str(Path(args.workspace).resolve(strict=True)) if args.workspace else None
        scope = workspace_scope(root) if root else USER_SCOPE
        draft = MemoryDraft(kind=kind, scope=scope, content=args.text, source="user said")
        print("已记住：", memory.remember(draft, actor).content)


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    runtime = open_runtime()
    try:
        _run(runtime.memory, args, runtime.actor)
    except (MemoryRefused, ValueError, OSError) as error:
        print(f"没有执行：{error}", file=sys.stderr)
        return 1
    finally:
        runtime.close()
    return 0
