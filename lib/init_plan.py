"""What `bosun init` recommends and what it would change: pure, over facts and answers.

lib/init_detect.py finds the facts (read-only), this module turns them into recommended answers and
answers into a plan, and lib/init.py prints the plan and carries it out. Design: docs/design/init.md.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
import statistics
import sys
import textwrap
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from typing import Any

import agent_state
import connectors
import phone_ids
import term_look
import update_check
from agent_files import Profile
from awake import DAY_LETTERS


ENV_FILE, SESSIONS_FILE, SETUP_FILE = "bosun.env", "sessions.yml", "setup.sh"
CONFIG_FILES = (ENV_FILE, SESSIONS_FILE, SETUP_FILE)
REQUIRED_TOOLS = ("tmux", "ruby", "python3", "jq")
CLAUDE_TOOL = "claude"  # Claude Code, which the orchestrator runs on, unless BOSUN_CLAUDE_BIN names another
RESERVED_WINDOWS = frozenset({"orchestrator", "checkin"})  # lib/common.sh's window_specs adds them

DEFAULT_DAYS, DEFAULT_START, DEFAULT_UNTIL = "MTWRF", "08:00", "20:00"
DEFAULT_MODEL, DEFAULT_REPOS_DIR = "opus", "~/Development"
# The model answer that names none: the agent's own default model and effort (what /model and /effort last
# saved), written as empty BOSUN_MODEL and BOSUN_EFFORT. What a new install is recommended; an install from
# before keeps the model it has.
AGENT_DEFAULT = ""
DEFAULT_EFFORT = "medium"  # BOSUN_EFFORT's default (lib/common.sh), written with a model that is named
MODEL_KEYS = ("BOSUN_ORCHESTRATOR_MODEL", "BOSUN_LEARN_MODEL", "BOSUN_EFFORT", "BOSUN_ORCHESTRATOR_EFFORT")
DEFAULT_CHANNEL = "releases"  # what bosun update follows: the dated releases (lib/update_check.py)
UPDATE_CHANNEL = "BOSUN_UPDATE_CHANNEL"
WAKE_KEY = "BOSUN_WAKE"  # whether the Mac's repeating wake is bosun's to set: the wake answer
CANCEL_WAKE = "sudo pmset repeat cancel"  # cancels every repeating event: asked only when bosun's is the one
CANCEL_TAKES_ALL = "it removes any other repeating event too"  # said where you are told to run it
DEFAULT_WAKE_DELAY_MINUTES = 1
MINUTES_PER_DAY = 24 * 60
HALF_HOUR = 30
WORKDAY_BEGINS = 4 * 60  # a prompt before 04:00 belongs to the day before
MIN_ACTIVE_DAYS = 5  # with less history a schedule would be a guess
ACTIVE_WEEKDAY_SHARE = 0.6  # a weekday counts if you worked on this share of them
READY_BEFORE = HALF_HOUR  # sessions are up this long before your usual first prompt
EARLIEST_START, LATEST_START = 5 * 60, 11 * 60
MIN_AWAKE = 4 * 60
LEARN_BEFORE_END = 90  # the learning run is this long before the window ends (18:30 for 20:00)
MAX_REPOS = 6  # each is a window, so a Claude that resumes and a context to keep small
MAX_UNUSED_REPOS = 3  # when there is no history to go by
MIN_PROMPTS = 20
LINE_WIDTH = 78  # within Terminal.app's 80 columns, its default, with room for the cursor
AUTO, BYPASS = "auto", "bypass"
PERMISSION_FLAGS = {
    AUTO: "--permission-mode auto --chrome",
    BYPASS: "--dangerously-skip-permissions --chrome",
}
BYPASS_FLAG = "--dangerously-skip-permissions"
AUTO_NOTE = (
    "Repo sessions run in Claude's auto mode (BOSUN_CLAUDE_FLAGS): a safety check reviews each action and "
    "blocks risky ones. If it blocks several in a row, the session waits at a prompt, and the watchdog "
    "tells you."
)
BYPASS_NOTE = (
    "Repo sessions run with --dangerously-skip-permissions (BOSUN_CLAUDE_FLAGS): no safety checks, and "
    "Claude's docs say it offers no protection against prompt injection."
)
BYPASS_ACCEPT_NOTE = (
    "Before the first start, accept that mode's warning once, or the sessions will stop at it: run "
    "claude --dangerously-skip-permissions, choose Yes, then /exit."
)


# ---- facts ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RepoUse:
    dir: str  # absolute
    prompts: int = 0  # in the history window; 0: found by looking in the usual folders
    owner: str = ""  # its GitHub owner, if origin is on GitHub


@dataclass(frozen=True)
class DayUse:
    day: str  # ISO date of the working day
    first: int  # minutes after that day's midnight; past 24:00 after midnight
    last: int


@dataclass(frozen=True)
class Facts:
    home: str
    today: str
    history_days: int = 30
    repos: tuple[RepoUse, ...] = ()
    days: tuple[DayUse, ...] = ()
    missing_tools: tuple[str, ...] = ()
    has_launchd: bool = True  # bosun runs on macOS
    gh_logged_in: bool = False
    claude_logged_in: bool = False
    claude_plan: str = ""
    # the model and effort the orchestrator's agent starts with when bosun names none (what /model and /effort
    # last saved; "" for one never saved), which the model question shows as its first, the agent's default
    agent_default: tuple[str, str] = ("", "")
    aws_sso_profiles: tuple[str, ...] = ()
    slack_plugin: bool = False
    bypass_accepted: bool = False
    ready_agents: tuple[str, ...] = ()  # installed and logged in
    asked_harness: str = ""  # BOSUN_HARNESS in the environment: curl ... | BOSUN_HARNESS=codex sh
    asked_channel: str = ""  # BOSUN_INIT_CHANNEL in the environment: get.sh sets it for BOSUN_BRANCH
    connectors: tuple[str, ...] = ()  # the MCP servers `claude mcp list` shows; none if it failed
    agent_prompts: Mapping[str, int] = field(default_factory=dict)  # per agent, over the history
    has_battery: bool = False
    repeating_wake: str = ""  # the repeating wake pmset has now
    repeating: tuple[
        str, ...
    ] = ()  # every repeating event pmset has now (`pmset repeat cancel` takes them all)
    # Why there is no signed menu bar app to install (app/publisher.json has no valid team_id): the app is
    # not offered then. Empty: there is one.
    app_unavailable: str = ""
    app_present: bool = False  # bosun.app is in ~/Applications
    files: Mapping[str, str] = field(default_factory=dict)  # the config files that exist, by name
    env: Mapping[str, str] = field(default_factory=dict)  # what bosun.env sets now
    sessions: tuple[Mapping[str, Any], ...] = ()  # what sessions.yml lists now
    sessions_unreadable: bool = False  # sessions.yml is there, but what it lists could not be read
    computer_name: str = (
        ""  # `scutil --get ComputerName`: what the Mac is called in Settings; empty if unknown
    )
    local_host_name: str = ""  # `scutil --get LocalHostName`: its name on the network; empty if unknown


# ---- answers -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Repo:
    name: str
    dir: str
    options: Mapping[str, Any] = field(default_factory=dict)  # sessions.yml's model, effort, autocompact


@dataclass(frozen=True)
class Answers:
    repos: tuple[Repo, ...] = ()
    days: str = DEFAULT_DAYS
    start: str = DEFAULT_START
    until: str = DEFAULT_UNTIL
    events: bool = True
    approvals: bool = True
    learning: bool = True
    knowledge: bool = True  # BOSUN_KNOWLEDGE_ENABLED: the ontology in the agents' hands
    slack_watch: bool = False
    model: str = DEFAULT_MODEL  # AGENT_DEFAULT (""): the agent's own default model and effort
    advisor: str = ""  # BOSUN_ADVISOR_MODEL: Claude Code's advisor, a model or off; empty: Claude Code's own
    harness: str = agent_state.DEFAULT_HARNESS
    update_channel: str = DEFAULT_CHANNEL  # BOSUN_UPDATE_CHANNEL: releases, or main (a branch)
    permissions: str = AUTO
    orchestrator_connectors: str = ""  # BOSUN_ORCHESTRATOR_CONNECTORS: none, `all`, or a list of names
    repo_mask: str = ""
    repos_dir: str = DEFAULT_REPOS_DIR
    aws_sso_profiles: tuple[str, ...] = ()
    wake: bool = True
    menu_app: bool = True  # BOSUN_MENU_APP: bosun.app in Applications, opened at login (bosun app)
    start_at_login: bool = True  # BOSUN_START_AT_LOGIN: bosun starts when you log in, during your hours
    trust: bool = True
    mac_name: str = ""  # BOSUN_MAC_NAME: this Mac's name on the phone; empty: unset
    deployment: str = ""  # BOSUN_DEPLOYMENT: this Mac's fixed id, set once on a new install; empty: unset


class AnswersError(Exception):
    """An answers file that is not what `bosun init --print-answers` prints."""


TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
WINDOW_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$")
ADVISOR_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # valid_advisor_model in lib/common.sh
ADVISOR_OFF = "off"
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAC_NAME_MAX = 40  # code points; the phone cuts nothing it was given, so neither side cuts an accepted name
BOOL_ANSWERS = (
    *(
        "events",
        "approvals",
        "learning",
        "knowledge",
        "slack_watch",
        "wake",
        "menu_app",
        "start_at_login",
        "trust",
    ),
)
TEXT_ANSWERS = (
    "days",
    "start",
    "until",
    "model",
    "advisor",
    "harness",
    "update_channel",
    "permissions",
    "orchestrator_connectors",
    "repo_mask",
    "repos_dir",
    "mac_name",
    "deployment",
)


def answers_to_json(answers: Answers) -> dict[str, Any]:
    data: dict[str, Any] = {f.name: getattr(answers, f.name) for f in fields(Answers)}
    data["repos"] = [{"name": r.name, "dir": r.dir, **r.options} for r in answers.repos]
    data["aws_sso_profiles"] = list(answers.aws_sso_profiles)
    return data


def repo_from_json(item: object, taken: set[str]) -> Repo:
    if not isinstance(item, dict) or not isinstance(item.get("dir"), str):
        raise AnswersError(f"repos: {item!r} needs at least a dir")
    fields_left = dict(item)
    directory, name = fields_left.pop("dir"), fields_left.pop("name", None)
    if name is not None and not isinstance(name, str):
        raise AnswersError(f"repos: the name of {directory} must be text")
    return Repo(name or window_name(directory, taken), directory, fields_left)


def answers_from_json(data: object, base: Answers) -> Answers:
    """<base> with what <data> sets, so a file only needs the answers it changes."""
    if not isinstance(data, dict):
        raise AnswersError("the answers must be a JSON object")
    unknown = sorted(set(data) - {f.name for f in fields(Answers)})
    if unknown:
        raise AnswersError(f"unknown answers: {', '.join(unknown)}")
    changes: dict[str, Any] = {}
    for key, value in data.items():
        changes[key] = checked_answer(key, value)
    return replace(base, **changes)


def checked_repos(value: object) -> tuple[Repo, ...]:
    if not isinstance(value, list):
        raise AnswersError("repos must be a list")
    taken: set[str] = set(RESERVED_WINDOWS)
    return tuple(repo_from_json(item, taken) for item in value)


def checked_profiles(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(profile, str) for profile in value):
        raise AnswersError("aws_sso_profiles must be a list of names")
    return tuple(value)


def checked_answer(key: str, value: object) -> object:
    if key == "repos":
        return checked_repos(value)
    if key == "aws_sso_profiles":
        return checked_profiles(value)
    if key in BOOL_ANSWERS and not isinstance(value, bool):
        raise AnswersError(f"{key} must be true or false")
    if key in TEXT_ANSWERS and not isinstance(value, str):
        raise AnswersError(f"{key} must be text")
    return value


def mac_name_problem(name: str) -> str | None:
    """Why <name> cannot be this Mac's name on the phone, or None: empty is unset, else at most 40 code
    points, no `|` (the phone's field separator), no control character, no white space at either end."""
    if len(name) > MAC_NAME_MAX:
        return f"must be at most {MAC_NAME_MAX} characters"
    if "|" in name or CONTROL.search(name):
        return "must not contain | or a control character"
    if name != name.strip():
        return "must not start or end with white space"
    return None


def deployment_from(local_host_name: str) -> str:
    """The fixed id of a Mac, from its LocalHostName: lower-cased and cut to `phone_ids.DEPLOYMENT_MAX` (a
    long host name keeps its own id rather than the shared `default`), and `default` if that is not a usable
    id (`phone_ids.valid_deployment`)."""
    cut = local_host_name.lower()[: phone_ids.DEPLOYMENT_MAX].strip()
    return cut if phone_ids.valid_deployment(cut) else phone_ids.DEPLOYMENT_FALLBACK


def required_tools(claude_bin: str = "") -> tuple[str, ...]:
    """What bosun needs on the PATH: Claude Code as <claude_bin> names it (BOSUN_CLAUDE_BIN), as preflight and
    `bosun doctor` check it."""
    return (*REQUIRED_TOOLS, claude_bin or CLAUDE_TOOL)


def schedule_problems(answers: Answers) -> list[str]:
    problems = []
    letters = answers.days
    if not letters or set(letters) - set(DAY_LETTERS) or len(set(letters)) != len(letters):
        problems.append(f"days: '{letters}' must use each of {DAY_LETTERS} at most once")
    times = (("start", answers.start), ("until", answers.until))
    problems += [f"{key}: '{value}' must be HH:MM, 24-hour" for key, value in times if not TIME.match(value)]
    if answers.start == answers.until:
        problems.append("until: the same as start would keep the Mac awake around the clock")
    return problems


def repo_problems(repos: Sequence[Repo]) -> list[str]:
    problems = []
    names = Counter(r.name for r in repos)
    for repo in repos:
        if not WINDOW_NAME.match(repo.name):
            problems.append(
                f"repos: '{repo.name}' must be letters, digits, - or _ (tmux targets a window by it)"
            )
        if repo.name in RESERVED_WINDOWS:
            problems.append(f"repos: '{repo.name}' is a window bosun adds itself")
        if names[repo.name] > 1:
            problems.append(f"repos: '{repo.name}' is listed more than once")
    return problems


def connector_problems(answers: Answers) -> list[str]:
    try:
        connectors.parse(answers.orchestrator_connectors)
    except connectors.ConnectorsError as error:
        return [f"orchestrator_connectors: {error}"]
    return []


def phone_problems(answers: Answers) -> list[str]:
    problems = []
    name_problem = mac_name_problem(answers.mac_name)
    if name_problem:
        problems.append(f"mac_name: '{answers.mac_name}' {name_problem}")
    if answers.deployment and not phone_ids.valid_deployment(answers.deployment):
        problems.append(f"deployment: '{answers.deployment}' is not a usable id")
    return problems


def advisor_problems(advisor: str) -> list[str]:
    """None for empty (Claude Code's own), off, or a model's alias or full name."""
    if advisor in ("", ADVISOR_OFF) or ADVISOR_NAME.match(advisor):
        return []
    return [f"advisor: '{advisor}' must be empty, {ADVISOR_OFF} or a model name"]


def validate(answers: Answers) -> list[str]:
    """Why these answers cannot be used, if they cannot."""
    problems = schedule_problems(answers) + repo_problems(answers.repos) + connector_problems(answers)
    if answers.slack_watch and not answers.events:
        problems.append("slack_watch: the Slack watcher needs events on")
    if answers.harness not in agent_state.AGENTS:
        known = " or ".join(sorted(agent_state.AGENTS))
        problems.append(f"harness: '{answers.harness}' must be {known}")
    if answers.update_channel not in update_check.CHANNELS:
        problems.append(
            f"update_channel: '{answers.update_channel}' must be {' or '.join(update_check.CHANNELS)}"
        )
    if answers.permissions not in PERMISSION_FLAGS:
        problems.append(f"permissions: '{answers.permissions}' must be {AUTO} or {BYPASS}")
    problems += model_problems(answers.model) + advisor_problems(answers.advisor)
    texts = [
        answers.repo_mask,
        answers.repos_dir,
        answers.orchestrator_connectors,
        *answers.aws_sso_profiles,
        *(r.dir for r in answers.repos),
    ]
    if any(CONTROL.search(text) for text in texts):
        problems.append("a repo, folder, connector or profile contains a control character")
    return problems + phone_problems(answers)


# ---- recommendations -----------------------------------------------------------------------------


def minutes(clock_time: str) -> int:
    hours, mins = clock_time.split(":")
    return int(hours) * 60 + int(mins)


def clock(total: int) -> str:
    total %= MINUTES_PER_DAY
    return f"{total // 60:02d}:{total % 60:02d}"


def working_days(times: Iterable[datetime]) -> tuple[DayUse, ...]:
    """Per working day, its first and last moment in <times> (local times). Work past midnight belongs
    to the day it started, so a late night does not look like the next day's early start."""
    moments: dict[date, list[int]] = {}
    for at in times:
        day = (at - timedelta(minutes=WORKDAY_BEGINS)).date()
        moment = at.hour * 60 + at.minute + (MINUTES_PER_DAY if at.date() != day else 0)
        moments.setdefault(day, []).append(moment)
    return tuple(DayUse(day.isoformat(), min(m), max(m)) for day, m in sorted(moments.items()))


def active_weekdays(days: Sequence[DayUse], today: date) -> str:
    """The weekdays (pmset's letters) you worked on most of since your first day in <days>."""
    dates = [date.fromisoformat(d.day) for d in days]
    possible = Counter((today - timedelta(days=n)).weekday() for n in range((today - min(dates)).days + 1))
    worked = Counter(d.weekday() for d in dates)
    return "".join(
        letter
        for number, letter in enumerate(DAY_LETTERS)
        if possible[number] and worked[number] >= ACTIVE_WEEKDAY_SHARE * possible[number]
    )


def recommended_hours(days: Sequence[DayUse]) -> tuple[str, str]:
    """Up half an hour before your usual first prompt, awake until after your usual last one."""
    first = int(statistics.median(d.first for d in days))
    last = int(statistics.median(d.last for d in days))
    ready = (first - READY_BEFORE) // HALF_HOUR * HALF_HOUR
    start = min(max(ready, EARLIEST_START), LATEST_START)
    end = -(-last // HALF_HOUR) * HALF_HOUR  # rounded up
    until = min(max(end, start + MIN_AWAKE), start + MINUTES_PER_DAY - HALF_HOUR)
    return clock(start), clock(until)


def recommended_schedule(facts: Facts) -> tuple[str, str, str]:
    """(days, start, until): on a first run what your history shows, if it shows enough; on a re-run
    what bosun.env says, and bosun's defaults for what it does not."""
    days, start, until = DEFAULT_DAYS, DEFAULT_START, DEFAULT_UNTIL
    if not facts.env and len(facts.days) >= MIN_ACTIVE_DAYS:
        days = active_weekdays(facts.days, date.fromisoformat(facts.today)) or DEFAULT_DAYS
        start, until = recommended_hours(facts.days)
    env = facts.env
    return (
        env.get("BOSUN_DAYS", days),
        env.get("BOSUN_START_TIME", start),
        env.get("BOSUN_AWAKE_UNTIL", until),
    )


def tilde(path: str, home: str) -> str:
    if path == home:
        return "~"
    if path.startswith(home.rstrip("/") + "/"):
        return "~" + path[len(home.rstrip("/")) :]
    return path


def window_name(directory: str, taken: set[str]) -> str:
    """A tmux window name for <directory> that is not in <taken>, which it joins."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", posixpath.basename(directory.rstrip("/"))).strip("-_") or "repo"
    name, suffix = base, 2
    while name in taken:
        name, suffix = f"{base}-{suffix}", suffix + 1
    taken.add(name)
    return name


def recommended_uses(repos: Sequence[RepoUse]) -> list[RepoUse]:
    ranked = sorted(repos, key=lambda r: -r.prompts)  # stable: ties stay newest first
    busy = [r for r in ranked if r.prompts >= MIN_PROMPTS]
    return busy[:MAX_REPOS] if busy else ranked[:MAX_UNUSED_REPOS]


def existing_repos(facts: Facts) -> tuple[Repo, ...]:
    repos = []
    for entry in facts.sessions:
        fields_left = dict(entry)
        name, directory = str(fields_left.pop("name", "")), str(fields_left.pop("dir", ""))
        repos.append(Repo(name, tilde(directory, facts.home), fields_left))
    return tuple(repos)


def ticked_uses(facts: Facts, repos: Sequence[Repo]) -> list[RepoUse]:
    """What was found of the repos that get a window."""
    folders = {repo.dir for repo in repos}
    return [use for use in facts.repos if tilde(use.dir, facts.home) in folders]


def in_scope(facts: Facts, ticked: Sequence[RepoUse]) -> list[RepoUse]:
    """The repos the mask and the orchestrator's folder follow: the ticked ones, or with none ticked the
    ones you use, so that unticking never widens the mask to every repo."""
    return list(ticked) or recommended_uses(facts.repos)


def recommended_repos(facts: Facts) -> tuple[Repo, ...]:
    """On a re-run what sessions.yml lists; on a first run the repo you use most, the one window worth
    a guess (the wizard lists the others, unticked)."""
    if SESSIONS_FILE in facts.files:
        return existing_repos(facts)
    taken: set[str] = set(RESERVED_WINDOWS)
    return tuple(
        Repo(window_name(use.dir, taken), tilde(use.dir, facts.home))
        for use in recommended_uses(facts.repos)[:1]
    )


def recommended_repos_dir(facts: Facts, uses: Sequence[RepoUse]) -> str:
    """The folder your repos share, for the orchestrator to run in (not your home folder)."""
    if facts.env:
        return facts.env.get("BOSUN_REPOS_DIR", DEFAULT_REPOS_DIR).replace("$HOME", "~", 1)
    parents = [posixpath.dirname(use.dir) for use in uses]
    if not parents:
        return DEFAULT_REPOS_DIR
    shared = posixpath.commonpath(parents)
    useful = shared not in ("/", facts.home) and shared.startswith(facts.home)
    return tilde(shared if useful else parents[0], facts.home)


def recommended_mask(facts: Facts, uses: Sequence[RepoUse]) -> str:
    if facts.env:
        return facts.env.get("BOSUN_REPO_MASK", "")
    return " ".join(sorted({use.owner for use in uses if use.owner}))


def recommended_harness(facts: Facts) -> str:
    """What you asked for, or else what your config says, or else the agent you use most, if it is ready
    to run."""
    chosen = facts.asked_harness or facts.env.get("BOSUN_HARNESS")
    if chosen:
        return chosen
    prompts = facts.agent_prompts.get
    default = agent_state.DEFAULT_HARNESS
    most_used = max(facts.ready_agents, key=lambda agent: prompts(agent, 0), default=default)
    return most_used if prompts(most_used, 0) > prompts(default, 0) else default


def recommended_channel(facts: Facts) -> str:
    """What your config says (a re-run never changes it: a window that inherited BOSUN_INIT_CHANNEL from the
    get.sh that started it must not flip a channel set by hand), or else what the environment asks for
    (get.sh with BOSUN_BRANCH: `main`, the branch's head, with no question); a config from before the key goes
    on following main, as bosun update writes it (migrations.CONFIG_ADDED), so that a re-run changes nothing
    unasked; else the releases."""
    chosen = facts.env.get(UPDATE_CHANNEL) or facts.asked_channel
    if chosen:
        return chosen
    return "main" if facts.env else DEFAULT_CHANNEL


def recommended_permissions(facts: Facts) -> str:
    return BYPASS if BYPASS_FLAG in facts.env.get("BOSUN_CLAUDE_FLAGS", "") else AUTO


def model_problems(model: str) -> list[str]:
    """None for a model name or the agent's default (empty)."""
    if model == AGENT_DEFAULT or MODEL_NAME.match(model):
        return []
    return [f"model: '{model}' is not a model name"]


def recommended_model(facts: Facts) -> str:
    """A new install: the agent's own default. One from before: the model it has (empty: the agent's default;
    no line: opus, BOSUN_MODEL's default)."""
    return facts.env.get("BOSUN_MODEL", DEFAULT_MODEL) if facts.env else AGENT_DEFAULT


ORCHESTRATOR_CONNECTORS = "BOSUN_ORCHESTRATOR_CONNECTORS"
OLDER_CONFIG_NOTE = (
    "bosun.env does not set BOSUN_ORCHESTRATOR_CONNECTORS, so until now the orchestrator had every "
    "connector: the recommendation keeps all, as bosun update does. Name the ones it needs instead, such as "
    "Slack and a tracker."
)


def from_before_connectors(facts: Facts) -> bool:
    """A re-run on a bosun.env from before BOSUN_ORCHESTRATOR_CONNECTORS (it does not set it): that
    orchestrator had every connector."""
    return bool(facts.env) and ORCHESTRATOR_CONNECTORS not in facts.env


def recommended_connectors(facts: Facts) -> str:
    """The orchestrator's connectors, never guessed from their names: none on a first run; on a re-run what
    bosun.env says, and `all` for a bosun.env from before the key, what bosun update writes for it
    (migrations.CONFIG_ADDED), so that a re-run takes nothing away unasked."""
    if from_before_connectors(facts):
        return connectors.EVERYTHING
    return facts.env.get(ORCHESTRATOR_CONNECTORS, "")


def recommended_mac_name(facts: Facts) -> str:
    """The Mac's ComputerName, cut to 40 code points, stripped, `|` as `-`; empty if that is still no name.
    On a re-run what bosun.env says."""
    if "BOSUN_MAC_NAME" in facts.env:
        return facts.env["BOSUN_MAC_NAME"]
    name = facts.computer_name[:MAC_NAME_MAX].strip().replace("|", "-")
    return "" if mac_name_problem(name) else name


def recommended_deployment(facts: Facts) -> str:
    """The id is fixed once, on a new install: a re-run keeps the one bosun.env has, and an install that has
    none stays without (`bosun phone relay on` sets it then)."""
    if facts.env:
        return facts.env.get("BOSUN_DEPLOYMENT", "")
    return deployment_from(facts.local_host_name)


def recommend(facts: Facts) -> Answers:
    """The recommended setup: a first run from what the Mac shows, a re-run from the config it has."""
    repos = recommended_repos(facts)
    uses = in_scope(facts, ticked_uses(facts, repos))
    days, start, until = recommended_schedule(facts)

    def on(key: str, recommended: bool) -> bool:
        """On a re-run a switch bosun.env leaves out is at bosun's default: off."""
        return facts.env.get(key, "1" if recommended and not facts.env else "0") == "1"

    events = on("BOSUN_EVENTS_ENABLED", True)
    return Answers(
        repos=repos,
        days=days,
        start=start,
        until=until,
        events=events,
        approvals=on("BOSUN_APPROVALS_ENABLED", True),
        learning=on("BOSUN_LEARN_ENABLED", True),
        knowledge=on("BOSUN_KNOWLEDGE_ENABLED", True),
        slack_watch=on("BOSUN_SLACK_WATCH_ENABLED", facts.slack_plugin and events),
        model=recommended_model(facts),
        advisor=facts.env.get("BOSUN_ADVISOR_MODEL", ""),
        harness=recommended_harness(facts),
        update_channel=recommended_channel(facts),
        permissions=recommended_permissions(facts),
        orchestrator_connectors=recommended_connectors(facts),
        repo_mask=recommended_mask(facts, uses),
        repos_dir=recommended_repos_dir(facts, uses),
        # With more than one profile, which one the mornings should log in to is your call.
        aws_sso_profiles=facts.aws_sso_profiles if len(facts.aws_sso_profiles) == 1 else (),
        wake=recommended_wake(facts),
        menu_app=not facts.app_unavailable and on("BOSUN_MENU_APP", True),
        start_at_login=on("BOSUN_START_AT_LOGIN", True),
        mac_name=recommended_mac_name(facts),
        deployment=recommended_deployment(facts),
    )


def recommended_wake(facts: Facts) -> bool:
    """Whether the Mac's repeating wake should be bosun's: on a re-run what bosun.env says (BOSUN_WAKE, whose
    default is yes); on a first run yes, unless pmset has a repeating event already, which it keeps only one
    of: never replace someone else's by default."""
    if facts.env:
        return facts.env.get(WAKE_KEY, "1") == "1"
    return not facts.repeating_wake


def offered(facts: Facts, answers: Answers) -> Answers:
    """<answers> without the menu bar app when there is no signed build to install, whoever asked for it."""
    return replace(answers, menu_app=False) if facts.app_unavailable and answers.menu_app else answers


UNATTENDED_NOTE = (
    "No repo windows or connectors were set up, since nobody chose them: run bosun init to add them."
)


def first_run(facts: Facts) -> bool:
    return ENV_FILE not in facts.files


def unattended(facts: Facts, recommended: Answers) -> Answers:
    """`--unattended` (get.sh's): on a first run the recommendation without what nobody chose, no repo
    windows (unless sessions.yml already lists some), no connectors and no menu bar app (it opens an app
    at login: someone should say yes), but with the start at login, which opens nothing and is what an
    unattended install is for; on a re-run the recommendation."""
    if not first_run(facts):
        return recommended
    repos = recommended.repos if SESSIONS_FILE in facts.files else ()
    uses = in_scope(facts, ticked_uses(facts, repos))
    return replace(
        recommended,
        repos=repos,
        orchestrator_connectors="",
        repo_mask=recommended_mask(facts, uses),
        repos_dir=recommended_repos_dir(facts, uses),
        menu_app=False,
    )


def unattended_note(facts: Facts, answers: Answers) -> str:
    """The last line of a first unattended run, from what it set up (<answers>, which have no
    connectors): no windows, or the ones sessions.yml listed already."""
    if not first_run(facts):
        return ""
    if not answers.repos:
        return UNATTENDED_NOTE
    windows = ", ".join(repo.name for repo in answers.repos)
    return (
        "No connectors were set up, since nobody chose them; the windows sessions.yml lists stay: "
        f"{windows}. Run bosun init to change them."
    )


# ---- the config files ----------------------------------------------------------------------------


def env_path(path: str) -> str:
    return "$HOME" + path[1:] if path == "~" or path.startswith("~/") else path


def env_value(value: str) -> str:
    """<value> as a double-quoted shell word; only a leading $HOME expands."""
    prefix = "$HOME" if value == "$HOME" or value.startswith("$HOME/") else ""
    rest = value[len(prefix) :]
    return '"' + prefix + re.sub(r'([\\"`$])', r"\\\1", rest) + '"'


def learn_at(answers: Answers) -> str:
    start, until = minutes(answers.start), minutes(answers.until)
    end = until if until > start else until + MINUTES_PER_DAY
    return clock(max(end - LEARN_BEFORE_END, start))


def phone_group(answers: Answers) -> tuple[str, list[tuple[str, str]]]:
    """The phone's settings: the name always, the fixed id only while there is one (unset stays unset)."""
    title = "The phone: this Mac's name there, and its fixed id (set once, on a new install)"
    deployment = [("BOSUN_DEPLOYMENT", answers.deployment)] if answers.deployment else []
    return title, [("BOSUN_MAC_NAME", answers.mac_name), *deployment]


def model_group(answers: Answers) -> tuple[str, list[tuple[str, str]]]:
    """The models and efforts: none named for the agent's default (empty), else the model and the default
    effort; learning's headless analysis never follows what /model saved, so it keeps its own default."""
    effort = DEFAULT_EFFORT if answers.model else AGENT_DEFAULT
    return (
        "Models: empty is the agent's own default (what /model and /effort last saved)",
        [
            ("BOSUN_MODEL", answers.model),
            ("BOSUN_ORCHESTRATOR_MODEL", answers.model),
            ("BOSUN_LEARN_MODEL", answers.model or DEFAULT_MODEL),
            ("BOSUN_EFFORT", effort),
            ("BOSUN_ORCHESTRATOR_EFFORT", effort),
            ("BOSUN_ADVISOR_MODEL", answers.advisor),
        ],
    )


def env_groups(answers: Answers) -> list[tuple[str, list[tuple[str, str]]]]:
    flag = {True: "1", False: "0"}
    return [
        (
            "Schedule, and whether the Mac's repeating wake (pmset) is bosun's to set",
            [
                ("BOSUN_DAYS", answers.days),
                ("BOSUN_START_TIME", answers.start),
                ("BOSUN_AWAKE_UNTIL", answers.until),
                (WAKE_KEY, flag[answers.wake]),
            ],
        ),
        model_group(answers),
        ("Which agent runs repo sessions", [("BOSUN_HARNESS", answers.harness)]),
        (
            "What bosun update follows: the dated releases, or the head of a branch (main)",
            [(UPDATE_CHANNEL, answers.update_channel)],
        ),
        (
            "How repo sessions handle permissions",
            [("BOSUN_CLAUDE_FLAGS", PERMISSION_FLAGS[answers.permissions])],
        ),
        (
            "The MCP servers and connectors the orchestrator may reach (repo windows: BOSUN_CONNECTORS)",
            [("BOSUN_ORCHESTRATOR_CONNECTORS", answers.orchestrator_connectors)],
        ),
        (
            "Where the repos are, and which are in scope",
            [("BOSUN_REPOS_DIR", env_path(answers.repos_dir)), ("BOSUN_REPO_MASK", answers.repo_mask)],
        ),
        (
            "The menu bar app (bosun app): in ~/Applications, with the console as a background job for it",
            [
                ("BOSUN_MENU_APP", flag[answers.menu_app]),
                ("BOSUN_CONSOLE_ALWAYS", flag[answers.menu_app]),
                ("BOSUN_START_AT_LOGIN", flag[answers.start_at_login]),
            ],
        ),
        phone_group(answers),
        (
            "Features",
            [
                ("BOSUN_EVENTS_ENABLED", flag[answers.events]),
                ("BOSUN_SLACK_WATCH_ENABLED", flag[answers.slack_watch]),
                ("BOSUN_APPROVALS_ENABLED", flag[answers.approvals]),
                ("BOSUN_LEARN_ENABLED", flag[answers.learning]),
                ("BOSUN_LEARN_AT", learn_at(answers)),
                ("BOSUN_KNOWLEDGE_ENABLED", flag[answers.knowledge]),
            ],
        ),
    ]


def answer_keys() -> frozenset[str]:
    """The settings the answers write into bosun.env (env_groups' keys)."""
    keys = {key for _, settings in env_groups(Answers()) for key, _ in settings}
    return frozenset(keys | {"BOSUN_DEPLOYMENT"})  # env_groups leaves it out while it is unset


ENV_HEADER = """\
# bosun configuration: only what differs from the defaults (every setting and what it means:
# examples/generic/bosun.env). Written by `bosun init`. Edit it freely: a re-run updates these
# settings and keeps anything you add. Run ./install.sh after changing the schedule.
"""


def render_env(answers: Answers) -> str:
    parts = [ENV_HEADER]
    for title, settings in env_groups(answers):
        lines = "".join(f"{key}={env_value(value)}\n" for key, value in settings)
        parts.append(f"\n# {title}\n{lines}")
    return "".join(parts)


ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?(BOSUN_[A-Z0-9_]+)=(.*)$")


def shell_value(raw: str) -> str | None:
    """The word <raw> assigns, with $HOME and the like left as written; None if it is not one word."""
    try:
        words = shlex.split(raw, comments=True)
    except ValueError:
        return None
    return words[0] if len(words) == 1 else "" if not words else None


def parse_env(text: str) -> dict[str, str]:
    """The settings an env file assigns; a later line wins, as in the shell."""
    found = {}
    for line in text.splitlines():
        match = ASSIGNMENT.match(line)
        value = shell_value(match.group(2)) if match else None
        if match and value is not None:
            found[match.group(1)] = value
    return found


def merged_line(line: str, match: re.Match[str] | None, wanted: Mapping[str, str]) -> str:
    """<line>, unless it assigns a setting in <wanted> something else."""
    if not match or match.group(1) not in wanted:
        return line
    key = match.group(1)
    return line if shell_value(match.group(2)) == wanted[key] else f"{key}={env_value(wanted[key])}"


def settings_to_keep(facts: Facts, answers: Answers) -> frozenset[str]:
    """Settings that follow from an answer that did not change. A re-run leaves them alone, so one you
    set apart from it stays yours; changing the answer moves them along."""
    env = facts.env
    kept: set[str] = set()
    if env.get("BOSUN_DEPLOYMENT"):
        kept.add(
            "BOSUN_DEPLOYMENT"
        )  # fixed once written, whatever the answers say (an --answers dump of another Mac)
    if recommended_permissions(facts) == answers.permissions:
        kept.add("BOSUN_CLAUDE_FLAGS")  # other flags you added to them stay
    if env.get("BOSUN_MODEL", DEFAULT_MODEL) == answers.model:
        kept |= set(MODEL_KEYS)  # the same model: an effort or another key's model you set stays
    schedule = (env.get("BOSUN_START_TIME", DEFAULT_START), env.get("BOSUN_AWAKE_UNTIL", DEFAULT_UNTIL))
    if schedule == (answers.start, answers.until):
        kept.add("BOSUN_LEARN_AT")
    if env.get("BOSUN_MENU_APP", "0") == ("1" if answers.menu_app else "0"):
        kept.add("BOSUN_CONSOLE_ALWAYS")  # the console job follows the app answer when that changes
    return frozenset(kept)


def merge_env(text: str, answers: Answers, keep: frozenset[str] = frozenset()) -> str:
    """<text> with the answers' settings changed, every other line as it was, and the ones it does
    not have yet added at the end. Settings in <keep> are left as they are, or left out."""
    wanted = {key: value for _, settings in env_groups(answers) for key, value in settings if key not in keep}
    return set_settings(text, wanted)


def menu_app_off(text: str, console: str = "0") -> str:
    """<text> with the menu bar app as no, for an install of the app that was refused: bosun.env must not say
    an app is there that is not. The console's job goes back to <console>, what it was before the run."""
    return set_settings(text, {"BOSUN_MENU_APP": "0", "BOSUN_CONSOLE_ALWAYS": console})


def set_settings(text: str, wanted: Mapping[str, str], by: str = "bosun init") -> str:
    """<text> with each of <wanted> assigned, every other line as it was, the missing ones added last under a
    comment that names the command <by> (`bosun settings` writes through this too)."""
    missing = dict(wanted)
    lines = []
    for line in text.splitlines():
        match = ASSIGNMENT.match(line)
        if match and match.group(1) in wanted:
            missing.pop(match.group(1), None)
        lines.append(merged_line(line, match, wanted))
    if missing:
        lines += ["", f"# Added by `{by}`", *(f"{k}={env_value(v)}" for k, v in missing.items())]
    return "\n".join(lines) + "\n"


PLAIN_SCALAR = re.compile(r"^(?:~/)?[A-Za-z][A-Za-z0-9_./-]*$")
YAML_WORDS = frozenset({"true", "false", "yes", "no", "on", "off", "null"})


def yaml_scalar(value: object) -> str:
    """<value> for sessions.yml. Quoted text is JSON, which is also valid YAML."""
    text = str(value)
    if isinstance(value, str) and PLAIN_SCALAR.match(text) and text.lower() not in YAML_WORDS:
        return text
    return json.dumps(value)


def agent_names() -> str:
    """The agents bosun knows, as "claude, codex or agy"."""
    names = list(agent_state.AGENTS)
    return f"{', '.join(names[:-1])} or {names[-1]}"


SESSIONS_HEADER = f"""\
# One tmux window per entry, written by `bosun init`. `name` is the window's name, and the name its
# session is resumed by; if there is no such session in `dir`, a new one is created.
# Optional per window: `harness` ({agent_names()}), `model`, `effort`, `connectors` (the MCP servers and
# connectors it may reach, as `claude mcp list` names them: a list, [] for none), `plugins` (which of your
# Claude Code plugins it loads: a list, [] for none) and, on Claude Code, `autocompact` (defaults:
# bosun.env; connectors: BOSUN_CONNECTORS, empty: none; plugins: BOSUN_PLUGINS, all).
"""


def render_sessions(answers: Answers) -> str:
    if not answers.repos:
        return SESSIONS_HEADER + "sessions: []\n"
    lines = ["sessions:"]
    for repo in answers.repos:
        lines += [f"  - name: {yaml_scalar(repo.name)}", f"    dir: {yaml_scalar(repo.dir)}"]
        lines += [f"    {key}: {yaml_scalar(value)}" for key, value in repo.options.items()]
    return SESSIONS_HEADER + "\n".join(lines) + "\n"


SETUP_HEADER = """\
# shellcheck shell=bash
# Setup steps run by `bosun morning` after the network is up (and by `bosun setup`). Written once by
# `bosun init`, which never changes it again. Helpers (see lib/setup-helpers.sh):
#   ensure_claude_login               Claude Code is logged in and its login works (one tiny request)
#   ensure_aws_sso <profile>          skip if credentials work, else `aws sso login`
#   run_step "<description>" cmd ...  run any command with the login timeout
#   run_sign_in "<description>" cmd   the same, for a command that may wait for you (a sign-in in the browser)
# A failed step is logged and reported, and the remaining steps still run. The morning starts the windows
# once these are done, or once a sign-in waits for you; the steps after it run with the windows up.

"""


def render_setup(answers: Answers) -> str:
    steps = ["ensure_claude_login", *(f"ensure_aws_sso {shlex.quote(p)}" for p in answers.aws_sso_profiles)]
    body = "".join(f"  {step}\n" for step in steps)
    return f"{SETUP_HEADER}setup_steps() {{\n{body}}}\n"


# ---- the plan ------------------------------------------------------------------------------------

CREATE, UPDATE, SAME, KEEP, REPLACE, REFUSE = "create", "update", "same", "keep", "replace", "refuse"
CHANGING = frozenset({CREATE, UPDATE, REPLACE})


@dataclass(frozen=True)
class FileChange:
    name: str
    action: str  # create, update (merged), same, keep, replace (--force, backed up), refuse
    text: str  # what it would contain
    detail: str


@dataclass(frozen=True)
class DirState:
    """What the folders in the answers look like now (lib/init.py checks; this module does no I/O)."""

    missing: tuple[str, ...] = ()
    untrusted: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    files: tuple[FileChange, ...]
    trust: tuple[str, ...]
    wake_command: str
    reasons: tuple[str, ...]
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    menu_app: bool = False  # install the app and turn on Open at Login, after install.sh
    app_verb: str = "install"  # `bosun app install`, or `update` where the app is already there
    console_before: str = "0"  # BOSUN_CONSOLE_ALWAYS as bosun.env had it, which a refused install restores
    cancel_wake: str = ""  # the sudo line that cancels bosun's own repeating wake, the answer being no
    cancel_event: str = ""  # that wake, as pmset prints it: install.sh --cancel-wake cancels only it


def env_change(facts: Facts, answers: Answers) -> FileChange:
    count = sum(len(settings) for _, settings in env_groups(answers))
    current = facts.files.get(ENV_FILE)
    if current is None:
        return FileChange(
            ENV_FILE, CREATE, render_env(answers), f"{count} settings; the rest keep their defaults"
        )
    merged = merge_env(current, answers, settings_to_keep(facts, answers))
    if merged == current:
        return FileChange(ENV_FILE, SAME, current, "already says this")
    return FileChange(ENV_FILE, UPDATE, merged, "these settings change; everything else in it stays")


def same_sessions(facts: Facts, answers: Answers) -> bool:
    return existing_repos(facts) == answers.repos


def sessions_change(facts: Facts, answers: Answers, force: bool) -> FileChange:
    text = render_sessions(answers)
    count = f"{len(answers.repos)} window{'s' if len(answers.repos) != 1 else ''}"
    if SESSIONS_FILE not in facts.files:
        return FileChange(SESSIONS_FILE, CREATE, text, count)
    if same_sessions(facts, answers):
        return FileChange(SESSIONS_FILE, SAME, facts.files[SESSIONS_FILE], "already lists these windows")
    if not existing_repos(facts) and not facts.sessions_unreadable:  # it listed no window: nothing to lose
        return FileChange(SESSIONS_FILE, REPLACE, text, f"{count}; it listed none, and is kept as a backup")
    if force:
        return FileChange(SESSIONS_FILE, REPLACE, text, f"{count}; the old file is kept as a backup")
    return FileChange(SESSIONS_FILE, REFUSE, text, "lists other windows; --force replaces it, with a backup")


def setup_change(facts: Facts, answers: Answers) -> FileChange:
    text = render_setup(answers)
    steps = "checks the Claude Code login each morning"
    if answers.aws_sso_profiles:
        steps += f" and logs in to AWS ({', '.join(answers.aws_sso_profiles)})"
    if SETUP_FILE not in facts.files:
        return FileChange(SETUP_FILE, CREATE, text, steps)
    return FileChange(SETUP_FILE, KEEP, facts.files[SETUP_FILE], "yours; bosun init leaves it alone")


def pmset_label(clock_time: str) -> str:
    """How `pmset -g sched` prints a time: 8:01AM, 12:01PM, and 0:01AM for the hour after midnight."""
    hours, mins = (int(part) for part in clock_time.split(":"))
    shown = hours - 12 if hours > 12 else hours  # noqa: PLR2004 (noon)
    return f"{shown}:{mins:02d}{'AM' if hours < 12 else 'PM'}"  # noqa: PLR2004 (noon)


# How `pmset -g sched` names a set of days, from print_days_to_buf in pmset/pmset.m of Apple's
# PowerManagement (github.com/apple-oss-distributions/PowerManagement): the whole week, the five weekdays,
# the weekend and each single day have a name; any other set is printed as "Some days", which says not which.
PMSET_DAY_NAMES = {
    DAY_LETTERS: "every day",
    "MTWRF": "weekdays only",
    "SU": "weekends only",
    **dict(
        zip(
            DAY_LETTERS,
            ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
            strict=True,
        )
    ),
}
PMSET_SOME_DAYS = "Some days"
PMSET_WAKE_TYPE = "wakepoweron"  # how pmset prints the type `pmset repeat wakeorpoweron` sets


def pmset_days(days: str) -> str:
    """How `pmset -g sched` prints the days <days> (pmset's letters, in any order) of a repeating event."""
    letters = "".join(letter for letter in DAY_LETTERS if letter in days.upper())
    return PMSET_DAY_NAMES.get(letters, PMSET_SOME_DAYS)


def same_days(one: str, other: str) -> bool:
    """Whether two sets of pmset's day letters name the same days, in whatever order."""
    return set(one.upper()) == set(other.upper())


def is_our_wake(event: str, days: str, wake_at: str, last_days: str) -> bool:
    """Whether <event>, a repeating event as `pmset -g sched` prints it ("wakepoweron at 8:01AM weekdays
    only", printed by print_repeating_report in pmset.m as "<type> at <time> <days>"), is exactly the wake
    bosun sets for <days> at <wake_at> (HH:MM); nothing not in this form is. pmset prints most sets of days
    only as "Some days", which cannot say which days: such a wake at bosun's minute is bosun's while <days>
    are the days bosun last set (<last_days>, bosun.env's BOSUN_DAYS), and is set again once they change."""
    printed = pmset_days(days)
    if event.split() != [PMSET_WAKE_TYPE, "at", pmset_label(wake_at), *printed.split()]:
        return False
    return printed != PMSET_SOME_DAYS or same_days(days, last_days)


def wake_command(facts: Facts, answers: Answers) -> str:
    """The sudo line for the wake, or nothing if it is not wanted or the Mac's repeating wake is already
    exactly the one it would set."""
    if not answers.wake:
        return ""
    delay = int(facts.env.get("BOSUN_WAKE_DELAY_MINUTES", DEFAULT_WAKE_DELAY_MINUTES))
    wake_at = clock(minutes(answers.start) + delay)
    current = is_our_wake(facts.repeating_wake, answers.days, wake_at, facts.env.get("BOSUN_DAYS", ""))
    return "" if current else f"sudo pmset repeat wakeorpoweron {answers.days} {wake_at}:00"


def wake_to_cancel(facts: Facts, answers: Answers) -> str:
    """The repeating event, as pmset prints it, that a no cancels: on a re-run, the wake that the schedule
    bosun.env has when init starts sets (not the answers', which may move it), alone among the repeating
    events (pmset cancels them all, as `bosun uninstall` asks for it only then); else nothing. install.sh
    --cancel-wake cancels only while pmset's events are exactly this one."""
    if answers.wake or not facts.env or len(facts.repeating) != 1:
        return ""
    days = facts.env.get("BOSUN_DAYS", DEFAULT_DAYS)
    try:
        delay = int(facts.env.get("BOSUN_WAKE_DELAY_MINUTES", DEFAULT_WAKE_DELAY_MINUTES))
        wake_at = clock(minutes(facts.env.get("BOSUN_START_TIME", DEFAULT_START)) + delay)
    except ValueError:  # a schedule that does not parse sets no wake of bosun's
        return ""
    return facts.repeating[0] if is_our_wake(facts.repeating[0], days, wake_at, days) else ""


def cancel_wake_command(facts: Facts, answers: Answers) -> str:
    """The sudo line that cancels bosun's own repeating wake (wake_to_cancel), or nothing."""
    return CANCEL_WAKE if wake_to_cancel(facts, answers) else ""


def windows_reason(facts: Facts, answers: Answers) -> list[str]:
    if not answers.repos or SESSIONS_FILE in facts.files:
        return []
    others = "The others are yours to add: `bosun init` lists them."
    if any(use.prompts for use in facts.repos):
        days = facts.history_days
        return [f"Windows: the repo you used your agents in most over the last {days} days. {others}"]
    return [f"Windows: the newest git repo found in your usual folders. {others}"]


def usual_hours(facts: Facts) -> str:
    """What your history says about your hours, if a schedule came from it."""
    if len(facts.days) < MIN_ACTIVE_DAYS or facts.env:
        return ""
    first = clock(int(statistics.median(d.first for d in facts.days)))
    last = clock(int(statistics.median(d.last for d in facts.days)))
    return (
        f"your usual first prompt is {first} and your last {last}, over {len(facts.days)} active days. "
        "Sessions are ready half an hour before you start."
    )


def reasons(facts: Facts, answers: Answers) -> tuple[str, ...]:
    hours = usual_hours(facts)
    found = windows_reason(facts, answers) + ([f"Schedule: {hours}"] if hours else [])
    if facts.env:
        found.append("Everything else: what your config says now.")
    return tuple(found)


def login_notes(facts: Facts) -> list[str]:
    notes = []
    if not facts.claude_logged_in:
        notes.append("Claude Code is not logged in: run `claude auth login`.")
    if not facts.gh_logged_in:
        notes.append("The GitHub CLI is not logged in, which the orchestrator needs: run `gh auth login`.")
    return notes


# What `bosun doctor` checks of a laptop (its power and lid lines): on power, and the lid open or a display.
LAPTOP_WAKE_NOTE = (
    "On a laptop, a scheduled wake needs the charger connected, "
    "and the lid open or an external display connected."
)


def wake_notes(facts: Facts, answers: Answers) -> list[str]:
    if answers.wake:
        return [LAPTOP_WAKE_NOTE] * facts.has_battery
    if cancel_wake_command(facts, answers):
        return [f"bosun's repeating wake ({facts.repeating_wake}) is cancelled, since the answer is no."]
    if facts.repeating_wake:
        kept = (
            f"pmset already has a repeating event ({facts.repeating_wake}) and keeps only one, so it stays. "
            "Answer wake: true to replace it."
        )
        return [kept]
    return []


def setup_notes(facts: Facts, answers: Answers) -> list[str]:
    current = facts.files.get(SETUP_FILE)
    if current is None:
        return []
    lacking = [profile for profile in answers.aws_sso_profiles if profile not in current]
    return [
        f"setup.sh is yours, so add this to it yourself: ensure_aws_sso {shlex.quote(p)}" for p in lacking
    ]


def feature_notes(facts: Facts, answers: Answers) -> list[str]:
    found = setup_notes(facts, answers)
    if answers.events and not answers.slack_watch and not facts.slack_plugin:
        found.append("The Slack watcher stays off: the Slack plugin for Claude Code is not installed.")
    if len(facts.aws_sso_profiles) > 1 and not answers.aws_sso_profiles:
        found.append(
            f"{len(facts.aws_sso_profiles)} AWS SSO profiles found: name the ones to log in to each "
            "morning in aws_sso_profiles (or with ensure_aws_sso in setup.sh)."
        )
    return found


def other_agent(answers: Answers) -> Profile | None:
    """The chosen agent's profile when it is not the orchestrator's (whose permissions init asks about)."""
    if answers.harness in agent_state.AGENTS and answers.harness != agent_state.ORCHESTRATOR_HARNESS:
        return agent_state.AGENTS[answers.harness].PROFILE
    return None


def permission_notes(facts: Facts, answers: Answers) -> list[str]:
    """Permissions as asked are Claude Code's. Another agent has its own flags and its own note."""
    other = other_agent(answers)
    if other:
        return [other.setup_note]
    if answers.permissions == BYPASS:
        return [BYPASS_NOTE] + ([] if facts.bypass_accepted else [BYPASS_ACCEPT_NOTE])
    return [AUTO_NOTE] if ENV_FILE not in facts.files else []


def connector_notes(facts: Facts, answers: Answers) -> list[str]:
    """Why a re-run on a bosun.env from before the orchestrator's connectors keeps `all`, while it does."""
    keeps_all = answers.orchestrator_connectors.strip() == connectors.EVERYTHING
    return [OLDER_CONFIG_NOTE] if from_before_connectors(facts) and keeps_all else []


def app_notes(facts: Facts, answers: Answers) -> list[str]:
    """Why the menu bar app is not offered, or, answered no where it is installed, that it stays."""
    if facts.app_unavailable:
        return [f"No menu bar app yet: there is no signed build to install ({facts.app_unavailable})."]
    if facts.app_present and not answers.menu_app:
        return ["bosun.app stays in ~/Applications; `bosun app remove` takes it away."]
    return []


def notes(facts: Facts, answers: Answers) -> tuple[str, ...]:
    return tuple(
        login_notes(facts)
        + feature_notes(facts, answers)
        + connector_notes(facts, answers)
        + wake_notes(facts, answers)
        + app_notes(facts, answers)
        + permission_notes(facts, answers)
    )


def blockers(facts: Facts, state: DirState, files: Sequence[FileChange]) -> tuple[str, ...]:
    found = [] if facts.has_launchd else ["bosun runs on macOS: it schedules with launchd and pmset."]
    if facts.missing_tools:
        found.append(
            f"Missing: {', '.join(facts.missing_tools)}. `brew install tmux jq python` covers most; Claude "
            "Code is at https://claude.com/claude-code."
        )
    found += [f"No such folder: {directory}" for directory in state.missing]
    found += [f"{change.name} {change.detail}" for change in files if change.action == REFUSE]
    return tuple(found)


def build_plan(facts: Facts, answers: Answers, state: DirState, force: bool = False) -> Plan:
    files = (
        env_change(facts, answers),
        sessions_change(facts, answers, force),
        setup_change(facts, answers),
    )
    return Plan(
        files=files,
        trust=state.untrusted if answers.trust else (),
        wake_command=wake_command(facts, answers),
        reasons=reasons(facts, answers),
        notes=notes(facts, answers),
        blockers=blockers(facts, state, files),
        menu_app=answers.menu_app,
        app_verb="update" if facts.app_present else "install",
        console_before=facts.env.get("BOSUN_CONSOLE_ALWAYS", "0"),
        cancel_wake=cancel_wake_command(facts, answers),
        cancel_event=wake_to_cancel(facts, answers),
    )


# ---- printing the plan ---------------------------------------------------------------------------

DAY_NAMES = dict(zip(DAY_LETTERS, ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), strict=True))


def describe_days(days: str) -> str:
    """'MTWRF' as 'Mon-Fri', 'MWF' as 'Mon, Wed, Fri', in the week's order."""
    numbers = sorted(DAY_LETTERS.index(letter) for letter in days if letter in DAY_LETTERS)
    names = [DAY_NAMES[DAY_LETTERS[number]] for number in numbers]
    consecutive = len(numbers) > 2 and numbers == list(range(numbers[0], numbers[-1] + 1))  # noqa: PLR2004
    return f"{names[0]}-{names[-1]}" if consecutive else ", ".join(names)


def describe_features(answers: Answers) -> str:
    switches = (
        ("events", answers.events),
        ("approvals", answers.approvals),
        ("learning", answers.learning),
        ("ontology", answers.knowledge),
        ("Slack watcher", answers.slack_watch),
    )
    on = [name for name, value in switches if value]
    off = [name for name, value in switches if not value]
    return "; ".join(
        part for part in (f"{', '.join(on)} on" if on else "", f"{', '.join(off)} off" if off else "") if part
    )


PLAN_INDENT = "    "  # under the plan's heading, as the installer's lines are (lib/term_look.py)
KEY_WIDTH = 10
UNDER_VALUE = " " * (len(PLAN_INDENT) + KEY_WIDTH + 1)  # a summary line's next lines, under its value


def row(key: str, value: str) -> list[str]:
    """A line of the plan's summary: its name dimmed, in a column, and the value under its own column
    when it takes more than one line."""
    first, *rest = wrap(value, UNDER_VALUE)
    return [f"{PLAN_INDENT}{term_look.paint(term_look.DIM, f'{key:<{KEY_WIDTH}}')} {first.lstrip()}", *rest]


def summary_lines(answers: Answers) -> list[str]:
    windows = ", ".join(r.name for r in answers.repos) or "none yet (add them to sessions.yml)"
    return [
        *row("Windows", f"{windows} (plus the orchestrator and its check-in loop)"),
        *row("Connectors", f"{answers.orchestrator_connectors or 'none'}, for the orchestrator"),
        *row("Schedule", f"{describe_days(answers.days)}, {answers.start} to {answers.until}"),
        *row("Features", describe_features(answers)),
        *model_lines(answers),
        *row("Advisor", describe_advisor(answers.advisor)),
    ]


def steps_said(steps: Sequence[tuple[str, str]]) -> list[str]:
    """The commands the plan runs, each with what it does: beside it, or, when one of them
    would not fit a line so, each under its command. A command itself is never broken: it is to be copied."""
    beside = [f"{PLAN_INDENT}{command}   {what}" for command, what in steps]
    if all(len(line) <= LINE_WIDTH for line in beside):
        return beside
    return [
        line for command, what in steps for line in [f"{PLAN_INDENT}{command}", *wrap(what, PLAN_INDENT * 2)]
    ]


def step_lines(plan: Plan, home: str) -> list[str]:
    trust = (
        [f"{PLAN_INDENT}bosun trust --any {' '.join(tilde(d, home) for d in plan.trust)}"]
        if plan.trust
        else []
    )
    cancel = f" --cancel-wake {shlex.quote(plan.cancel_event)}" if plan.cancel_wake else ""
    flag = " --with-wake" if plan.wake_command else cancel
    steps = [(f"./install.sh{flag}", "links `bosun`, loads its launchd jobs, runs `bosun doctor`")]
    if plan.wake_command:
        steps.append((plan.wake_command, "wakes the Mac on schedule; pmset needs admin rights"))
    if plan.cancel_wake:
        steps.append(
            (plan.cancel_wake, "cancels bosun's repeating wake, said no to; pmset needs admin rights")
        )
    if plan.menu_app:
        adds = {
            "install": "adds bosun.app to ~/Applications",
            "update": "brings the bosun.app that is there to the version this bosun wants",
        }
        steps.append((f"bosun app {plan.app_verb}", adds[plan.app_verb]))
        steps.append(("bosun app login on", "opens it when you log in (as it is, if it already does)"))
    return [*trust, *steps_said(steps)]


def wrap(text: str, indent: str = "", first: str | None = None, width: int = LINE_WIDTH) -> list[str]:
    """<text> in lines of at most <width> columns, <indent> included (<first> on the first line, if given),
    broken between words. A paragraph never ends on a word alone ("...and their subagents" / "too."): it
    is broken a little earlier instead, in as many lines."""
    lead = indent if first is None else first

    def lines_at(columns: int) -> list[str]:
        return textwrap.wrap(
            text,
            columns,
            initial_indent=lead,
            subsequent_indent=indent,
            break_long_words=False,  # a path or a command stays whole, past the width if it must
            break_on_hyphens=False,  # and so does a flag: --with-wake
        )

    lines = lines_at(width)
    if len(lines) <= 1 or len(lines[-1].split()) > 1:
        return lines
    for columns in range(width - 1, width // 2, -1):
        narrower = lines_at(columns)
        if len(narrower) > len(lines):
            break
        if len(narrower[-1].split()) > 1:
            return narrower
    return lines


def section(title: str, lines: Sequence[str]) -> list[str]:
    return ["", f"{PLAN_INDENT}{term_look.paint(term_look.BOLD, title)}", *lines] if lines else []


def bullets(items: Sequence[str]) -> list[str]:
    return [line for item in items for line in wrap(item, f"{PLAN_INDENT}  ", first=f"{PLAN_INDENT}- ")]


def describe_advisor(advisor: str) -> str:
    if advisor == ADVISOR_OFF:
        return "off in bosun's Claude windows"
    if advisor:
        return f"{advisor}, for bosun's Claude windows"
    return "Claude Code's own choice (/advisor)"


def effort_policy_lines(config_dir: str) -> list[str]:
    """The effort policy (orchestrator/effort.md): how the sessions pick each subagent's effort, and the
    file of mine that replaces it."""
    return [
        *row("Effort", "per subagent, by bosun's policy (orchestrator/effort.md);"),
        *wrap(f"to change how, put your own in {config_dir}/effort.md", UNDER_VALUE),
    ]


def model_lines(answers: Answers) -> list[str]:
    other = other_agent(answers)
    model = answers.model or "your agent's own default (as /model and /effort set it)"
    if other:
        return [*row("Model", f"{model} for the orchestrator"), *row("Sessions", other.setup_sessions)]
    how = "auto mode" if answers.permissions == AUTO else "bypass mode, no permission checks"
    return [*row("Model", model), *row("Sessions", how)]


def file_lines(change: FileChange) -> list[str]:
    """A config file the plan writes: what happens to it, its name, and why, under its own column."""
    lead = f"{PLAN_INDENT}{change.action:<8} {change.name:<13} "
    return wrap(change.detail, " " * len(lead), first=lead)


def render_plan(plan: Plan, answers: Answers, facts: Facts, config_dir: str) -> str:
    files = [line for change in plan.files for line in file_lines(change)]
    lines = [
        term_look.heading("The plan", "nothing has changed yet"),
        *summary_lines(answers),
        *effort_policy_lines(tilde(config_dir, facts.home)),
        *section("Why", bullets(plan.reasons)),
        *section(f"Files in {tilde(config_dir, facts.home)}", files),
        *section("Then", step_lines(plan, facts.home)),
        *section("Worth knowing", bullets(plan.notes)),
        *section("Blocked", bullets(plan.blockers)),
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str]) -> int:
    """`init_plan.py pmset-label HH:MM`: the label `bosun doctor` looks for in `pmset -g sched`."""
    if len(argv) != 2 or argv[0] != "pmset-label":  # noqa: PLR2004 (command and time)
        print("usage: init_plan.py pmset-label HH:MM", file=sys.stderr)
        return 2
    try:
        print(pmset_label(argv[1]))
    except ValueError:
        print(f"init_plan.py: not a time: {argv[1]}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
