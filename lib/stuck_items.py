#!/usr/bin/env python3
"""`bosun context`'s Stuck section: the ledger items nobody moved on.

One line per item the watchdog's stuck check looks at (lib/watchdog.py's `stuck_candidates`: delegated, and
waiting on nobody else) that either reported since its last hand-over or state change (a report nobody acted
on yet, at once, with no threshold) or has an active `ledger-stuck` finding (delegated for
BOSUN_WATCHDOG_DELEGATED_HOURS awake hours with no report). A line for a report names when it came and the
command that shows it. The chores count a line here as pending: a check-in never answers "nothing new" while
one shows, and acts on each (settles the item's state, or brings its open points to me).

Run with the watchdog's settings in the environment (`WATCHDOG_SETTINGS` in lib/common.sh), as
`bosun context` does; BOSUN_WATCHDOG_NOW sets the time for tests.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from typing import Any

import ledger
import watchdog


NONE = "(none)"


def last_report(item: dict[str, Any]) -> str | None:
    """The time of <item>'s latest report, as the ledger recorded it (ISO, UTC), if it has one."""
    for entry in reversed(item.get("history") or []):
        if entry.get("event") == watchdog.REPORT_EVENT:
            return str(entry["at"])
    return None


def unsettled_report(item: dict[str, Any]) -> str | None:
    """<item>'s latest report, when nothing moved the item on after it (a state change or a hand-over)."""
    at = last_report(item)
    if at is None or watchdog.local_time(at) < watchdog.last_moved_at(item):
        return None
    return at


def report_line(item: dict[str, Any], at: str) -> str:
    when = f"{watchdog.local_time(at):%a %H:%M}"
    return (
        f"- {item['id']} ({item.get('title', '')}): reported at {when} and nothing has moved it on since"
        f" | read it: bosun ledger reports --since {at}"
        " | then settle its state, or bring its open points to me"
    )


def item_line(config: watchdog.Config, now: datetime, item: dict[str, Any]) -> str | None:
    """The Stuck line for <item>, if it has one."""
    at = unsettled_report(item)
    if at is not None:
        return report_line(item, at)
    finding = watchdog.stuck_finding(config, now, item) if config.delegated_hours > 0 else None
    if finding is None:
        return None
    return f"- {item['id']} ({item.get('title', '')}) {finding.message.removeprefix(item['id'] + ' ')}"


def section(config: watchdog.Config, now: datetime, by_id: dict[str, dict[str, Any]]) -> list[str]:
    candidates = sorted(watchdog.stuck_candidates(by_id), key=lambda i: str(i["id"]))
    lines = [line for item in candidates if (line := item_line(config, now, item))]
    return lines or [NONE]


def main() -> int:
    try:
        config = watchdog.Config.from_env(os.environ)
        now = watchdog.current_time(os.environ.get("BOSUN_WATCHDOG_NOW"))
        ledger.configure(config.state_dir)
        by_id = ledger.load()["items"]
    except (watchdog.ConfigError, ledger.LedgerError) as exc:
        print(f"(could not read it: {exc})")
        return 0
    print("\n".join(section(config, now, by_id)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
