#!/usr/bin/env python3
"""Claude Code's decision bridge: the PermissionRequest hook that takes the phone's answer while its prompt
waits, with no keys and no screen (design: docs/design/prompt-answers.md; the files: lib/prompt_bridge.py).

Usage: claude_bridge.py hook --window <window>    (the PermissionRequest payload on stdin; never fails)

`bosun launch` adds it as `bosun hook decide --window <w>` with BOSUN_PHONE_BRIDGE (and the signal hooks,
which it binds by), with a timeout of HOOK_TIMEOUT_SECONDS. What it rests on was measured on Claude Code
2.1.337 (tests/fixtures/claude/prompts/2.1.337/, and the live part phone-answer re-checks it):

- the dialog shows while the hook runs, and the keyboard still answers it: a terminal answer wins, the hook is
  not killed, and its later decision is ignored;
- a decision reaches only the request whose hook printed it, never a later prompt;
- `allow` with `updatedInput` (the input plus `answers: {<question>: <label>}`) answers an AskUserQuestion;
  `allow` and `deny` (with a message) answer a Bash permission;
- a hook that prints nothing, or times out, leaves the dialog as it was.

It answers only what the phone may answer (a single-choice question, a Bash command: `claude_prompts`' scope),
only for the window's own Claude (no `agent_id`: a subagent's prompt stays at the Mac), and only once it has
bound the request to its call: the PermissionRequest names no call, so the call is the one PreToolUse line of
this session and turn with the same tool and input digest and no end. None, or two: it decides nothing. It
prints nothing, and exits 0, in every other case, so Claude Code shows its own dialog; a problem is an ERROR
line in the hook log.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_prompts
import prompt_bridge
import signals
from agent_files import Decision


HOOK_TIMEOUT_SECONDS = 3600  # its `timeout` in the launch settings (lib/common.sh's bridge_hook_settings)
DEADLINE_SECONDS = HOOK_TIMEOUT_SECONDS - 60  # it gives up, deciding nothing, before Claude Code stops it
BIND_SECONDS = 2.0  # how long it waits for its call's PreToolUse line, which an async hook writes
SETTLE_SECONDS = 5.0  # a record not yet "waiting" this long after the request means the prompt is not up
DENY_MESSAGE = "Declined from the phone."
SCOPE_TOOLS = (claude_prompts.ASK_USER_TOOL, *claude_prompts.VERIFIED_TOOLS)
ENDS = (signals.STOP, signals.STOP_FAILURE, signals.SESSION_END)


def in_scope(payload: Mapping[str, Any]) -> bool:
    """Whether the request is one the phone may answer: the window's own PermissionRequest for a question or a
    Bash command."""
    return (
        payload.get("hook_event_name") == signals.PERMISSION_REQUEST
        and not payload.get("agent_id")
        and payload.get("tool_name") in SCOPE_TOOLS
        and isinstance(payload.get("tool_input"), Mapping)
        and bool(payload.get("session_id"))
    )


def bind(payload: Mapping[str, Any], entries: Sequence[Mapping[str, Any]]) -> str | None:
    """The call the request is about, from the session's signal lines (newest first): the one PreToolUse of
    this turn with the request's tool and input digest and no end; None for none or several."""
    digest = signals.input_digest(payload.get("tool_input"))
    started: list[str] = []
    ended: set[str] = set()
    for entry in this_turn(entries):
        call = str(entry.get("tool_use_id") or "")
        if entry["event"] != signals.PRE_TOOL_USE:
            ended.add(call)
        elif entry.get("kind") == payload.get("tool_name") and entry.get("input_sha") == digest:
            started.append(call)
    open_calls = [call for call in started if call not in ended]
    return open_calls[0] if len(open_calls) == 1 else None


def this_turn(entries: Sequence[Mapping[str, Any]]) -> Iterator[Mapping[str, Any]]:
    """The window's own Claude's call lines (no subagent's) since the turn began, newest first."""
    for entry in entries:
        if entry.get("event") in claude_prompts.TURN_BOUNDARIES:
            return
        if entry.get("tool_use_id") and not entry.get("agent") and entry.get("event") in signals.TOOL_EVENTS:
            yield entry


def allow(updated: Mapping[str, Any] | None = None) -> dict[str, Any]:
    decision: dict[str, Any] = {"behavior": "allow"}
    if updated is not None:
        decision["updatedInput"] = dict(updated)
    return {"hookSpecificOutput": {"hookEventName": signals.PERMISSION_REQUEST, "decision": decision}}


def deny() -> dict[str, Any]:
    """No, as Escape at the dialog says it: the call refused and the turn stopped (`interrupt`), so the window
    takes input again, for the phone's text to follow as a prompt of its own."""
    decision = {"behavior": "deny", "message": DENY_MESSAGE, "interrupt": True}
    return {"hookSpecificOutput": {"hookEventName": signals.PERMISSION_REQUEST, "decision": decision}}


def answered(tool_input: Mapping[str, Any], position: int | None) -> dict[str, Any] | None:
    """The question's input with its answer: the option at <position>, by the question's own text and label as
    Claude Code holds them (never the ask's, which may be redacted or cut)."""
    question = claude_prompts.one_question(tool_input)
    if question is None or position is None or not 1 <= position <= len(question["options"]):
        return None
    label = question["options"][position - 1].get("label")
    if not isinstance(label, str):
        return None
    return {**tool_input, "answers": {question["question"]: label}}


def output(payload: Mapping[str, Any], decision: Decision) -> dict[str, Any] | None:
    """What the hook prints for <decision>, or None when it does not fit the request (it decides nothing)."""
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, Mapping):
        return None
    if payload.get("tool_name") == claude_prompts.ASK_USER_TOOL:
        updated = answered(tool_input, decision.position) if decision.choice == "option" else None
        return allow(updated) if updated is not None else None
    return {"yes": allow(), "no": deny()}.get(decision.choice)


# ---- the hook's live ports ---------------------------------------------------------------------------


class Live:
    """prompt_bridge.HookPorts for one request: the call ended when the session's signals say so (its
    PostToolUse, the turn's end), its transcript has the call's result, or its record no longer waits."""

    def __init__(
        self,
        state: Path,
        window: str,
        call: str,
        payload: Mapping[str, Any],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.state, self.window, self.call, self.clock = state, window, call, clock
        self.session = str(payload["session_id"])
        transcript = payload.get("transcript_path")
        self.transcript = Path(transcript) if isinstance(transcript, str) and transcript else None
        self.started = clock()
        self.seen_waiting = False
        self.pid: int | None = None

    def now(self) -> float:
        return self.clock()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def signal_ended(self) -> bool:
        for entry in signals.Signals.load(self.state, self.window, self.session).entries:
            if entry.get("event") in ENDS:
                return True
            if entry.get("tool_use_id") == self.call and entry.get("event") in signals.TOOL_EVENTS[1:]:
                return True
            if entry.get("tool_use_id") == self.call:  # its own PreToolUse: nothing older counts
                return False
        return False

    def record_ended(self) -> bool:
        """The session's record gone, or no longer waiting once it was (or past SETTLE_SECONDS)."""
        import claude_state  # noqa: PLC0415 (heavy; only the live hook needs it)

        if self.pid is None:
            self.pid = claude_state.live_pid(self.session)
        entry = claude_state.record(self.pid) if self.pid is not None else None
        if entry is None or entry.get("sessionId") != self.session:
            return self.clock() - self.started > SETTLE_SECONDS
        if entry.get("status") == "waiting":
            self.seen_waiting = True
            return False
        return self.seen_waiting or self.clock() - self.started > SETTLE_SECONDS

    def transcript_ended(self) -> bool:
        if self.transcript is None:
            return False
        import claude_state  # noqa: PLC0415 (heavy; only the live hook needs it)

        return self.call in claude_prompts.transcript_calls(claude_state.transcript_tail(self.transcript))[1]

    def ended(self) -> bool:
        return self.signal_ended() or self.record_ended() or self.transcript_ended()

    def claim(self) -> Decision | None:
        return prompt_bridge.claim(self.state, self.window, self.call, self.session)

    def touch(self) -> None:
        prompt_bridge.touch(self.state, self.window, self.call)


def bound_call(
    state: Path,
    window: str,
    payload: Mapping[str, Any],
    sleep: Callable[[float], None],
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """bind, waiting up to BIND_SECONDS for the call's PreToolUse line to land."""
    deadline = clock() + BIND_SECONDS
    while True:
        entries = signals.Signals.load(state, window, str(payload["session_id"])).entries
        call = bind(payload, entries)
        if call is not None or clock() >= deadline:
            return call
        sleep(0.2)


def hook(window: str, payload: Mapping[str, Any], state: Path) -> str:
    """What the hook prints: the phone's decision as Claude Code takes it, or "" to decide nothing."""
    if not in_scope(payload):
        return ""
    call = bound_call(state, window, payload, time.sleep)
    if call is None:
        return ""
    session = str(payload["session_id"])
    prompt_bridge.request(state, window, call, session, str(payload["tool_name"]))
    try:
        decision = prompt_bridge.wait(Live(state, window, call, payload), DEADLINE_SECONDS)
        printed = output(payload, decision) if decision is not None else None
        return json.dumps(printed) if printed is not None else ""
    finally:
        prompt_bridge.clear(state, window, call)


def log_line(env: Mapping[str, str], message: str) -> None:
    """One stamped line in the hook log (stderr when there is no log folder): never on stdout, which is the
    hook's answer."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} [hook] {message}\n"
    log_dir = env.get("BOSUN_LOG_DIR")
    with contextlib.suppress(OSError):
        if log_dir:
            Path(log_dir).mkdir(parents=True, exist_ok=True)
            with (Path(log_dir) / f"hook-{datetime.now():%Y-%m-%d}.log").open("a") as out:
                out.write(line)
            return
        sys.stderr.write(line)


def main(argv: Sequence[str], env: Mapping[str, str]) -> int:
    parser = argparse.ArgumentParser(prog="claude_bridge.py")
    parser.add_argument("command", choices=("hook",))
    parser.add_argument("--window", required=True)
    args = parser.parse_args(list(argv))
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        said = hook(args.window, payload if isinstance(payload, dict) else {}, Path(env["BOSUN_STATE_DIR"]))
    except Exception as error:  # noqa: BLE001 (a failing hook must decide nothing: Claude Code shows its dialog)
        log_line(env, f"ERROR: bosun hook decide --window {args.window} failed: {error!r}")
        return 0
    if said:
        sys.stdout.write(said + "\n")
        sys.stdout.flush()
        log_line(env, f"decide: {args.window} {payload.get('tool_name')} answered from the phone")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
