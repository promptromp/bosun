#!/usr/bin/env python3
"""The agents bosun can run, and the one place that asks them, for what does not care which one it is.
Each is a module with the same functions (Agent, below), so another agent is one more line in AGENTS.
Design: docs/design/harnesses.md.

Usage: agent_state.py registered <pid>...               the first of them that is an agent with a session
       agent_state.py field <pid> <key>                 a field of its running-session record
       agent_state.py describe <pid>                    what `bosun sessions` shows of it (JSON)
       agent_state.py starting <harness> <pid>          what it shows of one with no record yet: waiting
                                                        at its start screen after a while (JSON), else
                                                        nothing (exit 3)
       agent_state.py live <session-id>                 the pid of a running agent holding that session
       agent_state.py context <pid>                     how large its conversation is
       agent_state.py launch <pid>                      model<TAB>effort<TAB>bosun it was launched with
       agent_state.py received <pid> <since> < text     exit 0 if it took the text after <since> (epoch
                                                        seconds): queued while a turn ran, or a prompt
       agent_state.py resolve <harness> <dir> <name>    the session that agent knows by <name> in <dir>
       agent_state.py keep <harness> <window> <dir> <name> <id>
                                                        record the running session <id> as <name>, for a
                                                        window an older bosun launched (exit 3: not kept)
       agent_state.py adopt <harness> <window> <dir> <name>
                                                        record the newest session the window's own signals
                                                        name as <name>, when <name> has none; prints it
       agent_state.py would-keep|would-adopt ...        keep's or adopt's answer, writing nothing (dry runs)
       agent_state.py whose <harness> <session-id>      whose that agent's conversation is: person, helper,
                                                        missing or unsupported (a tab, then what it is);
                                                        exit 0 a person's, 3 none, 1 any other
       agent_state.py trusted <harness> <dir>           exit 0 if that agent trusts <dir>
       agent_state.py set-trust <harness> <dir> <true|false>
       agent_state.py setup <harness>                   make that agent's one-time setup, if it needs one
       agent_state.py advisor-pairing <harness> <advisor> <model>
                                                        what is wrong with that advisor for a session of that
                                                        model ("" or "-": the saved ones), nothing if it pairs
       agent_state.py install-finding <harness> <agent-bin>
                                                        what bosun doctor says of that agent's install:
                                                        ok or warn, a tab, the line; nothing: nothing to say
       agent_state.py let-through|would-let-through <harness> <agent-bin>
                                                        before a window of that agent starts: macOS's
                                                        download mark taken off its own programs where
                                                        codesign confirms Apple notarized them for its team
                                                        (would-: only says so); a line per marked program on
                                                        what came of it (always exit 0)
       agent_state.py profiles                          every agent's profile, a line each
       agent_state.py windows                           for each line <harness><TAB><dir><TAB><name> on
                                                        stdin: trusted<TAB>session<TAB>pid (what bosun
                                                        doctor asks of each window, in one run)

A record has the fields of Claude Code's running-session record, and `harness`, the agent's name.
Exit status 0 found or done, 3 not found, 2 usage.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_changes
import agent_files
import agy_state
import claude_state
import codex_state
import wait_knobs
from agent_files import (
    NOT_FOUND,
    USAGE,
    Command,
    Conversation,
    FailedTurn,
    Found,
    LaunchSettings,
    Profile,
    Recorded,
    SetupError,
    Whose,
    emit,
    run_command,
)


class Agent(Protocol):
    """What bosun asks every agent. Each agent's own files are its module's business."""

    HARNESS: str
    PROFILE: Profile

    def record(self, pid: int | str) -> dict[str, Any] | None: ...
    def is_stale(self, entry: dict[str, Any]) -> bool: ...  # its pid now belongs to another process
    def session_transcript(self, entry: dict[str, Any]) -> Path | None: ...  # None: bosun reads none of it
    # whether it took <text> after <since> (queued while a turn ran, or as a prompt); False: not known
    def received(self, entry: dict[str, Any], text: str, since: datetime) -> bool: ...
    # the last turn of a running session, when it ended on an API error and none began since;
    # None: it did not, or not known (lib/failed_turns.py)
    def failed_turn(self, entry: Mapping[str, Any]) -> FailedTurn | None: ...
    def registered(self, pids: Iterable[str]) -> str | None: ...
    def describe(self, pid: str) -> dict[str, Any] | None: ...
    def live_pid(self, session_id: str) -> int | None: ...
    def live_status(self, name: str) -> str | None: ...
    def launch_settings(self, pid: str) -> LaunchSettings: ...
    def conversation_size(self, pid: str) -> int | None: ...
    def resolve(self, workdir: str, name: str) -> str | None: ...
    def keep(self, window: str, workdir: str, name: str, session_id: str, dry_run: bool = False) -> bool: ...
    def adopt(self, window: str, workdir: str, name: str, dry_run: bool = False) -> str | None: ...
    def trusted(self, directory: str) -> bool: ...
    def trust_recorded(self, directory: str) -> bool | None: ...  # None: its config cannot be read
    def set_trust(self, directory: str, trust: bool) -> None: ...
    def prompt_history(self, since: datetime) -> Iterator[tuple[str, datetime]]: ...
    def ready(self) -> bool: ...
    def advisor_pairing(self, advisor: str, model: str) -> str: ...  # "": pairs, or the agent has no advisor
    # what bosun doctor says of its install: (ok or warn, the line), None: nothing
    def install_finding(self, agent_bin: str) -> tuple[str, str] | None: ...
    # before a window starts: macOS's download mark taken off its own programs that Apple notarized for its
    # team (lib/download_marks.py), a line per marked one on what came of it; [] for nothing to do
    def let_through(self, agent_bin: str, dry_run: bool = False) -> list[str]: ...
    # whose the conversation it keeps under <session_id> is: a person's, a helper's of its own, none, or not
    # known (an agent bosun cannot tell it for yet says so, UNSUPPORTED); bosun adopt's question
    def whose_conversation(self, session_id: str) -> Conversation: ...
    # bosun adopt (lib/adopt.py), read-only: what it keeps under <session_id>: whose, its folder, its holders
    def find_conversation(self, session_id: str) -> Found: ...
    # record <session_id> in <folder> as the conversation bosun knows by <name>, for <window>; ClaimError if
    # it cannot (an agent bosun cannot adopt for yet says why)
    def claim(self, name: str, window: str, session_id: str, folder: str) -> None: ...
    # what its table records under <name>, whether or not it resolves
    def on_record(self, name: str) -> Recorded | None: ...
    # <name>'s conversation taken off its table, if it is <session_id> (an agent whose launch could take it
    # back by itself, Claude Code's from its signals, leaves a mark that stops that)
    def unclaim(self, name: str, session_id: str) -> bool: ...
    def names_of(
        self, session_id: str
    ) -> tuple[str, ...]: ...  # the names its table records <session_id> under
    def restore(
        self, name: str, entry: Mapping[str, Any]
    ) -> None: ...  # <entry> (a Recorded's) back under <name>


AGENTS: dict[str, Agent] = {
    claude_state.HARNESS: claude_state,
    codex_state.HARNESS: codex_state,
    agy_state.HARNESS: agy_state,
}

DEFAULT_HARNESS = claude_state.HARNESS  # the agent a window runs when nothing says otherwise
# The orchestrator stands on Claude Code's hooks, plugins and permission settings (ORCHESTRATOR_HARNESS in
# lib/agents.sh), whichever agent the repo windows default to.
ORCHESTRATOR_HARNESS = claude_state.HARNESS
STATUS_ORDER = ("idle", "busy", "shell", "waiting")
MAX_ANCESTORS = 64  # how far up from a command calling_session looks for the agent that ran it


@dataclass(frozen=True)
class CallingSession:
    """The agent session a command was run from: its nearest ancestor process that is an agent with a
    session."""

    agent: str  # which agent (its key in AGENTS)
    pid: int
    transcript: Path | None  # where its prompts are kept; None when bosun reads none of it
    verifies_quotes: bool  # whether bosun can check a quote of my words in it (the agent's Profile)

    @property
    def agent_name(self) -> str:
        """The agent's name as people know it (its Profile's display name)."""
        return AGENTS[self.agent].PROFILE.display_name


def record(pid: int | str) -> dict[str, Any] | None:
    """The session of a running agent, whichever it is."""
    for harness, agent in AGENTS.items():
        entry = agent.record(pid)
        if entry is not None:
            return {**entry, "harness": harness}
    return None


def failed_turn(entry: Mapping[str, Any]) -> FailedTurn | None:
    """The last turn of the session in <entry>, when it ended on an API error and none began since."""
    return AGENTS[entry["harness"]].failed_turn(entry)


def parent_pid(pid: int) -> int | None:
    result = subprocess.run(
        ["ps", "-o", "ppid=", "-p", str(pid)],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    try:
        return int(result.stdout.strip())
    except ValueError:  # gone
        return None


def session_at(pid: int) -> CallingSession | None:
    """The session of the agent running as <pid>, if one is; a record left by one that exited, whose pid was
    reused, is none."""
    for harness, agent in AGENTS.items():
        entry = agent.record(pid)
        if entry is not None and not agent.is_stale(entry):
            return CallingSession(
                harness, pid, agent.session_transcript(entry), agent.PROFILE.verifies_quotes
            )
    return None


def calling_session(pid: int | None = None) -> CallingSession | None:
    """The agent session that ran this command: <pid> (by default this process's parent) or its nearest
    ancestor that is an agent with a session, at most MAX_ANCESTORS up; None from a terminal, launchd or
    anything else no agent ran. Agents' records are read under $HOME, as their modules read them."""
    current = os.getppid() if pid is None else pid
    for _ in range(MAX_ANCESTORS):
        if current <= 1:
            return None
        session = session_at(current)
        if session is not None:
            return session
        current = parent_pid(current) or 0
    return None


def at_terminal() -> bool:
    """Whether a person runs this command at a terminal, with calling_session None: its input is a
    terminal, and no agent's session_env is set. A detached process an agent started (`&` in a subshell,
    nohup, launchd) has no agent among its parents, but neither a terminal nor a clean environment. This
    raises the bar, never more: an agent whose shell may run anything can give a command a terminal and
    clear its environment."""
    if not os.isatty(0):
        return False
    return not any(os.environ.get(name) for agent in AGENTS.values() for name in agent.PROFILE.session_env)


def live_status(name: str) -> str | None:
    """The status (idle, busy, shell, waiting) of the running agent whose session is named <name>."""
    return next((status for agent in AGENTS.values() if (status := agent.live_status(name))), None)


def registered(pids: list[str]) -> str | None:
    return next((pid for agent in AGENTS.values() if (pid := agent.registered(pids))), None)


def live_pid(session_id: str) -> int | None:
    return next((pid for agent in AGENTS.values() if (pid := agent.live_pid(session_id))), None)


def describe(pid: str) -> dict[str, Any] | None:
    for harness, agent in AGENTS.items():
        described = agent.describe(pid)
        if described is not None:
            return {**described, "harness": harness}
    return None


def received(pid: str, text: str, since: datetime) -> bool:
    """Whether the agent running as <pid> took <text> after <since>, by its own record of it (`bosun send`,
    when the message still shows in the input line: Claude Code keeps a message sent while its turn runs
    there until the turn takes it)."""
    entry = record(pid)
    return entry is not None and AGENTS[entry["harness"]].received(entry, text, since)


def cmd_received(args: list[str]) -> int:
    """received <pid> <since, seconds since the epoch> with the message on stdin: exit 0 if taken, else 1."""
    try:
        since = datetime.fromtimestamp(float(args[1]), UTC)
    except ValueError:
        print(__doc__.strip(), file=sys.stderr)
        return USAGE
    return 0 if received(args[0], sys.stdin.read(), since) else NOT_FOUND


def conversation_size(pid: str) -> int | None:
    entry = record(pid)
    return AGENTS[entry["harness"]].conversation_size(pid) if entry else None


def launch_settings(pid: str) -> LaunchSettings | None:
    entry = record(pid)
    return AGENTS[entry["harness"]].launch_settings(pid) if entry else None


def window_facts(harness: str, folder: str, name: str) -> str:
    """What `bosun doctor` asks of a window's agent, as one line: whether it trusts <folder> (yes or no), the
    session it knows by <name> there, and the pid of a running agent holding that session (each "-" for none).
    An agent bosun does not know (the check-in window's "-") or a folder that is not there is no, -, -. Each
    question that fails is answered as none, as each of `trusted`, `resolve` and `live` failing alone is."""
    agent = AGENTS.get(harness)
    if agent is None or not os.path.isdir(folder):
        return "no\t-\t-"
    trusted = _answer(lambda: agent.trusted(folder), False)
    session = _answer(lambda: agent.resolve(folder, name), None)
    pid = _answer(lambda: live_pid(session), None) if session else None
    return f"{'yes' if trusted else 'no'}\t{session or '-'}\t{pid or '-'}"


def _answer[T](question: Callable[[], T], none: T) -> T:
    try:
        return question()
    except Exception:  # noqa: BLE001 - a question that fails is answered as none, as its command alone would be
        return none


def cmd_windows(_args: list[str]) -> int:
    """window_facts for each line of stdin, a line each, in order."""
    for line in sys.stdin.read().splitlines():
        harness, folder, name = [*line.split("\t"), "", "", ""][:3]
        print(window_facts(harness, folder, name))
    return 0


def cmd_launch(args: list[str]) -> int:
    """model<TAB>effort<TAB>bosun, "-" for what was not set at launch and yes if bosun launched it."""
    settings = launch_settings(args[0])
    if settings is None:
        return emit(None)
    return emit(f"{settings.model or '-'}\t{settings.effort or '-'}\t{'yes' if settings.by_bosun else 'no'}")


def cmd_field(args: list[str]) -> int:
    return emit((record(args[0]) or {}).get(args[1]))


def cmd_describe(args: list[str]) -> int:
    described = describe(args[0])
    return emit(json.dumps(described) if described else None)


def cmd_starting(args: list[str]) -> int:
    if args[0] not in AGENTS or not args[1].isdigit():
        print(__doc__.strip(), file=sys.stderr)
        return USAGE
    pid = int(args[1])
    # BOSUN_START_SCREEN_SECONDS: for tests only (lib/wait_knobs.py), as BOSUN_AGENT_SETTLE_SECONDS is
    settle = wait_knobs.seconds("BOSUN_START_SCREEN_SECONDS", agent_files.START_SCREEN_SECONDS)
    # One bosun's launch did not start, of an agent that has a record only then, never gets one.
    agent = AGENTS[args[0]]
    outside = agent.PROFILE.records_only_launched and not agent.launch_settings(str(pid)).by_bosun
    shown = agent_files.start_screen(
        args[0], pid, agent_files.process_start(pid), time.time(), settle, outside=outside
    )
    return emit(json.dumps(shown) if shown else None)


def cmd_resolve(harness: str, args: list[str]) -> int:
    return emit(AGENTS[harness].resolve(args[0], args[1]))


def cmd_keep(harness: str, args: list[str], dry_run: bool = False) -> int:
    window, workdir, name, session_id = args
    return 0 if AGENTS[harness].keep(window, workdir, name, session_id, dry_run) else NOT_FOUND


def cmd_adopt(harness: str, args: list[str], dry_run: bool = False) -> int:
    window, workdir, name = args
    return emit(AGENTS[harness].adopt(window, workdir, name, dry_run))


def cmd_whose(harness: str, args: list[str]) -> int:
    """whose <harness> <id>: the answer, and after a tab what it is when that is not a person's; exit 0 for a
    person's, 3 for none, 1 for any other."""
    answer = AGENTS[harness].whose_conversation(args[0])
    print(f"{answer.whose}\t{answer.what}" if answer.what else answer.whose)
    if answer.whose is Whose.MISSING:
        return NOT_FOUND
    return 0 if answer.persons else 1


def cmd_trusted(harness: str, args: list[str]) -> int:
    return 0 if AGENTS[harness].trusted(args[0]) else NOT_FOUND


def cmd_set_trust(harness: str, args: list[str]) -> int:
    if args[1] not in ("true", "false"):
        print(__doc__.strip(), file=sys.stderr)
        return USAGE
    agent = AGENTS[harness]
    trust = args[1] == "true"
    # Only a change is bosun's: trust you gave a folder yourself stays yours when bosun goes.
    bosun_gives_it = trust and not agent.trusted(args[0])
    agent.set_trust(args[0], trust)
    state_dir = os.environ.get("BOSUN_STATE_DIR")
    if state_dir and bosun_gives_it:
        agent_changes.record_trust(Path(state_dir), harness, args[0])
    elif state_dir and not trust:
        agent_changes.forget_trust(Path(state_dir), harness, args[0])
    return 0


def cmd_advisor_pairing(harness: str, args: list[str]) -> int:
    problem = AGENTS[harness].advisor_pairing(args[0], args[1])
    if problem:
        print(problem)
    return 0


def cmd_install_finding(harness: str, args: list[str]) -> int:
    finding = AGENTS[harness].install_finding(args[0])
    if finding:
        print("\t".join(finding))
    return 0


def cmd_let_through(harness: str, args: list[str], dry_run: bool = False) -> int:
    """Always 0: a mark left on is said, and the window starts anyway (doctor keeps warning of it)."""
    for line in AGENTS[harness].let_through(args[0], dry_run):
        print(line)
    return 0


def cmd_setup(harness: str, _args: list[str]) -> int:
    """Make the agent's one-time setup if it is still needed. It goes on record for uninstall first, so a
    setup that exists is always on record (one whose apply then failed only costs an undo that finds nothing).
    A setup that cannot be made, for whatever reason, is exit 1 and one line on stderr: its own words for a
    SetupError, <type>: <message> for any other error."""
    setup = AGENTS[harness].PROFILE.setup
    if setup is None or not setup.needed():
        return 0
    state_dir = os.environ.get("BOSUN_STATE_DIR")
    if not state_dir:
        print("no BOSUN_STATE_DIR to put the setup on record in, so it is not made", file=sys.stderr)
        return 1
    agent_changes.record_setup(Path(state_dir), harness)
    try:
        setup.apply()
    except SetupError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 (the launch needs one line saying why, not a traceback)
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


def profile_line(harness: str, profile: Profile) -> str:
    """One agent's profile as a tab-separated line, booleans as yes and no."""
    yes_no = (
        "yes" if flag else "no"
        for flag in (profile.names_sessions, profile.remote_control, profile.autocompact, profile.subagents)
    )
    statuses = ",".join(status for status in STATUS_ORDER if status in profile.statuses)
    update = " ".join(profile.update_args) or "-"
    return "\t".join(
        [
            harness,
            profile.bin_key,
            profile.flags_key,
            profile.model_key,
            *yes_no,
            statuses,
            update,
            "yes" if profile.verifies_quotes else "no",
        ]
    )


def cmd_profiles(_args: list[str]) -> int:
    """What lib/agent_profiles.tsv holds, which the shell reads (lib/agents.sh) instead of starting Python
    for it in every command: a change to a profile or to AGENTS writes it again,
    `python3 lib/agent_state.py profiles >lib/agent_profiles.tsv` (tests/unit/test_agent_profiles.py
    checks)."""
    print("\n".join(profile_line(harness, agent.PROFILE) for harness, agent in AGENTS.items()))
    return 0


COMMANDS: dict[str, Command] = {
    "registered": (None, lambda args: emit(registered(args))),
    "field": (2, cmd_field),
    "describe": (1, cmd_describe),
    "starting": (2, cmd_starting),
    "live": (1, lambda args: emit(live_pid(args[0]))),
    "context": (1, lambda args: emit(conversation_size(args[0]))),
    "launch": (1, cmd_launch),
    "received": (2, cmd_received),
    "profiles": (0, cmd_profiles),
    "windows": (0, cmd_windows),
}
PER_AGENT = {
    "resolve": (2, cmd_resolve),
    "keep": (4, cmd_keep),
    "would-keep": (4, lambda harness, args: cmd_keep(harness, args, dry_run=True)),
    "adopt": (3, cmd_adopt),
    "would-adopt": (3, lambda harness, args: cmd_adopt(harness, args, dry_run=True)),
    "whose": (1, cmd_whose),
    "trusted": (1, cmd_trusted),
    "set-trust": (2, cmd_set_trust),
    "setup": (0, cmd_setup),
    "advisor-pairing": (2, cmd_advisor_pairing),
    "install-finding": (1, cmd_install_finding),
    "let-through": (1, cmd_let_through),
    "would-let-through": (1, lambda harness, args: cmd_let_through(harness, args, dry_run=True)),
}


def main(argv: list[str]) -> int:
    per_agent = PER_AGENT.get(argv[0]) if argv else None
    if per_agent and len(argv) == per_agent[0] + 2 and argv[1] in AGENTS:
        return per_agent[1](argv[1], argv[2:])
    return run_command(__doc__, COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
