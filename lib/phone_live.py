"""`bosun phone report`'s world: the Mac's real facts, gathered into lib/phone_report.py's PhoneFacts, and the
report printed (design: docs/design/phone-relay.md). Run by libexec/bosun-phone, which passes the config it
has loaded in the environment (BOSUN_STATE_DIR, BOSUN_SESSION_NAME, BOSUN_TMUX_SOCKET, BOSUN_DAYS,
BOSUN_START_TIME, BOSUN_AWAKE_UNTIL, BOSUN_START_AT_LOGIN, BOSUN_MAC_NAME, BOSUN_DEPLOYMENT,
BOSUN_UPDATE_CHANNEL).

    phone_live.py report [--json]      print the report (always JSON; a person has no use for another form)
    phone_live.py due                  which of the slow cache's parts are due: "update", "wake", or nothing
    phone_live.py refresh-slow --wake yes|no|skip
                                       refresh the parts that are due. The wake answer is the shell's (sudo is
                                       asked about bosun's own pmset arguments there). Run detached, by `bosun
                                       phone refresh-slow`, and never waited for

Only reads, but for the slow cache (`phone-slow.json`, in the state folder). Two things are too slow to wait
for in a report: whether a newer bosun exists (a look at the origin, every 6 hours) and whether the wake needs
a password (`sudo -n -l pmset`, every 10 minutes). A report reads the cache and, when a part is due, starts a
detached `bosun phone refresh-slow` and goes on; the first report has neither part, and leaves both out. A
refresh records the attempt's time even when it learned nothing (offline), so a failure is not tried at every
report, and the command holds a lock, so two never run at once."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import activity
import agent_state
import console_data
import console_ledger
import install_paths
import phone_report
import update_check
import update_lookup
import versions
from agent_files import Ask
from phone_report import PhoneFacts, WindowFacts


ROOT = Path(__file__).resolve().parents[1]
SLOW_FILE = "phone-slow.json"
UPDATE_EVERY = timedelta(hours=6)
WAKE_EVERY = timedelta(minutes=10)
COMMAND_SECONDS = 10
NANOSECONDS = 1e9
IDLE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')

Run = Callable[[list[str]], str]


def run_command(argv: list[str]) -> str:
    """<argv>'s output, no terminal for its input; OSError or TimeoutExpired when it cannot be had."""
    done = subprocess.run(  # our own read-only commands, no shell
        argv,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=COMMAND_SECONDS,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    return done.stdout


# ---- idle time -------------------------------------------------------------------------------------------


def parse_idle(text: str) -> float | None:
    """Seconds of idle time from `ioreg -c IOHIDSystem -d 4`'s HIDIdleTime (nanoseconds); None when absent."""
    found = IDLE.search(text)
    return int(found[1]) / NANOSECONDS if found else None


def idle_seconds(run: Run = run_command) -> float | None:
    """How long the Mac has had no keyboard or mouse input; None when it cannot be read."""
    try:
        return parse_idle(run(["ioreg", "-c", "IOHIDSystem", "-d", "4"]))
    except (OSError, subprocess.SubprocessError):
        return None


# ---- the slow cache --------------------------------------------------------------------------------------


def read_slow(state_dir: Path) -> dict[str, Any]:
    """The cache's parts, {} when there is none or it cannot be read."""
    try:
        found = json.loads((state_dir / SLOW_FILE).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _at(part: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(part["at"])
    except (KeyError, TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _is_due(part: Any, now: datetime, every: timedelta) -> bool:
    at = _at(part)
    return at is None or now - at >= every or at - now > every  # a clock moved back counts as due


def due(cache: Mapping[str, Any], now: datetime) -> tuple[bool, bool]:
    """(the update look is due, the wake check is due)."""
    return _is_due(cache.get("update"), now, UPDATE_EVERY), _is_due(cache.get("wake"), now, WAKE_EVERY)


def slow_facts(
    state_dir: Path, now: datetime, start_refresh: Callable[[], None]
) -> tuple[str | None, bool | None]:
    """(the newer version, whether the wake needs a password) as the cache last had them, None for what it
    never learned; with a part due, <start_refresh> is called (once) and the answer is not waited for."""
    cache = read_slow(state_dir)
    if any(due(cache, now)):
        start_refresh()
    available = (cache.get("update") or {}).get("available")
    needs = (cache.get("wake") or {}).get("needsPassword")
    return (
        available if isinstance(available, str) and available else None,
        needs if isinstance(needs, bool) else None,
    )


def write_slow(
    state_dir: Path,
    *,
    update: tuple[str | None, datetime] | None = None,
    wake: tuple[bool | None, datetime] | None = None,
) -> None:
    """Record a refresh: the newer version (None: none or unknown) and/or the wake answer, with the time of
    the attempt; the part not given stays as it was. The file is replaced whole."""
    cache = read_slow(state_dir)
    if update is not None:
        cache["update"] = {"at": update[1].isoformat(timespec="seconds"), "available": update[0]}
    if wake is not None:
        cache["wake"] = {"at": wake[1].isoformat(timespec="seconds"), "needsPassword": wake[0]}
    state_dir.mkdir(parents=True, exist_ok=True)
    temporary = state_dir / f".{SLOW_FILE}.{os.getpid()}"
    temporary.write_text(json.dumps(cache) + "\n")
    os.replace(temporary, state_dir / SLOW_FILE)


def newer_version(answer: Mapping[str, Any]) -> str | None:
    """The version `bosun update --check`'s answer says is available and not skipped; None otherwise."""
    latest = answer.get("latest")
    if not answer.get("available") or answer.get("skipped") or not isinstance(latest, Mapping):
        return None
    version = latest.get("version")
    return version if isinstance(version, str) and version else None


def start_refresh(bosun: str) -> None:
    """`bosun phone refresh-slow`, detached: no input or output of ours, a session of its own, never waited
    for."""
    with contextlib.suppress(OSError):  # the report goes on without it; the next one tries again
        subprocess.Popen(  # our own command, no shell
            [bosun, "phone", "refresh-slow"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


# ---- the Mac -----------------------------------------------------------------------------------------------


def bosun_version() -> str:
    """The release this version is (the install repository's local tags, no network), else its commit's short
    id."""
    try:
        commit = versions.commit_of(ROOT)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return ""
    if install_paths.is_version_folder(ROOT):
        repo = ROOT.parent / install_paths.REPO
        try:
            done = versions.git("--git-dir", str(repo), "show-ref", "--tags", "-d")
        except (OSError, subprocess.SubprocessError):
            return commit[: update_check.SHORT]
        tags = update_check.parse_ls_remote(done.stdout.replace(" ", "\t")) if done.returncode == 0 else []
        return update_check.version_at(commit, tags) or commit[: update_check.SHORT]
    return commit[: update_check.SHORT]


def schedule(env: Mapping[str, str]) -> dict[str, Any] | None:
    """The schedule as the phone names it; None when the config gave none."""
    if not env.get("BOSUN_DAYS"):
        return None
    return {
        "days": env["BOSUN_DAYS"],
        "start": env.get("BOSUN_START_TIME", ""),
        "awakeUntil": env.get("BOSUN_AWAKE_UNTIL", ""),
        "startAtLogin": env.get("BOSUN_START_AT_LOGIN") == "1",
    }


def session_created(env: Mapping[str, str], run: Run) -> datetime | None:
    """When the tmux session was made; None when there is none (bosun is stopped)."""
    socket = env.get("BOSUN_TMUX_SOCKET")
    argv = ["tmux", *(["-L", socket] if socket else [])]
    argv += ["list-sessions", "-F", "#{session_name}\t#{session_created}"]
    wanted = env.get("BOSUN_SESSION_NAME") or "bosun"
    try:
        for line in run(argv).splitlines():
            name, _, created = line.rpartition("\t")
            if name == wanted:
                return datetime.fromtimestamp(int(created), UTC)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def _held_titles(state_dir: Path) -> Callable[[str], str | None]:
    try:
        items = list(
            console_data.parse_ledger((state_dir / console_data.LEDGER_FILE).read_text())
            .get("items", {})
            .values()
        )
    except (OSError, ValueError):
        items = []

    def title_of(window: str) -> str | None:
        active = activity.active_item(activity.held(items, window, console_ledger.item_open))
        return str(active.get("title") or "") or None if active else None

    return title_of


def _ask_of(
    agent: Mapping[str, Any], harness: str, state_dir: Path, window: str, now: datetime
) -> Ask | None:
    """What the window asks, through its agent's profile: no reader there is a dialog."""
    if agent.get("status") != "waiting":
        return None
    module = agent_state.AGENTS.get(harness)
    reader = module.PROFILE.asks if module else None
    return reader.read(agent, state_dir, window) if reader else _dialog(agent, window, now)


def _dialog(agent: Mapping[str, Any], window: str, now: datetime) -> Ask:
    """A waiting window with no asks reader: a dialog. Its key never depends on the clock (a record with no
    statusUpdatedAt is wait-0: the ask id also holds the window pid and session)."""
    changed = agent.get("statusUpdatedAt")
    stamp = int(changed) if isinstance(changed, (int, float)) else 0
    since = datetime.fromtimestamp(stamp / 1000, UTC) if stamp else now
    return Ask(
        key=f"wait-{stamp}",
        kind="dialog",
        tool="",
        title=f"{window} waits for you",
        body="It asks something at the Mac.",
        options=(),
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect="Answer it at the Mac.",
        started=since,
    )


def _since(agent: Mapping[str, Any]) -> datetime | None:
    changed = agent.get("statusUpdatedAt")
    return datetime.fromtimestamp(changed / 1000, UTC) if isinstance(changed, (int, float)) else None


def _window(
    entry: Mapping[str, Any],
    agent: Mapping[str, Any],
    state_dir: Path,
    title_of: Callable[[str], str | None],
    now: datetime,
) -> WindowFacts:
    name = str(entry.get("name") or "")
    harness = str(agent.get("harness") or entry.get("harness") or "")
    return WindowFacts(
        name=name,
        agent=harness,
        version=agent.get("version") or None,
        pid=int(agent.get("pid") or 0),
        session=str(agent.get("sessionId") or ""),
        status=str(agent.get("status") or "idle"),
        status_since=_since(agent),
        item_title=title_of(name),
        ask=_ask_of(agent, harness, state_dir, name, now),
    )


def window_facts(
    entries: Sequence[Mapping[str, Any]],
    state_dir: Path,
    title_of: Callable[[str], str | None],
    now: datetime,
) -> tuple[WindowFacts, ...]:
    """One WindowFacts per window an agent runs in (`bosun sessions --json`'s entries)."""
    return tuple(
        _window(entry, entry["agent"], state_dir, title_of, now)
        for entry in entries
        if isinstance(entry.get("agent"), Mapping)
    )


def sessions(run: Run, bosun: str) -> list[Mapping[str, Any]]:
    """`bosun sessions --json`'s windows; none when it cannot be had or is no list (the report goes on)."""
    try:
        found = json.loads(run([bosun, "sessions", "--json"]) or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return [entry for entry in found if isinstance(entry, Mapping)] if isinstance(found, list) else []


def facts(
    env: Mapping[str, str],
    now: datetime,
    *,
    run: Run = run_command,
    spawn: Callable[[], None] | None = None,
) -> PhoneFacts:
    """The Mac's facts now. <run> runs a read-only command; <spawn> starts the slow cache's refresh."""
    state_dir = Path(env["BOSUN_STATE_DIR"])
    bosun = str(ROOT / "bin" / "bosun")
    entries = sessions(run, bosun)
    update_available, wake_needs_password = slow_facts(
        state_dir, now, spawn or (lambda: start_refresh(bosun))
    )
    since = session_created(env, run)
    return PhoneFacts(
        deployment=env.get("BOSUN_DEPLOYMENT") or None,
        mac_name=env.get("BOSUN_MAC_NAME") or None,
        bosun_version=bosun_version(),
        running=since is not None,
        since=since,
        schedule=schedule(env),
        wake_needs_password=wake_needs_password,
        update_available=update_available,
        idle_seconds=idle_seconds(run),
        now=now,
        windows=window_facts(entries, state_dir, _held_titles(state_dir), now),
        watch=(),
    )


# ---- the commands ------------------------------------------------------------


def refresh_slow(env: Mapping[str, str], wake: str, now: datetime) -> None:
    """Refresh the parts that are due: the update look (through update_lookup, a problem being no update) and
    the wake answer the shell gave (`yes`: sudo allows the pmset command without a password, `no`: it
    does not, `skip`: not asked)."""
    state_dir = Path(env["BOSUN_STATE_DIR"])
    update_due, wake_due = due(read_slow(state_dir), now)
    if update_due:
        answer = update_lookup.answer(env.get("BOSUN_UPDATE_CHANNEL") or "releases", state_dir)
        write_slow(state_dir, update=(newer_version(answer), now))
    if wake_due and wake != "skip":
        write_slow(state_dir, wake=(wake == "no", now))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun phone", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report").add_argument("--json", action="store_true")
    commands.add_parser("due")
    commands.add_parser("refresh-slow").add_argument("--wake", choices=("yes", "no", "skip"), required=True)
    return parser


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(list(argv))
    now = datetime.now(UTC)
    if args.command == "report":
        print(json.dumps(phone_report.report(facts(os.environ, now)), indent=2 if args.json else None))
        return 0
    if args.command == "due":
        update_due, wake_due = due(read_slow(Path(os.environ["BOSUN_STATE_DIR"])), now)
        print(" ".join(name for name, is_due in (("update", update_due), ("wake", wake_due)) if is_due))
        return 0
    refresh_slow(os.environ, args.wake, now)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
