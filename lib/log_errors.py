"""The errors in bosun's logs, as the watchdog's `log-errors` check follows them (docs/watchdog.md): one
alert for an error however many lines it logs, a repeat while it lasts, and one line when it stopped.
Pure: the check reads the logs (lib/watchdog.py) and keeps what `after_scan` returns.

An error is its text alone: not when it was logged, how often, in which log, or by which command, since one
cause (a sessions.yml that cannot be read) is logged by every command that meets it. Its times are its
lines' own, never the scan's: a scan's lines are read again by the next one when its alert could not go out
(outside the awake window, say), and must come to the same episode, with the same keys.

It is over once full scans at most MAX_GAP apart saw no new line of it for `quiet_after`: time the Mac
slept, or that nothing watched, proves nothing. Nor does a log that reached its day's cap (log_to_file in
lib/common.sh)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any


STAMP = "%Y-%m-%d %H:%M:%S"
CHECK = "log-errors"
LINE = re.compile(
    r"^(?P<at>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \[(?P<command>[^\]]+)\] (?P<text>(?:ERROR|FAIL):.*)"
)
REPEAT_AFTER = timedelta(hours=4)
QUIET_MINUTES = 60  # at least; twice the check-ins' interval when that is longer (quiet_after)
MAX_GAP = timedelta(minutes=15)  # between scans: a longer one means the Mac slept in between
# An error that lasted less gets no line when it stops: its one alert said all there is.
LASTED = timedelta(minutes=5)
TEXT_CHARS = 300


@dataclass(frozen=True)
class Episode:
    """An error since its first line: `alerts` counts what was sent for it, `quiet_since` and `quiet_seen` the
    first and last scan since its last line."""

    text: str
    commands: tuple[str, ...]
    logs: tuple[str, ...]
    since: str
    last: str
    lines: int = 1
    alerts: int = 0
    alerted_at: str = ""
    quiet_since: str = ""
    quiet_seen: str = ""

    @classmethod
    def load(cls, data: Mapping[str, Any]) -> Episode:
        return cls(**{**data, "commands": tuple(data["commands"]), "logs": tuple(data["logs"])})

    def data(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def lasted(self) -> bool:
        return moment(self.last) - moment(self.since) >= LASTED


@dataclass(frozen=True)
class Said:
    key: str  # the finding's de-duplication key
    message: str


@dataclass
class Scan:
    """What a scan came to: the episodes to keep, what is logged now (an alert when its key is new), and the
    errors that stopped."""

    episodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[Said] = field(default_factory=list)
    over: list[Said] = field(default_factory=list)


def moment(stamp: str) -> datetime:
    return datetime.strptime(stamp, STAMP)


def quiet_after(checkin_minutes: float) -> timedelta:
    """How long an error must not be logged to be over: longer than the check-ins that may meet it again."""
    return timedelta(minutes=max(QUIET_MINUTES, 2 * checkin_minutes))


def joined(one: Episode, more: Episode) -> Episode:
    """<one> with the lines of <more>, logged after it or beside it (another log); no longer quiet."""
    return replace(
        one,
        commands=tuple(dict.fromkeys(one.commands + more.commands)),
        logs=tuple(dict.fromkeys(one.logs + more.logs)),
        since=min(one.since, more.since),
        last=max(one.last, more.last),
        lines=one.lines + more.lines,
        quiet_since="",
        quiet_seen="",
    )


def grouped(lines: Iterable[tuple[str, str]]) -> dict[str, Episode]:
    """The errors among <lines> (log name, line), by the digest of their text."""
    found: dict[str, Episode] = {}
    for log, line in lines:
        match = LINE.match(line)
        if match is None:
            continue
        text = match["text"].strip()
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        episode = Episode(text, (match["command"],), (log,), match["at"], match["at"])
        found[digest] = joined(found[digest], episode) if digest in found else episode
    return found


def described(episode: Episode) -> str:
    text = f"[{', '.join(episode.commands)}] {episode.text}"
    return text if len(text) <= TEXT_CHARS else text[: TEXT_CHARS - 3] + "..."


def minute(stamp: str) -> str:
    return stamp[:-3]


def alert_text(episode: Episode) -> str:
    if episode.lines == 1:
        return f"new ERROR line in the bosun logs ({episode.logs[0]}): {described(episode)}"
    if episode.alerts <= 1:
        where = f"{episode.lines} new ERROR lines in the bosun logs"
        return f"{where}, all the same, since {minute(episode.since)}: {described(episode)}"
    return (
        f"still logged in the bosun logs: {episode.lines} ERROR lines since {minute(episode.since)}, "
        f"the last at {minute(episode.last)}: {described(episode)}"
    )


def over_text(episode: Episode) -> str:
    return (
        f"stopped: this error has not been logged since {minute(episode.last)} ({episode.lines} lines from "
        f"{minute(episode.since)}): {described(episode)}"
    )


def logged(digest: str, episode: Episode, now: datetime) -> tuple[Episode, Said]:
    """<episode>, whose lines this scan read, and its finding: a new key when an alert is due (its first, or
    REPEAT_AFTER since the last), else the last alert's."""
    if not episode.alerted_at or now - moment(episode.alerted_at) >= REPEAT_AFTER:
        episode = replace(episode, alerts=episode.alerts + 1, alerted_at=now.strftime(STAMP))
    return episode, Said(f"{CHECK}:{digest}:{episode.since}:{episode.alerts}", alert_text(episode))


def unlogged(episode: Episode, now: datetime, full: Collection[str]) -> Episode:
    """<episode> after a scan that read no line of it. Nothing is known when one of its logs is <full>."""
    if full and set(episode.logs) & set(full):
        return replace(episode, quiet_since="", quiet_seen="")
    at = now.strftime(STAMP)
    watched = episode.quiet_seen and now - moment(episode.quiet_seen) <= MAX_GAP
    return replace(episode, quiet_since=episode.quiet_since if watched else at, quiet_seen=at)


def is_over(episode: Episode, quiet: timedelta) -> bool:
    return bool(episode.quiet_since) and moment(episode.quiet_seen) - moment(episode.quiet_since) >= quiet


def after_scan(
    known: Mapping[str, Mapping[str, Any]],
    lines: Iterable[tuple[str, str]],
    now: datetime,
    quiet: timedelta,
    full: Collection[str] = (),
) -> Scan:
    """The <known> episodes and the new <lines> of a scan at <now>; <full>: today's logs that hold no more."""
    scan = Scan()
    found = grouped(lines)
    episodes = {digest: Episode.load(data) for digest, data in known.items()}
    for digest, new in found.items():
        episode = joined(episodes[digest], new) if digest in episodes else new
        episodes[digest], said = logged(digest, episode, now)
        scan.errors.append(said)
    for digest in episodes.keys() - found.keys():
        episodes[digest] = episode = unlogged(episodes[digest], now, full)
        if not is_over(episode, quiet):
            continue
        del episodes[digest]
        if episode.lasted:
            scan.over.append(Said(f"{CHECK}:{digest}:{episode.since}:over", over_text(episode)))
    scan.episodes = {digest: episode.data() for digest, episode in episodes.items()}
    return scan
