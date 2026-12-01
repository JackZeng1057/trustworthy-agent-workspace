"""What the provider page shows for each profile (design.md 5.13): no key, ever.

The profile in use comes first. Each card carries where its data goes (the model
maker, a third party, or this computer), its last check, and the last 30 days of
calls made through it: tokens, cache hits, failures and the latest error.
"""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from taw.adapters.config import LOCAL_PROTOCOLS, LOOPBACK_HOSTS
from taw.adapters.provider_ledger import last_check, recent_switches
from taw.adapters.provider_profiles import active, edited, names, read_profile, summary
from taw.cli_probe import OFFICIAL_HOSTS

if TYPE_CHECKING:
    from taw.adapters.sqlite_store import SqliteStore

USAGE_DAYS = 30


def kind(name: str) -> str:
    """official, third_party or local: who sees the requests sent through this profile."""
    values = read_profile(name)
    if values.get("TAW_MODEL_PROTOCOL") in LOCAL_PROTOCOLS:
        return "local"
    url = values.get("TAW_PROVIDER_BASE_URL", "")
    host = urlsplit(url).hostname or ""
    if host in LOOPBACK_HOSTS:
        return "local"
    if not url or host in OFFICIAL_HOSTS:  # no address: the protocol's own default
        return "official"
    return "third_party"


def profiles_view(store: SqliteStore) -> dict[str, Any]:
    using = active()
    usage = store.provider_usage(time.time() - USAGE_DAYS * 86_400)
    ordered = sorted(names(), key=lambda n: (n != using, n))
    cards = []
    for name in ordered:
        card = asdict(summary(name))
        check = last_check(name)
        card |= {"kind": kind(name), "usage": usage.get(name), "check": check}
        cards.append(card)
    return {
        "active": using,
        "edited": bool(using) and edited(using),
        "usage_days": USAGE_DAYS,
        "profiles": cards,
        "history": recent_switches(),
    }
