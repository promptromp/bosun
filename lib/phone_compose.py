"""Compose on the phone: new work I send bosun from the phone, filed in the ledger by bosun itself (design:
docs/design/phone-relay.md, "Compose on the phone").

Only the relay runs it, as `bosun phone compose --command <record> --json [--late]`, the phone's arguments as
a JSON object on standard input (the orchestrator's guard refuses it: PHONE_ONLY, lib/guard.py). Under the
ledger's write lock it files a `task:` item with my words as its ask and a `phone-compose` history entry
(local, as a `phone-note`: the words, `via: phone`, the command record, and the hint, project and window I
gave). On time the task is accepted in the same write: Send behind Face ID is my yes, its evidence the fixed
PHONE_COMPOSE_NOTE, never the words. With --late (the relay's, from iCloud's own time: claimed an hour or more
after I sent it) it stays proposed, with a proposal to accept it that reaches the phone as a task card. A
compose with `item` is a reply on an item I composed: a `phone-note` there, never an approval. A retry of the
same command record files nothing again. Then the orchestrator hears of it: a `phone-answer` event, or with
events off a phone message to its window.

Exits: 0 filed or noted (also a retry: "repeat"); 1 the ledger takes no writes now; 2 usage (no JSON object,
an unknown key, a bad hint or name); 3 the reply's item is gone or was not composed on the phone; 4 the words
refused. It prints one JSON object on every exit."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import approvals
import decisions
import ledger
import lineage
import redact
from activity import phone_message_problem
from phone_proposals import EVENT
from phone_report import ChildFacts, ComposedFacts, ThreadFacts
from update_gate import WriteRefused


COMPOSE_EVENT = ledger.COMPOSE_EVENT  # a composed task's entry: local (ledger_changes.LOCAL_HISTORY_EVENTS)
NOTE_EVENT = "phone-note"  # a reply on it, as Other… on a proposal is (lib/phone_notes.py)
HINTS = ("task", "question", "reach-out", "note")
KEYS = frozenset({"text", "hint", "project", "window", "item"})
NAME_MAX = 100
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/@+-]*")
TASK_ID = re.compile(r"task:\d{4}-\d{2}-\d{2}/[a-z0-9]+")
COMMAND = re.compile(r"cmd-[A-Za-z0-9-]{1,80}")
TITLE_MAX = 80
ELLIPSIS = "…"
# A phone message's limit (`bosun send`), so that the line sent with events off fits too: the words cut to
# this, the whole of them being the task's ask.
MESSAGE_MAX = 2000
LINE_ROOM = 300
ACCEPTED, PROPOSED, NOTED = "accepted", "proposed", "noted"
OK, NOT_LOCKED, USAGE, GONE, REFUSED = 0, 1, 2, 3, 4
NOT_APPROVAL = "a note, not an approval"

# Runs `bosun send --no-item <window> -` with the text as the relay's; whether send took it.
Deliver = Callable[[str, str], bool]


@dataclass(frozen=True)
class Compose:
    """What the phone sent: my words, and the command record that carried them."""

    text: str
    command: str
    hint: str = ""
    project: str = ""
    window: str = ""
    item: str = ""  # a reply on this item
    late: bool = False


@dataclass(frozen=True)
class Result:
    exit: int
    item: str | None = None
    state: str | None = None
    repeat: bool = False
    error: str | None = None

    def json(self) -> dict[str, Any]:
        return {
            "exit": self.exit,
            "item": self.item,
            "state": self.state,
            "repeat": self.repeat,
            "error": self.error,
        }


class _Done(Exception):
    """The write ends with <result>, nothing recorded (a retry, or an item that is gone)."""

    def __init__(self, result: Result) -> None:
        super().__init__(result.error)
        self.result = result


def usage(error: str) -> Result:
    return Result(USAGE, error=error)


# ---- the arguments -----------------------------------------------------------------------------------------


def _options(argv: Sequence[str]) -> tuple[str, bool] | Result:
    """--command <record> and --late (--json is accepted: the output is always JSON)."""
    command, late, rest = "", False, list(argv)
    while rest:
        arg = rest.pop(0)
        if arg == "--command" and rest:
            command = rest.pop(0)
        elif arg == "--late":
            late = True
        elif arg != "--json":
            return usage(f"unknown argument {arg}")
    if not COMMAND.fullmatch(command):
        return usage("--command needs the phone's command record (cmd-<id>)")
    return command, late


def _name_problem(key: str, value: str) -> str | None:
    if len(value) > NAME_MAX or not NAME.fullmatch(value):
        return f"{key} must be a name of at most {NAME_MAX} characters, as the Mac lists them"
    return None


def _field_problem(given: Mapping[str, str]) -> str | None:
    if given.get("hint") and given["hint"] not in HINTS:
        return f"hint must be one of {', '.join(HINTS)}"
    for key in ("project", "window"):
        if given.get(key) and (why := _name_problem(key, given[key])):
            return why
    if given.get("item"):
        if not TASK_ID.fullmatch(given["item"]):
            return "item must be a task id (task:<day>/<id>)"
        if extra := sorted(set(given) - {"item", "text"}):
            return f"a reply takes only item and text, not {extra[0]}"
    return None


def _given(raw: str) -> dict[str, str] | Result:
    try:
        given = json.loads(raw)
    except ValueError:
        return usage("the input is not JSON")
    if not isinstance(given, dict) or not all(isinstance(v, str) for v in given.values()):
        return usage("the input must be a JSON object of strings")
    if unknown := sorted(set(given) - KEYS):
        return usage(f"compose takes text, hint, project, window and item, not {unknown[0]}")
    if why := _field_problem(given):
        return usage(why)
    return given


def parse(argv: Sequence[str], raw: str) -> Compose | Result:
    """The compose the relay passed, or the usage error (exit 2)."""
    options = _options(argv)
    if isinstance(options, Result):
        return options
    given = _given(raw)
    if isinstance(given, Result):
        return given
    command, late = options
    fields = {key: given.get(key, "") for key in ("hint", "project", "window", "item")}
    return Compose(text=given.get("text", ""), command=command, late=late, **fields)


# ---- the item ----------------------------------------------------------------------------------------------


def title_of(text: str) -> str:
    """The task's first title: the text's first line that says something, cut at a word to TITLE_MAX (the
    orchestrator retitles it when it triages the item)."""
    line = next((" ".join(part.split()) for part in text.splitlines() if part.strip()), "")
    if len(line) <= TITLE_MAX:
        return line
    head = line[: TITLE_MAX - 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else head
    return cut.rstrip(" ,;:.-") + ELLIPSIS


def _earlier(items: Mapping[str, Any], command: str) -> Result | None:
    """What this very command record filed already (the relay retrying), as the first time answered."""
    for item in items.values():
        if not isinstance(item, dict):
            continue
        for entry in item.get("history") or []:
            if entry.get("command") != command or entry.get("event") not in (COMPOSE_EVENT, NOTE_EVENT):
                continue
            state = str(entry.get("filed") or NOTED)
            return Result(OK, item=str(item["id"]), state=state, repeat=True)
    return None


def composed(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """The `phone-compose` entry of an item I composed on the phone, else None."""
    return next((e for e in item.get("history") or [] if e.get("event") == COMPOSE_EVENT), None)


def _extras(compose: Compose) -> dict[str, str]:
    given = {"hint": compose.hint, "project": compose.project, "window": compose.window}
    return {key: value for key, value in given.items() if value}


def _late_action(title: str) -> str:
    return f"Accept the task you sent from the phone (it reached the Mac late): {title}"


def _file(book: ledger.Ledger, compose: Compose) -> Result:
    items = book["items"]
    task_id = ledger.next_task_id(items)
    title = title_of(compose.text)
    via = f"{ledger.USER_EVIDENCE} {ledger.PHONE_COMPOSE_NOTE}"
    item = ledger.fresh_item(task_id, ledger.TASK_KIND, title, "", {"ask": compose.text, "via": via})
    items[task_id] = item
    state = PROPOSED if compose.late else ACCEPTED
    ledger.record(
        item,
        COMPOSE_EVENT,
        redact.redact(compose.text),
        via=approvals.PHONE_VIA,
        command=compose.command,
        filed=state,
        **_extras(compose),
    )
    if compose.late:
        ledger.set_proposal(item, _late_action(title), None)
    else:
        ledger.transition_item(item, ACCEPTED, ledger.PHONE_COMPOSE_NOTE, via, {}, via=approvals.PHONE_VIA)
    return Result(OK, item=task_id, state=state)


def _reply(book: ledger.Ledger, compose: Compose) -> Result:
    item = book["items"].get(compose.item)
    if not isinstance(item, dict) or composed(item) is None:
        why = f"{compose.item} is gone, or is not an item you sent from the phone"
        raise _Done(Result(GONE, item=compose.item, error=why))
    ledger.record(
        item,
        NOTE_EVENT,
        redact.redact(compose.text),
        via=approvals.PHONE_VIA,
        command=compose.command,
        about="reply",
    )
    return Result(OK, item=compose.item, state=NOTED)


def _write(book: ledger.Ledger, compose: Compose) -> Result:
    earlier = _earlier(book["items"], compose.command)
    if earlier is not None:
        raise _Done(earlier)
    return _reply(book, compose) if compose.item else _file(book, compose)


# ---- telling the orchestrator ------------------------------------------------------------------------------


def summary(compose: Compose, result: Result) -> str:
    """The event's summary: what I sent and what bosun made of it, starting at its verb as every phone
    answer's does (the event's line, and the message with events off, say "you" before it)."""
    if compose.item:
        return f"replied on the phone about {compose.item} ({NOT_APPROVAL}):"
    hints = "; ".join(f"{key} {value}" for key, value in _extras(compose).items())
    accepted = "accepted on the phone" if result.state == ACCEPTED else "proposed: it reached the Mac late"
    return f"sent from the phone ({result.item}, {accepted}{'; ' + hints if hints else ''}):"


def message(compose: Compose, result: Result, text: str) -> str:
    """The phone message the orchestrator gets with events off: the event's line, the words cut to fit
    (the whole of them are the task's ask)."""
    room = MESSAGE_MAX - LINE_ROOM
    shown = text if len(text) <= room else text[: room - 1] + ELLIPSIS
    return f"From the phone, you {summary(compose, result)} {shown}"


def _tell(compose: Compose, result: Result, env: Mapping[str, str], deliver: Deliver) -> None:
    window = env.get("BOSUN_ORCHESTRATOR") or ""
    text = redact.redact(compose.text)
    if env.get("BOSUN_EVENTS_ENABLED") == "1":
        ledger.emit(EVENT, result.item or "", window=window, summary=summary(compose, result), detail=text)
    elif window:
        deliver(window, message(compose, result, text))  # the item stands either way


def write(state_dir: Path, compose: Compose, env: Mapping[str, str], deliver: Deliver) -> Result:
    """The compose recorded in the ledger at <state_dir>, then the orchestrator told of it."""
    if why := phone_message_problem(compose.text):
        return Result(REFUSED, item=compose.item or None, error=why)
    ledger.configure(state_dir, events_enabled=env.get("BOSUN_EVENTS_ENABLED") == "1")
    ledger.configure_command("phone compose")
    try:
        with ledger.locked_ledger(write=True) as book:
            result = _write(book, compose)
    except _Done as done:
        return done.result
    except WriteRefused as refused:
        return Result(NOT_LOCKED, error=f"the ledger takes no writes now ({refused})")
    _tell(compose, result, env, deliver)
    return result


def main(argv: Sequence[str], raw: str, env: Mapping[str, str], deliver: Deliver) -> Result:
    """`bosun phone compose`: its arguments and standard input, then the write."""
    compose = parse(argv, raw)
    if isinstance(compose, Result):
        return compose
    return write(Path(env["BOSUN_STATE_DIR"]), compose, env, deliver)


# ---- what the report sends: the items I composed -----------------------------------------------------------

RECENT = timedelta(hours=24)  # a closed item stays in From you this long, then it is History's


def _moment(text: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _thread(item: Mapping[str, Any]) -> tuple[ThreadFacts, ...]:
    """The orchestrator's replies and mine, in the order they came."""
    lines = []
    for entry in item.get("history") or []:
        sender = {ledger.REPLY_EVENT: "bosun", NOTE_EVENT: "you"}.get(str(entry.get("event")))
        at = _moment(entry.get("at"))
        if sender and at:
            lines.append(ThreadFacts(at, sender, redact.redact(str(entry.get("note") or ""))))
    return tuple(lines)


def _decisions_on(items: Mapping[str, Any], item_id: str) -> list[dict[str, Any]]:
    """The open decisions put to me about <item_id>."""
    return [
        item
        for item in items.values()
        if isinstance(item, dict)
        and item.get("kind") == decisions.KIND
        and (item.get("fields") or {}).get("parent") == item_id
        and ledger.is_open(item)
    ]


def _waits_on_me(items: Mapping[str, Any], item: Mapping[str, Any]) -> bool:
    return approvals.needs_you_now(dict(item)) or bool(_decisions_on(items, str(item.get("id"))))


def _children(items: Mapping[str, Any], index: lineage.Index, item_id: str) -> tuple[ChildFacts, ...]:
    found = [child_id for child_id, _ in lineage.downs(index, item_id)]
    found += [str(d["id"]) for d in _decisions_on(items, item_id)]
    children = []
    for child_id in dict.fromkeys(found):
        child = items.get(child_id)
        if isinstance(child, dict):
            children.append(
                ChildFacts(
                    item_id=child_id,
                    kind=_text(child, "kind"),
                    title=redact.redact(_text(child, "title")),
                    state=_text(child, "state"),
                    needs_you=_waits_on_me(items, child),
                    url=_text(child, "url"),
                )
            )
    return tuple(children)


def _text(mapping: object, key: str) -> str:
    """<mapping>[<key>] as text; "" when it is missing, empty or <mapping> is no mapping."""
    return str(mapping.get(key) or "") if isinstance(mapping, Mapping) else ""


def _facts(
    items: Mapping[str, Any], index: lineage.Index, item: Mapping[str, Any], entry: Mapping[str, Any]
) -> ComposedFacts:
    item_id = str(item["id"])
    since = _moment(item.get("created_at")) or datetime.now(UTC)
    children = _children(items, index, item_id)
    is_open = ledger.is_open(dict(item))
    return ComposedFacts(
        item_id=item_id,
        command=_text(entry, "command"),
        title=redact.redact(_text(item, "title")),
        text=redact.redact(_text(item.get("fields"), "ask") or _text(entry, "note")),
        state=_text(item, "state"),
        open=is_open,
        since=since,
        updated=_moment(item.get("updated_at")) or since,
        hint=_text(entry, "hint"),
        project=_text(entry, "project"),
        window=_text(entry, "window"),
        working_in=_text(item.get("delegation"), "window") if is_open else "",
        summary=redact.redact(_text(item.get("report"), "summary")),
        needs_you=_waits_on_me(items, item) or any(child.needs_you for child in children),
        children=children,
        thread=_thread(item),
    )


def composed_facts(listed: Sequence[Mapping[str, Any]], now: datetime) -> tuple[ComposedFacts, ...]:
    """The items I composed on the phone that From you shows: open, or closed in the last RECENT; newest
    first."""
    items = {str(item["id"]): dict(item) for item in listed if item.get("id")}
    index = lineage.Index.of(items)
    found = []
    for item in items.values():
        if not isinstance(item, dict) or not item.get("id") or (entry := composed(item)) is None:
            continue
        facts = _facts(items, index, item, entry)
        if facts.open or now - facts.updated <= RECENT:
            found.append(facts)
    return tuple(sorted(found, key=lambda f: (f.since, f.item_id), reverse=True))
