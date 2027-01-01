#!/usr/bin/env python3
"""Everything bosun reads or writes in Claude Code's own files, in one place.

None of these are public APIs. If a Claude Code update changes them, this is the file to fix
(and `bosun doctor` / `bosun refresh --dry-run` show whether it works):

- ~/.claude/projects/<cwd with non-alphanumerics as "-">/<session-uuid>.jsonl: transcripts; the
  latest "custom-title" entry is the session's name
- ~/.claude/sessions/<pid>.json: one record per running Claude (sessionId, name, status, version,
  statusUpdatedAt, startedAt)
- ~/.claude.json: projects[<dir>].hasTrustDialogAccepted, set when you accept the folder trust prompt
- transcript entries (read by `bosun learn`): user prompts (`origin`, `promptSource`), tool calls
  and results (`is_error`, `permissionDecision.source` "user_*" when you answered a prompt, `toolUseResult`
  "User rejected tool use" when you refused one, `toolUseResult.answers` a question's answer),
  `queue-operation` (a message typed or pasted while Claude was busy; once the turn picks it
  up, it is stored only as an `attachment` of type `queued_command`), PreToolUse hook results
  (`attachment` hook_success), `system` turn ends and notices; subagents in
  <session-uuid>/subagents/*.jsonl next to the transcript
- ~/.claude/projects/<cwd as above>/memory/: Claude Code's memory for that folder (MEMORY.md, the
  index, and one note file per memory)
- failed requests (read by lib/login.py): a synthetic `assistant` entry with isApiErrorMessage,
  `error` (the Agent SDK's assistant-message error: authentication_failed, rate_limit,
  billing_error, server_error, ...), sometimes `apiErrorStatus` (HTTP status) and `apiError` (a
  finer code such as no_response); `claude -p --output-format stream-json` reports the same `error`
  on its assistant message and `is_error` / `api_error_status` on its result
- `claude auth status --json`: `loggedIn` and `authMethod`, from the stored credentials only (it
  makes no request, so a token the server revoked still shows as logged in)
- ~/.claude/plugins/installed_plugins.json (`plugins`: per plugin, its installs and `installPath`)
  and each plugin's .mcp.json (`mcpServers`, `${CLAUDE_PLUGIN_ROOT}` standing for that folder)
- `claude mcp list`: a line per MCP server a session in that folder gets, `<name>: <URL or command>
  - <health>`, claude.ai's connectors (named `claude.ai <Name>`) only with
  ENABLE_CLAUDEAI_MCP_SERVERS=true
- ~/.claude/settings.json: `skipDangerousModePermissionPrompt` (the bypass warning accepted); it, and a
  folder's `.claude/settings.json` and `.claude/settings.local.json`: `allowedMcpServers`, which Claude
  Code adds to the list a window is launched with (every scope's lists add up), so each widens it
  and `enabledPlugins` (plugin id -> on or off), merged key by key with the launch's `--settings` above
  them; the managed settings files (managed-settings.json, managed-settings.d/*.json, in
  /Library/Application Support/ClaudeCode on macOS): their `enabledPlugins` over every other source

Usage: claude_state.py resolve <workdir> <name>    the session bosun recorded as <name> in <workdir>
       claude_state.py remember <name> <session-uuid> <workdir> <window>
                                                   record <name> as that session, started by bosun
       claude_state.py follow --window <window> --conversation <name>
                                                   the SessionStart hook (payload on stdin): after a
                                                   /clear, <name>'s entry follows to the new session
       claude_state.py new-id                      a new session id (a UUID)
       claude_state.py list <workdir>              named sessions, newest first
       claude_state.py live <session-uuid>         pid of a running Claude holding the session
       claude_state.py registered <pid>...         the first <pid> that is a running Claude
       claude_state.py field <pid> <field>         a field of a running Claude's record
       claude_state.py describe <pid>              a running Claude's record and transcript (JSON)
       claude_state.py trusted <dir>               exit 0 if Claude Code trusts <dir>
       claude_state.py onboarded                   exit 0 if its first-run screens are done
       claude_state.py bypass-accepted             exit 0 if its bypass-mode warning was accepted
       claude_state.py chrome-onboarded            exit 0 if its Claude in Chrome screen was confirmed
       claude_state.py logged-in                   exit 0 if `claude auth status` says so
       claude_state.py set-trust <dir> true|false  record (or remove) folder trust
       claude_state.py prompts <transcript> [<ISO time>]
                                                   the prompts typed into a session (JSON lines),
                                                   also those typed while it was busy
       claude_state.py api-error <transcript>      the error the session's latest reply reports
                                                   (JSON), exit 3 if that reply is a normal one
       claude_state.py context <pid>               tokens a running Claude's latest turn read (input,
                                                   cache reads and writes): its conversation's size

Exit codes: 0 found / done, 3 not found, 2 usage.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_prompts
import download_marks
import prompt_bridge
import signals
from agent_files import (
    NOT_FOUND,
    USAGE,
    AnswerKeys,
    Ask,
    AskReader,
    CallEnd,
    Command,
    Conversation,
    FailedTurn,
    Found,
    GivenPrompt,
    LaunchSettings,
    Profile,
    PromptReader,
    Recorded,
    SaidBefore,
    Screen,
    Whose,
    at_own_dialog,
    command_line,
    emit,
    names_recording,
    never_asks,
    plain_id,
    process_start,
    read_object,
    recorded_in,
    reversed_lines,
    run_command,
    write_atomically,
)
from redact import redact
from screen_text import NBSP, box_lines, visible


PROMPT_MARK = "\u276f"  # the input line's prompt mark
QUEUED_HINT = "Press up to edit queued messages"  # in its empty box while messages are queued
UNKNOWN_COMMAND = "Unknown command"


# ---- the screen --------------------------------------------------------------------------------
# Claude Code's input box is the line starting with the prompt mark right under a horizontal rule, plus
# any continuation lines down to the next rule. Text it draws faint (a placeholder suggestion) is not typed.
# QUEUED_HINT, which it shows in the empty box while messages wait for its turn to end, reads as typed text
# (send's log had it 82 times by 2026-12-31): only a box holding exactly that is it (Screen.queued_hint).
# It has no questions to read: a window waiting on one shows the status `waiting`.


def claude_typed_text(lines: list[str]) -> str | None:
    """The text in Claude Code's box, if this screen has one."""
    box = box_lines(lines, PROMPT_MARK)
    if box is None:
        return None
    first = visible(box[0]).replace(NBSP, " ").lstrip()
    first = first.removeprefix(PROMPT_MARK)
    rest = [visible(line).replace(NBSP, " ") for line in box[1:]]
    return "\n".join([first, *rest]).strip()


def unknown_command_lines(capture: str) -> list[str]:
    """Claude's replies that a pasted prompt ran as an unknown slash command."""
    return [line.strip() for line in capture.splitlines() if UNKNOWN_COMMAND in line]


# ---- what a waiting window asks (lib/claude_prompts.py) ------------------------------------------

ASK_TAIL_BYTES = 1 << 20  # the transcript's tail read for the calls still pending: the current turn's


def transcript_tail(transcript: Path, limit: int = ASK_TAIL_BYTES) -> list[dict[str, Any]]:
    """The entries at the end of <transcript>, up to about <limit> bytes of them, oldest first."""
    entries: list[dict[str, Any]] = []
    size = 0
    try:
        for line in reversed_lines(transcript):
            size += len(line) + 1
            if size > limit and entries:  # the newest entry is kept whole, however large (a big Write's call)
                break
            with contextlib.suppress(ValueError):
                entry = json.loads(line)
                if isinstance(entry, dict):
                    entries.append(entry)
    except OSError:
        return []
    return entries[::-1]


def read_ask(agent: Mapping[str, Any], state: Path, window: str, now: datetime | None = None) -> Ask | None:
    """What a waiting window's Claude asks (<agent>: its `bosun sessions --json` entry), from the calls its
    transcript and the PreToolUse hook show pending, and the window's signals; None when it does not wait,
    or waits too briefly to say."""
    if agent.get("status") != "waiting":
        return None
    transcript = agent.get("transcript")
    entries = transcript_tail(Path(transcript)) if isinstance(transcript, str) and transcript else []
    changed = agent.get("statusUpdatedAt")
    since = datetime.fromtimestamp(changed / 1000, UTC) if isinstance(changed, (int, float)) else None
    session = agent.get("sessionId")
    found = signals.Signals.load(state, window, session if isinstance(session, str) else None)
    return claude_prompts.read_ask(
        window,
        claude_prompts.pending_calls(entries, found),
        found,
        since,
        now or datetime.now(UTC),
        claude_prompts.Record(
            own_screen=str(agent["waitingFor"]) if at_own_dialog(agent) else None,
            folder=str(agent.get("cwd") or ""),
        ),
    )


def ask_ended(transcript: str, key: str) -> CallEnd | None:
    """How a person answered the prompt <key> in <transcript>, once its call's result landed (its tail: the
    report asks within minutes of the prompt closing)."""
    return claude_prompts.call_end(transcript_tail(Path(transcript)), key) if transcript else None


def ask_watch(state: Path) -> tuple[Path, ...]:
    """What changes when a window's ask may have: its signals, the running sessions' records, and the bridge's
    requests (a long command is answerable only once its hook waits, which may be after the signal lands)."""
    return (state / signals.SIGNALS_DIR, LIVE_SESSIONS_DIR, *prompt_bridge.watched(state))


def said_before(prompt: GivenPrompt) -> SaidBefore | None:
    """What the session last said before <prompt>, whose hook runs as it is given (PromptReader.before)."""
    if not prompt.transcript:
        return None
    try:
        for entry in replies_last_first(Path(prompt.transcript)):
            at, text = entry_time(entry), reply_text(entry)
            if text.strip() and at is not None and at <= prompt.at:
                return SaidBefore(text)
    except FileNotFoundError:
        return SaidBefore("")  # a new session's first prompt
    except OSError:
        return None
    return SaidBefore("")


def own_schedule(transcript: Path) -> frozenset[str]:
    """What the session scheduled for itself (PromptReader.scheduled): scheduled_prompts, defined below."""
    return scheduled_prompts(transcript)


HARNESS = "claude"
NAMES_FILE = "claude-sessions.json"  # in bosun's state dir: the conversations bosun started, by name
NAMES_LOCK = "claude-sessions.lock"  # held while one writer reads and replaces it
BIN_KEY = "BOSUN_CLAUDE_BIN"  # the setting that names its command
PROFILE = Profile(
    bin_key=BIN_KEY,
    flags_key="BOSUN_CLAUDE_FLAGS",
    model_key="BOSUN_MODEL",
    names_sessions=True,
    statuses=frozenset({"idle", "busy", "shell", "waiting"}),
    remote_control=True,
    autocompact=True,
    subagents=True,
    state_files=(NAMES_FILE, NAMES_LOCK),
    display_name="Claude Code",
    setup_preview=("One Claude Code session per repo, and the orchestrator runs on it too.",),
    screen=Screen(
        claude_typed_text,
        never_asks,
        unknown_command_lines,
        permission=claude_prompts.permission_asks,
        queued_hint=QUEUED_HINT,
    ),
    connectors="connectors_claude",
    plugins="plugins_claude",
    verifies_quotes=True,
    reads_worktrees_folder=True,  # additionalDirectories (worktrees_folder_settings)
    session_env=("CLAUDECODE",),
    prompts=PromptReader(said_before, own_schedule),
    asks=AskReader(
        read=read_ask,
        watch=ask_watch,
        keys=AnswerKeys(
            yes=claude_prompts.PERMISSION_YES,
            no=claude_prompts.PERMISSION_NO,
            text_pick=claude_prompts.PERMISSION_TEXT,
            text_submit=(),
            question=claude_prompts.question_keys,
            text_as_prompt=True,  # the text goes as a new prompt of its own, not into the dialog
        ),
        shows=claude_prompts.screen_shows,
        verifiable=claude_prompts.ask_verifiable,
        decidable=claude_prompts.ask_decidable,
        why_at_mac=claude_prompts.why_at_mac,
        decide=prompt_bridge.DECIDER,  # the PermissionRequest hook `bosun hook decide` (lib/claude_bridge.py)
        ended=ask_ended,
    ),
)
MODEL_FLAG = re.compile(r"(?:^|\s)--model\s+(\S+)")
EFFORT_SETTING = re.compile(r'"effortLevel":"([a-z]+)"')
BOSUN_LAUNCHED = re.compile(r"\s--remote-control\s")
HOME = Path.home()
PROJECTS_DIR = HOME / ".claude" / "projects"
LIVE_SESSIONS_DIR = HOME / ".claude" / "sessions"
CONFIG_FILE = HOME / ".claude.json"
SETTINGS_FILE = HOME / ".claude" / "settings.json"
ALLOW_LIST = "allowedMcpServers"  # in a settings file: the MCP servers a session may reach
INSTALLED_PLUGINS = HOME / ".claude" / "plugins" / "installed_plugins.json"
ENABLED_PLUGINS = "enabledPlugins"  # in a settings file: plugin id (name@marketplace) -> on or off
# Where Claude Code reads its managed settings files: managed-settings.json and managed-settings.d/
MANAGED_DIR = Path(
    "/Library/Application Support/ClaudeCode" if sys.platform == "darwin" else "/etc/claude-code"
)
CLAUDE_AI_PREFIX = "claude.ai "  # how `claude mcp list` names claude.ai's connectors: claude.ai Acme Mail
SLACK_PLUGIN = "slack"
PLUGIN_ROOT = "${CLAUDE_PLUGIN_ROOT}"  # in a plugin's .mcp.json: the folder it is installed in
TITLE_MARKER = '"custom-title"'
SESSION_PREFIX = re.compile(r"^[0-9a-f]{8,36}$")  # a session id or its start, as references quote it
START_TIME_TOLERANCE_SECONDS = 2


# ---- transcripts -------------------------------------------------------------------------------


def project_dir(workdir: str) -> Path:
    resolved = str(Path(workdir).expanduser().resolve())
    return PROJECTS_DIR / "".join(c if c.isalnum() or c == "-" else "-" for c in resolved)


def latest_title(transcript: Path) -> str | None:
    title = None
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if TITLE_MARKER in line:
                try:
                    title = json.loads(line).get("customTitle", title)
                except json.JSONDecodeError:
                    continue
    return title


def transcripts_by_prefix(prefix: str) -> list[Path]:
    """Transcripts whose session id starts with <prefix>, the short id a reference quotes."""
    if not SESSION_PREFIX.match(prefix):
        return []
    return sorted(PROJECTS_DIR.glob(f"*/{prefix}*.jsonl"))


def named_sessions(workdir: str) -> list[tuple[float, str, str]]:
    """(mtime, session id, title) for every named session in <workdir>, newest first."""
    sessions = []
    for transcript in project_dir(workdir).glob("*.jsonl"):
        try:
            title = latest_title(transcript)
            if title:
                sessions.append((transcript.stat().st_mtime, transcript.stem, title))
        except OSError:
            continue  # vanished, unreadable or not a file
    return sorted(sessions, reverse=True)


# ---- the conversations bosun started, by name -------------------------------------------------
# A window resumes only a conversation bosun recorded here, never one found by its title: a conversation
# someone started by hand with the same title is theirs.


def state_dir() -> Path:
    return Path(os.environ.get("BOSUN_STATE_DIR") or HOME / ".local" / "state" / "bosun")


def names_path() -> Path:
    return state_dir() / NAMES_FILE


def known_names() -> dict[str, Any]:
    """The record: name -> {id, cwd, window}, or {forgotten} once `bosun adopt --forget` took its adopted
    conversation off (unclaim); a missing or garbled file reads as empty."""
    return read_object(names_path()) or {}


@contextlib.contextmanager
def names_locked() -> Iterator[None]:
    """The record's lock held, so that two writers never lose each other's entry."""
    path = names_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(NAMES_LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def write_entry(names: dict[str, Any], name: str, session_id: str, workdir: str, window: str) -> None:
    """<names> with <name> set, written: only with the record's lock held."""
    names[name] = {"id": session_id, "cwd": os.path.realpath(workdir), "window": window}
    write_atomically(names_path(), json.dumps(names, indent=1))


def remember(name: str, session_id: str, workdir: str, window: str) -> None:
    """Record <name> as the conversation <session_id> in <workdir>, which bosun started for <window>."""
    with names_locked():
        write_entry(known_names(), name, session_id, workdir, window)


def remember_if_new(name: str, session_id: str, workdir: str, window: str) -> bool:
    """remember, only when <name> has no entry at all, also a stale one (a followed id has no transcript until
    its first turn): checked and written under one hold of the lock."""
    with names_locked():
        names = known_names()
        if name in names:
            return False
        write_entry(names, name, session_id, workdir, window)
        return True


# ---- following a window's conversation across /clear (design: docs/design/own-conversations.md) -------
# Claude Code gives the conversation a new session id on /clear; the SessionStart hook bosun installs in its
# own launches (`bosun hook session`) moves the window's entry to it. Never on a /resume to another one.
FOLLOWED_SOURCES = ("clear",)


def follow(conversation: str, window: str, payload: Mapping[str, Any]) -> str:
    """Move <conversation>'s entry to the payload's session id, when its source is one bosun follows and its
    folder is the entry's: "moved", "same", "not followed", "no entry" or "other folder"."""
    session_id = str(payload.get("session_id") or "")
    if payload.get("source") not in FOLLOWED_SOURCES or not session_id or Path(session_id).name != session_id:
        return "not followed"
    cwd = str(payload.get("cwd") or "")
    with names_locked():
        names = known_names()
        entry = names.get(conversation)
        if not isinstance(entry, dict):
            return "no entry"
        if not in_folder(cwd, str(entry.get("cwd") or "")):
            return "other folder"
        if entry.get("id") == session_id:
            return "same"
        write_entry(names, conversation, session_id, str(entry["cwd"]), window)
        return "moved"


def in_folder(cwd: str, folder: str) -> bool:
    """Whether <cwd> is <folder> or inside <folder>.worktrees/ (the window's worktrees folder when the
    window's folder is the repo's top level), compared by path components, both resolved."""
    if not cwd or not folder:
        return False
    here, root = Path(os.path.realpath(cwd)), Path(os.path.realpath(folder))
    return here == root or here.is_relative_to(root.with_name(root.name + ".worktrees"))


def cmd_follow(args: list[str]) -> int:
    """The SessionStart hook: the payload on stdin, one line out, and exit 0 whatever came in."""
    flags = dict(zip(args[::2], args[1::2], strict=True))
    window, conversation = flags.get("--window", ""), flags.get("--conversation", "")
    try:
        payload = json.loads(sys.stdin.read())
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        payload = {}
    said = f"follow {conversation!r} ({window}), session {payload.get('session_id')}"
    try:
        print(f"{said}: {follow(conversation, window, payload)}")
    except (OSError, ValueError) as err:  # the watchdog reports the hook log's ERROR lines
        print(f"ERROR: {said}: the record was not written: {err}")
    return 0


def titled_here(workdir: str, session_id: str, name: str | None = None) -> bool:
    """Whether <session_id>'s transcript is in <workdir>'s project folder (and, given <name>, its latest
    title is <name>)."""
    if not session_id or Path(session_id).name != session_id:
        return False
    transcript = transcript_path(workdir, session_id)
    try:
        return transcript.is_file() and (name is None or latest_title(transcript) == name)
    except OSError:
        return False  # vanished or unreadable


# ---- a window an older bosun launched: its conversation, once (design: docs/design/own-conversations.md)


def keep(window: str, workdir: str, name: str, session_id: str, dry_run: bool = False) -> bool:
    """Record the running agent's conversation <session_id> as <name> for <window>, which an older bosun
    launched before this record existed: only when <name> has no entry at all and its transcript is in
    <workdir>'s folder. `bosun refresh` asks it before it stops the agent for a restart;
    <dry_run> answers whether it would, writing nothing."""
    if not name or name in known_names() or not titled_here(workdir, session_id):
        return False
    return dry_run or remember_if_new(name, session_id, workdir, window)


def adopt(window: str, workdir: str, name: str, dry_run: bool = False) -> str | None:
    """When <name> has no entry at all: the newest conversation bosun's own SessionStart
    signals of <window> name whose transcript is in <workdir>'s folder and still titled <name> (those hooks
    run only in windows bosun launched), recorded as <name>. `bosun launch` asks it before it looks the
    conversation up, `bosun refresh` before an update's start; <dry_run> answers which, writing nothing."""
    if not name or name in known_names():
        return None
    checked: set[str] = set()  # each transcript read once, however many lines name it
    for line in signals.lines_last_first(signals.signals_path(state_dir(), window)):
        session_id = str(line.get("session") or "")
        if line.get("event") != signals.SESSION_START or session_id in checked:
            continue
        checked.add(session_id)
        if titled_here(workdir, session_id, name):
            return session_id if dry_run or remember_if_new(name, session_id, workdir, window) else None
    return None


def resolve(workdir: str, name: str) -> str | None:
    """The conversation bosun recorded as <name> in <workdir>, if its transcript is still there. It reads
    only the record (never titles) and writes nothing, so doctor and dry runs may call it."""
    return recorded_id(known_names().get(name), workdir)


def recorded_id(entry: object, workdir: str) -> str | None:
    """The session id of the record's <entry>, when it is <workdir>'s and its transcript is still there."""
    if not isinstance(entry, dict) or entry.get("cwd") != os.path.realpath(workdir):
        return None
    session_id = entry.get("id")
    if not isinstance(session_id, str) or not session_id:
        return None
    return session_id if transcript_path(workdir, session_id).is_file() else None


def transcript_path(workdir: str, session_id: str) -> Path:
    return project_dir(workdir) / f"{session_id}.jsonl"


def session_transcript(entry: dict[str, Any]) -> Path | None:
    """The transcript of the session in <entry>, a running-session record: where its prompts are kept."""
    workdir, session_id = entry.get("cwd"), entry.get("sessionId")
    if not (isinstance(workdir, str) and isinstance(session_id, str) and workdir and session_id):
        return None
    return transcript_path(workdir, session_id)


@dataclass(frozen=True)
class Transcript:
    session_id: str
    title: str  # the latest custom title, "" for an unnamed session
    path: Path
    modified: float


def transcripts_since(workdir: str, since: float) -> list[Transcript]:
    """Every transcript in <workdir>'s project folder written to at or after <since> (epoch
    seconds), oldest first."""
    found = []
    for path in project_dir(workdir).glob("*.jsonl"):
        try:
            modified = path.stat().st_mtime
            if modified >= since:
                found.append(Transcript(path.stem, latest_title(path) or "", path, modified))
        except OSError:
            continue  # vanished, unreadable or not a file
    return sorted(found, key=lambda t: t.modified)


def subagent_transcripts(transcript: Path) -> list[Path]:
    return sorted((transcript.parent / transcript.stem / "subagents").glob("*.jsonl"))


ENTRYPOINT_LINE = re.compile(r'"entrypoint":')  # skips the lines that say nothing of where messages came from


def first_message(transcript: Path) -> dict[str, Any] | None:
    """The transcript's first entry that says where its messages come from (`entrypoint`), parsed."""
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if not ENTRYPOINT_LINE.search(line):
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and "entrypoint" in entry:
                return entry
    return None


def whose_conversation(session_id: str) -> Conversation:
    """Whose the conversation <session_id> is, by its transcript in any project folder: a person's when its
    messages came from the terminal or an editor, a script's (`claude -p`, the Agent SDK: an `sdk` entrypoint)
    or a subagent's (a sidechain) otherwise. A subagent's own transcript lies under its parent's folder
    (subagent_transcripts), so its id names no conversation here."""
    return whose_by(first_entry(session_id)[1])


def first_entry(session_id: str) -> tuple[Path | None, dict[str, Any] | None]:
    """<session_id>'s transcript in any project folder, and its first entry that says where its messages came
    from (None for either it lacks)."""
    transcript = next(PROJECTS_DIR.glob(f"*/{session_id}.jsonl"), None) if plain_id(session_id) else None
    try:
        return transcript, first_message(transcript) if transcript else None
    except OSError:
        return transcript, None


def whose_by(entry: Mapping[str, Any] | None) -> Conversation:
    """Whose a conversation whose first entry (first_message) is <entry> is."""
    if entry is None:
        return Conversation(Whose.MISSING)
    if str(entry.get("entrypoint")).startswith(SCRIPTED_ENTRYPOINT):
        return Conversation(Whose.HELPER, "a script's (`claude -p` or the Agent SDK)")
    if entry.get("isSidechain"):
        return Conversation(Whose.HELPER, "a subagent's")
    return Conversation(Whose.PERSON)


def find_conversation(session_id: str) -> Found:
    """What `bosun adopt` asks of a conversation: whose it is and its folder (its first entry's `cwd`), its
    transcript, and the Claude Code holding it now (its running-session record). A transcript that is not in
    its folder's project folder is one a window there could not resume."""
    transcript, entry = first_entry(session_id)
    conversation = whose_by(entry)
    if transcript is None or entry is None:
        return Found(conversation, file=str(transcript or ""))
    folder = str(entry.get("cwd") or "")
    holder = live_pid(session_id)
    problem = ""
    if folder and transcript.parent != project_dir(folder):
        problem = f"its transcript is not in {folder}'s project folder, so a window there could not resume it"
    return Found(
        conversation,
        folder=folder,
        file=str(transcript),
        holders=(holder,) if holder else (),
        close="/exit in the Claude Code that has it open",
        problem=problem,
    )


def claim(name: str, window: str, session_id: str, folder: str) -> None:
    """Record <session_id> as the conversation bosun knows by <name> in <folder> for <window>, for `bosun
    adopt` (the record's lock held, as every writer of it)."""
    remember(name, session_id, folder, window)


def on_record(name: str) -> Recorded | None:
    return recorded_in(known_names(), name)


def names_of(session_id: str) -> tuple[str, ...]:
    return names_recording(known_names(), session_id)


def restore(name: str, entry: Mapping[str, Any]) -> None:
    """<entry> back under <name>, as the record had it."""
    with names_locked():
        names = known_names()
        names[name] = dict(entry)
        write_atomically(names_path(), json.dumps(names, indent=1))


def unclaim(name: str, session_id: str) -> bool:
    """Take <name>'s conversation off the record, when it records <session_id>; False when it does not. What
    stays under <name> is a mark with no id ({"forgotten": <session_id>}): no conversation resolves by it, and
    since <name> has an entry, the launch's adopt (bosun's own signals of the window, the conversation titled
    with its name) never takes the forgotten one back once the window has run it. The window's next start
    begins a new conversation, which its launch records in its place."""
    with names_locked():
        names = known_names()
        found = recorded_in(names, name)
        if found is None or found.id != session_id:
            return False
        names[name] = {"forgotten": session_id}
        write_atomically(names_path(), json.dumps(names, indent=1))
        return True


# ---- running sessions --------------------------------------------------------------------------


# ---- plugins -----------------------------------------------------------------------------------


def slack_plugin_mcp_config(installed: Path | None = None) -> dict[str, Any] | None:
    """The Slack plugin's MCP server as an --mcp-config document, or None if the plugin is not
    installed or has more than one server. The server keeps the name Claude Code gives a plugin's
    server (plugin:<plugin>:<server>), so a headless Claude with --strict-mcp-config finds the login
    it stored for it (the plugin's .mcp.json under the server's name alone has no login)."""
    prefix = f"plugin:{SLACK_PLUGIN}:"
    servers = {
        name: config for name, config in plugin_mcp_servers(installed).items() if name.startswith(prefix)
    }
    return {"mcpServers": servers} if len(servers) == 1 else None


def plugin_mcp_servers(installed: Path | None = None) -> dict[str, dict[str, Any]]:
    """Every installed plugin's MCP servers, keyed as Claude Code names them (plugin:<plugin>:<server>),
    with ${CLAUDE_PLUGIN_ROOT} in `command`, `args` and `url` replaced by the plugin's folder. A plugin's
    .mcp.json may hold several servers; where a plugin is installed more than once, the first wins."""
    plugins = (read_object(installed or INSTALLED_PLUGINS) or {}).get("plugins")
    found: dict[str, dict[str, Any]] = {}
    for key, installs in (plugins if isinstance(plugins, dict) else {}).items():
        plugin = str(key).split("@")[0]
        for install in installs if isinstance(installs, list) else []:
            for server, config in install_servers(install).items():
                found.setdefault(f"plugin:{plugin}:{server}", config)
    return found


def install_servers(install: object) -> dict[str, dict[str, Any]]:
    """The servers in one installed plugin's .mcp.json, its root expanded; none for an install without
    an absolute path, whose .mcp.json would be read in this process's folder (a window's own)."""
    if not isinstance(install, dict):
        return {}
    root = str(install.get("installPath") or "")
    if not Path(root).is_absolute():
        return {}
    servers = (read_object(Path(root) / ".mcp.json") or {}).get("mcpServers")
    if not isinstance(servers, dict):
        return {}
    return {
        str(name): expand_root(config, root) for name, config in servers.items() if isinstance(config, dict)
    }


def expand_root(config: dict[str, Any], root: str) -> dict[str, Any]:
    def expanded(value: object) -> object:
        return value.replace(PLUGIN_ROOT, root) if isinstance(value, str) else value

    result = dict(config)
    for key in ("command", "url"):
        if key in result:
            result[key] = expanded(result[key])
    if isinstance(result.get("args"), list):
        result["args"] = [expanded(arg) for arg in result["args"]]
    return result


def unexpanded(config: dict[str, Any]) -> bool:
    """Whether a plugin server's `command`, `args` or `url` still holds a `${...}` after expand_root: a
    variable Claude Code expands from its own environment, which bosun cannot know."""
    args = config.get("args")
    values = [config.get("command"), config.get("url"), *(args if isinstance(args, list) else [])]
    return any(isinstance(value, str) and "${" in value for value in values)


# ---- the MCP servers a window would get ------------------------------------------------------------


class McpListError(RuntimeError):
    """`claude mcp list` gave no answer to read: it failed, timed out or listed no server."""


MCP_LIST_TIMEOUT_SECONDS = 30.0
URL_SCHEMES = ("http://", "https://")


def mcp_server_targets(
    claude_bin: str, cwd: Path, timeout: float = MCP_LIST_TIMEOUT_SECONDS
) -> dict[str, str]:
    """Each MCP server a Claude Code started in <cwd> would get, and its URL or command line, from
    `claude mcp list` (which connects to each to check it, a few seconds). claude.ai's connectors are
    listed only with ENABLE_CLAUDEAI_MCP_SERVERS=true."""
    try:
        result = run_in_own_group(
            [claude_bin, "mcp", "list"], cwd, {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "true"}, timeout
        )
    except subprocess.TimeoutExpired as exc:
        raise McpListError(f"timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise McpListError(f"could not run {claude_bin}: {exc.strerror or exc}") from exc
    if result.returncode != 0:
        raise McpListError(f"exited {result.returncode}")
    targets = parse_mcp_list(result.stdout)
    if not targets:
        raise McpListError("no server in its output")
    return targets


def run_in_own_group(
    argv: list[str], cwd: Path, env: dict[str, str], timeout: float
) -> subprocess.CompletedProcess[str]:
    """<argv> run in a process group of its own, its output kept. One that outlasts <timeout> is killed
    with its whole group, every stdio server `claude mcp list` started to check it included, so none is
    left behind, and TimeoutExpired raised."""
    with subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as process:
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()  # not communicate(): a server that left the group may hold the pipes open
            raise
    return subprocess.CompletedProcess(argv, process.returncode, out, err)


def parse_mcp_list(text: str) -> dict[str, str]:
    """The one reader of `claude mcp list`'s text (Claude Code 2.1.319): a line per server,
    `<name>: <target> - <status>`, after a line saying it is checking. The target is a URL (then
    followed by its transport, ` (HTTP)`) or a command line; the status may itself hold ` - `."""
    targets: dict[str, str] = {}
    for line in text.splitlines():
        name, colon, rest = line.partition(": ")
        target, dash, _status = rest.partition(" - ")
        target = target.strip()
        if not (colon and dash and name.strip() and target):
            continue
        targets[name.strip()] = target.split()[0] if target.startswith(URL_SCHEMES) else target
    return targets


def record(pid: int | str) -> dict[str, Any] | None:
    return read_object(LIVE_SESSIONS_DIR / f"{pid}.json")


def is_stale(entry: dict[str, Any]) -> bool:
    """A record whose pid now belongs to a process started after the record was written: Claude
    exited without cleaning up and the pid was reused. A record without a pid (written partly) is
    no live session's either."""
    pid = entry.get("pid")
    if not isinstance(pid, int):
        return True
    started_at = entry.get("startedAt")
    if not isinstance(started_at, (int, float)):
        return False
    began = process_start(pid)
    return began is not None and began > started_at / 1000 + START_TIME_TOLERANCE_SECONDS


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False  # gone, or another user's process
    return True


def alive(entry: dict[str, Any]) -> bool:
    """Whether <entry> is a running Claude's record: its pid runs, and is not a reused one (is_stale)."""
    pid = entry.get("pid")
    return isinstance(pid, int) and running(pid) and not is_stale(entry)


def live_records(key: str, value: str) -> Iterator[dict[str, Any]]:
    """The records of running Claudes whose <key> (sessionId, name) is <value>."""
    for registry in LIVE_SESSIONS_DIR.glob("*.json"):
        entry = read_object(registry)
        if entry is not None and entry.get(key) == value and alive(entry):
            yield entry


def live_pid(session_id: str) -> int | None:
    entry = next(live_records("sessionId", session_id), None)
    return int(entry["pid"]) if entry else None


def live_status(name: str) -> str | None:
    """The status (idle, busy, shell, waiting) of the running Claude whose session is named
    <name>: a repo window's session carries the window's name."""
    entry = next(live_records("name", name), None)
    return str(entry.get("status") or "") or None if entry else None


# ---- folder trust ------------------------------------------------------------------------------


def trust_recorded(directory: str) -> bool | None:
    """Whether ~/.claude.json marks <directory> as trusted; None if the file is there but cannot be read."""
    if not CONFIG_FILE.exists():
        return False
    config = read_object(CONFIG_FILE)
    projects = config.get("projects", {}) if config is not None else None
    if not isinstance(projects, dict):
        return None
    entry = projects.get(os.path.realpath(directory), {})
    return isinstance(entry, dict) and entry.get("hasTrustDialogAccepted") is True


def trusted(directory: str) -> bool:
    return trust_recorded(directory) is True


def onboarded() -> bool:
    """Whether someone went through the first-run screens (the theme, the security notes). Until then
    every interactive Claude stops at them, and no setting skips them."""
    return (read_object(CONFIG_FILE) or {}).get("hasCompletedOnboarding") is True


def chrome_onboarded() -> bool:
    """Whether someone went through the screen `claude --chrome` showed once ("Claude in Chrome": what it
    may do in your browser, Enter to confirm), on the Claude Code versions that show it (2.1.308 shows
    none)."""
    return (read_object(CONFIG_FILE) or {}).get("hasCompletedClaudeInChromeOnboarding") is True


def bypass_accepted() -> bool:
    """Whether someone accepted the warning that --dangerously-skip-permissions shows once per machine:
    its cursor starts on "No, exit", so an unattended window never gets past it."""
    return (read_object(SETTINGS_FILE) or {}).get("skipDangerousModePermissionPrompt") is True


def saved_model() -> tuple[str, str]:
    """The model and effort Claude Code starts a session with when it is given neither: what /model and
    /effort last saved in ~/.claude/settings.json (`model`, `effortLevel`); "" for one never saved, which
    leaves Claude Code's own choice for the plan."""
    saved = read_object(SETTINGS_FILE) or {}
    model, effort = saved.get("model"), saved.get("effortLevel")
    return (model if isinstance(model, str) else "", effort if isinstance(effort, str) else "")


# The advisor (docs/configuration.md, "The advisor"): `advisorModel` in a session's settings, saved by
# /advisor; CLAUDE_CODE_DISABLE_ADVISOR_TOOL in its env turns it off (an empty advisorModel falls back to
# Claude Code's default advisor). It must be at least as capable as the session's model, or Claude Code skips
# it with a line in its debug log only (checked on 2.1.337: "Skipping advisor - claude-opus-5-5 cannot
# advise claude-fable-5-2").
ADVISOR_OFF = "off"
DISABLE_ADVISOR = "CLAUDE_CODE_DISABLE_ADVISOR_TOOL"
# The model families by capability, as Claude Code pairs them; a model of none of them is not judged.
MODEL_RANK = {"haiku": 1, "sonnet": 2, "opus": 3, "fable": 4}


def saved_advisor() -> str:
    """The advisor /advisor last saved in ~/.claude/settings.json (`advisorModel`); "" for none."""
    advisor = (read_object(SETTINGS_FILE) or {}).get("advisorModel")
    return advisor if isinstance(advisor, str) else ""


def advisor_settings(advisor: str) -> dict[str, Any]:
    """A session's settings for BOSUN_ADVISOR_MODEL <advisor>: off, a model, or "" (nothing: the saved
    one)."""
    if advisor == ADVISOR_OFF:
        return {"env": {DISABLE_ADVISOR: "1"}}
    return {"advisorModel": advisor} if advisor else {}


def model_rank(model: str) -> int | None:
    """A model's family rank (an alias, `fable`, or a full name, `claude-fable-5-2`); None for one not
    known."""
    name = (
        model.strip().lower().removeprefix("claude-").split("[")[0]
    )  # opus[1m]: its context, not its family
    return next((rank for family, rank in MODEL_RANK.items() if name.split("-")[0] == family), None)


# Claude Code from Homebrew's cask carries macOS's download mark (com.apple.quarantine), as Codex's programs
# do, and a marked copy of it was held at its first launch from a window of bosun's tmux server (the Mac VM,
# 2026-12-09, probe 20: killed at 60 s; unmarked, it started in 6 s). A brew upgrade brings a new file with a
# new mark, so a window restarted after one would not start Claude Code until someone answered macOS. bosun
# launch takes the mark off where codesign confirms Apple notarized it for its own team
# (lib/download_marks.py). Its native installer, which updates itself, downloads with no mark.
CLAUDE_WORDS = download_marks.Wording(
    program="Claude Code",
    window="Claude window",
    signer="claude",
    held="if it was never opened, a Claude window's start waits for a prompt on the screen and Claude Code "
    "never starts. Run claude once in your terminal and answer macOS if it asks, or take the mark off "
    f"yourself: xattr -d {download_marks.QUARANTINE} {{path}}",
)


def install_finding(agent_bin: str) -> tuple[str, str] | None:
    """What bosun doctor says of the claude program <agent_bin> runs (resolved through its links), as
    download_marks.finding has it. None: not installed."""
    claude = download_marks.installed(agent_bin)
    return None if claude is None else download_marks.finding(claude, claude, CLAUDE_WORDS)


def let_through(agent_bin: str, dry_run: bool = False) -> list[str]:
    """What bosun launch does before a Claude window starts: the download mark taken off the claude program
    <agent_bin> runs where codesign confirms Apple notarized it for the team that signed it, so that it does
    not wait at its first launch from the window (a cask install, and every Homebrew upgrade). A line if it
    is marked, saying what came of it; nothing otherwise. <dry_run>: what it would do, changing nothing."""
    claude = download_marks.installed(agent_bin)
    return [] if claude is None else download_marks.let_through(claude, [claude], dry_run=dry_run)


def advisor_pairing(advisor: str, model: str) -> str:
    """What is wrong with <advisor> for a session of <model>, as BOSUN_ADVISOR_MODEL and the window's model
    say ("" or "-": the saved choices): an advisor less capable than the model, which Claude Code skips
    without a word; "" when it pairs, is off or either one is not known."""
    advisor = advisor or saved_advisor()
    model = "" if model == "-" else model
    model = model or saved_model()[0]
    if advisor == ADVISOR_OFF:
        return ""
    advisor_rank, model_rank_ = model_rank(advisor), model_rank(model)
    if advisor_rank is None or model_rank_ is None or advisor_rank >= model_rank_:
        return ""
    return (
        f"its advisor ({advisor}) is less capable than its model ({model}), so Claude Code skips the advisor "
        "without a word: set BOSUN_ADVISOR_MODEL to a model at least as capable, or off"
    )


def settings_allow_list(path: Path) -> list[Any] | None:
    """The `allowedMcpServers` a settings file holds; None when the file is missing or unreadable, or
    holds no such list."""
    entries = (read_object(path) or {}).get(ALLOW_LIST)
    return entries if isinstance(entries, list) else None


def settings_scopes(cwd: Path) -> tuple[Path, ...]:
    """The settings files a window started in <cwd> reads beside its launch settings, lowest precedence
    first: mine, and the folder's shared and local project settings. Their `allowedMcpServers` add to the one
    the window is launched with; their `enabledPlugins` merge key by key, the later file's value winning.
    Each once, as a folder that is my home folder has my settings as its project's."""
    project = Path(cwd) / ".claude"
    files: dict[Path, Path] = {}
    for path in (SETTINGS_FILE, project / "settings.json", project / "settings.local.json"):
        files.setdefault(path.resolve(), path)
    return tuple(files.values())


def settings_allow_lists(cwd: Path) -> list[tuple[Path, list[Any]]]:
    """Each of settings_scopes(<cwd>) that holds `allowedMcpServers` entries, and those entries. Claude
    Code adds them up, so each widens a window's own list (docs/design/connectors.md)."""
    return [(path, entries) for path in settings_scopes(cwd) if (entries := settings_allow_list(path))]


def plugin_switches(settings: dict[str, Any] | None) -> dict[str, bool]:
    """The `enabledPlugins` of a settings object: each plugin id (`name@marketplace`) and whether it is on.
    An entry that is not a Boolean is not one Claude Code takes, so it is left out."""
    table = (settings or {}).get(ENABLED_PLUGINS)
    if not isinstance(table, dict):
        return {}
    return {str(key): value for key, value in table.items() if isinstance(value, bool)}


def enabled_plugins(cwd: Path) -> dict[str, bool]:
    """What the settings scopes of a window started in <cwd> (settings_scopes) say of each plugin they
    mention, merged as Claude Code merges them: key by key, the highest-precedence file that mentions a
    plugin deciding it (docs.claude.com: plugins, "Find where a plugin is enabled")."""
    merged: dict[str, bool] = {}
    for path in settings_scopes(cwd):
        merged.update(plugin_switches(read_object(path)))
    return merged


def managed_plugins(managed_dir: Path | None = None) -> dict[str, bool]:
    """What the managed settings files say of each plugin they mention: `managed-settings.json`, then each
    `managed-settings.d/*.json` in alphabetical order (not hidden), the later one winning, as Claude Code
    merges them. A `true` there forces the plugin on and a `false` blocks it, over every other source. Only
    the files: an MDM profile or server-managed settings are not read (best effort)."""
    folder = managed_dir or MANAGED_DIR
    drop_ins = sorted(
        path for path in (folder / "managed-settings.d").glob("*.json") if not path.name.startswith(".")
    )
    merged: dict[str, bool] = {}
    for path in (folder / "managed-settings.json", *drop_ins):
        merged.update(plugin_switches(read_object(path)))
    return merged


class UnreadableFile(ValueError):
    """A file of Claude Code's that is there but is no JSON object bosun can read (<path>)."""

    def __init__(self, path: Path) -> None:
        super().__init__(str(path))
        self.path = path


def unparsable(path: Path) -> bool:
    """Whether <path> is there but is no JSON object bosun can read (Claude Code reads it as nothing too)."""
    return path.exists() and read_object(path) is None


def unread_scopes(cwd: Path) -> tuple[Path, ...]:
    """The settings scopes of a window started in <cwd> (settings_scopes) that are there but do not parse:
    what they say of plugins is not read."""
    return tuple(path for path in settings_scopes(cwd) if unparsable(path))


def installed_plugin_ids(installed: Path | None = None) -> tuple[str, ...]:
    """The id (`name@marketplace`) of every plugin installed_plugins.json records, at any scope; none without
    the file. UnreadableFile when it is there but does not parse: nothing can tell what is installed then."""
    path = installed or INSTALLED_PLUGINS
    if unparsable(path):
        raise UnreadableFile(path)
    plugins = (read_object(path) or {}).get("plugins")
    return tuple(str(key) for key in plugins) if isinstance(plugins, dict) else ()


def is_claude_ai_connector(name: str) -> bool:
    """Whether <name> is how `claude mcp list` names one of claude.ai's connectors."""
    return name.startswith(CLAUDE_AI_PREFIX)


def set_trust(directory: str, trust: bool) -> None:
    """Rewrite ~/.claude.json with the entry set or removed, so a reader never sees a partial file.
    Claude Code re-reads the file before its own
    writes, so the entry survives running sessions."""
    target = Path(os.path.realpath(CONFIG_FILE))
    try:
        config = json.loads(target.read_text())
    except FileNotFoundError:
        config = {}
    projects = config.setdefault("projects", {})
    key = os.path.realpath(directory)
    if trust:
        projects.setdefault(key, {})["hasTrustDialogAccepted"] = True
    elif key in projects:
        projects[key].pop("hasTrustDialogAccepted", None)
        if not projects[key]:  # nothing but the trust was ever known of this folder
            del projects[key]
    write_atomically(target, json.dumps(config, indent=2), mode=0o600)


# ---- what happened in a transcript (read by `bosun learn`) ---------------------------------

USER_REJECTED = "The user doesn't want to proceed with this tool use"
USER_SAID = "the user said:"
TASK_NOTIFICATION = "<task-notification>"
ASK_USER_TOOL = "AskUserQuestion"
TEXT_LIMIT = 600
SUMMARY_LIMIT = 200
PASTED = re.compile(r"</?pasted_content[^>]*>")
COMMAND_TAGS = re.compile(r"<command-(?:name|args)>(.*?)</command-(?:name|args)>", re.DOTALL)
COMMAND_NOISE = re.compile(r"<command-message>.*?</command-message>", re.DOTALL)


@dataclass(frozen=True)
class Event:
    """One thing that happened in a session, in terms that do not depend on Claude Code:

    prompt      a message to the session (origin: typed; queued: it arrived while the session was
                busy and waited for the turn to end; mid-turn: it arrived while busy and was added to
                the running turn; undelivered: it arrived while busy and was never delivered;
                whole: its whole text, when <text> is cut)
    tool-error  a tool call that failed
    rejected    a tool call you refused at its permission prompt (text: what you said, if anything)
    permission  a permission prompt you answered (waited: seconds from the call to the answer,
                including the run time of the tool)
    question    a question the session asked you (waited: until you answered)
    hook-deny   a PreToolUse hook refused a tool call (text: its reason)
    command     a shell command (tool Bash), with its first line
    reply       the session's last text at the end of a turn
    notice      context compaction, Remote Control disconnects and other warnings
    """

    at: datetime
    kind: str
    text: str = ""
    tool: str = ""
    waited: float | None = None
    origin: str = ""
    failed: bool = False
    whole: str = ""


def prompt_event(at: datetime, text: str, origin: str) -> Event:
    cut = short(text, TEXT_LIMIT)
    return Event(at, "prompt", cut, origin=origin, whole=text if len(text) > TEXT_LIMIT else "")


def short(text: str, limit: int = SUMMARY_LIMIT) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def entry_time(entry: dict[str, Any]) -> datetime | None:
    stamp = entry.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp)
    except ValueError:
        return None


def block_text(content: object) -> str:
    """The text of a message or tool result: a string, or the text blocks of a list."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return ""


def prompt_text(text: str) -> str:
    """A prompt as you would read it: slash commands as typed, pasted text unwrapped."""
    commands = COMMAND_TAGS.findall(text)
    if commands:
        return " ".join(c.strip() for c in commands if c.strip())
    return PASTED.sub("", COMMAND_NOISE.sub("", text)).strip()


QUEUED_COMMAND = "queued_command"
HUMAN_ORIGINS = (None, "human")
PROMPT_MODE = "prompt"


def typed_prompt(entry: dict[str, Any]) -> tuple[str, str] | None:
    """(text, origin) of a prompt someone typed or pasted, from a transcript entry, else None.

    Two shapes: a `user` entry (not a tool result, not meta, from a human; origin: its
    promptSource, else "typed"), and a prompt typed while the session was busy, which Claude Code
    stores only as an `attachment` of type `queued_command` (commandMode "prompt", origin human or
    none) when the turn picks it up (origin "queued"). Background-task notifications and other
    injected messages are not prompts."""
    if entry.get("type") == "attachment":
        return queued_prompt(entry.get("attachment") or {})
    if entry.get("type") != "user" or entry.get("isMeta") or has_tool_result(entry):
        return None
    if entry.get("isCompactSummary"):  # the summary after /compact, written by Claude, not typed
        return None
    return user_prompt(entry)


def user_prompt(entry: dict[str, Any]) -> tuple[str, str] | None:
    text = prompt_text(block_text((entry.get("message") or {}).get("content")))
    human = (entry.get("origin") or {}).get("kind") in HUMAN_ORIGINS
    if not text or text.startswith(TASK_NOTIFICATION) or not human:
        return None
    return text, str(entry.get("promptSource") or "typed")


def queued_prompt(attachment: dict[str, Any]) -> tuple[str, str] | None:
    if attachment.get("type") != QUEUED_COMMAND or attachment.get("commandMode") != PROMPT_MODE:
        return None
    text = prompt_text(block_text(attachment.get("prompt")))
    human = (attachment.get("origin") or {}).get("kind") in HUMAN_ORIGINS
    return (text, "queued") if text and human else None


def has_tool_result(entry: dict[str, Any]) -> bool:
    content = (entry.get("message") or {}).get("content")
    blocks = content if isinstance(content, list) else []
    return any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks)


@dataclass(frozen=True)
class Prompt:
    at: datetime
    text: str
    origin: str  # typed (or Claude Code's promptSource), queued


def user_prompts(transcript: Path, since: datetime | None = None) -> list[Prompt]:
    """Every prompt typed into a session (also while it was busy), oldest first: what the user
    said there. Use this, not a filter on `user` entries, which misses queued prompts."""
    found = []
    with transcript.open(errors="replace") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            at = entry_time(entry) if isinstance(entry, dict) else None
            prompt = typed_prompt(entry) if at is not None else None
            if prompt and at is not None and (since is None or at >= since):
                found.append(Prompt(at, *prompt))
    return sorted(found, key=lambda p: p.at)


PROMPT_LINE = re.compile(r'"type":\s*"user"|"queued_command"')  # skips the rest of a long transcript unparsed
SCRIPTED_ENTRYPOINT = "sdk"  # `claude -p` and the Agent SDK: a script's prompts, not someone at work


def prompt_entries(transcript: Path) -> Iterator[dict[str, Any]]:
    """The entries of a transcript that can be prompts someone typed, parsed."""
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if not PROMPT_LINE.search(line):
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and not str(entry.get("entrypoint")).startswith(SCRIPTED_ENTRYPOINT):
                yield entry


def transcript_prompt_uses(transcript: Path, since: datetime) -> Iterator[tuple[str, datetime]]:
    cwd = ""
    for entry in prompt_entries(transcript):
        cwd = str(entry.get("cwd") or cwd)
        at = entry_time(entry)
        if at is not None and at >= since and cwd and typed_prompt(entry):
            yield cwd, at


def prompt_history(since: datetime) -> Iterator[tuple[str, datetime]]:
    """Where and when someone typed a prompt since <since>, across all projects, never what: what
    `bosun init` recommends repos and a schedule from."""
    for transcript in PROJECTS_DIR.glob("*/*.jsonl"):
        try:
            if transcript.stat().st_mtime >= since.timestamp():
                yield from transcript_prompt_uses(transcript, since)
        except OSError:
            continue  # vanished or unreadable


@dataclass(frozen=True)
class Activity:
    """One entry of a transcript as the Impact view counts it: when, what kind (`assistant`, a
    `tool-result`, a `prompt` someone typed, or a message `injected` into the session that starts a
    turn without being typed: a background-task notification, another session's message), and for
    an assistant message its id, model and token usage (input, output, cache_write, cache_read, and
    cache_write_1h: the part of cache_write written with the 1-hour lifetime)."""

    at: datetime
    kind: str
    message_id: str = ""
    model: str = ""
    usage: tuple[tuple[str, int], ...] = ()
    text: str = ""
    scheduled: bool = False  # an injected prompt Claude Code itself sent on a schedule (cron, wake-up)


ACTIVITY_ASSISTANT, ACTIVITY_TOOL_RESULT, ACTIVITY_PROMPT = "assistant", "tool-result", "prompt"
ACTIVITY_INJECTED = "injected"
INJECTED_TEXT_LIMIT = 200  # enough to tell what kind of message it is
USAGE_FIELDS = (
    ("input", "input_tokens"),
    ("output", "output_tokens"),
    ("cache_write", "cache_creation_input_tokens"),
    ("cache_read", "cache_read_input_tokens"),
)
# The 1-hour share of the cache writes, from usage.cache_creation (absent in older transcripts: then
# every write counts as a 5-minute one).
CACHE_WRITE_1H = ("cache_write_1h", "cache_creation", "ephemeral_1h_input_tokens")


def assistant_activity(entry: dict[str, Any], at: datetime) -> Activity:
    message = entry.get("message") or {}
    usage = message.get("usage") or {}
    name_1h, group, key_1h = CACHE_WRITE_1H
    write_1h = (name_1h, int((usage.get(group) or {}).get(key_1h) or 0))
    counts = (*((name, int(usage.get(key) or 0)) for name, key in USAGE_FIELDS), write_1h)
    return Activity(
        at, ACTIVITY_ASSISTANT, str(message.get("id") or ""), str(message.get("model") or ""), counts
    )


def entry_activity(entry: dict[str, Any]) -> Activity | None:
    at = entry_time(entry)
    if at is None:
        return None
    if entry.get("type") == "assistant":
        return assistant_activity(entry, at)
    if entry.get("type") == "user" and has_tool_result(entry):
        return Activity(at, ACTIVITY_TOOL_RESULT)
    prompt = typed_prompt(entry)
    if prompt:
        return Activity(at, ACTIVITY_PROMPT, text=prompt[0])
    injected = injected_text(entry)
    if not injected:
        return None
    return Activity(at, ACTIVITY_INJECTED, text=injected, scheduled=bool(entry.get("isMeta")))


SYSTEM_SOURCE = "system"


def injected_text(entry: dict[str, Any]) -> str:
    """The opening of a user entry nobody typed that starts a turn (a background-task notification,
    a message from another session, a prompt Claude Code sends on a schedule: a meta entry whose
    promptSource is "system"), else "". Other meta entries (a slash command's expanded text) and
    the summary after /compact are not turns of their own."""
    if entry.get("type") != "user" or entry.get("isCompactSummary"):
        return ""
    if entry.get("isMeta") and entry.get("promptSource") != SYSTEM_SOURCE:
        return ""
    text = block_text((entry.get("message") or {}).get("content")).strip()
    return text[:INJECTED_TEXT_LIMIT]


def transcript_activity(transcript: Path) -> list[Activity]:
    """Every assistant message, tool result, typed prompt and injected message of a transcript,
    oldest first: what lib/impact_collect.py turns into busy time, prompts, tokens and what
    triggered each turn."""
    found = []
    with transcript.open(errors="replace") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            activity = entry_activity(entry) if isinstance(entry, dict) else None
            if activity is not None:
                found.append(activity)
    return sorted(found, key=lambda a: a.at)


QUEUE_DELIVERED = "remove"
MID_TURN_ORIGIN = "mid-turn"


def mid_turn_prompt(entry: dict[str, Any]) -> str | None:
    """A prompt sent while the session was busy and delivered into the running turn: Claude Code
    keeps it only as a `queue-operation` "remove" entry (no prompt entry of its own follows)."""
    if entry.get("type") != "queue-operation" or entry.get("operation") != QUEUE_DELIVERED:
        return None
    text = prompt_text(str(entry.get("content") or ""))
    return text if text and not text.startswith(TASK_NOTIFICATION) else None


RECEIVED_TAIL_BYTES = 1 << 20  # the transcript's tail `received` reads: a send looks seconds after its paste


def same_prompt(a: str, b: str) -> bool:
    """The same message, read as a prompt (pasted text unwrapped) and with its whitespace runs as one."""
    return " ".join(prompt_text(a).split()) == " ".join(b.split())


def took(entry: dict[str, Any], text: str) -> bool:
    """Whether <entry> says the session took <text>: queued while its turn ran (a `queue-operation`
    enqueue, which the turn then takes or removes into it), or a prompt of its own."""
    if entry.get("type") == "queue-operation":
        return entry.get("operation") in ("enqueue", QUEUE_DELIVERED) and same_prompt(
            str(entry.get("content") or ""), text
        )
    prompt = typed_prompt(entry)
    return prompt is not None and same_prompt(prompt[0], text)


def received(entry: dict[str, Any], text: str, since: datetime) -> bool:
    """Whether the session of <entry>, a running-session record, took <text> after <since>: what `bosun send`
    asks when the message still shows in the input line, where Claude Code leaves one sent while its turn
    runs until the turn takes it. An earlier send of the same text never counts."""
    transcript = session_transcript(entry)
    if transcript is None or not text.strip():
        return False
    for found in reversed(transcript_tail(transcript, RECEIVED_TAIL_BYTES)):
        at = entry_time(found)
        if at is None:
            continue
        if at < since:
            return False
        if took(found, text):
            return True
    return False


def delivered_prompts(transcript: Path) -> list[Prompt]:
    """Every prompt the session received from its user, oldest first: user_prompts, plus those
    delivered into a running turn (origin mid-turn). Tool results, meta entries, the summary after
    /compact and background-task notifications are not prompts; text other sessions or bosun
    put there still is, so callers filter it (lib/approvals.py)."""
    found = user_prompts(transcript)
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if '"queue-operation"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            at = entry_time(entry) if isinstance(entry, dict) else None
            text = mid_turn_prompt(entry) if at is not None else None
            if text and at is not None:
                found.append(Prompt(at, text, MID_TURN_ORIGIN))
    return sorted(found, key=lambda p: p.at)


@dataclass(frozen=True)
class Reply:
    at: datetime
    text: str


def reply_text(entry: object) -> str:
    """The text blocks of <entry> when it is a reply of the main conversation (is_reply), joined; else ""."""
    if not isinstance(entry, dict) or not is_reply(entry):
        return ""
    blocks = (entry.get("message") or {}).get("content")
    if not isinstance(blocks, list):
        return ""
    texts = [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(str(t) for t in texts if t)


def reply_texts(transcript: Path) -> list[Reply]:
    """The text of each reply of the main conversation (not a subagent's), oldest first: what the session
    showed its user. lib/approvals.py reads in it the plan a yes answered."""
    found = []
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if '"assistant"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            text = reply_text(entry)
            at = entry_time(entry) if text.strip() else None
            if at is not None:
                found.append(Reply(at, text))
    return sorted(found, key=lambda r: r.at)


def tool_summary(name: str, tool_input: object) -> str:
    """A tool call in one short line: a shell command's first line, else its input as JSON."""
    if isinstance(tool_input, dict) and name == "Bash":
        return short(str(tool_input.get("command", "")).strip().splitlines()[0] if tool_input else "")
    if isinstance(tool_input, dict) and name == ASK_USER_TOOL:
        questions = tool_input.get("questions") or []
        return short(" / ".join(str(q.get("question", "")) for q in questions if isinstance(q, dict)))
    return short(json.dumps(tool_input, sort_keys=True))


@dataclass
class ToolCall:
    at: datetime
    name: str
    summary: str


@dataclass
class TranscriptReader:
    """Turns transcript entries into Events between <since> and <until> (aware datetimes)."""

    since: datetime
    until: datetime
    events: list[Event] = field(default_factory=list)
    calls: dict[str, ToolCall] = field(default_factory=dict)
    queued: dict[str, datetime] = field(default_factory=dict)
    denied: set[str] = field(default_factory=set)  # tool calls a hook refused (their result says so again)
    last_text: tuple[datetime, str] | None = None
    tool_calls: int = 0

    def inside(self, moment: datetime | None) -> bool:
        return moment is not None and self.since <= moment <= self.until

    def emit(self, event: Event) -> None:
        if self.inside(event.at):
            self.events.append(event)

    def feed(self, entry: dict[str, Any]) -> None:
        handler = {
            "assistant": self.on_assistant,
            "user": self.on_user,
            "queue-operation": self.on_queue,
            "attachment": self.on_attachment,
            "system": self.on_system,
        }.get(str(entry.get("type")))
        at = entry_time(entry)
        if handler and at is not None:
            handler(entry, at)

    def on_assistant(self, entry: dict[str, Any], at: datetime) -> None:
        for block in (entry.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and str(block.get("text", "")).strip():
                self.last_text = (at, str(block["text"]))
            elif block.get("type") == "tool_use":
                self.on_tool_use(block, at)

    def on_tool_use(self, block: dict[str, Any], at: datetime) -> None:
        name = str(block.get("name", ""))
        self.calls[str(block.get("id"))] = ToolCall(at, name, tool_summary(name, block.get("input")))
        if self.inside(at):
            self.tool_calls += 1

    def on_user(self, entry: dict[str, Any], at: datetime) -> None:
        content = (entry.get("message") or {}).get("content")
        results = (
            [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
            if isinstance(content, list)
            else []
        )
        for result in results:
            self.on_result(entry, result, at)
        self.on_prompt(entry, at)

    def on_prompt(self, entry: dict[str, Any], at: datetime) -> None:
        prompt = typed_prompt(entry)
        if prompt is None:
            return
        text, origin = prompt
        if origin == "queued":
            # Picked up from the queue when its turn began: not lost after all.
            self.queued = {k: v for k, v in self.queued.items() if prompt_text(k) != text}
        self.emit(prompt_event(at, text, origin))

    def on_result(self, entry: dict[str, Any], result: dict[str, Any], at: datetime) -> None:
        call = self.calls.get(str(result.get("tool_use_id")), ToolCall(at, "?", ""))
        if str(result.get("tool_use_id")) in self.denied:
            return
        text = block_text(result.get("content"))
        waited = (at - call.at).total_seconds()
        decided_by = str((entry.get("permissionDecision") or {}).get("source", ""))
        if text.startswith(USER_REJECTED):
            said = text.split(USER_SAID, 1)[1] if USER_SAID in text else ""
            self.emit(Event(at, "rejected", short(said, TEXT_LIMIT), f"{call.name}: {call.summary}", waited))
        elif call.name == ASK_USER_TOOL:
            self.emit(Event(at, "question", short(text, TEXT_LIMIT), call.summary, waited))
        elif decided_by.startswith("user"):
            self.emit(
                Event(
                    at,
                    "permission",
                    "",
                    f"{call.name}: {call.summary}",
                    waited,
                    failed=bool(result.get("is_error")),
                )
            )
        elif result.get("is_error"):
            self.emit(Event(at, "tool-error", short(text), f"{call.name}: {call.summary}"))
        if call.name == "Bash" and not text.startswith(USER_REJECTED):
            self.emit(Event(call.at, "command", call.summary, "Bash", failed=bool(result.get("is_error"))))

    def on_queue(self, entry: dict[str, Any], at: datetime) -> None:
        operation, content = entry.get("operation"), str(entry.get("content") or "")
        if operation == "enqueue" and not content.startswith(TASK_NOTIFICATION):
            self.queued[content] = at
        elif operation == "remove" and content in self.queued:
            # Delivered into the running turn: it never becomes a prompt entry of its own.
            self.emit(prompt_event(self.queued.pop(content), prompt_text(content), "mid-turn"))
        elif operation == "dequeue":
            self.queued.pop(next(iter(self.queued), ""), None)

    def on_attachment(self, entry: dict[str, Any], at: datetime) -> None:
        attachment = entry.get("attachment") or {}
        if attachment.get("type") == QUEUED_COMMAND:
            self.on_prompt(entry, at)
            return
        if attachment.get("type") != "hook_success" or attachment.get("hookEvent") != "PreToolUse":
            return
        try:
            output = json.loads(str(attachment.get("stdout") or "{}")).get("hookSpecificOutput") or {}
        except (json.JSONDecodeError, AttributeError):
            return
        if output.get("permissionDecision") == "deny":
            call_id = str(attachment.get("toolUseID", ""))
            self.denied.add(call_id)
            name = str(attachment.get("hookName", "")).removeprefix("PreToolUse:")
            call = self.calls.get(call_id)
            tool = f"{name}: {call.summary}" if call else name
            self.emit(Event(at, "hook-deny", short(str(output.get("permissionDecisionReason", ""))), tool))

    def on_system(self, entry: dict[str, Any], at: datetime) -> None:
        subtype = entry.get("subtype")
        if subtype == "turn_duration" and self.last_text:
            reply_at, text = self.last_text
            self.emit(Event(reply_at, "reply", short(text, TEXT_LIMIT)))
            self.last_text = None
        elif subtype == "compact_boundary":
            self.emit(Event(at, "notice", "context compacted"))
        elif entry.get("level") in ("warning", "error"):
            self.emit(Event(at, "notice", short(str(entry.get("content", "")))))

    def finish(self) -> list[Event]:
        for content, at in self.queued.items():
            self.emit(prompt_event(at, prompt_text(content), "undelivered"))
        self.queued.clear()
        return sorted(self.events, key=lambda e: e.at)


@dataclass(frozen=True)
class CallResult:
    """A tool call in a transcript and how it ended: <failed> is the tool result's is_error, None
    when the transcript has no result for it."""

    tool_use_id: str
    at: datetime
    name: str
    tool_input: dict[str, Any]
    failed: bool | None
    error: str = ""


ToolFilter = Callable[[str, dict[str, Any]], bool]


def content_blocks(entry: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    content = (entry.get("message") or {}).get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == kind]


def call_results(transcript: Path, since: datetime, until: datetime, wanted: ToolFilter) -> list[CallResult]:
    """The tool calls <wanted> picks (by name and input) made between <since> and <until> in
    <transcript>, oldest first, each with its result's is_error (a call's result entry may be
    repeated without a timestamp; the first one counts)."""
    calls: list[CallResult] = []
    results: dict[str, tuple[bool, str]] = {}
    for entry in tool_entries(transcript):
        at = entry_time(entry)
        if at is not None and since <= at <= until:
            calls += [call for call in tool_uses(entry, at) if wanted(call.name, call.tool_input)]
        for block in content_blocks(entry, "tool_result"):
            text = short(block_text(block.get("content")))
            results.setdefault(str(block.get("tool_use_id")), (bool(block.get("is_error")), text))
    found = []
    for call in calls:
        failed, text = results.get(call.tool_use_id, (None, ""))
        found.append(replace(call, failed=failed, error=text if failed else ""))
    return sorted(found, key=lambda call: call.at)


def tool_entries(transcript: Path) -> Iterator[dict[str, Any]]:
    """The transcript's entries that may hold a tool call or result."""
    with transcript.open(errors="replace") as fh:
        for line in fh:
            if '"tool_use"' not in line and '"tool_result"' not in line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                yield entry


def tool_uses(entry: dict[str, Any], at: datetime) -> list[CallResult]:
    """The tool calls in an assistant entry, without results yet."""
    return [
        CallResult(
            str(block.get("id")),
            at,
            str(block.get("name", "")),
            block["input"] if isinstance(block.get("input"), dict) else {},
            None,
        )
        for block in content_blocks(entry, "tool_use")
    ]


# The tools a session schedules a prompt of its own with (`/loop` too). When it fires, the UserPromptSubmit
# hook gets it as any prompt, with nothing that says where it came from (2.1.358), and the transcript's entry
# that does (`turnOrigin`) is written at about the same moment, so only the call's own text tells it apart.
SCHEDULING_TOOLS = ("CronCreate", "ScheduleWakeup")


def scheduled_prompts(transcript: Path) -> frozenset[str]:
    """The text of every prompt the session scheduled for itself, trimmed; none when <transcript> cannot be
    read. Only a line that names one of the tools is parsed: a transcript can be hundreds of MB."""
    names = tuple(f'"{name}"' for name in SCHEDULING_TOOLS)
    found: set[str] = set()
    try:
        with transcript.open(errors="replace") as fh:
            for line in fh:
                if '"tool_use"' in line and any(name in line for name in names):
                    found.update(_scheduled_in(line))
    except OSError:
        return frozenset()
    return frozenset(found - {""})


def _scheduled_in(line: str) -> list[str]:
    """The prompts of the scheduling calls in one transcript line (a call may come again, without a time)."""
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return []
    if not isinstance(entry, dict) or not isinstance(entry.get("message"), dict):
        return []
    calls = [block for block in content_blocks(entry, "tool_use") if block.get("name") in SCHEDULING_TOOLS]
    inputs = [call["input"] for call in calls if isinstance(call.get("input"), dict)]
    return [str(given.get("prompt") or "").strip() for given in inputs]


def read_events(transcript: Path, since: datetime, until: datetime) -> tuple[list[Event], int]:
    """The events of <transcript> between <since> and <until>, and how many tool calls it made."""
    reader = TranscriptReader(since, until)
    with transcript.open(errors="replace") as fh:
        for line in fh:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                reader.feed(entry)
    return reader.finish(), reader.tool_calls


# ---- failed requests and the login (read by lib/login.py) -------------------------------------
#
# The text of an error reply ("Login expired · Please run /login") is for people and changes
# between versions; the category comes from the structured fields. Only an entry flagged as an
# error that carries none of them falls back to a loose reading of its text.

AUTH = "auth"
# An individual spend limit or a plan's usage limit: every request fails until it is raised or
# resets ("You've hit your individual spend limit", error rate_limit, apiError usage_limit_reached,
# HTTP 429 on 2.1.30x). Not a short rate limit, so it is its own category.
USAGE_LIMIT = "usage-limit"
# No credit to bill: an API key whose organization has no purchased credit that covers Claude Code
# (a subscription's "Promotional credits" do not) gets "Credit balance too low · Add funds" for every
# prompt (error billing_error, HTTP 400 on 2.1.308), while `claude -p` still works. It stays so until
# credit is added. After USAGE_LIMIT in ERROR_RULES, so a usage limit's apiError still wins.
CREDIT = "credit"
RATE_LIMIT = "rate-limit"
OVERLOADED = "overloaded"
NETWORK = "network"
OTHER = "other"
STRUCTURED = "structured"
PATTERN = "pattern"
SERVER_ERROR = "server_error"
REPLY_MARKER = b'"assistant"'
USER_MARKER = b'"user"'
LOCAL_COMMAND = ("<command-", "<local-command-")  # a slash command Claude Code ran itself, and its output


@dataclass(frozen=True)
class ErrorRule:
    """A category, and the values of `error`, `apiError` and the HTTP status that mean it."""

    category: str
    errors: frozenset[str] = frozenset()
    api_errors: frozenset[str] = frozenset()
    statuses: frozenset[int] = frozenset()

    def matches(self, code: str | None, api_error: str | None, status: int | None) -> bool:
        return code in self.errors or api_error in self.api_errors or status in self.statuses


ERROR_RULES = (
    ErrorRule(
        AUTH,
        frozenset({"authentication_failed", "oauth_org_not_allowed"}),
        frozenset({"org_disabled_credential", "api_key_auth_disabled", "provider_credentials"}),
        frozenset({401}),
    ),
    ErrorRule(USAGE_LIMIT, api_errors=frozenset({"usage_limit_reached"})),
    ErrorRule(CREDIT, frozenset({"billing_error"})),
    ErrorRule(RATE_LIMIT, frozenset({"rate_limit"}), statuses=frozenset({429})),
    ErrorRule(OVERLOADED, frozenset({"overloaded"}), frozenset({"overloaded"}), frozenset({529})),
    ErrorRule(NETWORK, api_errors=frozenset({"no_response"})),
)

# The fallback: a short message that reads like a missing, expired or refused login. Loose on
# purpose (phrases, not one version's wording), so it is used only where no structured field exists.
AUTH_ERROR_TEXT = re.compile(
    r"""
    please\s+(?:run\s+)?/?log\s?in\b
    | \bnot\s+logged\s+in\b
    | \blog(?:\s?in|ged\s+in)\s+(?:has\s+|is\s+)?(?:expired|required|failed|invalid)
    | \b(?:oauth|access|auth|refresh|api)\s+(?:token|key)\s+(?:has\s+(?:been\s+)?|was\s+|is\s+)?
      (?:revoked|expired|invalid)
    | \binvalid\s+(?:api\s+key|credentials|(?:oauth|access|bearer)\s+token)
    | \bauthentication\s+(?:failed|error|required)
    | \b401\b.{0,40}\bunauthori[sz]ed | \bunauthori[sz]ed\b.{0,40}\b401\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
FALLBACK_MAX_CHARS = 300
PANE_LINES = 12
CODE_FENCE = "```"
UI_GLYPHS = re.compile(r"^[\W_]+")


def looks_like_auth_error(text: str) -> bool:
    """Whether <text> reads like a login error: short, no code, and a login-failure phrase."""
    text = " ".join(text.split())
    return (
        0 < len(text) <= FALLBACK_MAX_CHARS and CODE_FENCE not in text and bool(AUTH_ERROR_TEXT.search(text))
    )


def pane_auth_error(pane: str) -> bool:
    """Whether one of the last lines shown in a window reads like a login error (the fallback when
    there is no transcript to read)."""
    lines = [UI_GLYPHS.sub("", line).strip() for line in pane.splitlines()]
    return any(looks_like_auth_error(line) for line in [line for line in lines if line][-PANE_LINES:])


def text_field(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def status_field(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def error_category(code: object, api_error: object, status: object) -> str | None:
    """The category of a failed request from its structured fields, or None if it has none."""
    code, api_error, status = text_field(code), text_field(api_error), status_field(status)
    if code is None and api_error is None and status is None:
        return None
    rule = next((r for r in ERROR_RULES if r.matches(code, api_error, status)), None)
    if rule:
        return rule.category
    # A server error with no HTTP status: the connection dropped, or the Mac slept mid-response.
    return NETWORK if code == SERVER_ERROR and status is None else OTHER


@dataclass(frozen=True)
class ApiError:
    category: str  # auth, usage-limit, credit, rate-limit, overloaded, network or other
    source: str  # structured (from the fields) or pattern (the fallback over the text)
    code: str  # the structured fields, e.g. "authentication_failed/401", for logs; never the text
    at: datetime | None = None  # the latest such reply
    since: datetime | None = None  # the first of the replies in a row with this category


def error_code(*values: object) -> str:
    return "/".join(str(v) for v in values if v not in (None, "")) or "unclassified"


def is_reply(entry: dict[str, Any]) -> bool:
    """An assistant entry of the main conversation (not a subagent's)."""
    return entry.get("type") == "assistant" and not entry.get("isSidechain")


def reply_error(entry: dict[str, Any], status: object = None) -> ApiError | None:
    """The error a reply reports, or None for a normal reply. <status>: the HTTP status, when it
    comes from elsewhere (a headless run's result)."""
    if entry.get("isApiErrorMessage") is not True and text_field(entry.get("error")) is None:
        return None
    code, api_error = entry.get("error"), entry.get("apiError")
    status = entry.get("apiErrorStatus", status)
    category = error_category(code, api_error, status)
    if category:
        return ApiError(category, STRUCTURED, error_code(code, api_error, status))
    text = block_text((entry.get("message") or {}).get("content"))
    return ApiError(AUTH if looks_like_auth_error(text) else OTHER, PATTERN, "unclassified")


def replies_last_first(transcript: Path, sidechain: bool = False) -> Iterator[dict[str, Any]]:
    """The session's replies, newest first; <sidechain>: a subagent's transcript, whose every entry
    is a sidechain one."""
    for line in reversed_lines(transcript):
        if REPLY_MARKER not in line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and (is_reply(entry) or (sidechain and entry.get("type") == "assistant")):
            yield entry


def last_api_error(
    transcript: Path, sidechain: bool = False, after: datetime | None = None
) -> ApiError | None:
    """The error the session's latest reply reports, or None if that reply is a normal one (or there
    is none yet). `since` is the first of the error replies of that category in a row, so it stays
    put while every new prompt fails the same way; any normal reply ends the row. <sidechain>: a
    subagent's transcript. <after>: a moment the row was broken elsewhere (another window's normal
    reply): when its latest error came later, the row starts at its first error after that moment."""
    latest: ApiError | None = None
    for entry in replies_last_first(transcript, sidechain):
        error = reply_error(entry)
        if error is None or (latest is not None and error.category != latest.category):
            break
        at = entry_time(entry)
        if latest is not None and broken(after, latest.at, at):
            break
        latest = replace(error, at=at, since=at) if latest is None else replace(latest, since=at)
    return latest


def begins_turn(entry: Mapping[str, Any]) -> bool:
    """Whether a `user` entry of the main conversation gives Claude something to answer (a prompt, a task
    notification, a tool's result), not a slash command Claude Code ran itself (/login) or its output."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
        return False
    return not block_text((entry.get("message") or {}).get("content")).lstrip().startswith(LOCAL_COMMAND)


def turn_entries(transcript: Path) -> Iterator[dict[str, Any]]:
    """<transcript>'s replies and what began a turn (begins_turn), the last first."""
    for line in reversed_lines(transcript):
        if REPLY_MARKER not in line and USER_MARKER not in line:
            continue
        try:
            found = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(found, dict) and (is_reply(found) or begins_turn(found)):
            yield found


def failed_turn(entry: Mapping[str, Any]) -> FailedTurn | None:
    """The last turn of the running session in <entry>, when its last reply reports an API error and nothing
    began a turn after it. A turn that begins later but is stopped before any reply counts as a new one."""
    transcript = transcript_of(dict(entry))
    last = next(turn_entries(transcript), None) if transcript else None
    if last is None or not is_reply(last) or reply_error(last) is None:
        return None
    at = entry_time(last)
    text = redact(block_text((last.get("message") or {}).get("content")))
    return FailedTurn(at, text) if at else None


def broken(after: datetime | None, last: datetime | None, at: datetime | None) -> bool:
    """Whether a row whose latest error came at <last> was broken at <after>, before its error at <at>."""
    return after is not None and last is not None and last > after and (at is None or at <= after)


CONTEXT_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
CONTEXT_SCAN_REPLIES = 5000  # how far back a context run is followed


@dataclass(frozen=True)
class ContextRun:
    """A conversation that has re-read at least a threshold of tokens a call: how much its latest
    reply re-read, and when the run of replies over the threshold began (as far back as read)."""

    tokens: int
    since: datetime


def reply_context(entry: dict[str, Any]) -> int:
    """What a reply's call re-read: its input, cache reads and cache writes."""
    usage = (entry.get("message") or {}).get("usage") or {}
    return sum(int(usage.get(key) or 0) for key in CONTEXT_FIELDS)


def context_run(transcript: Path, threshold: int) -> ContextRun | None:
    """The run of the session's latest replies that each re-read <threshold> tokens or more, if its
    latest reply did; a smaller reply (after /compact, say) ends the run."""
    latest: int | None = None
    since: datetime | None = None
    for scanned, entry in enumerate(replies_last_first(transcript)):
        tokens = reply_context(entry)
        if not tokens:  # an error reply or a notice: no call
            continue
        if tokens < threshold or scanned >= CONTEXT_SCAN_REPLIES:
            break
        latest = tokens if latest is None else latest
        since = entry_time(entry) or since
    return ContextRun(latest, since) if latest is not None and since is not None else None


def last_reply_at(transcript: Path) -> datetime | None:
    """When the session last replied (normally or with an error)."""
    return next((entry_time(entry) for entry in replies_last_first(transcript)), None)


SYNTHETIC_MODEL = "<synthetic>"  # Claude Code's own notices and error replies: no request made them


def answered(entry: dict[str, Any]) -> bool:
    """A reply the API gave: no error, and none of Claude Code's own <synthetic> notices."""
    return reply_error(entry) is None and (entry.get("message") or {}).get("model") != SYNTHETIC_MODEL


def last_answer_at(transcript: Path) -> datetime | None:
    """When the API last answered the session (answered): the login worked then, and credit covered it."""
    return next((entry_time(entry) for entry in replies_last_first(transcript) if answered(entry)), None)


@dataclass(frozen=True)
class AuthStatus:
    logged_in: bool | None  # None: no answer that could be read
    method: str = ""
    plan: str = ""  # subscriptionType: pro, max, team, enterprise; empty for an API key


AUTH_STATUS_TIMEOUT_SECONDS = 30

# NO_TERMINAL: a command of Claude Code's that bosun runs for an answer gets no terminal as its input.
# Claude Code runs on Bun, which cannot watch /dev/tty on macOS (kqueue: EINVAL) and dies before it
# answers; get.sh starts `bosun init` with its input on /dev/tty, so `auth status` read as logged out.


def parse_auth_status(text: str) -> AuthStatus:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return AuthStatus(None)
    if not isinstance(data, dict) or not isinstance(data.get("loggedIn"), bool):
        return AuthStatus(None)
    return AuthStatus(
        data["loggedIn"], str(data.get("authMethod") or ""), str(data.get("subscriptionType") or "")
    )


def auth_status(claude_bin: str) -> AuthStatus:
    """`claude auth status --json`. Free and quick, but it only sees whether credentials are
    stored: it exits 1 with loggedIn false once they are gone, and still says loggedIn true for a
    token the server has revoked."""
    try:
        result = subprocess.run(
            [claude_bin, "auth", "status", "--json"],
            stdin=subprocess.DEVNULL,  # never the terminal: see NO_TERMINAL
            capture_output=True,
            text=True,
            timeout=AUTH_STATUS_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return AuthStatus(None)
    return parse_auth_status(result.stdout)


# The login check request: the smallest real request a headless Claude makes (a small model, no
# tools, settings files, MCP servers, plugins of mine or transcript), about $0.002. It runs in an empty
# folder.
PROBE_MODEL = "haiku"
PROBE_BUDGET_USD = "0.05"
PROBE_TIMEOUT_SECONDS = 120
PROBE_PROMPT = "Reply with the single word OK."
PROBE_OK = "ok"
PROBE_UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProbeResult:
    outcome: str  # ok, unknown (no structured answer: e.g. it could not start), or an error category
    source: str = STRUCTURED
    code: str = ""
    cost_usd: float = 0.0


def credential_setting() -> dict[str, str]:
    """The one setting of mine a headless call that loads no settings files (`--setting-sources ""`, so
    no allow rules or hooks of mine) still needs: the `apiKeyHelper` in ~/.claude/settings.json, when
    Claude Code signs in with an API key that way, as a settings object for its one `--settings`, beside
    the plugins it switches off (the Slack watcher's call and the login check); a helper is a command line,
    never the key itself, so nothing secret is in the arguments. Without one, {}: a login, or
    ANTHROPIC_API_KEY, which the call gets from its environment."""
    helper = (read_object(SETTINGS_FILE) or {}).get("apiKeyHelper")
    if not isinstance(helper, str) or not helper.strip():
        return {}
    return {"apiKeyHelper": helper}


def probe_command(claude_bin: str, settings: Mapping[str, Any]) -> list[str]:
    """The login check request, with <settings> as its one `--settings` (none when empty)."""
    return [
        claude_bin,
        "-p",
        "--model",
        PROBE_MODEL,
        "--max-budget-usd",
        PROBE_BUDGET_USD,
        "--no-session-persistence",
        "--system-prompt",
        PROBE_PROMPT,
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--setting-sources",
        "",
        *(["--settings", json.dumps(settings)] if settings else []),
        "--output-format",
        "stream-json",
        "--verbose",
        "ping",
    ]


def read_stream(lines: Iterable[str]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """The assistant messages and the (last) result of a headless run's stream-json output."""
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    results = [e for e in entries if e.get("type") == "result"]
    return [e for e in entries if e.get("type") == "assistant"], (results[-1] if results else None)


def parse_probe(lines: Iterable[str]) -> ProbeResult:
    """A headless run's stream-json output: its error reply, else its result. Output without either
    (it failed before any request, for example while loading settings) is unknown: such failures can
    mention logging in for reasons that have nothing to do with the login."""
    replies, result = read_stream(lines)
    if result is None:
        return ProbeResult(PROBE_UNKNOWN, code="no result")
    cost = float(result.get("total_cost_usd") or 0)
    status = result.get("api_error_status")
    error = next((e for e in (reply_error(r, status) for r in reversed(replies)) if e), None)
    if error is None and result.get("is_error"):
        error = result_error(result, status)
    if error:
        return ProbeResult(error.category, error.source, error.code, cost)
    return ProbeResult(PROBE_OK, cost_usd=cost)


def result_error(result: dict[str, Any], status: object) -> ApiError:
    """A failed headless run without an error reply: its HTTP status, else its result text."""
    category = error_category(None, None, status)
    if category:
        return ApiError(category, STRUCTURED, error_code(status))
    text = str(result.get("result") or "")
    return ApiError(AUTH if looks_like_auth_error(text) else OTHER, PATTERN, "unclassified")


def probe(claude_bin: str, settings_for: Callable[[Path], Mapping[str, Any]]) -> ProbeResult:
    """Make the login check request (it costs a fraction of a cent; see PROBE_*) in an empty folder, with
    the API key helper it signs in with (credential_setting) and what <settings_for> gives for that folder:
    lib/login.py's probe passes none of my plugins, which this module, below lib/plugins_claude.py, cannot
    work out. What <settings_for> raises is the caller's."""
    with tempfile.TemporaryDirectory(prefix="bosun-login-") as scratch:
        command = probe_command(claude_bin, {**credential_setting(), **settings_for(Path(scratch))})
        try:
            result = subprocess.run(
                command,
                cwd=scratch,
                stdin=subprocess.DEVNULL,  # never the terminal: see NO_TERMINAL
                capture_output=True,
                text=True,
                timeout=PROBE_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ProbeResult(PROBE_UNKNOWN, code=type(exc).__name__)
    return parse_probe(result.stdout.splitlines())


# ---- memory ------------------------------------------------------------------------------------

MEMORY_INDEX = "MEMORY.md"


def memory_dir(workdir: str) -> Path:
    return project_dir(workdir) / "memory"


def add_memory_note(workdir: str, slug: str, description: str, body: str) -> Path:
    """Write a memory note for Claude Code sessions in <workdir> and list it in MEMORY.md. Returns
    the note's path. An existing note of that name is left alone (the caller picks a new name)."""
    directory = memory_dir(workdir)
    directory.mkdir(parents=True, exist_ok=True)
    note = directory / f"{slug}.md"
    if note.exists():
        raise FileExistsError(note)
    front = json.dumps(description)
    note.write_text(
        f"---\nname: {slug}\ndescription: {front}\nmetadata:\n  node_type: memory\n  type: feedback\n---\n\n"
        f"{body.strip()}\n"
    )
    index = directory / MEMORY_INDEX
    existing = index.read_text() if index.exists() else "# Memory Index\n"
    index.write_text(existing.rstrip("\n") + f"\n- [{description}]({note.name})\n")
    return note


def remove_memory_note(note: Path) -> None:
    """Delete a note add_memory_note wrote, and its line in MEMORY.md. The other lines stay as they are. The
    line first: a note whose line could not be taken out is still there to try again."""
    index = note.parent / MEMORY_INDEX
    if index.exists():
        lines = index.read_text().splitlines(keepends=True)
        index.write_text("".join(line for line in lines if f"]({note.name})" not in line))
    note.unlink(missing_ok=True)


# ---- command line ------------------------------------------------------------------------------


def cmd_resolve(args: list[str]) -> int:
    session_id = resolve(args[0], args[1])
    if session_id is None:
        print(f"no conversation bosun recorded as {args[1]!r} in {args[0]}", file=sys.stderr)
    return emit(session_id)


def cmd_remember(args: list[str]) -> int:
    remember(args[0], args[1], args[2], args[3])
    return 0


def cmd_list(args: list[str]) -> int:
    for _, session_id, title in named_sessions(args[0]):
        print(f"{session_id}  {title}")
    return 0


def registered(pids: Iterable[str]) -> str | None:
    """The first of <pids> that is a Claude with a session: a live record, not one a Claude that crashed left
    behind for a pid another process has since (as live_records)."""
    return next((pid for pid in pids if (entry := record(pid)) is not None and alive(entry)), None)


def cmd_registered(args: list[str]) -> int:
    return emit(registered(args))


def describe(pid: str) -> dict[str, Any] | None:
    """What `bosun sessions` shows of a running Claude: its record's fields (statusUpdatedAt: when
    its status last changed, epoch milliseconds; waitingFor: what a waiting one waits at, see
    agent_files.OWN_DIALOG) and transcript."""
    entry = record(pid)
    if entry is None:
        return None
    keys = ("pid", "sessionId", "name", "status", "statusUpdatedAt", "waitingFor", "version", "cwd")
    described = {key: entry.get(key) for key in keys}
    path = transcript_of(entry)
    described["transcript"] = str(path) if path else None
    return described


def transcript_of(entry: dict[str, Any]) -> Path | None:
    """The transcript of a running Claude, from its record (cwd and sessionId), if it exists."""
    cwd, session_id = entry.get("cwd"), entry.get("sessionId")
    path = transcript_path(cwd, session_id) if isinstance(cwd, str) and isinstance(session_id, str) else None
    return path if path and path.is_file() else None


CONTEXT_TAIL_BYTES = 4 * 1024 * 1024  # the latest usage is near the end; transcripts grow to GBs


def context_tokens(transcript: Path) -> int | None:
    """The size of a conversation as its latest assistant turn read it: input plus cache reads
    and writes (a synthetic error reply carries no usage and is skipped)."""
    try:
        with transcript.open("rb") as handle:
            handle.seek(max(0, transcript.stat().st_size - CONTEXT_TAIL_BYTES))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        usage = message_usage(line)
        if usage:
            keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            return sum(int(usage.get(key) or 0) for key in keys)
    return None


def message_usage(line: str) -> dict[str, Any] | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    message = entry.get("message") if isinstance(entry, dict) and entry.get("type") == "assistant" else None
    usage = message.get("usage") if isinstance(message, dict) else None
    return usage if isinstance(usage, dict) and any(usage.values()) else None


def launch_settings(pid: str) -> LaunchSettings:
    """The model and effort a running Claude was launched with, read from its command line, where bosun
    passes them before the orchestrator's long system prompt; and whether bosun launched it, which only
    bosun's --remote-control says. A Claude you started yourself in the window keeps its settings."""
    command = command_line(pid)
    model = MODEL_FLAG.search(command)
    effort = EFFORT_SETTING.search(command)
    return LaunchSettings(
        model.group(1) if model else None,
        effort.group(1) if effort else None,
        BOSUN_LAUNCHED.search(command) is not None,
    )


def conversation_size(pid: str) -> int | None:
    """How large the conversation in the running Claude <pid> was at its last reply."""
    entry = record(pid)
    path = transcript_of(entry) if entry else None
    return context_tokens(path) if path else None


def ready() -> bool:
    """Whether Claude Code is installed and logged in."""
    return auth_status(os.environ.get(BIN_KEY) or "claude").logged_in is True


def cmd_context(args: list[str]) -> int:
    return emit(conversation_size(args[0]))


def cmd_describe(args: list[str]) -> int:
    described = describe(args[0])
    return emit(json.dumps(described) if described else None)


def cmd_logged_in(_args: list[str]) -> int:
    return 0 if ready() else NOT_FOUND


def cmd_set_trust(args: list[str]) -> int:
    if args[1] not in ("true", "false"):
        print(__doc__.strip(), file=sys.stderr)
        return USAGE
    set_trust(args[0], args[1] == "true")
    return 0


def cmd_prompts(args: list[str]) -> int:
    """The prompts typed into a transcript (also while it was busy), as JSON lines."""
    since = datetime.fromisoformat(args[1]) if len(args) > 1 else None
    for prompt in user_prompts(Path(args[0]), since):
        print(json.dumps({"at": prompt.at.isoformat(), "origin": prompt.origin, "text": prompt.text}))
    return 0


def cmd_api_error(args: list[str]) -> int:
    """The error the latest reply in a transcript reports, as JSON; exit 3 for a normal reply."""
    error = last_api_error(Path(args[0]))
    if error is None:
        return NOT_FOUND
    times = {"at": error.at, "since": error.since}
    stamps = {key: moment.isoformat() if moment else None for key, moment in times.items()}
    print(json.dumps({"category": error.category, "source": error.source, "code": error.code, **stamps}))
    return 0


# subcommand -> (number of arguments, or None for any; handler)
COMMANDS: dict[str, Command] = {
    "resolve": (2, cmd_resolve),
    "remember": (4, cmd_remember),
    "follow": (4, cmd_follow),
    "new-id": (0, lambda _args: emit(str(uuid.uuid4()))),
    "list": (1, cmd_list),
    "live": (1, lambda args: emit(live_pid(args[0]))),
    "registered": (None, cmd_registered),
    "field": (2, lambda args: emit((record(args[0]) or {}).get(args[1]))),
    "describe": (1, cmd_describe),
    "trusted": (1, lambda args: 0 if trusted(args[0]) else NOT_FOUND),
    "onboarded": (0, lambda _args: 0 if onboarded() else NOT_FOUND),
    "bypass-accepted": (0, lambda _args: 0 if bypass_accepted() else NOT_FOUND),
    "chrome-onboarded": (0, lambda _args: 0 if chrome_onboarded() else NOT_FOUND),
    "logged-in": (0, cmd_logged_in),
    "set-trust": (2, cmd_set_trust),
    "prompts": (None, cmd_prompts),
    "api-error": (1, cmd_api_error),
    "context": (1, cmd_context),
}


def main(argv: list[str]) -> int:
    return run_command(__doc__, COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
