"""The report `bosun phone report --json` prints for the phone relay (design: docs/design/phone-relay.md).

Pure: the Mac's facts in, the object the phone decodes out (phone/Tests/CodecTests/Fixtures/phone-report.json
is its sample). What is unknown is left out, never guessed, and the fields are only ever added to."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from agent_files import Ask
from phone_ids import (
    DEPLOYMENT_MAX,
    ask_id,
    clean_deployment,
    decision_id,
    notice_id,
    proposal_id,
    unlock_id,
)


CONTRACT = 1
STATUS_VERSION = 1
# A window's activity line: the phone clamps a Working row to two lines itself, so this only bounds it; a
# longer line is cut at a word boundary and ends with an ellipsis (doing_line), never inside a word.
DOING_MAX = 120
COMPOSE_VERSION = 2  # status.compose: 1 the phone's compose command (lib/phone_compose.py), 2 with photos
COMPOSED_MAX = 20  # the items composed on the phone the status sends, newest first
COMPOSED_TEXT_MAX = 600  # my words, and each thread line
COMPOSED_SUMMARY_MAX = 300
COMPOSED_CHILDREN_MAX = 10
COMPOSED_THREAD_MAX = 10  # the last lines, oldest first
ELLIPSIS = "\u2026"
HOLD_IDLE_SECONDS = 60  # an ask is sent once the Mac has been idle this long...
HOLD_WAIT_SECONDS = (
    120  # ...or, for an ask the phone can answer, once it has waited this long; an at-the-Mac ask
)
# (AT_MAC_CATEGORY) has no such cap: while the Mac is in use it is answered there (the owner, 2026-12-05)

PROPOSAL_KIND = "proposal"
# A permission whose command is too long for its body, sent whole in `command`: a kind a phone that cannot
# show it does not know, so it reads as a dialog (at the Mac); one that knows it shows all of it, scrollable,
# with Approve and Reject behind Face ID there only. Its category is ASK_AT_MAC, so no other surface offers
# them (docs/design/phone-relay.md, "Long commands").
COMMAND_KIND = "command"
PROPOSAL_TEXT_MAX = 600  # as a window ask's body (claude_prompts.BODY_CHARS)
PROPOSAL_CHANGE_MAX = 4000  # the full change, shown on tap (an iCloud record holds far more)
PROPOSAL_EFFECT = "Approve it at the Mac, in the orchestrator's window."
PROPOSAL_YES = "Approve"
PROPOSAL_NO = "Reject"
DECIDE_AUTH_CATEGORY = "ASK_DECIDE_AUTH"
TASK_EFFECT = "Approve accepts the task for bosun to hand over; Reject declines it, for good."
PLAN_EFFECT = (
    "Approve is your yes to this plan, which the orchestrator carries out (a message to other people or a "
    "gated outward call in it is still proposed to you on its own); Reject drops the proposal, and the task "
    "stays as it is."
)
CALL_EFFECT = "Approve lets bosun make exactly this call, once; Reject drops the proposal."
LEARNING_EFFECT = (
    "Approve is your yes: the orchestrator applies the change as the item says; "
    "Reject closes it, rejected from the phone."
)
AT_MAC_CATEGORY = "ASK_AT_MAC"
# An approved step that waits for the Mac to be unlocked (lib/unlock_watch.py): a dialog, which every phone
# shows as something only the Mac can do.
UNLOCK_KIND = "dialog"
UNLOCK_EFFECT = "Unlock the Mac: the orchestrator is then told at once, and hands the approved step over."
# An approval I typed in a window that waits for nothing (lib/misplaced_approval.py): a dialog too. It asks
# nothing, so no answer goes with it.
NOTICE_KIND = "dialog"
NOTICE_TITLE = "Approval in the wrong window"
# A decision (lib/decisions.py): a choice the phone already shows with its buttons, its recommended option
# starred when it has one, and my own words (voice or typed) for an answer of my own.
DECISION_KIND = "question"
DECISION_CATEGORY = "ASK_CHOICE_NOREC"
DECISION_RECOMMENDED_CATEGORY = "ASK_CHOICE"
DECISION_EFFECT = (
    "Your choice goes to the orchestrator, which passes it to the work that waits on it. "
    "It approves nothing: an action it leads to is still proposed to you."
)

_WORKING = frozenset({"busy", "shell"})
_CATEGORIES = {"permission": "ASK_DECIDE_AUTH", "dialog": "ASK_AT_MAC"}


@dataclass(frozen=True)
class WindowFacts:
    """One window's facts; every datetime is tz-aware (a naive one is taken as UTC)."""

    name: str
    agent: str
    version: str | None
    pid: int
    session: str
    status: str  # idle | busy | shell | waiting
    status_since: datetime | None
    item_title: str | None  # the window's active item
    ask: Ask | None


@dataclass(frozen=True)
class ExitFacts:
    """A window whose agent exited and left its shell (lib/agent_exit.py)."""

    window: str
    at: datetime
    words: str  # "agent exited 10:21 (status 0)"


@dataclass(frozen=True)
class ProposalFacts:
    """A pending proposal that needs you (approvals.needs_you), on an open ledger item. The texts are already
    redacted; every datetime is tz-aware (a naive one is taken as UTC)."""

    item_id: str
    title: str  # the item's title
    action: str  # the proposal's action line
    spec_hash: str | None  # approvals.spec_hash of its spec; None: it has no spec
    proposed_at: datetime
    failed_at: str | None = None  # when its approved call was made and failed, which puts it back to you
    answerable: bool = False  # the phone may approve or reject it (approvals.phone_answerable)
    # What the card says (phone_proposals.describe): the kind, its label for the title, the body that says
    # what Approve does and on which item, the full change shown on tap, and what each answer does.
    subject: str = "other"  # learning, merge, ready, task, plan or other
    label: str = ""  # the action the title leads with: "Merge PR", "Change bosun", ...; empty: "Proposal"
    subtitle: str = (
        ""  # what it is about: "GitHub PR · merge · acme/web#9", "Learning · bosun change · learn:..."
    )
    body: str = ""  # empty: the action line
    change: str = ""  # the full change, redacted, at most PROPOSAL_CHANGE_MAX
    effect: str = ""  # what Approve and Reject do, for an answerable one


@dataclass(frozen=True)
class DecisionFacts:
    """An open decision (lib/decisions.py): a choice only I can make. The texts are already redacted; every
    datetime is tz-aware (a naive one is taken as UTC)."""

    item_id: str
    subject: str
    options: tuple[str, ...]
    details: str
    parent: str  # the work item it belongs to, or ""
    parent_title: str
    opened_at: datetime  # when it was put to me (again)
    recommended: int | None = None  # the recommended option, 1-based (the phone's star)


@dataclass(frozen=True)
class UnlockFacts:
    """An approved step that waits for the Mac to be unlocked, locked ever since (lib/unlock_watch.py). The
    texts are already redacted."""

    item_id: str
    title: str  # the item's title
    said: str  # what `bosun context` says of it: "approved, waits for the Mac to be unlocked since ..."
    approved_at: datetime


@dataclass(frozen=True)
class NoticeFacts:
    """An approval I typed in a window that waits for nothing (lib/misplaced_approval.py)."""

    key: str  # the prompt's own, so that one prompt is one notice
    window: str  # where I typed it
    words: str  # the whole prompt
    count: int  # how many proposals and decisions waited then, and wait still
    at: datetime


@dataclass(frozen=True)
class ThreadFacts:
    """One line of a composed item's thread: the orchestrator's reply, or mine from the phone (redacted)."""

    at: datetime
    sender: str  # bosun | you
    text: str


@dataclass(frozen=True)
class ChildFacts:
    """What a composed item started: a spawned task, a PR it produces, its outreach, a decision."""

    item_id: str
    kind: str
    title: str
    state: str
    needs_you: bool
    url: str = ""


@dataclass(frozen=True)
class ComposedFacts:
    """An item I composed on the phone (lib/phone_compose.py), open or closed lately. The texts are already
    redacted; every datetime is tz-aware (a naive one is taken as UTC)."""

    item_id: str
    command: str  # the phone's Command record it came from
    title: str
    text: str  # my words
    state: str
    open: bool
    since: datetime
    updated: datetime
    hint: str = ""
    project: str = ""
    window: str = ""  # the window I hinted at
    working_in: str = ""  # the window it is delegated to, while it is
    summary: str = ""  # the last report's summary
    needs_you: bool = False
    children: tuple[ChildFacts, ...] = ()
    thread: tuple[ThreadFacts, ...] = ()


@dataclass(frozen=True)
class SettledFacts:
    """What settled a proposal or decision ask that left the report (`phone_settled`): the answer (a word
    such as Approved, or with `choice` the option or my own words), where (mac or phone) and when."""

    ask: str
    answer: str
    where: str
    at: datetime
    choice: bool = False


@dataclass(frozen=True)
class PhoneFacts:
    """The Mac's facts; every datetime is tz-aware (a naive one is taken as UTC)."""

    deployment: str | None  # BOSUN_DEPLOYMENT
    mac_name: str | None  # BOSUN_MAC_NAME
    bosun_version: str
    running: bool
    since: datetime | None
    schedule: Mapping[str, Any] | None  # days, start, awakeUntil, startAtLogin, as the phone names them
    wake_locked: bool | None
    update_available: str | None  # the newer version when one is known to be available; None: none or unknown
    idle_seconds: float | None  # the Mac's input idle time, None when unknown
    now: datetime
    windows: tuple[WindowFacts, ...]
    watch: tuple[str, ...]
    window: str = ""  # the orchestrator's window (BOSUN_ORCHESTRATOR), where a proposal is approved
    proposals: tuple[ProposalFacts, ...] = field(default=())
    decisions: tuple[DecisionFacts, ...] = field(default=())
    composed: tuple[ComposedFacts, ...] | None = None  # None: not read (the report leaves compose out)
    projects: tuple[str, ...] = ()  # what a compose may hint at: each repo window's folder name
    settled: tuple[SettledFacts, ...] | None = None  # None: not read (the report leaves `settled` out)
    exits: tuple[ExitFacts, ...] = ()
    unlocks: tuple[UnlockFacts, ...] = ()
    notices: tuple[NoticeFacts, ...] = ()


def _aware(moment: datetime) -> datetime:
    """Every datetime is meant to be tz-aware (they are compared); a naive one is taken as UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _time(moment: datetime) -> str:
    return _aware(moment).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _agents(windows: tuple[WindowFacts, ...]) -> list[dict[str, Any]]:
    """One entry per agent: the newest version it runs, its windows, and how many are below that."""
    out: list[dict[str, Any]] = []
    for agent in dict.fromkeys(w.agent for w in windows):
        own = [w for w in windows if w.agent == agent]
        versions = [w.version for w in own if w.version]
        entry: dict[str, Any] = {"agent": agent, "windows": len(own), "outdated": 0}
        if versions:
            newest = max(versions, key=_version_key)
            entry["version"] = newest
            entry["outdated"] = sum(1 for v in versions if _version_key(v) < _version_key(newest))
        out.append(entry)
    return out


def doing_line(text: str, limit: int = DOING_MAX) -> str:
    """<text> on one line (runs of whitespace as one space), at most <limit> characters: a longer one cut at
    the last word boundary that leaves room for the ellipsis, trailing punctuation dropped, then "…"; a
    single word longer than that is cut inside it, as nothing else would fit."""
    line = " ".join(text.split())
    if len(line) <= limit:
        return line
    head = line[: limit - len(ELLIPSIS) + 1]
    cut = head.rfind(" ")
    head = head[:cut] if cut > 0 else head[:-1]
    return head.rstrip(" ,;:.-\u2013\u2014") + ELLIPSIS


def _activity(window: WindowFacts, now: datetime) -> dict[str, Any]:
    state = "working" if window.status in _WORKING else "waiting" if window.status == "waiting" else "idle"
    doing = window.ask.title if state == "waiting" and window.ask else window.item_title
    entry: dict[str, Any] = {"window": window.name, "state": state}
    if doing:
        entry["doing"] = doing_line(doing)
    entry["since"] = _time(window.status_since or now)
    return entry


def _exited(gone: ExitFacts) -> dict[str, Any]:
    """In `activity` alone: a window with no agent takes no message, so `windows` leaves it out. A phone older
    than the state counts it as idle."""
    return {
        "window": gone.window,
        "state": "exited",
        "doing": doing_line(gone.words),
        "since": _time(gone.at),
    }


def _activities(facts: PhoneFacts) -> list[dict[str, Any]]:
    return [_activity(w, facts.now) for w in facts.windows] + [_exited(e) for e in facts.exits]


def _status(facts: PhoneFacts) -> dict[str, Any]:
    status: dict[str, Any] = {"version": STATUS_VERSION}
    name = (facts.mac_name or "").strip()
    if name:
        status["name"] = name[:DEPLOYMENT_MAX]
    if facts.bosun_version:  # an unknown version is left out, never sent empty
        status["bosunVersion"] = facts.bosun_version
    status["running"] = facts.running
    if facts.since:
        status["since"] = _time(facts.since)
    if facts.schedule is not None:
        status["schedule"] = dict(facts.schedule)
    status["windows"] = [w.name for w in facts.windows]
    status["agents"] = _agents(facts.windows)
    status["activity"] = _activities(facts)
    if facts.update_available:  # the phone decodes a String (phone/Shared/Codec/Macs.swift)
        status["updateAvailable"] = facts.update_available
    if facts.wake_locked is not None:
        status["wakeNeedsPassword"] = facts.wake_locked
    status.update(_compose_status(facts))
    status.update(_settled_status(facts))
    return status


def _settled_status(facts: PhoneFacts) -> dict[str, Any]:
    """What settled the proposals and decisions that left the report, when it was read."""
    return {} if facts.settled is None else {"settled": [_settled(one) for one in facts.settled]}


def _settled(one: SettledFacts) -> dict[str, Any]:
    """An ask's settling as the phone decodes it (phone/Shared/Codec/Macs.swift, `SettledAsk`)."""
    out: dict[str, Any] = {"ask": one.ask, "answer": one.answer, "where": one.where, "at": _time(one.at)}
    if one.choice:
        out["choice"] = True
    return out


def _compose_status(facts: PhoneFacts) -> dict[str, Any]:
    """What a compose needs: that this bosun takes one, what it may hint at, and what I composed."""
    if facts.composed is None:
        return {}
    return {
        "compose": COMPOSE_VERSION,
        "projects": sorted(set(facts.projects)),
        "items": [_composed(item) for item in facts.composed[:COMPOSED_MAX]],
    }


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + ELLIPSIS


def _child(child: ChildFacts) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": child.item_id,
        "kind": child.kind,
        "title": _cut(child.title, COMPOSED_SUMMARY_MAX),
        "state": child.state,
        "needsYou": child.needs_you,
    }
    if child.url:
        entry["url"] = child.url
    return entry


def _composed(item: ComposedFacts) -> dict[str, Any]:
    """An item I composed on the phone, as the phone's From you shows it (docs/design/phone-relay.md)."""
    entry: dict[str, Any] = {
        "id": item.item_id,
        "command": item.command,
        "title": _cut(item.title, COMPOSED_SUMMARY_MAX),
        "text": _cut(item.text, COMPOSED_TEXT_MAX),
        "state": item.state,
        "open": item.open,
        "needsYou": item.needs_you,
        "since": _time(item.since),
        "updated": _time(item.updated),
        "children": [_child(child) for child in item.children[:COMPOSED_CHILDREN_MAX]],
        "thread": [
            {"at": _time(line.at), "from": line.sender, "text": _cut(line.text, COMPOSED_TEXT_MAX)}
            for line in item.thread[-COMPOSED_THREAD_MAX:]
        ],
    }
    given = {
        "hint": item.hint,
        "project": item.project,
        "window": item.window,
        "workingIn": item.working_in,
        "summary": _cut(item.summary, COMPOSED_SUMMARY_MAX),
    }
    entry.update({key: value for key, value in given.items() if value})
    return entry


def _category(ask: Ask) -> str:
    if ask.kind == "question":
        return "ASK_CHOICE" if ask.recommended is not None else "ASK_CHOICE_NOREC"
    return _CATEGORIES.get(ask.kind, "ASK_AT_MAC")  # an unknown kind fails closed to a dialog


def _held(facts: PhoneFacts, since: datetime, category: str) -> bool:
    """Whether the ask waits for me to leave the Mac: no input for HOLD_IDLE_SECONDS sends it, and so does
    HOLD_WAIT_SECONDS of waiting, but only for an ask the phone can answer (an at-the-Mac one stays while the
    Mac is in use, since the phone could only say to go to the Mac). An unknown idle time holds nothing."""
    if facts.idle_seconds is None or facts.idle_seconds >= HOLD_IDLE_SECONDS:
        return False
    if category == AT_MAC_CATEGORY:
        return True
    return (_aware(facts.now) - _aware(since)).total_seconds() < HOLD_WAIT_SECONDS


def _hold(facts: PhoneFacts, since: datetime, category: str) -> dict[str, Any]:
    """`held`, and `heldUntil`: when a held ask's hold ends on its cap, so that the relay reports every 10 s
    only while a cap can end a hold, and right at its end; null for an at-the-Mac ask, whose hold ends only
    when the Mac goes idle, which the relay's 30 s report notices (docs/design/phone-relay.md)."""
    held = _held(facts, since, category)
    capped = held and category != AT_MAC_CATEGORY
    if not capped:
        return {"held": held, "heldUntil": None}
    end = since + timedelta(seconds=HOLD_WAIT_SECONDS)
    if end.microsecond:  # whole seconds, rounded up: never before the hold really ends
        end = end.replace(microsecond=0) + timedelta(seconds=1)
    return {"held": held, "heldUntil": _time(end)}


def window_ask_id(window: WindowFacts, ask: Ask) -> str:
    """The id the phone knows <window>'s <ask> by (lib/phone_ids.py)."""
    return ask_id(ask.key, window.pid, window.session, whole=bool(ask.command))


def _ask(facts: PhoneFacts, window: WindowFacts, ask: Ask) -> tuple[datetime, dict[str, Any]]:
    since = _aware(window.status_since or ask.started or facts.now)
    entry: dict[str, Any] = {
        "id": window_ask_id(window, ask),
        "window": window.name,
        "kind": COMMAND_KIND if ask.command else str(ask.kind),
        "title": ask.title,
        "body": ask.body,
        "options": list(ask.options),
    }
    if ask.yes is not None:
        entry["yes"] = ask.yes
    if ask.no is not None:
        entry["no"] = ask.no
    entry.update(
        recommended=ask.recommended,
        takesText=ask.takes_text,
        effect=ask.effect,
        category=_category(ask),
        variant="timeSensitive",
        since=_time(since),
        **_hold(facts, since, _category(ask)),
    )
    if ask.command:  # only an answerable one carries it (phone_live._at_the_mac drops it)
        # at the Mac by its category, so that no notification, Lock Screen card or Siri offers Approve on the
        # cut body; a phone that knows the kind answers it from the whole command's view only
        entry.update(command=ask.command, answerable=True, category=AT_MAC_CATEGORY)
    return since, entry


def _proposal(facts: PhoneFacts, proposal: ProposalFacts) -> tuple[datetime, dict[str, Any]]:
    """A proposal as an ask the phone shows at the Mac whatever its build: a kind it may not know, which it
    reads as a dialog, and the dialog's category (docs/design/phone-relay.md, "Proposals on the phone")."""
    since = _aware(proposal.proposed_at)
    action = proposal.action[:PROPOSAL_TEXT_MAX]
    entry: dict[str, Any] = {
        "id": proposal_ask_id(proposal),
        "window": facts.window or "orchestrator",
        "kind": PROPOSAL_KIND,
        "title": f"{proposal.label or 'Proposal'}: {proposal.title or proposal.item_id}"[:PROPOSAL_TEXT_MAX],
        "body": (proposal.body or action)[:PROPOSAL_TEXT_MAX],
        "options": [],
        "recommended": None,
        "takesText": False,
        "effect": PROPOSAL_EFFECT,
        "category": AT_MAC_CATEGORY,
        "variant": "active",
        "since": _time(since),
        "item": proposal.item_id,
        "action": action,
        "answerable": proposal.answerable,
        "proposalKind": proposal.subject,
        "subtitle": proposal.subtitle[:PROPOSAL_TEXT_MAX],
        "change": (proposal.change or proposal.action)[:PROPOSAL_CHANGE_MAX],
    }
    if proposal.answerable:  # step 2: Approve or Reject behind Face ID (bosun phone answer --choice)
        entry.update(
            yes=PROPOSAL_YES,
            no=PROPOSAL_NO,
            effect=proposal.effect or (CALL_EFFECT if proposal.spec_hash else TASK_EFFECT),
            category=DECIDE_AUTH_CATEGORY,
        )
    entry.update(_hold(facts, since, entry["category"]))
    if proposal.spec_hash:
        entry["specHash"] = proposal.spec_hash
    return since, entry


def proposal_ask_id(proposal: ProposalFacts) -> str:
    """The ask's id: another one whenever the proposal comes back to me (re-proposed, its text or spec
    changed, its approved call failed), since the phone keeps a closed id closed for a day; and another
    one for another text, since a task's acceptance has no spec and Approve on the phone answers the
    text it showed."""
    version = (
        _time(_aware(proposal.proposed_at)),
        proposal.spec_hash or "",
        proposal.failed_at or "",
        proposal.action,
    )
    return proposal_id(proposal.item_id, version)


def decision_ask_id(decision: DecisionFacts) -> str:
    """The ask's id: another one when the decision is put to me again, or its subject or options change."""
    return decision_id(decision.item_id, (_time(decision.opened_at), decision.subject, *decision.options))


def _decision(facts: PhoneFacts, decision: DecisionFacts) -> tuple[datetime, dict[str, Any]]:
    """A decision as a choice the phone answers with one of its options, or my own words
    (docs/design/phone-relay.md, "Decisions on the phone")."""
    since = _aware(decision.opened_at)
    category = DECISION_CATEGORY if decision.recommended is None else DECISION_RECOMMENDED_CATEGORY
    about = decision.parent_title or decision.parent
    body = decision.details or (f"For: {about}" if about else "")
    entry: dict[str, Any] = {
        "id": decision_ask_id(decision),
        "window": facts.window or "orchestrator",
        "kind": DECISION_KIND,
        "title": decision.subject[:PROPOSAL_TEXT_MAX],
        "body": body[:PROPOSAL_TEXT_MAX],
        "options": list(decision.options),
        "recommended": decision.recommended,
        "takesText": True,
        "effect": DECISION_EFFECT,
        "category": category,
        "variant": "active",
        "since": _time(since),
        "item": decision.item_id,
        "subtitle": (f"Decision · {about}" if about else "Decision")[:PROPOSAL_TEXT_MAX],
    }
    entry.update(_hold(facts, since, category))
    return since, entry


def _unlock(facts: PhoneFacts, unlock: UnlockFacts) -> tuple[datetime, dict[str, Any]]:
    """An approved step that needs the Mac unlocked, as an ask only the Mac can answer, once per approval:
    listed until the Mac is unlocked, so that its one notification goes once the Mac is left alone."""
    since = _aware(unlock.approved_at)
    entry: dict[str, Any] = {
        "id": unlock_id(unlock.item_id, _time(since)),
        "window": facts.window or "orchestrator",
        "kind": UNLOCK_KIND,
        "title": f"Unlock the Mac: {unlock.title or unlock.item_id}"[:PROPOSAL_TEXT_MAX],
        "body": unlock.said[:PROPOSAL_TEXT_MAX],
        "options": [],
        "recommended": None,
        "takesText": False,
        "effect": UNLOCK_EFFECT,
        "category": AT_MAC_CATEGORY,
        "variant": "active",
        "since": _time(since),
        "item": unlock.item_id,
        **_hold(facts, since, AT_MAC_CATEGORY),
    }
    return since, entry


def _notice(facts: PhoneFacts, notice: NoticeFacts) -> tuple[datetime, dict[str, Any]]:
    """An approval that landed in the wrong window, said once and at once: never held for the Mac being in
    use, since I have just typed there, thinking that I approved."""
    since = _aware(notice.at)
    many = f"{notice.count} items still wait: answer them"
    waits = f"{'1 item still waits: answer it' if notice.count == 1 else many} here or in the orchestrator."
    entry: dict[str, Any] = {
        "id": notice_id(notice.window, notice.key),
        "window": facts.window or "orchestrator",
        "kind": NOTICE_KIND,
        "title": NOTICE_TITLE,
        "body": f'Your "{notice.words}" went to the {notice.window} window and approved nothing. {waits}',
        "options": [],
        "recommended": None,
        "takesText": False,
        "effect": f"It approved nothing. {waits}",
        "category": AT_MAC_CATEGORY,
        "variant": "active",
        "since": _time(since),
        "held": False,
        "heldUntil": None,
    }
    return since, entry


def _asks(facts: PhoneFacts) -> list[dict[str, Any]]:
    found = [_ask(facts, w, w.ask) for w in facts.windows if w.ask is not None]
    found += [_proposal(facts, p) for p in facts.proposals]
    found += [_decision(facts, d) for d in facts.decisions]
    found += [_unlock(facts, u) for u in facts.unlocks]
    found += [_notice(facts, n) for n in facts.notices]
    # longest wait first, then by window and id: the same state is the same report, whatever the order
    return [entry for _, entry in sorted(found, key=lambda pair: (pair[0], pair[1]["window"], pair[1]["id"]))]


def report(facts: PhoneFacts) -> dict[str, Any]:
    ident = clean_deployment(facts.deployment or "")
    return {
        "contract": CONTRACT,
        "mac": {"id": ident, "name": ident, "status": _status(facts)},
        "asks": _asks(facts),
        "watch": list(facts.watch),
    }
