#!/usr/bin/env python3
"""`bosun window set`: one listed window's model and effort, changed in its sessions.yml entry through
lib/sessions_file.py (every other line kept, the result read back as bosun reads it), after a backup of the
file; adopted.json's copy of the entry, which `bosun adopt --add` wrote, kept in step, so that `bosun adopt
--forget` still takes the entry out. Starts and stops nothing: `bosun refresh <window>` applies it.
libexec/bosun-window is the command, and holds the locks. Design: docs/design/projects.md.

Usage: window_set.py set --sessions-file F --state-dir D --stamp S --window W --name N
                         [--model M|-] [--effort E|-] [--dry-run]
       (--name: the window's conversation name, adopted.json's key; `-`: take the key out, the default again)

Exit status: 0 done, or nothing to change; 1 refused; 2 usage.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import adoption
import init
import sessions_file


CLEAR = "-"  # a value that takes the key out of the entry
KEYS = ("model", "effort")
REFUSED = 1
NEXT = "restarts it with this once its turn is over, in the same conversation (if not running: at its start)"


@dataclass(frozen=True)
class Request:
    window: str
    name: str  # its conversation name
    values: Mapping[str, str | None]  # each key given, its new value; None takes it out
    dry_run: bool = False


@dataclass(frozen=True)
class Plan:
    before: Mapping[str, object]  # the window's entry as sessions.yml has it
    after: Mapping[str, object]  # as it would have it
    text: str
    new_text: str

    @property
    def changes(self) -> bool:
        return self.new_text != self.text


def problems(request: Request) -> list[str]:
    model = request.values.get("model")
    if model is not None and not sessions_file.MODEL_NAME.fullmatch(model):
        return [f"'{model}' cannot be a model's name"]
    return []


def make_plan(request: Request, text: str) -> Plan:
    """What changes; sessions_file.Doubt for an entry it cannot change with certainty."""
    new_text = sessions_file.change(text, request.window, request.values)
    _, listed = sessions_file.document(text)
    before = next(item for item in listed if item["name"] == request.window)
    return Plan(before, sessions_file.changed_entry(before, request.values), text, new_text)


def shown(entry: Mapping[str, object], key: str) -> str:
    value = entry.get(key)
    return f"{CLEAR} (the default)" if value is None else str(value)


def value_lines(plan: Plan) -> list[str]:
    lines = []
    for key in KEYS:
        old, new = shown(plan.before, key), shown(plan.after, key)
        lines.append(f"{key:<7} {old}, as before" if old == new else f"{key:<7} {old} -> {new}")
    return lines


def undo_line(request: Request, plan: Plan) -> str:
    """The command that puts the changed keys back as they were: its inverse, never the backup, which would
    also take back what was changed in the file after it."""
    given = [
        f"--{key} {plan.before.get(key) or CLEAR}"
        for key in KEYS
        if key in request.values and plan.before.get(key) != plan.after.get(key)
    ]
    return f"bosun window set {request.window} {' '.join(given)}"


Kept = tuple[adoption.Adoption, dict[str, str]] | None  # adopted.json's record and its copy of the entry anew


def in_step(state_dir: Path, request: Request, plan: Plan) -> Kept:
    """adopted.json's record whose copy of the entry is the entry as it was, and that copy as it will be; None
    when no record holds a copy (no adoption, or one whose entry bosun adopt did not write) or the copy is
    not the entry any more."""
    found = adoption.find(state_dir, request.name)
    if found is None or found.listed is None or dict(found.listed) != dict(plan.before):
        return None
    if not all(isinstance(value, str) for value in plan.after.values()):
        return None
    return found, {str(key): str(value) for key, value in plan.after.items()}


def adoption_line(kept: Kept, has_copy: bool, dry_run: bool) -> str:
    """What becomes of adopted.json's copy of the entry, as found before anything is written."""
    if not has_copy:
        return ""
    if kept is None:
        return f"adopted {adoption.FILE}'s copy of the entry differs (changed since adopt): left as it is"
    keep = "would keep" if dry_run else "kept"
    return (
        f"adopted {keep} {adoption.FILE}'s copy of the entry in step: bosun adopt --forget still takes it out"
    )


def write(sessions_path: Path, state_dir: Path, plan: Plan, kept: Kept, stamp: str) -> str:
    """sessions.yml after a backup, then adopted.json's copy (<kept>); a copy that cannot be written puts
    sessions.yml back as it was. The backup's path."""
    with contextlib.redirect_stdout(io.StringIO()):  # its "backed up" line: this says it itself
        backup = init.write_with_backup(sessions_path, plan.new_text, stamp)
    if kept is not None:
        try:
            adoption.put(state_dir, dataclasses.replace(kept[0], listed=kept[1]))
        except OSError:
            init.write_file(sessions_path, plan.text)
            raise
    return str(backup or "")


def report(request: Request, plan: Plan, backup: str, adopted: str) -> list[str]:
    lines = [f"window  {request.window}, in sessions.yml", *value_lines(plan)]
    if not plan.changes:
        return [*lines, "nothing to change: sessions.yml says that already"]
    saved = f" (backup: {backup})" if backup else ""
    lines.append(f"{'would write' if request.dry_run else 'wrote'} sessions.yml{saved}")
    lines += [adopted] if adopted else []
    return [
        *lines,
        f"undo    {undo_line(request, plan)}",
        f"next    bosun refresh {request.window}: {NEXT}",
    ]


def planned(request: Request, sessions_path: Path) -> Plan | list[str]:
    """The plan, or why there is none."""
    reasons = problems(request)
    if reasons:
        return reasons
    try:
        return make_plan(request, sessions_path.read_text())
    except OSError as exc:
        return [f"could not read {sessions_path}: {exc.strerror or exc}"]
    except sessions_file.Doubt as doubt:
        return [f"sessions.yml is left as it is: {doubt}"]


def refuse(reasons: Sequence[str]) -> int:
    for reason in reasons:
        print(f"refused: {reason}", file=sys.stderr)
    return REFUSED


def run(request: Request, sessions_path: Path, state_dir: Path, stamp: str) -> int:
    plan = planned(request, sessions_path)
    if not isinstance(plan, Plan):
        return refuse(plan)
    found = adoption.find(state_dir, request.name)
    kept = in_step(state_dir, request, plan)
    adopted = adoption_line(kept, found is not None and found.listed is not None, request.dry_run)
    backup = ""
    if plan.changes and not request.dry_run:
        try:
            backup = write(sessions_path, state_dir, plan, kept, stamp)
        except OSError as exc:
            return refuse([f"could not write it: {exc}; sessions.yml is as it was"])
    print("\n".join(report(request, plan, backup, adopted)))
    return 0


def parse(argv: Sequence[str]) -> tuple[argparse.Namespace, Request]:
    parser = argparse.ArgumentParser(prog="window_set.py")
    parser.add_argument("command", choices=["set"])
    for option in ("--sessions-file", "--state-dir", "--stamp", "--window", "--name"):
        parser.add_argument(option, required=True)
    for key in KEYS:
        parser.add_argument(f"--{key}")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    given = {key: getattr(args, key) for key in KEYS if getattr(args, key) is not None}
    if not given:
        parser.error("say --model, --effort or both")
    values = {key: None if value == CLEAR else value for key, value in given.items()}
    return args, Request(args.window, args.name, values, args.dry_run)


def main(argv: Sequence[str]) -> int:
    args, request = parse(argv)
    return run(request, Path(args.sessions_file), Path(args.state_dir), args.stamp)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
