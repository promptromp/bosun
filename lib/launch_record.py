"""What each window was launched with (docs/design/update.md, "Bringing the agents along").

`bosun launch` records, in $BOSUN_STATE_DIR/launches/<session>/<window>.json (a tmux session of its
own, such as wake-test's, keeps records of its own), the commit of the bosun it ran from, a
fingerprint of what it handed the agent, and what starts the window the same way again: the agent,
the model and effort it ran with, its directory, and the --model or --effort launch was given (""
for none; a window `send --new` opened keeps them). An update restarts a window on the agent it was
launched on, with that model and effort when the configured agent is another one.

A record also says whether its window is open (`open`): `bosun launch` writes it open when it runs
in a pane of bosun's tmux server, tmux's window-unlinked hook marks it closed when the window closes
while its session goes on (`bosun hook window-closed`), and `bosun stop` marks every window of the
session closed. A record still open for a window the session does not have was lost with the tmux
server, not closed, and `bosun start` opens it again (`reopen`): the windows `send --new` opened come
back after a loss, never after a stop (docs/design/tmux-server.md).

`bosun launch --fingerprint <window>` prints the fingerprint it would hand it now. Where the two
differ, a session runs with launch inputs an update changed (its settings, its hooks, the launch
command, the plugin), and only a restart gives it the new ones. Everything else it uses (a bosun
command, a hook's code) runs from the install link, which an update switches; so the two are compared
after the switch.

The fingerprint has two parts:
- `args`: the agent's arguments, as `build_agent_args` makes them for the conversation name
  `<conversation>` (a new day's or a fresh conversation's name is no launch input), with the text
  after `--append-system-prompt` left out: the orchestrator's policy, which a running session is
  asked to re-read instead, or a repo window's ontology rules, which count through their file;
- `files`: the content of every file under an argument that is a path inside the install (the
  plugin folder, a settings file), read through that path, as the agent reads it, and of every
  file the launch put the text of into an argument and names as such (`--text-from`: a repo
  window's `orchestrator/knowledge.md`, with BOSUN_KNOWLEDGE_ENABLED=1). So the plugin's `chores.md`
  and a repo window's rules are launch inputs, and `policy.md` (with the rules in the orchestrator's
  policy), whose text goes in as an argument and is re-read, is not. Without a `--text-from` the
  fingerprint is what it was before the rules existed.

`launch --fingerprint` reads those files from its own version's folder instead (`root`): the new
version's, before an update switches the link to it, so that the plan says which windows need a
restart before anything changes. The paths in the fingerprint are still the install's.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LAUNCHES_DIR = "launches"
POLICY_FLAG = "--append-system-prompt"
POLICY = "<policy>"  # what stands for the policy's text in the `args` part


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def launch_args(args: Sequence[str]) -> list[str]:
    """<args> with the value after each --append-system-prompt replaced by POLICY."""
    return [POLICY if i > 0 and args[i - 1] == POLICY_FLAG else arg for i, arg in enumerate(args)]


def _in_install(arg: str, install: Path) -> bool:
    path = Path(arg)
    return path.is_absolute() and path.is_relative_to(install)


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_from(arg: str, install: Path, root: Path | None) -> Path:
    """Where the file or folder <arg> names under <install> is read: through it, or from <root>."""
    path = Path(arg)
    return path if root is None else root / path.relative_to(install)


def _files_under(path: Path) -> list[list[str]]:
    """[relative path, content digest] for <path> itself (a file) or each file below it (a folder)."""
    if path.is_file():
        return [["", _file_digest(path)]]
    found = sorted(p for p in path.rglob("*") if p.is_file())
    return [[p.relative_to(path).as_posix(), _file_digest(p)] for p in found]


def fingerprint(
    args: Sequence[str], install: Path, root: Path | None = None, texts: Sequence[str] = ()
) -> dict[str, str]:
    """{"args": <digest>, "files": <digest>} of what an agent launched with <args> starts from, for
    the install at <install> (the path the arguments name), its files read through it, or from the
    version folder <root> when given (what a launch from <root> would hand over once the link leads
    there). <texts>: files in the install whose text the launch put into an argument, counted with
    the files after them. A path that is not there counts as one with no files."""
    files = [
        [arg, *entry]
        for arg in [*args, *texts]
        if _in_install(arg, install)
        for entry in _files_under(_read_from(arg, install, root))
    ]
    return {"args": _digest(launch_args(args)), "files": _digest(files)}


@dataclass(frozen=True)
class Launch:
    """What a window was launched with, and what starts it the same way again."""

    commit: str  # bosun's, or "unknown"
    harness: str
    fingerprint: dict[str, str]
    dir: str
    model: str  # what it ran with; "-" for the agent's default
    effort: str
    model_override: str = ""  # the --model launch was given; "" for none
    effort_override: str = ""


def _file_name(name: str) -> str:
    return name.replace("/", "_")


def file_of(state_dir: Path, session: str, window: str, suffix: str) -> Path:
    """The file <window>'s launches keep under <suffix> (lib/common.sh's launch_error_file and its kin)."""
    return state_dir / LAUNCHES_DIR / _file_name(session) / f"{_file_name(window)}{suffix}"


def record_path(state_dir: Path, session: str, window: str) -> Path:
    return file_of(state_dir, session, window, ".json")


def record(state_dir: Path, session: str, window: str, launch: Launch, *, is_open: bool = False) -> None:
    """Record <window>'s launch, replacing its last one; <is_open>: it runs in a window of the session."""
    data = {"session": session, "window": window, **dataclasses.asdict(launch), "open": is_open}
    write(record_path(state_dir, session, window), data)


def write(path: Path, data: dict[str, Any]) -> None:
    """<data> as the record at <path>: written beside, then renamed over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def recorded(state_dir: Path, session: str, window: str) -> dict[str, Any] | None:
    """<window>'s last launch as recorded; None if it has none, or none that can be read."""
    try:
        data = json.loads(record_path(state_dir, session, window).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def mark_closed(state_dir: Path, session: str, window: str) -> bool:
    """<window>'s record marked closed; False if it has none, or none that says it is open."""
    data = recorded(state_dir, session, window)
    if data is None or data.get("open") is not True:
        return False
    write(record_path(state_dir, session, window), {**data, "open": False})
    return True


def _open_windows(state_dir: Path, session: str) -> list[str]:
    """The windows of <session> whose record says they are open, by name."""
    folder = record_path(state_dir, session, "x").parent
    names = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("open") is True and isinstance(data.get("window"), str):
            names.append(data["window"])
    return sorted(names)


def close_all(state_dir: Path, session: str) -> list[str]:
    """Every window of <session> marked closed (`bosun stop`): the windows it marked."""
    return [name for name in _open_windows(state_dir, session) if mark_closed(state_dir, session, name)]


def reopen(state_dir: Path, session: str, skip: Sequence[str]) -> list[str]:
    """The windows of <session> to open again: recorded open, and not in <skip> (the window list, which starts
    them anyway)."""
    return [name for name in _open_windows(state_dir, session) if name not in set(skip)]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="launch_record.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    print_it = commands.add_parser("fingerprint", help="print the fingerprint of <args> as JSON")
    write_it = commands.add_parser("record", help="record a window's launch with <args>", allow_abbrev=False)
    show_it = commands.add_parser("show", help="print a window's record as JSON; exit 1 if it has none")
    closed = commands.add_parser("closed", help="mark a window's record closed")
    close_every = commands.add_parser("close-all", help="mark every window of the session closed; print them")
    reopen_them = commands.add_parser("reopen", help="print the windows to open again, one a line")
    for sub in (write_it, show_it, closed, close_every, reopen_them):
        sub.add_argument("--state-dir", type=Path, required=True)
        sub.add_argument("--session", required=True)
    for sub in (write_it, show_it, closed):
        sub.add_argument("--window", required=True)
    write_it.add_argument("--open", action="store_true", help="it runs in a window of the session")
    reopen_them.add_argument("--skip", action="append", default=[], help="a window the window list starts")
    write_it.add_argument("--commit", required=True)
    write_it.add_argument("--harness", required=True)
    write_it.add_argument("--dir", required=True)
    write_it.add_argument("--model", required=True)
    write_it.add_argument("--effort", required=True)
    write_it.add_argument("--model-override", default="")
    write_it.add_argument("--effort-override", default="")
    print_it.add_argument("--root", type=Path, help="read the files under --install from this folder")
    for sub in (print_it, write_it):
        sub.add_argument("--install", type=Path, required=True)
        sub.add_argument(
            "--text-from",
            action="append",
            default=[],
            help="a file whose text the launch put into an argument",
        )
        sub.add_argument("args", nargs="*", help="the agent's arguments, after --")
    return parser


def _windows_command(args: argparse.Namespace) -> int:
    """closed, close-all and reopen."""
    if args.command == "closed":
        mark_closed(args.state_dir, args.session, args.window)
        return 0
    if args.command == "close-all":
        names = close_all(args.state_dir, args.session)
    else:
        names = reopen(args.state_dir, args.session, args.skip)
    print("\n".join(names), end="\n" if names else "")
    return 0


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    if args.command in ("closed", "close-all", "reopen"):
        return _windows_command(args)
    if args.command == "show":
        shown = recorded(args.state_dir, args.session, args.window)
        if shown is None:
            return 1
        print(json.dumps(shown, sort_keys=True))
        return 0
    fp = fingerprint(args.args, args.install, getattr(args, "root", None), args.text_from)
    if args.command == "fingerprint":
        print(json.dumps(fp, sort_keys=True))
        return 0
    ran_with = {"model": args.model, "effort": args.effort}
    overrides = {"model_override": args.model_override, "effort_override": args.effort_override}
    launch = Launch(args.commit, args.harness, fp, args.dir, **ran_with, **overrides)
    record(args.state_dir, args.session, args.window, launch, is_open=args.open)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
