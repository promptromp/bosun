#!/usr/bin/env python3
"""`bosun context`'s Stuck section: the ledger items nobody moved on.

One line per item the watchdog's stuck check looks at (lib/watchdog.py's `stuck_candidates`: delegated, and
waiting on nobody else) that either reported since its last hand-over or state change (a report nobody acted
on yet, at once, with no threshold) or has an active `ledger-stuck` finding (delegated for
BOSUN_WATCHDOG_DELEGATED_HOURS awake hours with no report). A line for a report names when it came and the
command that shows it. The chores count a line here as pending: a check-in never answers "nothing new" while
one shows, and acts on each (settles the item's state, or brings its open points to me).

Then one line per accepted task an idle window holds (`ledger working` in that window: work I asked for there,
with no hand-over, so it never is `delegated` and the watchdog's check does not see it) that had no report for
REPORT_HOURS since it was accepted, last updated or last taken up. Left out: one that waits (open outreach, an
open decision, an open item it is blocked by, or a last update that says to wait: WAITS), and one no window
holds, which is backlog.

Run with the watchdog's settings in the environment (`WATCHDOG_SETTINGS` in lib/common.sh), as
`bosun context` does; BOSUN_WATCHDOG_NOW sets the time for tests.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

import activity
import ledger
import lineage
import watchdog


NONE = "(none)"
ACCEPTED = ("task", "accepted")
REPORT_HOURS = 24  # clock hours: the window is idle now, whatever the hours in between were
UPDATE_EXCERPT = 120
# A last update that tells the window to wait for something: a sentence that opens with the wait. Narrow on
# purpose: "report once CI is green" is an order to act, and an item wrongly left out is never seen again,
# while one wrongly listed is asked about once and shows its update. The options a decision's update lists are
# not read (OPTIONS_LINE): one I did not choose may start with "Wait".
WAITS = re.compile(
    r"(?:please )?(?:wait|hold) (?:for|until)\b"
    r"|(?:there is )?nothing to do (?:here )?(?:until|before)\b"
    r"|no (?:need to report|report (?:is )?needed) (?:until|before)\b",
    re.IGNORECASE,
)
OPTIONS_LINE = "Options were: "
SENTENCE_END = re.compile(r"\n|[.:;!?]\s+")
ASK_FOR_REPORT = (
    "No report on this yet: say in one whether it is done (with its result), under way or waiting"
)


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


def last_update(item: dict[str, Any]) -> str:
    """The text last handed to <item>'s window, "" when it never got one."""
    entries = reversed(item.get("history") or [])
    return next((str(e.get("note", "")) for e in entries if e.get("event") in ledger.HANDOVER_EVENTS), "")


def says_to_wait(text: str) -> bool:
    lines = [line for line in text.splitlines() if not line.startswith(OPTIONS_LINE)]
    return any(WAITS.match(sentence.strip()) for sentence in SENTENCE_END.split("\n".join(lines)))


def held_and_accepted(by_id: dict[str, dict[str, Any]], idle: Collection[str]) -> list[dict[str, Any]]:
    """The accepted tasks a window in <idle> holds that wait for nothing the ledger knows of."""
    items = list(by_id.values())
    waiting = {*ledger.outreach_by_parent(items), *ledger.decisions_by_parent(items)}
    index = lineage.Index.of(by_id)
    return [
        item
        for item in items
        if (item.get("kind"), item.get("state")) == ACCEPTED
        and (item.get("delegation") or {}).get("window") in idle
        and item["id"] not in waiting
        and not lineage.open_blockers(by_id, index, item["id"], ledger.is_open)
        and not says_to_wait(last_update(item))
    ]


def age_text(hours: float) -> str:
    return f"{hours:.0f} hours" if hours < 2 * REPORT_HOURS else f"{hours // REPORT_HOURS:.0f} days"


def silent_line(now: datetime, item: dict[str, Any]) -> str | None:
    """The line for <item>, an accepted task an idle window holds, once it had no report for REPORT_HOURS."""
    taken = watchdog.last_event_at(item, (activity.WORKING_MARK,))
    since = max(filter(None, (watchdog.last_moved_at(item), taken)))
    reported = watchdog.last_report_at(item)
    hours = (now - since).total_seconds() / watchdog.SECONDS_PER_HOUR
    if hours < REPORT_HOURS or (reported and reported >= since):
        return None
    update = activity.excerpt(last_update(item), UPDATE_EXCERPT)
    return (
        f"- {item['id']} ({item.get('title', '')}): accepted, held by @{item['delegation']['window']}, "
        f"which is idle, with no report for {age_text(hours)} (since {since:%a %d %b %H:%M})"
        + (f' | last update: "{update}"' if update else "")
        + f" | ask for one: bosun delegate --update '{item['id']}' --details '{ASK_FOR_REPORT}'"
    )


def section(
    config: watchdog.Config, now: datetime, by_id: dict[str, dict[str, Any]], idle: Collection[str] = ()
) -> list[str]:
    """The section's lines; <idle>: the repo windows whose agent is idle now."""

    def ordered(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(items, key=lambda i: str(i["id"]))

    lines = [item_line(config, now, item) for item in ordered(watchdog.stuck_candidates(by_id))]
    lines += [silent_line(now, item) for item in ordered(held_and_accepted(by_id, idle))]
    return [line for line in lines if line] or [NONE]


def main(argv: Sequence[str] = ()) -> int:
    parser = argparse.ArgumentParser(description="bosun context's Stuck section")
    parser.add_argument("--idle-windows", default="", help="the idle repo windows' names, one per line")
    idle = parser.parse_args(argv).idle_windows.splitlines()
    try:
        config = watchdog.Config.from_env(os.environ)
        now = watchdog.current_time(os.environ.get("BOSUN_WATCHDOG_NOW"))
        ledger.configure(config.state_dir)
        by_id = ledger.load()["items"]
    except (watchdog.ConfigError, ledger.LedgerError) as exc:
        print(f"(could not read it: {exc})")
        return 0
    print("\n".join(section(config, now, by_id, idle)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
