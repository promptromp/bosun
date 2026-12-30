#!/usr/bin/env python3
"""Everything bosun reads or writes in Google's Antigravity CLI (`agy`)'s own files and on its screen, as
lib/claude_state.py and lib/codex_state.py do for the other agents. Design: docs/design/harnesses.md.

Usage: agy_state.py logged-in                      exit 0 if agy has a login and its onboarding is done,
                                                   or runs on a Gemini API key
       agy_state.py api-key                        exit 0 if agy runs on a Gemini API key (no Remote Control)
       agy_state.py resolve <workdir> <name>       print the conversation bosun knows by <name> there
       agy_state.py live <conversation-id>         print the pid of a running agy holding it
       agy_state.py launched <name> <version> [<pane> <socket> <folder> [<conversation> [<log file>]]]
                                                   record that window <name> starts on agy <version>,
                                                   in tmux pane <pane> of the server at <socket>,
                                                   in <folder>, resuming <conversation> if one is given,
                                                   with <log file> as its --log-file
       agy_state.py hold-release (<name> | --pane <pane>)
                                                   release the command the window's hook holds for the
                                                   phone: agy's own dialog asks (lib/agy_hold.py)

Exit status 3: not found.

A running agy writes no record of itself, so `record` builds one in the shape of Claude Code's
~/.claude/sessions/<pid>.json, and everything that goes by a window's status works for all agents. What it
goes by, seen in agy 1.5.5 (the Mac VM run, `tests/fixtures/agy/screens/`) and not a public API; what 1.5.13
showed with no login (2026-11-20, `tests/fixtures/agy/no-login-1.5.13.txt`) is marked so:
  - bosun never reads another process's environment: macOS 27.2 keeps it from `ps eww`, even for a user's own
    processes. What it relies on is a process's command line and its own status file. `bosun launch` starts
    agy with `--log-file <logs>/agy-<conversation name>.log` among the flags before the first prompt, so a
    process whose command line has that is bosun's window <name>, whatever its folder. Another bosun (its
    own state folder: a test's, say) can have a window of that name, so the launch writes the log file's path
    into the status file too, and only a process with that very path is the window (`marker`). It also writes
    the window's tmux pane and server socket into the status file, which is where the screen is looked for,
    and its folder, which names its conversation when agy's SessionStart hook says none.
  - agy has no status of its own to read. bosun's plugin hooks write a status file per window,
    <state>/agy/<name>.json: busy before each model call, idle or shell at the end of a turn, with the
    conversationId (the launch writes the version it started on, and its pane and socket). Esc cancels a
    turn and fires no hook, so while the file says busy the window's screen says what it is doing
    (`screen_status`).
  - agy keeps each conversation as <home>/conversations/<id>.db, and resumes one only by its id, so bosun
    keeps its own table of names, filled in by the hooks, and by `bosun adopt` for one bosun did not start.
  - 1.5.30, read on a Mac on 2026-12-14 without starting agy: <cli>/conversation_summaries.db (SQLite, WAL)
    indexes every conversation (schema: tests/fixtures/agy/conversation-summaries-1.5.30.sql). A person's
    has no parent_conversation_id, nesting_depth 0 and no agent_name; agy's subagents (self, research,
    browser, teamwork...) each have a conversation of their own there, with their parent, depth (seen up to
    4) and agent. workspace_uris is a JSON list of file:// URIs, the first the folder agy ran in. bosun adopt
    reads it read-only (`find_conversation`). presence/<id>.lock is there for every person's conversation,
    open or not (empty; a held lock is unseen: no agy ran), beside annotations/<id>.pbtxt (its title),
    brain/<id>/ and worktrees/<id>/. brain/<id>/ holds scratch/ for every conversation (520 of 520 on the
    owner's Mac, 1.5.30), where the model keeps files of its own (a git bundle, say; `scratch_folders`),
    beside .system_generated/ (the transcript). cache/conversation_metadata.json is a stale copy of the index.
    `agy conversations clean` deletes conversations with their subagents and `compact` rewrites them,
    keeping backups (1.5.19, 1.5.20), skipping those held open; a window's conversation can therefore go.
  - From the changelog (1.5.13 to 1.5.30, not yet seen in a run): hooks fire in a subagent's session too,
    with its own conversationId and rootConversationId, the conversation it serves (1.5.22), so the hooks
    go by `root_of` and a subagent's event writes nothing; a PreToolUse answer with no decision, and a hook
    that fails, now leave the tool to agy's own checks instead of refusing it (1.5.25, 1.5.30), which bosun's
    hook never relied on: it approves or says nothing; `agy login --status` exits 0 when signed in (1.5.28);
    an interactive or -p launch no longer resumes unrelated conversations in the background (1.5.24).
  - Its login is a Keychain item with service `gemini` (looked for without reading the secret) and an
    onboarding that is done when cache/onboarding.json says `"onboardingComplete": true`. Either of
    SSH_CLIENT and SSH_CONNECTION makes agy keep its sign-in in a file instead ("Using file-based token
    storage because SSH session detected" in its log); SSH_AUTH_SOCK alone does not (1.5.13). A login does
    not carry over to another HOME: agy there asks for a browser sign-in.
  - A launch gives agy its folder for the session, so bosun never writes agy's trust.
  - bosun's plugin (`agents/agy-plugin/`: plugin.json and hooks.json at its root, one named hook with the
    events SessionStart, PreInvocation, Stop and, grouped under a matcher, PreToolUse) is installed with `agy
    plugin install <dir>`, which copies it to <home>/config/plugins/bosun/ and asks nothing, and taken back
    with `agy plugin uninstall bosun`, which leaves import_manifest.json (its imports null) behind, and an
    empty <cli>/plugin_data/bosun/ (1.5.5) or, with no session run, an empty config/plugins/ (1.5.13). `agy
    plugin list --json` lists only the installed plugins: not one in a workspace's .agents/plugins/, whose
    hooks agy runs all the same (a 1.5.13 session, with PLUGIN_ROOT set and no PLUGIN_DATA; a launch therefore
    refuses such a folder, lib/agy_workspace.py), nor its built-in ones. Its hooks run in every agy session of
    the machine, so each prints nothing and exits 0 without BOSUN_HOOK_CMD; a handler is a shell command, run
    with agy's environment. The payloads have conversationId, cwd, workspacePaths, lastUserInput and, for
    PreToolUse, toolCall. SessionStart fires at a new conversation's first prompt and never on a resume,
    PreInvocation before each model call, Stop at the end of a turn with fullyIdle false while a background
    command runs. A PreToolUse answer approves the tool (and lifts the sandbox) only as exactly
    {"decision":"auto_approve","overwrite":{"BypassSandbox":true}}: {}, a blank decision and any exit but 0
    refused the tool (1.5.5; 1.5.30's changelog says they now leave it to agy's own checks). PreInvocation's
    {"injectSteps":[{"errorMessage":{"userMessage":...}}],
    "terminationBehavior":"terminate"} ends the turn before its model call. In 1.5.13 (a session, the payloads
    in tests/fixtures/agy/hooks/*-1.5.13.json) every payload also has transcriptPath, artifactDirectoryPath,
    modelName and hookEventName, Stop's terminationReason, executionNum and continuationActive,
    PreInvocation's invocationNum and initialNumSteps, and a run_command's args are CommandLine,
    WaitMsBeforeAsync and toolSummary (no folder). A hook runs in its plugin's folder; one past its timeout
    (seconds) is killed: in 1.5.13 its tool failed ("signal: killed"), as a refusal; in 1.5.32 agy shows its
    own dialog instead, and Esc while a hook waits ends the hook too. An auto_approve is final: agy's
    reviewer, which asked for a push to main in 1.5.5, asks nothing once a hook approved (its docs list allow,
    deny, ask and force_ask, not auto_approve, which still works). `--conversation` with an id agy does not
    have logs "not found, ignoring --conversation flag" and starts a new conversation, whose SessionStart
    fires.
What passes the sandbox: in a bosun window the PreToolUse hook lifts agy's sandbox (network, writes anywhere)
for a run_command only when the line reads the same to every shell, runs in the payload's workspace with no
folder of its own in its args, and is one simple command alone (no `&&`, `||`, `;` or any other operator),
`git`, `gh` or `bosun` in one of the exact shapes of the allowlist (GIT, GH, BOSUN); its line continuations
outside quotes are taken out first and only a backslash before a dollar, a double quote or another backslash
is taken inside double quotes, as agy writes a report, and bosun may be named by the full path of its own
command (`program_named`). A command that only reads or writes under the folder (lib/agy_safe.py) is approved
with BypassSandbox false, keeping agy's sandbox where it has one (on a Gemini API key agy runs in Default
mode, with no sandbox once a command is approved, and asks before every other command). Everything else gets
no answer, and agy handles it as it would without bosun. Each program must also resolve, on the hook's PATH,
to a full path outside the workspaces. Since agy 1.5.13 takes the approval as final (its reviewer asks nothing
after it), the allowlist holds only what the task files let a repo session do, and fails closed: a push only
as `git push [-u] <remote> <branch>` of the branch checked out, a branch of the window's own (not on the
remote yet, or there by this clone's push with nobody's since, read live with ls-remote), with no other ref of
its name in another case, never main, master or the remote's default branch, never one whose commits touch
.github or a symlink, and no config by which the push could reach another repository (`push_shape`); a fetch
or pull only of branches by name (`fetch_shape`); git's local and read-only subcommands, `branch` only to make
or list one; a draft PR from such a branch already pushed, a review that approves or comments, and reads from
gh, with `gh api` only as GET (GH); bosun's ledger and reads, never `send` or `delegate`. In the sandbox
(1.5.13) each run_command gets a shell of its own, a worktree's `.git` file cannot be written, the network
answers through a proxy (403 for what it refuses), and git's environment pins reach an approved command (`git
rev-parse --git-path hooks` printed /dev/null, a planted pre-commit hook did not run).
The screen:
  - The input box is the line starting with `>` between two lines of `─` (the rules, drawn grey,
    `ESC[90m`), and the lines under it down to the second rule. The empty box is the mark alone
    (`ESC[94m>ESC[39m`). Earlier messages in the history are drawn with the same mark under a rule too,
    so the last such line is the box, if a second rule closes it with the footer right under it. A dialog
    has a rule above its choices with a blank line under it, and the trust screen none: no box.
  - Under the box a footer line says what agy is doing: it starts with `? for shortcuts` when it is idle and
    `esc to cancel` when a turn runs (already when PreInvocation runs). 1.5.13 draws the idle hint, and a
    placeholder in the empty box of a session that has had no prompt yet ("Auto mode: edits & safe commands
    auto-approved (shift+tab to cycle)"), in a 256-colour grey (246): the placeholder is no typed text, and
    the footer is read with its escapes taken off. 1.6.1 draws in true colour, and in the Solarized dark
    scheme its faint (the placeholder, the hint, the model part) is 131;148;150, no grey: the box holds only
    the placeholder when all its text is in the colour that ends the footer (`is_placeholder`). 1.6.1 showed
    it with a conversation's history above, under a banner over the box's rule ("Introducing ... esc to
    dismiss"), which the box's reading passes by. The mode starts the model part (`auto · ...`). Text in the
    box blanks the hint. A background task adds `task(s)` and `/tasks` to the idle footer (`· 1 task(s) ·
    /tasks`), and a message queued with a turn running changes it to `Press up to edit queued messages`. The
    model name, drawn faint, ends the line.
  - A dialog (running a command, say) shows "Run this command?", numbered choices with the mark on the
    selected one and `↑/↓ Navigate · ...`. Enter answers it. Its footer also says `esc to cancel`, so a
    dialog is looked for before the footer is read. The trust screen ("Do you trust the contents of this
    project?") and the sign-in screen ("You are currently not signed in") have the same `↑/↓ Navigate` line.
  - Pressing Esc in a turn leaves "Interrupted" and the idle footer, and fires no hook (1.5.13 too), so the
    screen is how a window that still reads busy is told from one that was cancelled (`screen_status`).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_asks
import agy_hold
import agy_safe
import agy_said
import prompt_bridge
import relaxed
import run_locked
import window_permissions
from agent_files import (
    NOT_FOUND,
    PHONE_HOOK,
    USAGE,
    AgentHooks,
    AgentSetup,
    Command,
    Conversation,
    FailedTurn,
    Found,
    LaunchSettings,
    Profile,
    Recorded,
    Screen,
    SetupError,
    Whose,
    emit,
    holders_of,
    names_recording,
    never_rejects,
    plain_id,
    read_object,
    recorded_in,
    run_command,
    showable,
    write_atomically,
)
from screen_text import NBSP, OTHER_ESCAPES, SGR, foreground_runs, is_rule, visible


HARNESS = "agy"
HOME = Path.home()
AGY_HOME = HOME / ".gemini"
AGY_CONFIG = AGY_HOME / "config"
CLI_HOME = AGY_HOME / "antigravity-cli"
BIN_KEY = "BOSUN_AGY_BIN"  # the setting that names its command
NAMES_FILE = "agy-sessions.json"  # in bosun's state dir
NAMES_LOCK = "agy-sessions.lock"  # beside it: held while one writer reads and replaces it
LOCK_WAIT_SECONDS = 10.0  # how long bosun adopt's claim or --forget's unclaim waits for it
HOOK_LOCK_WAIT_SECONDS = 2.0  # how long a SessionStart hook waits, before it writes without it
SUMMARIES_DB = "conversation_summaries.db"  # in CLI_HOME: agy's index of its conversations
SUMMARY_QUERY = (  # what bosun adopt reads of a conversation's row
    "select workspace_uris, parent_conversation_id, nesting_depth, agent_name, title, last_modified_time"
    " from conversation_summaries where conversation_id = ?"
)
SQLITE_TIMEOUT_SECONDS = 2.0  # waiting for agy's own writer of the index
ROOT_DEPTH = 8  # how many parents up agy's index is followed to a subagent's root (seen: 4)
PRESENCE_DIR = "presence"  # in CLI_HOME: <id>.lock, held by every agy that has the conversation open
STATUS_DIR = "agy"  # in bosun's state dir: a status file per window
KEYCHAIN_SERVICE = "gemini"  # the Keychain item agy's login is
# With modelProvider "gemini" in agy's settings, the key in this variable: the Gemini API, no sign-in.
API_KEY_VAR = "GEMINI_API_KEY"  # pragma: allowlist secret (a variable's name)
API_KEY_PROVIDER = "gemini"  # pragma: allowlist secret (a provider's name)
IDLE, BUSY, SHELL, WAITING = "idle", "busy", "shell", "waiting"
# What a launch forgets of the last run (and writes again: the pane and the socket, if it has them).
RUN_FIELDS = (
    "status",
    "statusUpdatedAt",
    "askedAt",
    "askedCommand",
    "conversationId",
    "pane",
    "socket",
    "folder",
    "log",
)
LAUNCH_ARGS = ("pane", "socket", "folder", "conversation", "log")  # what `launched` is told, in this order
# The log file's flag, a word of its own with its value one word after it, in agy's command line at launch.
LOG_FILE = re.compile(r"(?<!\S)--log-file[= ](\S+)")
LOG_NAME = re.compile(r"agy-(.+)\.log")  # the log file's name: the conversation name in it
FIRST_PROMPT = re.compile(r"(?<!\S)--prompt-interactive(?:=|\s)")  # where the launch's own flags end
# bosun's flags come before the first prompt, which is on the command line too and can say anything (text from
# Slack, say), so a flag read for the launch settings is the first of its kind.
MODEL_FLAG = re.compile(r"(?<!\S)--model(?:=|\s+)(\S+)")
EFFORT_FLAG = re.compile(r"(?<!\S)--effort(?:=|\s+)(\S+)")
# ps escapes what is not ASCII without a UTF-8 locale, which launchd's jobs have not; every Mac has this one.
PS_LOCALE = "en_US.UTF-8"
PS_TIMEOUT_SECONDS = 10
CAPTURE_TIMEOUT_SECONDS = 5


AGY_MARK = ">"  # the input line's prompt mark
AGY_QUESTIONS = (
    "↑/↓ Navigate",  # a dialog, and the trust and sign-in screens
    "Do you trust the contents of this project?",
    "You are currently not signed in",
)
IDLE_HINT = "? for shortcuts"  # the footer's start when nothing runs
TASK_HINT = "task(s)"  # in the idle footer while a background task runs
BUSY_HINT = "esc to cancel"  # the footer's start while a turn runs, also at a dialog
BOX_INDENT = "  "  # what the lines of a box under its first line are indented by


# ---- the screen --------------------------------------------------------------------------------


def agy_box(lines: list[str]) -> tuple[list[str], str] | None:
    """The lines of agy's box, from the last line with the mark under a rule down to the next rule, which has
    a footer or a task line right under it, and that line. None if there is none: a dialog's choices also have
    the mark, and a rule above them, but its rule has a blank line under it (the trust screen has no rule at
    all)."""
    for start in range(len(lines) - 1, 0, -1):
        if SGR.sub("", lines[start]).lstrip().startswith(AGY_MARK) and is_rule(lines[start - 1]):
            end = next((i for i in range(start + 1, len(lines)) if is_rule(lines[i])), None)
            if end is None or end + 1 >= len(lines) or not lines[end + 1].strip():
                return None
            return lines[start:end], lines[end + 1]
    return None


def is_placeholder(box: list[str], footer: str) -> bool:
    """Whether all the box holds is agy's placeholder: its text drawn in the colour that ends the footer (the
    model part, faint in every colour scheme seen), which is not the terminal's default, with the footer's
    hint shown (text in the box blanks it). 1.6.1 draws in true colour, where Solarized's faint grey is no
    grey (131;148;150), so visible() keeps it."""
    if not plain_text(footer).lstrip().startswith((IDLE_HINT, BUSY_HINT)):
        return False
    tail = foreground_runs(footer)
    faint = tail[-1][0] if tail else ()
    runs = [run for line in box for run in foreground_runs(line.replace(AGY_MARK, " ", 1))]
    return bool(faint) and bool(runs) and all(colour == faint for colour, _ in runs)


def agy_typed_text(lines: list[str]) -> str | None:
    """The text in agy's box, if this screen has one."""
    found = agy_box(lines)
    if found is None:
        return None
    box, footer = found
    if is_placeholder(box, footer):
        return ""
    first, *rest = (visible(line).replace(NBSP, " ") for line in box)
    first = first.lstrip().removeprefix(AGY_MARK).removeprefix(" ")
    return "\n".join([first, *(text.removeprefix(BOX_INDENT) for text in rest)]).strip()


def plain_text(line: str) -> str:
    """<line> without its escape sequences, faint runs kept."""
    return OTHER_ESCAPES.sub("", SGR.sub("", line))


def agy_question(capture: str) -> bool:
    """Whether agy is asking something on this screen (a dialog, the trust or the sign-in screen). A capture
    with escape sequences is read as the text it draws: they split `↑/↓ Navigate`, whose key is bold and
    its words grey."""
    text = OTHER_ESCAPES.sub("", SGR.sub("", capture))
    return any(question in text for question in AGY_QUESTIONS)


def screen_status(capture: str) -> str | None:
    """What the screen says agy is doing: "waiting" at a dialog, "shell" and "idle" when the hint is over
    an empty box (with and without a background task), None for anything else (a turn, text typed, a
    queued message, no box)."""
    if agy_question(capture):
        return "waiting"
    lines = capture.splitlines()
    if agy_typed_text(lines) != "":
        return None
    # The footer is agy's own hint, never typed text, and 1.5.13 draws it grey (256-colour 246), which
    # visible() drops as a placeholder: so it is read with every escape taken off.
    footer = next((plain_text(line).strip() for line in reversed(lines) if plain_text(line).strip()), "")
    if not footer.startswith(IDLE_HINT):
        return None
    return "shell" if TASK_HINT in footer else "idle"


SCREEN = Screen(agy_typed_text, agy_question, never_rejects, permission=agy_asks.permission_asks)


# ---- the status files ---------------------------------------------------------------------------


def state_dir() -> Path:
    return Path(os.environ.get("BOSUN_STATE_DIR") or HOME / ".local" / "state" / "bosun")


def status_path(name: str) -> Path:
    return state_dir() / STATUS_DIR / f"{name}.json"


def read_status(name: str) -> dict[str, Any]:
    """What the hooks and the launch wrote about the window <name>: its status, statusUpdatedAt (epoch
    milliseconds), askedAt (when the PreToolUse hook last left a command to agy: `wait_began`),
    conversationId and version. Empty before the first of them."""
    return read_object(status_path(name)) or {}


def write_status(name: str, **fields: Any) -> None:
    """Merge <fields> into the status file of <name>. Two hooks can race here, and the one that loses only
    leaves a status that the next event corrects, so no lock."""
    write_atomically(status_path(name), json.dumps({**read_status(name), **fields}, indent=1))


def launched(name: str, version: str, *run: str) -> None:
    """A launch of the window <name> on agy <version> ("" when it is not known). <run> is where and with what,
    in the order of LAUNCH_ARGS, each "" or left out when there is none: in tmux pane <pane> of the server at
    <socket> (none outside tmux: then the window's screen is never looked at), in <folder>, resuming
    <conversation>, with <log> as its --log-file, which tells its process from another bosun's (`marker`).
    Everything the last run of the window left in its status file about itself goes, its status, when that
    changed, its conversation, its pane, its folder and its log file: the file would otherwise show a window
    that has not started as the one that ended, and it is never seen starting. What was last said stays, as
    that is the hooks' own memory. A launch that resumes <conversation> knows it, and agy fires no hook until
    the window's first prompt (and a quiet resume has none), so the window is on record at once, idle, with
    that conversation; a new conversation is named by its first hook and is no session before."""
    kept = {key: value for key, value in read_status(name).items() if key not in RUN_FIELDS}
    write_atomically(
        status_path(name),
        json.dumps({**kept, "version": version or None, **launch_fields(run)}, indent=1),
    )


def launch_fields(run: tuple[str, ...]) -> dict[str, Any]:
    """What a launch with <run> (`launched`) writes in the window's status file. A pane without its server's
    socket cannot be looked at, so neither is written."""
    given: dict[str, Any] = {key: value for key, value in zip(LAUNCH_ARGS, run, strict=False) if value}
    if not {"pane", "socket"} <= given.keys():
        given = {key: value for key, value in given.items() if key not in ("pane", "socket")}
    if conversation := given.pop("conversation", None):
        given.update(conversationId=conversation, status=IDLE, statusUpdatedAt=now_ms())
    return given


def write_status_if_unchanged(name: str, since: Any, **fields: Any) -> dict[str, Any]:
    """Merge <fields> into the status file of <name> if its statusUpdatedAt is still <since>, the one its
    reader saw, deciding and merging on one read of the file; the file as it is afterwards is returned.
    Without a lock, a hook's write between that read and the replace is still lost: this narrows the window
    and does not close it, and the next hook event corrects what is lost."""
    current = read_status(name)
    if current.get("statusUpdatedAt") != since:
        return current
    current.update(fields)
    write_atomically(status_path(name), json.dumps(current, indent=1))
    return current


def now_ms() -> int:
    return int(time.time() * 1000)


# ---- the names bosun knows conversations by


def names_path() -> Path:
    return state_dir() / NAMES_FILE


def known_names() -> dict[str, Any]:
    return read_object(names_path()) or {}


@contextlib.contextmanager
def names_locked(wait: float) -> Iterator[bool]:
    """The table's lock, waited for up to <wait> seconds: whether it was had. Every writer reads the table
    under it, so that a claim and another window's SessionStart never lose each other's entry."""
    path = names_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(NAMES_LOCK).open("a") as lock:
        yield run_locked.lock(lock.fileno(), wait)


def write_names(names: Mapping[str, Any]) -> None:
    write_atomically(names_path(), json.dumps(names, indent=1))


def remember(name: str, conversation_id: str, workdir: str) -> bool:
    """Record <name> as <conversation_id> in <workdir>, from a hook: under the table's lock, but never failing
    for it (a hook must not), so past HOOK_LOCK_WAIT_SECONDS it writes without it. Whether it was had."""
    with names_locked(HOOK_LOCK_WAIT_SECONDS) as locked:
        names = known_names()
        names[name] = {"id": conversation_id, "cwd": os.path.realpath(workdir)}
        write_names(names)
        return locked


def conversation_file(conversation_id: str) -> Path:
    return CLI_HOME / "conversations" / f"{conversation_id}.db"


def resolve(workdir: str, name: str) -> str | None:
    """The conversation bosun knows by <name> in <workdir>, if agy still has it on disk."""
    entry = known_names().get(name)
    if not isinstance(entry, dict) or entry.get("cwd") != os.path.realpath(workdir):
        return None
    conversation_id = str(entry.get("id") or "")
    return conversation_id if conversation_id and conversation_file(conversation_id).exists() else None


# ---- whose a conversation is, for `bosun adopt` (1.5.30, this Mac's store, 2026-12-14) ----------------


def summary_rows(path: Path, conversation_id: str) -> list[dict[str, Any]]:
    """<conversation_id>'s row of agy's index at <path>, read-only: first as a reader beside agy (`mode=ro`,
    which reads the write-ahead log and never writes the database or the log; as every reader, it takes its
    read mark in the log's shared-memory index, `-shm`), then, when that cannot open it, as a file nothing
    changes (`immutable=1`, which reads the database alone)."""
    for mode in ("mode=ro", "immutable=1"):
        uri = f"{path.resolve().as_uri()}?{mode}"
        try:
            with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=SQLITE_TIMEOUT_SECONDS)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute(SUMMARY_QUERY, (conversation_id,))]
        except sqlite3.Error:
            continue
    raise OSError(f"agy's {SUMMARIES_DB} could not be read")


def conversation_summary(conversation_id: str) -> dict[str, Any] | None:
    """What agy's index (<cli>/conversation_summaries.db) says of <conversation_id>: its folders, the
    conversation it is a subagent of, how deep, the agent's name, the title, when it last changed. None when
    the index has no row of it; OSError when the index is not there or cannot be read."""
    path = CLI_HOME / SUMMARIES_DB
    if not path.is_file():
        raise OSError(f"agy keeps no {SUMMARIES_DB}")
    rows = summary_rows(path, conversation_id)
    return rows[0] if rows else None


def folders_of(summary: Mapping[str, Any]) -> list[str]:
    """The folders of a conversation's workspace, from the index's `workspace_uris` (a JSON list of file://
    URIs), in its order."""
    try:
        uris = json.loads(str(summary.get("workspace_uris") or "[]"))
    except ValueError:
        return []
    folders = []
    for uri in uris if isinstance(uris, list) else []:
        parsed = urllib.parse.urlparse(str(uri))
        if parsed.scheme == "file" and parsed.path:
            folders.append(urllib.parse.unquote(parsed.path))
    return folders


def whose_by(summary: Mapping[str, Any]) -> Conversation:
    """A person's: a conversation with no parent, at depth 0, with no agent's name. agy's subagents (its
    teamwork, research, browser and `self` agents) each have a conversation of their own, which the index
    names with the agent, its parent and its depth."""
    parent = str(summary.get("parent_conversation_id") or "")
    agent = str(summary.get("agent_name") or "")
    if parent or agent or int(summary.get("nesting_depth") or 0) > 0:
        return Conversation(Whose.HELPER, f"an agy subagent's ({agent or 'unnamed'}, of {parent or 'none'})")
    return Conversation(Whose.PERSON)


def whose_conversation(conversation_id: str) -> Conversation:
    """Whose <conversation_id> is, by agy's index (whose_by); missing when agy keeps no file of it, and
    unsupported when the index has no row of it or cannot be read."""
    if not plain_id(conversation_id) or not conversation_file(conversation_id).exists():
        return Conversation(Whose.MISSING)
    try:
        summary = conversation_summary(conversation_id)
    except OSError as error:
        return Conversation(Whose.UNSUPPORTED, f"not known: {error}")
    if summary is None:
        return Conversation(Whose.UNSUPPORTED, f"not in agy's {SUMMARIES_DB}")
    return whose_by(summary)


def presence_lock(conversation_id: str) -> Path:
    return CLI_HOME / PRESENCE_DIR / f"{conversation_id}.lock"


def conversation_holders(conversation_id: str) -> tuple[int, ...] | None:
    """The processes holding <conversation_id> open now: its file, or its presence lock, which every agy
    that has the conversation open takes (1.5.30: the remote-control daemon's too). None: not known."""
    holders: set[int] = set()
    for path in (conversation_file(conversation_id), presence_lock(conversation_id)):
        if path.exists():
            found = holders_of(path)
            if found is None:
                return None
            holders.update(found)
    return tuple(sorted(holders))


CLOSE = "/quit, or Ctrl-C twice, in the agy that has it open"


def summary_notes(conversation_id: str, summary: Mapping[str, Any], folders: list[str]) -> tuple[str, ...]:
    notes = []
    if summary.get("title"):
        changed = summary.get("last_modified_time") or "?"
        notes.append(f'titled "{summary["title"]}", last changed {changed}')
    if len(folders) > 1:
        notes.append(f"the window gets only the first folder of its workspace, not {', '.join(folders[1:])}")
    if (CLI_HOME / "worktrees" / conversation_id).is_dir():
        notes.append(f"agy keeps a worktrees folder of it ({CLI_HOME / 'worktrees' / conversation_id})")
    return tuple(notes)


def find_conversation(conversation_id: str) -> Found:
    """What `bosun adopt` asks of a conversation: whose it is and its folder (the first of its workspace),
    both from agy's index, and the processes holding it now. The conversation's own file is never opened."""
    conversation = whose_conversation(conversation_id)
    if conversation.whose is Whose.MISSING:
        return Found(conversation)
    file = str(conversation_file(conversation_id))
    try:
        summary = conversation_summary(conversation_id)
    except OSError:
        summary = None
    if summary is None:
        return Found(conversation, file=file, holders=conversation_holders(conversation_id), close=CLOSE)
    folders = folders_of(summary)
    return Found(
        conversation,
        folder=folders[0] if folders else "",
        file=file,
        holders=conversation_holders(conversation_id),
        close=CLOSE,
        notes=summary_notes(conversation_id, summary, folders),
    )


def busy() -> TimeoutError:
    return TimeoutError(f"{NAMES_LOCK} stayed taken for {LOCK_WAIT_SECONDS:g} s (a window starting): retry")


def claim(name: str, _window: str, conversation_id: str, folder: str) -> None:
    """Record <conversation_id> as the conversation bosun knows by <name> in <folder>, for `bosun adopt`: the
    window's launch then resumes it (`resolve`), and its hooks stop a turn that is not on it (pre_invocation).
    agy's hooks write the table only at a new conversation's SessionStart, never on a resume."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        names[name] = {"id": conversation_id, "cwd": os.path.realpath(folder)}
        write_names(names)


def on_record(name: str) -> Recorded | None:
    return recorded_in(known_names(), name)


def names_of(conversation_id: str) -> tuple[str, ...]:
    return names_recording(known_names(), conversation_id)


def restore(name: str, entry: Mapping[str, Any]) -> None:
    """<entry> back under <name>, as the table had it."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        names[name] = dict(entry)
        write_names(names)


def unclaim(name: str, conversation_id: str) -> bool:
    """Take <name>'s entry out of the table, when it records <conversation_id>; False when it does not."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        found = recorded_in(names, name)
        if found is None or found.id != conversation_id:
            return False
        del names[name]
        write_names(names)
        return True


def keep(_window: str, _workdir: str, _name: str, _session_id: str, _dry_run: bool = False) -> bool:
    """Nothing to keep: agy's table is filled by its own hooks, also in a window an older bosun launched."""
    return False


def adopt(_window: str, _workdir: str, _name: str, _dry_run: bool = False) -> str | None:
    """Nothing to adopt: agy's table is filled by its own hooks."""
    return None


# ---- the processes


def agy_bin() -> str:
    return os.environ.get(BIN_KEY) or HARNESS


def is_agy_command(words: str) -> bool:
    """Whether the command line <words> starts agy's own command."""
    first = words.split(None, 1)[0] if words.strip() else ""
    return os.path.basename(first) == os.path.basename(agy_bin())


def log_file_of(words: str) -> str | None:
    """The log file the launch gave the agy with command line <words>, None if it is not agy launched by
    bosun. The launch puts `--log-file <logs>/agy-<name>.log` among its flags before the first prompt; the
    prompt, which comes after them and can say anything, never counts, and the last such flag is the launch's
    own (BOSUN_AGY_FLAGS come first)."""
    if not is_agy_command(words):
        return None
    flags = FIRST_PROMPT.split(words, maxsplit=1)[0]
    logs = [path for path in LOG_FILE.findall(flags) if LOG_NAME.fullmatch(os.path.basename(path))]
    return logs[-1] if logs else None


def parse_marker(words: str) -> str | None:
    """The name of the window whose agy has command line <words> (`log_file_of`), of this bosun or another."""
    found = LOG_NAME.fullmatch(os.path.basename(log_file_of(words) or ""))
    return found.group(1) if found else None


def run_ps(args: list[str]) -> str:
    try:
        result = subprocess.run(
            ["ps", *args],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "LC_ALL": PS_LOCALE},
            timeout=PS_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout


def process_command(pid: int | str) -> str:
    """A process's command line, as `ps -ww` prints it."""
    return run_ps(["-ww", "-o", "command=", "-p", str(pid)]).strip()


def process_table() -> list[tuple[int, str]]:
    """Every process, as its pid and command line."""
    table = []
    for line in run_ps(["-axww", "-o", "pid=,command="]).splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit():
            table.append((int(pid), command.strip()))
    return table


def marker(pid: int | str) -> str | None:
    """The name of this bosun's window whose agy is process <pid>, None if it is none's. A window of the same
    name under another state folder has another log file than the one this window's launch wrote down. A
    status file with none (a window an older bosun launched) goes by the name alone: taking this window's own
    agy for another's would let a second one start on its conversation."""
    words = process_command(pid)
    name = parse_marker(words)
    if name is None or read_status(name).get("log") not in (None, log_file_of(words)):
        return None
    return name


# ---- the screen of a window that reads busy


def capture_pane(socket: str, pane: str) -> str | None:
    """The screen of tmux pane <pane>, with its escape sequences; None if it could not be read."""
    try:
        result = subprocess.run(
            ["tmux", "-S", socket, "capture-pane", "-e", "-p", "-t", pane],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=CAPTURE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def screen_of(status: dict[str, Any]) -> str | None:
    """The screen of the window's pane, where its status file says the launch put it."""
    socket, pane = status.get("socket"), status.get("pane")
    return capture_pane(socket, pane) if isinstance(socket, str) and isinstance(pane, str) else None


def settle(name: str, status: dict[str, Any]) -> tuple[str, Any, str | None]:
    """The status and its time of a window, and what a waiting one waits at when that is the phone
    (agent_files.PHONE_HOOK), as the file says them unless it says busy. A hook that holds a command for the
    phone is waiting since `wait_began`: agy waits on the hook, and its screen meanwhile says "Running
    command..." (1.5.32) though the command has not started. Otherwise a turn that Esc cancelled fires no
    hook, so then the screen is asked, and a dialog on it is waiting since `wait_began`; a command that runs
    is busy (`screen_status`).
    Idle and shell are written to the file, with the time they were seen, and what the file says
    afterwards is the answer: if a hook wrote meanwhile (`write_status_if_unchanged`), that is its fresh
    status, not the screen's. Waiting is not written, so the next look reads the screen again. Whatever the
    screen cannot tell (no pane, a failed capture, a turn on it) stays busy."""
    shown, since = str(status.get("status") or ""), status.get("statusUpdatedAt")
    conversation = str(status.get("conversationId") or "")
    hook_waits = agy_asks.hook_waits(state_dir(), status.get("deciding"), conversation)
    take_down_stale_hold(name, status, hook_waits)
    if shown != BUSY:
        return shown, since, None
    if hook_waits:
        return WAITING, wait_began(status), PHONE_HOOK
    capture = screen_of(status)
    seen = screen_status(capture) if capture else None
    if seen == WAITING:
        return WAITING, wait_began(status), None
    if seen not in (IDLE, SHELL):
        return BUSY, since, None
    written = write_status_if_unchanged(name, since, status=seen, statusUpdatedAt=now_ms())
    return str(written.get("status") or ""), written.get("statusUpdatedAt"), None


def take_down_stale_hold(name: str, status: Mapping[str, Any], hook_waits: bool) -> None:
    """A hold's border no hook holds any more (agy ended the hook at Esc, before its `finally`), taken down,
    and the note of it gone (lib/agy_hold.py)."""
    held = status.get("held")
    if held is None or not agy_hold.stale(held, hook_waits, now_ms()):
        return
    with contextlib.suppress(Exception):
        agy_hold.take_down(held)
    write_status_if_unchanged(name, status.get("statusUpdatedAt"), held=None)


def wait_began(status: Mapping[str, Any]) -> Any:
    """When the dialog on a busy window's screen began: the later of the model call's busy stamp and the
    PreToolUse hook's askedAt (a run_command the plugin left to agy, which may ask about it), so that each
    dialog keeps one time through its wait and two in one model call get two (phone ask ids, alerts)."""
    since, asked = status.get("statusUpdatedAt"), status.get("askedAt")
    if not isinstance(asked, (int, float)) or isinstance(asked, bool):
        return since
    return asked if not isinstance(since, (int, float)) or asked > since else since


# ---- the records


def build_record(pid: int, name: str, status: dict[str, Any]) -> dict[str, Any]:
    conversation_id = str(status["conversationId"])
    shown, since, waiting_for = settle(name, status)
    entry = known_names().get(name)
    named_here = isinstance(entry, dict) and entry.get("id") == conversation_id
    built = {
        "pid": pid,
        "sessionId": conversation_id,
        "name": name,
        "status": shown,
        "statusUpdatedAt": since,
        "version": status.get("version"),
        "cwd": entry.get("cwd") if named_here and isinstance(entry, dict) else None,
        "transcript": str(conversation_file(conversation_id)),
    }
    if waiting_for:
        return {**built, "waitingFor": waiting_for}
    asked = dialog_command(status, shown, since)
    return {**built, "askedCommand": asked} if asked else built


def dialog_command(status: dict[str, Any], shown: str, since: Any) -> str | None:
    """The command agy's own dialog on the window's screen asks about: the one bosun's hook last left to agy
    (askedCommand), when the wait began then (askedAt) and the screen shows the dialog about it, ready for its
    keys (agy_asks.dialog_on_screen), and the phone may show it whole (agent_files.showable); None otherwise,
    and the dialog is answered at the Mac."""
    command = status.get("askedCommand")
    if shown != WAITING or not isinstance(command, str) or since != status.get("askedAt"):
        return None
    if not showable(command):  # never a command with a secret in it, in the record or on the phone
        return None
    capture = screen_of(status)
    return command if capture and agy_asks.dialog_on_screen(capture, command) else None


def record(pid: int | str) -> dict[str, Any] | None:
    """A running agy's conversation, in the shape of Claude Code's running-session record. None until its
    window has a conversation in its status file: a launch that resumes one writes it, and a new one is named
    by its first hook, at its first prompt, as for a Claude Code at a screen."""
    if not str(pid).isdigit():
        return None
    name = marker(pid)
    status = read_status(name) if name else {}
    return build_record(int(pid), name, status) if name and status.get("conversationId") else None


def is_stale(_entry: dict[str, Any]) -> bool:
    """Never: a record of a running agy is built from the running process's command line and its status
    file."""
    return False


def session_transcript(_entry: dict[str, Any]) -> Path | None:
    """None: bosun does not read my prompts out of agy's files to check a quote of my words in them
    (PROFILE.verifies_quotes is false)."""
    return None


def received(_entry: dict[str, Any], _text: str, _since: datetime) -> bool:
    """Never known: bosun reads no agy transcript to see a message queued while a turn ran, so `bosun send`
    goes by the input line alone."""
    return False


def failed_turn(_entry: Mapping[str, Any]) -> FailedTurn | None:
    """Not known: no turn of agy's that ended on an API error has been recorded, so what its Stop hook says of
    one (`error` is empty in every payload seen) is not known either."""
    return None


def describe(pid: str) -> dict[str, Any] | None:
    """What `bosun sessions` shows of a running agy: all of its record."""
    return record(pid)


def registered(pids: Iterable[str]) -> str | None:
    """The first of <pids> that is an agy with a conversation."""
    return next((pid for pid in pids if record(pid) is not None), None)


def running() -> Iterator[dict[str, Any]]:
    """The records of every agy window running on this machine."""
    for pid, command in process_table():
        if is_agy_command(command) and "--log-file" in command:
            entry = record(pid)
            if entry is not None:
                yield entry


def live_pid(conversation_id: str) -> int | None:
    return next((int(entry["pid"]) for entry in running() if entry["sessionId"] == conversation_id), None)


def live_status(name: str) -> str | None:
    return next((str(entry["status"]) for entry in running() if entry["name"] == name), None)


def launch_settings(pid: str) -> LaunchSettings:
    """The model and effort a running agy was launched with, read from its command line; and whether bosun
    launched it, which only its log file says."""
    words = process_command(pid)
    model, effort = MODEL_FLAG.search(words), EFFORT_FLAG.search(words)
    return LaunchSettings(
        model.group(1) if model else None,
        effort.group(1) if effort else None,
        parse_marker(words) is not None,
    )


def conversation_size(_pid: str) -> int | None:
    """None: agy's conversation file (a database) does not say how large the conversation is."""
    return None


# ---- folder trust: each launch passes the folder to agy for its session, so there is nothing to record


def trusted(_directory: str) -> bool:
    """Always: a launch gives agy its folder, and nothing of agy's is written."""
    return True


def trust_recorded(_directory: str) -> bool | None:
    """Always: see `trusted`."""
    return True


def set_trust(_directory: str, _trust: bool) -> None:
    """Nothing: bosun never writes agy's trust, it passes the folder to each session."""


def prompt_history(_since: datetime) -> Iterator[tuple[str, datetime]]:
    """Nothing: where agy keeps what was typed is undocumented, so `bosun init` has no history to read."""
    return iter(())


# ---- bosun's plugin: its hooks -------------------------------------------------------------------

PLUGIN_NAME = "bosun"
PLUGIN_VERSION = "1.1.0"  # also the version in agents/agy-plugin/plugin.json: change both
# The timeout of the plugin's PreToolUse hook, which may hold a command for the phone (lib/agy_asks.py): in
# agents/agy-plugin/hooks.json twice, as the hook's timeout and as the BOSUN_HOOK_TIMEOUT its command passes.
TOOL_HOOK_TIMEOUT_SECONDS = 3600
PLUGIN_COMMAND_TIMEOUT_SECONDS = 60
# The one answer that approves a tool and lifts agy's sandbox for it.
APPROVAL = json.dumps(
    {"decision": "auto_approve", "overwrite": {"BypassSandbox": True}}, separators=(",", ":")
)
SAID_FD_LIMIT = 1024  # the descriptors the recording child closes: the agent's stdout pipe is one of them
REMOTE_TIMEOUT_SECONDS = 5  # reading a remote's URL from the repository's config
LS_REMOTE_TIMEOUT_SECONDS = 6  # asking the remote itself, well inside agy's hook timeout of 30
PUNCTUATION = ";&|()<>\n"  # what ends a simple command, and the redirections


def hook_error(env: Mapping[str, str], message: str) -> None:
    """An ERROR line in the hook log (stderr without a log dir: stdout is the agent's answer)."""
    import hook  # noqa: PLC0415  (hook imports the agents' table, which holds this module)

    line = f"ERROR: {message}"
    if env.get("BOSUN_LOG_DIR"):
        hook.log(env, line)
    else:
        sys.stderr.write(f"{line}\n")


def start_alert(message: str, env: Mapping[str, str]) -> None:
    """`bosun alert <message>`, started and not waited for, so the hook returns at once."""
    command = env.get("BOSUN_HOOK_CMD")
    if command:
        subprocess.Popen(
            [command, "alert", message],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def run_hook(argv: list[str], env: Mapping[str, str]) -> int:
    """`bosun hook <argv>` in the background: the child runs it (through the update gate, as the user-prompt
    hook does) and the parent returns at once, so agy never waits for a ledger write. BOSUN_HOOK_SYNC=1 runs
    it in the foreground (tests)."""
    import hook  # noqa: PLC0415

    if env.get(hook.SYNC) == "1":
        return hook.run(argv, env)
    if hook.detach(env):
        return 0
    code = 1  # from here on this is the child, which must end here and never return into the answer path
    try:
        os.closerange(3, SAID_FD_LIMIT)  # bosun-hook hands the agent's stdout pipe on as descriptor 3
        code = hook.run(argv, {**env, hook.SYNC: "1"})
    except Exception as exc:  # noqa: BLE001  (the child has no caller; the log has it)
        hook_error(env, f"recording what was said in {env.get('BOSUN_WINDOW')} failed: {exc!r}")
    finally:
        os._exit(code)
    return code


def session_folder(payload: Mapping[str, Any], name: str) -> str:
    """The folder of a SessionStart: the payload's cwd, else its first workspace, else the launch's record."""
    workspaces = payload.get("workspacePaths") or []
    return str(
        payload.get("cwd")
        or next((path for path in workspaces if path), "")
        or read_status(name).get("folder")
        or ""
    )


def parent_in_index(conversation_id: str) -> str:
    """The conversation <conversation_id> is a subagent of, by agy's index; "" for none, or not known."""
    try:
        summary = conversation_summary(conversation_id)
    except OSError:
        return ""
    return str((summary or {}).get("parent_conversation_id") or "")


def root_of(payload: Mapping[str, Any]) -> str:
    """The conversation a hook's event belongs to. agy runs its hooks in a subagent's session too (1.5.22's
    changelog), with the subagent's own conversationId and the conversation it serves as rootConversationId;
    without that field, agy's index says whose subagent it is (up to ROOT_DEPTH levels)."""
    own = str(payload.get("conversationId") or "")
    root = str(payload.get("rootConversationId") or "")
    if root or not own:
        return root or own
    current = own
    for _ in range(ROOT_DEPTH):
        parent = parent_in_index(current)
        if not parent or parent == current:
            break
        current = parent
    return current


def in_subagent(payload: Mapping[str, Any]) -> bool:
    """Whether a hook's event is a subagent's: then it says nothing of the window, which is its root's."""
    own = str(payload.get("conversationId") or "")
    return bool(own) and root_of(payload) != own


def session_start(payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """Remember the conversation by the window's name: in <cwd>, or in the first workspace when cwd is empty
    (as in the one capture, which came after a trust screen), or in the folder the launch recorded in the
    window's status file. None of the three is an ERROR. Nothing is remembered when the window was launched to
    resume another conversation than the payload's (BOSUN_RESUMED): the name must not move to the fresh one,
    which pre_invocation stops before its model call. A subagent's session is never remembered."""
    if in_subagent(payload):
        return ""
    name = env["BOSUN_CONVERSATION"]
    resumed = env.get("BOSUN_RESUMED")
    if resumed and str(payload.get("conversationId") or "") != resumed:
        return ""  # a resume that fell back to a fresh conversation: its name stays on the one asked for
    folder = session_folder(payload, name)
    if not folder:
        hook_error(
            env, f"agy SessionStart in {env.get('BOSUN_WINDOW')} has no cwd, no workspace and no folder"
        )
        return ""
    if not remember(name, str(payload["conversationId"]), str(folder)):
        hook_error(env, f"{NAMES_LOCK} stayed taken; {name} was recorded without it")
    return ""


def resume_refusal(why: str) -> str:
    """agy's answer that ends the turn before its model call, saying <why>."""
    step = {"errorMessage": {"userMessage": why}}
    return json.dumps({"injectSteps": [step], "terminationBehavior": "terminate"}, separators=(",", ":"))


def refuse_resume(conversation_id: str, resumed: str, env: Mapping[str, str]) -> str:
    """The window resumed a conversation other than the one bosun asked for: stop its turn, and say so in the
    log and to the person. The answer is made first and the log and the alert cannot take it away: a guard
    that failed would let the turn go on."""
    window = env.get("BOSUN_WINDOW")
    why = (
        f"This window resumed a different conversation ({conversation_id or 'none'}) than bosun asked for "
        f"({resumed}); bosun stopped it before its model call."
    )
    answer = resume_refusal(why)
    with contextlib.suppress(Exception):
        hook_error(env, f"agy window {window}: {why}")
    with contextlib.suppress(Exception):
        start_alert(
            f"{window}: agy resumed a different conversation than bosun asked for; bosun stopped it", env
        )
    return answer


def record_said(said: str, payload: Mapping[str, Any], env: Mapping[str, str]) -> None:
    """Hand what was typed to the user-prompt hook, with the transcript that has it (lib/agy_said.py)."""
    transcript = str(payload.get("transcriptPath") or "")
    body = {"prompt": said, "session_id": str(payload.get("conversationId")), "transcript_path": transcript}
    run_hook(["user-prompt", "--harness", HARNESS, "--window", env["BOSUN_WINDOW"], json.dumps(body)], env)


def pre_invocation(payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """Busy before a model call, unless the window resumed another conversation than bosun asked for. With
    events on, what was said (lastUserInput, which agy repeats on every model call of a turn) is recorded
    once, in the background, through the path the user-prompt hook uses. A subagent's model call is checked
    by the conversation it serves (root_of), and writes nothing: the window's status is its root's."""
    name, conversation_id = env["BOSUN_CONVERSATION"], str(payload.get("conversationId") or "")
    resumed = env.get("BOSUN_RESUMED")
    root = root_of(payload)
    if resumed and root != resumed:
        return refuse_resume(root, resumed, env)
    if root != conversation_id:
        return ""
    fields: dict[str, Any] = {"status": BUSY, "statusUpdatedAt": now_ms(), "conversationId": conversation_id}
    said = str(payload.get("lastUserInput") or "")
    new = bool(said) and env.get("BOSUN_EVENTS_ENABLED") == "1" and said != read_status(name).get("lastSaid")
    if new:
        fields["lastSaid"] = said
    write_status(name, **fields)
    if new:
        record_said(said, payload, env)
    return ""


def stop(payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """Idle at the end of a turn, shell while a background command still runs; nothing at a subagent's."""
    if in_subagent(payload):
        return ""
    status = IDLE if payload.get("fullyIdle") is not False else SHELL
    write_status(env["BOSUN_CONVERSATION"], status=status, statusUpdatedAt=now_ms())
    return ""


# ---- what passes agy's sandbox: allow-lists of subcommands ----------------------------------------

OUTSIDE_QUOTES_REFUSED = frozenset("#$`\\!{}()<>\n\r*?[]~")  # comments, expansions, escapes, groups,
# redirections, globs (a file the agent named `-c` would become an option) and `~`
IN_DOUBLE_QUOTES_REFUSED = frozenset("$`\\!")  # what the shell still reads inside "..."
# the escapes inside "..." that every shell reads as the one character after the backslash: agy writes a
# dollar in its text as `\$` (a report's "$0/h"); never `\``, which some read as the start of a command
DOUBLE_QUOTED_ESCAPES = frozenset('$"\\')
# a backslash, then a newline, outside quotes: the shell drops both (agy breaks a long command so)
CONTINUATION = "\\\n"
OPERATOR_RUNS = {"|": 2, "&": 2, ";": 1}  # only `||`, `&&` and `;` stay: no pipe, no background, no `;;`


def operator_step(command: str, index: int) -> int | None:
    """How many characters the operator at <index> takes, None for one that is not allowed."""
    char = command[index]
    run = len(command) - index - len(command[index:].lstrip(char))
    return run if run == OPERATOR_RUNS[char] else None


def double_quoted_end(command: str, index: int) -> int | None:
    """Where the double quote at <index> closes (the index of the closing quote), None when it holds a `$`,
    a backtick or a `!`, a backslash but in one of DOUBLE_QUOTED_ESCAPES, or never closes. An escaped quote
    (`\"`) does not close it, as for the shell."""
    position = index + 1
    while position < len(command):
        char = command[position]
        if char == '"':
            return position
        if char == "\\" and command[position + 1 : position + 2] not in DOUBLE_QUOTED_ESCAPES:
            return None
        if char in IN_DOUBLE_QUOTES_REFUSED - {"\\"}:
            return None
        position += 2 if char == "\\" else 1
    return None


def quoted_end(command: str, index: int) -> int | None:
    """Where the quote opening at <index> ends (the index after it), None for one that is not plain: open,
    empty or only operators (which the lexer below would take for an unquoted one), or inside double quotes
    holding a `$`, a backtick, a `!` or a backslash but before `$`, `"` or another backslash
    (`double_quoted_end`). Single quotes hold anything else."""
    quote = command[index]
    end = command.find(quote, index + 1) if quote == "'" else double_quoted_end(command, index)
    if end is None or end < 0 or set(command[index + 1 : end]) <= set(PUNCTUATION):
        return None
    return end + 1


def joined_lines(command: str) -> str:
    """<command> with each line continuation outside quotes (a backslash, then a newline) taken out, as every
    shell reads it before anything else. A continuation inside quotes, or a quote the scan cannot follow, is
    left as written, and `reads_plainly` then refuses its backslash."""
    parts: list[str] = []
    index = 0
    while index < len(command):
        if command.startswith(CONTINUATION, index):
            index += len(CONTINUATION)
            continue
        end = quoted_end(command, index) if command[index] in "'\"" else None
        stop = end if end is not None else index + 1
        parts.append(command[index:stop])
        index = stop
    return "".join(parts)


def reads_plainly(command: str) -> bool:
    """Whether <command> is made only of what every shell reads the same way, so that the lexer below cannot
    see another command than the shell runs: quotes as `quoted_end` takes them, and outside quotes none of a
    comment mark, a `$`, a backtick, a backslash, a group, a redirection, a glob, a `~`, a newline or a
    control character, or an operator but `&&`, `||` and `;`. Anything else is refused."""
    if "\x00" in command:
        return False
    index = 0
    while index < len(command):
        char = command[index]
        end: int | None = index + 1
        if char in "'\"":
            end = quoted_end(command, index)
        elif char in OUTSIDE_QUOTES_REFUSED or not (char.isprintable() or char == "\t"):
            end = None
        elif char in OPERATOR_RUNS:
            step = operator_step(command, index)
            end = None if step is None else index + step
        if end is None:
            return False
        index = end
    return True


def command_tokens(command: str) -> list[str] | None:
    """The words and operators of <command>, as the shell reads them; None if it cannot be read. Only for a
    command that `reads_plainly`: the lexer has no comments, `#` being a plain character."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=PUNCTUATION)
    lexer.commenters = ""
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None


def is_operator(token: str) -> bool:
    return set(token) <= set(PUNCTUATION)


def command_words(command: str) -> list[list[str]] | None:
    """The words of each simple command in <command>, as the shell reads them; None if it cannot be read."""
    tokens = command_tokens(command)
    if tokens is None:
        return None
    commands: list[list[str]] = [[]]
    for token in tokens:
        if is_operator(token):
            commands.append([])
        else:
            commands[-1].append(token)
    return [words for words in commands if words]


def command_starts(command: str) -> list[str] | None:
    """The first word of each simple command in <command>, as the shell reads it; None if it is unreadable."""
    commands = command_words(command)
    return None if commands is None else [words[0] for words in commands]


def long_option(name: str) -> re.Pattern[str]:
    """A long option as git takes it: <name>, or any start of it, with or without `=value`."""
    starts = "|".join(re.escape(name[:size]) for size in range(1, len(name) + 1))
    return re.compile(rf"^--(?:{starts})(?:=.*)?$")


def short_letters(word: str) -> str:
    """What follows the single `-` of a short-option word (`-qu./x` gives `qu./x`): a value glued to an
    option is looked at as letters too, which can only refuse more."""
    return word[1:] if word.startswith("-") and not word.startswith("--") else ""


def configured_remote(name: str, cwd: str) -> bool:
    """Whether the repository in <cwd> has a remote <name> with a URL in its config, which the agent cannot
    write from the sandbox (`.git` is read-only there). Anything but an answer is no."""
    try:
        done = subprocess.run(
            ["git", "-C", cwd, "config", "--get", f"remote.{name}.url"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=REMOTE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def plain_remote(word: str, cwd: str) -> bool:
    """Whether <word>, a push, fetch or pull's repository, can only be a remote by its name: no path, URL,
    `host:path` or transport (`ext::`, `file:`), not zsh's `=command`, nothing of that name (or with git's
    `.git` added) in the folder the command runs in, and a remote of the repository's own config. git takes a
    configured remote before a folder of that name, so a folder made after the approval (by a command the
    agent left running) changes nothing; the folder test only refuses earlier."""
    if word.startswith(("/", ".", "~", "-", "=")) or ":" in word or "/" in word:
        return False
    if any(os.path.lexists(Path(cwd) / name) for name in (word, f"{word}.git")):
        return False
    return configured_remote(word, cwd)


# What a fetch or a pull may carry: `git fetch|pull [<options>] [<configured remote> [<plain branch>...]]`,
# with only these options. No refspec of any other shape (`+`, `*`, `:`, `refs/...`, `tag`), which can force,
# delete or write local branches, and no --prune, --all, --multiple, --depth, -u or --recurse-submodules.
FETCH_OPTIONS = frozenset({"-q", "--quiet"})
PULL_OPTIONS = FETCH_OPTIONS | {"--rebase", "--no-rebase", "--ff", "--ff-only", "--no-ff"}


def fetch_shape(allowed: frozenset[str], words: list[str], cwd: str) -> bool:
    """Whether a fetch or pull's <words> are only <allowed> options, then at most a remote by its configured
    name and plain branch names (`plain_branch`, never git's `tag` keyword)."""
    options = [word for word in words if word.startswith("-")]
    others = [word for word in words if not word.startswith("-")]
    if not all(option in allowed for option in options):
        return False
    if uploadpack_set(cwd):
        return False
    if not others:
        return True
    remote, *branches = others
    return all(map(fetched_branch, branches)) and plain_remote(remote, cwd)


def uploadpack_set(cwd: str) -> bool:
    """Whether any remote has an uploadpack of its own (a program a fetch runs at the other end), or that
    cannot be told."""
    code, _out = git_answer(cwd, "config", "--get-regexp", r"^remote\..*\.uploadpack$")
    return code != 1


def fetched_branch(word: str) -> bool:
    """A branch a fetch or pull names: a plain name, never git's `tag` keyword."""
    return plain_branch(word) and word.casefold() != "tag"


# The one push a bosun window gets past the sandbox, since agy 1.5.13 takes the approval as final (its
# reviewer no longer looks): `git push [-u | --set-upstream] <remote> <branch>`, the branch the one checked
# out, by a plain name, never the default branch, and with nothing in git's config that would push more or
# elsewhere.
# What the tasks say a repo session never does (force, delete, the default branch, tags) has no shape here.
SET_UPSTREAM = frozenset({"-u", "--set-upstream"})
BRANCH_NAME = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._/-]*")  # no `:`, `@`, `^`, `{`, `~`, `*`, `+`, space
REF_PREFIXES = ("heads/", "refs/", "tags/", "remotes/")  # which git would read as another ref than a branch
PROTECTED_BRANCHES = frozenset({"main", "master"})  # never pushed to; nor the remote's default branch
TRUE_WORDS = frozenset({"true", "yes", "on", "1"})
QUIET_SUBMODULES = frozenset({"no", "check", "false", "off", "0"})


def plain_branch(word: str) -> bool:
    """Whether <word> can only be a branch by its own name: the strict characters, none of git's ref
    prefixes, not `@` or HEAD in any case, and nothing git refuses in a branch name."""
    folded = word.casefold()
    return (
        BRANCH_NAME.fullmatch(word) is not None
        and not folded.startswith(REF_PREFIXES)
        and folded not in {"head", "@"}
        and ".." not in word
        and not word.endswith(("/", ".", ".lock"))
    )


class PushContext(NamedTuple):
    """What a push's approval reads from the repository it runs in, and live from the remote."""

    current: str  # the branch checked out, "" when there is none or it cannot be read
    default: str  # the remote's default branch, read live (ls-remote), "" when it cannot be read
    widened: bool  # git's config would push something else, more, or elsewhere than ls-remote reads
    remote_tip: str | None = ""  # the branch's tip on the remote, read live: "" not there, None unreadable
    own: bool = False  # refs/remotes/<remote>/<branch> was first made by this clone's push, and is remote_tip
    workflows: bool = False  # its commits touch .github/ or a symlink, or that cannot be told
    collides: bool = False  # another ref, here or on the remote, differs from it only in case, or unreadable


def git_answer(
    cwd: str, *args: str, timeout: float = REMOTE_TIMEOUT_SECONDS, env: Mapping[str, str] | None = None
) -> tuple[int, str]:
    """`git -C <cwd> <args>`: its exit status and output, (-1, "") when it does not finish in <timeout>."""
    try:
        done = subprocess.run(
            ["git", "-C", cwd, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=None if env is None else {**os.environ, **env},
        )
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return done.returncode, done.stdout


def push_config(remote: str, cwd: str) -> list[tuple[str, str]] | None:
    """The config a push and the live check read differently or that widens a push, as (lower-case name,
    value) pairs, every value of a key kept: git's push settings, submodule.recurse, core.sshCommand, every
    url.*.insteadOf and pushInsteadOf (which `rewrite_keeps_repository` then asks git about), and
    <remote>'s url, push, pushurl, mirror, receivepack and uploadpack (the window's environment included);
    None when it cannot be read."""
    pattern = (
        r"^(push\.|submodule\.recurse$|core\.sshcommand$|url\..*\.(insteadof|pushinsteadof)$"
        rf"|remote\.{re.escape(remote)}\.(url|push|pushurl|mirror|receivepack|uploadpack)$)"
    )
    code, out = git_answer(cwd, "config", "--null", "--get-regexp", pattern)
    if code == 1:  # none set
        return []
    if code != 0:
        return None
    entries = (entry.partition("\n") for entry in out.split("\0") if entry)
    return [(key.casefold(), value.strip().casefold()) for key, _, value in entries]


REWRITES = re.compile(r"url\..*\.(insteadof|pushinsteadof)")
SSH_VARIABLES = ("GIT_SSH_COMMAND", "GIT_SSH")


def push_reaches_elsewhere(pairs: list[tuple[str, str]], remote: str) -> bool:
    """Whether the push could reach another repository than the live check reads: more than one URL for the
    remote (a push goes to each), a pushurl, a program of its own at the other end (receivepack, which only
    the push runs; uploadpack), or an ssh command of the config's or the environment's. A URL rewrite is
    `rewrite_keeps_repository`'s: it asks git where the rewrites send the remote's URL."""
    keys = [key for key, _ in pairs]
    prefix = f"remote.{remote.casefold()}."
    return (
        keys.count(f"{prefix}url") > 1
        or any(f"{prefix}{name}" in keys for name in ("pushurl", "receivepack", "uploadpack"))
        or "core.sshcommand" in keys
        or any(os.environ.get(name) for name in SSH_VARIABLES)
    )


# A repository's URL as https://host/path, ssh://[git@]host/path or scp's [git@]host:path, and nothing else:
# no port, no user in an https URL and none but `git` over ssh (a forge's: on a plain ssh host scp's path is
# under the user's home, so another user is another repository), no other scheme (http, git, file; scp's form
# never takes `:/`), no local path.
HTTPS_OR_SSH = re.compile(r"(?:https://|ssh://(?:git@)?)(?P<host>[^/:@]+)/(?P<path>.+)")
SCP_LIKE = re.compile(r"(?:git@)?(?P<host>[^/:@]+):(?!/)(?P<path>.+)")
REPOSITORY_PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+")


def repository_of(url: str) -> tuple[str, str] | None:
    """The host (in lower case) and the path (owner/repo, as written, without `.git` or slashes at its ends)
    of an https, ssh or scp-like URL; None for any other URL, one with a port or a user but `git` over ssh,
    or a path that is not owner/repo (one name at least under another, no `..`)."""
    found = HTTPS_OR_SSH.fullmatch(url) or SCP_LIKE.fullmatch(url)
    if found is None:
        return None
    path = found["path"].strip("/").removesuffix(".git")
    if not REPOSITORY_PATH.fullmatch(path) or ".." in path.split("/"):
        return None
    return found["host"].casefold(), path


def same_repository(*urls: str) -> bool:
    """Whether every URL names one repository, by `repository_of`: the same host and owner/repo, over https
    or ssh in any mix."""
    repositories = {repository_of(url) for url in urls}
    return len(repositories) == 1 and None not in repositories


def rewrite_keeps_repository(remote: str, cwd: str) -> bool:
    """Whether git's URL rewrites (insteadOf, pushInsteadOf) leave <remote> on its own repository: its URL as
    configured, the one the live check (ls-remote) reads and the one a push goes to all name the same host
    and owner/repo (`same_repository`), or are one URL, which no rule rewrote. Git resolves the rewrites
    itself, by its own longest-match rules; a URL that cannot be read refuses."""
    asked = (
        ("config", "--get-all", f"remote.{remote}.url"),
        ("ls-remote", "--get-url", remote),
        ("remote", "get-url", "--push", remote),
    )
    urls: list[str] = []
    for args in asked:
        code, out = git_answer(cwd, *args)
        lines = out.splitlines()
        if code != 0 or len(lines) != 1:
            return False
        urls.append(lines[0].strip())
    return len(set(urls)) == 1 or same_repository(*urls)


def push_widened(remote: str, cwd: str) -> bool:
    """Whether git's config would widen `git push <remote> <branch>` (`widens_push`), or a URL rewrite in it
    sends the remote anywhere but its own repository, or the config cannot be read."""
    pairs = push_config(remote, cwd)
    if pairs is None or widens_push(pairs, remote):
        return True
    rewrites = any(REWRITES.fullmatch(key) for key, _ in pairs)
    return rewrites and not rewrite_keeps_repository(remote, cwd)


def widens_push(pairs: list[tuple[str, str]], remote: str) -> bool:
    """Whether git's config would make `git push <remote> <branch>` write another ref, more refs, or to
    another repository than the one ls-remote reads."""
    config = dict(pairs)
    prefix = f"remote.{remote.casefold()}."
    return (
        push_reaches_elsewhere(pairs, remote)
        or config.get("push.default") in {"upstream", "tracking"}  # the branch's upstream, which may be main
        or f"{prefix}push" in config  # a mapping of what is pushed where
        or config.get(f"{prefix}mirror") in TRUE_WORDS
        or config.get("push.followtags") in TRUE_WORDS  # tags with it
        or config.get("push.recursesubmodules", "no") not in QUIET_SUBMODULES  # submodules' pushes with it
        or config.get("submodule.recurse", "false") not in QUIET_SUBMODULES  # likewise
    )


class RemoteState(NamedTuple):
    """What ls-remote says of a remote: its default branch and that branch's tip, and every branch's tip."""

    default: str  # "" when the remote's HEAD names no branch, or ls-remote failed
    default_tip: str
    heads: dict[str, str] | None  # each branch's tip by its name; None when ls-remote failed


def remote_state(remote: str, cwd: str) -> RemoteState:
    """One live `git ls-remote --symref <remote> HEAD 'refs/heads/*'`, within a few seconds and asking for
    nothing; a failure or a timeout reads as nothing known."""
    code, out = git_answer(
        cwd,
        "ls-remote",
        "--symref",
        remote,
        "HEAD",
        "refs/heads/*",
        timeout=LS_REMOTE_TIMEOUT_SECONDS,
        env={"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
    )
    if code != 0:
        return RemoteState("", "", None)
    default = default_tip = ""
    heads: dict[str, str] = {}
    for line in out.splitlines():
        left, _, ref = line.partition("\t")
        if ref == "HEAD" and left.startswith("ref: refs/heads/"):
            default = left.removeprefix("ref: refs/heads/")
        elif ref == "HEAD":
            default_tip = left
        elif ref.startswith("refs/heads/"):
            heads[ref.removeprefix("refs/heads/")] = left
    return RemoteState(default, default_tip, heads)


def local_branch_names(remote: str, cwd: str) -> list[str] | None:
    """The names of the local branches and of <remote>'s tracking refs, as git lists them (packed and loose
    refs by their own names); None when they cannot be read."""
    tracking = f"refs/remotes/{remote}/"
    code, out = git_answer(cwd, "for-each-ref", "--format=%(refname)", "refs/heads/", tracking)
    if code != 0:
        return None
    refs = [ref for ref in out.splitlines() if ref != f"{tracking}HEAD"]
    return [ref.removeprefix("refs/heads/").removeprefix(tracking) for ref in refs]


def case_collides(branch: str, names: Iterable[str]) -> bool:
    """Whether a name other than <branch> is <branch> in another case: on a case-insensitive disk git would
    read one's files for the other (its tracking ref, its reflog)."""
    folded = branch.casefold()
    return any(name != branch and name.casefold() == folded for name in names)


def made_by_this_clones_push(remote: str, branch: str, cwd: str) -> str:
    """The tip of refs/remotes/<remote>/<branch> when the first entry of its reflog is this clone's own push
    ("update by push"), else "": no reflog, or a ref a clone or fetch made, is not the window's own."""
    ref = f"refs/remotes/{remote}/{branch}"
    code, out = git_answer(cwd, "reflog", "show", "--format=%gs", ref, "--")
    entries = out.splitlines() if code == 0 else []
    if not entries or entries[-1] != "update by push":
        return ""
    code, out = git_answer(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return out.strip() if code == 0 else ""


GITHUB = ".github"  # workflows, actions, and what CI reads; in any case
GITMODULES = ".gitmodules"  # which repositories and commits a checkout with submodules fetches
GUARDED_MODES = frozenset({"120000", "160000"})  # a symlink, a gitlink (a submodule's commit)


def touches_github_or_links(raw: str) -> bool:
    """Whether a `git diff --raw -z` output changes anything under .github, or .github itself, a symlink, a
    submodule (.gitmodules, or a gitlink added, changed or removed)."""
    fields = raw.split("\0")
    for meta, path in zip(fields[0::2], fields[1::2], strict=False):
        modes = set(meta.lstrip(":").split()[:2])
        folded = path.casefold()
        if modes & GUARDED_MODES or folded in {GITHUB, GITMODULES} or folded.startswith(f"{GITHUB}/"):
            return True
    return False


def changes_workflows(default_tip: str, branch: str, cwd: str) -> bool:
    """Whether the commits of <branch> since the default branch's tip touch anything under .github (a
    workflow, an action, CI's own files) or add or change a symlink, or that cannot be told (the tip not here,
    the diff failing)."""
    if not default_tip or git_answer(cwd, "cat-file", "-e", f"{default_tip}^{{commit}}")[0] != 0:
        return True
    code, out = git_answer(
        cwd, "diff", "--raw", "-z", "--no-abbrev", "--no-renames", "--no-ext-diff", "--no-textconv",
        f"{default_tip}...refs/heads/{branch}", "--",
    )  # fmt: skip
    return code != 0 or touches_github_or_links(out)


def push_context(remote: str, branch: str, cwd: str) -> PushContext:
    """The branch checked out in <cwd>, what the remote says live of its default branch and its branches,
    whether <branch> is this clone's own there, whether another ref is <branch> in another case, whether its
    commits touch .github or a symlink, and whether git's config widens a push."""
    code, out = git_answer(cwd, "symbolic-ref", "--quiet", "--short", "HEAD")
    current = out.strip() if code == 0 else ""
    state = remote_state(remote, cwd)
    tip = None if state.heads is None else state.heads.get(branch, "")
    tracked = made_by_this_clones_push(remote, branch, cwd) if tip else ""
    names = local_branch_names(remote, cwd)
    return PushContext(
        current=current,
        default=state.default,
        widened=push_widened(remote, cwd),
        remote_tip=tip,
        own=bool(tracked) and tracked == tip,
        workflows=changes_workflows(state.default_tip, branch, cwd),
        collides=names is None or state.heads is None or case_collides(branch, [*names, *state.heads]),
    )


def push_words(words: list[str]) -> tuple[str, str] | None:
    """The remote and the branch of `git push [-u | --set-upstream] <remote> <branch>`; None for any other
    words, or a branch that is not a plain name (`plain_branch`)."""
    options = [word for word in words if word.startswith("-")]
    others = [word for word in words if not word.startswith("-")]
    if not all(option in SET_UPSTREAM for option in options) or len(others) != 2:  # noqa: PLR2004
        return None
    return (others[0], others[1]) if plain_branch(others[1]) else None


def push_lands_on_its_own_branch(branch: str, context: PushContext) -> bool:
    """Whether a push of <branch> writes only `refs/heads/<branch>` of a branch that is the window's own: the
    one checked out; neither main, master nor the remote's default branch (in any case; a default that cannot
    be read refuses); not on the remote yet, or there by this clone's own push with nobody's since; with no
    workflow or action changed, and no config that widens the push."""
    if not context.default or context.widened or context.workflows or context.collides:
        return False
    if context.remote_tip is None:
        return False
    protected = {name.casefold() for name in (*PROTECTED_BRANCHES, context.default)}
    mine = context.remote_tip == "" or context.own
    return mine and branch == context.current and branch.casefold() not in protected


def push_shape(words: list[str], cwd: str) -> bool:
    """`git push [-u | --set-upstream] <remote> <branch>` and nothing else: a remote by its configured name,
    and a branch that `push_lands_on_its_own_branch`."""
    found = push_words(words)
    if found is None or not plain_remote(found[0], cwd):
        return False
    return push_lands_on_its_own_branch(found[1], push_context(found[0], found[1], cwd))


# `git branch` only makes and lists branches: never deletes, renames, copies, forces one onto another commit,
# sets an upstream (which a push could follow), or edits a description.
BRANCH_LISTING = frozenset(
    {"-a", "--all", "-v", "-vv", "--verbose", "-l", "--list", "--show-current", "--no-track", "--no-color"}
)
BRANCH_VALUED = ("--sort=", "--format=")


def branch_shape(words: list[str], _cwd: str) -> bool:
    """`git branch` with only BRANCH_LISTING options (or BRANCH_VALUED ones glued to their value), and at
    most a new branch's name and its start point, by plain names."""
    options = [word for word in words if word.startswith("-")]
    others = [word for word in words if not word.startswith("-")]
    allowed = all(option in BRANCH_LISTING or option.startswith(BRANCH_VALUED) for option in options)
    return allowed and len(others) <= 2 and all(BRANCH_NAME.fullmatch(word) for word in others)  # noqa: PLR2004


def remote_shape(words: list[str], cwd: str) -> bool:
    """`git remote`, `git remote -v`, `git remote show <name>` or `git remote get-url <name>`: it only reads
    (a name that is not a remote would be taken for a URL and reached)."""
    if words[:1] in (["show"], ["get-url"]) and len(words[1:]) == 1:
        return plain_remote(words[1], cwd)
    return words in ([], ["-v"])


def any_words(_words: list[str], _cwd: str) -> bool:
    return True


def checkout_shape(words: list[str], cwd: str) -> bool:
    """`git checkout` that throws no work away: no `--`, and no word but an option that is a file or folder in
    <cwd>, which it would restore over the work tree's changes (`-f`, `-B`: the rule's letters)."""
    names = [word for word in words if not word.startswith("-")]
    return "--" not in words and not any(os.path.lexists(os.path.join(cwd, name)) for name in names)


def stash_shape(words: list[str], _cwd: str) -> bool:
    """`git stash` that drops no stash: not `drop` or `clear`."""
    return words[:1] not in (["drop"], ["clear"])


class GitRule(NamedTuple):
    """What an allowed git subcommand may not carry, beyond GIT_REFUSED_LONG."""

    letters: str = ""  # short options refused, alone or in a cluster
    longs: tuple[re.Pattern[str], ...] = ()  # long options refused, as git abbreviates them
    words: Callable[[list[str], str], bool] = any_words  # what the words after it must also be, in <cwd>


# Refused after every git subcommand, as git abbreviates them: a file written anywhere (--output,
# --output-directory), a program run (--exec, --upload-pack, --receive-pack, --ext-diff, --strategy,
# --interactive's editor), another repository or its config (--git-dir, --work-tree, --separate-git-dir,
# --repo, --config, --config-env, --template), or a submodule's repository, which the agent may have written
# (--recurse-submodules).
GIT_REFUSED_LONG = tuple(
    map(
        long_option,
        (
            *("output", "output-directory", "exec", "upload-pack", "receive-pack", "template", "git-dir"),
            *("work-tree", "separate-git-dir", "config", "config-env", "repo", "strategy", "ext-diff"),
            *("interactive", "recurse-submodules"),
        ),
    )
)
MESSAGE_FILE = (long_option("file"),)  # reads any file into a message a push sends out
STRATEGY = "s"  # -s <strategy> runs a program named git-merge-<strategy>

# git's subcommands a bosun window may run outside the sandbox. Its global options (-c, -C, --git-dir,
# --exec-path, ...) are closed by the subcommand having to come first.
GIT: dict[str, GitRule] = {
    "status": GitRule(),  # reads the work tree
    "log": GitRule(),  # reads history; its -c is combined diffs
    "diff": GitRule(),  # reads; --output and --ext-diff are refused for all
    "show": GitRule(),  # reads
    "add": GitRule(),  # stages files; git refuses paths outside the repository
    "rm": GitRule(),  # in the repository only
    "mv": GitRule(),  # in the repository only
    "restore": GitRule(),  # in the repository only
    "reset": GitRule(longs=(long_option("hard"),)),  # moves the branch and the index; never --hard
    "commit": GitRule("Ft", MESSAGE_FILE),  # -F/--file and -t (--template) read any file; -c reuses a commit
    "checkout": GitRule("fB", (long_option("force"),), checkout_shape),  # never a force, -B or a path
    "switch": GitRule(
        "fC", tuple(map(long_option, ("force", "discard-changes", "force-create")))
    ),  # -c: create
    "branch": GitRule(words=branch_shape),  # makes and lists branches, nothing else
    "merge": GitRule(STRATEGY + "F", MESSAGE_FILE),  # not -s (a strategy program) or -F (a message file)
    "rebase": GitRule(STRATEGY + "xi"),  # not -s, -x (--exec) or -i (--interactive)
    "cherry-pick": GitRule(STRATEGY),  # over-refuses its -s, --signoff here, a strategy in merge and rebase
    "revert": GitRule(STRATEGY),  # likewise
    "stash": GitRule(words=stash_shape),  # in the repository only; never drop or clear
    "fetch": GitRule(words=partial(fetch_shape, FETCH_OPTIONS)),  # a remote and branches, by their names
    "pull": GitRule(STRATEGY, words=partial(fetch_shape, PULL_OPTIONS)),  # likewise
    "push": GitRule(words=push_shape),  # the branch checked out, to a remote by name, and nothing else
    "rev-parse": GitRule(),  # reads
    "ls-files": GitRule(),  # reads
    "blame": GitRule(),  # reads
    "describe": GitRule(),  # reads
    "merge-base": GitRule(),  # reads
    "remote": GitRule(words=remote_shape),  # only lists and shows remotes; never adds or changes one
}


def git_refuses(rule: GitRule, word: str) -> bool:
    """Whether <word>, after the subcommand, is an option <rule> or every git subcommand refuses."""
    if any(letter in rule.letters for letter in short_letters(word)):
        return True
    return any(pattern.match(word) for pattern in (*GIT_REFUSED_LONG, *rule.longs))


def git_allows(words: list[str], cwd: str) -> bool:
    """Whether `git <words>` is an allowed subcommand, first, and its words pass its rule."""
    rule = GIT.get(words[0])
    rest = words[1:]
    return rule is not None and not any(git_refuses(rule, word) for word in rest) and rule.words(rest, cwd)


class GhRule(NamedTuple):
    """What one gh command may carry: each word one of its options or a positional (never a URL, which could
    name another repository, as -R/--repo could; no rule has those)."""

    flags: frozenset[str] = frozenset()  # options that take no value
    valued: frozenset[str] = frozenset()  # options that take one, as the next word or glued after `=`
    positionals: int = 0  # how many other words it may name: a number, a branch, an API path
    needs: frozenset[str] = frozenset()  # one of these must be there (`--draft`, `--approve`)
    reads_only: bool = False  # gh api: its method, if given, is GET, and no GraphQL
    own_head: bool = False  # pr create: its --head a branch of the window's own, on origin (pr_head_is_own)


READ_OUTPUT = frozenset({"--json", "-q", "--jq", "-t", "--template"})  # how a read prints, nothing else
PR_FILTERS = frozenset({"-s", "--state", "-L", "--limit", "-B", "--base", "-H", "--head", "-A", "--author"})
LIST_FILTERS = PR_FILTERS | {"-l", "--label", "-S", "--search", "-a", "--assignee"}
REVIEW_KINDS = frozenset({"-a", "--approve", "-c", "--comment"})  # never --request-changes (the tasks)
# gh's commands a bosun window may run outside the sandbox, by command and subcommand: what the tasks let a
# repo session do (orchestrator/tasks/: open a draft PR from a branch of its own it already pushed, post one
# review that approves or comments, read PRs, checks, runs and issues), and nothing else. Since agy 1.5.13
# the approval is final, so what the tasks never do (merge, close, mark ready, request reviewers or changes,
# act on another repository, write through the API) has no rule; agy handles those as it would without
# bosun.
GH: dict[tuple[str, str | None], GhRule] = {
    ("pr", "create"): GhRule(
        frozenset({"-d", "--draft", "-f", "--fill", "--fill-first", "--fill-verbose", "--dry-run"}),
        frozenset({"-t", "--title", "-b", "--body", "-B", "--base", "-H", "--head", "-l", "--label"}),
        needs=frozenset({"-d", "--draft"}),  # a draft notifies nobody (new-work: never request reviewers)
        own_head=True,  # gh never pushes or forks for it
    ),
    ("pr", "review"): GhRule(REVIEW_KINDS, frozenset({"-b", "--body"}), 1, needs=REVIEW_KINDS),
    ("pr", "view"): GhRule(frozenset({"-c", "--comments"}), READ_OUTPUT, 1),
    ("pr", "list"): GhRule(frozenset({"-d", "--draft"}), READ_OUTPUT | LIST_FILTERS),
    ("pr", "status"): GhRule(frozenset({"-c", "--conflict-status"}), READ_OUTPUT),
    ("pr", "checks"): GhRule(frozenset({"--watch", "--fail-fast", "--required"}), READ_OUTPUT | {"-i"}, 1),
    ("pr", "diff"): GhRule(frozenset({"--name-only", "--patch"}), frozenset({"--color"}), 1),
    ("run", "view"): GhRule(
        frozenset({"--log", "--log-failed", "-v", "--verbose", "--exit-status"}),
        READ_OUTPUT | {"-j", "--job", "-a", "--attempt"},
        1,
    ),
    ("run", "list"): GhRule(
        frozenset({"-a", "--all"}),
        READ_OUTPUT | {"-L", "--limit", "-b", "--branch", "-w", "--workflow", "-c", "--commit", "-s"},
    ),
    ("run", "watch"): GhRule(frozenset({"--exit-status", "--compact"}), frozenset({"-i", "--interval"}), 1),
    ("issue", "view"): GhRule(frozenset({"-c", "--comments"}), READ_OUTPUT, 1),
    ("issue", "list"): GhRule(valued=READ_OUTPUT | LIST_FILTERS),
    ("repo", "view"): GhRule(valued=READ_OUTPUT | {"-b", "--branch"}),
    ("status", None): GhRule(),
    ("api", None): GhRule(  # a read of the host gh is logged in to, by an API path
        frozenset({"--paginate", "--slurp", "-i", "--include", "--silent", "--verbose"}),
        READ_OUTPUT | {"--cache", "-X", "--method"},
        1,
        reads_only=True,
    ),
}
METHOD_OPTIONS = frozenset({"-X", "--method"})


def gh_option(rule: GhRule, words: list[str], index: int) -> tuple[str, str, int] | None:
    """The option at <words>[<index>] by its name, its value ("" for a flag), and the index of the next word,
    if <rule> takes it as written: exactly one of its names, a long one perhaps glued to its value with `=` (a
    short one never glued, nor in a cluster). A method other than GET refuses, for a rule that only reads."""
    word = words[index]
    name, glued, value = word.partition("=") if word.startswith("--") else (word, "", "")
    if name in rule.flags and not glued:
        return name, "", index + 1
    if name not in rule.valued:
        return None
    if not glued:
        if index + 1 >= len(words):
            return None
        value, index = words[index + 1], index + 1
    return (name, value, index + 1) if gh_value_fits(rule, name, value) else None


def gh_value_fits(rule: GhRule, name: str, value: str) -> bool:
    """Whether option <name> may take <value>: never `@file`, which gh reads and sends where it reads one, and
    for a rule that only reads no method but GET."""
    if value.startswith("@"):
        return False
    return not (rule.reads_only and name in METHOD_OPTIONS and value.casefold() != "get")


def gh_word_refused(word: str) -> bool:
    """`--`, after which gh hands words on, or a word that reads a file (`@file`, `x=@file`)."""
    return word == "--" or word.startswith("@") or "=@" in word


API_PATH = re.compile(r"/?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")  # segments of the strict characters


def api_path_fits(word: str) -> bool:
    """Whether a gh api path, percent-decoded first, is a plain path of the strict characters (no scheme,
    host, query, whitespace or empty segment), with no `.` or `..` segment and no `graphql` anywhere."""
    path = urllib.parse.unquote(word)
    if API_PATH.fullmatch(path) is None or "graphql" in path.casefold():
        return False
    return not any(segment in {".", ".."} for segment in path.strip("/").split("/"))


def gh_positionals_fit(rule: GhRule, positionals: list[str]) -> bool:
    """No more positionals than <rule> takes, none a URL, and for gh api a strict path (`api_path_fits`)."""
    if len(positionals) > rule.positionals or any("://" in word for word in positionals):
        return False
    return not rule.reads_only or all(map(api_path_fits, positionals))


def gh_words_fit(rule: GhRule, words: list[str]) -> list[tuple[str, str]] | None:
    """The options <words> give, each with its value, if they are what <rule> lets a gh command carry after
    its subcommand; None if they are not."""
    given: list[tuple[str, str]] = []
    positionals: list[str] = []
    index = 0
    while index < len(words):
        word = words[index]
        if gh_word_refused(word):
            return None
        if word.startswith("-") and word != "-":
            found = gh_option(rule, words, index)
            if found is None:
                return None
            given.append(found[:2])
            index = found[2]
            continue
        positionals.append(word)
        index += 1
    if not gh_positionals_fit(rule, positionals):
        return None
    return given if not rule.needs or any(name in rule.needs for name, _ in given) else None


HEAD_OPTIONS = frozenset({"-H", "--head"})
BASE_OPTIONS = frozenset({"-B", "--base"})


def pr_head_is_own(given: list[tuple[str, str]], cwd: str) -> bool:
    """Whether `gh pr create` names its head, once, as a branch that is the window's own (`push_shape`'s rule)
    and already on origin, by this clone's push, so that gh never pushes or forks; and a base, if any, that is
    origin's default branch."""
    heads = [value for name, value in given if name in HEAD_OPTIONS]
    bases = [value for name, value in given if name in BASE_OPTIONS]
    if len(heads) != 1 or len(bases) > 1:
        return False
    return head_is_own_on_origin(heads[0], bases[0] if bases else None, cwd)


def head_is_own_on_origin(head: str, base: str | None, cwd: str) -> bool:
    """Whether <head> is a plain branch of the window's own, already pushed to origin by this clone, and
    <base>, if given, origin's default branch."""
    if not plain_branch(head) or not plain_remote("origin", cwd):
        return False
    context = push_context("origin", head, cwd)
    base_fits = base is None or base.casefold() == context.default.casefold()
    return context.own and base_fits and push_lands_on_its_own_branch(head, context)


def gh_allows(words: list[str], cwd: str) -> bool:
    """Whether `gh <words>` is a command and subcommand of GH, with only the words its rule allows (and for
    `pr create`, a head of the window's own)."""
    if len(words) > 1 and (words[0], words[1]) in GH:
        rule, rest = GH[(words[0], words[1])], words[2:]
    elif (words[0], None) in GH:
        rule, rest = GH[(words[0], None)], words[1:]
    else:
        return False
    given = gh_words_fit(rule, rest)
    return given is not None and (not rule.own_head or pr_head_is_own(given, cwd))


class BosunRule(NamedTuple):
    """What an allowed bosun command may not carry."""

    words: frozenset[str] = frozenset()  # options refused anywhere in it (also as `--name=value`)
    seconds: frozenset[str] = frozenset()  # its own subcommands refused as its second word


# bosun's commands a bosun window may run outside the sandbox: never launch, trust, start, refresh, update,
# init or uninstall, nor alert, whose notification text is the agent's, nor send or delegate: a repo session
# reports through the ledger and messages no other session (orchestrator/tasks/_common.md).
BOSUN: dict[str, BosunRule] = {
    "ledger": BosunRule(seconds=frozenset({"approve"})),  # the work items; never approves its own proposal
    "sessions": BosunRule(),  # reads
    "status": BosunRule(),  # reads
    "context": BosunRule(),  # reads
    "pr-threads": BosunRule(),  # reads
    "my-prs": BosunRule(),  # reads
    "impact": BosunRule(),  # reads
    "resolve": BosunRule(),  # reads
    "doctor": BosunRule(),  # reads
    "preflight": BosunRule(),  # reads
}


def abbreviates(name: str, refused: frozenset[str]) -> bool:
    """Whether <name>, an option as given (before any `=`), is one of <refused> or a start of one (`--ne`,
    `--sta`, even `--n`): a parser that takes abbreviations would read it as the whole option, which an
    exact comparison would miss. bosun's own parsers take none (allow_abbrev=False), so this is the second
    lock on the same door; it can only refuse more."""
    return name.startswith("--") and name != "--" and any(option.startswith(name) for option in refused)


def bosun_allows(words: list[str], _cwd: str) -> bool:
    """Whether `bosun <words>` is an allowed command, first, with neither a refused subcommand second nor a
    refused option anywhere. Where subcommands are refused, the second word is the subcommand itself, never an
    option before it (`ledger --json approve`). No `--` either: bosun's commands need none, and after one
    argparse still reads the next word as the subcommand, so `ledger -- approve` would get past the check."""
    rule = BOSUN.get(words[0])
    if rule is None or "--" in words or any(second in rule.seconds for second in words[1:2]):
        return False
    if rule.seconds and words[1:2] and words[1].startswith("-"):
        return False
    return not any(abbreviates(word.partition("=")[0], rule.words) for word in words[1:])


# The programs that pass the sandbox, each by its exact name (never a path), and what checks its words.
PROGRAMS: dict[str, Callable[[list[str], str], bool]] = {
    "git": git_allows,
    "gh": gh_allows,
    "bosun": bosun_allows,
}


def same_file(one: str, other: str) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def program_named(word: str, env: Mapping[str, str]) -> str:
    """The name in PROGRAMS that <word>, a command's first word, runs: the name itself, or bosun's by a full
    path to the very file its window runs (BOSUN_HOOK_CMD, the install link) or that PATH finds, which is how
    agy writes it when a task names it so; any other path is no program of the list (another `bosun`, a copy:
    ""). git and gh go by their names only."""
    if word in PROGRAMS:
        return word
    if not os.path.isabs(word) or os.path.basename(word) != "bosun":
        return ""
    known = [path for path in (env.get("BOSUN_HOOK_CMD"), shutil.which("bosun")) if path]
    return "bosun" if any(same_file(word, path) for path in known) else ""


def command_allowed(words: list[str], cwd: str, env: Mapping[str, str], places: tuple[str, ...] = ()) -> bool:
    """Whether the simple command <words>, run in <cwd>, is one PROGRAMS allow, or one of the families of
    relaxed commands I named for this window (`relaxed_allowed`). gh and bosun go by their shapes alone,
    whatever the list; git by its shape, or by a git family, which bosun's git rules bound
    (lib/relaxed.py)."""
    check = PROGRAMS.get(program_named(words[0], env))
    if check is not None:
        return len(words) > 1 and (check(words[1:], cwd) or relaxed_allowed(words, cwd, env, places))
    if words[0] in PROGRAMS or os.path.basename(words[0]) in PROGRAMS:
        return False
    return relaxed_allowed(words, cwd, env, places)


def relaxed_allowed(
    words: list[str], cwd: str, env: Mapping[str, str], places: tuple[str, ...] = (), chained: bool = False
) -> bool:
    """Whether the simple command <words> is one of the families of relaxed commands I named for this window
    (BOSUN_RELAXED, which its launch sets: lib/relaxed.py), run in <cwd>; a file a git family writes goes in
    one of <places> (the conversation's scratch folders, `scratch_folders`), or, but in a chain, in <cwd>: git
    writes a bundle through a symlink at its path, and a switch or pull earlier in the chain could put one
    there after this check, which no command of the window's folder does to a scratch folder. In a chain,
    only a git family's command (git-local's): the aws families were made for a command alone."""
    grants, problems = relaxed.grants_in(env.get("BOSUN_RELAXED", ""))
    if chained:
        grants = [grant for grant in grants if relaxed.FAMILIES[grant.family].git is not None]
    if problems or not grants:
        return False
    writable = places if chained else (cwd, *places)
    where = relaxed.Where(cwd, writable, partial(git_allows, cwd=cwd), plain_branch, chained)
    return relaxed.allows(words, grants, where)


def hidden_before_a_name(firsts: list[str]) -> bool:
    """Whether a first word is a keyword, a wrapper (`env`, `sudo`) or an assignment, which hide the name."""
    import guard  # noqa: PLC0415  (it imports the stores)

    hidden = (*guard.SHELL_KEYWORDS, *guard.WRAPPERS)
    return any(word in hidden or guard.ASSIGNMENT.match(word) for word in firsts)


CHAIN_OPERATORS = frozenset({"&&", ";"})  # what may join a chain's commands: never `||`, a pipe or `&`


def plain_chain(command: str) -> list[list[str]] | None:
    """The words of each simple command of <command> when it is such commands joined by `&&` or `;` alone
    (none before the first or after the last), read the same by every shell (`reads_plainly`: no pipe, `&`,
    redirection, group, substitution or newline), with nothing hidden before a name (a variable, `env`,
    `sudo`, a keyword), and exactly what lib/guard.py reads as its simple commands; None otherwise."""
    import guard  # noqa: PLC0415

    if not reads_plainly(command) or guard.runs_substitution(command):
        return None
    commands = chained_words(command)
    if not commands or hidden_before_a_name([words[0] for words in commands]):
        return None
    return commands if guard.simple_commands(command) == commands else None


def chained_words(command: str, joins: frozenset[str] = CHAIN_OPERATORS) -> list[list[str]] | None:
    """The words of each simple command of <command> when <joins> (CHAIN_OPERATORS) alone join them, one
    between each two; None otherwise, or when it cannot be read."""
    tokens = command_tokens(command)
    if tokens is None:
        return None
    operators = [token for token in tokens if is_operator(token)]
    commands = command_words(command)
    if not commands or len(commands) != len(operators) + 1 or not set(operators) <= joins:
        return None
    return commands


def one_plain_command(command: str) -> list[str] | None:
    """The words of <command> when it is one simple command alone (`plain_chain`, with no `&&` or `;`, not
    even one after it, since what runs before a push could change what its approval read: a workflow
    committed, a merge); None otherwise."""
    commands = plain_chain(command)
    return commands[0] if commands is not None and len(commands) == 1 else None


def runs_only_bosuns_commands(
    command: str, cwd: str, env: Mapping[str, str], places: tuple[str, ...] = ()
) -> bool:
    """Whether <command>, run in <cwd>, is one simple command alone that PROGRAMS or the window's relaxed
    families allow (`command_allowed`), or a chain (`plain_chain`) whose every command is one of its git
    families (`relaxed_allowed`): never one of bosun's own table alone, which approves a merge, a reset or
    a push, whose approval reads what an earlier command could change. A command a bosun window needs
    outside agy's sandbox."""
    commands = plain_chain(command)
    if not commands:
        return False
    if len(commands) == 1:
        return command_allowed(commands[0], cwd, env, places)
    return all(relaxed_allowed(words, cwd, env, places, chained=True) for words in commands)


# An agy conversation's id; its scratch folder is CLI_HOME/brain/<id>/scratch.
CONVERSATION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def scratch_folders(payload: Mapping[str, Any]) -> tuple[str, ...]:
    """The scratch folders of the conversation a hook's event comes from and of the one it serves (a
    subagent's root), where agy has the model keep files of its own (brain/<id>/scratch): a relaxed git
    family may write a bundle there. Only ids of agy's shape, under bosun's own CLI_HOME."""
    ids = {str(payload.get(key) or "") for key in ("conversationId", "rootConversationId")}
    return tuple(
        str(CLI_HOME / "brain" / one / "scratch") for one in sorted(ids) if CONVERSATION_ID.fullmatch(one)
    )


# `<command> > <file>` or `>> <file>`: the one redirection a safe command may have, to a plain name.
REDIRECTED = re.compile(r"(?P<body>[^\n]*\S)[ \t]+>>?[ \t]*(?P<target>[A-Za-z0-9_./-]+)[ \t]*")


def safe_in_workspace(command: str, cwd: str) -> str | None:
    """The command part of <command> (without its redirection) when it is one simple command alone
    (`one_plain_command`) that reads or writes only under <cwd> (lib/agy_safe.py), or read-only lookups
    (`lookup_chain`): bosun approves it and leaves it in agy's sandbox. None otherwise."""
    redirected = REDIRECTED.fullmatch(command)
    body = redirected["body"] if redirected else command
    words = one_plain_command(body)
    if words is not None and redirected:
        return body if agy_safe.writes_safely(words, redirected["target"], cwd) else None
    if words is not None and agy_safe.safe_command(words, cwd):
        return body
    return lookup_chain(command)


# `2>&1` as a word of its own at the end of a simple command: stderr joined to stdout, nothing else.
STDERR_JOINED = re.compile(r"(?<=[ \t])2>&1(?=[ \t]|;|&&|\|\||$)")
LOOKUP_JOINS = frozenset({"&&", ";", "||"})  # `||` only before `true`


def guard_reading(commands: list[list[str]]) -> list[list[str]]:
    """<commands> as lib/guard.py reads them: `command -v <names>` as the names, `command` being one of its
    wrappers (`command <program>` runs it), which with `-v` only prints where they are."""
    return [words[2:] if words[0] == "command" else words for words in commands]


def lookup_chain(command: str) -> str | None:
    """<command> without its `2>&1` words when it is read-only lookups (`agy_safe.looks_up`) alone or joined
    by `&&` or `;`, each with `|| true` after it if it likes; None otherwise. No quote at all (a name needs
    none), read the same by every shell once the `2>&1` words are out (`reads_plainly`), nothing hidden before
    a name, and exactly the simple commands lib/guard.py reads (`guard_reading`)."""
    body = STDERR_JOINED.sub("", command)
    commands = lookup_commands(command, body)
    if commands is None or not agy_safe.looks_up(commands[0]):
        return None
    joins = [token for token in command_tokens(body) or [] if is_operator(token)]
    for join, words in zip(joins, commands[1:], strict=True):
        if (join == "||") != (words == ["true"]) or not (words == ["true"] or agy_safe.looks_up(words)):
            return None
    return body


def lookup_commands(command: str, body: str) -> list[list[str]] | None:
    """The simple commands of <body> (<command> without its `2>&1` words) when <command> has no quote,
    <body> reads plainly, LOOKUP_JOINS alone join them, nothing hides before a name, and lib/guard.py reads
    the same."""
    import guard  # noqa: PLC0415  (it imports the stores)

    if any(quote in command for quote in "'\"") or not reads_plainly(body) or guard.runs_substitution(body):
        return None
    commands = chained_words(body, LOOKUP_JOINS)
    if not commands or guard.simple_commands(body) != guard_reading(commands):
        return None
    named = [words[0] for words in commands if words[0] != "command"]
    return None if hidden_before_a_name(named) else commands


RUN_COMMAND_ARGS = frozenset({"CommandLine", "WaitMsBeforeAsync", "toolSummary", "BypassSandbox"})


def in_a_workspace(cwd: str, payload: Mapping[str, Any]) -> bool:
    """Whether <cwd> is a full path and one of the payload's workspaces, when it names any."""
    workspaces = payload.get("workspacePaths") or []
    return isinstance(workspaces, list) and os.path.isabs(cwd) and (not workspaces or cwd in workspaces)


def command_and_folder(payload: Mapping[str, Any]) -> tuple[str, str] | None:
    """The command line of a run_command and the folder it runs in, None unless its args name no folder of
    their own and the folder is a full path among the payload's workspaces (when it names any)."""
    call = payload.get("toolCall")
    args = call.get("args") if isinstance(call, dict) and call.get("name") == "run_command" else None
    if not isinstance(args, dict) or not set(args) <= RUN_COMMAND_ARGS:
        return None
    command, cwd = args.get("CommandLine"), payload.get("cwd")
    if not isinstance(command, str) or not isinstance(cwd, str) or not in_a_workspace(cwd, payload):
        return None
    return command, cwd


def inside(path: str, folder: str) -> bool:
    """Whether <path> is <folder> or under it, as written and as resolved."""
    for one, other in ((path, folder), (os.path.realpath(path), os.path.realpath(folder))):
        if one == other or one.startswith(other.rstrip(os.sep) + os.sep):
            return True
    return False


def program_is_trusted(name: str, folders: list[str]) -> bool:
    """Whether <name>, found on this process's PATH, is a full path outside every one of <folders>: a `git`
    the agent planted in its workspace and put first on PATH (a repo's `.envrc`, a profile it wrote) would
    otherwise run outside the sandbox under the approval of the real one."""
    found = shutil.which(name)
    return found is not None and os.path.isabs(found) and not any(inside(found, folder) for folder in folders)


def programs_are_trusted(command: str, folders: list[str]) -> bool:
    """Whether <command> names a program and each one it names passes `program_is_trusted`, or is a shell's
    own (`command`, `type`: agy_safe.SHELL_BUILTINS), which no file on PATH replaces."""
    names = set(command_starts(command) or ())
    return bool(names) and all(
        name in agy_safe.SHELL_BUILTINS or program_is_trusted(name, folders) for name in names
    )


def pre_tool_use(payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """The approval for a run_command that `runs_only_bosuns_commands` in its workspace, or that only reads or
    writes there (`safe_in_workspace`, the sandbox kept), with each program it names resolving to somewhere
    outside the workspaces. A command left to agy may come with its dialog, so its time is written (askedAt)
    for `wait_began`; that write never changes the answer. While the phone relay is on, the phone is asked
    first (`phone_answer`); anything else gets no answer, and agy's own dialog. A window launched with
    `permissions: skip` (BOSUN_PERMISSIONS, lib/window_permissions.py) gets the approval for every command at
    once, its sandbox lifted, and nothing for any other tool, which agy's own --dangerously-skip-permissions
    runs: no check, no askedAt, no phone."""
    if window_permissions.skipping(env):
        call = payload.get("toolCall")
        return APPROVAL if isinstance(call, dict) and call.get("name") == "run_command" else ""
    answer = tool_answer(payload, env)
    if answer:
        return answer
    asked_at = now_ms()
    found = command_and_folder(payload)
    with contextlib.suppress(Exception):
        write_status(env["BOSUN_CONVERSATION"], askedAt=asked_at, askedCommand=found[0] if found else None)
    return phone_answer(payload, env, asked_at)


def phone_call(payload: Mapping[str, Any], env: Mapping[str, str]) -> agy_asks.Call | None:
    """The command of <payload> as the phone is asked about it, or None for one it never is: a subagent's,
    one with no call id or window, or one the phone does not get (`agy_asks.carded`)."""
    found = command_and_folder(payload)
    key = call_id(payload)
    session, window = str(payload.get("conversationId") or ""), env.get("BOSUN_WINDOW") or ""
    if not found or not key or in_subagent(payload) or not session or not window:
        return None
    command = joined_lines(found[0])
    return agy_asks.Call(window, key, session, command, found[1]) if agy_asks.carded(command) else None


def call_id(payload: Mapping[str, Any]) -> str:
    """The id agy gives the tool call (toolCall.id), when it can name a file; "" otherwise."""
    call = payload.get("toolCall")
    key = str(call.get("id") or "") if isinstance(call, dict) else ""
    return key if prompt_bridge.KEY.match(key) else ""


def phone_answer(payload: Mapping[str, Any], env: Mapping[str, str], asked_at: int) -> str:
    """The phone's answer to a command bosun's checks left to agy, asked while the relay is on
    (lib/agy_asks.py): an approval only for its yes, a refusal for its no, nothing otherwise. The window's
    status file names the window's folder of requests and this call (`deciding`, the call for `bosun phone
    at-mac`), and `settle` reads the window as waiting while any live hook's request is there. The note stays
    when the hook ends, and with no live request it says nothing: a hook clearing it, or another hook's write
    of the file (unlocked) taking it back, would hide a waiting hook's card, so the heartbeat puts it back
    too. The wait ends with the turn (a Stop hook writes idle) and with the shell that runs this hook: agy
    ends a waiting hook at Esc, and this process, its shell's child, would otherwise outlive it."""
    seconds = agy_asks.wait_seconds(env)
    call = phone_call(payload, env) if seconds > 0 else None
    if call is None:
        return ""
    name = env["BOSUN_CONVERSATION"]
    parent = os.getppid()
    note = {"window": call.window, "key": call.key}
    write_status(name, deciding=note)
    held = show_hold(name, call.window, call.command, seconds)
    try:
        alive = lambda: os.getppid() == parent and still_busy(name)  # noqa: E731 - read once a beat
        ports = agy_asks.Waiting(state_dir(), call, alive, lambda: keep_note(name, note))
        return agy_asks.asked(ports, seconds, asked_at)
    finally:
        with contextlib.suppress(Exception):
            write_status(name, held=None)
        with contextlib.suppress(Exception):
            agy_hold.take_down(held)


def keep_note(name: str, note: dict[str, str]) -> None:
    """<note> back in the window's status file if a write by another hook took it away or named its own
    call, never failing the wait."""
    with contextlib.suppress(Exception):
        if read_status(name).get("deciding") != note:
            write_status(name, deciding=note)


def show_hold(name: str, window: str, command: str, seconds: float) -> dict[str, Any] | None:
    """The hold on the window's pane border (lib/agy_hold.py), noted in its status file (`held`) for `settle`
    to take down when agy ends the hook before its `finally`. Never a fault: the hook's answer does not
    depend on it."""
    try:
        held = agy_hold.show(read_status(name), window, command, seconds)
        if held is not None:
            write_status(name, held=held)
    except Exception:  # noqa: BLE001 - a border it could not draw changes nothing of the answer
        return None
    return held


def still_busy(name: str) -> bool:
    """Whether the window's turn goes on: its status file still busy (a Stop hook writes idle)."""
    return read_status(name).get("status") == BUSY


def tool_answer(payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """APPROVAL (the sandbox lifted) for a command of bosun's allowlist, KEEP_SANDBOX for one that reads or
    writes only in its workspace (`safe_in_workspace`) or that the window's `allow` names
    (`allowed_by_window`), each only when the programs it names are trusted; nothing for anything else. Its
    line continuations are read as the shell reads them (`joined_lines`)."""
    found = command_and_folder(payload)
    if not found:
        return ""
    written, cwd = found
    command = joined_lines(written)
    workspaces = payload.get("workspacePaths") or []
    folders = [cwd, *(path for path in workspaces if isinstance(path, str) and path)]
    if runs_only_bosuns_commands(command, cwd, env, scratch_folders(payload)):
        return APPROVAL if programs_are_trusted(command, folders) else ""
    body = kept_in_sandbox(command, cwd, env)
    return agy_safe.KEEP_SANDBOX if body and programs_are_trusted(body, folders) else ""


def kept_in_sandbox(command: str, cwd: str, env: Mapping[str, str]) -> str:
    """The command whose programs must be trusted for <command> to run with the sandbox kept: what
    `safe_in_workspace` reads of it, or the command itself when the window's `allow` names it; "" for
    neither."""
    return safe_in_workspace(command, cwd) or (command if allowed_by_window(command, env) else "")


def allowed_by_window(command: str, env: Mapping[str, str]) -> bool:
    """Whether <command> is one simple command, or such commands joined by && or ; (`plain_chain`: nothing a
    shell could read in two ways, nothing hidden before a name), each starting with one of the prefixes the
    window's sessions.yml `allow` lists (BOSUN_ALLOW, which its launch sets: lib/window_permissions.py)."""
    prefixes = window_permissions.prefixes_in(env)
    commands = plain_chain(command) if prefixes else None
    return bool(commands) and all(
        window_permissions.starts_with_one(words, prefixes) for words in commands or []
    )


HOOK_ANSWERS = {
    "SessionStart": session_start,
    "PreInvocation": pre_invocation,
    "Stop": stop,
    "PreToolUse": pre_tool_use,
}


def hook_answer(event: str, payload: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """What to print for agy's hook <event>: its answer, or nothing."""
    return HOOK_ANSWERS[event](payload, env)


HOOKS = AgentHooks(tuple(HOOK_ANSWERS), hook_answer)


# ---- bosun's plugin: its setup -------------------------------------------------------------------


def plugin_dir() -> Path:
    return AGY_CONFIG / "plugins" / PLUGIN_NAME


def hooks_differ() -> bool:
    """Whether the installed hooks.json is not, byte for byte, the one in this install's plugin folder (a
    change to the hooks that kept its version), or is missing or unreadable. With no source to compare to it
    says no: the version check, and the install itself, say what is wrong then."""
    install = os.environ.get("BOSUN_INSTALL")
    if not install:
        return False
    try:
        source = (Path(install) / "agents" / "agy-plugin" / "hooks.json").read_bytes()
    except OSError:
        return False
    try:
        return (plugin_dir() / "hooks.json").read_bytes() != source
    except OSError:
        return True


def plugin_needed() -> bool:
    """Whether the plugin is missing from agy, unreadable there, of another version than this one, or its
    hooks.json differs from this install's."""
    found = read_object(plugin_dir() / "plugin.json")
    return found is None or found.get("version") != PLUGIN_VERSION or hooks_differ()


def agy_run(args: list[str]) -> tuple[int, str]:
    """agy's command <args>, asked nothing: its exit status and the last line of its output. A command that
    cannot start or does not finish is a failure with the reason as that line."""
    try:
        result = subprocess.run(
            [agy_bin(), *args],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=PLUGIN_COMMAND_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return 1, f"it did not finish in {PLUGIN_COMMAND_TIMEOUT_SECONDS} seconds"
    except OSError as exc:
        return 1, str(exc)
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    return result.returncode, lines[-1] if lines else ""


def plugin_source() -> Path:
    """The plugin's folder in this install, which `bosun launch` names in BOSUN_INSTALL."""
    install = os.environ.get("BOSUN_INSTALL")
    if not install:
        raise SetupError("BOSUN_INSTALL is not set, so bosun does not know where its plugin for agy is")
    source = Path(install) / "agents" / "agy-plugin"
    if not (source / "plugin.json").is_file():
        raise SetupError(f"bosun's plugin for agy is not in {source}")
    return source


def install_plugin() -> None:
    """Install bosun's plugin into agy (an older one is uninstalled first); a SetupError says why not."""
    if shutil.which(agy_bin()) is None:
        raise SetupError(f"{agy_bin()} is not installed or not on PATH ({BIN_KEY})")
    source = plugin_source()
    if plugin_dir().exists():
        agy_run(["plugin", "uninstall", PLUGIN_NAME])  # an older version: what comes of it shows below
    code, last = agy_run(["plugin", "install", str(source)])
    if code != 0:
        raise SetupError(f"`{agy_bin()} plugin install` failed: {last}")
    if plugin_needed():
        raise SetupError(f"`{agy_bin()} plugin install` did not leave bosun's plugin in {plugin_dir()}")


def forget_empty_imports() -> None:
    """Remove agy's import record when its only key is `imports` and that holds none; a record with anything
    else in it, or another plugin's imports, stays."""
    manifest = AGY_CONFIG / "import_manifest.json"
    found = read_object(manifest)
    if found is not None and set(found) == {"imports"} and not found["imports"]:
        manifest.unlink(missing_ok=True)


def remove_plugin() -> None:
    """Take bosun's plugin out of agy and what its uninstall leaves behind. Nothing installed is nothing to
    undo, whatever agy says about it, and without agy its folder is removed here."""
    installed = plugin_dir().exists()
    if shutil.which(agy_bin()) is not None:
        code, last = agy_run(["plugin", "uninstall", PLUGIN_NAME])
        if code != 0 and installed:
            raise SetupError(f"`{agy_bin()} plugin uninstall {PLUGIN_NAME}` failed: {last}")
    shutil.rmtree(plugin_dir(), ignore_errors=True)
    shutil.rmtree(CLI_HOME / "plugin_data" / PLUGIN_NAME, ignore_errors=True)
    forget_empty_imports()


SETUP = AgentSetup("bosun's plugin in agy", plugin_needed, install_plugin, remove_plugin)


# ---- the login


def keychain_item() -> bool:
    """Whether the Keychain holds agy's login item. Asked without -w or -g, which would read the secret."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=CAPTURE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def onboarded() -> bool:
    done = read_object(CLI_HOME / "cache" / "onboarding.json")
    return done is not None and done.get("onboardingComplete") is True


def api_key_mode(env: Mapping[str, str] | None = None) -> bool:
    """Whether agy runs on a Gemini API key instead of a person's sign-in: `modelProvider` "gemini" in its
    settings.json and GEMINI_API_KEY in <env> (this process's by default), as its changelog says. agy then
    has no Remote Control: `--remote-control` makes it exit with code 2 at launch."""
    settings = read_object(CLI_HOME / "settings.json") or {}
    environment = os.environ if env is None else env
    return settings.get("modelProvider") == API_KEY_PROVIDER and bool(environment.get(API_KEY_VAR))


def logged_in() -> bool:
    """Whether agy has its login, its sign-in or a Gemini API key, and has been through its onboarding: a key
    skips the sign-in but not the first-run screens (1.5.30), at which an unattended window would wait for
    ever. Whether the login still works is only found out when it is used."""
    return onboarded() and (api_key_mode() or keychain_item())


def install_finding(agent_bin: str) -> tuple[str, str] | None:
    """Nothing in its install for bosun doctor to say."""
    del agent_bin
    return None


def let_through(agent_bin: str, dry_run: bool = False) -> list[str]:
    """No download mark to take off: no first launch of its programs from a window was seen held."""
    del agent_bin, dry_run
    return []


def advisor_pairing(advisor: str, model: str) -> str:
    """It has no advisor, so there is nothing to pair."""
    del advisor, model
    return ""


def ready() -> bool:
    """Whether agy is installed and logged in."""
    return shutil.which(agy_bin()) is not None and logged_in()


def cmd_launched(args: list[str]) -> int:
    if len(args) not in (2, 5, 6, 7):
        return USAGE
    launched(*args)
    return 0


def cmd_logged_in(_args: list[str]) -> int:
    return 0 if logged_in() else NOT_FOUND


def cmd_api_key(_args: list[str]) -> int:
    return 0 if api_key_mode() else NOT_FOUND


PROFILE = Profile(
    bin_key=BIN_KEY,
    flags_key="BOSUN_AGY_FLAGS",
    model_key="BOSUN_AGY_MODEL",
    names_sessions=False,
    statuses=frozenset({IDLE, BUSY, SHELL, WAITING}),
    remote_control=True,
    autocompact=False,
    subagents=False,
    state_files=(NAMES_FILE, NAMES_LOCK, STATUS_DIR),
    # the window's --log-file (lib/launch/agy.sh), and the agy-<window>-<date>-<n>.log agy rolls it over to
    log_files=("agy-*.log",),
    display_name="Antigravity",
    setup_preview=(
        (
            "One Antigravity (agy) session per repo, in its auto mode: a sandbox, and its reviewer deciding "
            "when something may go past it. bosun's plugin lets git, gh and bosun commands through."
        ),
        (
            "The orchestrator stays on Claude Code. Costs, context size and what you said in a window show "
            "less for Antigravity so far."
        ),
    ),
    setup_sessions="Antigravity, in auto mode",
    setup_note=(
        "Repo sessions run on Antigravity (agy) in its auto mode: a sandbox, and a reviewer that decides "
        "when something may go past it, and bosun's own plugin, which lets git, gh and bosun commands "
        "through. The orchestrator stays on Claude Code. Antigravity windows go without autocompact, "
        "per-task subagents and the context size and cost statistics, and a window starts only if it "
        "reaches no connector beyond its list: agy cannot be held to one."
    ),
    screen=SCREEN,
    asks=agy_asks.READER,
    connectors="connectors_agy",
    plugins="connectors_agy",
    hooks=HOOKS,
    prompts=agy_said.READER,
    setup=SETUP,
    update_args=("update",),
    records_only_launched=True,
)


def statuses() -> dict[str, dict[str, Any]]:
    """Every window's status file, by the window's name."""
    found: dict[str, dict[str, Any]] = {}
    for file in sorted((state_dir() / STATUS_DIR).glob("*.json")):
        data = read_object(file)
        if data is not None:
            found[file.stem] = data
    return found


COMMANDS: dict[str, Command] = {
    "hold-release": (None, lambda args: agy_hold.release_command(state_dir(), statuses(), args)),
    "logged-in": (0, cmd_logged_in),
    "api-key": (0, cmd_api_key),
    "launched": (None, cmd_launched),
    "resolve": (2, lambda args: emit(resolve(args[0], args[1]))),
    "live": (1, lambda args: emit(live_pid(args[0]))),
}


def main(argv: list[str]) -> int:
    return run_command(__doc__, COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
