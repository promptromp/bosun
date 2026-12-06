#!/usr/bin/env python3
"""The adoption record: which conversations bosun runs that it did not start (`bosun adopt`, design:
docs/design/projects.md, "Stage A2"), in `adopted.json` in the state folder, by the conversation's name (the
name the window's launch resumes it by). An agent's own table of names (claude-sessions.json,
codex-sessions.json) says which conversation a name is; this says that it was adopted, which no agent's table
writer, of this bosun or an older one, ever rewrites. Agent-blind: it never asks an agent anything.

What it changes in a launch (libexec/bosun-launch): an adopted conversation that no longer resolves is
refused, never replaced by a blank one under its name; and its first start sends the adoption prompt, not the
drain prompt, until a turn has ended in it (`greet`): the turn-end hook clears that (lib/hook.py), or, for an
agent that reports no turns, the launch that hands the prompt over. A window with an adopted conversation is
left out of fresh conversations (BOSUN_FRESH_CONVERSATIONS: libexec/bosun-refresh).

Usage: adoption.py state --state-dir D <name>     greet|adopted<TAB>harness<TAB>id<TAB>window, or exit 3
       adoption.py greeted --state-dir D <name>   a turn has ended in it: no adoption prompt again
       adoption.py handed --state-dir D <name>    the launch handed the adoption prompt over: none again
                                                  if its agent reports no turns (else a turn's end says)
       adoption.py prompt <window>                the adoption prompt for <window>
       adoption.py list --state-dir D             a line each: name, window, harness, id, folder and
                                                  greet|adopted, tab-separated
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import json
import os
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


FILE = "adopted.json"
LOCK = "adopted.lock"
NOT_FOUND = 3
GREET, ADOPTED = "greet", "adopted"  # its first start is still to come, or a turn has ended in it
PROMPT = (
    "bosun now runs this conversation, in its window {window}. Nothing is asked of you yet, and nothing "
    "from earlier in this conversation is to be resumed or finished: wait for the next message. Reply with "
    "just one line: ready."
)


@dataclass(frozen=True)
class Adoption:
    """One adopted conversation."""

    name: str  # the name its window's launch resumes it by
    window: str
    harness: str  # the agent whose conversation it is (its key in lib/agent_state.py's AGENTS)
    id: str
    folder: str  # its folder, a real path
    at: str  # when it was adopted (ISO 8601, UTC)
    greet: bool  # its first start, with the adoption prompt, is still to come
    listed: Mapping[str, str] | None = None  # the window's sessions.yml entry, if bosun adopt --add wrote it
    # what --replace put aside, for --forget to put back: "entry", the agent's table entry under the name as
    # it was (whatever the agent keeps in it), and "adoption", the adoption it replaced, if it was one
    replaced: Mapping[str, Any] | None = None

    def as_json(self) -> dict[str, object]:
        found: dict[str, object] = {
            "window": self.window,
            "harness": self.harness,
            "id": self.id,
            "folder": self.folder,
            "at": self.at,
            "greet": self.greet,
        }
        found |= {"listed": dict(self.listed)} if self.listed else {}
        return found | ({"replaced": dict(self.replaced)} if self.replaced else {})


def path(state_dir: Path) -> Path:
    return state_dir / FILE


def _entry(listed: object) -> dict[str, str] | None:
    if not isinstance(listed, dict) or not all(isinstance(value, str) for value in listed.values()):
        return None
    return {str(key): value for key, value in listed.items()}


def _parse(name: str, entry: object) -> Adoption | None:
    if not isinstance(entry, dict):
        return None
    fields = [entry.get(key) for key in ("window", "harness", "id", "folder", "at")]
    if not all(isinstance(value, str) and value for value in fields[:4]):
        return None
    window, harness, conversation, folder, at = (str(value or "") for value in fields)
    greet = entry.get("greet") is True
    replaced = entry.get("replaced")
    return Adoption(
        name,
        window,
        harness,
        conversation,
        folder,
        at,
        greet,
        _entry(entry.get("listed")),
        dict(replaced) if isinstance(replaced, dict) else None,
    )


def parse(name: str, entry: object) -> Adoption | None:
    """An entry of the record (as_json's) as an Adoption; None for one this cannot read."""
    return _parse(name, entry)


class Unreadable(OSError):
    """adopted.json is there but cannot be read as the record: it is never written over."""


def _raw(state_dir: Path) -> dict[str, Any]:
    """The file's entries as they are, {} when there is none; Unreadable for one that is there but does not
    parse as an object."""
    file = path(state_dir)
    try:
        raw = json.loads(file.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        raise Unreadable(
            f"{file} cannot be read ({err}), so bosun leaves it as it is: move it aside"
        ) from err
    if not isinstance(raw, dict):
        raise Unreadable(f"{file} holds no object, so bosun leaves it as it is: move it aside")
    return raw


def _parsed(raw: Mapping[str, Any]) -> dict[str, Adoption]:
    found = {str(name): _parse(str(name), entry) for name, entry in raw.items()}
    return {name: adoption for name, adoption in found.items() if adoption is not None}


def read(state_dir: Path) -> dict[str, Adoption]:
    """Every adoption on record, by name; a missing or garbled file reads as none, an entry it cannot read is
    left out."""
    try:
        return _parsed(_raw(state_dir))
    except Unreadable:
        return {}


def find(state_dir: Path, name: str) -> Adoption | None:
    return read(state_dir).get(name)


@contextlib.contextmanager
def _locked(state_dir: Path) -> Iterator[dict[str, Adoption]]:
    """The record, its lock held all along, written again once the block ends only if the block changed it:
    an entry this cannot read (a later bosun's) is kept as it is, and a file that does not parse is never
    written over (Unreadable, before the block runs)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        raw = _raw(state_dir)
        adoptions = _parsed(raw)
        before = dict(adoptions)
        yield adoptions
        if adoptions != before:
            kept = {
                name: entry for name, entry in raw.items() if name not in before and name not in adoptions
            }
            _write(state_dir, kept | {name: adoption.as_json() for name, adoption in adoptions.items()})


def _flush(fd: int) -> None:
    """<fd>'s bytes on the disk itself, as both stores flush theirs (lib/journal.py)."""
    import journal  # noqa: PLC0415  (only a write needs it; the turn-end hook, which imports this, mostly reads)

    journal.flush_to_disk(fd)


def _write(state_dir: Path, record: Mapping[str, object]) -> None:
    """<record> as the file, whole or not at all, and surviving a power cut: a file of its own, flushed,
    renamed over it, then the folder flushed."""
    text = json.dumps(record, indent=1) + "\n"
    with tempfile.NamedTemporaryFile("w", dir=state_dir, prefix=f".{FILE}.", delete=False) as temp:
        temp.write(text)
        temp.flush()
        _flush(temp.fileno())
    os.replace(temp.name, path(state_dir))
    folder = os.open(state_dir, os.O_RDONLY)
    try:
        _flush(folder)
    finally:
        os.close(folder)


def put(state_dir: Path, adoption: Adoption) -> None:
    """Record <adoption>, in place of any earlier one under its name."""
    with _locked(state_dir) as adoptions:
        adoptions[adoption.name] = adoption


def drop(state_dir: Path, name: str) -> Adoption | None:
    """Take <name>'s adoption off the record; what it was, or None when there was none."""
    with _locked(state_dir) as adoptions:
        return adoptions.pop(name, None)


def greeted(state_dir: Path, name: str, session_id: str = "") -> bool:
    """Mark <name>'s first start as done, so no adoption prompt is sent again: given <session_id>, only when
    it is the adopted conversation's (a turn-end report names the session it ended in). True when this changed
    it."""
    if not path(state_dir).exists():  # every turn end of every window asks: no lock, no file, for none
        return False
    try:
        with _locked(state_dir) as adoptions:
            adoption = adoptions.get(name)
            if adoption is None or not adoption.greet or (session_id and session_id != adoption.id):
                return False
            adoptions[name] = dataclasses.replace(adoption, greet=False)
            return True
    except Unreadable as err:  # a turn's end goes on; the hook's log says why
        print(f"ERROR: {name}'s adoption prompt was not marked as sent: {err}", file=sys.stderr)
        return False


def handed(state_dir: Path, name: str) -> bool:
    """The launch handed <name>'s adoption prompt over: for an agent that reports no turn's end (its
    Profile.turn_end), that is when its first start is done; for one that does, the end of its first turn is
    (greeted, from lib/hook.py), so that a start that died before it greets again. True when this changed
    it."""
    import agent_state  # noqa: PLC0415  (a launch asks it once; the turn-end hook, which imports this, never)

    found = find(state_dir, name)
    agent = agent_state.AGENTS.get(found.harness) if found else None
    if agent is not None and agent.PROFILE.turn_end is not None:
        return False
    return greeted(state_dir, name)


def prompt(window: str) -> str:
    return PROMPT.format(window=window)


def said(adoption: Adoption) -> str:
    return GREET if adoption.greet else ADOPTED


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="adoption.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("state", "greeted", "handed", "list"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("--state-dir", type=Path, required=True)
        if command != "list":
            sub.add_argument("name")
    commands.add_parser("prompt", allow_abbrev=False).add_argument("window")
    args = parser.parse_args(argv)
    if args.command == "prompt":
        print(prompt(args.window))
        return 0
    if args.command == "list":
        for each in read(args.state_dir).values():
            print("\t".join([each.name, each.window, each.harness, each.id, each.folder, said(each)]))
        return 0
    if args.command in ("greeted", "handed"):
        (greeted if args.command == "greeted" else handed)(args.state_dir, args.name)
        return 0
    found = find(args.state_dir, args.name)
    if found is None:
        return NOT_FOUND
    print("\t".join([said(found), found.harness, found.id, found.window]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
