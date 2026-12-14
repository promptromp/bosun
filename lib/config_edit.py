"""`bosun config`: a change I asked for to one of bosun's own config files, made by the command rather than by
hand, so that the orchestrator can make it on my yes (libexec/bosun-config runs it, holding init's lock). What
each change makes of the file is lib/config_change.py's; here: the files, the check of my words, the backup,
the write, and the record of it. Design: docs/design/config.md.

From an agent's session (the orchestrator's) a change takes `--quote '<my words>'`: my own words in my last
prompt (approvals.mine_before, within LATE_RECORD: the turn that runs it answers it), checked as `ledger
approve` checks a quote (approvals.quote_verified, my genuine prompts only: never pasted, injected or sent
from the phone). Whether the words say yes to this change is the orchestrator's judgment, by policy.md. From a
terminal no quote is needed: I ran it. --dry-run prints the diff and writes nothing, so that the orchestrator
can show it to me first.

The change is made only in the config folder: the file named by the subcommand, resolved, must be inside it.
The file is backed up beside itself (`<name>.pre-config-<stamp>`), checked before it is written (bosun.env
parsed by bash, sessions.yml read back by sessions_file), written whole and atomically, and recorded in the
state folder's config-history.jsonl: when, which file, what, the diff, the backup and whose yes."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import adoption
import agent_state
import approvals
import config_change
import init
import ledger
import sessions_file
import settings
from config_change import ConfigRefused, Edit


HISTORY = "config-history.jsonl"  # in the state folder: each change made, one JSON object a line
BACKUP_INFIX = ".pre-config-"  # <name>.pre-config-<stamp>, beside the file
STDIN = "-"
REFUSED = 1


@dataclass(frozen=True)
class Place:
    """Where bosun's config is: the folder, and the sessions file (BOSUN_SESSIONS_FILE, which must be in
    it)."""

    config_dir: Path
    state_dir: Path
    sessions_file: Path
    orchestrator: str

    def path(self, name: str) -> Path:
        """The file <name> of the config folder, refused when it resolves outside the folder (a link out)."""
        path = self.sessions_file if name == config_change.SESSIONS_FILE else self.config_dir / name
        folder = self.config_dir.resolve()
        resolved = path.resolve()
        if folder != resolved.parent and folder not in resolved.parents:
            raise ConfigRefused(
                f"{path} is outside bosun's config folder ({folder}); bosun config changes only that"
            )
        return path


# ---- my yes ------------------------------------------------------------------------------------------------


def my_yes(quote: str | None, moment: datetime) -> str:
    """Whose yes the change has: run from a terminal (no quote needed), or my words quoted from my last prompt
    in the agent's session that runs it; refused otherwise, with nothing written."""
    try:
        session = ledger.approving_session()
    except ledger.LedgerError as exc:
        raise ConfigRefused(str(exc).replace("nothing was recorded", "nothing was changed")) from exc
    if session is None:
        return "run from a terminal"
    words = approvals.normalize(quote or "")
    if not words or len(words) > ledger.MAX_QUOTE_LENGTH:
        raise ConfigRefused(
            "from an agent's session, a config change takes my words of yes to it: "
            f"--quote '<my exact words>' (1 to {ledger.MAX_QUOTE_LENGTH} characters); nothing was changed"
        )
    mine = approvals.mine_before(session.prompts, session.speaker, moment)
    asked = {"at": moment.isoformat(timespec="seconds"), "quote": words}
    if not mine or not approvals.quote_verified(
        asked, mine[-1].isoformat(), session.prompts, session.speaker
    ):
        raise ConfigRefused(
            f"the quote {words!r} is not my words in my last prompt in this session, so nothing was "
            "changed: quote my reply that asked for or approved this change, as I typed it (all of it when "
            "it is short, else at least 8 characters of whole words of it), in the turn that answers it"
        )
    return f"my yes: '{words}'"


# ---- the files ---------------------------------------------------------------------------------------------


def read(path: Path) -> str:
    return path.read_text() if path.is_file() else ""


def checked(edit: Edit) -> None:
    """The new text, checked as bosun will read it: bosun.env parsed by bash (`bash -n`), sessions.yml read
    back as bosun reads it (lib/sessions_file.py). Refused otherwise."""
    if edit.name == config_change.ENV_FILE:
        found = subprocess.run(
            ["bash", "-n"], input=edit.after, capture_output=True, text=True, check=False, timeout=10
        )
        if found.returncode != 0:
            raise ConfigRefused(f"bosun.env would not parse: {found.stderr.strip()}")
    if edit.name == config_change.SESSIONS_FILE:
        try:
            sessions_file.document(edit.after)
        except sessions_file.Doubt as doubt:
            raise ConfigRefused(f"sessions.yml would not read back: {doubt}") from doubt


def backup(path: Path, stamp: str) -> Path | None:
    """A copy of <path> as it was, beside it: <name>.pre-config-<stamp>; None when there was no file."""
    if not path.is_file():
        return None
    copy = path.with_name(f"{path.name}{BACKUP_INFIX}{stamp}")
    shutil.copy2(path, copy)
    return copy


def record(place: Place, entry: dict[str, object]) -> None:
    place.state_dir.mkdir(parents=True, exist_ok=True)
    with (place.state_dir / HISTORY).open("a") as history:
        history.write(json.dumps(entry, sort_keys=True) + "\n")


def write(place: Place, edit: Edit, yes: str, stamp: str, moment: datetime) -> Path | None:
    """<edit> written after its backup, then recorded. The backup's path."""
    path = place.path(edit.name)
    saved = backup(path, stamp)
    path.parent.mkdir(parents=True, exist_ok=True)
    init.write_file(path, edit.after)
    record(
        place,
        {
            "at": moment.isoformat(timespec="seconds"),
            "file": str(path),
            "change": edit.summary,
            "diff": config_change.diff(edit),
            "backup": str(saved or ""),
            "yes": yes,
            "session": session_name(),
        },
    )
    return saved


def session_name() -> str:
    session = agent_state.calling_session()
    return f"{session.agent_name} {session.pid}" if session else "terminal"


# ---- the changes -------------------------------------------------------------------------------------------


def text_of(value: str | None, stdin: str | None) -> str:
    if value == STDIN:
        return stdin or ""
    return value or ""


def rule_text(args: argparse.Namespace, place: Place) -> tuple[str, str]:
    """The rule file --file names, and its text: policy.md, or a task file that is there already."""
    name = config_change.rule_file(args.file)
    path = place.path(name)
    if name != "policy.md" and not path.is_file():
        raise ConfigRefused(
            f"there is no {name} to change: a new task file would add or replace a task type, which only I do"
        )
    return name, read(path)


def policy_edit(args: argparse.Namespace, place: Place, stdin: str | None) -> Edit:
    name, text = rule_text(args, place)
    new, old = text_of(args.text, stdin), text_of(args.old, stdin)
    if args.action != "add" and bool(args.learn_id) == bool(old):
        raise ConfigRefused(f"policy {args.action} takes a learn: id or --old '<exact text>', one of them")
    if args.learn_id and not config_change.LEARN_ID.match(args.learn_id):
        raise ConfigRefused(f"{args.learn_id!r} is not a learn: id (learn:YYYY-MM-DD/<id>)")
    if args.action == "replace":
        return config_change.policy_replace(name, text, new, args.learn_id or "", old)
    if args.action == "remove":
        return config_change.policy_remove(name, text, args.learn_id or "", old)
    return config_change.policy_add(name, text, new)


def sessions_edit(args: argparse.Namespace, place: Place) -> Edit:
    name = config_change.window_name(args.window, place.orchestrator)
    text = read(place.path(config_change.SESSIONS_FILE))
    adopted = adoption.find(place.state_dir, name)
    if args.action != "add" and adopted is not None and adopted.listed is not None:
        raise ConfigRefused(
            f"bosun adopt --add wrote {name}'s entry and keeps a copy of it: change its model or effort with "
            f"bosun window set {name}, take it out with bosun adopt --forget {name}"
        )
    if args.action == "remove":
        return config_change.sessions_remove(text, name)
    values = config_change.session_values(args.fields, sorted(agent_state.AGENTS))
    if args.action == "add":
        return config_change.sessions_add(text, name, values)
    return config_change.sessions_set(text, name, values)


def env_edit(args: argparse.Namespace, place: Place) -> Edit:
    text = read(place.path(config_change.ENV_FILE))
    wanted = config_change.assignments(args.settings)
    known = settings.defaults(settings.EXAMPLE.read_text())
    from_agent = agent_state.calling_session() is not None
    return config_change.env_set(text, wanted, known, sorted(settings.BY_KEY), from_agent)


def planned(args: argparse.Namespace, place: Place, stdin: str | None) -> Edit:
    if args.area == "policy":
        return policy_edit(args, place, stdin)
    if args.area == "sessions":
        return sessions_edit(args, place)
    return env_edit(args, place)


def run(args: argparse.Namespace, place: Place, stdin: str | None, moment: datetime) -> int:
    edit = planned(args, place, stdin)
    if not edit.changes:
        print(f"ok: nothing to change ({edit.summary}: it says that already)")
        return 0
    checked(edit)
    print(config_change.diff(edit), end="")
    if args.dry_run:
        print(f"dry run: {edit.summary}; nothing written")
        return 0
    yes = my_yes(args.quote, moment)
    saved = write(place, edit, yes, args.stamp, moment)
    kept = f"; backup: {saved}" if saved else ""
    print(f"ok: {edit.summary} ({yes}){kept}")
    return 0


# ---- the command line --------------------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]  # exit 2 with the reason, as die_usage
        print(f"bosun config: {message}", file=sys.stderr)
        raise SystemExit(2)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="bosun config", add_help=False)
    for name in ("--config-dir", "--state-dir", "--sessions-file", "--stamp"):
        parser.add_argument(name, required=True)
    parser.add_argument("--orchestrator", default="")
    areas = parser.add_subparsers(dest="area", required=True, parser_class=_Parser)
    policy = areas.add_parser("policy", add_help=False)
    policy.add_argument("action", choices=("replace", "remove", "add"))
    policy.add_argument("learn_id", nargs="?")
    policy.add_argument("--old")
    policy.add_argument("--text")
    policy.add_argument("--file", default="policy.md")
    sessions = areas.add_parser("sessions", add_help=False)
    sessions.add_argument("action", choices=("add", "set", "remove"))
    sessions.add_argument("window")
    sessions.add_argument("fields", nargs="*")
    env = areas.add_parser("env", add_help=False)
    env.add_argument("action", choices=("set",))
    env.add_argument("settings", nargs="+")
    for each in (policy, sessions, env):
        each.add_argument("--quote")
        each.add_argument("--dry-run", action="store_true")
    return parser


def stdin_wanted(args: argparse.Namespace) -> bool:
    given = [value for value in (getattr(args, "text", None), getattr(args, "old", None)) if value == STDIN]
    if len(given) > 1:
        raise ConfigRefused("only one of --text and --old can be read from stdin (-)")
    return bool(given)


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(list(argv))
    place = Place(Path(args.config_dir), Path(args.state_dir), Path(args.sessions_file), args.orchestrator)
    ledger.configure_from_environment(command="config")
    try:
        stdin = sys.stdin.read() if stdin_wanted(args) else None
        return run(args, place, stdin, datetime.now(UTC))
    except ConfigRefused as refused:
        print(f"bosun config: {refused}", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
