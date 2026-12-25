"""`bosun context`'s Morning setup section: what today's morning run and setup failed at and has not done
since, one line each, with the command that fixes it and whether that needs the Mac itself (guide:
docs/configuration.md, "A setup step that failed"). The chores count a line here as pending, so a check-in
never answers "nothing new" while one shows.

Three sources, each read as it stands now, so that a later success clears a line:

- sessions.yml, while bosun cannot read it: why, as `bosun context` just found it (sessions_problem in
  lib/common.sh), since no window starts and nothing that lists them works meanwhile;
- setup's steps (lib/setup_steps.py): each step whose last outcome is a failure in today's workday
  (awake.workday);
- the morning run's problems (the last real run in today's morning log, read by the watchdog's own parser):
  the words of its "finished with problems" line but `setup`, whose steps the first source lists. A later
  run that completed leaves nothing.

    morning_setup.py --state-dir D --session S --log-dir L --days MTWRF --start 08:00 --until 20:00 \
        [--sessions-file F --sessions-problem WHY]

prints the lines, or "(none)"."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path

import awake
import setup_steps
import watchdog
from setup_steps import StepOutcome


NONE = "(none)"
SETUP_PROBLEM = "setup"  # the morning's word for a setup that failed: its steps say which
PROBLEM_WORDS = re.compile(r"finished with problems: (?P<words>[^;(]*)")
RERUN = "bosun morning --now"
CHECK_SESSIONS = "'bosun doctor'"
# The steps a dry run checks for real (an AWS profile, the Claude login): its ok clears their line.
RECHECKED = ("aws:", "claude-login")
RECHECK = "; then 'bosun setup --dry-run' on the Mac checks it again, which clears this line"


def morning_problems(run: watchdog.MorningRun | None) -> list[str]:
    """The problem words of <run> (the day's last real morning run) but setup's; none once it completed."""
    if run is None or run.outcome != "problems":
        return []
    for line in run.problems:
        found = PROBLEM_WORDS.search(line)
        if found:
            return [word for word in found["words"].split() if word != SETUP_PROBLEM]
    return []


def needs_mac(yes: bool) -> str:
    return "yes (a browser approval or sign-in)" if yes else "no"


def step_line(step: StepOutcome) -> str:
    when = step.when
    at = f"{when:%H:%M} " if when else ""
    fix = step.fix or "(none recorded: see the setup log)"
    if step.fix and step.key.startswith(RECHECKED):
        fix += RECHECK
    return f"- {at}{step.what or step.key} | fix: {fix} | needs the Mac: {needs_mac(step.needs_mac)}"


def run_line(run: watchdog.MorningRun, words: Sequence[str], log: Path) -> str:
    problems = " ".join(words)
    return (
        f"- {run.started:%H:%M} the morning run finished with problems: {problems} (its log: {log})"
        f" | fix: {RERUN} runs it again | needs the Mac: {needs_mac(False)}"
    )


def sessions_line(path: str, problem: str) -> str:
    return (
        f"- bosun cannot read {path} (no window starts, and no command that lists them works): {problem}"
        f" | fix: put right what this names, then {CHECK_SESSIONS} on the Mac checks it again and says why"
        f" while it still fails | needs the Mac: {needs_mac(False)}"
    )


def section(
    steps: Mapping[str, StepOutcome],
    run: watchdog.MorningRun | None,
    log: Path,
    workday: date,
    sessions: Sequence[str] = (),
) -> list[str]:
    """The section's lines: <sessions> (sessions_line), each failing step of <workday>, then the morning run's
    own problems; or (none)."""
    lines = [*sessions, *(step_line(step) for step in setup_steps.failing(steps, workday))]
    words = morning_problems(run)
    if run is not None and words:
        lines.append(run_line(run, words, log))
    return lines or [NONE]


def workday_of(days: str, start: str, until: str, now: datetime) -> date:
    """The workday <now> belongs to by the awake window's settings; today when they do not parse."""
    try:
        return awake.workday(awake.window_from_settings(days, start, until), now)
    except awake.SettingsError:
        return now.date()


def main(argv: Sequence[str] | None = None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(prog="morning_setup.py")
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--days", default="")
    parser.add_argument("--start", default="")
    parser.add_argument("--until", default="")
    parser.add_argument("--sessions-file", default="")
    parser.add_argument("--sessions-problem", default="", help="why it cannot be read; empty when it can")
    args = parser.parse_args(argv)
    day = workday_of(args.days, args.start, args.until, now or datetime.now())
    log = args.log_dir / awake.morning_log_name(day)
    steps = setup_steps.read(setup_steps.file_of(args.state_dir, args.session))
    problem = args.sessions_problem
    sessions = [sessions_line(args.sessions_file, problem)] if problem else []
    print("\n".join(section(steps, watchdog.last_real_run(log), log, day, sessions)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
