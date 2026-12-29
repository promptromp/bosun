"""An approved step that needs the Mac unlocked (lib/unlock_watch.py): the event at the unlock, what counts as
handed over, what `bosun context` and the phone say while the Mac is locked. Fictional data: a TestFlight
upload of acme's exporter app; the times of the first case are those of a real one."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import approvals
import events
import ledger
import phone_live
import phone_report
import unlock_watch
from event_model import AT_ONCE, MAC_UNLOCKED, YOURS, Event


APPROVED = datetime(2026, 12, 28, 16, 13, 35, tzinfo=UTC)
UPLOAD = "upload build 38 to TestFlight"
TASK, OTHER = "task:2026-12-28/aaaaaa", "task:2026-12-28/bbbbbb"
YES, NO = 'x\n  | "IOConsoleLocked" = Yes\n', '    "IOConsoleLocked" = No\n    "IOKitBuildVersion" = "x"\n'


def iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def after(**delta: float) -> datetime:
    return APPROVED + timedelta(**delta)


def approval(at: datetime, action: str = UPLOAD, **more: str) -> dict[str, Any]:
    return {"at": iso(at), "quote": "yes", "hash": approvals.text_hash(action), **more}


def item(item_id: str = TASK, approved: datetime = APPROVED, **proposal: Any) -> dict[str, Any]:
    kept = {
        "action": UPLOAD,
        approvals.NEEDS_UNLOCKED_MAC: True,
        "approval": approval(approved),
        **proposal,
    }
    return {
        "id": item_id,
        "kind": "task",
        "state": "delegated",
        "title": "TestFlight build 38",
        "proposal": kept,
        "history": [],
    }


class World:
    """The ledger's items, the lock and a state folder, with a tick at each time the test names."""

    def __init__(self, folder: Path) -> None:
        self.state_dir = folder
        self.items = [item()]
        self.reads = 0

    def tick(self, at: datetime, locked: bool) -> list[str]:
        """The items whose event this tick queued."""
        before = {e.id for e in self.events()}

        def read() -> bool:
            self.reads += 1
            return locked

        unlock_watch.tick(self.state_dir, self.items, read, at)
        return [e.item for e in self.events() if e.id not in before]

    def events(self) -> list[Event]:
        return events.read_queue(events.events_dir(self.state_dir))

    def pending(self) -> list[str]:
        directory = events.events_dir(self.state_dir)
        return [e.item for e in events.pending(directory, events.State.load(directory))]

    def deliver(self, at: datetime) -> None:
        with events.locked(self.state_dir) as directory:
            state = events.State.load(directory)
            state.mark(events.pending(directory, state), events.VIA_SEND, at)
            state.save(directory)

    def hand_over(self, at: datetime, event: str = "update") -> None:
        self.items[0]["history"].append({"at": iso(at), "event": event, "note": "now"})

    def phone(self) -> list[str]:
        watch = unlock_watch.saved_watch(self.state_dir)
        return [one.item for one in unlock_watch.phone_waits(self.items, watch)]

    def context(self, locked: bool) -> list[str]:
        return unlock_watch.lines(self.items, unlock_watch.saved_watch(self.state_dir), lambda: locked)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


# ---- the case it was made for --------------------------------------------------------------------


def test_build_38_is_reported_at_each_unlock_until_it_was_carried_out(world: World) -> None:
    """Approved 28 December 16:13:35 UTC with the Mac locked; unlocked 17:21:50 for 12 minutes, then on the
    29th at 08:19:33, handed over at 08:20:08 and recorded as carried out at 08:30:13."""
    first, relocked = (
        datetime(2026, 12, 28, 17, 21, 50, tzinfo=UTC),
        datetime(2026, 12, 28, 17, 33, 57, tzinfo=UTC),
    )
    morning = datetime(2026, 12, 29, 8, 19, 33, tzinfo=UTC)
    assert world.tick(after(seconds=25), locked=True) == []
    assert world.phone() == [TASK]
    assert world.tick(first - timedelta(seconds=5), locked=True) == []
    assert world.tick(first + timedelta(seconds=25), locked=False) == [TASK]
    world.deliver(first + timedelta(seconds=26))
    assert world.tick(first + timedelta(seconds=55), locked=False) == []
    assert world.tick(relocked + timedelta(seconds=10), locked=True) == []
    assert world.phone() == []  # it said so once, after the approval
    assert world.tick(morning + timedelta(seconds=20), locked=False) == [TASK]
    world.deliver(morning + timedelta(seconds=21))
    world.hand_over(morning + timedelta(seconds=35))
    assert world.tick(morning + timedelta(seconds=50), locked=False) == []
    world.items[0]["proposal"] = None  # as `ledger resolve ... done` leaves it
    assert world.tick(morning + timedelta(hours=2), locked=True) == []
    assert world.tick(morning + timedelta(hours=3), locked=False) == []
    assert world.context(locked=False) == [unlock_watch.NONE]


# ---- the lock state ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "locked"),
    [
        (NO, False),
        (YES, True),
        ("", True),
        ("no such key", True),
        ('"IOConsoleLocked" = ', True),
        (NO + YES, True),
    ],
)
def test_only_a_plain_no_is_unlocked(text: str, locked: bool) -> None:
    assert unlock_watch.says_locked(text) is locked


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError("ioreg"),
        subprocess.TimeoutExpired("ioreg", 5),
        subprocess.CalledProcessError(1, "ioreg"),
    ],
)
def test_a_lock_state_that_cannot_be_read_counts_as_locked(
    failure: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_args: object, **_options: object) -> None:
        raise failure

    monkeypatch.setattr(subprocess, "run", fails)
    assert unlock_watch.mac_locked() is True


def test_the_lock_is_read_with_ioreg_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[tuple[str, ...]] = []

    def run(argv: tuple[str, ...], **_options: object) -> subprocess.CompletedProcess[str]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, NO, "")

    monkeypatch.setattr(subprocess, "run", run)
    assert unlock_watch.mac_locked() is False
    assert ran == [("ioreg", "-n", "Root", "-d1")]


# ---- what waits ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "waits",
    [
        item(needs_unlocked_mac=False),
        item(approval=None),
        item(approval=approval(APPROVED, used_at=iso(after(minutes=1)))),
        {**item(), "state": "done"},
        {**item(), "proposal": None},
    ],
    ids=["no flag", "not approved", "used", "closed", "no proposal"],
)
def test_the_lock_is_not_read_while_nothing_waits(world: World, waits: dict[str, Any]) -> None:
    world.items = [waits]
    assert world.tick(after(minutes=1), locked=False) == []
    assert (world.reads, world.context(locked=False)) == (0, [unlock_watch.NONE])
    assert not (world.state_dir / "events" / "state.json").exists()


def test_approved_while_the_mac_is_already_unlocked(world: World) -> None:
    assert world.tick(after(seconds=10), locked=False) == [TASK]
    assert world.tick(after(seconds=40), locked=False) == []
    assert world.phone() == []


def test_two_steps_are_two_events(world: World) -> None:
    world.items = [item(OTHER, after(seconds=5)), item()]
    world.tick(after(minutes=1), locked=True)
    assert world.tick(after(minutes=2), locked=False) == [TASK, OTHER]
    assert len({e.id for e in world.events()}) == 2


def test_a_new_approval_starts_over(world: World) -> None:
    world.tick(after(seconds=10), locked=True)
    world.tick(after(seconds=40), locked=False)
    world.hand_over(after(seconds=50))
    world.tick(after(seconds=70), locked=True)
    assert world.phone() == []
    again = item(approved=after(minutes=5))
    again["history"] = world.items[0]["history"]
    world.items = [again]
    world.tick(after(minutes=6), locked=True)
    assert world.phone() == [TASK]
    assert world.tick(after(minutes=7), locked=False) == [TASK]


# ---- handed over ---------------------------------------------------------------------------------


@pytest.mark.parametrize("event", ["delegated", "update"])
def test_handed_over_while_unlocked_the_next_unlock_says_to_check_first(world: World, event: str) -> None:
    """It is not recorded as carried out, so it is still reported, but never as one to hand over blindly."""
    world.tick(after(seconds=10), locked=True)
    world.tick(after(seconds=40), locked=False)
    world.hand_over(after(seconds=50), event)
    assert world.tick(after(seconds=70), locked=False) == []
    world.tick(after(hours=1), locked=True)
    assert world.phone() == []
    [waits] = world.context(locked=True)
    assert "handed over" in waits and unlock_watch.CHECK_FIRST in waits
    assert world.tick(after(hours=20), locked=False) == [TASK]
    said = world.events()[-1].summary
    assert unlock_watch.CHECK_FIRST in said and unlock_watch.HAND_OVER not in said
    assert world.tick(after(hours=20, seconds=30), locked=False) == []


def test_a_hand_over_between_an_unlocked_and_a_locked_reading_counts(world: World) -> None:
    world.tick(after(seconds=10), locked=False)
    world.hand_over(after(seconds=20))
    world.tick(after(seconds=40), locked=True)
    assert world.tick(after(hours=1), locked=False) == [TASK]
    assert unlock_watch.CHECK_FIRST in world.events()[-1].summary


def test_a_hand_over_before_the_first_reading_counts_only_if_the_mac_is_unlocked_then(world: World) -> None:
    """With the Mac locked at the first reading, nothing says that it was unlocked at the hand-over."""
    world.hand_over(after(seconds=5))
    world.tick(after(seconds=10), locked=True)
    world.tick(after(hours=1), locked=False)
    assert world.events()[-1].summary == unlock_watch.HAND_OVER


def test_handed_over_right_after_the_approval_with_the_mac_unlocked(world: World) -> None:
    world.hand_over(after(seconds=5))
    assert world.tick(after(seconds=10), locked=False) == []
    [line] = world.context(locked=False)
    assert unlock_watch.CHECK_FIRST in line


def test_an_update_while_the_mac_stays_locked_is_no_hand_over(world: World) -> None:
    world.tick(after(seconds=10), locked=True)
    world.hand_over(after(seconds=20))
    world.tick(after(seconds=40), locked=True)
    assert world.phone() == [TASK]
    assert world.tick(after(hours=1), locked=False) == [TASK]


def test_a_hand_over_before_the_approval_or_a_move_is_none(world: World) -> None:
    world.hand_over(after(minutes=-5))
    world.hand_over(after(seconds=5), "moved")
    assert world.tick(after(seconds=10), locked=False) == [TASK]


# ---- the queue ------------------------------------------------------------------------------------


def test_each_unlock_is_one_event_however_short_the_lock(world: World) -> None:
    world.tick(after(seconds=10), locked=True)
    assert world.tick(after(seconds=30), locked=False) == [TASK]
    assert world.tick(after(seconds=40), locked=True) == []
    assert world.tick(after(seconds=51), locked=False) == [TASK]


def test_an_event_not_delivered_before_the_mac_locks_again_is_taken_out(world: World) -> None:
    world.tick(after(seconds=10), locked=False)
    assert world.pending() == [TASK]
    world.tick(after(seconds=40), locked=True)
    assert world.pending() == []
    world.tick(after(seconds=70), locked=False)
    assert world.pending() == [TASK]


@pytest.mark.parametrize("ends", ["handed", "closed"])
def test_an_event_whose_step_no_longer_waits_is_taken_out(world: World, ends: str) -> None:
    world.tick(after(seconds=10), locked=False)
    if ends == "handed":
        world.hand_over(after(seconds=20))
    else:
        world.items = []
    world.tick(after(seconds=40), locked=False)
    assert world.pending() == []


def test_the_state_goes_once_nothing_waits(world: World) -> None:
    world.tick(after(seconds=10), locked=True)
    assert unlock_watch.saved_watch(world.state_dir).at
    world.items = []
    world.tick(after(seconds=40), locked=True)
    assert unlock_watch.saved_watch(world.state_dir) == unlock_watch.Watch()


def test_the_event_goes_at_once_and_is_no_word_of_mine() -> None:
    assert MAC_UNLOCKED in AT_ONCE
    assert not AT_ONCE & YOURS


# ---- what the other commands show ----------------------------------------------------------------


def test_context_says_since_when_it_waits_and_that_it_can_go(world: World) -> None:
    since = f"{APPROVED.astimezone():%a %d %b %H:%M}"
    assert world.context(locked=True) == [
        f"- {TASK}: approved, waits for the Mac to be unlocked since {since}"
    ]
    [line] = world.context(locked=False)
    assert line.startswith(f"- {TASK}: approved, and the Mac is unlocked now: hand it over (")
    assert f"bosun ledger resolve {TASK} done" in line


def test_the_phone_says_it_by_the_last_reading(world: World) -> None:
    assert world.phone() == []  # no reading yet
    world.tick(after(seconds=10), locked=True)
    [unlock] = phone_live.unlock_facts(world.state_dir, world.items)
    assert (unlock.item_id, unlock.title) == (TASK, "TestFlight build 38")
    assert unlock.said.startswith("approved, waits for the Mac to be unlocked since ")


def test_a_broken_events_state_leaves_the_phones_report_whole(world: World) -> None:
    folder = events.events_dir(world.state_dir)
    folder.mkdir(parents=True)
    (folder / "state.json").write_text("{")
    assert phone_live.unlock_facts(world.state_dir, world.items) == ()


def test_the_phones_report_asks_once_and_drops_it_at_the_unlock(
    real: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the live facts, the report and its bookkeeping of the asks it sent."""

    def run(argv: list[str]) -> str:
        if argv[1:] == phone_live.SESSIONS:
            return "[]"
        raise OSError("nothing else runs")

    env = {"BOSUN_STATE_DIR": str(real)}

    def asks(at: datetime, locked: bool) -> list[dict[str, Any]]:
        monkeypatch.setattr(unlock_watch, "mac_locked", lambda: locked)
        assert unlock_watch.main(["tick"], {**env, "BOSUN_EVENTS_NOW": str(at.timestamp())}) == 0
        found = phone_report.report(phone_live.facts(env, at, run=run, spawn=lambda: None))
        assert not found["mac"]["status"].get("settled")
        return [ask for ask in found["asks"] if ask["id"].startswith("unlock:")]

    [first] = asks(after(minutes=1), locked=True)
    assert (first["kind"], first["title"]) == ("dialog", "Unlock the Mac: TestFlight build 38")
    [again] = asks(after(hours=1), locked=True)
    assert again["id"] == first["id"]  # one ask, so one notification
    assert asks(after(hours=2), locked=False) == []
    assert asks(after(hours=3), locked=True) == []


# ---- the command ---------------------------------------------------------------------------------


@pytest.fixture
def real(tmp_path: Path) -> Iterator[Path]:
    """A real ledger with the approved step on it."""
    ledger.configure(tmp_path)

    def run(*argv: str) -> None:
        args = ledger.build_parser().parse_args(list(argv))
        args.func(args)

    run("upsert", TASK, "--kind", "task", "--title", "TestFlight build 38")
    run("propose", TASK, "upload build 38", "--needs-unlocked-mac")
    with ledger.locked_ledger(write=True) as book:
        book["items"][TASK]["proposal"]["approval"] = approval(APPROVED, "upload build 38")
    yield tmp_path
    ledger.configure(tmp_path)


def test_the_command_ticks_and_prints(
    real: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(unlock_watch, "mac_locked", lambda: False)
    env = {"BOSUN_STATE_DIR": str(real), "BOSUN_EVENTS_NOW": str(after(minutes=1).timestamp())}
    assert unlock_watch.main(["tick"], env) == 0
    assert [e.item for e in events.read_queue(events.events_dir(real))] == [TASK]
    assert unlock_watch.main(["lines"], env) == 0
    assert capsys.readouterr().out.startswith(f"- {TASK}: approved, and the Mac is unlocked now")
    assert unlock_watch.main(["other"], env) == 2
    (events.events_dir(real) / "state.json").write_text('{"mac_lock": {"at": 3}}')
    assert unlock_watch.main(["tick"], env) == 2
    assert "the watch for the Mac's unlock:" in capsys.readouterr().err
