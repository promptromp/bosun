"""lib/phone_report.py: the report the relay reads, pure over its facts."""

import json
import pathlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import phone_live
import phone_report
import pytest
from agent_files import Ask
from phone_ids import valid_record_name
from phone_report import PhoneFacts, WindowFacts


SAMPLE = pathlib.Path(__file__).resolve().parents[2] / "phone/Tests/CodecTests/Fixtures/phone-report.json"
NOW = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)


def _ask(key: str = "toolu-1", kind: str = "permission", **over: Any) -> Ask:
    fields: dict[str, Any] = {
        "key": key,
        "kind": kind,
        "tool": "",
        "title": "T",
        "body": "B",
        "options": (),
        "yes": None,
        "no": None,
        "recommended": None,
        "takes_text": False,
        "effect": "",
        "started": NOW,
    }
    fields.update(over)
    return Ask(**fields)


def _window(name: str = "w", **over: Any) -> WindowFacts:
    fields: dict[str, Any] = {
        "name": name,
        "agent": "claude",
        "version": "2.1.240",
        "pid": 1,
        "session": "s",
        "status": "idle",
        "status_since": None,
        "item_title": None,
        "ask": None,
    }
    fields.update(over)
    return WindowFacts(**fields)


def _facts(*windows: WindowFacts, **over: Any) -> PhoneFacts:
    fields: dict[str, Any] = {
        "deployment": "acme-laptop",
        "mac_name": "Acme laptop",
        "bosun_version": "2026.12.1",
        "running": True,
        "since": NOW,
        "schedule": None,
        "wake_needs_password": None,
        "update_available": None,
        "idle_seconds": None,
        "now": NOW,
        "windows": windows,
        "watch": (),
    }
    fields.update(over)
    return PhoneFacts(**fields)


def _asks(*specs: tuple[str, int]) -> PhoneFacts:
    """One waiting window per (name, seconds waited)."""
    return _facts(
        *(
            _window(n, status="waiting", ask=_ask(key=f"k-{n}", started=NOW - timedelta(seconds=s)))
            for n, s in specs
        )
    )


def test_no_windows_is_a_mac_and_no_asks() -> None:
    out = phone_report.report(_facts())
    assert out["contract"] == phone_report.CONTRACT == 1
    assert out["asks"] == []
    assert out["mac"]["id"] == out["mac"]["name"] == "acme-laptop"
    assert out["mac"]["status"]["windows"] == []
    assert out["mac"]["status"]["activity"] == []
    assert out["watch"] == []


def test_asks_longest_wait_first() -> None:
    out = phone_report.report(_asks(("new", 5), ("old", 500), ("mid", 50)))
    assert [a["window"] for a in out["asks"]] == ["old", "mid", "new"]


def test_the_same_state_is_the_same_report() -> None:
    """Asks that waited as long go by window, whatever order the windows came in (the windows' own lists keep
    tmux's order), and the printed report sorts its keys: the relay compares reports before it writes."""
    first = phone_report.report(_asks(("b", 50), ("a", 50), ("c", 500)))
    second = phone_report.report(_asks(("a", 50), ("c", 500), ("b", 50)))
    assert first["asks"] == second["asks"]
    assert [a["window"] for a in first["asks"]] == ["c", "a", "b"]
    again = phone_report.report(_asks(("b", 50), ("a", 50), ("c", 500)))
    assert phone_live.report_text(first) == phone_live.report_text(again)
    assert phone_live.report_text(first) == json.dumps(first, indent=2, sort_keys=True)


@pytest.mark.parametrize(("idle", "waited", "held"), [(59, 119, True), (60, 0, False), (0, 120, False)])
def test_held_under_60_idle_and_120_waited(idle: int, waited: int, held: bool) -> None:
    facts = replace(_asks(("a", waited)), idle_seconds=float(idle))
    assert phone_report.report(facts)["asks"][0]["held"] is held


def test_unknown_idle_is_not_held() -> None:
    assert phone_report.report(_asks(("a", 0)))["asks"][0]["held"] is False


def test_every_ask_id_is_a_record_name() -> None:
    odd = ["a b", "_x", "é", "", "x" * 300, "a:b", "toolu-1", "wait-123"]
    windows = [
        _window(f"w{i}", pid=i, session=s, status="waiting", ask=_ask(key=k))
        for i, (k, s) in enumerate((k, s) for k in odd for s in odd)
    ]
    out = phone_report.report(_facts(*windows))
    assert len(out["asks"]) == len(windows)
    assert all(valid_record_name(a["id"]) for a in out["asks"])


def test_unset_deployment_is_default() -> None:
    for unset in ("", "  ", None):
        out = phone_report.report(_facts(deployment=unset))
        assert out["mac"]["id"] == out["mac"]["name"] == "default"


def test_blank_name_is_left_out() -> None:
    assert "name" not in phone_report.report(_facts(mac_name="  "))["mac"]["status"]
    assert phone_report.report(_facts(mac_name="Acme"))["mac"]["status"]["name"] == "Acme"


def test_outdated_counts_older_windows() -> None:
    out = phone_report.report(
        _facts(
            _window("a", version="2.1.9"),
            _window("b", version="2.1.10"),
            _window("c", version="2.1.10"),
            _window("d", agent="codex", version="0.1"),
        )
    )
    agents = {e["agent"]: e for e in out["mac"]["status"]["agents"]}
    assert agents["claude"] == {"agent": "claude", "version": "2.1.10", "windows": 3, "outdated": 1}
    assert agents["codex"]["outdated"] == 0


def test_question_category_follows_recommended() -> None:
    def category(rec: int | None) -> str:
        ask = _ask(kind="question", options=("a", "b"), recommended=rec)
        return str(phone_report.report(_facts(_window(status="waiting", ask=ask)))["asks"][0]["category"])

    assert category(2) == "ASK_CHOICE"
    assert category(None) == "ASK_CHOICE_NOREC"


def test_variant_is_time_sensitive_on_every_kind() -> None:
    cats = {"permission": "ASK_DECIDE_AUTH", "dialog": "ASK_AT_MAC"}
    for kind, cat in cats.items():
        out = phone_report.report(_facts(_window(status="waiting", ask=_ask(kind=kind))))
        assert out["asks"][0]["variant"] == "timeSensitive"
        assert out["asks"][0]["category"] == cat


def test_unknowns_are_left_out_not_false() -> None:
    status = phone_report.report(_facts())["mac"]["status"]
    for key in ("updateAvailable", "wakeNeedsPassword", "closed", "schedule"):
        assert key not in status
    known = phone_report.report(_facts(wake_needs_password=False))["mac"]["status"]
    assert known["wakeNeedsPassword"] is False


def test_empty_bosun_version_is_left_out() -> None:
    assert "bosunVersion" not in phone_report.report(_facts(bosun_version=""))["mac"]["status"]
    known = phone_report.report(_facts(bosun_version="v2026.12.05"))["mac"]["status"]
    assert known["bosunVersion"] == "v2026.12.05"


def test_kinds_are_strings_and_names_never_empty() -> None:
    out = phone_report.report(_asks(("a", 1)))
    assert all(isinstance(a["kind"], str) for a in out["asks"])
    assert phone_report.report(_facts(deployment="|", mac_name=""))["mac"]["name"]


def test_activity_states_and_doing() -> None:
    out = phone_report.report(
        _facts(
            _window("b", status="busy", item_title="x" * 90),
            _window("s", status="shell"),
            _window("i", status="idle"),
            _window("w", status="waiting", ask=_ask(title="Which?"), item_title="ignored"),
        )
    )
    act = {e["window"]: e for e in out["mac"]["status"]["activity"]}
    assert [act[n]["state"] for n in "bsiw"] == ["working", "working", "idle", "waiting"]
    assert act["b"]["doing"] == "x" * 60
    assert "doing" not in act["i"]
    assert act["w"]["doing"] == "Which?"


def test_since_falls_back_to_call_start() -> None:
    started = NOW - timedelta(seconds=30)
    w = _window(status="waiting", ask=_ask(started=started), status_since=NOW - timedelta(seconds=10))
    assert phone_report.report(_facts(w))["asks"][0]["since"] == "2026-12-04T09:29:50Z"
    w = _window(status="waiting", ask=_ask(started=started))
    assert phone_report.report(_facts(w))["asks"][0]["since"] == "2026-12-04T09:29:30Z"


def _shape(value: Any) -> Any:
    """Keys and JSON types, never values."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return type(value).__name__


def test_report_matches_the_phones_sample_shape() -> None:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    t = NOW
    facts = _facts(
        _window(
            "orchestrator",
            pid=4243,
            session="session-b",
            status="waiting",
            status_since=t,
            ask=_ask(
                key="toolu-0002",
                kind="question",
                title="Which export format?",
                body="b",
                options=("CSV", "JSON", "Parquet"),
                recommended=2,
                effect="e",
            ),
        ),
        _window(
            "dialog-win",
            pid=4244,
            session="session-c",
            status="waiting",
            status_since=t,
            ask=_ask(key="notif-0003", kind="dialog"),
        ),
        _window(
            "acme-api",
            pid=4242,
            session="session-a",
            status="waiting",
            status_since=t,
            ask=_ask(key="toolu-0001", yes="Yes", no="No", takes_text=True, effect="e"),
        ),
        schedule={"days": "MTWRF", "start": "09:00", "awakeUntil": "18:00", "startAtLogin": True},
        wake_needs_password=None,
        watch=("/Users/me/.local/state/bosun/signals",),
    )
    out = json.loads(json.dumps(phone_report.report(facts)))
    assert out["contract"] == sample["contract"]
    assert _shape(out["mac"]["status"]["schedule"]) == _shape(sample["mac"]["status"]["schedule"])
    assert _shape(out["mac"]["status"]["agents"]) == _shape(sample["mac"]["status"]["agents"])
    assert _shape(out["mac"]["status"]["activity"]) == _shape(sample["mac"]["status"]["activity"])
    assert out["watch"] and _shape(out["watch"]) == _shape(sample["watch"])
    by_kind = {a["kind"]: a for a in out["asks"]}
    for sample_ask in sample["asks"]:
        got = by_kind.get(sample_ask["kind"])
        if got is None:
            continue
        assert _shape(got) == _shape(sample_ask), sample_ask["kind"]
    assert set(by_kind) == {"permission", "question", "dialog"}
    # the sample's status keys, but those the facts here leave unknown or the relay owns
    owned = {"closed", "updateAvailable", "wakeNeedsPassword"}
    assert set(sample["mac"]["status"]) - set(out["mac"]["status"]) <= owned
    assert set(out["mac"]["status"]) <= set(sample["mac"]["status"])


def test_update_available_is_the_newer_version_string() -> None:
    # The phone decodes `updateAvailable` as `String?` (phone/Shared/Codec/Macs.swift, MacStatus), leniently:
    # a bool would be dropped silently. So a string when an update is known, and left out otherwise.
    status = phone_report.report(_facts(update_available="2026.12.2"))["mac"]["status"]
    assert status["updateAvailable"] == "2026.12.2"
    assert isinstance(status["updateAvailable"], str)
    assert "updateAvailable" not in phone_report.report(_facts(update_available=None))["mac"]["status"]


def test_a_naive_datetime_is_taken_as_utc() -> None:
    naive = NOW.replace(tzinfo=None)
    w = _window(status="waiting", status_since=naive, ask=_ask(started=NOW))
    out = phone_report.report(_facts(w, idle_seconds=1.0))
    assert out["asks"][0]["since"] == "2026-12-04T09:30:00Z"
    assert out["asks"][0]["held"] is True
