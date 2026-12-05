"""lib/phone_live.py: the live facts behind `bosun phone report`: idle time, the slow cache, the windows."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import phone_live
import pytest
import update_lookup
import versions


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
        body["wake"] = {"at": wake_at.isoformat(), "locked": over.get("needs")}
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
    assert cache["wake"]["locked"] is True
    assert [p.name for p in tmp_path.iterdir()] == [phone_live.SLOW_FILE]


def test_write_slow_cut_short_leaves_no_temporary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A write that fails before the rename (a full disk, a refused rename) removes its temporary file."""
    phone_live.write_slow(tmp_path, update=("v2026.12.02", NOW))

    def refuse(*_: Any) -> None:
        raise OSError("no space left on device")

    monkeypatch.setattr("phone_live.os.replace", refuse)
    with pytest.raises(OSError):
        phone_live.write_slow(tmp_path, wake=(True, NOW))
    assert [p.name for p in tmp_path.iterdir()] == [phone_live.SLOW_FILE]
    assert "wake" not in phone_live.read_slow(tmp_path)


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
    found = phone_live.window_facts(entries, Path("."), lambda _window: None, NOW)
    assert [w.name for w in found] == ["b"]
    assert found[0].pid == 7 and found[0].session == "s-b" and found[0].agent == "claude"
    assert found[0].status_since == datetime.fromtimestamp(1_796_400_000, UTC)


def _waiting(**agent: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": "w",
            "harness": "no-reader-agent",  # not in AGENTS: its asks are dialogs
            "agent": {"pid": 7, "sessionId": "s", "status": "waiting", **agent},
        }
    ]


def _ask_at(now: datetime, **agent: Any) -> Any:
    return phone_live.window_facts(_waiting(**agent), Path("."), lambda _w: None, now)[0].ask


def test_dialog_key_is_stable_across_reports_without_a_status_time() -> None:
    first, later = _ask_at(NOW), _ask_at(NOW + timedelta(minutes=5))
    assert first.key == later.key == "wait-0"
    assert first.started == NOW and later.started == NOW + timedelta(minutes=5)


def test_dialog_key_follows_the_status_time_when_there_is_one() -> None:
    ask = _ask_at(NOW, statusUpdatedAt=1_796_400_000_000)
    assert ask.key == "wait-1796400000000"
    assert ask.started == datetime.fromtimestamp(1_796_400_000, UTC)


def test_sessions_failing_or_garbage_is_no_windows() -> None:
    def raising(_argv: list[str]) -> str:
        raise OSError("gone")

    def slow(_argv: list[str]) -> str:
        raise subprocess.TimeoutExpired("bosun", 10)

    assert phone_live.sessions(raising, "bosun") == []
    assert phone_live.sessions(slow, "bosun") == []
    assert phone_live.sessions(lambda _a: "not json", "bosun") == []
    assert phone_live.sessions(lambda _a: '{"a": 1}', "bosun") == []
    assert phone_live.sessions(lambda _a: '[{"name": "a"}, 3]', "bosun") == [{"name": "a"}]


def test_bosun_version_without_git_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_git(_root: Path) -> str:
        raise FileNotFoundError("git")

    monkeypatch.setattr(versions, "commit_of", no_git)
    assert phone_live.bosun_version() == ""


def test_facts_survive_a_failing_sessions_command(tmp_path: Path) -> None:
    def run(argv: list[str]) -> str:
        raise OSError("nothing runs")

    env = {"BOSUN_STATE_DIR": str(tmp_path)}
    found = phone_live.facts(env, NOW, run=run, spawn=lambda: None)
    assert found.windows == () and found.running is False and found.idle_seconds is None


def test_wake_password_only_with_bosun_wake(tmp_path: Path) -> None:
    started: list[int] = []
    _cache(tmp_path, NOW - timedelta(hours=1), NOW - timedelta(minutes=11), needs=True)
    assert phone_live.due(phone_live.read_slow(tmp_path), NOW, wake=False) == (False, False)
    assert phone_live.slow_facts(tmp_path, NOW, lambda: started.append(1), wake=False) == (None, None)
    assert started == []  # nothing due: no refresh, no sudo
    assert phone_live.wake_set({"BOSUN_WAKE": "1"}) and not phone_live.wake_set({"BOSUN_WAKE": "0"})
    assert not phone_live.wake_set({})
    env = {"BOSUN_STATE_DIR": str(tmp_path), "BOSUN_WAKE": "0"}
    assert phone_live.facts(env, NOW, run=lambda _a: "", spawn=lambda: None).wake_locked is None
    env["BOSUN_WAKE"] = "1"
    assert phone_live.facts(env, NOW, run=lambda _a: "", spawn=lambda: None).wake_locked is True


def _claude_window(name: str = "w", status: str = "idle") -> dict[str, Any]:
    return {"name": name, "harness": "claude", "agent": {"pid": 7, "sessionId": "s", "status": status}}


def test_watch_names_each_in_use_readers_folders_once_sorted(tmp_path: Path) -> None:
    import claude_state

    reader = claude_state.PROFILE.asks
    assert reader is not None
    entries = [_claude_window("a"), _claude_window("b"), {"name": "c", "agent": None}]
    expected = tuple(sorted({str(p) for p in reader.watch(tmp_path)} | {str(tmp_path)}))
    assert phone_live.watch_folders(entries, tmp_path) == expected
    assert len(expected) == 3
    # the state folder alone: a ledger write (a proposal) replaces ledger.json there
    assert phone_live.watch_folders([{"name": "x", "harness": "no-reader-agent", "agent": {}}], tmp_path) == (
        str(tmp_path),
    )
    sessions = json.dumps(entries)
    found = phone_live.facts(
        {"BOSUN_STATE_DIR": str(tmp_path)}, NOW, run=lambda _a: sessions, spawn=lambda: None
    )
    assert found.watch == expected


def test_a_permission_the_answer_cannot_verify_is_a_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    """An Edit permission, or a Bash one whose body was cut: the phone gets no buttons, its words kept."""
    import types
    from dataclasses import replace

    import agent_state
    import claude_prompts
    import claude_state
    from agent_files import PendingCall

    reader = claude_state.PROFILE.asks
    assert reader is not None
    asked: dict[str, Any] = {}

    def read(_agent: Any, _state: Path, window: str) -> Any:
        return claude_prompts.permission_ask(
            window, PendingCall("toolu_1", asked["tool"], asked["input"], NOW), NOW
        )

    profile = replace(claude_state.PROFILE, asks=replace(reader, read=read))
    monkeypatch.setitem(agent_state.AGENTS, "claude", types.SimpleNamespace(PROFILE=profile))
    entries = [_claude_window(status="waiting")]
    for tool, tool_input, kind in (
        ("Bash", {"command": "touch probe-digit"}, "permission"),
        ("Edit", {"file_path": "/Users/me/acme/a.py"}, "dialog"),
        ("Bash", {"command": "echo " + "x" * 2000}, "dialog"),
    ):
        asked.update(tool=tool, input=tool_input)
        ask = phone_live.window_facts(entries, Path("."), lambda _w: None, NOW)[0].ask
        assert ask is not None and ask.kind == kind, (tool, ask)
        if kind == "dialog":
            assert ask.key == "toolu_1" and ask.yes is None and ask.effect == phone_live.AT_THE_MAC
            assert ask.title  # what it asks, kept


def test_refresh_slow_writes_the_wake_before_the_update_look(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []

    def look(channel: str, state_dir: Path) -> Any:
        seen.append(phone_live.read_slow(state_dir))
        raise RuntimeError("the network look is cut short")

    monkeypatch.setattr(update_lookup, "answer", look)
    with pytest.raises(RuntimeError):
        phone_live.refresh_slow({"BOSUN_STATE_DIR": str(tmp_path)}, "no", NOW)
    assert seen and seen[0]["wake"]["locked"] is True
    assert phone_live.read_slow(tmp_path)["wake"]["locked"] is True


# ---- proposals ------------------------------------------------------------------------------------------


def _item(
    item_id: str, proposal: dict[str, Any] | None, state: str = "proposed", **more: Any
) -> dict[str, Any]:
    kind = item_id.split(":", 1)[0]
    kind = {"out": "outreach", "learn": "learning"}.get(kind, kind)
    return {
        "id": item_id,
        "kind": kind,
        "state": state,
        "title": f"title of {item_id}",
        "proposal": proposal,
        **more,
    }


SPEC = {"type": "run", "command": "gh pr merge 7 --squash"}


def test_proposal_facts_are_the_proposals_that_need_you() -> None:
    import approvals

    at = "2026-12-04T09:00:00+00:00"
    approved = {
        "action": "a",
        "proposed_at": at,
        "spec": SPEC,
        "approval": {"hash": approvals.spec_hash(SPEC)},
    }
    stale = dict(approved, approval={"hash": "an-earlier-spec"})
    failed = dict(approved, approval={"hash": approvals.spec_hash(SPEC), "used_at": at, "failed": True})
    items = [
        _item("task:2026-12-04/aaaaaa", {"action": "accept it", "proposed_at": at}),
        _item("task:2026-12-04/bbbbbb", {"action": "run: x", "proposed_at": at, "spec": SPEC}),
        _item("task:2026-12-04/cccccc", approved),  # approved, waiting on the orchestrator: not you
        _item("task:2026-12-04/dddddd", stale),  # approved an earlier version: you again
        _item("task:2026-12-04/eeeeee", failed),  # its approved call failed: you again
        _item("task:2026-12-04/ffffff", {"action": "b", "proposed_at": at}, state="done"),  # closed
        _item("task:2026-12-04/gggggg", None),  # no proposal
        _item("task:2026-12-04/hhhhhh", {"action": "c", "proposed_at": "not a time"}),
    ]
    found = {p.item_id: p for p in phone_live.proposal_facts(items)}
    assert sorted(found) == [
        "task:2026-12-04/aaaaaa",
        "task:2026-12-04/bbbbbb",
        "task:2026-12-04/dddddd",
        "task:2026-12-04/eeeeee",
    ]
    assert found["task:2026-12-04/aaaaaa"].spec_hash is None
    assert found["task:2026-12-04/bbbbbb"].spec_hash == approvals.spec_hash(SPEC)
    assert found["task:2026-12-04/eeeeee"].failed_at == at
    assert found["task:2026-12-04/dddddd"].failed_at is None


def test_proposal_texts_are_redacted() -> None:
    action = "Slack DM to marco@example.com: the token is ghp_" + "a" * 36
    (found,) = phone_live.proposal_facts(
        [_item("out:x/1", {"action": action, "proposed_at": "2026-12-04T09:00"})]
    )
    assert "marco@example.com" not in found.action and "ghp_" not in found.action
    assert found.proposed_at.tzinfo is not None


def test_a_malformed_spec_has_no_hash() -> None:
    proposal = {"action": "a", "proposed_at": "2026-12-04T09:00:00+00:00", "spec": {"type": "slack"}}
    (found,) = phone_live.proposal_facts([_item("task:2026-12-04/aaaaaa", proposal)])
    assert found.spec_hash is None


def test_the_report_reads_proposals_from_the_ledger(tmp_path: Path) -> None:
    proposal = {"action": "accept it", "proposed_at": "2026-12-04T09:00:00+00:00"}
    item = _item("task:2026-12-04/aaaaaa", proposal)
    (tmp_path / "ledger.json").write_text(json.dumps({"items": {item["id"]: item}}))
    env = {"BOSUN_STATE_DIR": str(tmp_path), "BOSUN_ORCHESTRATOR": "boss"}
    found = phone_live.facts(env, NOW, run=lambda _a: "[]", spawn=lambda: None)
    assert [p.item_id for p in found.proposals] == [item["id"]]
    assert found.window == "boss"


def test_no_ledger_is_no_proposals(tmp_path: Path) -> None:
    assert phone_live.ledger_items(tmp_path) == []
    (tmp_path / "ledger.json").write_text("not json")
    assert phone_live.ledger_items(tmp_path) == []


def test_answering_a_proposal_refuses(capsys: pytest.CaptureFixture[str]) -> None:
    import argparse

    args = argparse.Namespace(id="proposal:abc:0000000000000001", choice="Approve", text=None, json=True)
    assert phone_live.answer_command({}, args) == 4
    out = json.loads(capsys.readouterr().out)
    assert out["answered"] is False and "at the Mac" in out["error"]
    assert out["reason"] == "kind-not-answered"
