"""What the morning's setup waits for you on: a sign-in in the browser (an AWS SSO login, a `run_sign_in`
step) that `bosun morning` started the windows ahead of (design: docs/design/menu-bar.md, "The CLI side").

The record is `setup-waits-<session>.txt` in the state folder. `bosun morning` makes it empty before its
setup and removes it once setup is over. `setup_waits_on_you` (lib/setup-helpers.sh) adds a line when a step
starts to wait, `<epoch seconds it gives up at>\t<what>`, and `setup_waits_over` empties the file when that
step ends. The last line is what waits now. A line whose time has passed is nothing: its step timed out, or
the morning run was killed before it could remove the file. Read by `bosun status --json`
(lib/menu_status_live.py). Pure but for `read`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class SetupWait:
    what: str  # what waits, as its step said it ("the AWS SSO login for SSO session corp (...)")
    until: datetime  # when the step gives up, local and naive

    def as_json(self) -> dict[str, str]:
        return {"what": self.what, "until": self.until.astimezone().isoformat(timespec="minutes")}


def json_of(wait: SetupWait | None) -> dict[str, str] | None:
    """`bosun status --json`'s `setup_waits`: the wait as `{"what", "until"}`, or null when nothing waits."""
    return wait.as_json() if wait is not None else None


def file_of(state_dir: Path, session: str) -> Path:
    return state_dir / f"setup-waits-{session}.txt"


def parse(text: str, now: datetime) -> SetupWait | None:
    """What waits now, from the record's <text>: its last line, unless that is garbled or its time is past
    <now> (local and naive)."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    stamp, _, what = lines[-1].partition("\t")
    try:
        until = datetime.fromtimestamp(int(stamp))
    except (ValueError, OverflowError, OSError):
        return None
    if not what.strip() or until <= now:
        return None
    return SetupWait(what.strip(), until)


def read(state_dir: Path, session: str, now: datetime) -> SetupWait | None:
    """What the morning's setup waits for you on now, if anything (None: no record, or nothing waits)."""
    try:
        text = file_of(state_dir, session).read_text()
    except (OSError, UnicodeDecodeError):
        return None
    return parse(text, now)
