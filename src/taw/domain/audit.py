"""Audit records and their hash chain (design.md 5.22.2).

One record per line. Each line's `hash` covers the previous line's hash and
every other field of its own, so changing or removing any earlier line breaks
every later one. A chain cannot show lines cut off its end: keep the last hash
somewhere else to check for that.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from taw.domain.memory import looks_like_secret

VERSION = 1
GENESIS = "0" * 64
REDACTED = "[redacted]"
# Stamped as the organization when enterprise features are off.
LOCAL_ORGANIZATION = "local"

Cursor = tuple[float, str, str]


@dataclass(frozen=True)
class AuditItem:
    """One thing that happened, before it is numbered and chained."""

    ts: float
    source: str
    key: str
    type: str
    subject: str
    actor: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def cursor(self) -> Cursor:
        return (self.ts, self.source, self.key)


class AuditBroken(ValueError):
    """The file is not an intact chain; the message names the first bad line."""


@dataclass(frozen=True)
class Tail:
    """What an intact chain ends with."""

    count: int = 0
    last_hash: str = GENESIS
    cursor: Cursor | None = None
    first_at: str = ""
    last_at: str = ""


def redacted(value: Any) -> Any:
    """`value` with every string that looks like a credential blanked out."""
    if isinstance(value, str):
        return REDACTED if looks_like_secret(value) else value
    if isinstance(value, dict):
        return {key: redacted(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [redacted(item) for item in value]
    return value


def iso(ts: float) -> str:
    when = datetime.fromtimestamp(ts, UTC).isoformat(timespec="milliseconds")
    return when.replace("+00:00", "Z")


def _digest(prev: str, body: dict[str, Any]) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev + text).encode()).hexdigest()


def seal(item: AuditItem, organization: str, seq: int, prev: str) -> dict[str, Any]:
    body: dict[str, Any] = redacted(
        {
            "v": VERSION,
            "seq": seq,
            "at": iso(item.ts),
            "ts": item.ts,
            "source": item.source,
            "key": item.key,
            "organization": organization,
            "actor": item.actor,
            "type": item.type,
            "subject": item.subject,
            "detail": item.detail,
            "prev": prev,
        }
    )
    return {**body, "hash": _digest(prev, body)}


def chain(items: Iterable[AuditItem], organization: str, tail: Tail | None = None) -> Iterator[str]:
    """JSON lines continuing `tail`: only items after its cursor, numbered and chained on."""
    tail = tail or Tail()
    seq, prev = tail.count, tail.last_hash
    for item in sorted(items, key=lambda i: i.cursor):
        if tail.cursor is not None and item.cursor <= tail.cursor:
            continue
        seq += 1
        record = seal(item, organization, seq, prev)
        prev = record["hash"]
        yield json.dumps(record, ensure_ascii=False, sort_keys=True)


def verify(lines: Iterable[str]) -> Tail:
    """Check every line against the one before; raises AuditBroken at the first that fails."""
    tail = Tail()
    for number, line in enumerate(lines, start=1):
        try:
            record = json.loads(line)
            body = {k: v for k, v in record.items() if k != "hash"}
            intact = (
                record["prev"] == tail.last_hash
                and record["seq"] == number
                and record["hash"] == _digest(record["prev"], body)
            )
            cursor: Cursor = (float(record["ts"]), str(record["source"]), str(record["key"]))
        except (ValueError, KeyError, TypeError) as error:
            raise AuditBroken(f"line {number} is not an audit record: {error}") from error
        if not intact:
            raise AuditBroken(f"line {number} does not match the chain (changed, moved or removed)")
        tail = Tail(number, record["hash"], cursor, tail.first_at or record["at"], record["at"])
    return tail


def since_of(text: str) -> float:
    """`2026-11-01` or an ISO time as seconds; a time without a zone is local time."""
    try:
        when = datetime.fromisoformat(text.strip())
    except ValueError as error:
        raise ValueError(f"--since takes a date like 2026-11-01, not {text!r}") from error
    return (when if when.tzinfo else when.astimezone()).timestamp()
