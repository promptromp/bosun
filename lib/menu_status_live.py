"""`bosun status --json`: gathers the facts lib/menu_status.py turns into the object the menu bar app reads
(design: docs/design/menu-bar.md, "The CLI side"), and prints it.

Everything here only reads, and it reads what the console's Sessions view and the watchdog's status read
already: `bosun sessions --json` and `bosun watchdog --facts` through lib/console_live.py's collector (not its
events, Slack watcher and login parts, which the menu does not show), the watchdog's checks through
`watchdog.status_data` (no alert, no de-dup state written) and its gate on a missing session
(`watchdog.session_gate_kind`), the quit record, the update's lock, the console's
running lock, the keep-awake record the morning writes and the last hour of the logs' ERROR lines (the
watchdog's own scan, but never its marks).

The command always prints one JSON object with its `contract` and exits 0, whatever it could not read: a
part that failed becomes a problems line and at least a warning, and a bug in here an object that says so.

    menu_status_live.py [--config-error TEXT]   --config-error: bosun.env could not be read; say so
    menu_status_live.py --doctor-watchdog --state-dir D --log-dir L
        `bosun doctor`'s line on the watchdog's loaded job, judged as this command judges it: "ok" or "warn",
        a tab and the text
"""

from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_files
import console_live
import console_token
import keep_awake
import menu_status
import quit_state
import update_agents
import update_state
import watchdog
from console_live import LiveError, Run
from menu_status import SessionGate, StatusFacts, WatchdogJob


LOG_WINDOW = timedelta(hours=1)
WATCHDOG_ROLE = "watchdog"  # its job's load stamp (watchdog.job_loaded_at)
SCAN_LINES = 5000  # the most lines read back from the end of one log


# ---- the logs ------------------------------------------------------------------------------------


def line_time(line: str) -> datetime | None:
    """The time a log line starts with, if it starts with one."""
    stamped = watchdog.STAMPED.match(line)
    if stamped is None:
        return None
    try:
        return datetime.strptime(stamped["at"], watchdog.STAMP)
    except ValueError:
        return None


def errors_since(path: Path, cutoff: datetime) -> list[tuple[datetime, str]]:
    """The alerting ERROR lines of <path> at or after <cutoff>, oldest first, each with its time (an alerting
    line always starts with one): read back from the end, up to the first line stamped earlier."""
    found = []
    for raw in itertools.islice(agent_files.reversed_lines(path), SCAN_LINES):
        line = raw.decode(errors="replace")
        when = line_time(line)
        if when is not None and when < cutoff:
            break
        if when is not None and watchdog.is_alerting_error(line):
            found.append((when, f"{path.name}: {watchdog.detail(line)}"))
    return found[::-1]


def recent_log_errors(log_dir: Path, now: datetime, cleared: datetime | None = None) -> menu_status.LogErrors:
    """The ERROR lines of the logs the watchdog scans (and only those) from the last hour, as "<log>: <line>",
    but none from before the last clear (<cleared>), and when the newest was logged. A log not written to
    within the hour has none. Nothing is recorded."""
    cutoff = max(now - LOG_WINDOW, cleared or now - LOG_WINDOW)
    found: list[tuple[datetime, str]] = []
    for path in watchdog.scanned_logs(log_dir):
        try:
            if path.stat().st_mtime >= cutoff.timestamp():
                found += errors_since(path, cutoff)
        except FileNotFoundError:  # rotated away while we looked
            continue
    last = max((when for when, _text in found), default=None)
    return menu_status.LogErrors(tuple(text for _when, text in found), last)


def logs_cleared(checks: Mapping[str, Any] | None) -> datetime | None:
    """When you last cleared the problems (the watchdog's state, through its checks' data), if ever."""
    at = (checks or {}).get("logs_acknowledged")
    try:
        return datetime.strptime(at, watchdog.STAMP) if isinstance(at, str) else None
    except ValueError:
        return None


# ---- the rest ------------------------------------------------------------------------------------


GATE_KINDS = {
    watchdog.GATE_OUTSIDE: menu_status.RESTING,
    # The awake window began and the morning run is not yet due (it may be going, or about to): starting
    watchdog.GATE_NOT_DUE: menu_status.STARTING,
    watchdog.GATE_MORNING_RUNNING: menu_status.STARTING,
    watchdog.GATE_NO_MORNING: menu_status.NO_MORNING,
    watchdog.GATE_QUIT: menu_status.QUIT,
}


def gate_of(ctx: watchdog.Context) -> SessionGate:
    """Whether the watchdog expects the session to run now: its own `session_gate_kind` over the context its
    checks are made from, as a fact (never its text). Outside the hours a morning run that is going (Start
    bosun now, the `.now` job's run) is starting, not resting: the watchdog expects no session then, rightly,
    but the menu must not look as if the click did nothing."""
    found = watchdog.session_gate_kind(ctx)
    if found is None:
        return SessionGate(menu_status.EXPECTED)
    if found[0] == watchdog.GATE_STOPPED:
        return SessionGate(menu_status.STOPPED_BY_STOP, watchdog.stopped_today(ctx))
    if (
        found[0] == watchdog.GATE_OUTSIDE
        and ctx.morning_run is not None
        and ctx.morning_run.outcome == "running"
    ):
        return SessionGate(menu_status.STARTING)
    return SessionGate(GATE_KINDS[found[0]])


def load_state(state_dir: Path) -> tuple[watchdog.State, str]:
    """The watchdog's saved state, and what it said if it could not be read (it prints that and starts
    afresh, which must not reach this command's stdout)."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        state = watchdog.State.load(state_dir)
    text = said.getvalue().strip()
    return state, watchdog.detail(text) if text else ""


def watchdog_view(
    config: watchdog.Config, watchdog_facts: dict[str, Any], now: datetime
) -> tuple[dict[str, Any], SessionGate, str]:
    """The watchdog's checks as data and its gate, from one set of inputs and one loading of its state
    (read-only), and what it said about the state if that could not be read."""
    inputs = console_live.watchdog_inputs(config, watchdog_facts, now)
    state, note = load_state(config.state_dir)
    checks = watchdog.status_data(inputs, watchdog.CHECKS, state)
    return checks, gate_of(inputs.context(state)), note


def update_facts(state_dir: Path) -> tuple[bool, tuple[str, ...]]:
    """Whether an update's own run runs now (not the check-in loop's turn at the windows one handed
    over: update_state.update_runs), and the windows it waits for (it names none unless it is running)."""
    if not update_state.update_runs(state_dir):
        return False, ()
    record = update_state.read(state_dir)
    # its own wait's windows only: a record an earlier update left (the running one plans, or asks first)
    # is told as handed over (update_owed)
    own = record is not None and record.step == "agents" and update_state.record_runs(state_dir, record)
    return True, tuple(record.pending) if own and record is not None else ()


def update_owed(state_dir: Path) -> tuple[tuple[str, str], ...]:
    """The windows an update whose own run is over still waits for (handed to the check-in loop, or to
    the next update), each with what it is owed (update_agents.Owed's value): none while the update the
    record names runs, whatever the record's handed_over says."""
    record = update_state.read(state_dir)
    if update_state.record_runs(state_dir, record):
        return ()
    last = update_state.owing(record, abandoned=update_state.abandoned(state_dir))
    if last is None:
        return ()
    return tuple((window, update_agents.owed(last, window).value) for window in last.pending)


def last_update(state_dir: Path) -> menu_status.LastUpdate | None:
    """The record the last update left, read without the lock (it is written whole, renamed over), or None
    where there is none or it cannot be read."""
    record = update_state.read(state_dir)
    if record is None:
        return None
    return menu_status.LastUpdate(id=record.id, started_at=record.started_at, step=record.step)


def read_list(run: Run, *args: str) -> list[dict[str, Any]]:
    data = console_live.bosun_json(run, *args)
    if not isinstance(data, list):
        raise LiveError(f"{' '.join(args)} gave no list")
    return data


def read_watchdog_facts(run: Run) -> dict[str, Any]:
    data = console_live.bosun_json(run, "watchdog", "--facts")
    if not isinstance(data, dict) or not data:
        raise LiveError("watchdog --facts gave no facts")
    return data


def launched_at(log_dir: Path) -> datetime | None:
    """When launchd last ran the watchdog, whatever the run did: its output file (which every run that skipped
    writes a line to, in a quit or an update's hold, where `last_run` stays as it was). Local and naive, to
    the second, as now is (watchdog.current_time): a run in the second of now is not a time after it, which
    watchdog_stale leaves out."""
    try:
        written = (log_dir / "watchdog.launchd.out").stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(written).replace(microsecond=0)


KERNEL_TIME = re.compile(r"\bsec = (\d+)\b")
WAKETIME, BOOTTIME = "kern.waketime", "kern.boottime"
KernelTime = Callable[[str], datetime | None]  # one of the two names to its time, or None


def parse_kernel_time(text: str) -> datetime | None:
    """`sysctl -n kern.waketime` (or `kern.boottime`) as local time: `{ sec = 1794543736, usec = 756800 } Fri
    Nov 13 06:22:16`. A sec of 0 is a Mac that has not woken since it started; anything else it prints is no
    time."""
    found = KERNEL_TIME.search(text)
    if found is None or int(found[1]) == 0:
        return None
    try:
        return datetime.fromtimestamp(int(found[1]))
    except (OverflowError, OSError, ValueError):
        return None


def read_kernel_time(name: str) -> datetime | None:
    """When the Mac last woke (kern.waketime) or started (kern.boottime), from the kernel; None when it cannot
    say (no sysctl, another system)."""
    try:
        done = subprocess.run(
            ["/usr/sbin/sysctl", "-n", name],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_kernel_time(done.stdout) if done.returncode == 0 else None


def watchdog_job_of(
    watchdog_facts: Mapping[str, Any] | None,
    checks: Mapping[str, Any] | None,
    launched: datetime | None = None,
    woke: datetime | None = None,
    booted: datetime | None = None,
    loaded: datetime | None = None,
) -> WatchdogJob | None:
    """The watchdog's own job: what `watchdog --facts` says of it (loaded, plist installed) and when it last
    ran: its last full run (its saved state) or <launched>, whichever is later (a run that skipped is a run),
    with the Mac's last wake and boot. None when the facts do not say (an older bosun's, or not read)."""
    job = (watchdog_facts or {}).get("watchdog_job")
    if not isinstance(job, dict):
        return None
    ran = last_ran((checks or {}).get("last_run"), launched)
    return WatchdogJob(bool(job.get("installed")), bool(job.get("state")), ran, woke, booted, loaded)


def last_ran(last: object, launched: datetime | None) -> datetime | None:
    """When the watchdog last ran: its last full run (<last>, its saved state's text) or when launchd last
    started it (<launched>), whichever is later, a run that skipped being a run."""
    try:
        last_run = datetime.strptime(last, watchdog.STAMP) if isinstance(last, str) else None
    except ValueError:
        last_run = None
    return max((t for t in (last_run, launched) if t is not None), default=None)


def doctor_watchdog(
    state_dir: Path, log_dir: Path, now: datetime, kernel_time: KernelTime = read_kernel_time
) -> tuple[str, str]:
    """`bosun doctor`'s line on the watchdog's job, which it found loaded: ("ok" or "warn", the text), judged
    as the status judges it (menu_status.watchdog_problem, over the same inputs: the later of its last full
    run and launchd's last start of it, the Mac's last wake and boot, an update running). In a quit it skips
    its runs, which is no problem (the status says stopped then)."""
    quit_record = quit_state.read(state_dir)
    if quit_record is not None:
        return (
            "ok",
            f"it skips its runs while bosun is quit (since {quit_state.clock(quit_record)}; bosun start)",
        )
    state, _note = load_state(state_dir)
    ran = last_ran(state.last_run, launched_at(log_dir))
    loaded = watchdog.job_loaded_at(state_dir, WATCHDOG_ROLE)
    job = WatchdogJob(True, True, ran, kernel_time(WAKETIME), kernel_time(BOOTTIME), loaded)
    updating = update_state.update_runs(state_dir)
    facts = StatusFacts(
        None, None, None, None, update_running=updating, log_dir=str(log_dir), watchdog_job=job
    )
    problem = menu_status.watchdog_problem(facts, now)
    if problem:
        return "warn", problem
    if updating:
        return "ok", "an update runs, and it skips its runs until the update ends"
    if ran:
        return "ok", f"last ran at {menu_status.when(ran, now)}"
    since = f" (its job was loaded at {menu_status.when(loaded, now)})" if loaded else ""
    return "ok", f"it has not run yet{since}"


def watchdog_parts(
    collector: console_live.Collector,
    config: watchdog.Config | None,
    run: Run,
    now: datetime,
    log_dir: Path,
    kernel_time: KernelTime = read_kernel_time,
) -> tuple[dict[str, Any] | None, SessionGate | None, WatchdogJob | None]:
    """The watchdog's checks and gate, and its own job; None for each that could not be made (the reason is in
    collector.errors). The checks need the settings, which are said once, as the config. The Mac's wake and
    boot are read only for a job the facts name."""
    attempt = collector.attempt
    watchdog_facts = attempt("watchdog", lambda: read_watchdog_facts(run))
    if not watchdog_facts:
        return None, None, None
    has_job = isinstance(watchdog_facts.get("watchdog_job"), dict)
    woke, booted = (kernel_time(WAKETIME), kernel_time(BOOTTIME)) if has_job else (None, None)
    loaded = watchdog.job_loaded_at(collector.settings.state_dir, WATCHDOG_ROLE)
    view = attempt("watchdog", lambda: watchdog_view(config, watchdog_facts, now)) if config else None
    if view is None:
        return None, None, watchdog_job_of(watchdog_facts, None, launched_at(log_dir), woke, booted, loaded)
    checks, gate, note = view
    if note:
        collector.errors["watchdog-state"] = note
    return checks, gate, watchdog_job_of(watchdog_facts, checks, launched_at(log_dir), woke, booted, loaded)


def gather(
    env: Mapping[str, str],
    now: datetime,
    run: Run,
    kernel_time: KernelTime = read_kernel_time,
) -> StatusFacts:
    """The facts, a part that could not be read left empty with its reason in `errors`. <now> is local."""
    settings = console_live.Settings.from_env(env)
    collector = console_live.Collector(settings, run)
    attempt = collector.attempt
    state_dir = settings.state_dir
    config = attempt("config", lambda: console_live.watchdog_config(settings))
    windows = attempt("sessions", lambda: read_list(run, "sessions", "--json"))
    checks, gate, job = watchdog_parts(collector, config, run, now, settings.log_dir, kernel_time)
    updating, waiting_for = update_facts(state_dir)
    since = logs_cleared(checks)
    return StatusFacts(
        windows=windows,
        checks=checks,
        awake=config.awake if config else None,
        quit=quit_state.read(state_dir),
        gate=gate,
        update_running=updating,
        update_waiting_for=waiting_for,
        update_owed=update_owed(state_dir),
        update_last=last_update(state_dir),
        console_running=console_token.running(state_dir),
        keep_awake_until=keep_awake.keep_awake_until(state_dir, settings.session),
        log_errors=attempt("logs", lambda: recent_log_errors(settings.log_dir, now, since))
        or menu_status.LogErrors(),
        log_dir=str(settings.log_dir),
        errors=dict(collector.errors),
        watchdog_job=job,
    )


def clear(
    env: Mapping[str, str], now: datetime, run: Run, kernel_time: KernelTime
) -> tuple[int, dict[str, Any]]:
    """`bosun status --clear`: clear the problems shown now that may be cleared (the clearable findings, by
    key: the warnings and the errors that are over; and the ERROR lines logged so far) in the watchdog's
    state, under its lock. A finding shows again once it goes away and is found again, or happens again; a
    new ERROR line shows. An error that is still going on stays. Returns how many problems it cleared, and the
    snapshot after it."""
    facts = gather(env, now, run, kernel_time)
    count = menu_status.clearable(facts)
    with watchdog.locked_state(console_live.Settings.from_env(env).state_dir) as state:
        watchdog.acknowledge(state, menu_status.clearable_keys(facts.checks), now)
    return count, menu_status.snapshot(gather(env, now, run, kernel_time), now)


def cleared_line(count: int, after: Mapping[str, Any]) -> str:
    """What `bosun status --clear` says without --json."""
    head = f"cleared {menu_status.plural(count, 'problem')}" if count else "nothing to clear"
    left = len(after["problems"])
    tail = "an error still going on is never cleared"
    return f"{head}; {menu_status.plural(left, 'problem')} left ({tail})" if left else head


def main(
    argv: list[str],
    env: Mapping[str, str] | None = None,
    run: Run = console_live.run_command,
    now: datetime | None = None,
    kernel_time: KernelTime = read_kernel_time,
) -> int:
    parser = argparse.ArgumentParser(prog="bosun status --json", allow_abbrev=False)
    parser.add_argument("--config-error", metavar="TEXT", help="bosun.env could not be read: say so")
    parser.add_argument("--doctor-watchdog", action="store_true", help="bosun doctor's line on the watchdog")
    parser.add_argument(
        "--clear", action="store_true", help="clear the warnings, and the errors that are over"
    )
    parser.add_argument("--human", action="store_true", help="with --clear: a line, not the object")
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--log-dir", type=Path)
    args = parser.parse_args(argv)
    if args.config_error is not None:
        print(json.dumps(menu_status.unreadable_config(args.config_error)))
        return 0
    moment = now or watchdog.current_time(None)
    if args.doctor_watchdog:
        if args.state_dir is None or args.log_dir is None:
            parser.error("--doctor-watchdog needs --state-dir and --log-dir")
        print("\t".join(doctor_watchdog(args.state_dir, args.log_dir, moment, kernel_time)))
        return 0
    if args.clear:
        return cleared(os.environ if env is None else env, moment, run, kernel_time, args.human)
    try:
        # Whatever anything prints while the facts are gathered (the watchdog's state loading says
        # what it could not read) goes to stderr: stdout is the one object
        with contextlib.redirect_stdout(sys.stderr):
            facts = gather(os.environ if env is None else env, moment, run, kernel_time)
        out = menu_status.snapshot(facts, moment)
    except Exception as exc:  # noqa: BLE001 - the app reads one object whatever went wrong in here
        out = menu_status.failure(f"bosun status could not be completed: {exc!r}", menu_status.WARNING)
    print(json.dumps(out))
    return 0


def cleared(env: Mapping[str, str], now: datetime, run: Run, kernel_time: KernelTime, human: bool) -> int:
    """Run the clear and say what came of it: the status object after it (the app's), or a line. A clear that
    could not be made exits 1, saying why on stderr."""
    try:
        with contextlib.redirect_stdout(sys.stderr):
            count, after = clear(env, now, run, kernel_time)
    except OSError as exc:
        print(f"bosun status --clear: could not record the clear: {exc}", file=sys.stderr)
        return 1
    print(cleared_line(count, after) if human else json.dumps(after))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
