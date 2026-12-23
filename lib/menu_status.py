"""How bosun is, as one object: the level, the sentence and the lines of `bosun status --json` (design:
docs/design/menu-bar.md, "The CLI side"). The menu bar app shows it and reads nothing else of bosun's.

Pure over StatusFacts, which lib/menu_status_live.py gathers, and a time (local and naive, like the
awake window's). The levels are the watchdog's own and the console's: a check's severity (lib/watchdog.py,
through `status_data`) decides error or warning, and the windows waiting at a prompt are
lib/console_sessions.py's. Whether a missing session is a problem is the watchdog's own gate
(`watchdog.session_gate_kind`, which `session-missing` uses), carried in as a SessionGate: no rule of
its own, so the menu and the watchdog never disagree.

- error, a quit that did not finish: a quit record (lib/quit_state.py) while windows are still open (its
  `bosun stop` failed or was cut short, and the watchdog is skipping); the problem says how to finish.
- stopped: you quit bosun (lib/quit_state.py), nothing else matters then; or no window is open and the
  gate says you stopped it today with `bosun stop` (the morning run starts it as usual tomorrow).
- error: no window is open and the gate says it should be running (the watchdog's own `session-missing`
  finding is then the problem listed, not a second line); or a check of severity error has a finding.
- warning: a check of severity warn has a finding, an ERROR line was logged in the last hour (the status's own
  scan, whatever the hour: the watchdog's `log-errors` finding is never counted, since outside the awake
  window it holds its log offsets and its finding would stay until its next run inside them), the watchdog
  itself is not checking (its launchd job is installed but not loaded, or loaded and its last run is older
  than 3 of its intervals of the Mac being awake: counted from the latest of that run, the Mac's last wake and
  its boot, a time later than now, after the clock moved back, left out; not while an update holds it, and
  never in a quit, which is stopped), or a fact could not be read (an answer built on a guess is never all
  well). That
  holds when bosun is stopped too: with a part unread status cannot vouch for "stopped", so it is a warning
  (the `stopped` field stays).
- ok otherwise: "resting until 08:00" when no window is open outside the awake hours, "starting (the
  morning run)" once the window began and the run is going or not yet due (at the error level never
  "starting": a crashed or hung run keeps counting as going, and is named as failed). With no morning run
  today there is no rule here: the watchdog's `morning-missing` finding sets the level, as any finding does.

The contract number (CONTRACT) is the app's check that it understands what it reads: it only ever grows,
and a field is only ever added. A new level is a new word in `level`, which the app shows as a warning until
it knows it (never as all well); `running` says whether bosun's windows are open (null when they could not be
read), which with the level tells a bosun to start from one that runs with an error. `update.last` is the
record the last update left (`id`, `started_at`, `step`; null when there is none): an update that ended before
any look saw it running is told by it, so the app can end "Updating…" for the one it started. An update
whose own run ended with windows still to bring along (left to the check-in loop: a window waiting at a
prompt, or after a Ctrl-C) is not running, even while the loop's turn holds its lock; each such window is a
line of the detail instead ("orchestrator restarts for the update once you answer it"), with no new field.
`starting` is
true exactly when the sentence says "bosun is starting (the morning run)": no window open, the gate says the
morning run is going or about to, and the level is not an error (which names the run as failed instead). It is
a fact of its own, not a word for the app to find in the sentence, because outside your hours the same run
(Start bosun now) is otherwise all well with no window open, which reads as resting: with it the app shows a
starting run as it does inside the hours (no grey dot, no second Start).

`keep_awake` (`{"until"}`) is the keep-awake's end as a full time, which `keep_awake_until` (`HH:MM`, kept
for the apps that read it) cannot say past midnight; null when the Mac may sleep. It is always there, so an
app that finds it knows `bosun awake` can change it (the menu's Keep awake longer and Let the Mac sleep now).

`orchestrator` (added under contract 1) is the orchestrator's window name while that window is open, null
otherwise (or when the windows could not be read): the menu's Open Orchestrator runs `bosun attach` with it.

`setup_waits` (added under contract 1) is a sign-in of the morning's setup that waits for you in the browser
(an AWS SSO login, a `run_sign_in` step), which the morning started the windows ahead of
(lib/setup_waits.py), as `{"what", "until"}` (`until`: when it gives up, ISO 8601 to the minute with its
offset); null when nothing waits. A line of the detail says it too ("Setup waits for you: ..., until
12:18"), so an app that does not know the field still shows it. Like a window waiting at a prompt, it sets
no level: a sign-in that fails is the morning run's problem.

`attention` lists the windows that need you, each as `{"window", "problem"}`, so the app can offer to open one
(`bosun attach <window>`): first the problems about one window (a watchdog finding that names its window:
stalled-start, waiting, agent-exited, long-shell, spend-limit, context-size, no-credit), in the order of
`problems`, then each window waiting at a prompt that the waiting check has not named yet (`waiting`, which no
level counts), with a line of its own. A window can be listed more than once, one entry per problem.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_files
import awake
import console_sessions
import quit_state
import setup_waits
import update_agents
import watchdog


CONTRACT = 1
OK, WARNING, ERROR, STOPPED = "ok", "warning", "error", "stopped"
RANK = {OK: 0, WARNING: 1, ERROR: 2}
SEVERITY_LEVEL = {"warn": WARNING, "error": ERROR}
SESSION_CHECK = "session-missing"
LOG_CHECK = "log-errors"
WAITING_CHECK = "waiting"
STALLED_CHECK = "stalled-start"
MORNING_FAILED = "morning-failed"
READ_PART = {
    "sessions": "the windows",
    "watchdog": "the watchdog's checks",
    "watchdog-state": "the watchdog's saved state (its checks run as if on a first run)",
    "config": "bosun's settings",
    "logs": "the logs",
}
# What a SessionGate says about a missing session (watchdog.session_gate_kind, mapped by menu_status_live)
EXPECTED = "expected"  # it should be running now
RESTING = "resting"  # outside the awake window: until its next scheduled start
STARTING = "starting"  # the morning run is going, or is about to (the awake window began, it is not yet due)
STOPPED_BY_STOP = "stopped"  # you stopped it today with bosun stop (at: when)
QUIT = "quit"  # a quit record is there (the quit verdict is its own: this is only a race between two reads)
NO_MORNING = "no-morning"  # no morning run today: morning-missing's to say
# The watchdog's launchd job runs every WATCHDOG_INTERVAL_SECONDS (lib/common.sh's, which
# tests/unit/test_menu_status.py holds this to); a last full run older than WATCHDOG_STALE_RUNS intervals is a
# watchdog that is not working.
WATCHDOG_INTERVAL_SECONDS = 300
WATCHDOG_STALE_RUNS = 3
DAYS_AHEAD = 8  # the next scheduled start is within a week; a day more for the same weekday
# ERROR lines logged within this long count as still going on: two of the watchdog's intervals.
LOG_RECENT = timedelta(minutes=10)


@dataclass(frozen=True)
class SessionGate:
    """Whether the watchdog expects the session to run now. <at>: see the kinds above."""

    kind: str
    at: datetime | None = None  # local and naive


@dataclass(frozen=True)
class WatchdogJob:
    """The watchdog's own launchd job: <installed> its plist is there (so it is wanted), <loaded> launchd has
    it, when its last run was (local and naive; None when it never ran), when the Mac last woke and when it
    started."""

    installed: bool
    loaded: bool
    last_run: datetime | None = None
    woke_at: datetime | None = None  # the Mac's last wake (local and naive); None when it could not be read
    booted_at: datetime | None = None  # the Mac's boot (local and naive); None when it could not be read
    loaded_at: datetime | None = (
        None  # when the job was last loaded (reload_job's stamp); None: it does not say
    )


@dataclass(frozen=True)
class LastUpdate:
    """The update's record (update.json), as far as the status tells it: which update, when it started
    (UTC, ISO 8601 to the second) and the step it is at or ended at (`update_state.STEPS`, or a newer
    bosun's)."""

    id: str
    started_at: str
    step: str

    def as_json(self) -> dict[str, str]:
        return {"id": self.id, "started_at": self.started_at, "step": self.step}


@dataclass(frozen=True)
class LogErrors:
    """The last hour's ERROR lines ("<log>: <line>"), none from before the last clear, and when the newest was
    logged (local and naive; None with none)."""

    lines: tuple[str, ...] = ()
    last: datetime | None = None


@dataclass(frozen=True)
class Problem:
    """A problem of the status: its level, what it says, and, for one that is over (a finding that says when
    it happened, ERROR lines none of which came in the last LOG_RECENT), when it last happened; None: it is
    still going on."""

    level: str
    text: str
    check: str = ""
    happened: datetime | None = None


@dataclass(frozen=True)
class StatusFacts:
    """What the snapshot is made of. A part that could not be read is None (or absent) and has its
    reason in <errors>, keyed by part (READ_PART)."""

    windows: list[dict[str, Any]] | None  # `bosun sessions --json`
    checks: Mapping[str, Any] | None  # watchdog.status_data
    awake: awake.AwakeWindow | None  # None when the settings did not load
    quit: quit_state.QuitState | None
    gate: SessionGate | None = None  # None when it could not be told (the checks could not be made)
    update_running: bool = False
    update_waiting_for: tuple[str, ...] = ()
    # The windows an update handed to the check-in loop once its own run ended, each with what it is owed
    # (update_agents.Owed: restart, re-read, answer), said as a line each (owed_lines).
    update_owed: tuple[tuple[str, str], ...] = ()
    update_last: LastUpdate | None = None  # the record the last update left (it stays after it ends)
    console_running: bool = False
    keep_awake_until: datetime | None = None  # local and naive
    log_errors: LogErrors = field(default_factory=LogErrors)
    log_dir: str = ""
    errors: Mapping[str, str] = field(default_factory=dict)
    watchdog_job: WatchdogJob | None = None  # None when it could not be told, or there is no job (a checkout)
    setup_wait: setup_waits.SetupWait | None = None  # a sign-in of the morning's setup that waits for you


@dataclass(frozen=True)
class Attention:
    """A window that needs you, and the problem it has (from the check named <check>, or none)."""

    window: str
    problem: str
    check: str = ""

    def as_json(self) -> dict[str, str]:
        return {"window": self.window, "problem": self.problem}


@dataclass(frozen=True)
class Verdict:
    level: str
    sentence: str
    detail: list[str]
    problems: list[str]
    stopped: dict[str, Any] | None = None  # the `stopped` field, when this is a stop
    attention: list[Attention] = field(default_factory=list)  # the problems above that are about one window
    starting: bool = False  # the `starting` field: the sentence says the morning run is starting


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


# ---- what the facts say ------------------------------------------------------------------------


def open_windows(windows: Iterable[Mapping[str, Any]] | None) -> int:
    return sum(1 for w in windows or [] if w.get("window"))


def open_orchestrator(windows: Iterable[Mapping[str, Any]] | None) -> str | None:
    """The orchestrator's window name while that window is open (Open Orchestrator: `bosun attach <it>`), else
    None, also when the windows could not be read."""
    return next(
        (str(w["name"]) for w in windows or [] if w.get("kind") == "orchestrator" and w.get("window")), None
    )


def counted(checks: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """The watchdog's checks that the status counts: all but its log check. Outside the awake window the
    watchdog holds its log offsets (its alerts wait for the hours), so its finding would stay until its next
    run inside them; the status counts the last hour's ERROR lines itself instead (log_problem)."""
    return [item for item in (checks or {}).get("checks", []) if item["name"] != LOG_CHECK]


def shown(item: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The findings of a check the status shows: all but those you cleared (watchdog.hidden: a clearable one,
    a warning or one that is over, cleared since it last happened)."""
    return [f for f in item["findings"] if not f.get("acknowledged")]


def happened_at(finding: Mapping[str, Any]) -> datetime | None:
    """When what <finding> reports happened (watchdog.Finding.happened), for one that is over; else None."""
    at = finding.get("happened")
    try:
        return datetime.strptime(at, watchdog.STAMP) if isinstance(at, str) else None
    except ValueError:
        return None


def findings(checks: Mapping[str, Any] | None) -> list[Problem]:
    """Each finding of the watchdog's checks that the status counts, as a Problem."""
    found = []
    for item in counted(checks):
        level = SEVERITY_LEVEL.get(item["severity"], WARNING)
        found += [Problem(level, f["message"], item["name"], happened_at(f)) for f in shown(item)]
    return found


def clearable_keys(checks: Mapping[str, Any] | None) -> list[str]:
    """The keys of the findings shown that a clear would hide (`bosun status --clear`): the warnings, and the
    errors that are over (watchdog.clearable)."""
    return [str(f["key"]) for item in counted(checks) for f in shown(item) if f.get("clearable")]


def clearable(facts: StatusFacts) -> int:
    """How many of the problems shown a clear would hide: the clearable findings, and the line that counts the
    last hour's ERROR lines. The `clearable` field, which the app's Clear button goes by."""
    return len(clearable_keys(facts.checks)) + (1 if facts.log_errors.lines else 0)


def window_findings(checks: Mapping[str, Any] | None, now: datetime) -> list[Attention]:
    """The findings of the watchdog's checks that name the window they are about, in findings()' order, each
    with its problem as `problems` says it (said)."""
    found = []
    for item in counted(checks):
        level = SEVERITY_LEVEL.get(item["severity"], WARNING)
        found += [
            Attention(
                f["window"],
                said(Problem(level, f["message"], item["name"], happened_at(f)), now),
                item["name"],
            )
            for f in shown(item)
            if f.get("window")
        ]
    return found


def waiting_attention(
    waiting: Iterable[str], listed: Iterable[Attention], at: Mapping[str, str] | None = None
) -> list[Attention]:
    """Each window waiting at a prompt that the waiting check has not named yet (it names one only after
    BOSUN_ALERT_WAITING_MINUTES), nor the stalled-start check (an agent on its start screen for 5 min): no
    problem of any level, but a window that needs you. <at>: what each window waits at, in words (waits_at);
    a permission prompt or question when it does not say."""
    said = {entry.window for entry in listed if entry.check in (WAITING_CHECK, STALLED_CHECK)}
    words = at or {}
    return [
        Attention(
            name, f"The {name} window is waiting for you at {words.get(name, agent_files.PROMPT_WORDS)}."
        )
        for name in waiting
        if name not in said
    ]


def waits_at(windows: Iterable[Mapping[str, Any]] | None) -> dict[str, str]:
    """What the agent in each window (as `bosun sessions --json` lists them) waits at, in words."""
    return {str(w.get("name")): agent_files.waits_at(w.get("agent")) for w in windows or []}


def next_start(window: awake.AwakeWindow | None, now: datetime) -> datetime | None:
    """When the awake window next begins after <now>; None without one or with no day scheduled."""
    if window is None:
        return None
    for ahead in range(DAYS_AHEAD):
        day = now.date() + timedelta(days=ahead)
        if window.scheduled(day) and window.bounds(day)[0] > now:
            return window.bounds(day)[0]
    return None


def in_hours(window: awake.AwakeWindow | None, now: datetime) -> bool | None:
    """Whether <now> is within your hours; None when the settings did not load."""
    return None if window is None else window.contains(now)


def log_problem(logged: LogErrors, now: datetime) -> Problem:
    """The line that counts the last hour's ERROR lines: over when none came in the last LOG_RECENT."""
    over = logged.last is not None and now - logged.last > LOG_RECENT
    text = f"{plural(len(logged.lines), 'ERROR line')} in the bosun logs in the last hour"
    if logged.last is not None and not over:
        text = f"the last at {when(logged.last, now)}: {text}"
    listed = watchdog.listed(logged.lines)
    return Problem(WARNING, f"{text}: {listed}", LOG_CHECK, logged.last if over else None)


def said(problem: Problem, now: datetime) -> str:
    """What a problem says in the status (and in `attention`): first whether it is still going on, or that it
    is over and when it last happened, then its text. So Clear is safe to choose: what it hides is over, or a
    warning."""
    if problem.happened is None:
        joint = ", " if problem.check == LOG_CHECK else ": "
        return f"Still going on{joint}{problem.text}"
    minutes = int(LOG_RECENT.total_seconds() // 60)
    since = f" (none in the last {minutes} minutes)" if problem.check == LOG_CHECK else ""
    return f"Over, last at {when(problem.happened, now)}{since}: {problem.text}"


def unread_problems(errors: Mapping[str, str]) -> list[Problem]:
    return [
        Problem(WARNING, f"could not read {READ_PART.get(p, p)}: {why}") for p, why in sorted(errors.items())
    ]


def when(moment: datetime, now: datetime) -> str:
    return f"{moment:%H:%M}" if moment.date() == now.date() else f"{moment:%Y-%m-%d %H:%M}"


def watchdog_stale(job: WatchdogJob, now: datetime) -> bool:
    """A loaded job whose last run is older than three of its intervals of the Mac being awake. A Mac that
    slept does not run it, and wakes to a last run that is hours old with the job's next run a few minutes
    away, so the wake counts as a run; a Mac that was off starts its jobs at login, the watchdog's first run
    five minutes after, so the boot counts as one too, and so does the job's load (its first run comes five
    minutes after that). A time later than <now> (the clock moved back since) is left out, never taken as
    now: each look would count from its own now and never be stale; with none left there is nothing to count
    from. A job that never ran is counted from its load; with neither known it is a new one."""
    if job.last_run is None and job.loaded_at is None:
        return False
    known = (job.last_run, job.loaded_at, job.woke_at, job.booted_at)
    times = [t for t in known if t is not None and t <= now]
    if not times:
        return False
    return now - max(times) > timedelta(seconds=WATCHDOG_STALE_RUNS * WATCHDOG_INTERVAL_SECONDS)


def watchdog_problem(facts: StatusFacts, now: datetime) -> str | None:
    """What is wrong with the watchdog itself, which no check of its own can say: nothing checks on bosun, and
    nothing alerts, while its job is booted out or stuck. Only a job that is installed counts (a checkout has
    none); an update's hold is why it skips."""
    job = facts.watchdog_job
    if job is None or not job.installed or facts.update_running:
        return None
    if not job.loaded:
        return (
            "bosun's watchdog job is not loaded, so nothing is checking on bosun or alerting you. "
            "`bosun doctor` says so too; install.sh loads it again"
        )
    if not watchdog_stale(job, now):
        return None
    if job.last_run is not None:
        ran = f"bosun's watchdog last ran at {when(job.last_run, now)}"
    else:  # watchdog_stale counts a job that never ran from its load
        ran = f"bosun's watchdog has not run since its job was loaded at {when(job.loaded_at or now, now)}"
    return (
        f"{ran}, though its job runs every {WATCHDOG_INTERVAL_SECONDS // 60} minutes: it is loaded and not "
        f"working (see watchdog.launchd.err in {facts.log_dir or 'the log folder'})"
    )


def problems_of(facts: StatusFacts, missing: bool, now: datetime) -> list[Problem]:
    """Every problem, the watchdog's findings first. <missing>: no window is open and the watchdog's gate
    expects the session."""
    found = findings(facts.checks)
    if missing and SESSION_CHECK not in {problem.check for problem in found}:
        text = "bosun's tmux session is not running, though it should be. Start it with: bosun start"
        found.append(Problem(ERROR, text, SESSION_CHECK))
    if facts.log_errors.lines:
        found.append(log_problem(facts.log_errors, now))
    unwatched = watchdog_problem(facts, now)
    if unwatched:
        found.append(Problem(WARNING, unwatched))
    return found + unread_problems(facts.errors)


# ---- the sentence ------------------------------------------------------------------------------


def with_level(base: str, level: str) -> str:
    suffix = {WARNING: ", with a warning", ERROR: ", with an error"}
    return base + suffix.get(level, "")


def failed_sentence(facts: StatusFacts) -> str:
    """The first line when the morning run is going but a check says it failed (it crashed or hung, and
    still counts as running): never "starting"."""
    failed = any(problem.check == MORNING_FAILED for problem in findings(facts.checks))
    return "bosun is not running: the morning run failed" if failed else "bosun is not running"


def not_running_sentence(facts: StatusFacts, level: str, now: datetime) -> str:
    """The first line when no window is open (and it is not a stop)."""
    kind = facts.gate.kind if facts.gate is not None else None
    if kind == STARTING:
        if level == ERROR:
            return failed_sentence(facts)
        return with_level("bosun is starting (the morning run)", level)
    if kind != RESTING:
        return "bosun is not running"
    start = next_start(facts.awake, now)
    if start is None:
        return with_level("Resting outside your hours", level)
    return with_level(f"Resting outside your hours until {start:%a %H:%M}", level)


def running_sentence(facts: StatusFacts, level: str, count: int | None, now: datetime) -> str:
    """The first line of the menu while bosun is not stopped."""
    if count is None:
        return "bosun's windows could not be read"
    if count > 0:
        outside = " outside your hours" if in_hours(facts.awake, now) is False else ""
        return with_level(f"bosun is running{outside}", level)
    return not_running_sentence(facts, level, now)


def span(minutes: int) -> str:
    """A duration as the menu says it: "35 min", "2 h", "7 h 35 min"."""
    hours, rest = divmod(max(minutes, 1), 60)
    return " ".join(part for part in (f"{hours} h" if hours else "", f"{rest} min" if rest else "") if part)


def keep_awake_line(until: datetime, now: datetime) -> str:
    """The keep-awake as a sentence: how long it still runs, and until when."""
    left = int((until - now).total_seconds() + 59) // 60  # a part of a minute counts as one
    return f"Keeping your Mac awake: {span(left)} left, until {until:%H:%M}"


def waiting_line(waiting: list[str]) -> str:
    if len(waiting) == 1:
        return f"{waiting[0]} is waiting for you"
    return f"{len(waiting)} are waiting for you: {', '.join(waiting)}"


def exit_lines(windows: Iterable[Mapping[str, Any]] | None) -> list[str]:
    """A line for each window whose agent exited and left its shell ("web: agent exited 10:21 (status 0)")."""
    ended = ((w.get("name"), w.get("exit")) for w in windows or [])
    return [f"{name}: {gone.get('text')}" for name, gone in ended if isinstance(gone, Mapping)]


def setup_wait_line(wait: setup_waits.SetupWait) -> str:
    return f"Setup waits for you: {wait.what}, until {wait.until:%H:%M}"


def state_lines(facts: StatusFacts, count: int, waiting: list[str], now: datetime) -> list[str]:
    lines = [f"{plural(count, 'window')} {'is' if count == 1 else 'are'} open"] if count else []
    if waiting:
        lines.append(waiting_line(waiting))
    lines += exit_lines(facts.windows)
    if facts.setup_wait is not None:
        lines.append(setup_wait_line(facts.setup_wait))
    if facts.keep_awake_until is not None and facts.keep_awake_until > now:
        lines.append(keep_awake_line(facts.keep_awake_until, now))
    if facts.update_running:
        wait = f", waiting for {', '.join(facts.update_waiting_for)}" if facts.update_waiting_for else ""
        lines.append(f"An update is running{wait}")
    return [*lines, *owed_lines(facts)]


# What a window an update handed over still gets, and when (OWED_WHEN: by its status now).
OWED_WHAT = update_agents.OWED_WHAT
OWED_WHEN = {"waiting": "once you answer it"}
OWED_LATER = "once its turn is over"


def owed_lines(facts: StatusFacts) -> list[str]:
    """A line for each window an update handed to the check-in loop: what it gets, once you answer it
    (it waits for you at a prompt) or once its turn is over."""
    statuses = {str(w.get("name")): agent_status(w) for w in facts.windows or []}
    lines = []
    for window, what in facts.update_owed:
        when = OWED_WHEN.get(statuses.get(window, ""), OWED_LATER)
        lines.append(f"{window} {OWED_WHAT.get(what, OWED_WHAT['restart'])} {when}")
    return lines


def agent_status(window: Mapping[str, Any]) -> str:
    """The status of the agent in <window> (as `bosun sessions --json` lists it); "" when none runs."""
    agent = window.get("agent")
    return str(agent.get("status") or "") if isinstance(agent, Mapping) else ""


def gate_says(facts: StatusFacts, count: int | None, kind: str) -> bool:
    """Whether no window is open and the watchdog's gate says <kind> about it."""
    return count == 0 and facts.gate is not None and facts.gate.kind == kind


def running_verdict(facts: StatusFacts, now: datetime, waiting: list[str]) -> Verdict:
    count = None if facts.windows is None else open_windows(facts.windows)
    if facts.gate is not None and facts.gate.at is not None and gate_says(facts, count, STOPPED_BY_STOP):
        return stop_verdict(facts.gate.at)
    problems = problems_of(facts, gate_says(facts, count, EXPECTED), now)
    level = max((problem.level for problem in problems), key=RANK.__getitem__, default=OK)
    return Verdict(
        level,
        running_sentence(facts, level, count, now),
        state_lines(facts, count or 0, waiting, now),
        [said(problem, now) for problem in problems],
        attention=window_findings(facts.checks, now),
        starting=gate_says(facts, count, STARTING) and level != ERROR,
    )


def stop_verdict(stopped_at: datetime) -> Verdict:
    """You stopped bosun with `bosun stop` today: stopped, but the morning start is not paused."""
    clock = f"{stopped_at:%H:%M}"
    detail = [f"You stopped bosun at {clock} (bosun stop)", "The morning run starts it again as usual"]
    since = stopped_at.astimezone().isoformat(timespec="seconds")
    return Verdict(
        STOPPED, f"bosun is stopped (bosun stop at {clock})", detail, [], stopped_fields_of(since, False)
    )


def quit_verdict(facts: StatusFacts, now: datetime, waiting: list[str]) -> Verdict:
    """The verdict while a quit record exists: stopped, unless windows are still open (the quit did not
    finish: its `bosun stop` failed or was cut short, while the watchdog skips), which is an error."""
    if facts.quit is None:
        return running_verdict(facts, now, waiting)
    if open_windows(facts.windows):
        return unfinished_verdict(facts.quit, open_windows(facts.windows))
    return stopped_verdict(facts.quit)


def unfinished_verdict(state: quit_state.QuitState, count: int) -> Verdict:
    """A quit record with windows still open: bosun quit did not finish."""
    text = (
        f"bosun quit did not finish: {plural(count, 'window')} still open, and the watchdog is skipping its "
        "runs. Run `bosun quit --stop-now` again to finish, or `bosun start` to start bosun again"
    )
    detail = [f"You quit bosun at {quit_state.clock(state)}, but {plural(count, 'window')} still open"]
    return Verdict(ERROR, "bosun quit did not finish", detail, [text], stopped_fields(state))


def stopped_verdict(state: quit_state.QuitState) -> Verdict:
    detail = [f"You quit bosun at {quit_state.clock(state)}"]
    if state.morning_paused:
        detail.append("The morning start is paused until you start bosun")
    problems = []
    if not state.readable:
        text = "The quit record is unreadable, so the morning is paused too; bosun start clears it"
        detail.append(text)
        problems.append(text)
    return Verdict(STOPPED, "bosun is stopped", detail, problems, stopped_fields(state))


# ---- the object --------------------------------------------------------------------------------


def vouched(verdict: Verdict, errors: Mapping[str, str]) -> Verdict:
    """A stopped verdict is only as good as what was read: with a part that could not be read, status cannot
    vouch for "stopped" (a window may be open, a finding missed), so it is at least a warning, and says which
    part. It keeps its `stopped` field: bosun was stopped, as far as it can tell."""
    if verdict.level != STOPPED or not errors:
        return verdict
    unread = [problem.text for problem in unread_problems(errors)]
    return replace(
        verdict,
        level=WARNING,
        sentence=with_level(verdict.sentence, WARNING),
        problems=[*verdict.problems, *unread],
    )


def snapshot(facts: StatusFacts, now: datetime) -> dict[str, Any]:
    """`bosun status --json`: the object the menu bar app reads. <now> is local and naive."""
    waiting = [str(w["name"]) for w in console_sessions.waiting_in(facts.windows or [], now)]
    verdict = vouched(quit_verdict(facts, now, waiting), facts.errors)
    attention = [*verdict.attention, *waiting_attention(waiting, verdict.attention, waits_at(facts.windows))]
    kept = facts.keep_awake_until
    return {
        "contract": CONTRACT,
        "level": verdict.level,
        "sentence": verdict.sentence,
        "detail": verdict.detail,
        "windows": open_windows(facts.windows),
        "running": None if facts.windows is None else open_windows(facts.windows) > 0,
        "orchestrator": open_orchestrator(facts.windows),
        "starting": verdict.starting,
        "waiting": waiting,
        "setup_waits": setup_waits.json_of(facts.setup_wait),
        "keep_awake_until": f"{kept:%H:%M}" if kept is not None and kept > now else None,
        "keep_awake": keep_awake_of(kept, now),
        "stopped": verdict.stopped,
        "schedule": schedule_of(facts, now),
        "update": {
            "state": "running" if facts.update_running else "none",
            "waiting_for": list(facts.update_waiting_for),
            "last": facts.update_last.as_json() if facts.update_last is not None else None,
        },
        "console": {"running": facts.console_running, "url": None},  # the address carries the token
        "problems": verdict.problems,
        "attention": [entry.as_json() for entry in attention],
        "clearable": clearable(facts) if facts.quit is None else 0,  # a quit's verdict lists no finding
        "logs": facts.log_dir,
    }


def keep_awake_of(kept: datetime | None, now: datetime) -> dict[str, Any]:
    """The `keep_awake` field: when the keep-awake ends, ISO 8601 to the minute with its offset (None: the
    Mac may sleep). It is always there, so its presence tells the app that `bosun awake` can change it."""
    if kept is None or kept <= now:
        return {"until": None}
    return {"until": kept.astimezone().isoformat(timespec="minutes")}


def schedule_of(facts: StatusFacts, now: datetime) -> dict[str, Any]:
    """The `schedule` field: whether <now> is inside your hours (None when the settings did not load), and the
    next scheduled start after now, ISO 8601 to the minute with its offset (None without the settings or a
    scheduled day). While in your hours that is tomorrow's (the next scheduled day's), never today's, which
    has passed: it is no "resumes at", as the app's `Schedule` (Contract.swift) says too."""
    start = next_start(facts.awake, now)
    return {
        "in_hours": in_hours(facts.awake, now),
        "next_start": start.astimezone().isoformat(timespec="minutes") if start is not None else None,
    }


def stopped_fields_of(since: str, morning_paused: bool) -> dict[str, Any]:
    return {"since": since, "morning_paused": morning_paused}


def stopped_fields(state: quit_state.QuitState) -> dict[str, Any]:
    return stopped_fields_of(state.since.isoformat(timespec="seconds"), state.morning_paused)


def failure(text: str, level: str = ERROR) -> dict[str, Any]:
    """The object when little could be found out: bosun's settings do not load, or the command itself
    went wrong. Every field is there, so a reader needs no special case."""
    return {
        "contract": CONTRACT,
        "level": level,
        "sentence": "bosun cannot tell how it is",
        "detail": [],
        "windows": 0,
        "running": None,  # not known
        "orchestrator": None,
        "starting": False,
        "waiting": [],
        "setup_waits": None,
        "keep_awake_until": None,
        "keep_awake": {"until": None},
        "stopped": None,
        "schedule": {"in_hours": None, "next_start": None},
        "update": {"state": "none", "waiting_for": [], "last": None},
        "console": {"running": False, "url": None},
        "problems": [text],
        "attention": [],
        "clearable": 0,
        "logs": "",
    }


def unreadable_config(text: str) -> dict[str, Any]:
    """bosun.env cannot be read, so none of bosun runs: <text> says why (lib/common.sh's read_config)."""
    return {**failure(text), "sentence": "bosun cannot read its settings"}
