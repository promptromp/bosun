"""What waits on me, as my phone shows it (`bosun phone waiting`; design: docs/design/phone-relay.md,
"One list of what waits on me").

Pure over the ledger's items. phone_proposals.proposal_facts and phone_decisions.decision_facts make the
phone's asks from the ledger; this lists those very asks, one line each, so that the orchestrator's recap of
what waits on me (`bosun context`) comes from the phone's own list. Then what the ledger holds that the phone
leaves out on purpose (a proposal approved, pre-approved or approved once, a decision answered but not yet
applied), with why, so that a difference between the two is explained, not guessed at. A window waiting at a
prompt is on the phone too, but comes from the windows, not the ledger: `bosun context` lists their status.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import approvals
import console_ledger
import decisions
import phone_decisions
import phone_proposals
from phone_report import DecisionFacts, ProposalFacts, UnlockFacts


ON_PHONE = "On my phone now"
NOT_ON_PHONE = "In the ledger, not on my phone (on purpose)"
NOTHING = "nothing"


def proposal_line(proposal: ProposalFacts) -> str:
    where = "Approve on the phone" if proposal.answerable else "at the Mac"
    return (
        f"- {proposal.item_id}: {proposal.label or 'Proposal'}: {proposal.title or proposal.action} ({where})"
    )


def decision_line(decision: DecisionFacts) -> str:
    on = f" on {decision.parent}" if decision.parent else ""
    recommended = decision.options[decision.recommended - 1] if decision.recommended else None
    options = decisions.options_text(decision.options, recommended)
    return f"- {decision.item_id}{on}: {decision.subject} (options: {options})"


def unlock_line(unlock: UnlockFacts) -> str:
    return f"- {unlock.item_id}: Unlock the Mac: {unlock.title} ({unlock.said})"


def held_back(item: Mapping[str, Any], shown: set[str], book: Mapping[str, Any] | None = None) -> str | None:
    """Why the ledger's proposal or decision on <item> is not on the phone; None when it is, or has none."""
    item_id = str(item.get("id") or "")
    if item_id in shown or not console_ledger.item_open(dict(item)):
        return None
    if decisions.is_decision(item):
        if item.get("state") == decisions.DECIDED:
            return f"decided ({(item.get('fields') or {}).get('answer')}), not yet applied"
        return "its options do not fit on the phone" if item.get("state") == decisions.OPEN else None
    if not item.get("proposal"):
        return None
    return approvals.label_now(dict(item), items=book)


def left_out_lines(items: Sequence[Mapping[str, Any]], shown: set[str]) -> list[str]:
    """What the ledger holds that the phone leaves out (held_back), with why."""
    book = {str(item["id"]): dict(item) for item in items if item.get("id")}
    whys = ((item, held_back(item, shown, book)) for item in items)
    return [f"- {item.get('id')}: {why}" for item, why in whys if why is not None]


def lines(items: Sequence[Mapping[str, Any]], unlocks: Sequence[UnlockFacts] = ()) -> list[str]:
    """The phone's asks from the ledger, with the steps it says to unlock the Mac for (<unlocks>), then
    what the ledger holds that the phone leaves out, with why."""
    proposals = phone_proposals.proposal_facts(items)
    asked = phone_decisions.decision_facts(items)
    shown = {p.item_id for p in proposals} | {d.item_id for d in asked} | {u.item_id for u in unlocks}
    on_phone = [
        *(proposal_line(p) for p in proposals),
        *(decision_line(d) for d in asked),
        *(unlock_line(u) for u in unlocks),
    ]
    left_out = left_out_lines(items, shown)
    return [
        f"{ON_PHONE} ({len(on_phone)}):" if on_phone else f"{ON_PHONE}: {NOTHING}",
        *on_phone,
        *([f"{NOT_ON_PHONE} ({len(left_out)}):", *left_out] if left_out else []),
    ]
