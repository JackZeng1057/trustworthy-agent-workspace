"""`taw enterprise audit export 绝对路径 [--since 日期] | verify 路径` (design.md 5.22.2).

Works with enterprise features on or off; when on, the terminal's member needs
`audit:read`, and that check is itself recorded (it shows up in the next export).
"""

from __future__ import annotations

import sys
from pathlib import Path

from taw.adapters.audit_file import AuditFileError, export, verify_file
from taw.adapters.audit_source import read_audit
from taw.adapters.enterprise_file import load_enterprise
from taw.adapters.enterprise_store import SqliteDecisionStore
from taw.domain.audit import LOCAL_ORGANIZATION, AuditBroken, since_of
from taw.enterprise.service import Enterprise, EnterpriseDenied
from taw.i18n import t
from taw.runtime_settings import home_dir

USAGE = (
    "taw enterprise audit export ABSOLUTE_PATH [--since 2026-11-01] | verify PATH",
    "taw enterprise audit export 绝对路径 [--since 2026-11-01] | verify 路径",
)


def audit(argv: list[str]) -> int:
    try:
        if argv[:1] == ["verify"] and len(argv) == 2:
            return _verify(Path(argv[1]).expanduser())
        if argv[:1] == ["export"] and len(argv) in {2, 4} and argv[2:3] in ([], ["--since"]):
            since = since_of(argv[3]) if len(argv) == 4 else 0.0
            return _export(Path(argv[1]).expanduser(), since)
    except EnterpriseDenied:
        raise  # reported by `taw` itself, exit code 1, like every other refusal
    except (AuditFileError, ValueError, OSError) as error:
        print(t(f"Not exported: {error}", f"没有导出：{error}"), file=sys.stderr)
        return 2
    print(f"usage: {t(*USAGE)}", file=sys.stderr)
    return 2


def organization_for_export(home: Path) -> str:
    """Check the terminal's member may read the audit; the organization name to stamp."""
    file = load_enterprise(home)
    if file is None:
        return LOCAL_ORGANIZATION
    gate = Enterprise(file, SqliteDecisionStore(home / "taw.sqlite"))
    try:
        gate.require(gate.local_actor, "audit:read", "audit:export")
        return gate.config.organization
    finally:
        gate.close()


def _export(path: Path, since: float) -> int:
    home = home_dir()
    organization = organization_for_export(home)
    done = export(path, read_audit(home / "taw.sqlite", since), organization)
    tail = done.tail
    first, last = tail.first_at or "—", tail.last_at or "—"
    print(
        t(
            f"Appended {done.appended}; the file holds {tail.count} ({first} to {last}).",
            f"追加 {done.appended} 条，文件里共 {tail.count} 条（{first} 到 {last}）。",
        )
    )
    print(
        t(
            f"Hash of the last line: {tail.last_hash} (keep a copy: it shows if the end is cut)",
            f"最后一行的哈希：{tail.last_hash}（另存一份，可查出末尾被截掉）",
        )
    )
    return 0


def _verify(path: Path) -> int:
    try:
        tail = verify_file(path)
    except AuditBroken as error:
        print(t(f"The chain is broken: {error}", f"链断了：{error}"), file=sys.stderr)
        return 1
    first, last = tail.first_at or "—", tail.last_at or "—"
    print(
        t(
            f"Intact: {tail.count} entries ({first} to {last}).",
            f"完整：{tail.count} 条（{first} 到 {last}）。",
        )
    )
    print(t("Hash of the last line: ", "最后一行的哈希：") + tail.last_hash)
    return 0
