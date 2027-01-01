"""What reading an agent's own files takes, whichever agent: shared by its adapters, lib/claude_state.py
and lib/codex_state.py, so that neither depends on the other. Design: docs/design/harnesses.md."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, NamedTuple

from redact import redact


NOT_FOUND = 3
USAGE = 2
TAIL_CHUNK_BYTES = 1 << 16

Command = tuple[int | None, Callable[[list[str]], int]]  # how many arguments (None: any), and what runs


class LaunchSettings(NamedTuple):
    """How a running agent was launched, from its command line. None: not set at launch."""

    model: str | None
    effort: str | None
    by_bosun: bool


# What a waiting agent's record says it waits at (its `waitingFor`), when that is a dialog of the agent's
# own: a setup, consent or settings screen (Claude Code's auto-mode setup, its usage-credits pause), not a
# permission or a question about a tool call. Claude Code 2.1.337 writes "dialog open" for every such
# screen, seen live with /config; a record without the field (an older Claude Code, another agent) reads as
# before. Only a person answers one: bosun never does, and never copies what it shows (the auto-mode
# setup's draft quotes local config).
OWN_DIALOG = "dialog open"
# The same for a screen before the agent's session (its folder trust, sign-in or first-run screens): no
# agent writes a record before its session (Claude Code 2.1.337's trust screen, seen live, has none), so
# `bosun sessions` stands in one (start_screen) for an agent that has run that long without one.
START_SCREEN = "start screen"
START_SCREEN_SECONDS = 30  # a ready agent writes its record within a few seconds of starting
# An agent in a window's pane that bosun's launch did not start (its own command typed in the window's shell,
# say after it exited), of one that has a record only under bosun's launch (Profile.records_only_launched,
# agy): it runs none of bosun's hooks, and bosun can neither read it nor send to it. `bosun sessions` stands
# in one for it at once (start_screen's outside), from what its module's launch_settings says (by_bosun).
STARTED_OUTSIDE = "started outside bosun"
# What the phone's card says of it, for every agent.
STARTED_OUTSIDE_BODY = (
    "Its agent was typed in the window's shell, not started by bosun, so bosun can neither read nor send to"
    " it. Quit it at the Mac, then bosun refresh starts it again under bosun."
)
OWN_SCREENS = {
    OWN_DIALOG: "a dialog of its agent's own (a setup or consent screen only you can answer)",
    START_SCREEN: "its agent's start screen (folder trust, sign-in or first run; only you can answer it)",
    STARTED_OUTSIDE: (
        "an agent typed in its shell rather than started by bosun, which bosun can neither read nor send to"
        " (only you can answer it: quit it there, then bosun refresh starts it again under bosun)"
    ),
}
PROMPT_WORDS = "a permission prompt or question"
# A command bosun's hook holds for the phone's Allow or Deny (agy's, lib/agy_asks.py): the agent waits on the
# hook, and its screen meanwhile says the command runs (agy 1.5.32: "Running command..."), though it has not
# started, and shows nothing to answer at the Mac until the wait ends. Not one of the agent's own screens: the
# phone answers it.
PHONE_HOOK = "phone hook"
PHONE_HOOK_WORDS = (
    "your phone (a command bosun holds for your Allow or Deny there; its screen shows the command as running"
    " meanwhile, though it has not started; its border says so, and prefix A in the window or"
    " `bosun phone at-mac <window>` hands it to agy's own dialog at the Mac)"
)


def at_own_dialog(record: Mapping[str, Any] | None) -> bool:
    """Whether <record> (an agent's record, or its `bosun sessions --json` entry) waits at one of the
    agent's own screens: a dialog, or a screen before its session."""
    return (
        record is not None and record.get("status") == "waiting" and record.get("waitingFor") in OWN_SCREENS
    )


def at_phone_hook(record: Mapping[str, Any] | None) -> bool:
    """Whether <record> waits at a command bosun's hook holds for the phone (PHONE_HOOK)."""
    return record is not None and record.get("status") == "waiting" and record.get("waitingFor") == PHONE_HOOK


def waits_at(record: Mapping[str, Any] | None) -> str:
    """What a waiting <record> waits at, in words: one of its agent's own screens, the phone's answer to a
    command bosun's hook holds, or a permission prompt or question."""
    if record is not None and at_own_dialog(record):
        return OWN_SCREENS[record["waitingFor"]]
    return PHONE_HOOK_WORDS if at_phone_hook(record) else PROMPT_WORDS


def start_screen(
    harness: str,
    pid: int,
    started: float | None,
    now: float,
    settle: float = START_SCREEN_SECONDS,
    outside: bool = False,
) -> dict[str, Any] | None:
    """What `bosun sessions` lists for agent <pid> of <harness>, running since <started> (epoch seconds)
    with no record: waiting at its start screen once it has run <settle> seconds (START_SCREEN_SECONDS),
    since then (statusUpdatedAt, epoch ms); None before, or with its start unknown (it has gone). An agent
    bosun's launch did not start (<outside>) is one at once, at STARTED_OUTSIDE: no settling makes it
    bosun's. The fields of a described record, with no session."""
    if started is None:
        return None
    if outside:
        return {**_no_session(harness, pid, started), "waitingFor": STARTED_OUTSIDE}
    if now - started < settle:
        return None
    return _no_session(harness, pid, started)


def _no_session(harness: str, pid: int, started: float) -> dict[str, Any]:
    return {
        "pid": pid,
        "sessionId": None,
        "name": None,
        "status": "waiting",
        "statusUpdatedAt": int(started * 1000),
        "waitingFor": START_SCREEN,
        "version": None,
        "cwd": None,
        "transcript": None,
        "harness": harness,
    }


def never_asks(_capture: str) -> bool:
    """For an agent whose questions never wait on its screen: it is not asking one."""
    return False


def never_rejects(_capture: str) -> list[str]:
    """For an agent that never takes a pasted prompt for an unknown command: no replies say so."""
    return []


def keys_in_box(_lines: list[str]) -> str | None:
    """For an agent whose screen has one pane: what is typed or pasted goes to its input box."""
    return None


def no_permission(_capture: str) -> str | None:
    """For an agent whose permission dialog bosun has no reader for."""
    return None


@dataclass(frozen=True)
class Screen:
    """How an agent's window is read from a capture of its pane (pure; lib/screen_text.py has the helpers)."""

    typed: Callable[[list[str]], str | None]  # the text in its input box from a capture's lines; None: no box
    question: Callable[[str], bool]  # whether it is asking something that Enter would answer
    rejected: Callable[[str], list[str]]  # its replies saying a pasted prompt ran as an unknown command
    # why a paste would not reach its input box though the screen shows one (another pane may have the keys),
    # from a capture's lines; None: it would
    elsewhere: Callable[[list[str]], str | None] = keys_in_box
    # what the permission dialog open on it asks about (the command, or the question of one about something
    # else), from a capture alone: no record or launch mark needed; None: no such dialog
    permission: Callable[[str], str | None] = no_permission
    # the hint it shows in its empty input box while messages are queued, drawn as typed text is; "": none
    queued_hint: str = ""


class Whose(StrEnum):
    """Whose a conversation an agent keeps under an id is (Agent.whose_conversation)."""

    PERSON = "person"  # a person's own: started at the agent's terminal or in an editor, or a fork of one
    HELPER = "helper"  # the agent's own: a subagent's, a reviewer's, a script's or a headless run's
    MISSING = "missing"  # the agent keeps no conversation under that id (or none with a message yet)
    UNSUPPORTED = "unsupported"  # the agent has one, and bosun cannot tell whose it is yet


@dataclass(frozen=True)
class Conversation:
    """The answer to whose a conversation is, and for any but a person's, what it is in words a refusal can
    quote ("the automatic reviewer's", "a subagent's")."""

    whose: Whose
    what: str = ""

    @property
    def persons(self) -> bool:
        return self.whose is Whose.PERSON


@dataclass(frozen=True)
class Found:
    """What an agent has under a conversation id, for `bosun adopt` (Agent.find_conversation): whose it is,
    the folder it was started in, the agent's file of it, the processes holding it now, and anything of the
    agent's own that stops it being adopted. Read-only: finding one writes nothing."""

    conversation: Conversation
    folder: str = ""  # where it was started (its cwd); "" when not known
    file: str = ""  # the agent's file of it, as a person would look for it
    holders: tuple[int, ...] | None = ()  # the processes that hold it open now; None: not known
    close: str = ""  # how to close it where it is open, in the agent's words ("/quit in its terminal")
    problem: str = ""  # why this agent cannot adopt it, in one line; "" when nothing of its own stops it
    notes: tuple[str, ...] = ()  # what else is worth saying of it (a preflight line each)


@dataclass(frozen=True)
class Recorded:
    """The conversation an agent's table of names records under a name: its id and its folder (real path), and
    the entry as the table has it, whatever else the agent keeps there (for `bosun adopt --forget` to put back
    what --replace put aside)."""

    id: str
    folder: str
    entry: Mapping[str, Any] = field(default_factory=dict, compare=False)


def recorded_in(table: Mapping[str, Any], name: str) -> Recorded | None:
    """<name>'s entry in an agent's table of names ({name: {"id", "cwd", ...}}), whether or not it still
    resolves; None for none, or for an entry with no id."""
    entry = table.get(name)
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]:
        return None
    return Recorded(entry["id"], str(entry.get("cwd") or ""), dict(entry))


def names_recording(table: Mapping[str, Any], session_id: str) -> tuple[str, ...]:
    """The names an agent's table of names records <session_id> under."""
    return tuple(name for name in table if (found := recorded_in(table, name)) and found.id == session_id)


class ClaimError(Exception):
    """An agent cannot record a conversation as a window's; the text says why, for a person to act on."""


PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # a conversation id an agent's file can be looked up by


def plain_id(text: str) -> bool:
    """Whether <text> can be a conversation's id: letters, digits, `-` and `_`, so that it never reads as a
    path or a pattern when a file is looked up by it."""
    return PLAIN_ID.fullmatch(text) is not None


@dataclass(frozen=True)
class TurnReport:
    """What an agent's report at the end of a turn says about the session that ended it."""

    session_id: str
    workdir: str
    prompts: int  # how many prompts the report lists
    new: tuple[str, ...]  # the ones not seen in an earlier report
    last: str = ""  # the agent's id of the newest prompt seen, "" if it is not known


@dataclass(frozen=True)
class TurnEnd:
    """How bosun takes what an agent runs when a turn ends (`bosun hook turn-end --harness <agent>`)."""

    # (the window's conversation, the agent's JSON) -> its report, or why it is ignored
    report: Callable[[str, Mapping[str, Any]], TurnReport | str]
    # (conversation, session id, workdir, prompts listed, the newest's id) -> the name stands for the session
    remember: Callable[[str, str, str, int, str], None]
    # an event name `bosun hook` still takes for this agent's windows started before `turn-end --harness`
    # (their launch command outlives the bosun that wrote it), or "" for none
    legacy_event: str = ""


@dataclass(frozen=True, kw_only=True)
class GivenPrompt:
    """A prompt a session was given, as the hook that records it knows it."""

    session: str  # the session's id
    transcript: str  # the session's file as the agent's hook names it; "": it names none
    text: str
    at: datetime  # when the hook ran: for an agent that reports at a turn's end, that turn's end


@dataclass(frozen=True)
class SaidBefore:
    """What a session had said to its person when a prompt was given, by its own record of the prompt."""

    text: str  # "": it had said nothing yet
    asked: bool = False  # it had put a question with its question tool
    at: datetime | None = None  # when the prompt was given; None: the record does not say


def none_scheduled(_transcript: Path) -> frozenset[str]:
    return frozenset()


@dataclass(frozen=True)
class PromptReader:
    """How bosun reads, in an agent's own record, what a prompt I typed answers and which prompts were not
    typed (lib/hook.py, lib/misplaced_approval.py)."""

    # None: not known. It goes by where the prompt is in the record, never by the time alone: a reply can
    # carry the same second as the prompt it answers.
    before: Callable[[GivenPrompt], SaidBefore | None]
    # the whole texts, trimmed, of the prompts a session scheduled for itself, none when its file cannot be
    # read; none_scheduled for an agent whose scheduled prompts never reach the hook as typed ones
    scheduled: Callable[[Path], frozenset[str]] = none_scheduled


@dataclass(frozen=True)
class AgentHooks:
    """The hooks an agent runs through bosun (`bosun hook agent --harness <agent> --event <event>`)."""

    events: tuple[str, ...]  # the hook events it runs
    # (event, the hook's JSON, the environment) -> what to print for the agent: its answer, "" for none
    answer: Callable[[str, Mapping[str, Any], Mapping[str, str]], str]


@dataclass(frozen=True)
class Ask:
    """What a waiting window asks, whichever agent (design: docs/design/phone-relay.md): what the phone's
    report and its answer read, so that neither imports an agent's module."""

    key: str  # one prompt's identity in its session: the pending call's id, or wait-<ms> with none
    kind: str  # permission | question | dialog
    tool: str  # the tool the prompt is about, "" for none
    title: str
    body: str
    options: tuple[str, ...]  # a question's labels, as the answer takes them back; () otherwise
    yes: str | None  # a permission's option labels, as its screen shows them; None for other kinds
    no: str | None
    recommended: int | None  # a question's recommended option, 1-based
    takes_text: bool  # whether an answer may carry text
    effect: str  # what answering does, at most 300 characters
    started: datetime  # when the wait began
    # a permission's whole command when its body was cut (the phone shows all of it, scrollable, and only the
    # agent's own hook may answer it: AskReader.decidable); "" otherwise
    command: str = ""


# The longest command the phone shows whole (scrollable).
WHOLE_COMMAND_CHARS = 2000


def showable(command: str) -> bool:
    """Whether the phone can show <command> whole, as it would run: nothing in it redacted, at most
    WHOLE_COMMAND_CHARS. A prompt about one it cannot is answered at the Mac, whichever agent asks."""
    return bool(command.strip()) and len(command) <= WHOLE_COMMAND_CHARS and redact(command) == command


@dataclass(frozen=True)
class FailedTurn:
    """A session's last turn, which ended on an API error with no turn begun since."""

    at: datetime
    text: str  # what the agent said of it, redacted


@dataclass(frozen=True)
class CallEnd:
    """How a person answered an agent's prompt about a call, as the agent itself recorded it once the prompt
    closed (docs/design/phone-relay.md, "What settled a request"): "Allowed" or "Denied" for a permission,
    "Dismissed" for a question left unanswered, or the option chosen or my own words (<choice>). <hook>: a
    hook gave it, not a key at the prompt; the record does not say which hook, so it counts only where bosun
    knows its own hook took the phone's answer."""

    answer: str
    at: datetime  # when the agent recorded it: for an allowed call, when the call ended, which may be later
    choice: bool = False
    hook: bool = False


@dataclass(frozen=True)
class PendingCall:
    """A tool call the agent made that has no result yet (named so beside claude_state.ToolCall)."""

    id: str
    tool: str
    input: Mapping[str, Any]  # {} when only a hook has told of the call
    at: datetime
    # what it asks to run or touch as a hook's line kept it (redacted, short) when only a hook has told of the
    # call; None when its input is read from the transcript
    detail: str | None = None


@dataclass(frozen=True)
class AnswerKeys:
    """The keys that answer an agent's prompt."""

    yes: tuple[str, ...]
    no: tuple[str, ...]
    # A permission's "no, with a text": <text_pick> answers the dialog, then <text_submit> follows the
    # typed text inside it. Empty <text_submit>: the dialog takes no text, which goes as a new prompt of its
    # own instead (pasted and submitted as `bosun send` does), once the window takes input again.
    text_pick: tuple[str, ...]
    text_submit: tuple[str, ...]
    question: Callable[[int], tuple[str, ...]]  # the keys that pick a question's option (1-based)
    # True: after <text_pick>, the text is sent as a new prompt of its own, never typed into the dialog, and
    # <text_submit> stays empty (Claude Code 2.1.332's record: its "Enter" is the new prompt's).
    text_as_prompt: bool = False


@dataclass(frozen=True)
class Decision:
    """An answer handed to an agent's own hook (design: docs/design/prompt-answers.md): a permission's yes or
    no, or a question's option by its position (1-based), never its label, which the hook reads from the
    agent's own request."""

    choice: str  # yes | no | option
    position: int | None = None  # the option's, for `option`


@dataclass(frozen=True)
class Decider:
    """How an agent's own hook takes an answer while its prompt waits, with no keys and no screen. Each
    function takes bosun's state folder, the window, the ask's key and the agent's session id."""

    # whether a live hook waits at that ask now
    waiting: Callable[[Path, str, str, str], bool]
    # the answer handed to it (written once, atomically)
    hand: Callable[[Path, str, str, str, Decision], None]
    # whether the hook has taken it
    taken: Callable[[Path, str, str, str], bool]
    # the answer taken back before the hook took it: True when it was, False when the hook had taken it
    withdraw: Callable[[Path, str, str, str], bool]


@dataclass(frozen=True)
class AskReader:
    """How bosun reads what an agent's waiting window asks, and answers it."""

    # (the window's `sessions --json` agent entry, bosun's state folder, the window's name) -> its ask
    read: Callable[[Mapping[str, Any], Path, str], Ask | None]
    # (bosun's state folder) -> the folders whose change means its windows' asks may have changed
    watch: Callable[[Path], tuple[Path, ...]]
    keys: AnswerKeys | None = None  # None: its prompts are not answered from the phone
    # (an ask, a capture of its pane) -> whether the screen still shows that ask; None: never checked
    shows: Callable[[Ask, str], bool] | None = None
    # (an ask) -> whether the phone may answer it at all (the scope, and that `shows` can tell it on the pane)
    verifiable: Callable[[Ask], bool] | None = None
    # the agent's own hook, which takes an answer with no keys; None: this agent has none
    decide: Decider | None = None
    # (an ask) -> whether the phone may answer it through `decide` alone, never by keys (a long command, shown
    # whole on the phone); None: no such scope
    decidable: Callable[[Ask], bool] | None = None
    # (an ask the phone may not answer) -> why only the Mac answers it, in a line the phone shows in place of
    # what answering does (at most 300 characters); None: the plain "Answer it at the Mac."
    why_at_mac: Callable[[Ask], str] | None = None
    # (the record its `sessions --json` agent entry names as `transcript`, an ask's key) -> how a person
    # answered that prompt once it closed; None when the record does not say (yet); None here: never told
    ended: Callable[[str, str], CallEnd | None] | None = None
    # (an ask) -> the keys that answer that one, when they differ by ask; None: `keys`
    keys_for: Callable[[Ask], AnswerKeys] | None = None
    # (an ask, a capture of its pane, the key to press next) -> whether the screen is ready for that key, when
    # an answer's keys each need a screen of their own (one opens what the next answers); None: `shows`. A key
    # after the first then waits a moment for its screen.
    ready: Callable[[Ask, str, str], bool] | None = None

    def keys_of(self, ask: Ask) -> AnswerKeys | None:
        """The keys that answer <ask>."""
        return self.keys_for(ask) if self.keys_for is not None and self.keys is not None else self.keys

    def answerable(self, ask: Ask, hook_waits: Callable[[], bool] = lambda: False) -> bool:
        """Whether the phone may answer <ask>: keys to type it and a screen check that can verify it, or, in
        the `decidable` scope, the agent's own hook waiting at it now (<hook_waits>, asked only then). Any
        other waiting ask is a dialog, answered at the Mac (lib/phone_live.py's report and answer alike)."""
        if (
            self.keys is not None
            and self.shows is not None
            and self.verifiable is not None
            and self.verifiable(ask)
        ):
            return True
        return self.decide is not None and self.decidable is not None and self.decidable(ask) and hook_waits()


class SetupError(Exception):
    """An agent's one-time setup could not be made; the text says why, for a person to act on."""


@dataclass(frozen=True)
class AgentSetup:
    """A one-time change bosun makes to an agent before its first window, taken back by uninstall."""

    description: str  # how uninstall names it, as what it removes
    needed: Callable[[], bool]  # whether it is still to be made
    apply: Callable[[], None]  # makes it; raises SetupError, saying why, when it cannot
    undo: Callable[[], None]  # takes it back; must succeed when there is nothing to undo


@dataclass(frozen=True)
class Profile:
    """What an agent is and can do, declared by its module so that shared code never names the agent."""

    bin_key: str  # the config key naming its executable
    flags_key: str  # the config key holding the flags its repo sessions launch with
    model_key: str  # the config key holding the model its repo sessions run
    names_sessions: bool  # whether a session can be given a name to resume it by
    statuses: frozenset[str]  # the window statuses it can show, of idle, busy, shell and waiting
    remote_control: bool  # whether it has Claude Code's remote control
    autocompact: bool  # whether it compacts a long conversation itself
    subagents: bool  # whether it can run subagents at a model and effort of their own
    state_files: tuple[str, ...]  # the files it keeps in bosun's state folder
    display_name: str  # how bosun names it to a person
    setup_preview: tuple[str, ...]  # the lines `bosun init`'s agent question shows for it
    screen: Screen  # how its window's input box and questions are read
    # the module that holds its windows to their lists of connectors (lib/connectors_<agent>.py)
    connectors: str
    # the module that says, in bosun doctor, what plugins of mine its windows load (`plugins_doctor_line`):
    # its launch limits them per plugin, turns them all off, or refuses a window with a list but `all`
    plugins: str
    setup_sessions: str = ""  # how `bosun init` says its repo sessions will run
    setup_note: str = ""  # what `bosun init` tells the person about running them on it
    turn_end: TurnEnd | None = None  # how it reports the end of a turn; None: it does not
    hooks: AgentHooks | None = None  # the hooks it runs through bosun; None: it has none
    prompts: PromptReader | None = None  # what its record says around a prompt; None: bosun reads none of it
    setup: AgentSetup | None = None  # what bosun sets up in it once, before a window starts; None: nothing
    # the arguments to its command that update it, which `bosun morning` runs once at a quiet moment; () for
    # an agent that updates itself or is updated by hand
    update_args: tuple[str, ...] = ()
    # whether bosun can check a quote of my words in its sessions' transcripts (a genuine prompt I typed
    # there), so that a fact or a review in my words from one of its sessions can count as mine
    verifies_quotes: bool = False
    # the environment variables it sets in the commands it runs, which the processes those start inherit
    # (seen in a live session, never guessed): a command with one set was run by it, though no agent is among
    # its parents, as at_terminal in lib/agent_state.py reads them
    session_env: tuple[str, ...] = ()
    # the files it writes in bosun's log folder (fnmatch patterns), which the morning's pruning removes once
    # not written for its keep, and `bosun uninstall` knows as bosun's (lib/log_files.py's agent_logs)
    log_files: tuple[str, ...] = ()
    # how what its waiting windows ask is read (bosun phone report) and answered; None: every ask is a dialog
    asks: AskReader | None = None
    # whether its repo windows read in their worktrees folder (worktrees_folder, lib/common.sh) without
    # asking, as the launch grants it: where `bosun delegate --attach` copies a file for them, as
    # lib/delegate_attach.py does
    reads_worktrees_folder: bool = False
    # whether it has a record only when bosun's launch started it (its mark on the command line, agy's
    # --log-file): one typed in a window's shell is then no window's agent, however long it runs, and `bosun
    # sessions` lists it at STARTED_OUTSIDE (start_screen's outside). One that writes a record of its own
    # (Claude Code, Codex) is a window's agent once it has one, and before that at its start screen.
    records_only_launched: bool = False


def command_line(pid: int | str) -> str:
    result = subprocess.run(
        ["ps", "-ww", "-o", "command=", "-p", str(pid)],
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
    )
    return result.stdout.strip()


def holders_of(path: Path) -> tuple[int, ...] | None:
    """The processes that hold <path> open now, by `lsof` on the file itself: any process, whatever its
    command line (an editor's server, a terminal's agent); () for none. None: lsof could not be run, so it is
    not known."""
    try:
        result = subprocess.run(
            ["lsof", "-t", "--", str(path)],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    return tuple(sorted({int(word) for word in result.stdout.split() if word.isdigit()}))


def process_start(pid: int) -> float | None:
    """Start time of <pid> as a Unix timestamp, from ps."""
    result = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(pid)], check=False, capture_output=True, text=True
    )
    try:
        return time.mktime(time.strptime(result.stdout.strip(), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return None


def read_object(path: Path) -> dict[str, Any] | None:
    """The JSON object in <path>, or None if it is missing, unreadable or not an object."""
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):  # ValueError: not JSON, or not text at all
        return None
    return value if isinstance(value, dict) else None


def write_atomically(path: Path, text: str, mode: int | None = None) -> None:
    """Replace <path> at once, so a reader never sees half a file. It keeps its permissions unless told."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.", delete=False) as temp:
        temp.write(text)
    if mode is None and path.exists():
        mode = path.stat().st_mode & 0o777
    if mode is not None:
        os.chmod(temp.name, mode)
    os.replace(temp.name, path)


def reversed_lines(path: Path) -> Iterator[bytes]:
    """The lines of <path>, last first, read from the end in chunks (transcripts grow large)."""
    with path.open("rb") as fh:
        position = fh.seek(0, os.SEEK_END)
        rest = b""
        while position > 0:
            size = min(TAIL_CHUNK_BYTES, position)
            position -= size
            fh.seek(position)
            lines = (fh.read(size) + rest).split(b"\n")
            rest = lines.pop(0)
            yield from reversed(lines)
        yield rest


def emit(value: object) -> int:
    """Print <value> and exit 0, or exit NOT_FOUND if there is none."""
    if value is None:
        return NOT_FOUND
    print(value)
    return 0


def run_command(doc: str | None, commands: Mapping[str, Command], argv: list[str]) -> int:
    """Each adapter's command line: `-h`, its table of commands, and a usage error for anything else."""
    usage = (doc or "").strip()
    if argv[:1] in (["-h"], ["--help"]):
        print(usage)
        return 0
    command = commands.get(argv[0]) if argv else None
    if command is None or (command[0] is not None and len(argv) - 1 != command[0]):
        print(usage, file=sys.stderr)
        return USAGE
    return command[1](argv[1:])
