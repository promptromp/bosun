"""lib/update_plan.py: what an update would do, worked out from facts about the running version and
the new one (docs/design/update.md, step 1, "the plan"). Pure: no file, process or git I/O. The
caller gathers the facts and passes in `steps`, the migration path, and sets `kept` (what the update
writes to bosun.env, which depends on the file). The update's record keeps the plan it carries out
(as_record, from_record), for its summary. The added keys' notes and how a kept value is written come
from lib/migrations.py, which holds them."""

from __future__ import annotations

import dataclasses
import fnmatch
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import migrations


PROMPTS = (
    "orchestrator/policy.md",
    "orchestrator/effort.md",
    "orchestrator/knowledge.md",
    "orchestrator/repo-window.md",
    "orchestrator/plugin/commands/chores.md",
    "orchestrator/tasks/*.md",
    "orchestrator/learn.md",
    "orchestrator/slack-watch.md",
)
# What the orchestrator re-reads when it changed (reread_patterns); a repo window whose prompt holds the
# ontology's rules is restarted instead (launch_record counts their file).
REREAD = ("orchestrator/policy.md", "orchestrator/effort.md", "orchestrator/tasks/*.md")
# The ontology's rules, which the orchestrator's policy ends with only with BOSUN_KNOWLEDGE_ENABLED=1.
KNOWLEDGE_RULES = "orchestrator/knowledge.md"
TASK = "orchestrator/tasks/{}.md"  # a task type's built-in text
# The rules every task gets, whatever its types: a site's own _common.md only adds to them.
COMMON = TASK.format("_common")

OWED = "Still owed from the last update, which this one takes over:"
OWED_LEFT = (
    "Also owed by the last update, and left alone, as nothing they were launched with differs from the "
    "newest version: {}"
)
OWED_WHAT = {
    "restart": "a restart",
    "re-read": "a re-read of its prompts",
    "answer": "its answer to the update",
}
NOT_STARTED_HINT = "fix that, then bosun refresh {window}"  # after why a window does not start
WOULD_NOT_START = "left running, as it would not start on the new version"
NOT_RESTARTED = "not restarted, as it would not start on the new version"  # its agent was not running
CUT_SHORT = "a kg forget was cut short: the next kg write finishes it, then run bosun update again"
GOING_BACK = "going back is not supported: the {store} store is at format {found}, newer than {target}"


@dataclass(frozen=True)
class VersionFacts:
    commit: str
    formats: Mapping[str, int]
    rules: Mapping[str, int]
    keys: frozenset[str]
    prompts: Mapping[str, str]


@dataclass(frozen=True)
class WindowFacts:
    name: str
    kind: str  # orchestrator, repo or checkin
    status: str  # idle, shell, busy, waiting, exited or unknown
    launch_changed: bool
    # False for a window outside the window list with no launch recorded (a shell, a Claude started by
    # hand): bosun never started it, so an update leaves it as it is.
    started_by_bosun: bool = True
    # Why its launch on the new version would not start (its fingerprint refused: a plugins or connectors
    # refusal), else "": the update leaves it running (LEAVE) rather than stop a working agent it cannot
    # start again.
    refused: str = ""


class Treatment(StrEnum):
    LEAVE = "leave"
    REREAD = "re-read"
    RESTART = "restart"
    TAKE_STOCK = "take stock, then restart"
    WAIT = "wait until idle"
    ASK_FIRST = "ask first"
    RELAUNCH = "relaunch"
    RESTART_LOOP = "restart the loop"
    NOT_STARTED_BY_BOSUN = "not started by bosun: left as it is"


_BY_STATUS = {
    "idle": Treatment.RESTART,
    "shell": Treatment.TAKE_STOCK,
    "busy": Treatment.WAIT,
    "exited": Treatment.RELAUNCH,
}


def treatment(window: WindowFacts, reread: bool) -> Treatment:
    """What a window gets: the table in the design note, first matching row."""
    if window.kind == "checkin":
        return Treatment.RESTART_LOOP
    if not window.started_by_bosun:
        return Treatment.NOT_STARTED_BY_BOSUN
    if window.refused:
        return Treatment.LEAVE  # it would not start again: a working agent is never stopped for that
    if not window.launch_changed:
        return Treatment.REREAD if reread and window.kind == "orchestrator" else Treatment.LEAVE
    return _BY_STATUS.get(window.status, Treatment.ASK_FIRST)


@dataclass(frozen=True)
class Plan:
    """What an update would do (make_plan). <renames>: each config key bosun.env sets that the new
    version renamed, and its name now; an empty name means the key was removed. <kept>: each key the
    update adds that it writes to bosun.env, and the value that keeps what this install did
    (migrations.keys_to_keep, which update_facts.plan_for sets); <unwritten>: each key it would have
    written there, but there is no bosun.env, so it starts at its default (migrations.keys_unwritten)."""

    from_commit: str
    to_commit: str
    commits: tuple[str, ...]
    migrations: tuple[tuple[str, int, int], ...]
    rules: tuple[tuple[str, int, int], ...]
    keys_added: tuple[str, ...]
    renames: tuple[tuple[str, str], ...]
    prompts: tuple[str, ...]
    windows: tuple[tuple[str, Treatment], ...]
    jobs: tuple[str, ...]
    console: bool
    handed: tuple[str, ...]
    user_changes: tuple[str, ...]
    blockers: tuple[str, ...]
    kinds: tuple[tuple[str, str], ...] = ()  # each window's kind (orchestrator, repo, checkin), as listed
    # Each store's format on disk (0: none yet), in the new version's order of its stores.
    formats: tuple[tuple[str, int], ...] = ()
    kept: tuple[tuple[str, str], ...] = ()  # an older record has none: nothing written, as it ran then
    unwritten: tuple[str, ...] = ()  # an older record has none: nothing said of them, as it ran then
    # The console is bosun's launchd job, loaded and wanted: the update restarts it after the switch
    # (an older record has none: said as before).
    console_job: bool = False
    # The windows the last update still waits for, which this one takes over, each with what it is owed
    # (update_agents.Owed: restart, re-read, answer); an older record has none.
    owed: tuple[tuple[str, str], ...] = ()
    # The windows the last update still waits for that this one leaves alone (open, given nothing by either
    # update: the newest version reverted what it owed them); an older record has none.
    owed_left: tuple[str, ...] = ()
    # Each window the update leaves running (Treatment.LEAVE) as its launch on the new version would not
    # start, and why (WindowFacts.refused); an older record has none.
    refused: tuple[tuple[str, str], ...] = ()
    # Those of them whose agent is not running (exited): not restarted, rather than left running; an older
    # record has none.
    stopped: tuple[str, ...] = ()
    # The launchd jobs installed that the version updated from lists and the one updated to does not (its
    # job_labels): the release unloads them, as they would run a command that version lacks.
    unload: tuple[str, ...] = ()
    # When `bosun update --back` left the version this plan goes to (its record's start), else "".
    left_by_back: str = ""
    # A back's own part (lib/update_back_plan.py, BackPart.as_record): what it restores and keeps, and
    # what restoring loses; None for an update.
    back: Mapping[str, Any] | None = None
    # What this plan cannot tell, a line each: a back's dry run whose older version's folder is gone, which
    # it never adds again (it reads what it can of that version from bosun.git).
    unknown: tuple[str, ...] = ()


def _matches(path: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def reread_patterns(knowledge_on: bool) -> tuple[str, ...]:
    """The prompt files the orchestrator re-reads when they changed: the ontology's rules only with the
    key on (<knowledge_on>), as its policy holds them only then. With it off, an update that brings
    them asks nothing of the orchestrator for them."""
    return (*REREAD, KNOWLEDGE_RULES) if knowledge_on else REREAD


def prompts_changed(old: VersionFacts, new: VersionFacts) -> tuple[str, ...]:
    """The prompt files whose digest differs (or that one version lacks), sorted."""
    paths = {p for p in (*old.prompts, *new.prompts) if _matches(p, PROMPTS)}
    return tuple(sorted(p for p in paths if old.prompts.get(p) != new.prompts.get(p)))


def _rules_changed(old: VersionFacts, new: VersionFacts) -> tuple[tuple[str, int, int], ...]:
    return tuple(
        (stream, old.rules.get(stream, 0), version)
        for stream, version in sorted(new.rules.items())
        if old.rules.get(stream, 0) != version
    )


def _migrations(
    old: VersionFacts,
    new: VersionFacts,
    steps: Callable[[str, int, int], Sequence[tuple[int, int]]],
) -> tuple[list[tuple[str, int, int]], list[str]]:
    found_steps: list[tuple[str, int, int]] = []
    blockers: list[str] = []
    for store, target in sorted(new.formats.items()):
        found = old.formats.get(store, target)
        if found > target:
            blockers.append(GOING_BACK.format(store=store, found=found, target=target))
        elif found < target:
            try:
                found_steps += [(store, a, b) for a, b in steps(store, found, target)]
            except ValueError as err:
                blockers.append(str(err))
    return found_steps, blockers


def _handed(in_flight: Sequence[tuple[str, Sequence[str]]], changed: Sequence[str]) -> tuple[str, ...]:
    """The items handed out (<in_flight>: each with the task types whose built-in text its session got)
    whose text a changed prompt is part of: a changed type of theirs, or the rules every task gets
    (COMMON), which touch them all."""
    every = COMMON in changed
    return tuple(
        item for item, kinds in in_flight if every or any(TASK.format(kind) in changed for kind in kinds)
    )


def _refused(windows: Sequence[WindowFacts], reread: bool) -> list[WindowFacts]:
    """The windows the plan leaves as they are because their launch on the new version would not start."""
    return [w for w in windows if w.refused and treatment(w, reread) == Treatment.LEAVE]


def make_plan(  # noqa: PLR0913 - the facts the caller gathers, all keyword-only
    old: VersionFacts,
    new: VersionFacts,
    *,
    commits: Sequence[str],
    windows: Sequence[WindowFacts],
    jobs: Sequence[str],
    renames: Sequence[tuple[str, str]],
    user_changes: Sequence[tuple[str, str]],
    in_flight: Sequence[tuple[str, Sequence[str]]],
    missing: Sequence[str],
    deletion_cut_short: bool,
    console: bool,
    console_job: bool = False,
    knowledge_on: bool = False,
    steps: Callable[[str, int, int], Sequence[tuple[int, int]]],
) -> Plan:
    changed = prompts_changed(old, new)
    reread = any(_matches(p, reread_patterns(knowledge_on)) for p in changed)
    migrations, blocked = _migrations(old, new, steps)
    blockers = [*missing, *blocked, *([CUT_SHORT] if deletion_cut_short else [])]
    return Plan(
        from_commit=old.commit,
        to_commit=new.commit,
        commits=tuple(commits),
        migrations=tuple(migrations),
        rules=_rules_changed(old, new),
        keys_added=tuple(sorted(new.keys - old.keys)),
        renames=tuple(renames),
        prompts=changed,
        windows=tuple((w.name, treatment(w, reread)) for w in windows),
        jobs=tuple(jobs),
        console=console,
        console_job=console_job,
        handed=_handed(in_flight, changed),
        user_changes=tuple(f"{file}: {change}" for file, change in user_changes),
        blockers=tuple(blockers),
        kinds=tuple((w.name, w.kind) for w in windows),
        refused=tuple((w.name, w.refused) for w in _refused(windows, reread)),
        stopped=tuple(w.name for w in _refused(windows, reread) if w.status == "exited"),
        formats=tuple((store, old.formats.get(store, target)) for store, target in new.formats.items()),
    )


# ---- the plan in the update's record --------------------------------------------------------------


def as_record(plan: Plan) -> dict[str, Any]:
    """<plan> as the update's record keeps it: JSON's types only, so a record read back is equal."""
    return dict(json.loads(json.dumps(dataclasses.asdict(plan))))


def _listed(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("not a list")
    return value


def _strings(value: Any) -> tuple[str, ...]:
    return tuple(str(item) for item in _listed(value))


def _pairs(value: Any) -> tuple[tuple[str, str], ...]:
    return tuple((str(a), str(b)) for a, b in _listed(value))


def _versions(value: Any) -> tuple[tuple[str, int, int], ...]:
    return tuple((str(name), int(a), int(b)) for name, a, b in _listed(value))


# How each part of a plan reads back from the record, and what it is without one (an older bosun's
# record kept no plan) or when it is of another shape: that part is left empty, the rest read.
_READ: dict[str, tuple[Callable[[Any], Any], Any]] = {
    "from_commit": (str, ""),
    "to_commit": (str, ""),
    "commits": (_strings, ()),
    "migrations": (_versions, ()),
    "rules": (_versions, ()),
    "keys_added": (_strings, ()),
    "renames": (_pairs, ()),
    "prompts": (_strings, ()),
    "windows": (lambda value: tuple((str(n), Treatment(how)) for n, how in _listed(value)), ()),
    "jobs": (_strings, ()),
    "console": (lambda value: value is True, False),
    "handed": (_strings, ()),
    "user_changes": (_strings, ()),
    "blockers": (_strings, ()),
    "kinds": (_pairs, ()),
    "formats": (lambda value: tuple((str(store), int(n)) for store, n in _listed(value)), ()),
    "kept": (_pairs, ()),
    "unwritten": (_strings, ()),
    "console_job": (lambda value: value is True, False),
    "owed": (_pairs, ()),
    "owed_left": (_strings, ()),
    "refused": (_pairs, ()),
    "stopped": (_strings, ()),
    "unload": (_strings, ()),
    "left_by_back": (str, ""),
    "back": (lambda value: dict(value) if isinstance(value, dict) else None, None),
    "unknown": (_strings, ()),
}


def _part(data: Mapping[str, Any], name: str) -> Any:
    read, empty = _READ[name]
    try:
        return read(data[name]) if name in data else empty
    except (TypeError, ValueError):
        return empty


def from_record(data: Mapping[str, Any]) -> Plan:
    """The plan an update's record keeps (as_record): a part it lacks, or holds in a shape this code
    cannot read, is empty, so the summary says less, never something false."""
    return Plan(**{name: _part(data, name) for name in _READ})


def _section(title: str, lines: Sequence[str]) -> list[str]:
    return [title, *(f"  {line}" for line in lines), ""] if lines else []


def _rename_line(old: str, new: str) -> str:
    return f"{old} is removed" if not new else f"{old} is now {new}"


def _key_lines(plan: Plan) -> list[str]:
    """Each key the update adds, with its note when it has one that holds (migrations.added_notes)."""
    notes = dict(migrations.added_notes(plan.keys_added, dict(plan.kept), plan.unwritten))
    return [f"{key}: {notes[key]}" if key in notes else key for key in plan.keys_added]


def refused_line(name: str, why: str, running: bool = True) -> str:
    """What is said of a window the update leaves as it is, as its launch on the new version would not
    start: left running (not restarted, when its agent is not <running>), why, and what to do."""
    left = WOULD_NOT_START if running else NOT_RESTARTED
    return f"{left}: {why or 'its launch is refused'}; {NOT_STARTED_HINT.format(window=name)}"


def refused_lines(plan: Plan) -> dict[str, str]:
    """Each window <plan> leaves as it is because its launch on the new version would not start, and what
    is said of it (refused_line)."""
    return {name: refused_line(name, why, name not in plan.stopped) for name, why in plan.refused}


def _window_line(name: str, how: Treatment, refused: Mapping[str, str]) -> str:
    return f"{name}: {refused[name]}" if name in refused else f"{name}: {how.value}"


def _console_lines(plan: Plan) -> list[str]:
    if plan.console_job:
        return ["bosun's background job: restarted after the update, so it serves the new version"]
    return ["running: restart it after the update"] if plan.console else []


LEFT_BY_BACK = "bosun update --back left this version on {when}: this goes forward to it again."


def _data_lines(plan: Plan) -> list[str]:
    """What an update does to the data and the config: its migrations, rules changes and keys."""
    out = _section("Migrations:", [f"{s}: format {a} -> {b}" for s, a, b in plan.migrations])
    out += _section("Rules changes:", [f"{s}: version {a} -> {b}" for s, a, b in plan.rules])
    out += _section("New config keys:", _key_lines(plan))
    kept = [migrations.assignment(key, value) for key, value in plan.kept]
    out += _section("Written to bosun.env, to keep what this install did:", kept)
    return out + _section("Config keys renamed or removed:", [_rename_line(a, b) for a, b in plan.renames])


def plan_sections(plan: Plan) -> list[str]:
    """The plan's lines on the prompts, the windows, the jobs, the console, the handed tasks and what to
    change by hand, which an update's and a back's plans share."""
    out = _section(f"Prompts changed ({len(plan.prompts)}):", plan.prompts)
    out += _section("Windows:", [_window_line(n, t, refused_lines(plan)) for n, t in plan.windows])
    out += _section(OWED, [f"{name}: {OWED_WHAT.get(what, what)}" for name, what in plan.owed])
    out += [OWED_LEFT.format(", ".join(plan.owed_left)), ""] if plan.owed_left else []
    out += _section("Jobs to reload:", plan.jobs)
    out += _section("Jobs to unload (the version it goes to has none of them):", plan.unload)
    out += _section("Console:", _console_lines(plan))
    out += _section("Handed tasks keep their old text (bosun delegate --update):", plan.handed)
    return out + _section("Change these of your own files yourself:", plan.user_changes)


def render_plan(plan: Plan) -> str:
    """The plan as the person reads it before saying yes."""
    out = [f"Update {plan.from_commit} -> {plan.to_commit}", ""]
    out += [LEFT_BY_BACK.format(when=plan.left_by_back), ""] if plan.left_by_back else []
    out += _section(f"Commits ({len(plan.commits)}):", plan.commits)
    out += _data_lines(plan) + plan_sections(plan)
    out += _section("Blocked:", plan.blockers)
    out.append("The update is blocked." if plan.blockers else "Nothing changes until you say yes.")
    return "\n".join(out) + "\n"
