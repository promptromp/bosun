"""Writes the JSON the menu bar app's Swift tests decode (app/Tests/BosunMenuCoreTests/Fixtures/*.json).

Each fixture is made by part 1's own code, never typed by hand: the status objects by
`menu_status.snapshot` over recorded facts, the update check by `update_check.check`, the update's plan
by `update_plan.make_plan` inside `update.json_object` (the object `bosun update --dry-run --json` prints),
the quit plans and each quit result by `quit.run` over fake ports (the world it would touch replaced, as
tests/unit/test_quit.py does), with the exit status each run returned in `exits.json`, the app's state by
`app_release.status`, the settings by `settings.view`, and a change of them by `settings.change` and
`settings.result` (or `settings.failure` for one refused). A change on the Python side that alters what
the app reads fails tests/unit/test_contract_samples.py until the fixtures are written again:

    uv run python tools/contract_samples.py

Fictional data throughout (acme's invoice exporter). The times are fixed and read in UTC, so the files are
the same wherever they are written.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import UTC, datetime, time as clock_time
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import app_release
import awake
import claude_prompts
import menu_status
import phone_proposals
import phone_report
import quit as quit_cmd
import quit_state
import settings
import setup_waits
import signals
import update
import update_check
import update_plan
import watchdog
from agent_files import Ask, PendingCall
from menu_status import SessionGate, StatusFacts
from phone_report import (
    ChildFacts,
    ComposedFacts,
    DecisionFacts,
    ExitFacts,
    NoticeFacts,
    PhoneFacts,
    ProposalFacts,
    SettledFacts,
    ThreadFacts,
    UnlockFacts,
    WindowFacts,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "app" / "Tests" / "BosunMenuCoreTests" / "Fixtures"
PHONE_FIXTURES = ROOT / "phone" / "Tests" / "CodecTests" / "Fixtures"
NOW = datetime(2026, 11, 11, 10, 0, 0)  # a Wednesday, local time, inside the awake window
WORKDAYS = awake.AwakeWindow("MTWRF", clock_time(8, 0), clock_time(20, 0))
LOGS = "/Users/me/.local/state/bosun/logs"
APP_PATH = "/Users/me/Applications/bosun.app"
Sample = dict[str, Any]


@contextlib.contextmanager
def utc() -> Iterator[None]:
    """Local time as UTC while the samples are made: the status's lines carry a clock time."""
    before = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


# ---- bosun status --json ---------------------------------------------------------------------------------


def window(name: str, status: str | None = "idle", exists: bool = True) -> dict[str, Any]:
    """A window as `bosun sessions --json` lists it: acme-orchestrator is the orchestrator's."""
    agent = {"pid": 4101, "status": status, "statusUpdatedAt": 1700000000000} if status else None
    kind = "orchestrator" if name == "acme-orchestrator" else "session"
    return {"name": name, "kind": kind, "window": exists, "agent": agent}


CHECKS_BY_NAME = {check.name: check for check in watchdog.CHECKS}


def check(
    name: str, severity: str, *messages: str, window: str | None = None, happened: str | None = None
) -> dict[str, Any]:
    """A check as `watchdog.status_data` gives it; <window>: the window its findings are about; <happened>:
    when what they report happened (watchdog.STAMP), for findings about something that is over."""
    at = datetime.strptime(happened, watchdog.STAMP) if happened is not None else None
    findings = [
        {
            "message": m,
            "decision": "alerts now",
            "window": window,
            "key": f"{name}:{n}",
            "happened": happened,
            "clearable": watchdog.clearable(
                CHECKS_BY_NAME[name], watchdog.Finding(f"{name}:{n}", m, happened=at)
            ),
            "acknowledged": False,
        }
        for n, m in enumerate(messages)
    ]
    return {"name": name, "severity": severity, "summary": "", "note": "", "findings": findings}


def watchdog_checks(*checks: dict[str, Any]) -> dict[str, Any]:
    """The watchdog's status data: the all-well checks that <checks> do not replace."""
    named = {c["name"] for c in checks}
    quiet = [
        check(name, severity)
        for name, severity in (("session-missing", "error"), ("log-errors", "error"), ("waiting", "warn"))
        if name not in named
    ]
    return {"in_window": True, "checks": [*quiet, *checks]}


OPEN = [window("acme-orchestrator"), window("acme-exporter"), window("acme-web", "waiting")]
GONE = [window(w["name"], exists=False) for w in OPEN]


def snapshot(now: datetime = NOW, **changes: Any) -> Sample:
    base: dict[str, Any] = {
        "windows": OPEN,
        "checks": watchdog_checks(),
        "awake": WORKDAYS,
        "quit": None,
        "keep_awake_until": NOW.replace(hour=20),
        "log_dir": LOGS,
    }
    return menu_status.snapshot(StatusFacts(**{**base, **changes}), now)


def status_samples() -> dict[str, Sample]:
    quit_at = datetime(2026, 11, 11, 9, 30, tzinfo=UTC)
    warning = "The acme-web window has waited at a prompt for 45 min."
    down = (
        "The orchestrator has been down for 16 min (since Wed 09:44): its Claude exited. Events, check-ins "
        "and reports wait meanwhile; start it with: bosun refresh acme-orchestrator."
    )
    failed = "Today's morning run reported problems: setup.sh exited 1"
    stalled = (
        "The acme-exporter window's agent started 7 min ago and never reached a session: it is probably on a "
        "first-run or trust screen only you can answer (bosun attach acme-exporter)."
    )
    return {
        "status-ok": snapshot(),
        "status-warning": snapshot(
            checks=watchdog_checks(check("waiting", "warn", warning, window="acme-web"))
        ),
        # a window at a first-run screen (an error), and acme-web waiting at a prompt: both need you
        "status-attention": snapshot(
            windows=[
                window("acme-orchestrator"),
                window("acme-exporter", None),
                window("acme-web", "waiting"),
            ],
            checks=watchdog_checks(check("stalled-start", "error", stalled, window="acme-exporter")),
        ),
        "status-error": snapshot(windows=GONE, gate=SessionGate(menu_status.EXPECTED), keep_awake_until=None),
        # bosun runs, its windows open, and an error-severity finding: the app must not start it again
        "status-running-error": snapshot(checks=watchdog_checks(check("orchestrator-down", "error", down))),
        # bosun runs, and the morning run's failure is over: an error Clear may hide until it happens again
        "status-error-over": snapshot(
            checks=watchdog_checks(check("morning-failed", "error", failed, happened="2026-11-11 08:01:05"))
        ),
        # the windows could not be read (running is null) and a finding is an error: nor this
        "status-windows-unreadable": snapshot(
            windows=None,
            checks=watchdog_checks(check("morning-failed", "error", failed)),
            errors={"sessions": "sessions --json did not answer: tmux did not answer"},
        ),
        "status-stopped": snapshot(
            windows=GONE, quit=quit_state.QuitState(quit_at, True), keep_awake_until=None
        ),
        "status-quit-unfinished": snapshot(quit=quit_state.QuitState(quit_at, False)),
        "status-resting": snapshot(
            NOW.replace(hour=6), windows=GONE, gate=SessionGate(menu_status.RESTING), keep_awake_until=None
        ),
        "status-running-outside-hours": snapshot(NOW.replace(day=14)),
        # Start bosun now at 21:00, outside your hours: the morning run sets up, no window is open yet
        "status-starting-outside-hours": snapshot(
            NOW.replace(hour=21), windows=GONE, gate=SessionGate(menu_status.STARTING), keep_awake_until=None
        ),
        # the morning started the windows while an AWS SSO login waits for your click in the browser
        "status-sign-in-waits": snapshot(
            setup_wait=setup_waits.SetupWait(
                "the AWS SSO login for SSO session acme (approve it in the browser)", NOW.replace(minute=4)
            )
        ),
        "status-agent-exited": agent_exited_sample(),
        **update_status_samples(),
    }


def agent_exited_sample() -> Sample:
    """acme-exporter's agent was quit, and its window is a shell."""
    exited = {
        "harness": "claude",
        "at": "2026-11-11T09:41:00+00:00",
        "status": 0,
        "byBosun": False,
        "text": "agent exited 09:41 (status 0)",
    }
    gone = {**window("acme-exporter"), "agent": None, "exit": exited}
    return snapshot(windows=[window("acme-orchestrator"), gone, window("acme-web")])


def update_status_samples() -> dict[str, Sample]:
    """The status while an update runs, after one ended, and after one handed its windows over."""
    return {
        "status-update-running": snapshot(
            update_running=True,
            update_waiting_for=("acme-exporter", "acme-web"),
            update_last=last_update("agents"),
        ),
        # an update that ended before any look saw it running: only its record tells it
        "status-update-done": snapshot(update_last=last_update("done")),
        "status-update-failed": snapshot(update_last=last_update("restored")),
        # an update whose own run ended, leaving acme-web, which waits at a prompt, to the check-in loop:
        # no update running (so Check for Updates is not greyed), and a line that says what comes of it
        "status-update-handed-over": snapshot(
            windows=[window("acme-orchestrator"), window("acme-web", "waiting")],
            update_owed=(("acme-web", "restart"),),
            update_last=last_update("agents"),
        ),
    }


def last_update(step: str) -> menu_status.LastUpdate:
    """The record of an update started half a minute before NOW (in UTC, as `bosun update` writes it)."""
    return menu_status.LastUpdate(
        id="20261111-095930-1a2b3c4-5d6e7f8", started_at="2026-11-11T09:59:30+00:00", step=step
    )


# ---- bosun update --check --json, --dry-run --json ---------------------------------------------------------

INSTALLED = "1" * 40
NEWEST = "2" * 40
NOTES = "- Hardening: the adversarial cases an inventory found\n- Repo windows on a second agent"


def update_check_samples() -> dict[str, Sample]:
    latest = ("v2026.11.11", NEWEST)
    return {
        "update-check-available": update_check.check(
            INSTALLED, "v2026.11.04", latest, None, False, notes=NOTES
        ),
        "update-check-current": update_check.check(NEWEST, "v2026.11.11", latest, None, False),
        "update-check-skipped": update_check.check(
            INSTALLED, "v2026.11.04", latest, "v2026.11.11", False, notes=NOTES
        ),
        "update-check-failed": update_check.failed(
            "releases", INSTALLED, "could not reach the origin: Could not resolve host"
        ),
        # the install's own commit could not be read: `installed.commit` is null
        "update-check-failed-no-commit": update_check.failed(
            "releases", None, "cannot read the commit of /Users/me/.local/share/bosun/current"
        ),
    }


def version_facts(commit: str, ledger: int, policy: str) -> update_plan.VersionFacts:
    return update_plan.VersionFacts(
        commit,
        {"ledger": ledger},
        {"ledger": 1},
        frozenset({"BOSUN_MENU_APP"}) if ledger > 1 else frozenset(),
        {"orchestrator/policy.md": policy, "orchestrator/tasks/review.md": policy},
    )


def windows_of_every_treatment() -> list[update_plan.WindowFacts]:
    """One window for each way an update treats one (update_plan.Treatment)."""
    facts = update_plan.WindowFacts
    return [
        facts("acme-orchestrator", "orchestrator", "idle", False),  # re-read
        facts("acme-api", "repo", "idle", True),  # restart
        facts("acme-exporter", "repo", "shell", True),  # take stock, then restart
        facts("acme-worker", "repo", "busy", True),  # wait until idle
        facts("acme-web", "repo", "waiting", True),  # ask first
        facts("acme-docs", "repo", "exited", True),  # relaunch
        facts("checkin", "checkin", "idle", False),  # restart the loop
        facts("acme-notes", "repo", "idle", False),  # leave
        facts("scratch", "repo", "idle", False, started_by_bosun=False),  # not started by bosun
    ]


def make_plan(missing: Sequence[str] = ()) -> update_plan.Plan:
    return update_plan.make_plan(
        version_facts(INSTALLED, 1, "a"),
        version_facts(NEWEST, 2, "b"),
        commits=["Hardening: the adversarial cases an inventory found", "Repo windows on a second agent"],
        windows=windows_of_every_treatment(),
        jobs=["watchdog", "console"],
        renames=[],
        user_changes=[("sessions.yml", "add connectors: to the exporter entry")],
        in_flight=[("task:acme/exporter#7", ["review"])],
        missing=list(missing),
        deletion_cut_short=False,
        console=True,
        steps=lambda _store, found, target: [(found, target)],
    )


def dry_run(plan: update_plan.Plan | None) -> Sample:
    """What `bosun update --dry-run --json` prints, made by the function that prints it: `contract`, the plan
    (null when none was made), the update's record and the summary, which a dry run has none of."""
    printed: Sample = json.loads(json.dumps(update.json_object(plan, None, None)))  # as it is on stdout
    return printed


def update_plan_samples() -> dict[str, Any]:
    return {
        "update-plan": dry_run(make_plan()),
        "update-plan-blocked": dry_run(make_plan(["a migration of the knowledge store is missing"])),
        "update-plan-none": dry_run(None),
        # Every treatment bosun has: the app places each one in the dialog, and fails on one it does not know
        "update-treatments": [t.value for t in update_plan.Treatment],
    }


# ---- bosun quit --plan --json, bosun quit ... --json -------------------------------------------------------


class World:
    """The ports of one quit, the world it touches replaced: the windows (the last reading stays), the
    console's answer, a bosun stop that fails, a lock that stays taken."""

    def __init__(self, windows: list[quit_cmd.Window], **kw: Any) -> None:
        self.windows = windows
        self.updating: bool = kw.get("updating", False)
        self.stop_fails: str | None = kw.get("stop_fails")
        self.console: tuple[str, int | None] = kw.get("console", ("stopped", None))
        self.lock_busy: bool = kw.get("lock_busy", False)
        self.unreadable: str | None = kw.get("unreadable")  # why the windows cannot be read
        self.relay_loaded: bool = kw.get("relay_loaded", False)  # the phone relay's job is loaded
        self.now = 1000.0

    def read_windows(self) -> list[quit_cmd.Window]:
        if self.unreadable:
            raise quit_cmd.QuitError(self.unreadable)
        return self.windows

    @contextlib.contextmanager
    def lock(self) -> Iterator[None]:
        if self.lock_busy:
            raise quit_cmd.QuitError(quit_cmd.LOCK_BUSY)
        yield

    def stop_bosun(self, _keep_awake: bool) -> None:
        if self.stop_fails:
            raise quit_cmd.QuitError(self.stop_fails)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def ports(self) -> quit_cmd.Ports:
        lock: Callable[[], AbstractContextManager[None]] = self.lock
        return quit_cmd.Ports(
            read_windows=self.read_windows,
            updating=lambda: self.updating,
            keep_awake_until=lambda: "20:00",
            lock=lock,
            write_quit=lambda _paused: None,
            stop_console=lambda: self.console,
            stop_bosun=self.stop_bosun,
            sleep=self.sleep,
            clock=lambda: self.now,
            relay_loaded=lambda: self.relay_loaded,
        )


def quit_window(name: str, status: str = "idle") -> quit_cmd.Window:
    return quit_cmd.Window(name, status)


LOCK_WAIT_SECONDS = 180  # BOSUN_WINDOWS_LOCK_WAIT_SECONDS' default
STEPS_SECONDS = 235  # lib/quit_live.py's STEPS_SECONDS (a test holds the two together)
QUIT_WAIT_MINUTES = 10  # BOSUN_QUIT_WAIT_MINUTES' default
QUIT_WINDOWS = [
    quit_window("acme-orchestrator"),
    quit_window("acme-exporter", "busy"),
    quit_window("acme-web", "waiting"),
    quit_window("acme-api"),
]
QUIET_WINDOWS = [quit_window("acme-orchestrator"), quit_window("acme-web", "waiting")]


def quit_run(
    world: World, mode: str, *, minutes: int = QUIT_WAIT_MINUTES, pause: bool = True, sleep: bool = True
) -> tuple[int, Sample]:
    """The exit status of `bosun quit ... --json` for a run over <world>, and the one object it prints."""
    out, err = io.StringIO(), io.StringIO()
    options = quit_cmd.Options(mode, minutes, pause, sleep, True, LOCK_WAIT_SECONDS, STEPS_SECONDS)
    status = quit_cmd.run(options, world.ports(), out, err)
    result: Sample = json.loads(out.getvalue())
    return status, result


def quit_runs() -> dict[str, tuple[int, Sample]]:
    return {
        "quit-plan": quit_run(World(QUIT_WINDOWS), "plan"),
        "quit-plan-refused": quit_run(World(QUIT_WINDOWS, updating=True), "plan"),
        # `quit --plan --json` when the windows cannot be read: exit 1, this on stdout, nothing on stderr
        "quit-plan-failed": quit_run(
            World(QUIET_WINDOWS, unreadable="the windows could not be listed: tmux did not answer"), "plan"
        ),
        "quit-result-stopped": quit_run(World(QUIET_WINDOWS), "finish"),
        # a quit with the phone relay's job loaded: it keeps running, and the result says so
        "quit-result-stopped-relay": quit_run(World(QUIET_WINDOWS, relay_loaded=True), "finish"),
        "quit-result-stopped-console-running": quit_run(
            World(QUIET_WINDOWS, console=("still running", 8765)), "now", pause=False, sleep=False
        ),
        "quit-result-busy": quit_run(World(QUIT_WINDOWS), "finish", minutes=0),
        "quit-result-refused": quit_run(World(QUIT_WINDOWS, updating=True), "now"),
        "quit-result-failed": quit_run(
            World(QUIET_WINDOWS, stop_fails="bosun stop failed: the tmux server did not answer"), "now"
        ),
        "quit-result-failed-early": quit_run(World(QUIET_WINDOWS, lock_busy=True), "now"),
    }


def quit_samples() -> dict[str, Any]:
    """Each quit's object, and `exits`: the exit status each run returned, by fixture name (the app's tests
    pair a reply with its own status, never one typed beside it)."""
    runs = quit_runs()
    return {
        **{name: sample for name, (_status, sample) in runs.items()},
        "exits": {n: s for n, (s, _) in runs.items()},
    }


# ---- bosun app status --json -------------------------------------------------------------------------------


def app_status(installed: str | None) -> Sample:
    """`app_release.status` over a folder made to look the way <installed> says; its path is the fixed one."""
    with tempfile.TemporaryDirectory() as tmp:
        root, app = Path(tmp) / "bosun", Path(tmp) / "bosun.app"
        (root / "app").mkdir(parents=True)
        (root / "app" / "VERSION").write_text("0.1.0\n")
        login = Path(tmp) / "app-login.plist"
        if installed:
            (app / "Contents").mkdir(parents=True)
            info = {"CFBundleIdentifier": "ai.example.bosun", "CFBundleShortVersionString": installed}
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
            login.write_text("")
        state: Sample = {**app_release.status(root, app, login), "path": APP_PATH}
        return state


def app_samples() -> dict[str, Sample]:
    return {"app-status": app_status("0.1.0"), "app-status-not-installed": app_status(None)}


# ---- bosun settings get --json, set --json ---------------------------------------------------------------

SETTINGS_ENV = """\
# acme's bosun: what differs from the defaults
BOSUN_START_TIME="08:30"
BOSUN_UPDATE_CHANNEL="main"
"""


def settings_samples() -> dict[str, Sample]:
    """`settings get --json` over an acme bosun.env, with the defaults the example config holds and bosun's
    own wake, and over one that cannot be read; `set --json` moving the start and the until (learning's time
    moves with them), with the note for another app's wake; and a value refused."""
    known = settings.defaults(settings.EXAMPLE.read_text())
    change = settings.change(SETTINGS_ENV, ["BOSUN_START_TIME=09:00", "BOSUN_AWAKE_UNTIL=18:00"], known)
    try:
        settings.change(SETTINGS_ENV, ["BOSUN_START_TIME=25:00"], known)
    except settings.SettingsError as refused:
        error = str(refused)
    return {
        "settings-get": settings.view(SETTINGS_ENV, None, known, settings.OURS, "/Users/me/.config/bosun"),
        # bosun.env could not be read: no value is shown, never the default
        "settings-get-unreadable": settings.view(
            None, "Permission denied", known, settings.NONE, "/Users/me/.config/bosun"
        ),
        "settings-set": settings.result(change.changed, [settings.WAKE_LEFT]),
        "settings-set-refused": settings.failure(error),
    }


# ---- bosun phone report --json -----------------------------------------------------------------------------


def _at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-04T{clock}+00:00")


def _phone_window(name: str, pid: int, session: str, status: str, since: str, **more: Any) -> WindowFacts:
    return WindowFacts(
        name=name,
        agent="claude",
        version="2.1.240",
        pid=pid,
        session=session,
        status=status,
        status_since=_at(since),
        item_title=more.get("item_title"),
        ask=more.get("ask"),
    )


def _phone_asks() -> tuple[Ask, Ask, Ask]:
    """A permission, a question and a dialog, each as the window's own builder makes it (`claude_prompts`)."""
    run = PendingCall(
        "toolu-0001", "Bash", {"command": "npm test --workspace invoice-exporter"}, _at("09:15:00")
    )
    options = [
        {"label": "CSV", "description": "One row per invoice line."},
        {"label": "JSON (Recommended)", "description": "One object per invoice."},
        {"label": "Parquet", "description": "Columns, for the data team."},
    ]
    choose = PendingCall(
        "toolu-0002",
        "AskUserQuestion",
        {"questions": [{"question": "Which export format?", "options": options}]},
        _at("09:20:30"),
    )
    notice = [{"event": signals.NOTIFICATION, "detail": "A screen that only the Mac can answer."}]
    question = claude_prompts.question_ask("orchestrator", choose, _at("09:20:30"))
    if question is None:
        raise SystemExit("the sample's question is not one claude_prompts reads")
    return (
        claude_prompts.permission_ask("acme-api", run, _at("09:15:00")),
        question,
        claude_prompts.dialog_ask(
            "acme-docs", "wait-1796376300000", claude_prompts.dialog_body(notice), _at("09:25:00")
        ),
    )


def _phone_facts() -> PhoneFacts:
    """Four windows of the acme laptop: a permission, a question, a dialog held back, and one at work."""
    permission, question, dialog = _phone_asks()
    return PhoneFacts(
        deployment="acme-laptop",
        mac_name="Acme laptop",
        bosun_version="2026.12.1",
        running=True,
        since=_at("08:00:00"),
        schedule={"days": "MTWRF", "start": "09:00", "awakeUntil": "18:00", "startAtLogin": True},
        wake_locked=None,
        update_available=None,
        idle_seconds=10.0,
        now=_at("09:26:00"),
        windows=(
            _phone_window(
                "orchestrator",
                4243,
                "session-b",
                "waiting",
                "09:20:30",
                ask=question,
            ),
            _phone_window(
                "acme-api",
                4242,
                "session-a",
                "waiting",
                "09:15:00",
                ask=permission,
            ),
            _phone_window(
                "acme-docs",
                4244,
                "session-c",
                "waiting",
                "09:25:00",
                ask=dialog,
            ),
            _phone_window(
                "acme-web",
                4245,
                "session-d",
                "busy",
                "09:10:00",
                item_title="Running the invoice-exporter tests",
            ),
        ),
        watch=("/Users/me/.local/state/bosun/signals",),
        exits=(ExitFacts("acme-tools", _at("09:12:00"), "agent exited 10:12 (status 0)"),),
    )


SAMPLE_FACTS = _phone_facts()


# The sample's Mac with a proposal waiting on the orchestrator's window (answerable: false), as its own
# file: the phone's tests pin phone-report.json's asks and watch list (docs/design/phone-relay.md,
# "Proposals on the phone").
def _proposal_facts(item: dict[str, Any]) -> ProposalFacts:
    facts = phone_proposals.facts_of(item)
    if facts is None:
        raise ValueError(f"{item['id']}: no proposal the report would send")
    # a placeholder hash, as the other samples have: a real one reads as a secret to detect-secrets
    return replace(facts, spec_hash="0000000000000002") if facts.spec_hash else facts


PROPOSAL_FACTS = replace(
    SAMPLE_FACTS,
    window="orchestrator",
    watch=("/Users/me/.local/state/bosun", *SAMPLE_FACTS.watch),
    proposals=(
        ProposalFacts(
            item_id="task:2026-12-04/a3zm64",
            title="Merge the CSV export PR",
            action="run: gh pr merge https://github.com/acme/exporter/pull/102 --squash",
            spec_hash="0000000000000001",
            proposed_at=_at("09:25:30"),
        ),
        # step 2: ones the phone may answer (Approve or Reject behind Face ID), made from ledger items as the
        # report makes them; a phone that does not know the kind still shows them at the Mac
        *(
            _proposal_facts(item)
            for item in (
                {
                    "id": "mypr:acme/exporter#103",
                    "kind": "my-pr",
                    "state": "approved",
                    "title": "CSV export, part 2",
                    "proposal": {
                        "action": "run: gh pr ready https://github.com/acme/exporter/pull/103",
                        "proposed_at": "2026-12-04T09:26:00+00:00",
                        "spec": {
                            "type": "run",
                            "command": "gh pr ready https://github.com/acme/exporter/pull/103",
                        },
                    },
                },
                {
                    "id": "learn:2026-12-04/b7x2kq",
                    "kind": "learning",
                    "state": "proposed",
                    "title": "An itemized 'no' on item 2 blocked the yes on item 1",
                    "fields": {"target": "repo-change", "text": "Scope an itemized 'no' to its own item."},
                    "proposal": {
                        "action": "[learn: repo-change] "
                        "An itemized 'no' on item 2 blocked the yes on item 1\n"
                        "Change: a change to the bosun repo (you make and commit it):\n"
                        "Scope an itemized 'no' to its own item.",
                        "proposed_at": "2026-12-04T09:27:00+00:00",
                    },
                },
            )
        ),
    ),
)


# The sample's Mac with a decision waiting on me: a choice, its options as buttons or my own words, answered
# on the phone and sent back to the orchestrator (docs/design/phone-relay.md, "Decisions on the phone").
DECISION_FACTS = replace(
    SAMPLE_FACTS,
    window="orchestrator",
    windows=(),
    decisions=(
        DecisionFacts(
            item_id="decision:task:2026-12-04/a3zm64/k2p9wd",
            subject="Round per line or once on the total?",
            options=("6a: per line, then total", "6b: total first, round once"),
            details="6a matches the PDF invoices, 6b the ERP. The window recommends 6a.",
            parent="task:2026-12-04/a3zm64",
            parent_title="Round currencies per customer",
            opened_at=_at("09:28:00"),
        ),
    ),
    # What settled the requests that left the report: a decision chosen at the Mac, and a proposal
    # rejected on a phone. See "What settled a request" in docs/design/phone-relay.md.
    settled=(
        SettledFacts(
            "decision:ffbaa9376694b337750ccbff99b59196:3c3a43b94b3b6902",
            "6b: total first, round once",
            "mac",
            _at("09:21:00"),
            choice=True,
        ),
        SettledFacts(
            "proposal:79009fc88d4b0f5a2691dd3cec9b5a2d:bd8fd49b6242bfdb",
            "Rejected",
            "phone",
            _at("09:24:30"),
        ),
    ),
)


# The sample's Mac with an approved step that waits for it to be unlocked (docs/design/events.md, "The Mac is
# unlocked"): a dialog, so an app from before it shows it too.
UNLOCK_FACTS = replace(
    SAMPLE_FACTS,
    window="orchestrator",
    windows=(),
    unlocks=(
        UnlockFacts(
            item_id="task:2026-12-04/b7q2xn",
            title="TestFlight build 38",
            said="approved, waits for the Mac to be unlocked since Fri 04 Dec 09:20",
            approved_at=_at("09:20:00"),
        ),
    ),
)


# The sample's Mac with an approval typed in a window that waited for nothing (docs/design/phone-relay.md, "An
# approval in the wrong window"): a dialog too.
NOTICE_FACTS = replace(
    SAMPLE_FACTS,
    window="orchestrator",
    windows=(),
    notices=(NoticeFacts("session-b:prompt-1", "acme-api", "Approved all", 9, _at("09:20:00")),),
)


# The sample's Mac with what I composed on the phone: an item handed to a window, with its PR and a thread,
# and one that reached the Mac late, waiting on my Approve (docs/design/phone-relay.md, "Compose on the
# phone").
COMPOSE_FACTS = replace(
    SAMPLE_FACTS,
    window="orchestrator",
    windows=(),
    projects=("acme-exporter", "acme-web"),
    composed=(
        ComposedFacts(
            item_id="task:2026-12-04/k5m2qa",
            command="cmd-1796380200-0a1b2c",
            title="Add the VAT column to the CSV export",
            text="Did the nightly export ever get its VAT column? If not, add it.",
            state="proposed",
            open=True,
            since=_at("09:10:00"),
            updated=_at("09:10:00"),
            needs_you=True,
        ),
        ComposedFacts(
            item_id="task:2026-12-04/r7t3wx",
            command="cmd-1796376600-3d4e5f",
            title="Stream large files in the invoice exporter",
            text="The nightly export fails on large files since Friday's release. Find out why and fix it.",
            state="delegated",
            open=True,
            since=_at("08:10:00"),
            updated=_at("09:20:00"),
            hint="task",
            project="acme-exporter",
            window="acme-api",
            working_in="acme-api",
            summary="Streams the file in chunks; the tests pass, CI pending.",
            children=(
                ChildFacts(
                    item_id="mypr:acme/exporter#12",
                    kind="my-pr",
                    title="Stream large files in chunks",
                    state="open",
                    needs_you=False,
                    url="https://github.com/acme/exporter/pull/12",
                ),
            ),
            thread=(
                ThreadFacts(_at("08:12:00"), "bosun", "Handed to acme-api; it reproduces the failure first."),
                ThreadFacts(_at("08:30:00"), "you", "Keep the old format for the March files."),
                ThreadFacts(_at("09:20:00"), "bosun", "PR #12 is up; CI is running."),
            ),
        ),
    ),
)


# The sample's Mac with a long command waiting in acme-api, its hook waiting at it: the `command` kind, whole
# (docs/design/phone-relay.md, "Long commands"). A phone that does not know the kind shows it at the Mac.
def _command_facts() -> PhoneFacts:
    command = (
        'gh api graphql -f query=\'query { repository(owner: "acme", name: "exporter") { pullRequests('
        "states: OPEN, first: 20) { nodes { number title headRefName mergeable reviewDecision "
        "author { login } createdAt updatedAt additions deletions changedFiles "
        "labels(first: 10) { nodes { name } } commits(last: 1) {"
        " nodes { commit { statusCheckRollup { state contexts(first: 50) { nodes { ... on CheckRun { name "
        "conclusion } ... on StatusContext { context state } } } } } } } } } } }' --jq '.data.repository."
        'pullRequests.nodes[] | select(.mergeable == "MERGEABLE") | [.number, .title, .reviewDecision] | '
        "@tsv' | while IFS=$'\\t' read -r number title decision; do echo \"#$number $title ($decision)\"; "
        "done | sort -n | head -20"
    )
    run = PendingCall("toolu-0003", "Bash", {"command": command}, _at("09:15:00"))
    ask = claude_prompts.permission_ask("acme-api", run, _at("09:15:00"))
    if not ask.command:
        raise SystemExit("the sample's long command is not one claude_prompts keeps whole")
    return replace(
        SAMPLE_FACTS,
        windows=(_phone_window("acme-api", 4242, "session-a", "waiting", "09:15:00", ask=ask),),
    )


def phone_samples() -> dict[str, Any]:
    """What the phone's Swift tests decode (phone/Tests/CodecTests/Fixtures/phone-report*.json)."""
    return {
        "phone-report.json": phone_report.report(SAMPLE_FACTS),
        "phone-report-proposal.json": phone_report.report(PROPOSAL_FACTS),
        "phone-report-command.json": phone_report.report(_command_facts()),
        "phone-report-decision.json": phone_report.report(DECISION_FACTS),
        "phone-report-compose.json": phone_report.report(COMPOSE_FACTS),
        "phone-report-unlock.json": phone_report.report(UNLOCK_FACTS),
        "phone-report-notice.json": phone_report.report(NOTICE_FACTS),
    }


# ---- the files ---------------------------------------------------------------------------------------------


def samples() -> dict[str, Any]:
    """Every fixture, by file name (without .json)."""
    with utc():
        return {
            **status_samples(),
            **update_check_samples(),
            **update_plan_samples(),
            **quit_samples(),
            **app_samples(),
            **settings_samples(),
        }


def render(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True) + "\n"


def write(folder: Path) -> None:
    """The fixtures in <folder>, and none that is no longer made."""
    made = samples()
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob("*.json"):
        if path.stem not in made:
            path.unlink()
    for name, value in made.items():
        (folder / f"{name}.json").write_text(render(value))


def write_phone(folder: Path = PHONE_FIXTURES) -> None:
    """The phone's sample in <folder>, deleting nothing (the folder holds hand-written vectors)."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, value in phone_samples().items():
        (folder / name).write_text(render(value))


def main() -> int:
    write(FIXTURES)
    write_phone()
    print(f"wrote {len(list(FIXTURES.glob('*.json')))} fixtures to {FIXTURES.relative_to(ROOT)}")
    print(f"wrote {', '.join(phone_samples())} to {PHONE_FIXTURES.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
