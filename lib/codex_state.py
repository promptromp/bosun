#!/usr/bin/env python3
"""Everything bosun reads or writes in OpenAI Codex's own files, as lib/claude_state.py does for
Claude Code. Design: docs/design/harnesses.md.

Usage: codex_state.py trusted <dir>                  exit 0 if Codex trusts <dir>
       codex_state.py set-trust <dir> <true|false>   record that in its config.toml
       codex_state.py logged-in                      exit 0 if `codex login status` says so
       codex_state.py resolve <workdir> <name>       print the session bosun knows by <name> there
       codex_state.py live <session-id>              print the pid of a running Codex holding it
       codex_state.py launched <window> <pane> <socket>
                                                     record the tmux pane a launch runs Codex in

Exit status 3: not found.

A running Codex writes no record of itself, so `record` builds one in the shape of Claude Code's
~/.claude/sessions/<pid>.json, and everything that goes by a window's status works for both. What it
goes by, seen in Codex 0.166.0 and not a public API:
  - bosun starts Codex with --no-daemon, so the process itself holds its session file (its "rollout",
    $CODEX_HOME/sessions/YYYY/MM/DD/rollout-<time>-<id>.jsonl) open. Without that flag a shared daemon
    holds it (0.166.0; 0.174.0 showed the terminal's process holding it even with the daemon running).
    The automatic reviewer and subagents have rollouts of their own, so the main one is the one whose
    session_meta says it is a person's (persons_conversation): thread_source "user" with source "cli", or
    "vscode", which a terminal session says on a Mac whose Codex runs through its background server; source
    "cli" in a file from before thread_source. In 0.174.0 the reviewer's source is {"subagent": {"other":
    "guardian"}} (thread_source "guardian_review"), a subagent's {"subagent": {"thread_spawn": {...}}}
    ("subagent"), and `codex exec`'s "exec", with thread_source "user" too, so that field is never enough
    alone.
  - The file only appears with the first prompt, so `bosun launch` always gives a new session one, and
    like Claude Code's screens, a Codex with no session file is at a screen or still starting.
  - A turn is `task_started` to `task_complete` or `turn_aborted`. With the default flags nothing asks
    a person; in a mode that asks, the file stops at the call that asks and says nothing of the dialog, so a
    window bosun launched (which records its tmux pane, `launched`) reads waiting while its turn runs, a call
    has no output (or the default mode's question, answered at once, has no reply) and its pane shows a
    question; one it did not still reads busy (lib/codex_asks.py, lib/codex_questions.py, seen in 0.178.0;
    its screen reader, below, reads the question for `bosun send`).
  - What servers a window reaches: `codex mcp list --json` lists the MCP servers Codex would start in a
    folder (configured, a trusted project's and plugin ones; not the built-ins `codex_apps`, ChatGPT's
    connectors, and `codex_worktrees`, which stay on), each with its name and, for a stdio server, its
    environment in plain text, so `mcp_listing` keeps the names only, each once, and whether each is a URL's
    (a transport other than stdio). With
    `--disable plugins` it lists no plugin's server, so `mcp_servers` tells a plugin's servers from the
    configured ones by listing twice: nothing Codex prints names a server's plugin. A launch switches
    configured servers off with one `-c mcp_servers={<key>={enabled=false,<transport>},...}`, which merges
    into the configuration (0.174.0's terminal reads it without a trusted project's `.codex/config.toml`, so
    an entry needs a stand-in transport of the server's own kind, or the window stops: `invalid transport`),
    every plugin with `--disable plugins` (a plugin's server in that table stops Codex:
    `invalid transport`), and the connectors with `--disable apps` (lib/connectors_codex.py): one table,
    because Codex splits a `-c` path at every dot, quotes included, so `mcp_servers."a.b".enabled=false`
    makes it exit at start. Seen in the Mac VM (`tests/sandbox.sh mac live codex`) for a user's, a
    project's, a dotted and a local plugin's server.
  - A start waits at an "Update available" screen once Codex has seen a newer version of itself, so the
    launch passes `-c check_for_update_on_startup=false`.
  - Codex has no way to name a session from outside, so bosun keeps its own table of names, filled in by
    the program Codex runs when a turn ends (`bosun hook turn-end --harness codex`). That program also
    runs for Codex's hidden helpers, each with an id of its own (whose_conversation).
Seen in Codex 0.174.0 (the live suite's adopt-facts part, docs/design/harnesses.md#what-codex-0174-showed):
`resume --no-daemon` appends to the same file and keeps its first line, also one 0.166.0 wrote, and its
turn-end report lists the prompts from before the resume too; a fork is a new file whose first line names the
parent (forked_from_id), and its reports list the parent's prompts first; a subagent's turn reports under its
own id; every turn records thread_settings_applied before its request, and a resume's flags replace the last
settings (a read-only resume ran no command); a second writer (a resume without --no-daemon, the daemon
running) gets a "This conversation is open in another app" screen and writes nothing; a turn that
fails (a 401) still ends in task_complete, with an error and no reply, and runs no notify.
Also seen in 0.174.0 (the live VM, 2026-12-06): a shell command runs through code mode, in a second
program, codex-code-mode-host beside codex, started at the window's first command. Homebrew marks it as
downloaded, and macOS holds its first launch from a window of bosun's tmux server (a launchd job), most
likely for a prompt on the screen (seen in syspolicyd's log only). While it is held, every launch of the
file waits, and each shell call fails after about 40 s with "code-mode host timed out waiting for session
opening response". Opened once from an ssh shell first, it is let through, from the windows too. A new file
with a new mark is held again (a real brew upgrade not run); Codex's own installer marks nothing.
Seen in the VM, 2026-12-09 (probe 16): with the mark taken off first, a window's first launch of it starts at
once; taken off while a launch is held, too late; a marked codex itself, as a brew upgrade leaves it, is held
too, and so is codex-exec-server. So bosun launch takes the mark off Codex's programs before the window
starts, where codesign confirms Apple notarized them for codex's team (let_through, lib/download_marks.py),
and bosun doctor says when it cannot (install_finding).
A record's version is the program's that the process runs (running_version: lsof's txt file, its version from
its release folder or its own --version), never the session file's cli_version: the first line keeps the
version that started the conversation through every resume (a window resumed on 0.174.0 said 0.172.0, so
every bosun refresh restarted it).
Seen in Codex 0.177.3 (its source, and the live VM's windows and connectors parts, 61 passed, 0 failed, on
gpt-6.3-astra, 2026-12-12): 0.175.0 deprecated `-c` and keeps it only for a frozen list of legacy keys
(codex-rs/utils/cli/src/legacy_fields.rs; any other key is refused, in an inline table too). Every key a
launch passes is on it (sandbox_workspace_write's writable_roots and network_access,
check_for_update_on_startup, notify, model_reasoning_effort, mcp_servers.<name>'s enabled, command and url,
and features, which --disable writes), and using one prints nothing. The notify payload, SessionMeta and the
state database's migrations are as in 0.174.0. 0.176's manual approval review by default does not reach a
window, which --approve-for-me sets to auto_review.

Seen in Codex 0.179.0 (its source, tui/src/app/side_pane.rs, and a window on 2026-12-20): its sidebar (a
file it shows, in tabs) and its Command Center sit beside the conversation, behind a `│` drawn dim on every
row, so a row of the screen holds the conversation's text and then the sidebar's. The box and the questions
are read in the conversation's pane (screen_text.panes); read whole, a file's table beside the empty box was
taken for typed text. A sidebar with the keys takes a paste in its search, and says so only at its foot
(codex_keys_elsewhere).

Seen in Codex 0.180.0 (two windows' session files, 2026-12-30; said_before): a message to Codex is an
item_completed with a UserMessage, one of its own with an AgentMessage, and it also asks and tells through the
tools request_user_input_async and send_message_to_user_async while its turn goes on. A scheduled heartbeat is
a message wrapped in <heartbeat> (its source, not seen live), which who_said skips as it does every tag.
Seen in the same files (new_prompts): a compaction keeps my newest prompts up to a limit, the oldest of them
cut short, and drops the rest from the turn-end report's list; the session file keeps each whole, under its
own id.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_asks
import download_marks
import run_locked
from agent_files import (
    NOT_FOUND,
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
    TurnEnd,
    TurnReport,
    Whose,
    command_line,
    emit,
    holders_of,
    names_recording,
    never_rejects,
    plain_id,
    read_object,
    recorded_in,
    reversed_lines,
    run_command,
    write_atomically,
)
from codex_panes import others_without_keys
from redact import redact
from screen_text import NBSP, SGR, is_rule, panes, visible


CODEX_MARK = "\u203a"  # the input line's prompt mark
# A line at the bottom of each kind of question: an approval, the trust screen, and the screen of a
# conversation open in another app (0.174: its keys r, f and q, never Enter, and no box behind it).
CODEX_QUESTIONS = (
    "Press enter to confirm",
    "enter continue",
    "press R to continue here",
    "enter to submit answer",  # Plan mode's question (lib/codex_questions.py)
    "\u2303] skip",  # the default mode's question, opened
)
CODEX_QUESTION_LINES = 6  # how far up from the bottom of the screen it can be


# ---- the screen --------------------------------------------------------------------------------
# Codex's input box is the last line starting with its mark, down to the first blank line (0.166.0) or the
# rule under it (0.174.0 draws the box between two rules), and "Ask Codex to do anything" drawn dim when
# empty. It also shows its questions (approving a command, trusting a folder) with that same mark on the
# first choice, and pressing Enter there answers them, so send asks about those first. Its session file does
# not record them. A paste that is not a command does not come back as an unknown one.


def codex_typed_text(lines: list[str]) -> str | None:
    """The text in Codex's box, if this screen has one. A question (the trust screen, an approval) has none:
    its chosen option is drawn behind the same mark (CODEX_MARK, then `1. Trust and continue`), and it is
    no typed text. With a sidebar or the Command Center open beside the conversation (screen_text.panes),
    the box is read in the pane that holds it, the lowest on the screen, never with the sidebar's text."""
    if codex_question("\n".join(SGR.sub("", line) for line in lines)):
        return None
    boxes = [box for pane in panes(lines) if (box := box_in(pane)) is not None]
    return max(boxes)[1] if boxes else None


# 0.179's sidebar says at its foot how to give it the keys while the conversation has them ("⌃x s focus
# sidebar"); with them its foot names its own keys ("esc close · c copy path"), and a paste goes to its
# search. In a pane narrower than 100 columns the sidebar with the keys fills the screen, and so do Codex's
# other views (a search in it, the transcript): the box is drawn whenever it has the keys, so a screen without
# one (and no question) is one where a paste would go elsewhere. The live suite saw both: a paste into the
# sidebar's chooser opened a side chat, one into its find field searched the file. Which pane has the keys is
# lib/codex_panes.py's, which the phone's answers share.
KEYS_ELSEWHERE = (
    "a pane beside its input box (Codex's sidebar, Command Center or a side chat) may have the keys, so a "
    "paste could go there; nothing is pasted until that pane is closed, or says at its foot that it does not "
    "have them"
)
BOX_HIDDEN = (
    "its input box is not on the screen, so another view of Codex's (its sidebar filling the pane, a search, "
    "the transcript) has the keys and a paste would go there; nothing is pasted until the box is back"
)


def codex_keys_elsewhere(lines: list[str]) -> str | None:
    """Why a paste would not reach Codex's box on this screen, or None if it would. With panes side by side
    (screen_text.panes) the keys go to the pane that has the focus, which Codex shows only at the foot of a
    pane beside the conversation's: a paste goes ahead when exactly one pane holds a box and every other
    pane says it does not have the keys (codex_panes.others_without_keys). A screen with no box has another
    view on it (BOX_HIDDEN), unless it asks a question, whose answer is the question readers'."""
    split = panes(lines)
    holding = [pane for pane in split if box_in(pane) is not None]
    if not holding:
        return None if codex_question("\n".join(lines)) else BOX_HIDDEN
    if len(holding) == 1 and others_without_keys(split, split.index(holding[0])):
        return None
    return KEYS_ELSEWHERE


def box_in(lines: list[str]) -> tuple[int, str] | None:
    """Codex's box in <lines> (one pane): the row it starts at and its text; None if it has none."""
    start = next(
        (i for i in range(len(lines) - 1, -1, -1) if SGR.sub("", lines[i]).startswith(CODEX_MARK)),
        None,
    )
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if box_ends(lines[i])), len(lines))
    texts = [visible(line).replace(NBSP, " ") for line in lines[start:end]]
    texts[0] = texts[0].removeprefix(CODEX_MARK)
    return start, "\n".join(texts).strip()


def box_ends(line: str) -> bool:
    """Whether the box ends at <line>: a blank line (0.166.0), or the rule under it (0.174.0, whose status
    lines follow the rule with no blank line between)."""
    return not SGR.sub("", line).strip() or is_rule(line)


def codex_question(capture: str) -> bool:
    """Whether Codex is asking something on this screen: near the bottom of one of its panes
    (screen_text.panes), so that a sidebar's text neither hides a question in the conversation nor reads as
    one."""
    return any(asks_in(pane) for pane in panes(capture.splitlines()))


def asks_in(pane: list[str]) -> bool:
    """Whether a question's words are in the last CODEX_QUESTION_LINES lines of <pane> that are not blank."""
    lines = [line for line in pane if line.strip()]
    return any(question in line for line in lines[-CODEX_QUESTION_LINES:] for question in CODEX_QUESTIONS)


HARNESS = "codex"
HOME = Path.home()
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
CONFIG_FILE = CODEX_HOME / "config.toml"
SESSIONS_DIR = CODEX_HOME / "sessions"
BIN_KEY = "BOSUN_CODEX_BIN"  # the setting that names its command
NAMES_FILE = "codex-sessions.json"  # in bosun's state dir
NAMES_LOCK = "codex-sessions.lock"  # held while one writer reads and replaces it
LOCK_WAIT_SECONDS = 10.0  # how long bosun adopt's claim or --forget's unclaim waits for it
TURN_END_LOCK_WAIT_SECONDS = (
    2.0  # how long a turn's end waits, before it writes without it, as before the lock
)
# Whose a session is, by its first line (persons_conversation; harnesses.md, "What Codex 0.174 showed"):
PERSON_THREAD = "user"  # thread_source of a person's session; also `codex exec`'s, so never alone
PERSON_SOURCES = ("cli", "vscode")  # source of a person's: the terminal, or the background server's sessions
TERMINAL_SOURCE = (
    "cli"  # the source of a file from before thread_source, which only a terminal session counts by
)
# What a helper's session is, in words, by its thread_source, else its source.
HELPER_THREADS = {"guardian_review": "the automatic reviewer's", "subagent": "a subagent's"}
HELPER_SOURCES = {"exec": "`codex exec`'s"}
TURN_STARTED = "task_started"
TURN_ENDED = ("task_complete", "turn_aborted")
TURN_MARKER = re.compile(rb'"(task_started|task_complete|turn_aborted)"')
MODEL_FLAG = re.compile(r"(?:^|\s)(?:--model|-m)\s+(\S+)")
EFFORT_SETTING = re.compile(r'model_reasoning_effort="([a-z]+)"')
BOSUN_LAUNCHED = re.compile(
    r'"(?:codex-)?turn-end"'
)  # in bosun's notify= at launch (`codex-turn-end` before it was `turn-end`)
NAME_ARGUMENT = re.compile(r'"--conversation","([^"]+)"')  # in bosun's notify= at launch
WINDOW_ARGUMENT = re.compile(r'"--window","([^"]+)"')  # in bosun's notify= at launch
PANES_DIR = "codex"  # in bosun's state dir: <window>.json, the tmux pane bosun's launch runs Codex in
CAPTURE_TIMEOUT_SECONDS = 5
LOGIN_TIMEOUT_SECONDS = 30
# The most of a session file's first line read: its session_meta, some tens of KB. A file grows to hundreds of
# MB, and nothing here reads it whole (a line past this is no session_meta bosun can use).
META_LIMIT_BYTES = 4 << 20
LOOK_SECONDS = 10  # the most lsof, or a Codex program's --version, may take to say a window's version
CODEX_VERSION = re.compile(r"codex[\w-]* (\d+\.\d+\.\d+\S*)")  # `codex --version`: codex-cli 0.177.3
# A Codex program's folder that names its version, whole (as its --version says it, a pre-release's
# suffix too): the standalone install's releases/<version>-<target>/ (aarch64-apple-darwin,
# x86_64-unknown-linux-musl), Homebrew's Caskroom/codex/<version>/; the Codex app's own,
# releases/local-<hash>-<target>/, names none
RELEASE_FOLDER = re.compile(
    r"/releases/(\d+\.\d+\.\d+[^/]*?)-(?:aarch64|arm64|x86_64)-[^/]+/|/Caskroom/codex/(\d+\.\d+\.\d+[^/]*)/"
)
WRITER_LOCKS = "thread-writer-locks"  # in CODEX_HOME: <id>.lock while a process writes that session (0.174.0)
IDLE, BUSY, WAITING = "idle", "busy", "waiting"


def codex_bin() -> str:
    return os.environ.get(BIN_KEY) or HARNESS


@dataclass
class OpenFiles:
    """What a process holds open, as lsof lists it: its session files, and the program it runs (its first
    `txt` file, links resolved: not the name `ps` shows, ~/.local/bin/codex, a link an update has since
    pointed at another release)."""

    rollouts: list[Path] = field(default_factory=list)
    program: Path | None = None


def open_files(pids: Iterable[int | str]) -> dict[int, OpenFiles]:
    """What each of <pids> holds open, in one lsof call; a pid lsof does not list is not in it."""
    listed = ",".join(str(pid) for pid in pids)
    if not listed:
        return {}
    try:
        result = subprocess.run(
            ["lsof", "-p", listed, "-Fpfn"],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=LOOK_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return lsof_files(result.stdout)


def lsof_files(listing: str) -> dict[int, OpenFiles]:
    """lsof -Fpfn's <listing> (a `p` line per process, an `f` line per descriptor, an `n` line per name) as
    OpenFiles per pid."""
    rollouts = str(SESSIONS_DIR.resolve()) + "/"
    found: dict[int, OpenFiles] = {}
    files = OpenFiles()
    descriptor = ""
    for line in listing.splitlines():
        kind, value = line[:1], line[1:]
        if kind == "p":
            files = found.setdefault(int(value), OpenFiles())
        descriptor = value if kind == "f" else descriptor
        if kind != "n":
            continue
        if value.startswith(rollouts) and value.endswith(".jsonl"):
            files.rollouts.append(Path(value))
        elif descriptor == "txt" and files.program is None and value.startswith("/"):
            files.program = Path(value)
    return found


def held_rollouts(pids: Iterable[int | str]) -> dict[int, list[Path]]:
    """The session files each of <pids> holds open."""
    return {pid: files.rollouts for pid, files in open_files(pids).items() if files.rollouts}


def session_meta(rollout: Path) -> dict[str, Any]:
    """The first line of a session file, which says what the session is."""
    try:
        with rollout.open(errors="replace") as file:
            entry = json.loads(file.readline(META_LIMIT_BYTES))
    except (OSError, ValueError):
        return {}
    payload = entry.get("payload") if isinstance(entry, dict) else None
    return payload if isinstance(payload, dict) and entry.get("type") == "session_meta" else {}


def persons_conversation(meta: Mapping[str, Any]) -> bool:
    """Whether a session file whose first line says <meta> is a person's own conversation: from the terminal,
    or one Codex's background server ran, which says `vscode` (thread_source `user`, source `cli` or
    `vscode`); or, in a file from before thread_source, source `cli`. Never `codex exec`'s, whose
    thread_source is `user` too, nor a subagent's or the reviewer's, whose source is an object. The one rule
    for whose a session is: every reading of which session is a window's goes by it."""
    source, thread = meta.get("source"), meta.get("thread_source")
    if thread is None:
        return source == TERMINAL_SOURCE
    return thread == PERSON_THREAD and source in PERSON_SOURCES


def helper_kind(meta: Mapping[str, Any]) -> str:
    """What a session that is no person's is, in words: by its thread_source, else its source (a subagent's
    source is an object, {"subagent": {"other": "guardian"}} for the reviewer)."""
    known = HELPER_THREADS.get(str(meta.get("thread_source")))
    source = meta.get("source")
    spawned = source.get("subagent") if isinstance(source, dict) else None
    if not known and isinstance(spawned, dict):
        known = HELPER_THREADS["guardian_review" if spawned.get("other") == "guardian" else "subagent"]
    return (
        known or HELPER_SOURCES.get(str(source)) or f"a session of Codex's own (source {json.dumps(source)})"
    )


def main_rollout(rollouts: Iterable[Path]) -> Path | None:
    """The one of a process's session files that is a person's conversation: the window's, never its
    reviewer's or a subagent's, which the same process holds open."""
    return next((path for path in rollouts if persons_conversation(session_meta(path))), None)


def epoch_ms(timestamp: object) -> int | None:
    try:
        return int(datetime.fromisoformat(str(timestamp)).timestamp() * 1000)
    except ValueError:
        return None


def last_turn_entry(rollout: Path) -> dict[str, Any] | None:
    """The latest entry of <rollout> that begins or ends a turn."""
    for line in reversed_lines(rollout):
        if TURN_MARKER.search(line) is None:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        kind = (entry.get("payload") or {}).get("type") if isinstance(entry, dict) else None
        if kind == TURN_STARTED or kind in TURN_ENDED:
            return dict(entry)
    return None


def turn_state(rollout: Path) -> tuple[str, int | None]:
    """Whether a turn is running in <rollout> (idle or busy), and since when, epoch milliseconds."""
    entry = last_turn_entry(rollout)
    if entry is None:
        return IDLE, None
    status = BUSY if entry["payload"]["type"] == TURN_STARTED else IDLE
    return status, epoch_ms(entry.get("timestamp"))


def failed_turn(entry: Mapping[str, Any]) -> FailedTurn | None:
    """The last turn of the running session in <entry>, when it ended with an error: `task_complete` with
    `error` set, {"message", "codex_error_info"} (docs/design/harnesses.md)."""
    ended = last_turn_entry(Path(str(entry.get("transcript"))))
    error = ended["payload"].get("error") if ended else None
    at = epoch_ms(ended.get("timestamp")) if ended else None
    if not error or at is None:
        return None
    text = error.get("message") if isinstance(error, dict) else error
    return FailedTurn(datetime.fromtimestamp(at / 1000, UTC), redact(str(text or "")))


def program_version(program: Path) -> str | None:
    """The version of the Codex <program> file: from its folder where that names it (the standalone
    install's releases/<version>-<target>/bin/codex, Homebrew's Caskroom/codex/<version>/), else what it
    says to --version ("codex-cli 0.177.3", as lib/harnesses/codex.sh reads it); None when neither says,
    as for an interpreter that runs a script standing in for Codex (the smoke suite's)."""
    named = RELEASE_FOLDER.search(str(program))
    if named:
        return named.group(1) or named.group(2)
    try:
        result = subprocess.run(
            [str(program), "--version"],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=LOOK_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    said = CODEX_VERSION.match(result.stdout)
    return said.group(1) if result.returncode == 0 and said else None


def running_version(program: Path | None, meta: Mapping[str, Any]) -> str | None:
    """The version of Codex the process runs: program_version of its <program>. Not the session file's
    cli_version, which its first line keeps from the release that started the conversation, through every
    resume since: a window adopted from the Codex app's 0.172.0 and resumed on 0.174.0 said 0.172.0, so every
    `bosun refresh` took it for outdated and restarted it. That is only the answer when the program cannot be
    read (lsof gone)."""
    version = program_version(program) if program else None
    return version or meta.get("cli_version")


def build_record(pid: int | str, rollout: Path, program: Path | None) -> dict[str, Any]:
    meta = session_meta(rollout)
    status, since = turn_state(rollout)
    line = command_line(pid)
    name = NAME_ARGUMENT.search(line)
    window = WINDOW_ARGUMENT.search(line)
    return {
        "pid": int(pid),
        "sessionId": meta.get("id"),
        "name": name.group(1) if name else None,
        "status": status,
        "statusUpdatedAt": since,
        "version": running_version(program, meta),
        "cwd": meta.get("cwd"),
        "transcript": str(rollout),
        **(asking(rollout, window.group(1)) if status == BUSY and window else {}),
    }


# ---- the window's pane, and what it asks there (lib/codex_asks.py)


def pane_path(window: str) -> Path:
    return names_path().parent / PANES_DIR / f"{window}.json"


def launched(window: str, pane: str, socket: str) -> None:
    """A launch of the window <window> in tmux pane <pane> of the server at <socket>; both empty outside tmux,
    where its screen is never looked at. The last launch's pane goes with it either way."""
    if "/" in window or window in ("", ".", ".."):
        raise ValueError(f"no window name: {window!r}")
    where = {"pane": pane, "socket": socket} if pane and socket else {}
    path = pane_path(window)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(where))


def capture_pane(socket: str, pane: str) -> str | None:
    """The screen of tmux pane <pane>, its text alone; None if it could not be read."""
    try:
        result = subprocess.run(
            ["tmux", "-S", socket, "capture-pane", "-p", "-t", pane],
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


def window_screen(window: str) -> str | None:
    """The screen of the pane bosun's launch recorded for <window>; None without one."""
    where = read_object(pane_path(window)) if "/" not in window else None
    socket, pane = (where or {}).get("socket"), (where or {}).get("pane")
    return capture_pane(socket, pane) if isinstance(socket, str) and isinstance(pane, str) else None


def asking(rollout: Path, window: str) -> dict[str, Any]:
    """What a busy window's record says besides: waiting, since its last unanswered call, while a call of its
    turn has no output and its pane shows a question (no file records one), and the command that question asks
    about when it is one call's (codex_asks.asked); nothing otherwise. The pane is looked at only while a call
    waits for its output."""
    turn = codex_asks.read_turn(rollout)
    screen = window_screen(window) if turn.pending or turn.questions else None
    if not screen:
        return {}
    fields = codex_asks.asked_fields(screen, turn)
    if not fields and not codex_question(screen):
        return {}
    times = [call.at for call in turn.pending] + [question.at for question in turn.questions]
    since = max((at for at in times if at), default=None)
    return {"status": WAITING, "statusUpdatedAt": since, **fields}


def record(pid: int | str) -> dict[str, Any] | None:
    """A running Codex's session, in the shape of Claude Code's running-session record."""
    if not str(pid).isdigit():
        return None
    files = open_files([pid]).get(int(pid), OpenFiles())
    rollout = main_rollout(files.rollouts)
    return build_record(pid, rollout, files.program) if rollout else None


def is_stale(_entry: dict[str, Any]) -> bool:
    """Never: a record of a running Codex is built from the rollout file the running process holds open."""
    return False


def session_transcript(_entry: dict[str, Any]) -> Path | None:
    """None: bosun does not read my prompts out of Codex's files to check a quote of my words in them
    (PROFILE.verifies_quotes is false)."""
    return None


def received(_entry: dict[str, Any], _text: str, _since: datetime) -> bool:
    """Never known: bosun reads no Codex transcript to see a message queued while a turn ran, so `bosun send`
    goes by the input line alone."""
    return False


def describe(pid: str) -> dict[str, Any] | None:
    """What `bosun sessions` shows of a running Codex: all of its record."""
    return record(pid)


def registered(pids: Iterable[str]) -> str | None:
    """The first of <pids> that is a Codex with a session."""
    numeric = [pid for pid in pids if pid.isdigit()]
    held = held_rollouts(numeric)
    return next((pid for pid in numeric if main_rollout(held.get(int(pid), []))), None)


def running() -> Iterator[dict[str, Any]]:
    """The records of every Codex running on this machine."""
    result = subprocess.run(
        ["ps", "-Ao", "pid=,command="],
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
    )
    pids = [line.split(None, 1)[0] for line in result.stdout.splitlines() if HARNESS in line]
    for pid, files in open_files(pids).items():
        rollout = main_rollout(files.rollouts)
        if rollout:
            yield build_record(pid, rollout, files.program)


def live_pid(session_id: str) -> int | None:
    return next((int(entry["pid"]) for entry in running() if entry["sessionId"] == session_id), None)


def live_status(name: str) -> str | None:
    return next((str(entry["status"]) for entry in running() if entry["name"] == name), None)


def launch_settings(pid: str) -> LaunchSettings:
    """The model and effort a running Codex was launched with, read from its command line; and whether
    bosun launched it, which only bosun's notify= says."""
    command = command_line(pid)
    model = MODEL_FLAG.search(command)
    effort = EFFORT_SETTING.search(command)
    return LaunchSettings(
        model.group(1) if model else None,
        effort.group(1) if effort else None,
        BOSUN_LAUNCHED.search(command) is not None,
    )


def conversation_size(pid: str) -> int | None:
    """How large the conversation in the running Codex <pid> was at its last reply."""
    entry = record(pid)
    if entry is None:
        return None
    for line in reversed_lines(Path(entry["transcript"])):
        if b'"token_count"' not in line:
            continue
        try:
            usage = json.loads(line)["payload"]["info"]["last_token_usage"]
        except (ValueError, KeyError, TypeError):
            continue
        return int(usage["total_tokens"]) if isinstance(usage, dict) and "total_tokens" in usage else None
    return None


# --- folder trust: `[projects."<dir>"]` in config.toml, which Codex itself writes in this form


def trust_header(directory: str) -> str:
    return f"[projects.{json.dumps(os.path.realpath(directory))}]"


def trust_recorded(directory: str) -> bool | None:
    """Whether config.toml marks <directory> as trusted; None if the file is there but cannot be read."""
    if not CONFIG_FILE.exists():
        return False
    try:
        projects = tomllib.loads(CONFIG_FILE.read_text()).get("projects", {})
    except (OSError, ValueError):
        return None
    if not isinstance(projects, dict):
        return None
    entry = projects.get(os.path.realpath(directory), {})
    return isinstance(entry, dict) and entry.get("trust_level") == "trusted"


def trusted(directory: str) -> bool:
    return trust_recorded(directory) is True


def without_section(text: str, header: str) -> str:
    """<text> without the TOML table <header>, whatever else it holds left as it was."""
    kept: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if line.strip() == header:
            inside = True
        elif inside and line.lstrip().startswith("["):
            inside = False
        if not inside:
            kept.append(line)
    return "".join(kept)


def set_trust(directory: str, trust: bool) -> None:
    try:
        text = CONFIG_FILE.read_text()
    except OSError:
        text = ""
    header = trust_header(directory)
    text = without_section(text, header)
    if trust:
        separator = "\n" if text and not text.endswith("\n\n") else ""
        text += f'{separator}{header}\ntrust_level = "trusted"\n'
    write_atomically(CONFIG_FILE, text)


def logged_in() -> bool:
    """What Codex says. For an API key that only means there is one: it is checked when first used."""
    try:
        result = subprocess.run(
            [codex_bin(), "login", "status"],
            check=False,
            stdin=subprocess.DEVNULL,  # an answer, never a conversation: no terminal as its input
            capture_output=True,
            timeout=LOGIN_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


class CodexListError(RuntimeError):
    """`codex mcp list --json` gave no answer to read."""


MCP_LIST_TIMEOUT_SECONDS = 30.0


def mcp_server_names(
    codex_bin: str,
    timeout: float = MCP_LIST_TIMEOUT_SECONDS,
    cwd: Path | None = None,
    *,
    plugins: bool = True,
) -> list[str]:
    """The name of each MCP server Codex would start in <cwd> (default: this folder; configured, a
    trusted project's or, unless <plugins> is False (`--disable plugins`), a plugin's; never its
    built-ins), each once."""
    return list(dict.fromkeys(entry.name for entry in mcp_listing(codex_bin, timeout, cwd, plugins=plugins)))


@dataclass(frozen=True)
class Listed:
    """A server of Codex's listing, as far as bosun keeps it: its name, and whether Codex reaches it by
    a URL (else by a command). Nothing else of the listing is kept: a stdio server's entry holds its
    environment, secrets included, and a URL or a command line can hold a key."""

    name: str
    by_url: bool = False


def mcp_listing(
    codex_bin: str,
    timeout: float = MCP_LIST_TIMEOUT_SECONDS,
    cwd: Path | None = None,
    *,
    plugins: bool = True,
) -> list[Listed]:
    """Each server of `codex mcp list --json` in <cwd>, as mcp_server_names says, as a Listed."""
    switch = [] if plugins else ["--disable", "plugins"]
    try:
        result = subprocess.run(
            [codex_bin, *switch, "mcp", "list", "--json"],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CodexListError(f"timed out after {timeout:g}s") from exc
    except OSError as exc:
        raise CodexListError(f"could not run {codex_bin}: {exc.strerror or exc}") from exc
    if result.returncode != 0:
        raise CodexListError(f"exited {result.returncode}")
    return listed(result.stdout)


@dataclass(frozen=True)
class McpServers:
    """The servers a Codex window would start, by how a launch switches one off: <configured>, an
    `mcp_servers` table each (in `config.toml`, a trusted project's or a profile's), by name in
    `-c mcp_servers={...}`; <plugins>, a plugin's each, only all at once (`--disable plugins`), since
    nothing Codex prints says which plugin a server comes from."""

    configured: tuple[str, ...] = ()
    plugins: tuple[str, ...] = ()
    by_url: tuple[str, ...] = ()  # of <configured>, those Codex reaches by a URL (switched off by one)


def mcp_servers(
    codex_bin: str, timeout: float = MCP_LIST_TIMEOUT_SECONDS, cwd: Path | None = None
) -> McpServers:
    """Codex's listing twice, with plugins and without: a server only in the first is a plugin's."""
    every = mcp_server_names(codex_bin, timeout, cwd)
    configured = mcp_listing(codex_bin, timeout, cwd, plugins=False)
    names = list(dict.fromkeys(entry.name for entry in configured))
    return McpServers(
        tuple(names),
        tuple(name for name in every if name not in names),
        tuple(dict.fromkeys(entry.name for entry in configured if entry.by_url)),
    )


STDIO = "stdio"  # the transport type of a server Codex starts by a command; any other type is a URL's


def listed(text: str) -> list[Listed]:
    try:
        entries = json.loads(text)
    except ValueError:
        raise CodexListError("its output is not JSON") from None
    if not isinstance(entries, list):
        raise CodexListError("its output is not a list")
    names = [entry.get("name") if isinstance(entry, dict) else None for entry in entries]
    if not all(isinstance(name, str) and name for name in names):
        raise CodexListError("a server in it has no name")
    return [Listed(str(entry["name"]), reached_by_url(entry)) for entry in entries]


def reached_by_url(entry: dict[str, Any]) -> bool:
    """Whether a listed server is a URL's, by its transport's type (none: taken for a command's)."""
    transport = entry.get("transport")
    kind = transport.get("type") if isinstance(transport, dict) else None
    return isinstance(kind, str) and kind != STDIO


def advisor_pairing(advisor: str, model: str) -> str:
    """It has no advisor, so there is nothing to pair."""
    del advisor, model
    return ""


# Codex 0.174 runs a window's shell commands in this program beside codex, started at its first command. A
# download mark (Homebrew's cask sets it on every file) makes macOS hold the first launch of a program when a
# window of bosun's tmux server makes it, most likely for a prompt on the screen, and every command then fails
# (docs/design/harnesses.md#the-code-mode-hosts-first-launch). Codex's own installer leaves only
# com.apple.provenance, which holds nothing. bosun launch takes the mark off where codesign confirms Apple
# notarized the program for codex's own team (let_through, lib/download_marks.py), unless
# BOSUN_CLEAR_DOWNLOAD_MARKS is 0.
CODE_MODE_HOST = "codex-code-mode-host"
QUARANTINE = download_marks.QUARANTINE


def codex_programs(codex: Path) -> list[Path]:
    """Codex's own programs: <codex> and the codex-* programs beside it (0.174: codex-code-mode-host and
    codex-exec-server), never anything else in its folder."""
    return sorted(
        path
        for path in codex.parent.iterdir()
        if (path.name == codex.name or path.name.startswith("codex-"))
        and path.is_file()
        and not path.is_symlink()
        and os.access(path, os.X_OK)
    )


def let_through(agent_bin: str, dry_run: bool = False) -> list[str]:
    """What bosun launch does before a Codex window starts: the download mark taken off each of Codex's
    programs that codesign confirms Apple notarized for the team that signed codex, so that neither codex nor
    its code-mode host waits at its first launch from the window (a fresh install, and every Homebrew upgrade,
    whose files are new). A line per marked program, saying what came of it; nothing when none is marked.
    <dry_run>: what it would do, changing nothing."""
    codex = download_marks.installed(agent_bin)
    if codex is None:
        return []
    return download_marks.let_through(codex, codex_programs(codex), dry_run=dry_run)


HOST_WORDS = download_marks.Wording(
    program="Codex's code-mode host",
    window="Codex window",
    signer="codex",
    held="if it was never opened, a Codex window's first command waits for a prompt on the screen, and every "
    "command fails with 'code-mode host timed out'. Have Codex run one command in your terminal "
    f'(codex "run: echo ok") and answer macOS if it asks, or take the mark off yourself: '
    f"xattr -d {QUARANTINE} {{path}}",
)


def install_finding(agent_bin: str) -> tuple[str, str] | None:
    """What bosun doctor says of the code-mode host beside <agent_bin> (resolved through its links), as
    download_marks.finding has it. None: no host there (Codex before 0.174, or not installed)."""
    codex = download_marks.installed(agent_bin)
    if codex is None:
        return None
    host = codex.parent / CODE_MODE_HOST
    return download_marks.finding(host, codex, HOST_WORDS) if host.is_file() else None


def ready() -> bool:
    """Whether Codex is installed and logged in."""
    return shutil.which(codex_bin()) is not None and logged_in()


# --- the names bosun knows sessions by


def names_path() -> Path:
    state_dir = os.environ.get("BOSUN_STATE_DIR") or HOME / ".local" / "state" / "bosun"
    return Path(state_dir) / NAMES_FILE


def known_names() -> dict[str, Any]:
    return read_object(names_path()) or {}


def new_prompts(name: str, session_id: str, prompts: list[str]) -> tuple[list[str], str]:
    """The prompts not seen in an earlier report, and the id of the newest one, for the next (remember).
    <prompts>, the report's list, is what Codex still has in its history: a compaction drops the oldest once
    they pass a limit, so counting them loses new ones. The session file keeps every prompt under an id of
    its own, so the new ones are those after the last id seen; without it (counted_prompts), they are
    counted."""
    entry = known_names().get(name)
    known = entry if isinstance(entry, dict) and entry.get("id") == session_id else {}
    last = str(known.get("last") or "")
    since = prompts_since(session_id, last) if last else None
    if since is None:
        return counted_prompts(known.get("prompts"), prompts), id_of_prompt(session_id, prompts)
    return [one.text for one in since], since[-1].id if since else last


def counted_prompts(seen: object, prompts: list[str]) -> list[str]:
    """Which of <prompts> are new when <seen> were listed before. Not knowing the session yet (the table was
    lost, or it just started), or with fewer listed now, only the last one can be taken for new."""
    if not isinstance(seen, int) or seen > len(prompts):
        seen = max(len(prompts) - 1, 0)
    return prompts[seen:]


# ---- what a prompt I typed answers (PromptReader) ------------------------------------------------

SPOKEN = re.compile(rb'"(?:UserMessage|AgentMessage|request_user_input\w*|send_message_to_user\w*)"')
QUESTION_TOOL = "request_user_input"  # and request_user_input_async, whose question stays open while I type
MESSAGE_TOOL = "send_message_to_user"
# an answer to a question, which Codex records as a message of mine
QUESTION_REPLY = "<send_user_message_question_reply>"


@dataclass(frozen=True)
class Spoken:
    """One thing said in a session, by me or to me."""

    mine: bool
    text: str
    asked: bool = False  # Codex's question tool
    at: datetime | None = None
    id: str = ""  # a message's own, "" for a call or a record without one


def told(call: Mapping[str, Any]) -> Spoken | None:
    """What a tool call says to me, None for any other tool's."""
    name = str(call.get("name"))
    if not name.startswith((QUESTION_TOOL, MESSAGE_TOOL)):
        return None
    return Spoken(False, str(call.get("arguments") or ""), name.startswith(QUESTION_TOOL))


def spoken(line: bytes) -> Spoken | None:
    """What <line> of a session file says, None for any other record."""
    if SPOKEN.search(line) is None:
        return None
    try:
        entry = json.loads(line)
        payload = entry["payload"]
        if payload.get("type") == "function_call":
            return told(payload)
        item = payload["item"] if payload.get("type") == "item_completed" else {}
        if item.get("type") not in ("UserMessage", "AgentMessage"):
            return None
        text = "".join(str(part.get("text") or "") for part in item["content"])
        at = datetime.fromisoformat(entry["timestamp"])
        return Spoken(item["type"] == "UserMessage", text, at=at, id=str(item.get("id") or ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def message_of(everything: Iterable[Spoken], text: str) -> Spoken | None:
    """My newest message in <everything>, newest first, that is <text> and nothing more."""
    return next((one for one in everything if one.mine and one.text.strip() == text), None)


def my_prompts(session_id: str) -> Iterator[Spoken]:
    """What I said in <session_id>, newest first, from its session file; nothing without one."""
    rollout = rollout_of(session_id)
    for line in reversed_lines(rollout) if rollout else ():
        one = spoken(line) if b'"UserMessage"' in line else None
        if one is not None and one.mine:
            yield one


def prompts_since(session_id: str, last: str) -> list[Spoken] | None:
    """What I said in <session_id> after the prompt whose id is <last>, oldest first; None if its session file
    does not have that prompt or cannot be read."""
    since: list[Spoken] = []
    try:
        for one in my_prompts(session_id):
            if one.id == last:
                return since[::-1]
            since.append(one)
    except OSError:
        pass
    return None


def id_of_prompt(session_id: str, prompts: list[str]) -> str:
    """The id of the last of <prompts> in <session_id>'s file, "" if it is not there. Not simply the newest
    there: one typed since the report is still to come."""
    try:
        found = message_of(my_prompts(session_id), prompts[-1].strip()) if prompts else None
    except OSError:
        return ""
    return found.id if found else ""


def since_mine(earlier: Iterable[Spoken]) -> list[Spoken]:
    """What Codex said in <earlier>, newest first, back to my last message that is no answer to a question."""
    said: list[Spoken] = []
    for one in earlier:
        if not one.mine:
            said.append(one)
        elif said and not one.text.startswith(QUESTION_REPLY):
            break
    return said


def said_before(prompt: GivenPrompt) -> SaidBefore | None:
    """What Codex had said before <prompt> (PromptReader.before): everything since my message before it, its
    comments and questions too, since a question can stay open behind them. The prompt is found by its whole
    text, the newest such message: Codex reports it only when its turn ends, after the replies to it. A
    session file of 550 MB took 3 s to read through from its end; the hook reads in the background."""
    rollout = rollout_of(prompt.session)
    if rollout is None:
        return None
    try:
        everything = (one for one in map(spoken, reversed_lines(rollout)) if one is not None)
        given = message_of(everything, prompt.text.strip())
        if given is None:
            return None
        said = since_mine(everything)
    except OSError:
        return None
    return SaidBefore("\n".join(one.text for one in reversed(said)), any(one.asked for one in said), given.at)


def take_lock(fd: int, wait: float) -> bool:
    """Whether <fd>'s file is locked, waiting up to <wait> seconds for the one holding it."""
    return run_locked.lock(fd, wait)


@contextlib.contextmanager
def names_locked(wait: float) -> Iterator[bool]:
    """The table's lock, waited for up to <wait> seconds: whether it was had. Every writer reads the table
    under it, so that a claim and another window's turn end never lose each other's entry."""
    path = names_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(NAMES_LOCK).open("a") as lock:
        yield take_lock(lock.fileno(), wait)


def write_names(names: Mapping[str, Any]) -> None:
    write_atomically(names_path(), json.dumps(names, indent=1))


def remember(name: str, session_id: str, workdir: str, prompts: int, last: str = "") -> None:
    """Record <name> as <session_id> with <prompts> listed, the newest seen being <last>, at a turn's end:
    under the table's lock, but never failing for it: past TURN_END_LOCK_WAIT_SECONDS it writes without it, as
    before the lock, and says so (the hook's log)."""
    with names_locked(TURN_END_LOCK_WAIT_SECONDS) as locked:
        if not locked:
            print(f"warning: {NAMES_LOCK} stayed taken; {name} recorded without it", file=sys.stderr)
        names = known_names()
        entry = {"id": session_id, "cwd": os.path.realpath(workdir), "prompts": prompts}
        names[name] = entry | ({"last": last} if last else {})
        write_names(names)


def rollout_of(session_id: str) -> Path | None:
    """The session file of <session_id>, if Codex has one."""
    if not plain_id(session_id):
        return None
    return next(SESSIONS_DIR.glob(f"*/*/*/rollout-*-{session_id}.jsonl"), None)


def rollout_exists(session_id: str) -> bool:
    return rollout_of(session_id) is not None


def whose_conversation(session_id: str) -> Conversation:
    """Whose <session_id> is, by its file's first line (persons_conversation). Codex also reports the end of
    a turn for its helpers from the same process: the one that writes a session's title has no file at all,
    the reviewer's and a subagent's say what they are."""
    rollout = rollout_of(session_id)
    return whose_by(session_meta(rollout)) if rollout else Conversation(Whose.MISSING)


def whose_by(meta: Mapping[str, Any]) -> Conversation:
    """Whose a session whose file's first line says <meta> is (persons_conversation), and what it is if not a
    person's."""
    if persons_conversation(meta):
        return Conversation(Whose.PERSON)
    return Conversation(Whose.HELPER, helper_kind(meta))


CLOSE = "/quit in the Codex that has it open (a terminal, or an editor's Codex)"


def find_conversation(session_id: str) -> Found:
    """What `bosun adopt` asks of a conversation: whose it is and the folder it was started in (both from its
    file's first line alone), and the processes holding its file now (lsof on the file, so also a process
    whose command line does not say codex). Its file is never read further: it grows to hundreds of MB."""
    rollout = rollout_of(session_id)
    if rollout is None:
        return Found(Conversation(Whose.MISSING))
    meta = session_meta(rollout)
    notes = []
    if (CODEX_HOME / WRITER_LOCKS / f"{session_id}.lock").exists():
        notes.append(f"Codex marks it as being written ({WRITER_LOCKS}/{session_id}.lock is there)")
    if meta.get("forked_from_id"):
        notes.append(f"a fork of {meta['forked_from_id']}")
    return Found(
        whose_by(meta),
        folder=str(meta.get("cwd") or ""),
        file=str(rollout),
        holders=holders_of(rollout),
        close=CLOSE,
        notes=tuple(notes),
    )


def claim(name: str, _window: str, session_id: str, folder: str) -> None:
    """Record <session_id> as the conversation bosun knows by <name> in <folder>, for `bosun adopt`: with no
    `prompts` or `last`, so that the first turn's report takes only its last prompt for new (new_prompts),
    never the conversation's earlier ones as things just said. Its turn-end hook keeps the entry from then
    on."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        names[name] = {"id": session_id, "cwd": os.path.realpath(folder)}
        write_names(names)


def busy() -> TimeoutError:
    return TimeoutError(f"{NAMES_LOCK} stayed taken for {LOCK_WAIT_SECONDS:g} s (a turn ending): try again")


def on_record(name: str) -> Recorded | None:
    return recorded_in(known_names(), name)


def names_of(session_id: str) -> tuple[str, ...]:
    return names_recording(known_names(), session_id)


def restore(name: str, entry: Mapping[str, Any]) -> None:
    """<entry> back under <name>, as the table had it (its `prompts` too: no earlier prompt reads as new)."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        names[name] = dict(entry)
        write_names(names)


def unclaim(name: str, session_id: str) -> bool:
    """Take <name>'s entry out of the table, when it records <session_id>; False when it does not."""
    with names_locked(LOCK_WAIT_SECONDS) as locked:
        if not locked:
            raise busy()
        names = known_names()
        found = recorded_in(names, name)
        if found is None or found.id != session_id:
            return False
        del names[name]
        write_names(names)
        return True


def resolve(workdir: str, name: str) -> str | None:
    entry = known_names().get(name)
    if not isinstance(entry, dict) or entry.get("cwd") != os.path.realpath(workdir):
        return None
    session_id = str(entry.get("id") or "")
    return session_id if session_id and rollout_exists(session_id) else None


def keep(_window: str, _workdir: str, _name: str, _session_id: str, _dry_run: bool = False) -> bool:
    """Nothing to keep: Codex's table is filled by its own turn-end hook, also in a window an older bosun
    launched."""
    return False


def adopt(_window: str, _workdir: str, _name: str, _dry_run: bool = False) -> str | None:
    """Nothing to adopt: Codex's table is filled by its own turn-end hook."""
    return None


def turn_report(conversation: str, payload: Mapping[str, Any]) -> TurnReport | str:
    """What Codex's report at the end of a turn says about <conversation>'s session, or why it is
    ignored: it is also the report of a hidden helper, which is no one's session."""
    session_id = str(payload.get("thread-id") or "")
    whose = whose_conversation(session_id)
    if not whose.persons:
        what = f" ({whose.what})" if whose.what else ""
        return f"ignored: {session_id or 'no id'} is one of Codex's helpers{what}, not {conversation}"
    prompts = [str(text) for text in payload.get("input-messages") or []]
    new, last = new_prompts(conversation, session_id, prompts)
    return TurnReport(session_id, str(payload.get("cwd") or ""), len(prompts), tuple(new), last)


PROFILE = Profile(
    bin_key=BIN_KEY,
    flags_key="BOSUN_CODEX_FLAGS",
    model_key="BOSUN_CODEX_MODEL",
    reads_worktrees_folder=True,  # a writable root (codex_args, lib/launch/codex.sh)
    names_sessions=False,
    statuses=frozenset({"idle", "busy", "waiting"}),
    remote_control=False,
    autocompact=False,
    subagents=False,
    state_files=(NAMES_FILE, NAMES_LOCK, PANES_DIR),
    display_name="Codex",
    setup_preview=(
        (
            "One Codex session per repo, in its sandbox, with its reviewer deciding when something may go "
            "past it."
        ),
        (
            "The orchestrator stays on Claude Code. Costs and what you said in a window show less for Codex "
            "so far."
        ),
    ),
    setup_sessions="Codex, with its automatic reviewer",
    setup_note=(
        "Repo sessions run on Codex with its automatic reviewer (BOSUN_CODEX_FLAGS): a sandbox, and a safety "
        "check that decides when something may go past it, with no prompts. The orchestrator stays on "
        "Claude Code."
    ),
    screen=Screen(
        codex_typed_text,
        codex_question,
        never_rejects,
        codex_keys_elsewhere,
        codex_asks.permission_asks,
    ),
    asks=codex_asks.READER,
    connectors="connectors_codex",
    plugins="connectors_codex",
    prompts=PromptReader(said_before),
    turn_end=TurnEnd(turn_report, remember, legacy_event="codex-turn-end"),
)


# --- what `bosun init` recommends from


def rollout_turns(rollout: Path, since: datetime) -> Iterator[tuple[str, datetime]]:
    meta = session_meta(rollout)
    cwd = meta.get("cwd")
    if not persons_conversation(meta) or not cwd:
        return
    with rollout.open(errors="replace") as file:
        for line in file:
            if f'"{TURN_STARTED}"' not in line:
                continue
            try:
                at = datetime.fromisoformat(json.loads(line)["timestamp"])
            except (ValueError, KeyError, TypeError):
                continue
            if at >= since:
                yield str(cwd), at


def prompt_history(since: datetime) -> Iterator[tuple[str, datetime]]:
    """Where and when someone gave Codex a prompt since <since>, never what: each turn in a terminal
    session starts with one, as claude_state.prompt_history does for Claude Code."""
    for rollout in SESSIONS_DIR.glob("*/*/*/rollout-*.jsonl"):
        try:
            if rollout.stat().st_mtime >= since.timestamp():
                yield from rollout_turns(rollout, since)
        except OSError:
            continue  # vanished or unreadable


def cmd_launched(args: list[str]) -> int:
    launched(args[0], args[1], args[2])
    return 0


def cmd_logged_in(_args: list[str]) -> int:
    return 0 if logged_in() else NOT_FOUND


def cmd_set_trust(args: list[str]) -> int:
    set_trust(args[0], args[1] == "true")
    return 0


COMMANDS: dict[str, Command] = {
    "trusted": (1, lambda args: 0 if trusted(args[0]) else NOT_FOUND),
    "set-trust": (2, cmd_set_trust),
    "logged-in": (0, cmd_logged_in),
    "resolve": (2, lambda args: emit(resolve(args[0], args[1]))),
    "live": (1, lambda args: emit(live_pid(args[0]))),
    "launched": (3, cmd_launched),
}


def main(argv: list[str]) -> int:
    return run_command(__doc__, COMMANDS, argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
