"""`bosun config`'s changes to bosun's own config files, pure: what each one makes of a file's text, what it
refuses, and the diff it shows. The files are policy.md and tasks/<name>.md (a rule: a learn: block by its
marker, or text found exactly once), sessions.yml (a window's entry, through lib/sessions_file.py, which
proves nothing else changed) and bosun.env (a known key, through init_plan.set_settings, which quotes the
value so that the shell only reads it). The command, its checks of my words and its writes are
lib/config_edit.py. Design: docs/design/config.md.

What an agent's session may change is narrower than what I may change from a terminal: a key or a field that
widens what the orchestrator may do (its approvals, its permissions and flags, the servers a window reaches,
the programs bosun runs, where bosun keeps its files) is refused there (TERMINAL_ONLY), and the schedule and
the Mac's wake are `bosun settings set`'s, which reloads the jobs and sets the wake."""

from __future__ import annotations

import difflib
import fnmatch
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import init_plan
import sessions_file


class ConfigRefused(Exception):
    """The change is refused, nothing written; the text says why, in one line."""


@dataclass(frozen=True)
class Edit:
    """A file's text before and after a change, and what the change was, in one line."""

    name: (
        str  # the file, as named in the config folder (policy.md, tasks/_common.md, sessions.yml, bosun.env)
    )
    before: str
    after: str
    summary: str

    @property
    def changes(self) -> bool:
        return self.before != self.after


def diff(edit: Edit) -> str:
    """The change as a unified diff of the file, a/ and b/ its name; empty when it changes nothing."""
    return "".join(
        difflib.unified_diff(
            edit.before.splitlines(keepends=True),
            edit.after.splitlines(keepends=True),
            f"a/{edit.name}",
            f"b/{edit.name}",
        )
    )


# ---- a rule in policy.md or a task file
# ---------------------------------------------------------------------

RULE_FILES = re.compile(r"^(?:policy\.md|tasks/[A-Za-z0-9_][A-Za-z0-9_.-]*\.md)$")
LEARN_ID = re.compile(r"^learn:\d{4}-\d{2}-\d{2}/[a-z0-9]+$")
MARKER = re.compile(r"^<!-- (\S+) \(bosun learn\) -->$")


def rule_file(name: str) -> str:
    """<name> when it is a file `bosun config policy` may change: policy.md or a task file in tasks/."""
    if not RULE_FILES.match(name) or ".." in name:
        raise ConfigRefused(f"--file takes policy.md or tasks/<name>.md, not {name!r}")
    return name


def learn_block(lines: Sequence[str], learn_id: str) -> tuple[int, int]:
    """Where the rule bosun learn appended under <learn_id>'s marker is: (its first line, after its last), the
    marker included, up to the next marker or the end, the blank lines before it left out."""
    starts = [
        i for i, line in enumerate(lines) if (m := MARKER.match(line.rstrip("\n"))) and m[1] == learn_id
    ]
    if not starts:
        raise ConfigRefused(f"it has no rule under the marker of {learn_id}")
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines)) if MARKER.match(lines[i].rstrip("\n"))), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start, end


def found_once(text: str, old: str) -> int:
    """Where <old> stands in <text>, refused unless exactly once (whole text, as typed)."""
    if not old.strip():
        raise ConfigRefused("--old needs the exact text to change, as the file has it")
    count = text.count(old)
    if count != 1:
        raise ConfigRefused(
            f"the text given with --old is in it {count} times; give text that is there exactly once"
        )
    return text.index(old)


def policy_replace(name: str, text: str, new: str, learn_id: str = "", old: str = "") -> Edit:
    """<text> with a rule reworded: the text under <learn_id>'s marker (the marker kept), or <old> found
    once."""
    if not new.strip():
        raise ConfigRefused("--text needs the new text of the rule (to take it out: policy remove)")
    if learn_id:
        lines = text.splitlines(keepends=True)
        start, end = learn_block(lines, learn_id)
        body = new.strip("\n") + "\n"
        after = "".join([*lines[: start + 1], body, *lines[end:]])
        return Edit(name, text, after, f"{name}: the rule of {learn_id} reworded")
    at = found_once(text, old)
    after = text[:at] + new + text[at + len(old) :]
    return Edit(name, text, after, f"{name}: a passage reworded")


def policy_remove(name: str, text: str, learn_id: str = "", old: str = "") -> Edit:
    """<text> without a rule: <learn_id>'s marker and its text, or <old> found once."""
    if learn_id:
        lines = text.splitlines(keepends=True)
        start, end = learn_block(lines, learn_id)
        while start > 0 and not lines[start - 1].strip():
            start -= 1  # the blank lines before it go with it
        after = "".join([*lines[:start], *lines[end:]])
        if text.endswith("\n") and after and not after.endswith("\n"):
            after += "\n"
        return Edit(name, text, after, f"{name}: the rule of {learn_id} taken out")
    at = found_once(text, old)
    return Edit(name, text, text[:at] + text[at + len(old) :], f"{name}: a passage taken out")


def policy_add(name: str, text: str, new: str) -> Edit:
    """<text> with <new> appended as a rule of its own, after a blank line."""
    if not new.strip():
        raise ConfigRefused("--text needs the text of the rule to add")
    head = text.rstrip("\n")
    after = (head + "\n\n" if head else "") + new.strip("\n") + "\n"
    return Edit(name, text, after, f"{name}: a rule added")


# ---- bosun.env
# -----------------------------------------------------------------------------------------------

ENV_FILE = "bosun.env"
KEY = re.compile(r"^BOSUN_[A-Z0-9_]+$")
# What an agent's session may never set (a terminal may): what widens what the orchestrator or a window may do
# (approvals, standing classes, permissions, flags, connectors, plugins, the phone's answers), the programs
# and files bosun runs or reads (its binaries, setup.sh, sessions.yml, the folders, the dry runs), where it
# reaches out (the alert's Slack user, the releases it installs from, the update's channel) and what it
# trusts.
TERMINAL_ONLY = (
    "BOSUN_APPROVALS_*",
    "BOSUN_STANDING_*",
    "BOSUN_REVIEWER_BOT*",
    "BOSUN_*_FLAGS",
    "BOSUN_*CONNECTORS",
    "BOSUN_*PLUGINS",
    "BOSUN_ORCHESTRATOR_SETTINGS",
    "BOSUN_ORCHESTRATOR",
    "BOSUN_ORCHESTRATOR_DIR",
    "BOSUN_PHONE_BRIDGE",
    "BOSUN_DEPLOYMENT",
    "BOSUN_*_BIN",
    "BOSUN_SETUP_FILE",
    "BOSUN_SESSIONS_FILE",
    "BOSUN_STATE_DIR",
    "BOSUN_LOG_DIR",
    "BOSUN_REPOS_DIR",
    "BOSUN_REPO_MASK",
    "BOSUN_TRUST_MASKED_REPOS",
    "BOSUN_CONSOLE_*",
    "BOSUN_*_DRY_RUN",
    "BOSUN_LAUNCHD_LABEL",
    "BOSUN_TMUX_SOCKET",
    "BOSUN_SESSION_NAME",
    "BOSUN_UPDATE_CHANNEL",
    "BOSUN_APP_RELEASES",
    "BOSUN_MENU_APP",
    "BOSUN_NETWORK_PROBE_URL",
    "BOSUN_ALERT_SLACK_USER",
    "BOSUN_SLACK_WATCH_MCP_CONFIG",
    "BOSUN_KNOWLEDGE_GIT",
    "BOSUN_DRAIN_PROMPT",
)


def terminal_only(key: str) -> bool:
    return any(fnmatch.fnmatchcase(key, pattern) for pattern in TERMINAL_ONLY)


def assignments(pairs: Sequence[str]) -> dict[str, str]:
    """KEY=VALUE arguments as a mapping, in their order; refused for a malformed one or a key twice."""
    wanted: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not KEY.match(key):
            raise ConfigRefused(f"say each setting as BOSUN_<NAME>=<value>, not {pair!r}")
        if key in wanted:
            raise ConfigRefused(f"{key} is given twice")
        if "\n" in value or "\0" in value:
            raise ConfigRefused(f"{key}'s value must be one line")
        wanted[key] = value
    if not wanted:
        raise ConfigRefused("say at least one setting: BOSUN_<NAME>=<value>")
    return wanted


def env_problem(
    key: str, known: Mapping[str, str], settings_keys: Sequence[str], from_agent: bool
) -> str | None:
    """Why <key> may not be set here: unknown to bosun, the schedule's or the wake's (bosun settings set), or
    terminal_only from an agent's session."""
    if key not in known:
        return f"{key} is not a setting bosun knows (see examples/generic/bosun.env)"
    if from_agent and terminal_only(key):
        return (
            f"{key} widens what bosun's agents may do or what bosun runs, so only I set it, from a terminal "
            "(bosun.env by hand, or bosun config env set there)"
        )
    if key in settings_keys:
        return f"{key} is set with `bosun settings set`, which also does what its change needs (jobs, wake)"
    return None


NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


def value_problem(key: str, value: str, default: str) -> str | None:
    """A value of another kind than its default's: a number where the default is one."""
    if NUMBER.match(default) and not NUMBER.match(value):
        return f"{key} takes a number (its default is {default}), not {value!r}"
    return None


def env_set(
    text: str,
    wanted: Mapping[str, str],
    known: Mapping[str, str],
    settings_keys: Sequence[str],
    from_agent: bool,
) -> Edit:
    """bosun.env's <text> with each of <wanted> assigned (init_plan.set_settings: every other line kept, the
    value double-quoted so the shell only reads it); refused as env_problem says."""
    for key, value in wanted.items():
        problem = env_problem(key, known, settings_keys, from_agent) or value_problem(key, value, known[key])
        if problem:
            raise ConfigRefused(problem)
    after = init_plan.set_settings(text, wanted, by="bosun config")
    shown = ", ".join(f"{key}={value}" for key, value in wanted.items())
    return Edit(ENV_FILE, text, after, f"bosun.env: {shown}")


# ---- sessions.yml
# --------------------------------------------------------------------------------------------

SESSIONS_FILE = "sessions.yml"
# The keys of a window's entry `bosun config sessions` writes: one value each. `connectors` and `plugins`
# (what a window may reach and load) are lists, and only I change them, by hand.
SESSION_KEYS = ("dir", "harness", "model", "effort")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def session_values(pairs: Sequence[str], harnesses: Sequence[str]) -> dict[str, str | None]:
    """key=value arguments for an entry (`key=` takes the key out), checked."""
    values: dict[str, str | None] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise ConfigRefused(f"say each field as <key>=<value>, not {pair!r}")
        if key not in SESSION_KEYS:
            raise ConfigRefused(
                f"{key!r} is not a field bosun config sets (it sets {', '.join(SESSION_KEYS)}; "
                "connectors and plugins only by hand)"
            )
        values[key] = value or None
        problem = field_problem(key, value, harnesses)
        if problem:
            raise ConfigRefused(problem)
    return values


def field_problem(key: str, value: str, harnesses: Sequence[str]) -> str | None:
    """Why <value> cannot be the entry's <key> (an empty one takes the key out)."""
    takes: dict[str, tuple[Callable[[str], bool], str]] = {
        "effort": (lambda v: v in EFFORTS, f"effort must be one of {', '.join(EFFORTS)}"),
        "harness": (lambda v: v in harnesses, f"harness must be one of {', '.join(harnesses)}"),
        "model": (lambda v: bool(sessions_file.MODEL_NAME.fullmatch(v)), "that cannot be a model's name"),
        "dir": (lambda v: bool(v.strip()), "dir must be a folder's path"),
    }
    good, say = takes[key]
    return None if not value or good(value) else f"{say}, not {value!r}"


def window_name(name: str, orchestrator: str) -> str:
    if not init_plan.WINDOW_NAME.match(name):
        raise ConfigRefused(f"{name!r} cannot be a window's name (letters, digits, - and _)")
    if name == orchestrator:
        raise ConfigRefused(f"{name} is the orchestrator, which sessions.yml does not list")
    return name


def sessions_add(text: str, name: str, values: Mapping[str, str | None]) -> Edit:
    if not values.get("dir"):
        raise ConfigRefused("a new window needs its folder: dir=<path>")
    entry = {"name": name, **{key: value for key, value in values.items() if value is not None}}
    try:
        after = sessions_file.add(text, entry)
    except sessions_file.Doubt as doubt:
        raise ConfigRefused(f"sessions.yml: {doubt}") from doubt
    return Edit(SESSIONS_FILE, text, after, f"sessions.yml: window {name} added")


def sessions_set(text: str, name: str, values: Mapping[str, str | None]) -> Edit:
    if not values:
        raise ConfigRefused("say at least one field: <key>=<value> (key= takes it out)")
    if "dir" in values and values["dir"] is None:
        raise ConfigRefused("a window keeps its folder: dir= cannot take it out")
    try:
        after = sessions_file.change(text, name, values)
    except sessions_file.Doubt as doubt:
        raise ConfigRefused(f"sessions.yml: {doubt}") from doubt
    return Edit(SESSIONS_FILE, text, after, f"sessions.yml: window {name} changed")


def sessions_remove(text: str, name: str) -> Edit:
    try:
        _, listed = sessions_file.document(text)
        found = [entry for entry in listed if entry["name"] == name]
        if not found:
            raise ConfigRefused(f"sessions.yml lists no window {name}")
        after = sessions_file.remove(text, name, found[0])
    except sessions_file.Doubt as doubt:
        raise ConfigRefused(f"sessions.yml: {doubt}") from doubt
    return Edit(SESSIONS_FILE, text, after, f"sessions.yml: window {name} taken out")
