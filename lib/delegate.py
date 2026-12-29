#!/usr/bin/env python3
"""Hand a task to a repo session, built from the task-type files in orchestrator/tasks/.

Usage and commands: the header of libexec/bosun-delegate (`bosun delegate --help`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

import agent_state
import approvals
import decisions
import delegate_attach
import knowledge_query
import knowledge_store
import lineage
import phone_photos
import workstreams


ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = ROOT / "orchestrator" / "tasks"
COMMON_FILE = TASKS_DIR / "_common.md"
COMMON_NAME = "_common.md"


def site_tasks_dir() -> Path | None:
    """$BOSUN_CONFIG_DIR/tasks: the site's own task types (`bosun delegate` passes it)."""
    config_dir = os.environ.get("BOSUN_CONFIG_DIR")
    return Path(config_dir) / "tasks" if config_dir else None


def effort_policy_file() -> Path:
    """The effort policy: the site's $BOSUN_CONFIG_DIR/effort.md, which replaces bosun's own, or
    orchestrator/effort.md (effort_policy_file in lib/common.sh, which the sessions' prompts end with)."""
    config_dir = os.environ.get("BOSUN_CONFIG_DIR")
    site = Path(config_dir) / "effort.md" if config_dir else None
    return site if site and site.is_file() else ROOT / "orchestrator" / "effort.md"


BOSUN = str(ROOT / "bin" / "bosun")
ATTACH_NEEDS_WINDOW = (
    "--attach copies the file where the window reads it, so it needs the window: --window, --new or --start, "
    "or an --update to an item a window holds"
)
FRONT_MATTER_FIELDS = ("title", "kinds", "may", "never", "followup")
ANY_KIND = "any"
# Front-matter `model` and `effort`: a model or effort level for the task, or "session" (the
# default) to do it in the session itself, at the session's own model and effort.
# `effort: policy`: in a subagent, at the effort the session's effort policy picks for the task
# (orchestrator/effort.md, or the site's $BOSUN_CONFIG_DIR/effort.md); a new window starts at its own. A level
# in the front matter, or --effort, wins.
SESSION = "session"
POLICY = "policy"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
MAX_ASK_LENGTH = 300
# `--update <out-id>` hands an outreach reply to the window holding the outreach's parent item.
OUTREACH_PREFIX = "out:"
OUTREACH_KIND = "outreach"
# ... and `--update <decision id>` my answer to a decision, the same way.
ANSWERED_PREFIXES = (OUTREACH_PREFIX, decisions.PREFIX)
# Tasks (ledger kind task) are handed over once I accepted them; record-delegation moves them on.
TASK_KIND = "task"
LEARNING_PREFIX = "learn:"
DIRECT_TASK = "direct"  # lib/ledger.py's: the task of an item a window took on itself (ledger working)
TASK_DELEGABLE = ("accepted", "delegated")
STATE_CHANGE = " -> "  # in the ledger's output when recording the delegation moved the item on
TELL_ME = "tell me the reply, then: bosun ledger transition '<out-id>' applied --note 'told the user'"


class DelegateError(Exception):
    pass


Task = dict[str, str]


def split_front_matter(path: Path) -> tuple[Task, str]:
    """The `key: value` lines between the leading `---` markers, and the body after them."""
    lines = path.read_text().splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise DelegateError(f"{path}: missing front matter")
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[end + 1 :]).strip()


def parse_task_file(path: Path) -> Task:
    """A task type: its front matter plus `name` and `body`, with model and effort defaulted."""
    fields, body = split_front_matter(path)
    missing = [field for field in FRONT_MATTER_FIELDS if not fields.get(field)]
    if missing or not body:
        raise DelegateError(f"{path}: missing {', '.join(missing) or 'body'}")
    task = {"model": SESSION, "effort": SESSION, **fields, "name": path.stem, "body": body}
    if task["effort"] not in (*EFFORT_LEVELS, SESSION, POLICY):
        choices = ", ".join((*EFFORT_LEVELS, SESSION, POLICY))
        raise DelegateError(f"{path}: effort must be one of {choices}")
    return task


def types_effort(levels: list[str]) -> str:
    """The effort of combined types: the session's as soon as one needs it, else the highest level
    named, else the effort policy's."""
    if SESSION in levels:
        return SESSION
    named = [level for level in levels if level in EFFORT_LEVELS]
    return max(named, key=EFFORT_LEVELS.index) if named else POLICY


def task_model_effort(chosen: list[Task], model: str | None, effort: str | None) -> tuple[str, str]:
    """Model and effort for the task: the overrides, else the types' defaults. Combined types run
    in the session as soon as one of them needs it; otherwise the highest level wins, and the effort
    policy picks it when none names one."""
    if effort is None:
        effort = types_effort([task["effort"] for task in chosen])
    if model is None:
        models = [task["model"] for task in chosen if task["model"] != SESSION]
        model = models[0] if models and SESSION not in [t["effort"] for t in chosen] else SESSION
    return model, effort


def subagent_preamble(model: str, effort: str) -> str:
    """For a session that is already running: do the task in a subagent with the task's model and
    effort, so the session's own setting (and its long context) stays out of it."""
    settings = [f'effort "{effort}"'] if effort in EFFORT_LEVELS else []
    settings += ["the effort the effort policy below picks for this task"] if effort == POLICY else []
    settings += [f'model "{model}"'] if model != SESSION else []
    # The policy goes with the task, so that a window whose prompt does not hold it (started before it, or on
    # another agent) picks the same.
    policy = (
        f"\n\nThe effort policy:\n\n{effort_policy_file().read_text().strip()}" if effort == POLICY else ""
    )
    return (
        f"Run this task in a subagent: make one Agent tool call with {' and '.join(settings)}, passing "
        "everything below the line as its prompt, and wait for it. Then reply here with a one-line "
        "summary of its result. This keeps the task at its own model and effort without changing "
        f"this session's settings. {SUBAGENT_LIMITS}\n{SUBAGENT_WAITS}{policy}\n\n---"
    )


# What a subagent cannot do, said up front so it does not fail and retry on it.
SUBAGENT_LIMITS = (
    "Start the subagent without worktree isolation when the task works in an existing branch "
    "worktree or checkout it names (isolation refuses commands that leave its own copy). Tell it "
    "that it cannot call ReadNotifications (main conversation only) and that it returns the "
    "content of any findings or report file as text, for you to write."
)
# How a subagent waits: each time it idles on a background command, Claude Code wakes the parent
# session, which then re-reads its whole conversation; a foreground wait wakes nobody.
SUBAGENT_WAITS = (
    "Tell it to wait for tests, eval runs or CI in the foreground, with one blocking Bash call of at "
    "most 9 minutes at a time (`timeout 540 bash -c 'until <check>; do sleep 60; done'`, the call's "
    "timeout set to 600000 ms), repeated within the task's 2-hour limit, and never to end its turn "
    "while it waits: each time a subagent idles on a background command, Claude Code wakes this "
    "session to say so."
)


# The rules of _common.md a subagent keeps as its own, by their first words. The shared rules speak to a
# window ("tell your subagents"), and their background wait is the wrong one for a subagent, so a task run
# in a subagent ends with these again, word for word from the file, addressed to it.
SUBAGENT_RULE_OPENINGS = ("- A subagent waits differently:", "- Deleting files stops unattended work:")
SUBAGENT_CLOSING = (
    "You are that subagent. These rules from the shared rules above are yours as written, and the "
    "first takes the place of the background wait there: wait in the foreground, never in the "
    "background, and never chain `sleep N; <command>` (Claude Code blocks it)."
)


def common_rule(text: str, opening: str) -> str | None:
    """The bullet of <text> that starts with <opening>, with its indented lines; None if there is none."""
    lines = text.splitlines()
    for at, line in enumerate(lines):
        if line.startswith(opening):
            rest = lines[at + 1 :]
            more = next((n for n, follow in enumerate(rest) if not follow.startswith("  ")), len(rest))
            return "\n".join([line, *rest[:more]])
    return None


def subagent_rules() -> str:
    """The end of a task run in a subagent: SUBAGENT_CLOSING, then the rules SUBAGENT_RULE_OPENINGS name,
    from the repo's _common.md. A rule no longer there is an error, never a task sent without it."""
    text = COMMON_FILE.read_text()
    rules = [(opening, common_rule(text, opening)) for opening in SUBAGENT_RULE_OPENINGS]
    missing = [opening for opening, rule in rules if rule is None]
    if missing:
        raise DelegateError(
            f"{COMMON_FILE}: no rule starts with {missing[0]!r} (delegate.SUBAGENT_RULE_OPENINGS)"
        )
    return "\n".join([SUBAGENT_CLOSING, "", *(rule for _, rule in rules if rule)])


def task_files(directories: Iterable[Path | None]) -> dict[str, Path]:
    """Each task type's file, by name: a later directory's file replaces an earlier one's of the same
    name (the site's replaces the repo's). Files starting with `_` (shared rules) are no types.
    The console's Library shows the same resolution as its "effective" badge."""
    files: dict[str, Path] = {}
    for directory in directories:
        if directory and directory.is_dir():
            files.update(
                {path.stem: path for path in sorted(directory.glob("*.md")) if not path.name.startswith("_")}
            )
    return files


def load_task_types() -> dict[str, Task]:
    """The repo's task types, then the site's: a site file with the same name replaces the repo's."""
    return {name: parse_task_file(path) for name, path in task_files((TASKS_DIR, site_tasks_dir())).items()}


def common_rules() -> str:
    """The rules every task gets: the repo's, plus the site's _common.md (added, never replacing)."""
    rules = [COMMON_FILE.read_text().strip()]
    site = site_tasks_dir()
    if site and (site / COMMON_NAME).is_file():
        rules.append((site / COMMON_NAME).read_text().strip())
    return "\n".join(rules)


def list_types(types: dict[str, Task], markdown: bool) -> str:
    if markdown:
        return "\n".join(f"| {t['title']} | {t['may']} | {t['never']} |" for t in types.values())
    blocks = []
    for name, t in types.items():
        blocks.append(
            f"{name}: {t['title']} (ledger kinds: {t['kinds']}; effort: {t['effort']}; "
            f"model: {t['model']})\n"
            f"  may:      {t['may']}\n"
            f"  never:    {t['never']}\n"
            f"  then you: {t['followup']}"
        )
    return "\n".join(blocks)


def ledger(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Run `bosun ledger <arguments>`, capturing its output."""
    return subprocess.run([BOSUN, "ledger", *arguments], check=False, capture_output=True, text=True)


def ledger_item(item_id: str) -> dict[str, Any]:
    """The ledger item <item_id>; fails if it does not exist."""
    shown = ledger("show", item_id)
    if shown.returncode != 0:
        raise DelegateError(f"no ledger item {item_id}; upsert it first")
    item: dict[str, Any] = json.loads(shown.stdout)
    return item


def check_work_item(item: dict[str, Any]) -> None:
    """Outreach is never the work itself, and a task is handed over only once I accepted it."""
    item_id, state = item["id"], item["state"]
    if decisions.is_decision(item):
        raise DelegateError(
            f"{item_id} is a decision, not a work item: my answer goes to the window holding its parent with "
            f"bosun delegate --update '{item_id}'"
        )
    if item["kind"] == OUTREACH_KIND:
        raise DelegateError(
            f"{item_id} is outreach, not a work item. The work its reply asks for is a task: "
            f"bosun ledger spawn '{item_id}' --title '<one line>' --ask '<one line>' --via "
            f"'<reply ref>', then delegate the task. A reply for the window holding the parent: "
            f"bosun delegate --update '{item_id}'"
        )
    if item["kind"] == TASK_KIND and state not in TASK_DELEGABLE:
        raise DelegateError(
            f"{item_id} is a {state} task; only an accepted task is handed over. Propose it to me; on "
            f"my yes: bosun ledger transition '{item_id}' accepted --note '<...>' --evidence "
            "'user: <what I said>'"
        )


def check_ids(ids: list[str], chosen: list[Task]) -> dict[str, dict[str, Any]]:
    """Check each item is one these task types take; returns the items by id."""
    items: dict[str, dict[str, Any]] = {}
    for item_id in ids:
        item = ledger_item(item_id)
        check_work_item(item)
        kind = str(item["kind"])
        for task in chosen:
            kinds = task["kinds"].split()
            if ANY_KIND not in kinds and kind not in kinds:
                raise DelegateError(f"{task['name']} tasks take {task['kinds']} items; {item_id} is a {kind}")
        items[item_id] = item
    return items


# ---- the replay first, for a change learning proposed ---------------------------------------------------

REPO_CHANGE = "repo-change"  # a learning change's target: bosun's own code (learn.TARGETS)
REPLAY_FIRST = (
    "First replay the proposed rule on the case it was made for. If it would not have caught it, report "
    "that with an alternative before you build it."
)


def item_if_known(item_id: str) -> dict[str, Any]:
    """The ledger item, {} when it cannot be read: a brief goes without its line before it fails over it."""
    try:
        return ledger_item(item_id)
    except DelegateError:
        return {}


def is_repo_change(item: Mapping[str, Any]) -> bool:
    fields = item.get("fields") or {}
    return item.get("kind") == approvals.LEARNING_KIND and fields.get("target") == REPO_CHANGE


def repo_change_of(item: Mapping[str, Any]) -> str:
    """The learning change to bosun's code that <item> is, or was spawned from; "" for any other item."""
    if is_repo_change(item):
        return str(item["id"])
    links = [link for link in item.get("links") or [] if link.get("rel") == lineage.SPAWNED_FROM]
    sources = [source for link in links if (source := str(link.get("id"))).startswith(LEARNING_PREFIX)]
    return next((source for source in sources if is_repo_change(item_if_known(source))), "")


def replay_lines(items: Mapping[str, Mapping[str, Any]]) -> str:
    """A line for each of <items> that builds a repo-change learning (REPLAY_FIRST), "" for none. Learning
    writes a rule from a digest it cannot test, and one was built that would have missed its own case."""
    found = [(item_id, repo_change_of(item)) for item_id, item in items.items()]
    return "\n".join(
        f"Before you build {item_id} (learning change {source}; its evidence: bosun ledger show '{source}'): "
        f"{REPLAY_FIRST}"
        for item_id, source in found
        if source
    )


# ---- what the ontology says about the work ------------------------------------------------------------

KNOWLEDGE_KEY = "BOSUN_KNOWLEDGE_ENABLED"
PACK_OPENING = (
    "What bosun knows about this work (its ontology; cite a fact's [id] when you rely on it, "
    "and tell me if one is wrong):"
)


def knowledge_enabled() -> bool:
    return os.environ.get(KNOWLEDGE_KEY) == "1"


def workstream_id(item: Mapping[str, Any]) -> str:
    """The workstream `ledger show` resolved the item into ("" if none)."""
    return str(((item.get("derived") or {}).get("workstream") or {}).get("id") or "")


def with_workstreams(items: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """<items> and the workstreams they resolve into (their area names knowledge); one that cannot be
    read is left out: a brief goes without its area before it fails over it."""
    found = dict(items)
    for item in items.values():
        ws = workstream_id(item)
        if ws and ws not in found:
            try:
                found[ws] = ledger_item(ws)
            except DelegateError:
                continue
    return found


def pack_targets_of(items: Mapping[str, dict[str, Any]]) -> list[str]:
    """What the brief's pack is about: each item's repos, then its area, then its workstream's area
    (the workstream is an item of <items>, if it was read), without duplicates."""
    targets: list[str] = []
    for item_id, item in items.items():
        ws_item = items.get(workstream_id(item)) or {}
        areas = [(item.get("fields") or {}).get("area"), (ws_item.get("fields") or {}).get("area")]
        for target in [*sorted(workstreams.item_repos(item_id, item)), *areas]:
            if target and str(target) not in targets:
                targets.append(str(target))
    return targets


def read_pack(targets: list[str], max_tokens: int) -> str:
    """The pack of <targets> from the knowledge base (at most about <max_tokens>), read-only and
    without its identifiers: "" if it holds no confirmed fact about any of them."""
    import knowledge  # noqa: PLC0415  (a big module, and not needed while the key is off)

    config_dir = os.environ.get("BOSUN_CONFIG_DIR")
    if not config_dir:
        return ""
    knowledge.configure(Path(config_dir) / "knowledge", git=False)
    p = knowledge.paths()
    with knowledge_store.locked(p, False):
        kb = knowledge.load(p, identifiers=False)
    pack = knowledge_query.pack_of(kb, targets, max_tokens, topics=False)
    return "\n".join(pack.lines) if pack.facts else ""


UNREADABLE_REASON = 200  # characters of an error a brief may carry


def unreadable(error: Exception) -> str:
    """The one line a brief gets when its pack could not be made (the error's text cut at
    UNREADABLE_REASON characters)."""
    reason = " ".join(str(error).split()) or type(error).__name__
    if len(reason) > UNREADABLE_REASON:
        reason = reason[: UNREADABLE_REASON - 3].rstrip() + "..."
    return f"(the ontology could not be read: {reason})"


def knowledge_pack(targets: list[str]) -> str:
    """The brief's section on what the ontology says about <targets> ("" while the key is off, with no
    targets or nothing confirmed), in all within the pack budget (the opening line is part of it).
    It never fails a hand-over: whatever goes wrong in reading is one line."""
    if not targets or not knowledge_enabled():
        return ""
    budget = knowledge_query.DEFAULT_PACK_TOKENS - knowledge_query.estimate_tokens(PACK_OPENING + "\n")
    try:
        pack = read_pack(targets, budget)
    except Exception as error:  # noqa: BLE001  (a pack is a help: no failure of it stops the hand-over)
        return unreadable(error)
    log_pack(targets, pack)
    return f"{PACK_OPENING}\n{pack}" if pack else ""


def log_pack(targets: list[str], pack: str) -> None:
    """One line in today's delegate log (when there is a log dir): what the pack was for, how many facts
    it holds and about how many tokens it costs the brief."""
    log_dir = os.environ.get("BOSUN_LOG_DIR")
    if not log_dir:
        return
    facts = sum(1 for line in pack.splitlines() if line.startswith("- "))
    tokens = knowledge_query.estimate_tokens(f"{PACK_OPENING}\n{pack}") if pack else 0
    stamp = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
    line = f"{stamp} [delegate] pack for {', '.join(targets)}: {facts} facts, ~{tokens} tokens\n"
    try:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        with (Path(log_dir) / f"delegate-{datetime.now():%Y-%m-%d}.log").open("a") as handle:
            handle.write(line)
    except OSError:
        return  # a log is a help: no failure of it stops the hand-over


def brief_pack(items: dict[str, dict[str, Any]]) -> str:
    """The pack section for the items being handed over, "" while the key is off. It never fails a
    hand-over either: items that cannot be read for their repos and areas are one line, too."""
    if not knowledge_enabled():
        return ""
    try:
        targets = pack_targets_of(with_workstreams(items))
    except Exception as error:  # noqa: BLE001  (as above)
        return unreadable(error)
    return knowledge_pack(targets)


def active_delegation(item_id: str) -> dict[str, Any] | None:
    """The item's delegation (`bosun ledger delegation`) if it is open and handed over."""
    found = ledger("delegation", item_id)
    delegation: dict[str, Any] | None = json.loads(found.stdout) if found.returncode == 0 else None
    return delegation


def check_not_awaiting(ids: list[str]) -> None:
    """Refuse to hand an item over again while its last hand-over awaits a report (--again
    overrides). After a report, or once the item reached a state that shows the work done (a
    re-review, the next fix round after a push), a new hand-over is fine."""
    for item_id in ids:
        delegation = active_delegation(item_id)
        if delegation and delegation.get("awaiting_report"):
            raise DelegateError(
                f"{item_id} was handed to window {delegation['window']} at {delegation['at']} "
                f"({delegation['task']}) and has not reported since. To add to or "
                f"correct that task: bosun delegate --update '{item_id}' --details - <<'EOF' "
                "(add --window <window> to move it to another window). To hand it over again anyway, "
                "which needs my approval unless I asked for it: add --again."
            )


def header_lines(args: argparse.Namespace) -> list[str]:
    """The task's header: ledger ids, link, requester, ask, details, the replay a learning change starts with,
    and the attachments' copies."""
    header = [f"Ledger id{'s' if len(args.id) > 1 else ''}: {', '.join(args.id)}"]
    if args.link:
        header.append(f"Link: {args.link}")
    if args.requester:
        header.append(f"Requester: {args.requester}")
    header.append(f"Ask: {args.ask}")
    if args.details:
        header.append(f"Details: {args.details}")
    if getattr(args, "replay", ""):
        header.append(args.replay)
    if getattr(args, "attached", ""):
        header.append(args.attached)
    return header


def render(
    args: argparse.Namespace, chosen: list[Task], preamble: str = "", lead: str = "", pack: str = ""
) -> str:
    """The task: the subagent preamble, a lead paragraph (for a moved task), the header (ledger
    ids, link, requester, ask, details), each type's rules, what the ontology says (<pack>, if any),
    then the shared rules; for a subagent (a <preamble>), its own rules from them last (subagent_rules)."""
    parts = (
        ([preamble] if preamble else [])
        + ([lead] if lead else [])
        + ["\n".join(header_lines(args))]
        + [task["body"] for task in chosen]
        + ([pack] if pack else [])
        + [common_rules()]
        + ([subagent_rules()] if preamble else [])
    )
    return "\n\n".join(parts)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bosun delegate",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,  # an agy window's approval compares options by their exact words
    )
    parser.add_argument("types", nargs="?", help="task type(s), comma-separated")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--update", metavar="LEDGER_ID", help="send an update to the item's window")
    parser.add_argument(
        "--again", action="store_true", help="hand over an item whose last hand-over awaits a report"
    )
    parser.add_argument("--ask")
    parser.add_argument("--link")
    parser.add_argument("--requester")
    parser.add_argument("--details")
    parser.add_argument(
        "--attach", action="append", default=[], metavar="PATH", help="copy a file where the window reads it"
    )
    parser.add_argument("--model", help="override the task type's model (only when the user asks)")
    parser.add_argument(
        "--effort", choices=EFFORT_LEVELS, help="override the task type's effort (only when the user asks)"
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--print", action="store_true")
    target.add_argument("--window")
    target.add_argument("--new", nargs=2, metavar=("WINDOW", "DIR"))
    target.add_argument("--start")
    return parser


def chosen_types(names_arg: str | None, types: dict[str, Task]) -> list[Task]:
    """The task types named in "<type>[,<type>...]", in order."""
    if not names_arg:
        raise DelegateError("give a task type; see bosun delegate --list")
    names = [name.strip() for name in names_arg.split(",") if name.strip()]
    unknown = [name for name in names if name not in types]
    if unknown:
        raise DelegateError(f"unknown task type {', '.join(unknown)}; types: {', '.join(types)}")
    return [types[name] for name in names]


def check_request(args: argparse.Namespace) -> None:
    if not args.id:
        raise DelegateError("give at least one --id")
    if not args.ask or "\n" in args.ask or len(args.ask) > MAX_ASK_LENGTH:
        raise DelegateError(f"--ask must be one line of at most {MAX_ASK_LENGTH} characters")
    check_target(args)


def check_target(args: argparse.Namespace) -> None:
    if not (args.print or args.window or args.new or args.start):
        raise DelegateError("say where: --print, --window, --new or --start")
    if args.attach and args.print:
        raise DelegateError(ATTACH_NEEDS_WINDOW)


def send(*arguments: str) -> int:
    return subprocess.run([BOSUN, "send", *arguments], env=os.environ, check=False).returncode


def window_entry(window: str) -> dict[str, Any]:
    """<window>'s `bosun sessions --json` entry, {} when it lists none."""
    result = subprocess.run([BOSUN, "sessions", "--json"], check=False, capture_output=True, text=True)
    try:
        windows = json.loads(result.stdout)
    except ValueError:
        return {}
    entry: dict[str, Any] = next((w for w in windows if w.get("name") == window), {})
    return entry


def window_harness(window: str, entry: Mapping[str, Any] | None = None) -> str:
    """Which agent runs <window>: the one running there, else the one configured for it."""
    found = window_entry(window) if entry is None else entry
    return str(
        (found.get("agent") or {}).get("harness") or found.get("harness") or agent_state.DEFAULT_HARNESS
    )


def state_dir() -> Path:
    return Path(os.environ.get("BOSUN_STATE_DIR") or Path.home() / ".local" / "state" / "bosun")


def readable_folder(window: str, directory: str | None, refusal: Callable[[str], str]) -> str:
    """The folder of <window> (<directory>, else the one bosun sessions lists for it), whose worktrees folder
    its agent reads without asking; refused (<refusal> given the agent's name) for an agent not given it."""
    entry = window_entry(window)
    folder = directory or str(entry.get("dir") or "")
    if not folder:
        raise DelegateError(f"bosun sessions lists no window {window}, so there is nowhere to copy to")
    agent = agent_state.AGENTS.get(window_harness(window, entry))
    if agent is None or not agent.PROFILE.reads_worktrees_folder:
        raise DelegateError(refusal(agent.PROFILE.display_name if agent else "its agent's"))
    return folder


def readers() -> str:
    """The agents whose windows read their worktrees folder, by name: "Claude Code or Codex"."""
    names = [a.PROFILE.display_name for a in agent_state.AGENTS.values() if a.PROFILE.reads_worktrees_folder]
    return " or ".join(names)


def attach_files(paths: list[str], ids: list[str], window: str, directory: str | None = None) -> list[Path]:
    """The copies of <paths> made where <window> reads them without asking (in
    <directory>, else the folder bosun sessions lists for it): its worktrees folder (lib/delegate_attach.py).
    Refused for a window whose agent is not given that folder, which would stop to ask before it read one."""
    folder = readable_folder(
        window,
        directory,
        lambda name: (
            f"--attach: {name} windows are not given their worktrees folder, so {window} would stop to ask "
            "before it read the file; say where it is in the task's text instead"
        ),
    )
    try:
        return delegate_attach.attach(paths, folder, ids, state_dir(), os.environ)
    except delegate_attach.AttachError as error:
        raise DelegateError(str(error)) from error


def copies_for(
    ids: list[str], window: str, directory: str | None, paths: list[str], *, update: bool = False
) -> tuple[list[Path], list[Path]]:
    """What a hand-over (or with <update> an update) to <window> takes along: --attach's <paths>, and the
    photos sent from the phone with the items <ids> (lib/phone_photos.py). An item with photos is refused,
    before anything is copied, for a window whose agent cannot read them (the owner's choice,
    decision:task:2026-12-08/1amcsr/hv7645). The copies the task lists (a hand-over: every photo; an update:
    only those new to the window), and the copies this run made, which a hand-over not delivered takes
    back."""
    photos = phone_photos.of(state_dir(), ids)
    folder = ""
    if photos:
        folder = readable_folder(
            window,
            directory,
            lambda name: (
                f"{' '.join(ids)} has photos from the phone, and {name} windows are not given their "
                f"worktrees folder, so {window} could not read them; hand it to a {readers()} window"
            ),
        )
    made = attach_files(paths, ids, window, directory) if paths else []
    if not photos:
        return made, made
    try:
        placed = delegate_attach.place_photos(photos, folder, ids, state_dir())
    except delegate_attach.AttachError as error:
        delegate_attach.remove(made)
        raise DelegateError(str(error)) from error
    return made + (placed.made if update else placed.all), made + placed.made


def delivered(copies: list[Path], deliver: Callable[[], int]) -> int:
    """<deliver>'s exit code; the attachments' <copies> are removed again unless it delivered (0), so that a
    retry neither leaves them behind nor numbers its own (shot-2.png)."""
    code = 1
    try:
        code = deliver()
    finally:
        if code != 0:
            delegate_attach.remove(copies)
    return code


def can_use_subagents(args: argparse.Namespace) -> bool:
    """The preamble names Claude Code's Agent tool, which only an agent whose profile says `subagents`
    has; any other agent runs the task at its own settings. --print shows what the default agent gets."""
    target = args.window or args.start
    return window_has_subagents(target) if target else True


def window_has_subagents(window: str) -> bool:
    """Whether the agent of <window> has subagents (its profile's `subagents`), so a task can run in one."""
    agent = agent_state.AGENTS.get(window_harness(window))
    return agent is not None and agent.PROFILE.subagents


def hand_over(args: argparse.Namespace, chosen: list[Task], pack: str = "") -> int:
    """Print the task or send it to its target, at the task's model and effort."""
    model, effort = task_model_effort(chosen, args.model, args.effort)
    if args.new:
        # A window opened for this task starts at the task's model and effort.
        launch = [
            *(["--model", model] if model != SESSION else []),
            *(["--effort", effort] if effort in EFFORT_LEVELS else []),
        ]
        return send("--new", *launch, args.new[0], args.new[1], render(args, chosen, pack=pack))
    # A running (or resumed) session keeps its own settings; the task runs in a subagent, where it can.
    wants_own_settings = (model, effort) != (SESSION, SESSION)
    preamble = subagent_preamble(model, effort) if wants_own_settings and can_use_subagents(args) else ""
    task = render(args, chosen, preamble, pack=pack)
    if args.print:
        print(task)
        return 0
    return send(args.window, task) if args.window else send("--start", args.start, task)


def target_window(args: argparse.Namespace) -> str | None:
    """The window the task went to (None for --print)."""
    return str(args.window or args.start or (args.new[0] if args.new else "")) or None


def record_delegation(args: argparse.Namespace) -> None:
    """Record on each item which window now works on it. The task is already delivered, so a
    failure here is reported but does not fail the delegation (a retry would deliver it twice)."""
    window = target_window(args)
    if window is None:
        return
    # The header is kept so that a move (--update --window) can send the whole task again.
    header = [
        argument
        for name in ("link", "requester", "details")
        if getattr(args, name)
        for argument in (f"--{name}", getattr(args, name))
    ]
    for item_id in args.id:
        recorded = ledger(
            "record-delegation", item_id, "--window", window, "--task", args.types, "--ask", args.ask, *header
        )
        if recorded.returncode != 0:
            print(
                f"bosun delegate: delivered, but the ledger did not record the window for {item_id}: "
                f"{recorded.stderr.strip()}",
                file=sys.stderr,
            )
        elif STATE_CHANGE in recorded.stdout:
            # e.g. a task: accepted -> delegated
            print(recorded.stdout.strip())


# How the prompts this module renders open (a hand-over, an update, a moved task, the subagent
# preamble before any of them).
HANDOVER_OPENINGS = ("Ledger id", "Ledger item", "Update to ledger item", "Run this task in a subagent")
# The ledger ids a hand-over names, from the formats below (`render`'s header, `render_update`,
# the lead of a moved task); lib/impact_attribution.py reads them back from transcripts.
HANDOVER_IDS = (
    re.compile(r"^Ledger ids?: (?P<ids>.+)$", re.MULTILINE),
    re.compile(r"^Update to ledger item (?P<ids>\S+) \(the "),
    re.compile(r"^Ledger item (?P<ids>\S+) moves to this window", re.MULTILINE),
)
IDS_SEPARATOR = ", "


def handover_ids(text: str) -> list[str]:
    """The ledger ids a hand-over prompt names, in order; [] for any other prompt."""
    if not text.startswith(HANDOVER_OPENINGS):
        return []
    for pattern in HANDOVER_IDS:
        match = pattern.search(text)
        if match:
            return [i for i in match.group("ids").strip().split(IDS_SEPARATOR) if i]
    return []


def render_update(item_id: str, delegation: dict[str, str], details: str) -> str:
    return (
        f"Update to ledger item {item_id} (the {delegation['task']} task handed to this window at "
        f"{delegation['at']}):\n\n{details}\n\n"
        f"This adds to your task for {item_id}; the rest of that task still applies. If a subagent "
        f"is working on {item_id}, pass this update on to it. Report the outcome for {item_id} "
        "with `bosun ledger report` as the task says."
    )


def check_update_request(args: argparse.Namespace) -> None:
    others = [args.types, args.id, args.ask, args.link, args.requester, args.model, args.effort, args.again]
    if any(others) or args.new or args.start:
        raise DelegateError(
            "--update takes only --details, --attach, --window (to move the item there) and --print; "
            "the item's window comes from the ledger"
        )
    if args.attach and (args.print or args.update.startswith(ANSWERED_PREFIXES)):
        raise DelegateError(ATTACH_NEEDS_WINDOW)
    if not args.details and not args.update.startswith(ANSWERED_PREFIXES):
        raise DelegateError("--update needs the update text: --details '<text>' or --details - <<'EOF'")


def render_moved_task(item_id: str, delegation: dict[str, Any], details: str, window: str) -> str:
    """The whole task again, from what the ledger kept of the hand-over, led by the move and the
    update, for <window>, which has never seen it (in a subagent where its agent has them, as a
    hand-over). An item a window took on itself had no hand-over: it goes with the header, the lead
    and the shared rules, no type's rules."""
    direct = delegation["task"] == DIRECT_TASK
    chosen = [] if direct else chosen_types(delegation["task"], load_task_types())
    header = argparse.Namespace(
        id=[item_id],
        link=delegation.get("link"),
        requester=delegation.get("requester"),
        ask=delegation.get("ask") or f"(not recorded; see bosun ledger show {item_id})",
        details=delegation.get("details"),
        replay=replay_lines({item_id: item_if_known(item_id)}),
    )
    model, effort = task_model_effort(chosen, None, None) if chosen else (SESSION, SESSION)
    wants_own_settings = (model, effort) != (SESSION, SESSION)
    preamble = subagent_preamble(model, effort) if wants_own_settings and window_has_subagents(window) else ""
    began = "it was taken on" if direct else "its task was handed over"
    lead = (
        f"Ledger item {item_id} moves to this window from window {delegation['window']}, where "
        f"{began} at {delegation['at']}; that window is told to stop. First check "
        f"what was done there (bosun ledger show {item_id}: history, reports, notes; any "
        f"branch or PR) and continue from it.\n\nUpdate: {details}"
    )
    return render(header, chosen, preamble, lead)


def stop_notice(item_id: str, window: str) -> str:
    return (
        f"Ledger item {item_id} has moved to window {window}. Stop working on it here. If you made "
        f"progress, record where it stands: bosun ledger note {item_id} '<what is done; branch "
        "or PR>'. Do not report on it; the other window will."
    )


def move(args: argparse.Namespace, delegation: dict[str, Any], details: str) -> int:
    """Send the whole task to another window, then tell the old one to stop (best effort: a
    window is often moved away from because it is gone or stuck), and record the move."""
    item_id, old, new = args.update, delegation["window"], args.window
    if new == old:
        raise DelegateError(f"{item_id} is already delegated to {old}; drop --window to update it there")
    text = render_moved_task(item_id, delegation, details, new)
    if send(new, text) != 0:
        raise DelegateError(f"the task was not delivered to {new} (see above); {item_id} stays with {old}")
    told = send("--id", item_id, old, stop_notice(item_id, new)) == 0
    recorded = ledger(
        "record-move", item_id, "--window", new, "--text", details, *(["--notified"] if told else [])
    )
    print(recorded.stdout.strip() or recorded.stderr.strip())
    if not told:
        print(
            f"bosun delegate: window {old} was not told to stop (see above); check that it has, "
            f"or tell it: bosun send --id '{item_id}' {old} -",
            file=sys.stderr,
        )
    return 0


def update_target(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    """The delegation an update of args.update goes to, and what its text starts with. An item never handed
    over itself (a PR) goes by the open task whose work produced it (`ledger delegation --follow-produces`):
    args.update becomes that task's id, said on stderr, and the text names the item ("" otherwise). A move
    (--window) never follows that link: it would move the whole task, which may have produced other PRs."""
    follow = [] if args.window else ["--follow-produces"]
    found = ledger("delegation", args.update, *follow)
    if found.returncode != 0:
        raise DelegateError(found.stderr.strip().removeprefix("ledger: ") or f"no ledger item {args.update}")
    delegation: dict[str, Any] = json.loads(found.stdout)
    holder = str(delegation.get("id") or args.update)
    if holder == args.update:
        return delegation, ""
    print(
        f"note: {args.update} was never handed over; the update goes to {holder}, whose work produced it, in "
        f"window {delegation['window']}",
        file=sys.stderr,
    )
    about = f"About {args.update}, which {holder} produced:\n\n"
    args.update = holder
    return delegation, about


def send_update(args: argparse.Namespace) -> int:
    """Deliver an update to the window the item was delegated to (or move the item to --window),
    and record it (an item never handed over itself: update_target)."""
    check_update_request(args)
    if args.update.startswith(ANSWERED_PREFIXES):
        return send_reply(args)
    delegation, about = update_target(args)
    details = about + read_details(args.details)
    listed, copies = (
        ([], [])
        if args.print
        else copies_for([args.update], args.window or delegation["window"], None, args.attach, update=True)
    )
    if listed:
        details = f"{details}\n\n{delegate_attach.lines(listed)}"
    if args.window:
        return delivered(copies, lambda: move(args, delegation, details))
    return delivered(copies, lambda: deliver_update(args, delegation, details))


def deliver_update(args: argparse.Namespace, delegation: dict[str, str], details: str) -> int:
    """Send the update to the item's window and record it."""
    text = render_update(args.update, delegation, details)
    if args.print:
        print(text)
        return 0
    if send(delegation["window"], text) != 0:
        raise DelegateError(
            f"the update was not delivered (see above). {args.update} was handed to window "
            f"{delegation['window']} at {delegation['at']}; if that window is gone or runs another "
            "session, hand the task over again with bosun delegate <type> --id ..."
        )
    recorded = ledger("record-update", args.update, "--text", details)
    print(recorded.stdout.strip() or recorded.stderr.strip())
    return 0


def replied_outreach(outreach_id: str) -> dict[str, Any]:
    """The outreach item, which must have a reply, or the decision, which must have my answer; and a parent
    work item."""
    shown = ledger("show", outreach_id)
    if shown.returncode != 0:
        raise DelegateError(f"no ledger item {outreach_id}")
    item: dict[str, Any] = json.loads(shown.stdout)
    if decisions.is_decision(item) and item["state"] != decisions.DECIDED:
        raise DelegateError(
            f"{outreach_id} is {item['state']}; only a decision I answered is handed over (record my answer "
            f"first: bosun ledger decided '{outreach_id}' --choice ... --evidence 'user: ...')"
        )
    if not decisions.is_decision(item) and item["state"] != "replied":
        raise DelegateError(
            f"{outreach_id} is {item['state']}; only outreach with a reply is handed over "
            f"(record it first: bosun ledger replied '{outreach_id}' --evidence ... --summary ...)"
        )
    if not item["fields"].get("parent"):
        raise DelegateError(f"{outreach_id} belongs to no work item, so no window holds it; {TELL_ME}")
    return item


def render_reply(item: dict[str, Any]) -> str:
    """The reply (or my answer to a decision), from the ledger, for the window working on the parent."""
    if decisions.is_decision(item):
        return decisions.reply_text(item)
    fields = item["fields"]
    options = f"\nOptions were: {' | '.join(fields['options'])}" if fields.get("options") else ""
    return (
        f"Reply to {item['id']} ({fields['purpose']} by {fields['channel']} to {fields['to']}: "
        f"{fields['subject']}){options}\n"
        f"Reply: {fields['answer']} (reference: {fields['reply_ref']})\n"
        f"Continue the work on {fields['parent']} that waited on it."
    )


def send_reply(args: argparse.Namespace) -> int:
    """Hand an outreach reply to the window that holds its parent item, then mark it applied."""
    if args.window:
        raise DelegateError(
            "a reply goes to the window holding its parent; to move the parent, use --update <parent-id>"
        )
    item = replied_outreach(args.update)
    parent = item["fields"]["parent"]
    found = ledger("delegation", parent)
    if found.returncode != 0:
        reason = found.stderr.strip().removeprefix("ledger: ")
        raise DelegateError(f"no window holds {parent} ({reason}); {TELL_ME}")
    delegation = json.loads(found.stdout)
    text = render_reply(item) + (f"\n\n{read_details(args.details)}" if args.details else "")
    message = render_update(parent, delegation, text)
    if args.print:
        print(message)
        return 0
    if send(delegation["window"], message) != 0:
        raise DelegateError(
            f"the reply was not delivered to {delegation['window']} (see above); "
            f"{args.update} stays {item['state']}"
        )
    note = f"reply handed to window {delegation['window']} (update to {parent})"
    for done in (
        ledger("record-update", parent, "--text", text),
        ledger("transition", args.update, "applied", "--note", note),
    ):
        print(done.stdout.strip() or done.stderr.strip())
    return 0


def read_details(details: str) -> str:
    """--details as given, or from stdin for "-" (call it once: stdin is read to the end)."""
    if details != "-":
        return details
    text = sys.stdin.read().strip()
    if not text:
        raise DelegateError("--details - read nothing from stdin; pass the text in a quoted heredoc")
    return text


def attach_for(args: argparse.Namespace) -> tuple[list[Path], list[Path]]:
    """The copies of --attach's files and the items' photos for a hand-over, where its window reads them (none
    for --print): those the task lists, and those this run made."""
    window = target_window(args)
    if window is None or args.print:
        return [], []
    return copies_for(args.id, window, args.new[1] if args.new else None, args.attach)


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    types = load_task_types()
    if args.list:
        print(list_types(types, args.markdown))
        return 0
    if args.update:
        return send_update(args)
    chosen = chosen_types(args.types, types)
    check_request(args)
    if args.details:
        args.details = read_details(args.details)
    items = check_ids(args.id, chosen)
    args.replay = replay_lines(items)
    if target_window(args) and not args.again:
        check_not_awaiting(args.id)
    listed, copies = attach_for(args)
    args.attached = delegate_attach.lines(listed) if listed else ""
    code = delivered(copies, lambda: hand_over(args, chosen, brief_pack(items)))
    if code == 0:
        record_delegation(args)
    return code


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except DelegateError as error:
        print(f"bosun delegate: {error}", file=sys.stderr)
        sys.exit(1)
