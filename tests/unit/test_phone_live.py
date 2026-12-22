"""lib/phone_live.py: the live facts behind `bosun phone report`: idle time, the slow cache, the windows."""

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import phone_answer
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


def test_forget_wake_drops_only_the_wake_answer(tmp_path: Path) -> None:
    """After `bosun settings allow-wake`: the next report finds the wake due, and asks sudo again."""
    phone_live.forget_wake(tmp_path)
    assert not (tmp_path / phone_live.SLOW_FILE).exists()
    phone_live.write_slow(tmp_path, update=("v2026.12.02", NOW), wake=(True, NOW))
    phone_live.forget_wake(tmp_path)
    assert phone_live.read_slow(tmp_path) == {
        "update": {"at": NOW.isoformat(timespec="seconds"), "available": "v2026.12.02"}
    }
    assert phone_live.due(phone_live.read_slow(tmp_path), NOW) == (False, True)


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


def test_exit_facts_are_the_windows_whose_agent_exited() -> None:
    gone = {"at": "2026-12-21T10:21:00+02:00", "text": "agent exited 10:21 (status 0)"}
    entries: list[dict[str, Any]] = [{"name": "a", "exit": None}, {"name": "b"}, {"name": "w", "exit": gone}]
    (found,) = phone_live.exit_facts(entries)
    assert (found.window, found.words) == ("w", "agent exited 10:21 (status 0)")
    assert found.at == datetime(2026, 12, 21, 8, 21, tzinfo=UTC)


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


def test_sessions_failing_or_garbage_is_never_no_windows() -> None:
    # task:2026-12-16/mdv5kr: a loaded Mac's sessions read ran past its time; read as no windows, the report
    # closed the phone's card and the answer said gone of an ask its hook still held
    def raising(_argv: list[str]) -> str:
        raise OSError("gone")

    def slow(_argv: list[str]) -> str:
        raise subprocess.TimeoutExpired("bosun", 20)

    for run, why in (
        (raising, "could not be read (OSError)"),
        (slow, "took over 20 s"),
        (lambda _a: "", "could not be read (JSONDecodeError)"),
        (lambda _a: "not json", "could not be read (JSONDecodeError)"),
        (lambda _a: '{"a": 1}', "printed no list"),
    ):
        with pytest.raises(phone_answer.WindowsUnread, match=re.escape(why)):
            phone_live.sessions(run, "bosun")
    assert phone_live.sessions(lambda _a: "[]", "bosun") == []
    assert phone_live.sessions(lambda _a: '[{"name": "a"}, 3]', "bosun") == [{"name": "a"}]


def test_the_windows_get_longer_than_other_reads() -> None:
    assert phone_live.seconds_for(["bosun", "sessions", "--json"]) == phone_live.SESSIONS_SECONDS
    assert phone_live.seconds_for(["ioreg", "-c", "IOHIDSystem"]) == phone_live.COMMAND_SECONDS
    assert phone_live.COMMAND_SECONDS < phone_live.SESSIONS_SECONDS < 30  # the relay's report timeout


def test_bosun_version_without_git_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_git(_root: Path) -> str:
        raise FileNotFoundError("git")

    monkeypatch.setattr(versions, "commit_of", no_git)
    assert phone_live.bosun_version() == ""


def test_facts_survive_failing_reads_but_the_windows(tmp_path: Path) -> None:
    def run(argv: list[str]) -> str:
        if argv[1:] == phone_live.SESSIONS:
            return "[]"
        raise OSError("nothing runs")

    env = {"BOSUN_STATE_DIR": str(tmp_path)}
    found = phone_live.facts(env, NOW, run=run, spawn=lambda: None)
    assert found.windows == () and found.running is False and found.idle_seconds is None


def test_a_report_without_its_windows_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unread(*_args: Any, **_kwargs: Any) -> Any:
        raise phone_answer.WindowsUnread("bosun sessions --json took over 20 s")

    monkeypatch.setenv("BOSUN_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(phone_live, "facts", unread)
    assert phone_live.main(["report", "--json"]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "took over 20 s" in out.err  # no report: the relay keeps its asks open


def test_wake_password_only_with_bosun_wake(tmp_path: Path) -> None:
    started: list[int] = []
    _cache(tmp_path, NOW - timedelta(hours=1), NOW - timedelta(minutes=11), needs=True)
    assert phone_live.due(phone_live.read_slow(tmp_path), NOW, wake=False) == (False, False)
    assert phone_live.slow_facts(tmp_path, NOW, lambda: started.append(1), wake=False) == (None, None)
    assert started == []  # nothing due: no refresh, no sudo
    assert phone_live.wake_set({"BOSUN_WAKE": "1"}) and not phone_live.wake_set({"BOSUN_WAKE": "0"})
    assert not phone_live.wake_set({})
    env = {"BOSUN_STATE_DIR": str(tmp_path), "BOSUN_WAKE": "0"}
    assert phone_live.facts(env, NOW, run=_no_windows, spawn=lambda: None).wake_locked is None
    env["BOSUN_WAKE"] = "1"
    assert phone_live.facts(env, NOW, run=_no_windows, spawn=lambda: None).wake_locked is True


def _no_windows(argv: list[str]) -> str:
    return "[]" if argv[1:] == phone_live.SESSIONS else ""


def _claude_window(name: str = "w", status: str = "idle") -> dict[str, Any]:
    return {"name": name, "harness": "claude", "agent": {"pid": 7, "sessionId": "s", "status": status}}


def test_watch_names_each_in_use_readers_folders_once_sorted(tmp_path: Path) -> None:
    import claude_state

    reader = claude_state.PROFILE.asks
    assert reader is not None
    entries = [_claude_window("a"), _claude_window("b"), {"name": "c", "agent": None}]
    expected = tuple(sorted({str(p) for p in reader.watch(tmp_path)} | {str(tmp_path)}))
    assert phone_live.watch_folders(entries, tmp_path) == expected
    assert len(expected) == 4  # signals, sessions, the bridge's folder, the state folder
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
    """An Edit or a Read permission, or a Bash one whose body was cut: the phone gets no buttons, its words
    kept, a title that says it is a permission and a line that says why only the Mac answers it."""
    import types
    from dataclasses import replace

    import agent_state
    import claude_prompts
    import claude_state
    from agent_files import PendingCall

    reader = claude_state.PROFILE.asks
    assert reader is not None
    asked: dict[str, Any] = {}

    def read(agent: Any, _state: Path, window: str) -> Any:
        call = PendingCall("toolu_1", asked["tool"], asked["input"], NOW)
        return claude_prompts.permission_ask(window, call, NOW, folder=agent["cwd"])

    profile = replace(claude_state.PROFILE, asks=replace(reader, read=read))
    monkeypatch.setitem(agent_state.AGENTS, "claude", types.SimpleNamespace(PROFILE=profile))
    window = _claude_window(name="phone", status="waiting")
    window["agent"]["cwd"] = "/Users/me/acme/phone"
    long_command = "echo " + "x" * 2000
    for tool, tool_input, title, why in (
        ("Bash", {"command": "touch probe-digit"}, "phone wants to run a command", None),
        (
            "Edit",
            {"file_path": "/Users/me/acme/phone/a.py"},
            "phone wants to change a file",
            claude_prompts.WHY_TOOL.format(tool="Edit"),
        ),
        (
            "Read",
            {"file_path": "/Users/me/.claude/uploads/s/shot.png"},
            "phone wants to read a file outside its folder",
            claude_prompts.WHY_TOOL.format(tool="Read"),
        ),
        ("Bash", {"command": long_command}, "phone wants to run a command", claude_prompts.WHY_LONG_COMMAND),
    ):
        asked.update(tool=tool, input=tool_input)
        ask = phone_live.window_facts([window], Path("."), lambda _w: None, NOW)[0].ask
        assert ask is not None and ask.title == title, (tool, ask)
        assert ask.kind == ("permission" if why is None else "dialog"), (tool, ask)
        if why is not None:
            assert ask.key == "toolu_1" and ask.yes is None and ask.effect == why
            assert "Only the Mac can answer it" in why and len(why) <= claude_prompts.EFFECT_CHARS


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


def test_the_report_reads_proposals_from_the_ledger(tmp_path: Path) -> None:
    proposal = {"action": "accept it", "proposed_at": "2026-12-04T09:00:00+00:00"}
    item = {"id": "task:2026-12-04/aaaaaa", "kind": "task", "state": "proposed", "proposal": proposal}
    (tmp_path / "ledger.json").write_text(json.dumps({"items": {item["id"]: item}}))
    env = {"BOSUN_STATE_DIR": str(tmp_path), "BOSUN_ORCHESTRATOR": "boss"}
    found = phone_live.facts(env, NOW, run=lambda _a: "[]", spawn=lambda: None)
    assert [p.item_id for p in found.proposals] == [item["id"]]
    assert found.window == "boss"


def test_no_ledger_is_no_proposals(tmp_path: Path) -> None:
    assert phone_live.ledger_items(tmp_path) == []
    (tmp_path / "ledger.json").write_text("not json")
    assert phone_live.ledger_items(tmp_path) == []


def test_answering_a_proposal_goes_to_the_ledger(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A proposal's id is answered in the ledger (lib/phone_proposals.py), never typed into a window: one no
    longer there is exit 3, and text is refused."""
    import argparse

    env = {"BOSUN_STATE_DIR": str(tmp_path)}
    args = argparse.Namespace(
        id="proposal:abc:0000000000000001", choice="Approve", text=None, json=True, answer=""
    )
    assert phone_live.answer_command(env, args) == 3
    out = json.loads(capsys.readouterr().out)
    assert out["answered"] is False and "changed or was settled" in out["error"]
    assert out["reason"] == "changed"
    args = argparse.Namespace(
        id="proposal:abc:0000000000000001", choice="Yes", text=None, json=True, answer=""
    )
    assert phone_live.answer_command(env, args) == 4
    assert json.loads(capsys.readouterr().out)["reason"] == "label-unknown"


def test_text_to_a_proposal_is_a_note_from_the_phone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--text - on a proposal's id is Other… (lib/phone_notes.py): checked, then the proposal found again;
    none of it typed into a window."""
    import argparse
    import io

    env = {"BOSUN_STATE_DIR": str(tmp_path)}
    args = argparse.Namespace(
        id="proposal:abc:0000000000000001", choice=None, text="-", json=True, answer="r-1"
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("/model opus\n"))
    assert phone_live.answer_command(env, args) == 4
    assert json.loads(capsys.readouterr().out)["reason"] == "text-refused"
    monkeypatch.setattr("sys.stdin", io.StringIO("reject: not before Monday\n"))
    assert phone_live.answer_command(env, args) == 3
    assert json.loads(capsys.readouterr().out)["reason"] == "changed"


def test_a_long_command_is_answerable_only_while_the_agent_s_hook_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shown whole on the phone, answered through `bosun hook decide` alone: without a waiting hook it is at
    the Mac, its whole command dropped; the hook is asked only for such an ask."""
    import types
    from dataclasses import replace

    import agent_state
    import claude_prompts
    import claude_state
    from agent_files import PendingCall

    reader = claude_state.PROFILE.asks
    assert reader is not None and reader.decide is not None
    command = "echo " + "x" * 2000
    asked: dict[str, Any] = {"command": command, "waits": False, "looked": 0}

    def read(_agent: Any, _state: Path, window: str) -> Any:
        return claude_prompts.permission_ask(
            window, PendingCall("toolu_1", "Bash", {"command": asked["command"]}, NOW), NOW
        )

    def waiting(_state: Path, window: str, key: str, session: str) -> bool:
        asked["looked"] += 1
        assert (window, key, session) == ("w", "toolu_1", "s"), (window, key, session)
        return bool(asked["waits"])

    decide = replace(reader.decide, waiting=waiting)
    profile = replace(claude_state.PROFILE, asks=replace(reader, read=read, decide=decide))
    monkeypatch.setitem(agent_state.AGENTS, "claude", types.SimpleNamespace(PROFILE=profile))
    entries = [_claude_window(status="waiting")]

    def ask_now() -> Any:
        return phone_live.window_facts(entries, Path("."), lambda _w: None, NOW)[0].ask

    asked["waits"] = True
    ask = ask_now()
    assert (ask.kind, ask.command, ask.yes) == ("permission", command, "Yes")
    asked["waits"] = False
    ask = ask_now()
    assert (ask.kind, ask.command, ask.effect) == ("dialog", "", claude_prompts.WHY_LONG_COMMAND)
    looked, asked["command"], asked["waits"] = asked["looked"], "touch probe-digit", True
    assert ask_now().kind == "permission" and asked["looked"] == looked  # a short one never asks the hook


LONG_WINDOW, LONG_SESSION, LONG_CALL = "acme-api", "session-long", "toolu_long"
LONG_COMMAND = "npm run export -- " + "--customer acme-" * 60


def _long_hook(state: Path, monkeypatch: pytest.MonkeyPatch, said: list[str]) -> Any:
    """The real hook started at LONG_CALL, a long Bash call bound by its signal line, and waiting: its request
    on disk. Claude Code's own record and transcript are not here, so the call ends only by its signals."""
    import threading
    import time

    import claude_bridge
    import prompt_bridge
    import signals

    request = {
        "hook_event_name": "PermissionRequest",
        "session_id": LONG_SESSION,
        "tool_name": "Bash",
        "tool_input": {"command": LONG_COMMAND},
    }
    made = signals.signal_from({**request, "hook_event_name": "PreToolUse", "tool_use_id": LONG_CALL}, NOW)
    assert made is not None
    signals.append(state, LONG_WINDOW, made, 1 << 20)

    class Live(claude_bridge.Live):
        def ended(self) -> bool:
            return self.signal_ended()

    monkeypatch.setattr(claude_bridge, "Live", Live)
    monkeypatch.setattr(claude_bridge, "DEADLINE_SECONDS", 30)
    hook = threading.Thread(target=lambda: said.append(claude_bridge.hook(LONG_WINDOW, request, state)))
    hook.start()
    deadline = time.monotonic() + 10  # a failsafe against a hang, not a timing assumption
    while not prompt_bridge.waiting(state, LONG_WINDOW, LONG_CALL, LONG_SESSION):
        assert time.monotonic() < deadline and hook.is_alive(), "the hook never filed its request"
        time.sleep(0.05)
    return hook


def test_a_long_command_end_to_end_through_the_real_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hook (`bosun hook decide`'s code) waiting at a long Bash call, its request on disk: the report
    sends it whole under the `-whole` id, `bosun phone answer`'s live ports hand Yes to that hook, which
    prints allow; once it is gone the prompt is a dialog and the whole id is gone. Only the transcript read
    and `bosun sessions` are stand-ins; the binding, the request files and the Decider are the real ones."""
    import types
    from dataclasses import replace

    import agent_state
    import claude_prompts
    import claude_state
    import phone_answer
    from agent_files import PendingCall

    reader = claude_state.PROFILE.asks
    assert reader is not None and reader.decide is not None

    def read(_agent: Any, _state: Path, name: str) -> Any:
        pending = PendingCall(LONG_CALL, "Bash", {"command": LONG_COMMAND}, NOW)
        return claude_prompts.permission_ask(name, pending, NOW)

    profile = replace(claude_state.PROFILE, asks=replace(reader, read=read))
    monkeypatch.setitem(agent_state.AGENTS, "claude", types.SimpleNamespace(PROFILE=profile))
    entry = {
        "name": LONG_WINDOW,
        "harness": "claude",
        "agent": {"pid": 7, "sessionId": LONG_SESSION, "status": "waiting"},
    }
    said: list[str] = []
    hook = _long_hook(tmp_path, monkeypatch, said)

    def ports() -> phone_live.LivePorts:
        return phone_live.LivePorts({"BOSUN_STATE_DIR": str(tmp_path)}, run=lambda _argv: json.dumps([entry]))

    (whole_id,) = ports().asks()
    assert whole_id == f"{LONG_CALL}-whole:7:{LONG_SESSION}"
    ask = phone_live.window_facts([entry], tmp_path, lambda _w: None, NOW)[0].ask
    assert ask is not None and ask.command == LONG_COMMAND
    outcome = phone_answer.answer(whole_id, "Yes", None, ports())
    hook.join(timeout=30)
    assert (outcome.exit, outcome.reason) == (0, None), outcome
    assert json.loads(said[0])["hookSpecificOutput"]["decision"]["behavior"] == "allow"

    left = ports().asks()  # the answer's lock is held until the process exits: no second answer here
    assert whole_id not in left
    at_mac = [(i, a.kind, a.command) for i, (_n, a) in left.items()]
    assert at_mac == [(f"{LONG_CALL}:7:{LONG_SESSION}", "dialog", "")]
