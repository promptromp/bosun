"""`bosun context`'s "bosun version" section: the version installed and since when, how the last `bosun
update` ended (or that it still runs), and whether the branch has commits that are not installed.

The orchestrator starts an update detached, its output in a log that stays empty for a while, and once took a
finished one for one that never started. This says it from what the update itself records (lib/update_run.py,
and lib/update_state.py for its step and the windows it still waits for) and from the install link.

    installed_version.py --state-dir <dir>    the section's lines; always exit 0"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import install_paths
import update_check
import update_lookup
import update_run
import update_state
import versions
from update_run import Run
from update_state import UpdateState


ROOT = Path(__file__).resolve().parents[1]
NO_RUN = "- last `bosun update`: none recorded"


@dataclass(frozen=True)
class Facts:
    """What the update's own files say now."""

    installed: str  # the commit installed, "" when git cannot say
    run: Run | None = None
    run_alive: bool = False
    record: UpdateState | None = None  # update.json
    record_runs: bool = False  # the update it records is the one running
    owed: tuple[str, ...] = ()  # the windows an update still brings along


def short(commit: str) -> str:
    return commit[: update_check.SHORT] or "unknown"


def local(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M:%S}"


def local_iso(text: str) -> str:
    """The ISO time <text> as local time; as it is when it is none."""
    try:
        return local(datetime.fromisoformat(text))
    except ValueError:
        return text


def _moved(before: str, after: str) -> str:
    return f"{short(before)} -> {short(after)}"


def _switched(run: Run, installed: str) -> bool:
    return bool(run.from_commit and installed) and run.from_commit != installed


def _running(run: Run, facts: Facts) -> str:
    step = f" (at step {facts.record.step})" if facts.record is not None and facts.record_runs else ""
    if _switched(run, facts.installed):
        return f"still running{step}: {_moved(run.from_commit, facts.installed)} is installed already"
    return f"still running{step}: nothing switched yet"


def _ended(run: Run) -> str:
    moved = _moved(run.from_commit, run.to_commit) if _switched(run, run.to_commit) else ""
    if run.exit_code != 0:
        after = f" ({moved} was installed before that)" if moved else ""
        return f"failed: {run.line or f'exit status {run.exit_code}'}{after}"
    return f"installed {moved}" if moved else f"installed nothing: {run.line or 'it said nothing'}"


def _cut_short(run: Run, facts: Facts) -> str:
    """A run that recorded no end and whose process is gone (killed, a crash, a restart of the Mac)."""
    if _switched(run, facts.installed):
        moved = _moved(run.from_commit, facts.installed)
        return f"no end recorded and no longer running, but {moved} is installed"
    return "failed: cut short, with no end recorded and no longer running; nothing was switched"


def _recorded_only(record: UpdateState) -> str:
    """An update a bosun from before update-run.json ran: what update.json alone says."""
    moved = _moved(record.from_commit, record.to_commit)
    if record.step in update_state.PAST_CHECKS:
        what = f"installed {moved}"
    elif record.step in update_state.PUT_BACK:
        what = f"failed: {record.error or record.step} ({moved} was not installed)"
    else:
        what = f"stopped at step {record.step} ({moved})"
    return f"- last `bosun update`: started {local_iso(record.started_at)}, end not recorded: {what}"


def last_update(facts: Facts) -> str:
    """The line on the last run."""
    run = facts.run
    if run is None:
        return _recorded_only(facts.record) if facts.record is not None else NO_RUN
    said = f"- last `bosun update`: started {local_iso(run.started_at)}, "
    if run.ended_at:
        return f"{said}ended {local_iso(run.ended_at)}: {_ended(run)}"
    return said + (_running(run, facts) if facts.run_alive else _cut_short(run, facts))


def update_lines(facts: Facts) -> list[str]:
    owed = f"- windows it still brings along: {', '.join(facts.owed)}" if facts.owed else ""
    return [line for line in (last_update(facts), owed) if line]


def not_installed(branch: str, count: int) -> str:
    if count == 0:
        return f"- not installed: nothing, origin/{branch} has no newer commit"
    return f"- not installed: {count} commit{'' if count == 1 else 's'} on origin/{branch}"


# ---- the facts ------------------------------------------------------------------------------------


def gather(state_dir: Path) -> Facts:
    run = update_run.read(state_dir)
    record = update_state.read(state_dir)
    owing = update_state.owing(record, abandoned=update_state.abandoned(state_dir))
    return Facts(
        installed=update_run.installed_commit(),
        run=run,
        run_alive=run is not None and update_run.alive(run),
        record=record,
        record_runs=update_state.record_runs(state_dir, record),
        owed=owing.pending if owing is not None else (),
    )


def installed_line(commit: str) -> str:
    """The version installed, and since when: the install link is made anew by every switch."""
    install = install_paths.install_path(ROOT)
    if versions.current(install) is None:
        return f"- installed: {short(commit)}, a checkout at {ROOT}, which git updates, not `bosun update`"
    since = datetime.fromtimestamp(install.lstat().st_mtime).astimezone()
    return f"- installed: {short(commit)}, since {local(since)}"


def branch_line() -> str:
    if not install_paths.is_version_folder(ROOT):
        return "- not installed: not looked up for a checkout"
    try:
        return not_installed(*update_lookup.commits_not_installed())
    except update_lookup.LookupFailed as exc:
        return f"- not installed: unknown ({exc})"


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="installed_version.py", allow_abbrev=False)
    parser.add_argument("--state-dir", type=Path, required=True)
    facts = gather(parser.parse_args(list(argv)).state_dir)
    print("\n".join([installed_line(facts.installed), *update_lines(facts), branch_line()]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
