"""What a plan shows me for approval, checked against the ledger before the orchestrator's turn ends (pure).

The orchestrator lists the outward calls I am to approve under **Needs your approval**, numbered, each with
its ledger id and its exact action (orchestrator/policy.md, "Presenting a plan"), and every one of them must
already be a pending proposal with that exact call (`bosun ledger propose`). Twice on 2026-12-05 a plan
showed a call that was not recorded, so my yes to it could not count. `bosun guard --stop` (lib/guard.py), the
orchestrator's Stop hook with approvals on, reads the reply that ends the turn through `problems` and sends
the orchestrator back to record what is missing before it stops (docs/design/approvals.md).

An entry is outward when it shows a gated call (a code span that <gated> says is one: `gh pr merge ...`, an
MCP tool) or a message for Slack, a DM or an email in quotation marks or a block quote. Each such entry must
name a ledger item whose proposal is pending with an action spec; a gated command it shows must be that
proposal's command, whitespace aside. A Slack text it shows is not compared: a plan may shorten a long
message, and the approval is for the recorded text either way.

An entry that names only pending learning changes (`learn:` items, `bosun learn`) is no outward call: its
yes changes a memory note, a rule or the repo, and its text may quote commands (`gh api`, `git push`) as
what to avoid. On 2026-12-10 two check-ins ended explaining that instead of showing the report. A learning
change that leads to a message (outreach) is proposed again as its own `out:` item before anything is sent.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import approvals


# The heading itself: a line that is mostly the words (bold, a markdown heading, a colon, a count), not prose
# that mentions them.
SECTION = re.compile(r"^\s{0,3}(?:#{1,6}\s+)?[*_]{0,2}\s*needs your approval\b[^a-z\n]{0,24}$", re.IGNORECASE)
# A heading: a markdown heading, or a line that is only bold text (with a colon).
HEADING = re.compile(r"^\s{0,3}(?:#{1,6}\s|\*\*[^*]+\*\*:?\s*$|__[^_]+__:?\s*$)")
ENTRY = re.compile(r"^\s{0,3}(\d{1,3})[.)]\s+")
FENCED = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
# A message to send: Slack, a DM or an email, then a colon and its text in quotation marks or a block quote
# ('Slack DM to Dana: "Hi Dana, ..."'), looked for with ledger ids and links taken out (TOKEN).
MESSAGE = re.compile(
    r"\b(?:slack|dm|direct message|e-?mail)\b[^\n\"\u201c]{0,80}?:\s*(?:[\"\u201c]|\n\s*>)", re.IGNORECASE
)
TOKEN = re.compile(r"\b[a-z][\w+.-]*:[^\s`\"\u201c\u201d]+", re.IGNORECASE)
QUOTED = re.compile(r"\"([^\"\n]{8,})\"|\u201c([^\u201d\n]{8,})\u201d|^\s*>\s*(\S.*)$", re.MULTILINE)
ELLIPSIS = re.compile(r"\.{3}|\u2026")
MIN_SHOWN = 8
ID_EDGE = (r"(?<![\w:/#.-])", r"(?![\w/#-])")

Gated = Callable[[str], bool]


@dataclass(frozen=True)
class Entry:
    """A numbered entry under Needs your approval: its number and its text, continuation lines included."""

    number: str
    text: str

    @property
    def code(self) -> list[str]:
        """Its code: fenced blocks and inline spans, each stripped."""
        fenced = [block.strip() for block in FENCED.findall(self.text)]
        inline = [span.strip() for span in INLINE.findall(FENCED.sub(" ", self.text))]
        return [code for code in (*fenced, *inline) if code]


@dataclass(frozen=True)
class Problem:
    """What is wrong with an entry: its number, and what to do about it."""

    number: str
    what: str


def section(reply: str) -> list[str]:
    """The lines of <reply> under its Needs your approval heading, up to the next heading; [] without one."""
    lines = reply.splitlines()
    start = next((i for i, line in enumerate(lines) if SECTION.match(line)), None)
    if start is None:
        return []
    rest = lines[start + 1 :]
    end = next((i for i, line in enumerate(rest) if HEADING.match(line)), len(rest))
    return rest[:end]


def entries(reply: str) -> list[Entry]:
    """The numbered entries under Needs your approval in <reply>, each with the lines that follow it."""
    found: list[tuple[str, list[str]]] = []
    for line in section(reply):
        match = ENTRY.match(line)
        if match:
            found.append((match.group(1), [line[match.end() :]]))
        elif found:
            found[-1][1].append(line)
    return [Entry(number, "\n".join(lines).strip()) for number, lines in found]


def gated_code(entry: Entry, gated: Gated) -> list[str]:
    """The code of <entry> that is a gated outward call."""
    return [code for code in entry.code if gated(code)]


def is_outward(entry: Entry, gated: Gated) -> bool:
    """Whether <entry> shows an outward call: a gated one in its code, or a message to send (MESSAGE)."""
    return bool(gated_code(entry, gated)) or MESSAGE.search(TOKEN.sub(" ", entry.text)) is not None


def pending_learning(item: Mapping[str, Any]) -> bool:
    """Whether <item> is a learning change that waits on my yes (proposed, by `bosun learn`)."""
    return item.get("kind") == approvals.LEARNING_KIND and item.get("state") == "proposed"


def names_only_learning(entry: Entry, items: Mapping[str, Any]) -> bool:
    """Whether every ledger item <entry> names is a pending learning change, and it names one."""
    named = named_items(entry, items)
    return bool(named) and all(pending_learning(items[item_id]) for item_id in named)


def named_items(entry: Entry, items: Mapping[str, Any]) -> list[str]:
    """The ids of the ledger <items> that <entry> names, whole."""
    text = entry.text.replace("`", " ")
    return [
        item_id
        for item_id in items
        if item_id in text and re.search(ID_EDGE[0] + re.escape(item_id) + ID_EDGE[1], text)
    ]


def pending(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """<item>'s proposal while it waits on me or on bosun to make the call, with an action spec; else None."""
    proposal = item.get("proposal")
    if not proposal or not proposal.get("spec"):
        return None
    status = approvals.proposal_status(proposal)
    return dict(proposal) if status in (approvals.NEEDS_YOU, approvals.APPROVED_UNUSED) else None


def recorded_as(code: str, spec: Mapping[str, Any]) -> bool:
    """Whether the gated <code> a plan shows is <spec>'s call: its command (whitespace aside), or its tool."""
    if spec.get("type") == approvals.RUN:
        return approvals.normalize(code) == approvals.normalize(str(spec.get("command", "")))
    tool = approvals.tool_suffix(code.split(maxsplit=1)[0])
    return spec.get("type") == approvals.MCP and tool == spec.get("tool")


def shown_texts(entry: Entry) -> list[str]:
    """The message text <entry> shows (quoted or block-quoted), in pieces where it shortens it with an
    ellipsis, each piece of at least MIN_SHOWN characters, normalized."""
    quoted = (next(group for group in match.groups() if group) for match in QUOTED.finditer(entry.text))
    pieces = (approvals.normalize(piece) for text in quoted for piece in ELLIPSIS.split(text))
    return [piece for piece in pieces if len(piece) >= MIN_SHOWN]


def message_recorded(entry: Entry, specs: Iterable[Mapping[str, Any]]) -> bool:
    """Whether a message text <entry> shows is part of one of the Slack <specs>' text."""
    texts = [approvals.normalize(str(s.get("text", ""))) for s in specs if s.get("type") == approvals.SLACK]
    return any(piece in text for piece in shown_texts(entry) for text in texts)


def missing_call(entry: Entry, specs: list[Mapping[str, Any]], gated: Gated, named: bool) -> str | None:
    """What <entry> shows that none of <specs> is: a gated command or tool (by its code), or else its message;
    None when every call it shows is one of them. The message of an entry that names its item is not
    compared: a plan may shorten it, and the approval is for the recorded text."""
    codes = gated_code(entry, gated)
    if codes:
        return next((f"`{code}`" for code in codes if not any(recorded_as(code, s) for s in specs)), None)
    if named and any(s.get("type") == approvals.SLACK for s in specs):
        return None
    return None if message_recorded(entry, specs) else "its message"


def entry_problem(entry: Entry, items: Mapping[str, Any], gated: Gated) -> Problem | None:
    """What is wrong with the outward <entry>: what it shows is no pending proposal of the items it names, or,
    when it names none, of any item; else None."""
    named = named_items(entry, items)
    proposals = [pending(items[item_id]) for item_id in (named or items)]
    specs = [proposal["spec"] for proposal in proposals if proposal]
    missing = missing_call(entry, specs, gated, bool(named))
    if missing is None:
        return None
    where = f"a pending proposal of {', '.join(named)}" if named else "any pending proposal"
    return Problem(entry.number, f"{missing} is not {where}: record it on its item as shown")


def problems(reply: str, items: Mapping[str, Any], gated: Gated) -> list[Problem]:
    """What is wrong with the outward entries under Needs your approval in <reply> (entry_problem); an entry
    that names only pending learning changes offers no call to run, whatever commands it quotes."""
    outward = (e for e in entries(reply) if is_outward(e, gated) and not names_only_learning(e, items))
    found = (entry_problem(entry, items, gated) for entry in outward)
    return [problem for problem in found if problem]


def mentions_plan(reply: str) -> bool:
    """Whether <reply> may hold a plan at all: a cheap look before the ledger is read."""
    return "needs your approval" in reply.casefold()


def reason(found: Iterable[Problem]) -> str:
    """What the Stop hook tells the orchestrator when an outward entry is not recorded as shown."""
    lines = "; ".join(f"{problem.number}: {problem.what}" for problem in found)
    return (
        "bosun guard: under Needs your approval, an outward call must already be a pending proposal with its "
        f"exact call, or the user's yes cannot count for it. {lines}. Record each now with bosun ledger "
        "propose '<id>' --run '<the exact command>' (or --send slack ... --text -, or --tool <tool> "
        "--args-json -), exactly as you showed it, and send nothing else of the plan again: a yes to the "
        "plan you showed counts for a call recorded exactly as shown. If an entry is no outward call, say so "
        "in one line."
    )
