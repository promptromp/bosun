"""What each step of setup came to last: the record `bosun context`'s Morning setup section reads, so that a
failed step (an AWS SSO login nobody approved in the browser) stays in front of the orchestrator until it
succeeds (guide: docs/configuration.md, "A setup step that failed").

The record is `setup-steps-<session>.json` in the state folder: one entry per step, by a key the helpers in
lib/setup-helpers.sh give it (`aws:<profile>`, `claude-login`, `step:<description>`), each with its last
outcome, when, what it said, the command that fixes it and whether that needs the Mac itself (a browser
approval). A step's next outcome replaces its entry, so an ok clears a failure: a real run's, or a dry run's
check (`bosun setup --dry-run` checks an AWS profile and the Claude login without logging in), which is how a
step fixed by hand leaves the list. Steps a dry run only describes record nothing.

    setup_steps.py record --state-dir D --session S --key K --outcome ok|failed [--needs-mac 0|1] [--fix F]
                          [--what W]

never fails the step that calls it: a record it cannot write is one line on stderr and exit 0."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from agent_files import read_object, write_atomically


OK = "ok"
FAILED = "failed"


@dataclass(frozen=True)
class StepOutcome:
    key: str  # the step, as its helper names it: aws:<profile>, claude-login, step:<description>
    outcome: str  # ok or failed
    at: str  # when, local ISO time to the second
    what: str = ""  # what the step said when it failed
    fix: str = ""  # the command (or the action) that fixes it
    needs_mac: bool = False  # the fix waits on the Mac itself: a browser approval or sign-in

    @property
    def when(self) -> datetime | None:
        try:
            return datetime.fromisoformat(self.at)
        except ValueError:
            return None


def file_of(state_dir: Path, session: str) -> Path:
    return state_dir / f"setup-steps-{session}.json"


def parsed(raw: Mapping[str, object]) -> dict[str, StepOutcome]:
    """The record's entries, by key; an entry that is not one is left out."""
    steps = raw.get("steps")
    if not isinstance(steps, dict):
        return {}
    found = {}
    for key, entry in steps.items():
        if not isinstance(entry, dict) or entry.get("outcome") not in (OK, FAILED):
            continue
        found[key] = StepOutcome(
            key=key,
            outcome=str(entry["outcome"]),
            at=str(entry.get("at", "")),
            what=str(entry.get("what", "")),
            fix=str(entry.get("fix", "")),
            needs_mac=bool(entry.get("needs_mac", False)),
        )
    return found


def read(path: Path) -> dict[str, StepOutcome]:
    """The record at <path> (empty when there is none, or it does not parse)."""
    return parsed(read_object(path) or {})


def with_outcome(steps: Mapping[str, StepOutcome], step: StepOutcome) -> dict[str, object]:
    """The record's JSON with <step>'s entry replacing its key's."""
    merged = {**steps, step.key: step}
    return {"steps": {key: {k: v for k, v in asdict(s).items() if k != "key"} for key, s in merged.items()}}


def record(path: Path, step: StepOutcome) -> None:
    """Write <step>'s outcome into the record at <path>, replacing its last one."""
    write_atomically(path, json.dumps(with_outcome(read(path), step), indent=2) + "\n")


def failing(steps: Mapping[str, StepOutcome], since: date) -> list[StepOutcome]:
    """The steps whose last outcome is a failure on <since> or later, oldest first."""
    found = [s for s in steps.values() if s.outcome == FAILED and (s.when or datetime.min).date() >= since]
    return sorted(found, key=lambda s: s.at)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="setup_steps.py")
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record")
    rec.add_argument("--state-dir", type=Path, required=True)
    rec.add_argument("--session", required=True)
    rec.add_argument("--key", required=True)
    rec.add_argument("--outcome", choices=(OK, FAILED), required=True)
    rec.add_argument("--needs-mac", choices=("0", "1"), default="0")
    rec.add_argument("--fix", default="")
    rec.add_argument("--what", default="")
    args = parser.parse_args(argv)
    step = StepOutcome(
        key=args.key,
        outcome=args.outcome,
        at=datetime.now().isoformat(timespec="seconds"),
        what=args.what,
        fix=args.fix,
        needs_mac=args.needs_mac == "1",
    )
    try:
        record(file_of(args.state_dir, args.session), step)
    except OSError as err:
        print(f"setup_steps: could not record {args.key}: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
