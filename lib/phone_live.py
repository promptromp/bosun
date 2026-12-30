"""`bosun phone report`'s world: the Mac's real facts, gathered into lib/phone_report.py's PhoneFacts, and the
report printed (design: docs/design/phone-relay.md). Run by libexec/bosun-phone, which passes the config it
has loaded in the environment (BOSUN_STATE_DIR, BOSUN_SESSION_NAME, BOSUN_TMUX_SOCKET, BOSUN_DAYS,
BOSUN_START_TIME, BOSUN_AWAKE_UNTIL, BOSUN_START_AT_LOGIN, BOSUN_MAC_NAME, BOSUN_DEPLOYMENT,
BOSUN_UPDATE_CHANNEL, BOSUN_ORCHESTRATOR).

    phone_live.py report [--json]      print the report (always JSON; a person has no use for another form)
    phone_live.py due                  which of the slow cache's parts are due: "update", "wake", or nothing
    phone_live.py answer <ask id> (--choice <label> | --text -) [--json]
                                       `bosun phone answer` (lib/phone_answer.py) over the live ports below
    phone_live.py refresh-slow --wake yes|no|skip
                                       refresh the parts that are due. The wake answer is the shell's (sudo -n
                                       runs the wake helper's --check there). Run detached, by `bosun phone
                                       refresh-slow`, and never waited for
    phone_live.py forget-wake          drop the wake answer, so that the next report asks again

Only reads, but for the slow cache (`phone-slow.json`, in the state folder). Two things are too slow to wait
for in a report: whether a newer bosun exists (a look at the origin, every 6 hours) and whether the wake needs
a password (whether sudo runs the wake helper with none, every 10 minutes; `bosun settings allow-wake` drops
the answer). A report reads the cache and, when a part is due, starts a detached `bosun phone refresh-slow`
and goes on; the first report has neither part, and leaves both out. A refresh records the attempt's time even
when it learned nothing (offline), so a failure is not tried at every report, and the command holds a lock, so
two never run at once."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import activity
import agent_state
import console_data
import console_ledger
import events
import install_paths
import misplaced_approval
import pane_input
import phone_answer
import phone_compose
import phone_decisions
import phone_diagnostics
import phone_notes
import phone_proposals
import phone_report
import phone_settled
import phone_waiting
import redact
import run_locked
import unlock_watch
import update_check
import update_lookup
import versions
from agent_files import Ask, AskReader, CallEnd, Decider, Decision
from event_model import EventsError
from phone_ids import ask_id, is_decision_id, is_proposal_id
from phone_report import ExitFacts, PhoneFacts, UnlockFacts, WindowFacts


ROOT = Path(__file__).resolve().parents[1]
SLOW_FILE = "phone-slow.json"
SENT_FILE = "phone-sent.json"  # the asks the report sent (phone_settled)
TYPED_FILE = "phone-typed.json"  # the window prompts the phone answered, written by `bosun phone answer`
AT_THE_MAC = "Answer it at the Mac."
ANSWER_LOCK = "phone-answer.lock"  # one answer at a time, Mac-wide
SEND_SECONDS = 30  # the most `bosun send` gets for an answer's text (phone_answer.TOTAL_SECONDS)
SEND_SPARE = 5  # send's own wait for the input line (BOSUN_SEND_WAIT_SECONDS) ends this much before
TAKES_INPUT = ("idle", "busy", "shell")  # agent_takes_input in lib/agents.sh
UPDATE_EVERY = timedelta(hours=6)
WAKE_EVERY = timedelta(minutes=10)
COMMAND_SECONDS = 10
# `bosun sessions --json`: about 3 s on a quiet Mac, past COMMAND_SECONDS on a loaded one (load average 38, on
# 2026-12-16), which read as no windows; under the relay's 30 s kill of the report (RelayEngine.reportTimeout)
SESSIONS_SECONDS = 20
SESSIONS = ["sessions", "--json"]
NANOSECONDS = 1e9
IDLE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')

Run = Callable[[list[str]], str]


def seconds_for(argv: list[str]) -> float:
    """How long a read may take: SESSIONS_SECONDS for the windows, COMMAND_SECONDS for anything else."""
    return float(SESSIONS_SECONDS if argv[1:] == SESSIONS else COMMAND_SECONDS)


def run_command(argv: list[str], timeout: float | None = None) -> str:
    """<argv>'s output, no terminal for its input; OSError or TimeoutExpired when it cannot be had."""
    done = subprocess.run(  # our own read-only commands, no shell
        argv,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=seconds_for(argv) if timeout is None else timeout,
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


def due(cache: Mapping[str, Any], now: datetime, *, wake: bool = True) -> tuple[bool, bool]:
    """(the update look is due, the wake check is due); the wake check never is when bosun sets no wake
    (<wake> false: BOSUN_WAKE is not 1)."""
    return _is_due(cache.get("update"), now, UPDATE_EVERY), wake and _is_due(
        cache.get("wake"), now, WAKE_EVERY
    )


def wake_set(env: Mapping[str, str]) -> bool:
    """Whether bosun sets the Mac's wake (BOSUN_WAKE=1): only then is its password asked about."""
    return env.get("BOSUN_WAKE") == "1"


def slow_facts(
    state_dir: Path, now: datetime, start_refresh: Callable[[], None], *, wake: bool = True
) -> tuple[str | None, bool | None]:
    """(the newer version, whether the wake needs a password) as the cache last had them, None for what it
    never learned, and the wake's always None when bosun sets none (<wake> false); with a part due,
    <start_refresh> is called (once) and the answer is not waited for."""
    cache = read_slow(state_dir)
    if any(due(cache, now, wake=wake)):
        start_refresh()
    available = (cache.get("update") or {}).get("available")
    needs = (cache.get("wake") or {}).get("locked")
    return (
        available if isinstance(available, str) and available else None,
        needs if wake and isinstance(needs, bool) else None,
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
        cache["wake"] = {"at": wake[1].isoformat(timespec="seconds"), "locked": wake[0]}
    _replace_slow(state_dir, cache)


def forget_wake(state_dir: Path) -> None:
    """The wake answer dropped, so that the next report finds it due and asks sudo again: `bosun settings
    allow-wake` changed it, and the phone should not wait out WAKE_EVERY to see that."""
    cache = read_slow(state_dir)
    if cache.pop("wake", None) is not None:
        _replace_slow(state_dir, cache)


def _replace_slow(state_dir: Path, cache: Mapping[str, Any]) -> None:
    replace_json(state_dir, SLOW_FILE, cache)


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


def ledger_items(state_dir: Path) -> list[Mapping[str, Any]]:
    """The ledger's items, as `ledger.json` holds them; none when it cannot be read (the report goes on)."""
    try:
        found = console_data.parse_ledger((state_dir / console_data.LEDGER_FILE).read_text()).get("items", {})
    except (OSError, ValueError):
        return []
    return (
        [item for item in found.values() if isinstance(item, Mapping)] if isinstance(found, Mapping) else []
    )


def replace_json(state_dir: Path, name: str, data: Mapping[str, Any]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    temporary = state_dir / f".{name}.{os.getpid()}"
    try:
        temporary.write_text(json.dumps(data) + "\n")
        os.replace(temporary, state_dir / name)
    except BaseException:  # cut short (a full disk, a refused rename, a signal): no temporary file left
        temporary.unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> object:
    """<path>'s JSON, or None when it cannot be read: the caches only add detail."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def call_ended(call: phone_settled.SentCall) -> CallEnd | None:
    """How a person answered a window's prompt, through its agent's reader (AskReader.ended)."""
    module = agent_state.AGENTS.get(call.harness)
    reader = module.PROFILE.asks if module else None
    return reader.ended(call.transcript, call.key) if reader and reader.ended else None


def settled_facts(
    state_dir: Path,
    items: Sequence[Mapping[str, Any]],
    sent: Sequence[tuple[str, phone_settled.Asked]],
    now: datetime,
) -> tuple[phone_report.SettledFacts, ...]:
    """What settled each ask that left the report (phone_settled), with <sent> (ask id, what it is about) what
    this report sends; `phone-sent.json` is written again only when it changes. A cache that cannot be read or
    written leaves the detail out, never the report."""
    before = phone_settled.read_sent(_read_json(state_dir / SENT_FILE))
    after = phone_settled.resolve(phone_settled.update_sent(before, sent, now), call_ended, now)
    if after != before:
        with contextlib.suppress(OSError):
            replace_json(state_dir, SENT_FILE, phone_settled.sent_json(after))
    book = {str(item.get("id")): item for item in items if item.get("id")}
    typed = phone_settled.read_typed(_read_json(state_dir / TYPED_FILE))
    return phone_settled.settled(after, book, typed)


def unlock_facts(state_dir: Path, items: Sequence[Mapping[str, Any]]) -> tuple[UnlockFacts, ...]:
    """The approved steps that wait for the Mac to be unlocked, by `bosun events`' last reading (none with
    events off, or while its state cannot be read)."""
    try:
        waits = unlock_watch.phone_waits(items, unlock_watch.saved_watch(state_dir))
    except (EventsError, KeyError, TypeError, ValueError):
        return ()
    return tuple(
        UnlockFacts(w.item, redact.redact(w.title), unlock_watch.since_text(w.approved), w.approved)
        for w in waits
    )


def window_sending(
    entries: Sequence[Mapping[str, Any]], windows: Sequence[WindowFacts]
) -> tuple[tuple[str, phone_settled.Asked], ...]:
    """What a report sends of the windows' prompts about a call (an ask with a tool: a permission, a question
    or one only the Mac answers), when the window's agent tells how they were answered: (ask id, the call)."""
    transcripts = {
        str(e.get("name") or ""): str(e["agent"].get("transcript") or "")
        for e in entries
        if isinstance(e.get("agent"), Mapping)
    }
    return tuple(
        (phone_report.window_ask_id(window, window.ask), phone_settled.Asked(call=call))
        for window in windows
        if window.ask is not None
        and (call := _sent_call(window, window.ask, transcripts.get(window.name, "")))
    )


def _sent_call(window: WindowFacts, ask: Ask, transcript: str) -> phone_settled.SentCall | None:
    """<ask> as a prompt about a call to read the answer of later, when it is one and its agent tells."""
    module = agent_state.AGENTS.get(window.agent)
    reader = module.PROFILE.asks if module else None
    told = reader is not None and reader.ended is not None
    return (
        phone_settled.SentCall(window.agent, transcript, ask.key)
        if told and ask.tool and transcript
        else None
    )


def record_typed(state_dir: Path, ask: str, now: datetime) -> None:
    """Note that the phone answered window prompt <ask> (`phone-typed.json`), under the answer's lock, which
    this process holds; a note that cannot be written only leaves the place unsaid (read as the Mac)."""
    typed = phone_settled.read_typed(_read_json(state_dir / TYPED_FILE))
    with contextlib.suppress(OSError):
        replace_json(state_dir, TYPED_FILE, phone_settled.typed_json(typed, ask, now))


def _held_titles(items: Sequence[Mapping[str, Any]]) -> Callable[[str], str | None]:
    held_items = [dict(item) for item in items]

    def title_of(window: str) -> str | None:
        active = activity.active_item(activity.held(held_items, window, console_ledger.item_open))
        return str(active.get("title") or "") or None if active else None

    return title_of


def _ask_of(
    agent: Mapping[str, Any], harness: str, state_dir: Path, window: str, now: datetime
) -> Ask | None:
    """What the window asks, through its agent's profile: no reader there is a dialog, and so is an ask the
    phone cannot answer (AskReader.answerable: a long command only while the agent's hook waits at it), its
    own words kept."""
    if agent.get("status") != "waiting":
        return None
    module = agent_state.AGENTS.get(harness)
    reader = module.PROFILE.asks if module else None
    if reader is None:
        return _dialog(agent, window, now)
    ask = reader.read(agent, state_dir, window)
    if ask is None or ask.kind == "dialog":
        return ask
    decide, session = reader.decide, str(agent.get("sessionId") or "")

    def hook_waits() -> bool:
        return decide is not None and ask is not None and decide.waiting(state_dir, window, ask.key, session)

    if reader.answerable(ask, hook_waits):
        return ask
    return _at_the_mac(ask, reader.why_at_mac(ask) if reader.why_at_mac else AT_THE_MAC)


def _at_the_mac(ask: Ask, why: str = AT_THE_MAC) -> Ask:
    """<ask> as a dialog: what it asks, why only the Mac answers it (<why>, the agent's reader's words, in
    place of what answering does), and no way to answer it from the phone."""
    return replace(
        ask,
        kind="dialog",
        options=(),
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect=why or AT_THE_MAC,
        command="",
    )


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
        effect=AT_THE_MAC,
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


def exit_facts(entries: Sequence[Mapping[str, Any]]) -> tuple[ExitFacts, ...]:
    """The windows whose agent exited (`bosun sessions --json`'s `exit`)."""
    ended = [(entry, entry["exit"]) for entry in entries if isinstance(entry.get("exit"), Mapping)]
    return tuple(
        ExitFacts(str(entry.get("name") or ""), datetime.fromisoformat(str(gone["at"])), str(gone["text"]))
        for entry, gone in ended
    )


def harness_of(entry: Mapping[str, Any]) -> str:
    agent = entry.get("agent")
    return str((agent.get("harness") if isinstance(agent, Mapping) else None) or entry.get("harness") or "")


def watch_folders(entries: Sequence[Mapping[str, Any]], state_dir: Path) -> tuple[str, ...]:
    """The folders whose change means an ask may have: each in-use agent's reader's (AskReader.watch), and the
    state folder, where every ledger write replaces `ledger.json` (a proposal); once each and sorted, so that
    the same windows print the same report."""
    readers = (
        agent_state.AGENTS.get(harness_of(entry))
        for entry in entries
        if isinstance(entry.get("agent"), Mapping)
    )
    asks = {module.PROFILE.asks for module in readers if module and module.PROFILE.asks}
    folders = {str(folder) for reader in asks for folder in reader.watch(state_dir)}
    return tuple(sorted(folders | {str(state_dir)}))


def sessions(run: Run, bosun: str) -> list[Mapping[str, Any]]:
    """`bosun sessions --json`'s windows. WindowsUnread when they cannot be had (a failure, a timeout, no
    list): never none, since the report's no asks closed the phone's cards and the answer's said gone of an
    ask that still waited (task:2026-12-16/mdv5kr). The report fails then, and the relay keeps what it had."""
    try:
        found = json.loads(run([bosun, *SESSIONS]))
    except subprocess.TimeoutExpired as error:
        raise phone_answer.WindowsUnread(f"bosun sessions --json took over {error.timeout:.0f} s") from error
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise phone_answer.WindowsUnread(
            f"bosun sessions --json could not be read ({type(error).__name__})"
        ) from error
    if not isinstance(found, list):
        raise phone_answer.WindowsUnread("bosun sessions --json printed no list")
    return [entry for entry in found if isinstance(entry, Mapping)]


REPO_WINDOW_KINDS = frozenset({"session", "extra"})  # `bosun sessions --json`'s kinds of a repo window


def projects(entries: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    """What a compose may hint at: each repo window's folder name, sorted (the orchestrator resolves it)."""
    names = {Path(str(e.get("dir") or "")).name for e in entries if e.get("kind") in REPO_WINDOW_KINDS}
    return tuple(sorted(name for name in names if name))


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
    items = ledger_items(state_dir)
    update_available, wake_locked = slow_facts(
        state_dir, now, spawn or (lambda: start_refresh(bosun)), wake=wake_set(env)
    )
    since = session_created(env, run)
    proposals = phone_proposals.proposal_facts(items)
    decisions = phone_decisions.decision_facts(items)
    windows = window_facts(entries, state_dir, _held_titles(items), now)
    sending = phone_settled.sending(proposals, decisions) + window_sending(entries, windows)
    return PhoneFacts(
        deployment=env.get("BOSUN_DEPLOYMENT") or None,
        mac_name=env.get("BOSUN_MAC_NAME") or None,
        bosun_version=bosun_version(),
        running=since is not None,
        since=since,
        schedule=schedule(env),
        wake_locked=wake_locked,
        update_available=update_available,
        idle_seconds=idle_seconds(run),
        now=now,
        windows=windows,
        watch=watch_folders(entries, state_dir),
        window=env.get("BOSUN_ORCHESTRATOR") or "",
        proposals=proposals,
        decisions=decisions,
        composed=phone_compose.composed_facts(items, now),
        projects=projects(entries),
        settled=settled_facts(state_dir, items, sending, now),
        exits=exit_facts(entries),
        unlocks=unlock_facts(state_dir, items),
        notices=misplaced_approval.current(state_dir, misplaced_approval.waiting(items), now),
    )


# ---- bosun phone answer's ports ------------------------------------------------------------------------


class LivePorts:
    """lib/phone_answer.py's ports on this Mac: `bosun sessions --json`, the agents' readers, tmux, the
    events' paste list and `bosun send` (without BOSUN_VIA_RELAY: what bosun types is its own paste, never
    the phone's)."""

    def __init__(self, env: Mapping[str, str], run: Run | None = None) -> None:
        self.env = env
        self.run = run or self.bounded
        self.state_dir = Path(env["BOSUN_STATE_DIR"])
        self.bosun = str(ROOT / "bin" / "bosun")
        self.harness: dict[str, str] = {}
        self.calls: dict[str, tuple[str, str]] = {}  # ask id -> (the ask's key, the agent's session id)
        self.held: int | None = None
        self.deadline = time.monotonic() + phone_answer.TOTAL_SECONDS

    def command_seconds(self, argv: list[str]) -> float:
        """How long a read may take: COMMAND_SECONDS, never past the answer's whole budget (TOTAL_SECONDS);
        TimeoutExpired once nothing is left, which ends the answer (exit 3) before the relay's kill would."""
        left = min(seconds_for(argv), self.deadline - time.monotonic())
        if left <= 0:
            raise subprocess.TimeoutExpired(argv, 0)
        return left

    def bounded(self, argv: list[str]) -> str:
        """<argv>'s output, within what is left of the answer's budget."""
        return run_command(argv, self.command_seconds(argv))

    def lock(self, timeout: float) -> bool:
        self.held = run_locked.acquire(
            str(self.state_dir / ANSWER_LOCK), timeout
        )  # held until the process exits
        return self.held is not None

    def entries(self) -> list[Mapping[str, Any]]:
        found = [e for e in sessions(self.run, self.bosun) if isinstance(e.get("agent"), Mapping)]
        for entry in found:
            self.harness[str(entry.get("name") or "")] = str(
                entry["agent"].get("harness") or entry.get("harness") or ""
            )
        return found

    def asks(self) -> Mapping[str, tuple[str, Ask]]:
        found: dict[str, tuple[str, Ask]] = {}
        now = self.now()
        for entry in self.entries():
            agent, name = entry["agent"], str(entry.get("name") or "")
            ask = _ask_of(agent, self.harness[name], self.state_dir, name, now)
            if ask is not None:
                session = str(agent.get("sessionId") or "")
                rebuilt = ask_id(ask.key, int(agent.get("pid") or 0), session, whole=bool(ask.command))
                found[rebuilt] = (name, ask)
                self.calls[rebuilt] = (ask.key, session)
        return found

    def read_ask(self, window: str) -> tuple[str, Ask] | None:
        return next(((i, ask) for i, (name, ask) in self.asks().items() if name == window), None)

    def reader(self, window: str) -> AskReader | None:
        module = agent_state.AGENTS.get(self.harness.get(window, ""))
        return module.PROFILE.asks if module else None

    def bridge(self, window: str, wanted: str) -> tuple[Decider, str, str] | None:
        """The window's agent's Decider, and the ask's key and session, when it has one."""
        reader = self.reader(window)
        call = self.calls.get(wanted)
        return (reader.decide, *call) if reader and reader.decide and call else None

    def bridge_waiting(self, window: str, wanted: str) -> bool:
        found = self.bridge(window, wanted)
        return found is not None and found[0].waiting(self.state_dir, window, found[1], found[2])

    def bridge_hand(self, window: str, wanted: str, decision: Decision) -> None:
        found = self.bridge(window, wanted)
        if found is None:
            raise LookupError(f"no hook takes answers in {window!r}")
        found[0].hand(self.state_dir, window, found[1], found[2], decision)

    def bridge_taken(self, window: str, wanted: str) -> bool:
        found = self.bridge(window, wanted)
        return found is not None and found[0].taken(self.state_dir, window, found[1], found[2])

    def bridge_withdraw(self, window: str, wanted: str) -> bool:
        found = self.bridge(window, wanted)
        return found is None or found[0].withdraw(self.state_dir, window, found[1], found[2])

    def tmux(self, *args: str, text: str | None = None) -> str:
        socket = self.env.get("BOSUN_TMUX_SOCKET")
        argv = ["tmux", *(["-L", socket] if socket else []), *args]
        done = subprocess.run(  # tmux on bosun's own server, no shell
            argv,
            capture_output=True,
            text=True,
            input=text,
            stdin=None if text is not None else subprocess.DEVNULL,
            timeout=self.command_seconds(argv),
            check=True,
        )
        return done.stdout

    def target(self, window: str) -> str:
        """The window's id (@N): tmux falls back to the current window for a name it does not know."""
        session = self.env.get("BOSUN_SESSION_NAME") or "bosun"
        for line in self.tmux(
            "list-windows", "-t", f"={session}", "-F", "#{window_id}\t#{window_name}"
        ).splitlines():
            window_id, _, name = line.partition("\t")
            if name == window:
                return window_id
        raise LookupError(f"no window {window!r} in session {session!r}")

    def screen(self, window: str) -> str:
        try:
            return self.tmux("capture-pane", "-p", "-t", self.target(window))
        except (OSError, subprocess.SubprocessError, LookupError):
            return ""  # no screen shows no prompt: nothing is pressed

    def press(self, window: str, key: str) -> None:
        self.tmux("send-keys", "-t", self.target(window), key)

    def type_text(self, window: str, text: str) -> None:
        buffer = f"bosun-answer-{os.getpid()}"
        self.tmux("load-buffer", "-b", buffer, "-", text=text)
        self.tmux("paste-buffer", "-p", "-d", "-b", buffer, "-t", self.target(window))

    def takes_input(self, window: str) -> bool:
        entry = next((e for e in self.entries() if e.get("name") == window), None)
        if entry is None or entry["agent"].get("status") not in TAKES_INPUT:
            return False
        harness = self.harness.get(window) or None
        return not pane_input.asking(self.screen(window), harness if harness in agent_state.AGENTS else None)

    def note(self, window: str, text: str) -> None:
        events.note_pasted(self.state_dir, window, text)

    def send_seconds(self) -> float:
        """What is left for the send: at most SEND_SECONDS, and never past the answer's whole budget."""
        return min(float(SEND_SECONDS), self.deadline - time.monotonic())

    def paste(self, window: str, text: str) -> bool:
        seconds = self.send_seconds()
        if seconds < 1:
            return False
        env = {k: v for k, v in os.environ.items() if k != "BOSUN_VIA_RELAY"}
        env["BOSUN_SEND_WAIT_SECONDS"] = str(
            max(1, int(seconds) - SEND_SPARE)
        )  # send gives up first, saying why
        try:
            done = subprocess.run(  # bosun's own send, no shell
                [self.bosun, "send", "--no-item", window, "-"],
                input=text,
                capture_output=True,
                text=True,
                env=env,
                timeout=seconds,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    def now(self) -> datetime:
        return datetime.now(UTC)

    def answered(self, ask_id: str) -> None:
        record_typed(self.state_dir, ask_id, self.now())

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def send_from_phone(window: str, text: str) -> bool:
    """`bosun send --no-item <window> -` with the relay's mark (BOSUN_VIA_RELAY=1, which bosun-phone unset),
    so send notes the text as a phone message: mine, from the phone, never a quote and never bosun's paste.
    Whether send took it within SEND_SECONDS."""
    try:
        done = subprocess.run(  # bosun's own send, no shell
            [str(ROOT / "bin" / "bosun"), "send", "--no-item", window, "-"],
            input=text,
            capture_output=True,
            text=True,
            env={**os.environ, "BOSUN_VIA_RELAY": "1"},
            timeout=SEND_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _outcome(
    env: Mapping[str, str], args: argparse.Namespace, ports: phone_answer.Ports | None
) -> phone_answer.Outcome:
    text = sys.stdin.read().rstrip("\n") if args.text == "-" else None  # as `bosun send`'s $(cat) reads it
    if is_decision_id(args.id) or is_proposal_id(args.id):
        return _ledger_outcome(env, args, text)
    try:
        return phone_answer.answer(args.id, args.choice, text, ports or LivePorts(env))
    except Exception as error:  # noqa: BLE001 (broad on purpose, a backstop: answer catches its own, and
        # whatever still escapes must print JSON, never a traceback; nothing is known pressed)
        return phone_answer.Outcome(
            phone_answer.GONE, phone_answer.unexpected(error), reason=phone_answer.ERROR
        )


def _ledger_outcome(
    env: Mapping[str, str], args: argparse.Namespace, text: str | None
) -> phone_answer.Outcome:
    """An answer bosun records in the ledger itself (docs/design/phone-relay.md): a decision's option or my
    words, a proposal's Approve or Reject, or my words about a proposal (Other…, never an approval)."""
    state_dir = Path(env["BOSUN_STATE_DIR"])
    record = args.answer or args.id
    if is_decision_id(args.id):
        given = phone_decisions.Answer(args.id, args.choice, text, record)
        return phone_decisions.answer(state_dir, given, env, send_from_phone)
    if text is not None:
        return phone_notes.write(state_dir, phone_notes.Note(args.id, text, record), env, send_from_phone)
    return phone_proposals.answer(state_dir, args.id, args.choice, text, args.answer or "", env)


def answer_command(
    env: Mapping[str, str], args: argparse.Namespace, ports: phone_answer.Ports | None = None
) -> int:
    """`bosun phone answer`: the outcome as JSON with --json, else its error on stderr; its exit code."""
    outcome = _outcome(env, args, ports)
    if args.json:
        print(json.dumps(outcome.json(args.id)))
    elif outcome.error:
        print(f"bosun: {outcome.error}", file=sys.stderr)
    return outcome.exit


# ---- the commands ------------------------------------------------------------


def refresh_slow(env: Mapping[str, str], wake: str, now: datetime) -> None:
    """Refresh the parts that are due: the update look (through update_lookup, a problem being no update) and
    the wake answer the shell gave (`yes`: sudo runs the wake helper without a password, `no`: it does not,
    `skip`: not asked)."""
    state_dir = Path(env["BOSUN_STATE_DIR"])
    update_due, wake_due = due(read_slow(state_dir), now)
    # The wake first: it is the shell's answer, ready now, while the update look may wait on the network
    # (up to update_lookup.GIT_SECONDS), and the next report should not go without the wake for it.
    if wake_due and wake != "skip":
        write_slow(state_dir, wake=(wake == "no", now))
    if update_due:
        answer = update_lookup.answer(env.get("BOSUN_UPDATE_CHANNEL") or "releases", state_dir)
        write_slow(state_dir, update=(newer_version(answer), now))


def report_text(report: Mapping[str, Any]) -> str:
    """The report as printed: its keys sorted, so the same state prints the same text (the relay compares)."""
    return json.dumps(report, indent=2, sort_keys=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun phone", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report").add_argument("--json", action="store_true")
    answering = commands.add_parser("answer")
    answering.add_argument("id")
    chosen = answering.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--choice")
    chosen.add_argument("--text", choices=("-",))
    answering.add_argument("--json", action="store_true")
    answering.add_argument("--answer", default="")  # the phone's Answer record, kept with a proposal's
    commands.add_parser("waiting")
    commands.add_parser("due")
    commands.add_parser("refresh-slow").add_argument("--wake", choices=("yes", "no", "skip"), required=True)
    commands.add_parser("forget-wake")
    return parser


def compose_command(env: Mapping[str, str], argv: Sequence[str]) -> int:
    """`bosun phone compose` (the relay's): its own arguments, so that every exit prints one JSON object."""
    result = phone_compose.main(argv, sys.stdin.read(), env, send_from_phone)
    print(json.dumps(result.json()))
    return result.exit


def diagnostics_command(env: Mapping[str, str], argv: Sequence[str]) -> int:
    """`bosun phone diagnostics` (the relay's): one JSON object on every exit."""
    result = phone_diagnostics.main(argv, sys.stdin.read(), env, send_from_phone)
    print(json.dumps(result.json()))
    return result.exit


def report_command(env: Mapping[str, str], now: datetime) -> int:
    """`bosun phone report`: exit 1, and no report, when the windows could not be read, rather than a report
    with no windows (the relay keeps what it had)."""
    try:
        print(report_text(phone_report.report(facts(env, now))))
    except phone_answer.WindowsUnread as error:
        print(f"bosun phone report: {error}", file=sys.stderr)
        return 1
    return 0


# The relay's commands, which print one JSON object on every exit (their own arguments, never argparse's).
RELAY_COMMANDS = {"compose": compose_command, "diagnostics": diagnostics_command}


def main(argv: Sequence[str]) -> int:
    if argv and (relayed := RELAY_COMMANDS.get(argv[0])):
        return relayed(os.environ, argv[1:])
    args = build_parser().parse_args(list(argv))
    now = datetime.now(UTC)
    if args.command == "report":
        return report_command(os.environ, now)
    if args.command == "answer":
        return answer_command(os.environ, args)
    state_dir = Path(os.environ["BOSUN_STATE_DIR"])
    if args.command == "waiting":
        items = ledger_items(state_dir)
        print("\n".join(phone_waiting.lines(items, unlock_facts(state_dir, items))))
    elif args.command == "due":
        update_due, wake_due = due(read_slow(state_dir), now, wake=wake_set(os.environ))
        print(" ".join(name for name, is_due in (("update", update_due), ("wake", wake_due)) if is_due))
    elif args.command == "forget-wake":
        forget_wake(state_dir)
    else:
        refresh_slow(os.environ, args.wake, now)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
