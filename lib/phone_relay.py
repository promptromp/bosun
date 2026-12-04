"""`bosun phone relay`'s Python side (design: docs/design/phone-relay.md): the relay's bundle checked and
placed for `on`, the deployment id written once, and `status`. libexec/bosun-phone renders and loads the
launchd job (lib/common.sh's render_relay_plist and reload_job, as for bosun's other jobs) and turns it off.

    phone_relay.py place --to <placed bundle> [--bundle <path>]
        <path> checked (its structure, CFBundleIdentifier the publisher's bundle id + ".probe",
        `codesign --verify --deep --strict`) and copied to <placed bundle>, replacing what is there whole;
        without --bundle the bundle already placed is checked where it is, and none there is exit 1, naming
        --bundle. A signature that is not the publisher's Developer ID (`codesign -R`, as lib/app_install.py
        checks bosun.app) is a warning on stderr, never a refusal: a build of your own runs here, though
        iCloud may refuse it. With BOSUN_DEPLOYMENT unset, it is written to bosun.env once, from the Mac's
        LocalHostName as `bosun init` makes it, and printed as `BOSUN_DEPLOYMENT=<id>`. Exit 1, in one line on
        stderr, when refused.
    phone_relay.py status --label <label> --bundle <placed bundle> --state <dir> [--json]
        the job's state (`launchctl print`) and the relay's own `status --json` passed through; a relay that
        has no such command, or fails it, is `relay: null` with why, never a failure (exit 0).

Every tool runs through one runner (`Runner`, as lib/app_install.py's), so the tests fake them all."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_release
import init
import init_detect
import init_plan
from app_install import Run, Runner
from app_release import Publisher


ROOT = Path(__file__).resolve().parents[1]
RELAY_SUFFIX = ".probe"  # the relay's bundle id: the publisher's own and this (phone/Config/Base.xcconfig)
TOOL_SECONDS = 120  # codesign over the whole bundle
# `launchctl print` and the relay's own status, which answer at once: doctor never hangs on either
STATUS_SECONDS = 10
JOB_FIELDS = {"\tstate": "state", "\tlast exit code": "lastExitCode"}
LOGIN_ITEM_UNKNOWN = "unknown"  # until the relay reports `loginItem` (a follow-up proposed to the phone side)
WRITTEN_BY = "bosun phone relay on"


class RelayError(Exception):
    """Refused, in the one line it is shown as."""


@dataclass(frozen=True)
class Placed:
    bundle: Path
    warnings: tuple[str, ...] = ()
    deployment: str | None = None  # the id written to bosun.env now; None when it was set already


def run_tool(argv: Sequence[str], seconds: float = TOOL_SECONDS) -> Run:
    """The real runner: <argv> with no shell, no input and a time limit of <seconds>, its output kept."""
    try:
        done = subprocess.run(  # codesign, launchctl or the relay's own status: no shell
            list(argv),
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=seconds,
            stdin=subprocess.DEVNULL,
        )
    except (FileNotFoundError, PermissionError) as error:
        return Run(127, "", f"{argv[0]}: {error.strerror}")
    except subprocess.TimeoutExpired:
        return Run(124, "", f"{argv[0]} did not finish in {seconds:g} s")
    return Run(done.returncode, done.stdout, done.stderr)


def read_publisher(root: Path = ROOT) -> Publisher:
    return app_release.read_publisher(root)


def relay_bundle_id(publisher: Publisher) -> str:
    return publisher.bundle_id + RELAY_SUFFIX


def relay_bundle_id_of(root: Path) -> str:
    """The relay's bundle id from <root>'s app/publisher.json (render_relay_plist reads it the same way)."""
    return relay_bundle_id(read_publisher(root))


def local_host_name() -> str:
    return init_detect.mac_names()[1]


# ---- the bundle ------------------------------------------------------------------------------------------


def executable_of(bundle: Path) -> Path | None:
    """The bundle's program (Contents/MacOS/<CFBundleExecutable>), None when its Info.plist names none."""
    info = app_release.read_info(bundle)
    name = info.get("CFBundleExecutable") if info else None
    if not isinstance(name, str) or not name or "/" in name:
        return None
    return bundle / "Contents" / "MacOS" / name


def bundle_problem(bundle: Path, wanted: str) -> str | None:
    """Why <bundle> is not a relay bundle of bundle id <wanted>, or None."""
    why = app_release.not_ours(bundle, wanted)
    if why:
        return why.replace("the publisher's", "the relay's")
    program = executable_of(bundle)
    if program is None:
        return "its Info.plist names no CFBundleExecutable"
    if not program.is_file() or not os.access(program, os.X_OK):
        return f"it has no executable Contents/MacOS/{program.name}"
    return None


def signature_problem(bundle: Path, run: Runner) -> str | None:
    done = run(["codesign", "--verify", "--deep", "--strict", str(bundle)])
    if done.returncode == 0:
        return None
    return f"its signature does not verify: {done.last_line.removeprefix(f'{bundle}: ')}"


def developer_id_warning(bundle: Path, publisher: Publisher, run: Runner) -> str | None:
    """A warning unless the bundle is signed with the publisher's Developer ID: the requirement is checked by
    codesign against the certificates, never read from what codesign prints."""
    try:
        requirement = app_release.requirement(relay_bundle_id(publisher), publisher.team_id)
    except app_release.AppError as error:
        return f"its Developer ID cannot be checked ({error}); iCloud may refuse a build that is not"
    done = run(["codesign", "--verify", "--strict", "-R", f"={requirement}", str(bundle)])
    if done.returncode == 0:
        return None
    return (
        f"it is not signed with the publisher's Developer ID ({publisher.team_id}): it runs on this Mac, but "
        "iCloud may refuse it (phone/build.sh relay makes the Developer ID build)"
    )


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0: only asks whether the process is there
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # there, and another user's
    return True


def sweep_leftovers(placed: Path, alive: Callable[[int], bool] = pid_alive) -> list[Path]:
    """What a `relay on` cut short left beside <placed>: `.<name>.new-<pid>` and `.<name>.old-<pid>`, by their
    exact names, whose pid is no longer running (one that runs is another `on` at work), removed; the ones
    removed."""
    pattern = re.compile(rf"\.{re.escape(placed.name)}\.(?:new|old)-([0-9]+)")
    swept = []
    for entry in placed.parent.iterdir() if placed.parent.is_dir() else ():
        found = pattern.fullmatch(entry.name)
        if found and not entry.is_symlink() and not alive(int(found.group(1))):
            shutil.rmtree(entry, ignore_errors=True)
            swept.append(entry)
    return swept


def place(source: Path, placed: Path, check: Callable[[Path], str | None]) -> None:
    """<source> copied to <placed>, replacing what is there whole: copied beside it first, then renamed. The
    copy is checked where it lands (<check>: a problem, or None); one with a problem is removed, the bundle
    that was there put back, and RelayError raised."""
    placed.parent.mkdir(parents=True, exist_ok=True)
    sweep_leftovers(placed)
    fresh = placed.with_name(f".{placed.name}.new-{os.getpid()}")
    aside = placed.with_name(f".{placed.name}.old-{os.getpid()}")
    shutil.rmtree(fresh, ignore_errors=True)
    shutil.copytree(source, fresh, symlinks=True)
    if placed.exists():
        placed.rename(aside)
    fresh.rename(placed)
    problem = check(placed)
    if problem:
        shutil.rmtree(placed, ignore_errors=True)
        if aside.exists():
            aside.rename(placed)
        raise RelayError(f"refused the copy placed at {placed}: {problem}; the relay there before stays")
    shutil.rmtree(aside, ignore_errors=True)


# ---- the deployment id -------------------------------------------------------------------------------------


def write_deployment(env: Mapping[str, str], host: Callable[[], str]) -> str | None:
    """BOSUN_DEPLOYMENT written to bosun.env from <host>() (the LocalHostName, asked only now), as
    `bosun init` makes it, when the config has none; the id written, or None when there was one."""
    if env.get("BOSUN_DEPLOYMENT"):
        return None
    deployment = init_plan.deployment_from(host())
    path = Path(env["BOSUN_CONFIG_DIR"]) / "bosun.env"
    found = path.exists()
    text = path.read_text() if found else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    init.write_with_backup(
        path,
        init_plan.set_settings(text, {"BOSUN_DEPLOYMENT": deployment}, by=WRITTEN_BY),
        stamp,
        found=found,
    )
    return deployment


# ---- on ----------------------------------------------------------------------------------------------------


def on(
    bundle: Path | None,
    placed: Path,
    env: Mapping[str, str],
    run: Runner,
    *,
    publisher: Publisher,
    host: Callable[[], str],
) -> Placed:
    """`relay on`'s checks and placing: <bundle> (or, without it, the one at <placed>) checked, a signature
    that is not the publisher's Developer ID a warning, copied to <placed>, the deployment id written once."""
    source = bundle or placed
    if bundle is None and not placed.exists():
        raise RelayError(f"no relay is placed at {placed}: give its bundle with --bundle <path>")

    def check(root: Path) -> str | None:
        return bundle_problem(root, relay_bundle_id(publisher)) or signature_problem(root, run)

    problem = check(source)
    if problem:
        raise RelayError(f"refused {source}: {problem}")
    warning = developer_id_warning(source, publisher, run)
    if bundle is not None and bundle.resolve() != placed.resolve():
        place(bundle, placed, check)
    return Placed(placed, (warning,) if warning else (), write_deployment(env, host))


# ---- status ------------------------------------------------------------------------------------------------


def job_fields(printed: str) -> dict[str, Any]:
    """The job's top-level state and last exit code from `launchctl print` (the first of each: the lines under
    it, a process or a dispatch source, say state too)."""
    found: dict[str, Any] = {"loaded": True, "state": None, "lastExitCode": None}
    for line in printed.splitlines():
        key, _, value = line.partition(" = ")
        field = JOB_FIELDS.get(key)
        if field and found[field] is None:
            found[field] = value.strip()
    return found


def job_state(label: str, run: Runner) -> dict[str, Any]:
    done = run(["launchctl", "print", f"gui/{os.getuid()}/{label}"])
    if done.returncode != 0:
        return {"loaded": False, "state": None, "lastExitCode": None}
    return job_fields(done.stdout)


def relay_status(bundle: Path, state: Path, run: Runner) -> tuple[dict[str, Any] | None, str | None]:
    """The relay's own `status --json`, or None and why: no relay placed, or a status it cannot give."""
    program = executable_of(bundle)
    if program is None or not program.is_file():
        return None, f"no relay is placed at {bundle}"
    done = run([str(program), "status", "--json", "--state", str(state)])
    if done.returncode != 0:
        return None, f"the relay's status --json failed: {done.last_line}"
    try:
        found = json.loads(done.stdout)
    except ValueError:
        found = None
    if not isinstance(found, dict):
        return None, "the relay's status --json printed no JSON object (a relay older than it?)"
    return found, None


def status(label: str, bundle: Path, state: Path, run: Runner) -> dict[str, Any]:
    """`relay status --json`: the job, the placed bundle, the Login Items switch, the relay's own status."""
    relay, why = relay_status(bundle, state, run)
    login = relay.get("loginItem") if relay else None
    return {
        "label": label,
        "job": job_state(label, run),
        "bundle": str(bundle) if bundle.exists() else None,
        "loginItem": login if isinstance(login, str) and login else LOGIN_ITEM_UNKNOWN,
        "relay": relay,
        "relayError": why,
    }


def _job_line(job: Mapping[str, Any]) -> str:
    if not job.get("loaded"):
        return "job: not loaded (bosun phone relay on loads it)"
    code = job.get("lastExitCode")
    return f"job: {job.get('state') or 'loaded'}" + (f", last exit code {code}" if code else "")


def status_text(found: Mapping[str, Any]) -> str:
    """`relay status` for a person: a line each."""
    lines = [f"relay {found.get('label')}", _job_line(found.get("job") or {})]
    lines.append(f"bundle: {found.get('bundle') or 'none placed'}")
    lines.append(f"Login Items: {found.get('loginItem')}")
    relay = found.get("relay")
    if isinstance(relay, Mapping):
        keys = ("health", "lastGoodPoll", "lastError", "pausedUntil", "openAsks", "build")
        lines.extend(f"{key}: {relay[key]}" for key in keys if relay.get(key) not in (None, ""))
    else:
        lines.append(f"relay: {found.get('relayError')}")
    return "\n".join(lines)


def _stopped_line(found: Mapping[str, Any], job: Mapping[str, Any]) -> tuple[str, str]:
    """A job loaded but not running: a warning, with its state and last exit code."""
    code = job.get("lastExitCode")
    exited = f", last exit code {code}" if code else ""
    state = job.get("state") or "no state"
    return "warn", (
        f"relay: launchd job {found.get('label')} loaded but not running ({state}{exited}); "
        "bosun phone relay status says more"
    )


def _running_line(found: Mapping[str, Any]) -> tuple[str, str]:
    """A running relay: its health, last good poll and last error, or why its own status says nothing."""
    relay = found.get("relay")
    if not isinstance(relay, Mapping):
        return "ok", f"relay: running; its own status: {found.get('relayError')}"
    said = [f"{key} {relay[key]}" for key in ("health", "lastGoodPoll", "lastError") if relay.get(key)]
    return "ok", "relay: running" + (f" ({'; '.join(said)})" if said else "")


def doctor_line(found: Mapping[str, Any]) -> tuple[str, str]:
    """`bosun doctor`'s line from <found> (status): `ok` or `warn`, and the line. A relay that its own status
    cannot be read from says why, as a fact, not an error; a job loaded but not running is a warning."""
    job = found.get("job") or {}
    if not job.get("loaded"):
        if found.get("bundle"):
            return "ok", f"relay: off ({found['bundle']} placed; bosun phone relay on turns it on)"
        return "ok", "relay: not installed"
    if job.get("state") != "running":
        return _stopped_line(found, job)
    return _running_line(found)


# ---- the command -------------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun phone relay", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    placing = commands.add_parser("place")
    placing.add_argument("--to", required=True, type=Path)
    placing.add_argument("--bundle", type=Path)
    showing = commands.add_parser("status")
    showing.add_argument("--label", required=True)
    showing.add_argument("--bundle", required=True, type=Path)
    showing.add_argument("--state", required=True, type=Path)
    showing.add_argument("--json", action="store_true")
    asking = commands.add_parser("doctor")
    asking.add_argument("--label", required=True)
    asking.add_argument("--bundle", required=True, type=Path)
    asking.add_argument("--state", required=True, type=Path)
    return parser


def place_command(args: argparse.Namespace) -> int:
    try:
        placed = on(
            args.bundle, args.to, os.environ, run_tool, publisher=read_publisher(), host=local_host_name
        )
    except (RelayError, app_release.AppError, OSError) as error:
        print(f"bosun: {error}", file=sys.stderr)
        return 1
    for warning in placed.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if placed.deployment:
        print(f"BOSUN_DEPLOYMENT={placed.deployment}")
    return 0


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(list(argv))
    if args.command == "place":
        return place_command(args)

    def quick(argv: Sequence[str]) -> Run:
        return run_tool(argv, seconds=STATUS_SECONDS)

    found = status(args.label, args.bundle, args.state, quick)
    if args.command == "doctor":
        print("\t".join(doctor_line(found)))
    else:
        print(json.dumps(found, indent=2, sort_keys=True) if args.json else status_text(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
