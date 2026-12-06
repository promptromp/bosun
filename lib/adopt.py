#!/usr/bin/env python3
"""`bosun adopt`: a conversation bosun did not start, recorded as a window's (design:
docs/design/projects.md, "Stage A2"). It starts nothing. libexec/bosun-adopt reads the config and the window
list, holds the windows lock and calls this with what it found; this asks the window's agent through the agent
table (lib/agent_state.py: find_conversation, claim, on_record, unclaim), never an agent by name, and keeps
the adoption record (lib/adoption.py). With --add it also writes the window's entry in sessions.yml
(lib/sessions_file.py: every other line kept, a backup first); --forget takes both back.

Usage: adopt.py adopt --state-dir D --sessions-file F --stamp S --window W --id ID --name N
                      [--harness H] [--kind K --listed-dir D --listed-harness H] [--mask M]
                      [--replace] [--add [--model M] [--effort E]] [--window-open] [--dry-run]
       adopt.py forget --state-dir D --sessions-file F --stamp S --window W --name N [--kind K]
                       [--window-open] [--dry-run]

<N> is the name the window's launch resumes its conversation by (expected_session_name); <K> the window's
kind in the window list (session, orchestrator, checkin), none for a window not in it. What it found, what it
did or would do, and how to undo it are printed a line each; a refusal is one line per reason on stderr. Exit
status 0 done (or, with --dry-run, would be done), 1 refused, 2 usage.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import adoption
import agent_state
import init
import repo_mask
import sessions_file
from adoption import Adoption
from agent_files import ClaimError, Found, Recorded, Whose, plain_id
from agent_state import Agent


WINDOW_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # bosun init's (lib/init_plan.py)
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]*")
LISTED = "session"  # a repo window's kind in the window list
REFUSED = 1
GIT_TIMEOUT_SECONDS = 10
AGENTS = agent_state.AGENTS


@dataclass(frozen=True)
class Request:
    """What `bosun adopt` was asked, and what the shell knows of the window."""

    window: str
    session_id: str
    name: str  # the conversation's name, which the window's launch resumes it by
    harness: str = ""  # --harness, "" when not given
    kind: str = ""  # the window's kind in the window list; "" when it is not in it
    listed_dir: str = ""
    listed_harness: str = ""
    mask: str = ""  # BOSUN_REPO_MASK
    replace: bool = False
    add: bool = False
    model: str = ""
    effort: str = ""
    dry_run: bool = False
    window_open: bool = False  # the window is open in bosun's tmux session now

    @property
    def listed(self) -> bool:
        return bool(self.kind)

    @property
    def agent(self) -> str:
        """The window's agent: the list's for a window in it, else --harness."""
        return self.listed_harness if self.listed else self.harness


@dataclass(frozen=True)
class Facts:
    """What adopting found, read-only."""

    installed: str | None = None  # the agent's command, where the PATH has it
    logged_in: bool | None = None
    found: Found | None = None
    folder: str = ""  # the conversation's folder, a real path ("" when it has none)
    git: bool = False  # whether that folder is in a git repository
    slug: str = ""  # owner/repo of its origin remote, "" for none
    trusted: bool | None = (
        None  # whether the agent trusts that folder (else its window stalls at a trust screen)
    )
    on_record: Recorded | None = None  # what the agent's table records under the name now
    adopted: Adoption | None = None  # what the adoption record has under the name now
    record_holder: int | None = None  # a process running the conversation on record now
    elsewhere: tuple[str, ...] = ()  # other names its agent's table or the adoption record has it under
    sessions_text: str | None = None  # sessions.yml now, for --add
    sessions_new: str | None = None  # what --add would write
    sessions_doubt: str = ""  # why --add cannot write it
    entry: dict[str, str] = field(default_factory=dict)  # the window's entry --add writes

    @property
    def already(self) -> str:
        """The conversation the window has adopted already, on record in its agent's table too; "" if none."""
        if self.on_record is None or self.adopted is None or self.on_record.id != self.adopted.id:
            return ""
        return self.adopted.id

    def claimed(self, session_id: str) -> bool:
        """<session_id> is the window's adopted conversation already: claiming it again changes nothing."""
        return self.already == session_id


# ---- what it finds (read-only) ----


def git_output(folder: str, *args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", folder, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


SLUG = re.compile(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$")


def slug_of(remote: str) -> str:
    """owner/repo of a remote URL, as repo_slug_of_dir in lib/common.sh reads it."""
    match = SLUG.search(remote)
    return match.group(1) if match else ""


def agent_command(harness: str) -> str | None:
    agent = AGENTS[harness]
    return shutil.which(os.environ.get(agent.PROFILE.bin_key) or harness)


def home_form(folder: str) -> str:
    """<folder> as sessions.yml has it: under the home folder as ~/..., as bosun init writes it."""
    home = os.path.realpath(Path.home())
    return "~" + folder[len(home) :] if folder == home or folder.startswith(home + os.sep) else folder


def window_entry(request: Request, folder: str) -> dict[str, str]:
    entry = {"name": request.window, "dir": home_form(folder), "harness": request.agent}
    entry.update(
        {key: value for key, value in (("model", request.model), ("effort", request.effort)) if value}
    )
    return entry


def read_sessions(path: Path) -> str | None:
    try:
        return path.read_text()
    except FileNotFoundError:
        return None


def sessions_facts(request: Request, folder: str, path: Path) -> dict[str, object]:
    """What --add would write in sessions.yml (<path>), or why it cannot."""
    if not request.add or request.listed or not folder:
        return {}
    entry = window_entry(request, folder)
    text = read_sessions(path)
    if text is None:
        return {"entry": entry, "sessions_doubt": f"there is no {path} (bosun init writes one)"}
    try:
        return {"entry": entry, "sessions_text": text, "sessions_new": sessions_file.add(text, entry)}
    except sessions_file.Doubt as doubt:
        return {"entry": entry, "sessions_text": text, "sessions_doubt": str(doubt)}


def folder_facts(found: Found) -> dict[str, object]:
    folder = os.path.realpath(found.folder) if found.folder else ""
    if not folder or not os.path.isdir(folder):
        return {"folder": folder}
    remote = git_output(folder, "remote", "get-url", "origin") or ""
    return {
        "folder": folder,
        "git": git_output(folder, "rev-parse", "--is-inside-work-tree") == "true",
        "slug": slug_of(remote),
    }


def gather(request: Request, state_dir: Path, sessions_path: Path) -> Facts:
    """Everything adopting needs to know, asked of the window's agent through the table: nothing written."""
    if request.agent not in AGENTS:
        return Facts()
    agent = AGENTS[request.agent]
    installed = agent_command(request.agent)
    found = agent.find_conversation(request.session_id) if plain_id(request.session_id) else None
    on_record = agent.on_record(request.name)
    facts: dict[str, object] = {
        "installed": installed,
        "logged_in": agent.ready() if installed else None,
        "found": found,
        "on_record": on_record,
        "adopted": adoption.find(state_dir, request.name),
        "record_holder": agent.live_pid(on_record.id) if on_record else None,
        "elsewhere": others_with(request.agent, request.session_id, request.name, state_dir) if found else (),
    }
    if found is not None and found.folder:
        facts.update(folder_facts(found))
        facts.update(sessions_facts(request, str(facts["folder"]), sessions_path))
        facts["trusted"] = trusts(agent, str(facts["folder"]))
    return Facts(**facts)  # type: ignore[arg-type]


def others_with(harness: str, session_id: str, name: str, state_dir: Path) -> tuple[str, ...]:
    """The names other than <name> that <harness>'s conversation <session_id> is on record under: in its
    agent's table, or adopted."""
    named = set(AGENTS[harness].names_of(session_id)) if harness in AGENTS else set()
    adopted = adoption.read(state_dir).values()
    named |= {each.name for each in adopted if each.id == session_id and each.harness == harness}
    named.discard(name)
    return tuple(sorted(named))


def trusts(agent: Agent, folder: str) -> bool | None:
    """Whether <agent> trusts <folder>; None (no line said) for a folder that is not there, or a question that
    fails, as bosun doctor answers it: the preflight never stops on it."""
    if not os.path.isdir(folder):
        return None
    try:
        return agent.trusted(folder)
    except Exception:  # noqa: BLE001 - an agent's file it cannot read is no answer, as in agent_state's window_facts
        return None


# ---- what stops it (pure) ----


def window_problems(request: Request) -> list[str]:
    if not WINDOW_NAME.fullmatch(request.window):
        return [f"'{request.window}' cannot be a window's name: letters, digits, '_' and '-'"]
    if request.listed and request.kind != LISTED:
        return [f"{request.window} is bosun's {request.kind} window, which runs conversations of its own"]
    if request.model and not MODEL_NAME.fullmatch(request.model):
        return [f"'{request.model}' cannot be a model's name"]
    if (request.model or request.effort) and not request.add:
        return ["--model and --effort go with --add (they are the window's sessions.yml entry)"]
    if request.window_open:
        return [window_open(request.window)]
    return []


def window_open(window: str) -> str:
    return f"{window} is open in bosun's tmux session: its conversation changes only while it is closed"


def agent_problems(request: Request, facts: Facts) -> list[str]:
    known = ", ".join(AGENTS)
    if request.listed and request.harness and request.harness != request.listed_harness:
        return [
            (
                f"{request.window}'s agent in sessions.yml is {request.listed_harness}, not "
                f"{request.harness}: a conversation of the window's own agent only"
            )
        ]
    if not request.agent:
        return [f"{request.window} is not in sessions.yml: say its agent with --harness ({known})"]
    if request.agent not in AGENTS:
        return [f"no agent '{request.agent}': bosun knows {known}"]
    if facts.installed is None:
        bin_key = AGENTS[request.agent].PROFILE.bin_key
        return [f"{display(request.agent)} is not installed (not on the PATH; or name it with {bin_key})"]
    return []


def display(harness: str) -> str:
    return AGENTS[harness].PROFILE.display_name if harness in AGENTS else harness


def whose_problems(request: Request, found: Found | None) -> list[str]:
    name = display(request.agent)
    if found is None:
        return [f"'{request.session_id}' cannot be a conversation's id"]
    whose = found.conversation
    if whose.whose is Whose.MISSING:
        return [f"{name} has no conversation {request.session_id}"]
    if found.problem:
        return [found.problem]
    if whose.whose is Whose.HELPER:
        return [f"{request.session_id} is {whose.what}, not a person's conversation"]
    if whose.whose is not Whose.PERSON:
        return [f"bosun cannot tell whose {name} conversation {request.session_id} is"]
    return []


def holder_problems(holders: tuple[int, ...] | None, close: str = "") -> list[str]:
    """A conversation open in a process is left alone: whoever has it would go on writing it."""
    if holders is None:
        return ["bosun could not tell whether a process holds the conversation (lsof did not run)"]
    if holders:
        pids = ", ".join(str(pid) for pid in holders)
        how = f" ({close})" if close else ""
        return [f"the conversation is open in pid {pids}: close it there first{how}"]
    return []


def conversation_problems(request: Request, found: Found | None) -> list[str]:
    if found is None:
        return whose_problems(request, found)
    return whose_problems(request, found) or holder_problems(found.holders, found.close)


def folder_problems(request: Request, facts: Facts) -> list[str]:
    if not facts.folder:
        return ["its folder is not known, so no window can be put there"]
    if not os.path.isdir(facts.folder):
        return [f"its folder {facts.folder} is not there"]
    if request.listed and os.path.realpath(request.listed_dir) != facts.folder:
        return [
            (
                f"it was started in {facts.folder}, not in {request.window}'s folder {request.listed_dir}: "
                "a window resumes only a conversation of its own folder"
            )
        ]
    if not facts.git:
        return [f"its folder {facts.folder} is no git repository"]
    return []


def record_problems(request: Request, facts: Facts) -> list[str]:
    if facts.elsewhere:
        names = " and ".join(f"{name}'s" for name in facts.elsewhere)
        return [
            (
                f"{request.session_id} is {names} conversation already: a conversation runs in one window "
                "only (bosun adopt --forget there first, if it is to move)"
            )
        ]
    recorded = facts.on_record
    if recorded is None or facts.claimed(request.session_id):
        return []
    if not request.replace:
        return [
            (
                f"{request.window} has a conversation on record already ({recorded.id}): --replace puts this "
                "one in its place"
            )
        ]
    if facts.record_holder:
        return [f"{request.window}'s conversation {recorded.id} runs (pid {facts.record_holder}): close it"]
    return []


def add_problems(request: Request, facts: Facts) -> list[str]:
    if not request.add:
        return []
    if request.listed:
        return [f"{request.window} is in sessions.yml already: adopt it without --add"]
    if facts.sessions_doubt:
        return [f"sessions.yml is left as it is: {facts.sessions_doubt}"]
    return []


def problems(request: Request, facts: Facts) -> list[str]:
    """Why adopting is refused: the first reason of each kind, in the order they are found."""
    found = window_problems(request) or agent_problems(request, facts)
    if found:
        return found
    return (
        conversation_problems(request, facts.found)
        or folder_problems(request, facts)
        or [*record_problems(request, facts), *add_problems(request, facts)]
    )


# ---- what it says (pure) ----


def said(label: str, text: str) -> str:
    """A line of what it found or did: <label> in a column of its own, then <text>."""
    return f"{label:<14}{text}"


def mask_line(mask: str, slug: str) -> str:
    if not slug:
        return said("mask", "no origin remote, so no repository for BOSUN_REPO_MASK to cover")
    if repo_mask.matches(slug, mask):
        every = " (empty: every repository)" if not mask.strip() else ""
        return said("mask", f"BOSUN_REPO_MASK covers {slug}{every}")
    wider = f"{mask.strip()} {slug}".strip()
    return said(
        "mask",
        f"BOSUN_REPO_MASK does not cover {slug}, so bosun does not track its pull requests; to track them: "
        f"bosun settings set 'BOSUN_REPO_MASK={wider}'",
    )


def holders_text(holders: tuple[int, ...] | None) -> str:
    if holders is None:
        return "not known (lsof did not run)"
    return ", ".join(f"pid {pid}" for pid in holders) or "no process"


def found_lines(request: Request, facts: Facts) -> list[str]:
    found = facts.found
    if found is None or found.conversation.whose is Whose.MISSING:
        return []
    conversation = found.conversation
    whose = "a person's" if conversation.persons else conversation.what or str(conversation.whose)
    agent = display(request.agent)
    lines = [said("conversation", f"{request.session_id}: {whose} {agent} conversation ({found.file})")]
    lines += [said("", note) for note in found.notes]
    lines.append(said("held by", holders_text(found.holders)))
    if facts.folder:
        git = f"a git repository; origin {facts.slug or 'none'}" if facts.git else "no git repository"
        lines += [said("folder", f"{facts.folder} ({git})"), mask_line(request.mask, facts.slug)]
    if facts.trusted is not None:
        lines.append(trust_line(request, facts))
    return lines


def trust_line(request: Request, facts: Facts) -> str:
    harness = display(request.agent)
    if facts.trusted:
        return said("trust", f"{harness} trusts {facts.folder}")
    stall = "so its window would stall at the trust screen"
    # bosun trust takes a folder outside the mask only with --any, for the agents sessions.yml names
    any_ = "" if facts.slug and repo_mask.matches(facts.slug, request.mask) else " --any"
    then = "once sessions.yml names the window"
    return said(
        "trust",
        f"{harness} does NOT trust {facts.folder} yet, {stall}: bosun trust{any_} {facts.folder} {then}",
    )


LOGIN = {True: "logged in", False: "NOT logged in: log in before its window starts", None: "login not known"}


def agent_line(request: Request, facts: Facts) -> list[str]:
    if request.agent not in AGENTS:
        return []
    if facts.installed is None:
        return [said("agent", f"{display(request.agent)}: not installed")]
    return [said("agent", f"{display(request.agent)}: {facts.installed}, {LOGIN[facts.logged_in]}")]


def window_line(request: Request, facts: Facts) -> str:
    listed = f"in sessions.yml ({request.listed_dir})" if request.listed else "not in sessions.yml"
    if facts.on_record is None:
        recorded = "no conversation on record"
    elif facts.already:
        recorded = f"its adopted conversation {facts.already} on record"
    else:
        recorded = f"conversation {facts.on_record.id} on record"
    return said("window", f"{request.window}: {listed}; {recorded}")


def would(request: Request, text: str, done: str) -> str:
    """<text> as what a dry run would do ("would record"), else as done ("recorded")."""
    return f"would {text}" if request.dry_run else done


def table_of(harness: str) -> str:
    return AGENTS[harness].PROFILE.state_files[0] if harness in AGENTS else "its agent's table"


def action_lines(request: Request, facts: Facts, backup: str = "") -> list[str]:
    if facts.claimed(request.session_id):
        lines = [said("adopted", f"already: {request.window} resumes {request.session_id} at its next start")]
    else:
        record = would(request, "record", "recorded")
        lines = [
            said(
                "adopted",
                f"{record} {request.session_id} as {request.window}'s conversation '{request.name}' "
                f"({table_of(request.agent)}, {adoption.FILE}); its first start sends the adoption prompt",
            )
        ]
    if request.add and facts.sessions_new is not None:
        saved = f" (backup: {backup})" if backup else ""
        add = would(request, "add", "added")
        lines.append(said("sessions.yml", f"{add} {request.window}'s entry at the end of its list{saved}:"))
        lines += [said("", line.rstrip()) for line in sessions_file.entry_lines(facts.entry, 2)]
    return lines


def next_lines(request: Request, facts: Facts) -> list[str]:
    entry = (replaced_of(request, facts) or {}).get("entry")
    back = f"  (puts {entry['id']} back)" if isinstance(entry, Mapping) and entry.get("id") else ""
    lines = [said("undo", f"bosun adopt --forget {request.window}{back}")]
    if request.add or request.listed:
        lines.append(said("next", f"bosun refresh {request.window}  (opens the window, resuming it)"))
    else:
        add = f"bosun adopt {request.window} {request.session_id} --harness {request.agent} --add"
        lines.append(said("next", f"{add}  (lists the window in sessions.yml)"))
    return lines


def report(request: Request, facts: Facts) -> list[str]:
    return [*found_lines(request, facts), *agent_line(request, facts), window_line(request, facts)]


# ---- doing it ----


def write_sessions(path: Path, text: str, stamp: str) -> str:
    """<text> as sessions.yml, after a backup of it (bosun init's writer); the backup's path."""
    with contextlib.redirect_stdout(io.StringIO()):  # its "backed up" line: this says it itself
        backup = init.write_with_backup(path, text, stamp)
    return str(backup or "")


def replaced_of(request: Request, facts: Facts) -> Mapping[str, object] | None:
    """What --replace puts aside, for --forget to put back: the table's entry, and the adoption it was.
    Adopting the conversation the table has already puts nothing aside, and keeps what its adoption had."""
    if facts.on_record is None:
        return None
    if facts.on_record.id == request.session_id:
        kept = facts.adopted.replaced if facts.adopted and facts.adopted.id == request.session_id else None
        return kept or None
    found: dict[str, object] = {"entry": dict(facts.on_record.entry)}
    if facts.adopted is not None and facts.adopted.id == facts.on_record.id:
        found["adoption"] = facts.adopted.as_json()
    return found


def claim(request: Request, facts: Facts, state_dir: Path) -> None:
    """The conversation recorded as the window's: in the adoption record first (a record that cannot be
    written stops it before anything else), then in its agent's table; a claim that fails takes the record
    back."""
    adopted = Adoption(
        request.name,
        request.window,
        request.agent,
        request.session_id,
        facts.folder,
        datetime.now(UTC).isoformat(timespec="seconds"),
        greet=True,
        replaced=replaced_of(request, facts),
    )
    adoption.put(state_dir, adopted)
    try:
        AGENTS[request.agent].claim(request.name, request.window, request.session_id, facts.folder)
    except (ClaimError, OSError):
        record_as_found(request, facts, state_dir)
        raise


def record_as_found(request: Request, facts: Facts, state_dir: Path) -> None:
    if facts.adopted is not None:
        adoption.put(state_dir, facts.adopted)
    else:
        adoption.drop(state_dir, request.name)


def put_back(request: Request, facts: Facts, state_dir: Path) -> None:
    """The claim taken back, after a sessions.yml write that failed: the table and the record as found."""
    agent = AGENTS[request.agent]
    agent.unclaim(request.name, request.session_id)
    if facts.on_record is not None:
        agent.restore(request.name, facts.on_record.entry)
    record_as_found(request, facts, state_dir)


def carry_out(request: Request, facts: Facts, state_dir: Path, sessions_path: Path, stamp: str) -> str:
    """Claim, then --add's entry; a sessions.yml write that fails takes the claim back. The backup's path."""
    if not facts.claimed(request.session_id):
        claim(request, facts, state_dir)
    if not (request.add and facts.sessions_new is not None):
        return ""
    try:
        backup = write_sessions(sessions_path, facts.sessions_new, stamp)
    except OSError:
        put_back(request, facts, state_dir)
        raise
    found = adoption.find(state_dir, request.name)
    if found is not None:  # claimed above, under the windows lock
        adoption.put(state_dir, dataclasses.replace(found, listed=facts.entry))
    return backup


def refuse(reasons: Sequence[str]) -> int:
    for reason in reasons:
        print(f"refused: {reason}", file=sys.stderr)
    return REFUSED


def run_adopt(request: Request, state_dir: Path, sessions_path: Path, stamp: str) -> int:
    facts = gather(request, state_dir, sessions_path)
    print("\n".join(report(request, facts)))
    reasons = problems(request, facts)
    if reasons:
        return refuse(reasons)
    backup = ""
    if not request.dry_run:
        try:
            backup = carry_out(request, facts, state_dir, sessions_path, stamp)
        except (ClaimError, OSError) as exc:
            return refuse([str(exc)])
    print("\n".join([*action_lines(request, facts, backup), *next_lines(request, facts)]))
    return 0


# ---- forgetting ----


@dataclass(frozen=True)
class Forget:
    window: str
    name: str
    kind: str = ""
    dry_run: bool = False
    window_open: bool = False


@dataclass(frozen=True)
class ForgetPlan:
    """What --forget takes back, or why it cannot."""

    adopted: Adoption | None = None
    holders: tuple[int, ...] | None = ()
    sessions_text: str | None = None
    sessions_new: str | None = None  # sessions.yml without the entry adopt wrote; None: left as it is
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    entry: Mapping[str, object] | None = None  # what --replace put aside, to go back on the agent's table
    old: Adoption | None = None  # the adoption it replaced, to go back in the record
    taken_by: tuple[str, ...] = ()  # the windows that have what it put aside now, so it stays where it is


def sessions_without(request: Forget, written: Mapping[str, str] | None, path: Path) -> dict[str, object]:
    """sessions.yml without the entry bosun adopt --add wrote, or why it stays."""
    text = read_sessions(path)
    if written is None:
        listed = " (it stays: bosun adopt did not add it)" if request.kind else ""
        return {"notes": (f"sessions.yml: no entry of bosun adopt's to take out{listed}",)}
    if text is None or not request.kind:
        return {"notes": (f"sessions.yml: lists no {request.window} any more, nothing to take out",)}
    try:
        return {"sessions_text": text, "sessions_new": sessions_file.remove(text, request.window, written)}
    except sessions_file.Doubt as doubt:
        why = f"sessions.yml is left as it is: {doubt}; take {request.window}'s entry out yourself first"
        return {"problems": (why,)}


def plan_forget(request: Forget, state_dir: Path, sessions_path: Path) -> ForgetPlan:
    adopted = adoption.find(state_dir, request.name)
    if adopted is None:
        return ForgetPlan(problems=(f"{request.window} has no adopted conversation on record",))
    holders: tuple[int, ...] | None = ()
    if adopted.harness in AGENTS:
        holders = AGENTS[adopted.harness].find_conversation(adopted.id).holders
    found = sessions_without(request, adopted.listed, sessions_path)
    blocked = [window_open(request.window)] if request.window_open else holder_problems(holders)
    blocked += found.pop("problems", ())  # type: ignore[arg-type]
    entry, old = put_aside(adopted)
    taken_by = others_with(adopted.harness, str(entry["id"]), request.name, state_dir) if entry else ()
    if taken_by:
        entry, old = None, None
    back = {"entry": entry, "old": old, "taken_by": taken_by}
    return ForgetPlan(adopted, holders, problems=tuple(blocked), **found, **back)  # type: ignore[arg-type]


def put_aside(adopted: Adoption) -> tuple[Mapping[str, object] | None, Adoption | None]:
    """What --replace put aside when <adopted> was adopted: its agent's table entry, and the adoption it
    was."""
    replaced = adopted.replaced or {}
    entry = replaced.get("entry")
    old = adoption.parse(adopted.name, replaced.get("adoption"))
    return (entry if isinstance(entry, Mapping) and entry.get("id") else None), old


def in_its_place(request: Forget, adopted: Adoption, plan: ForgetPlan) -> list[str]:
    """What the window resumes once its adoption is forgotten."""
    if plan.entry:
        put = "would put back" if request.dry_run else "put back"
        return [f"{put} {plan.entry['id']} as {request.window}'s conversation (what --replace put aside)"]
    lines = [f"{request.window}'s next start begins a new conversation, never this one again"]
    if plan.taken_by:
        aside = (put_aside(adopted)[0] or {}).get("id")
        names = " and ".join(f"{name}'s" for name in plan.taken_by)
        lines.insert(
            0, f"{aside} is {names} conversation now, so it is not put back (what --replace put aside)"
        )
    return lines


def forget_lines(request: Forget, adopted: Adoption, plan: ForgetPlan, backup: str = "") -> list[str]:
    say = "would take" if request.dry_run else "took"
    off = f"{adopted.id} off {request.window}'s record ({table_of(adopted.harness)}, {adoption.FILE})"
    lines = [said("forgot", f"{say} {off}"), *(said("", note) for note in plan.notes)]
    lines += [said("", line) for line in in_its_place(request, adopted, plan)]
    if plan.sessions_new is not None and adopted.listed:
        saved = f" (backup: {backup})" if backup else ""
        lines.append(said("sessions.yml", f"{say} out {request.window}'s entry bosun adopt added{saved}:"))
        lines += [said("", line.rstrip()) for line in sessions_file.entry_lines(adopted.listed, 2)]
    add = (" --add" if adopted.listed else "") + (" --replace" if plan.entry else "")
    lines.append(said("undo", f"bosun adopt {request.window} {adopted.id} --harness {adopted.harness}{add}"))
    lines.append(said("", "the conversation itself is untouched: its agent still has it"))
    return lines


def take_back(name: str, adopted: Adoption, plan: ForgetPlan, state_dir: Path) -> None:
    """<adopted> off the agent's table and the record, and what its --replace put aside back in its place."""
    if adopted.harness in AGENTS:
        agent = AGENTS[adopted.harness]
        agent.unclaim(name, adopted.id)
        if plan.entry:
            agent.restore(name, plan.entry)
    if plan.old is not None:
        adoption.put(state_dir, plan.old)
    else:
        adoption.drop(state_dir, name)


def run_forget(request: Forget, state_dir: Path, sessions_path: Path, stamp: str) -> int:
    plan = plan_forget(request, state_dir, sessions_path)
    adopted = plan.adopted
    if plan.problems or adopted is None:
        return refuse(plan.problems)
    backup = ""
    if not request.dry_run:
        try:
            if plan.sessions_new is not None:
                backup = write_sessions(sessions_path, plan.sessions_new, stamp)
            take_back(request.name, adopted, plan, state_dir)
        except OSError as exc:
            return refuse([str(exc)])
    print("\n".join(forget_lines(request, adopted, plan, backup)))
    return 0


# ---- the command line ----


def parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="adopt.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("adopt", "forget"):
        sub = commands.add_parser(command, allow_abbrev=False)
        for option in ("--state-dir", "--sessions-file"):
            sub.add_argument(option, type=Path, required=True)
        for option in ("--stamp", "--window", "--name"):
            sub.add_argument(option, required=True)
        for option in ("--kind", "--listed-dir", "--listed-harness"):  # what sessions.yml says of the window
            sub.add_argument(option, default="")
        sub.add_argument("--dry-run", action="store_true")
        sub.add_argument("--window-open", action="store_true")
    adopt = commands.choices["adopt"]
    adopt.add_argument("--id", required=True, dest="session_id")
    for option in ("--harness", "--mask", "--model", "--effort"):
        adopt.add_argument(option, default="")
    for option in ("--replace", "--add"):
        adopt.add_argument(option, action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    args = parse(argv)
    paths = (args.state_dir, args.sessions_file, args.stamp)
    if args.command == "forget":
        return run_forget(Forget(args.window, args.name, args.kind, args.dry_run, args.window_open), *paths)
    options = {name: getattr(args, name) for name in Request.__dataclass_fields__ if hasattr(args, name)}
    return run_adopt(Request(**options), *paths)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
