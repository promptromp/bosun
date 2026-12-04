"""lib/phone_live.py: the live facts behind `bosun phone report`: idle time, the slow cache, the windows."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import phone_live
import pytest


NOW = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)
IOREG = """+-o IOHIDSystem  <class IOHIDSystem>
    | {
    |   "HIDIdleTime" = 4500000000
    |   "HIDParameters" = {"HIDClickTime"=500000000}
    | }
"""


def test_idle_from_ioreg_text() -> None:
    assert phone_live.parse_idle(IOREG) == 4.5
    assert phone_live.idle_seconds(lambda _argv: IOREG) == 4.5


@pytest.mark.parametrize("text", ["", "no idle here", '"HIDIdleTime" = soon'])
def test_idle_unreadable_is_none(text: str) -> None:
    assert phone_live.parse_idle(text) is None
    assert phone_live.idle_seconds(lambda _argv: text) is None


def test_idle_command_failing_is_none() -> None:
    def failing(_argv: list[str]) -> str:
        raise OSError("no ioreg")

    assert phone_live.idle_seconds(failing) is None


def _cache(state: Path, update_at: datetime | None, wake_at: datetime | None, **over: Any) -> None:
    body: dict[str, Any] = {}
    if update_at:
        body["update"] = {"at": update_at.isoformat(), "available": over.get("available")}
    if wake_at:
        body["wake"] = {"at": wake_at.isoformat(), "needsPassword": over.get("needs")}
    (state / phone_live.SLOW_FILE).write_text(json.dumps(body))


def test_slow_cache_stale_starts_refresh(tmp_path: Path) -> None:
    started: list[int] = []
    old = NOW - timedelta(hours=7)
    _cache(tmp_path, old, old, available="v2026.12.01", needs=True)
    got = phone_live.slow_facts(tmp_path, NOW, lambda: started.append(1))
    assert started == [1]
    assert got == ("v2026.12.01", True)  # the stale answer is still the answer, until the refresh replaces it


def test_slow_cache_fresh_starts_nothing(tmp_path: Path) -> None:
    started: list[int] = []
    _cache(tmp_path, NOW - timedelta(hours=5), NOW - timedelta(minutes=9), needs=False)
    assert phone_live.slow_facts(tmp_path, NOW, lambda: started.append(1)) == (None, False)
    assert started == []


def test_only_the_wake_check_is_due_after_ten_minutes(tmp_path: Path) -> None:
    _cache(tmp_path, NOW - timedelta(hours=1), NOW - timedelta(minutes=11))
    assert phone_live.due(phone_live.read_slow(tmp_path), NOW) == (False, True)


def test_no_cache_leaves_both_out_and_starts_a_refresh(tmp_path: Path) -> None:
    started: list[int] = []
    assert phone_live.slow_facts(tmp_path, NOW, lambda: started.append(1)) == (None, None)
    assert started == [1]


def test_unreadable_cache_is_no_cache(tmp_path: Path) -> None:
    (tmp_path / phone_live.SLOW_FILE).write_text("{not json")
    assert phone_live.read_slow(tmp_path) == {}
    (tmp_path / phone_live.SLOW_FILE).write_text('{"update": {"at": "yesterday"}}')
    assert phone_live.due(phone_live.read_slow(tmp_path), NOW) == (True, True)


def test_write_slow_keeps_the_other_part_and_leaves_no_temporary(tmp_path: Path) -> None:
    phone_live.write_slow(tmp_path, update=("v2026.12.02", NOW))
    phone_live.write_slow(tmp_path, wake=(True, NOW))
    cache = phone_live.read_slow(tmp_path)
    assert cache["update"]["available"] == "v2026.12.02"
    assert cache["wake"]["needsPassword"] is True
    assert [p.name for p in tmp_path.iterdir()] == [phone_live.SLOW_FILE]


def test_update_available_names_the_newer_version_unless_skipped() -> None:
    newer = {"available": True, "skipped": False, "latest": {"version": "v2026.12.03"}, "error": None}
    assert phone_live.newer_version(newer) == "v2026.12.03"
    assert phone_live.newer_version({**newer, "skipped": True}) is None
    assert phone_live.newer_version({**newer, "available": False}) is None
    assert phone_live.newer_version({**newer, "latest": None}) is None


def test_schedule_is_as_the_phone_names_it() -> None:
    env = {
        "BOSUN_DAYS": "MTWRF",
        "BOSUN_START_TIME": "08:00",
        "BOSUN_AWAKE_UNTIL": "20:00",
        "BOSUN_START_AT_LOGIN": "1",
    }
    assert phone_live.schedule(env) == {
        "days": "MTWRF",
        "start": "08:00",
        "awakeUntil": "20:00",
        "startAtLogin": True,
    }
    assert phone_live.schedule({}) is None


def test_window_facts_skip_windows_without_an_agent() -> None:
    entries = [
        {"name": "a", "window": True, "agent": None},
        {
            "name": "b",
            "window": True,
            "harness": "claude",
            "agent": {
                "pid": 7,
                "sessionId": "s-b",
                "status": "idle",
                "statusUpdatedAt": 1_796_400_000_000,
                "version": "2.1.0",
            },
        },
    ]
    found = phone_live.window_facts(entries, Path("."), lambda _window: None)
    assert [w.name for w in found] == ["b"]
    assert found[0].pid == 7 and found[0].session == "s-b" and found[0].agent == "claude"
    assert found[0].status_since == datetime.fromtimestamp(1_796_400_000, UTC)
