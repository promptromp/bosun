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
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import approvals


SECTION = re.compile(r"needs your approval", re.IGNORECASE)
# A heading: a markdown heading, or a line that is only bold text (with a colon).
HEADING = re.compile(r"^\s{0,3}(?:#{1,6}\s|\*\*[^*]+\*\*:?\s*$|__[^_]+__:?\s*$)")
ENTRY = re.compile(r"^\s{0,3}(\d{1,3})[.)]\s+")
FENCED = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
MESSAGE = re.compile(r"\bslack\b|\bdm\b|\bdirect message\b|\be-?mail\b", re.IGNORECASE)
QUOTED = re.compile(r"\"[^\"\n]{8,}\"|\u201c[^\u201d\n]{8,}\u201d|^\s*>\s*\S", re.MULTILINE)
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
    start = next((i for i, line in enumerate(lines) if SECTION.search(line)), None)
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
    """Whether <entry> shows an outward call: a gated one in its code, or a message in quotation marks."""
    return bool(gated_code(entry, gated)) or bool(MESSAGE.search(entry.text) and QUOTED.search(entry.text))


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


def shows_another_command(entry: Entry, spec: Mapping[str, Any], gated: Gated) -> str | None:
    """A gated command <entry> shows that is not <spec>'s command (a run spec only); else None."""
    if spec.get("type") != approvals.RUN:
        return None
    command = approvals.normalize(str(spec.get("command", "")))
    return next((code for code in gated_code(entry, gated) if approvals.normalize(code) != command), None)


def entry_problem(entry: Entry, items: Mapping[str, Any], gated: Gated) -> Problem | None:
    """What is wrong with the outward <entry>: it names no ledger item, none of the items it names has a
    pending proposal with an action spec, or it shows another command than the proposal's; else None."""
    named = named_items(entry, items)
    if not named:
        return Problem(entry.number, "names no ledger item: name its id, and record its exact call")
    proposals = [(item_id, pending(items[item_id])) for item_id in named]
    recorded = [(item_id, proposal) for item_id, proposal in proposals if proposal]
    if not recorded:
        return Problem(entry.number, f"{named[0]} has no pending proposal: record its exact call")
    shown = [
        (item_id, proposal, shows_another_command(entry, proposal["spec"], gated))
        for item_id, proposal in recorded
    ]
    if any(other is None for _, _, other in shown):
        return None
    item_id, proposal, other = shown[0]
    what = f"shows `{other}`, but {item_id}'s proposal is `{proposal['spec'].get('command')}`"
    return Problem(entry.number, f"{what}: propose the call you showed, or show the recorded one")


def problems(reply: str, items: Mapping[str, Any], gated: Gated) -> list[Problem]:
    """What is wrong with the outward entries under Needs your approval in <reply> (entry_problem)."""
    found = (entry_problem(entry, items, gated) for entry in entries(reply) if is_outward(entry, gated))
    return [problem for problem in found if problem]


def mentions_plan(reply: str) -> bool:
    """Whether <reply> may hold a plan at all: a cheap look before the ledger is read."""
    return SECTION.search(reply) is not None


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
