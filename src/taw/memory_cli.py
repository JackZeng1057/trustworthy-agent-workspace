"""`taw memory ...`: review and manage notes outside a conversation (design.md 5.7).

For tasks started with `taw -p --memory`: what they proposed waits here.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from taw.chat_memory import kind_label, kind_of
from taw.domain.memory import (
    USER_SCOPE,
    MemoryDraft,
    MemoryProposal,
    MemoryRefused,
    workspace_scope,
)
from taw.i18n import t
from taw.memory.service import MemoryService
from taw.runtime import Runtime, open_runtime

CLASSES = ("public", "internal", "confidential")  # team notes; restricted is never shared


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
    add.add_argument("--team", help="Share with this team (enterprise; members only)")
    add.add_argument(
        "--classification",
        default="internal",
        choices=CLASSES,
        help="With --team: public, internal (default) or confidential",
    )
    return parser


def _list(memory: MemoryService, actor: str) -> None:
    for item in memory.memories():
        if item.status == "active" and memory.visible(actor, item.scope):
            print(
                f"{item.id[:8]}  {kind_label(item.kind)}  {_where(item.scope, item.classification)}"
                f"  {item.content}"
            )
    for proposal in memory.proposals(status="proposed"):
        draft = proposal.draft
        if not memory.visible(actor, draft.scope):
            continue
        where, kind = _where(draft.scope, draft.classification), kind_label(draft.kind)
        print(
            t(
                f"{proposal.id[:8]}  pending·{kind}  {where}  {draft.content}"
                f"  (source: {draft.source})",
                f"{proposal.id[:8]}  待定·{kind}  {where}  {draft.content}"
                f"  （来源：{draft.source}）",
            )
        )


def _where(scope: str, classification: str | None) -> str:
    if not classification:
        return scope
    return t(f"{scope} ({classification})", f"{scope}（{classification}）")


def _proposal_id(memory: MemoryService, prefix: str, actor: str) -> tuple[str, str]:
    matches = [
        p
        for p in memory.proposals(status="proposed")
        if p.id.startswith(prefix) and memory.visible(actor, p.draft.scope)
    ]
    if len(matches) != 1:
        raise MemoryRefused("not_found", f"No single waiting proposal starts with {prefix!r}")
    return matches[0].id, matches[0].proposal_hash


def _run(runtime: Runtime, args: argparse.Namespace) -> None:
    memory, actor = runtime.memory, runtime.actor
    if args.command == "list":
        _list(memory, actor)
    elif args.command == "approve":
        saved = memory.approve(*_proposal_id(memory, args.id, actor), actor)
        print(t("Remembered:", "已记住："), saved.content)
    elif args.command == "reject":
        memory.reject(_proposal_id(memory, args.id, actor)[0], actor)
        print(t("Not remembered.", "没有记。"))
    elif args.command == "forget":
        matches = [
            m
            for m in memory.memories()
            if m.status == "active" and m.id.startswith(args.id) and memory.visible(actor, m.scope)
        ]
        if len(matches) != 1:
            raise MemoryRefused("not_found", f"No single active note starts with {args.id!r}")
        print(t("Forgotten:", "已忘掉："), memory.revoke(matches[0].id, actor).content)
    else:
        _add(runtime, args)


def _add(runtime: Runtime, args: argparse.Namespace) -> None:
    kind = kind_of(args.kind)
    if kind is None:
        raise MemoryRefused("invalid", "--kind must be procedural, semantic or episodic")
    if args.team:  # design.md 5.22.3
        if runtime.enterprise is None:
            raise MemoryRefused("invalid", "Team notes need enterprise features (enterprise.json)")
        draft = MemoryDraft(
            kind=kind,
            scope=runtime.enterprise.config.team_scope(args.team),
            content=args.text,
            source="user said",
            classification=args.classification,
        )
        saved = runtime.memory.share(draft, runtime.actor)
        waiting = isinstance(saved, MemoryProposal)
        said = (
            t(
                "Sent for review by someone on the team who can approve:",
                "已提交，等团队里能批准的人审：",
            )
            if waiting
            else t("Remembered (the team can see it):", "已记住（团队可见）：")
        )
        print(said, args.text)
        return
    root = str(Path(args.workspace).resolve(strict=True)) if args.workspace else None
    scope = workspace_scope(root) if root else USER_SCOPE
    draft = MemoryDraft(kind=kind, scope=scope, content=args.text, source="user said")
    print(t("Remembered:", "已记住："), runtime.memory.remember(draft, runtime.actor).content)


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    runtime = open_runtime()
    try:
        _run(runtime, args)
    except (MemoryRefused, ValueError, OSError) as error:
        print(t(f"Not done: {error}", f"没有执行：{error}"), file=sys.stderr)
        return 1
    finally:
        runtime.close()
    return 0
