"""`bosun context`'s Stuck section (lib/stuck_items.py)."""

from __future__ import annotations

import contextlib
import io
import unittest
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import stuck_items
from watchdog import Config


MONDAY = datetime(2026, 12, 14)


def at(day: datetime, hhmm: str) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return day.replace(hour=hour, minute=minute)


def iso(local: datetime) -> str:
    """A local naive time as the ledger records it: ISO in UTC."""
    return local.astimezone(UTC).isoformat(timespec="seconds")


def config(hours: float = 8) -> Config:
    return Config(
        state_dir=Path("/nonexistent/state"),
        log_dir=Path("/nonexistent/logs"),
        session="main",
        orchestrator="orch",
        days="MTWRF",
        start=time(8, 0),
        wake_delay_minutes=1,
        awake_until=time(20, 0),
        grace_minutes=15,
        waiting_minutes=30,
        checkin_minutes=60,
        delegated_hours=hours,
    )


# The wait between other sentences, as in the update of 2026-12-25 that still raised an alert after 8 hours.
WAIT_IN_THE_MIDDLE = (
    "PR #7 is merged (abc1234 on main), so everything this task produced has landed. What is left: "
    "moving the exporter to the new version on Monday, on my go, and the January invoices. Wait for "
    "my go on Monday; no need to report before then. The main checkout stays on def5678 until then."
)
# What came next in the same task: work again, quoting the words of the wait it ends.
WORK_AGAIN = (
    "The tracker key is stored. Start the export check now, first on ten customers. Do not move the checkout "
    'until you get a go.\n\nReport after the ten. This replaces "no need to report before Monday".'
)


def task(item_id: str, delegated: datetime, *events: tuple[str, datetime]) -> dict[str, Any]:
    history = [{"at": iso(delegated), "event": "transition", "from": "accepted", "to": "delegated"}]
    history += [{"at": iso(moment), "event": event, "note": "x"} for event, moment in events]
    return {
        "id": item_id,
        "kind": "task",
        "title": "Fix the export",
        "state": "delegated",
        "created_at": iso(delegated - timedelta(hours=1)),
        "history": history,
    }


def section(
    now: datetime, *items: dict[str, Any], hours: float = 8, idle: tuple[str, ...] = ("reports",)
) -> list[str]:
    return stuck_items.section(config(hours), now, {item["id"]: item for item in items}, idle)


HELD = "task:2026-12-14/dddddd"
TAKEN = at(MONDAY, "10:00")
DAY_LATER = TAKEN + timedelta(hours=24)


def held(*events: tuple[str, datetime, str], window: str = "reports") -> dict[str, Any]:
    """A task I asked for in a window: accepted, then taken with `ledger working` (no hand-over)."""
    history = [
        {"at": iso(TAKEN), "event": "transition", "from": "proposed", "to": "accepted"},
        {"at": iso(TAKEN), "event": "working", "window": window},
    ]
    history += [{"at": iso(moment), "event": event, "note": note} for event, moment, note in events]
    return {
        "id": HELD,
        "kind": "task",
        "title": "Write the export guide",
        "state": "accepted",
        "created_at": iso(TAKEN),
        "delegation": {"window": window, "task": "direct", "at": iso(TAKEN), "updates": 0},
        "history": history,
    }


class StuckSectionTest(unittest.TestCase):
    def test_a_report_nobody_acted_on_is_listed_at_once_with_the_reports_command(self) -> None:
        reported = at(MONDAY, "10:00")
        item = task("task:2026-12-14/aaaaaa", at(MONDAY, "09:00"), ("report", reported))
        self.assertEqual(
            section(at(MONDAY, "10:05"), item),
            [
                (
                    "- task:2026-12-14/aaaaaa (Fix the export): reported at Mon 10:00 and nothing has moved"
                    f" it on since | read it: bosun ledger reports --since {iso(reported)}"
                    " | then settle its state, or bring its open points to me"
                )
            ],
        )

    def test_a_hand_over_after_the_report_settles_it(self) -> None:
        item = task(
            "task:2026-12-14/aaaaaa",
            at(MONDAY, "09:00"),
            ("report", at(MONDAY, "10:00")),
            ("update", at(MONDAY, "10:30")),
        )
        self.assertEqual(section(at(MONDAY, "11:00"), item), ["(none)"])

    def test_a_settled_task_is_not_listed(self) -> None:
        item = task("task:2026-12-14/aaaaaa", at(MONDAY, "09:00"), ("report", at(MONDAY, "10:00")))
        item["state"] = "done"
        self.assertEqual(section(at(MONDAY, "11:00"), item), ["(none)"])

    def test_a_task_with_no_report_is_listed_once_the_watchdog_would_alert(self) -> None:
        item = task("task:2026-12-14/bbbbbb", at(MONDAY, "08:30"))
        self.assertEqual(section(at(MONDAY, "16:00"), item), ["(none)"])
        (line,) = section(at(MONDAY, "16:30"), item)
        self.assertTrue(line.startswith("- task:2026-12-14/bbbbbb (Fix the export) has been delegated for 8"))
        self.assertIn("with no report", line)

    def test_a_delegated_task_told_to_wait_is_left_out_until_the_next_update(self) -> None:
        item = task("task:2026-12-14/bbbbbb", at(MONDAY, "08:30"), ("update", at(MONDAY, "09:00")))
        item["history"][-1]["note"] = WAIT_IN_THE_MIDDLE
        self.assertEqual(section(at(MONDAY, "19:00"), item), ["(none)"])
        again = {"at": iso(at(MONDAY, "10:00")), "event": "update", "note": WORK_AGAIN}
        item["history"].append(again)
        self.assertEqual(section(at(MONDAY, "17:59"), item), ["(none)"])
        (line,) = section(at(MONDAY, "18:00"), item)
        self.assertIn("with no report", line)

    def test_a_report_made_while_it_waits_is_listed_at_once(self) -> None:
        events = (("update", at(MONDAY, "09:00")), ("report", at(MONDAY, "10:00")))
        item = task("task:2026-12-14/bbbbbb", at(MONDAY, "08:30"), *events)
        item["history"][1]["note"] = WAIT_IN_THE_MIDDLE
        (line,) = section(at(MONDAY, "10:05"), item)
        self.assertIn("reported at Mon 10:00 and nothing has moved it on since", line)

    def test_with_the_alert_off_only_reports_are_listed(self) -> None:
        silent = task("task:2026-12-14/bbbbbb", at(MONDAY, "08:30"))
        reported = task("task:2026-12-14/aaaaaa", at(MONDAY, "08:30"), ("report", at(MONDAY, "09:00")))
        lines = section(at(MONDAY, "19:00"), silent, reported, hours=0)
        self.assertEqual([line.split(" ", 2)[1] for line in lines], ["task:2026-12-14/aaaaaa"])

    def test_a_task_waiting_on_outreach_is_left_to_the_nudges(self) -> None:
        item = task("task:2026-12-14/aaaaaa", at(MONDAY, "09:00"), ("report", at(MONDAY, "10:00")))
        outreach = {
            "id": "out:2026-12-14/cccccc",
            "kind": "outreach",
            "state": "sent",
            "created_at": iso(at(MONDAY, "10:00")),
            "fields": {"parent": item["id"]},
            "history": [],
        }
        self.assertEqual(section(at(MONDAY, "11:00"), item, outreach), ["(none)"])

    def test_a_task_whose_pr_waits_on_review_is_not_listed(self) -> None:
        item = task("task:2026-12-14/aaaaaa", at(MONDAY, "09:00"), ("report", at(MONDAY, "10:00")))
        item["links"] = [{"rel": "produces", "id": "mypr:acme/api#7"}]
        pr = {
            "id": "mypr:acme/api#7",
            "kind": "my-pr",
            "state": "awaiting-review",
            "created_at": iso(at(MONDAY, "10:00")),
            "history": [],
        }
        self.assertEqual(section(at(MONDAY, "11:00"), item, pr), ["(none)"])


class HeldByAnIdleWindowTest(unittest.TestCase):
    def test_an_accepted_task_with_no_report_for_a_day_is_listed_with_the_command_that_asks(self) -> None:
        self.assertEqual(section(DAY_LATER - timedelta(minutes=1), held()), ["(none)"])
        self.assertEqual(
            section(DAY_LATER, held()),
            [
                (
                    f"- {HELD} (Write the export guide): accepted, held by @reports, which is idle, with no "
                    "report for 24 hours (since Mon 14 Dec 10:00) | ask for one: bosun delegate --update "
                    f"'{HELD}' --details '{stuck_items.ASK_FOR_REPORT}'"
                )
            ],
        )
        (line,) = section(TAKEN + timedelta(days=6, hours=3), held())
        self.assertIn("no report for 6 days (since", line)

    def test_one_that_reported_is_not_listed(self) -> None:
        reported = held(("report", DAY_LATER - timedelta(hours=1), "done"))
        self.assertEqual(section(DAY_LATER + timedelta(hours=1), reported), ["(none)"])

    def test_the_day_starts_again_at_an_update_and_when_the_window_takes_it_up(self) -> None:
        for event in ("update", "working"):
            with self.subTest(event=event):
                item = held(("report", TAKEN + timedelta(hours=2), "half"), (event, DAY_LATER, "go on"))
                self.assertEqual(section(DAY_LATER + timedelta(hours=23), item), ["(none)"])
                (line,) = section(DAY_LATER + timedelta(hours=24), item)
                self.assertIn("(since Tue 15 Dec 10:00)", line)

    def test_only_a_task_whose_window_is_idle_is_listed(self) -> None:
        backlog = held()
        del backlog["delegation"]
        self.assertEqual(section(DAY_LATER, backlog), ["(none)"])
        self.assertEqual(section(DAY_LATER, held(), idle=()), ["(none)"])
        self.assertEqual(section(DAY_LATER, held(), idle=("exporter",)), ["(none)"])

    def test_with_the_watchdogs_alert_off_it_is_listed_too(self) -> None:
        self.assertEqual(len(section(DAY_LATER, held(), hours=0)), 1)
        self.assertIn(HELD, section(DAY_LATER, held(), hours=0)[0])

    def test_one_whose_last_update_says_to_wait_is_left_out(self) -> None:
        decided = (
            "Decision decision:x (refresh the guide?)\nOptions were: After the audit | Now\n"
            "My choice: After the audit (from phone: 0)\nContinue the work on it.\n\n"
            "Nothing to do now: refresh it once the audit is in. No need to report before then."
        )
        for text in (
            decided,
            "Thanks. Wait for the audit's result; no need to report before then.",
            WAIT_IN_THE_MIDDLE,
            "Both runs have started. Wait for them, mark PR 17 ready once both pass, and report.",
            "Wait for CI on your last push. Report once it is green.",
            "Options were: Now | Wait until the audit\nMy choice: Wait until the audit (from user: wait)",
        ):
            with self.subTest(text=text):
                item = held(("update", TAKEN, text))
                self.assertEqual(section(DAY_LATER + timedelta(days=9), item), ["(none)"])

    def test_an_update_that_orders_work_is_no_wait_and_is_shown(self) -> None:
        for text in (
            "Mark it ready and report once CI is green.",
            "Stop waiting for the runs, merge main in, then report.",
            "Options were: Go on | Wait for the audit\nMy choice: Go on (from user: go on)",
        ):
            with self.subTest(text=text):
                (line,) = section(DAY_LATER, held(("update", TAKEN, text)))
                self.assertIn(f'| last update: "{" ".join(text.split())}" | ask for one:', line)

    def test_a_later_update_ends_the_wait(self) -> None:
        item = held(
            ("update", TAKEN, "Wait for the audit."), ("update", DAY_LATER, "The audit is in: go on.")
        )
        self.assertEqual(len(section(DAY_LATER + timedelta(hours=24), item)), 1)
        self.assertIn("The audit is in", section(DAY_LATER + timedelta(hours=24), item)[0])

    def test_one_that_waits_in_the_ledger_is_left_out(self) -> None:
        def other(item_id: str, kind: str, state: str, **more: Any) -> dict[str, Any]:
            made = {"created_at": iso(TAKEN), "history": [], "fields": {"parent": HELD}}
            return {"id": item_id, "kind": kind, "state": state, **made, **more}

        blocked = held()
        blocked["links"] = [{"rel": "blocked_by", "id": "task:2026-12-14/eeeeee", "at": iso(TAKEN)}]
        for item, waits_on, ended in (
            (held(), other("out:2026-12-14/cccccc", "outreach", "sent"), "applied"),
            (held(), other("decision:x", "decision", "open"), "applied"),
            (blocked, other("task:2026-12-14/eeeeee", "task", "accepted"), "done"),
        ):
            with self.subTest(waits_on=waits_on["id"]):
                self.assertEqual(section(DAY_LATER, item, waits_on), ["(none)"])
                self.assertEqual(len(section(DAY_LATER, item, {**waits_on, "state": ended})), 1)
                self.assertIn(HELD, section(DAY_LATER, item, {**waits_on, "state": ended})[0])


class MainTest(unittest.TestCase):
    def test_without_the_watchdog_settings_it_says_it_could_not_read_them(self) -> None:
        out = io.StringIO()
        with mock.patch.dict("os.environ", {}, clear=True), contextlib.redirect_stdout(out):
            self.assertEqual(stuck_items.main(), 0)
        self.assertTrue(out.getvalue().startswith("(could not read it: BOSUN_STATE_DIR is not set"))


if __name__ == "__main__":
    unittest.main()
