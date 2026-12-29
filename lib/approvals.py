"""Approvals for the orchestrator's outward actions (design: docs/design/approvals.md).

Pure functions over the ledger's items, a tool call and what I said in the session; lib/ledger.py
stores proposals and approvals, lib/guard.py runs the checks as hooks.

- A proposal may carry an action spec: the exact outward call it stands for. `slack` (channel,
  thread, text), `run` (an exact shell command) or `mcp` (a tool and its arguments). A call matches
  a spec only exactly: the same channel, thread and text (whitespace-normalized), the same command
  string, the same tool and arguments.
- An approval (`ledger approve <id> --quote '<my words>'`) is good for one call, and only while
  the quote is my words in a prompt I typed (or sent by Remote Control; never a relay message from the
  phone app) in the calling session, between
  the proposal and the approval (approval_quote_in, QUOTE_RULE): all of a prompt, or at least
  MIN_QUOTE_CHARS of its whole words, outside quotation marks. Whether they say yes is the orchestrator's
  judgment (orchestrator/policy.md). Text bosun pasted, other
  sessions' messages, tool results and context summaries never count.
- Standing classes (BOSUN_STANDING_CLASSES) allow routine PR traffic without a chat approval,
  under the conditions in STANDING_CLASSES below.
- After the call (PostToolUse / PostToolUseFailure): which used approval the call carried out, and
  whether it succeeded; and where a proposal stands for me (`proposal_status`): waiting on my
  approval, approved and not yet made, or made.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import activity
import approval_words
import ci_infra
import claude_state
import no_ci
from approval_words import QUOTE_RULE, approval_quote_in


Item = dict[str, Any]
SLACK = "slack"
RUN = "run"
MCP = "mcp"
SPEC_TYPES = (SLACK, RUN, MCP)
SLACK_SEND_TOOL = "slack_send_message"
HASH_LENGTH = 16
# A prompt counts for an approval recorded up to this long after it (clock skew, a slow turn).
APPROVAL_GRACE = timedelta(minutes=2)

# ---- action specs ----------------------------------------------------------------------------

# Text as compared: runs of whitespace (newlines too) as one space, trimmed.
normalize = approval_words.normalize


def tool_suffix(tool_name: str) -> str:
    """The tool part of mcp__<server>__<tool> (the same tool under any server name)."""
    return tool_name.rsplit("__", maxsplit=1)[-1]


def slack_spec(channel: str, text: str, thread: str = "") -> dict[str, str]:
    return {"type": SLACK, "channel": channel.strip(), "thread": (thread or "").strip(), "text": text}


def run_spec(command: str) -> dict[str, str]:
    return {"type": RUN, "command": command.strip()}


def mcp_spec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"type": MCP, "tool": tool_suffix(tool.strip()), "args": args}


def spec_hash(spec: dict[str, Any]) -> str:
    """What an approval is tied to: the spec as compared (normalized Slack text)."""
    canonical = dict(spec, text=normalize(spec["text"])) if spec.get("type") == SLACK else spec
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()[:HASH_LENGTH]


def describe(spec: dict[str, Any]) -> str:
    """The proposal's action line for a spec given without one."""
    if spec["type"] == SLACK:
        where = f"thread {spec['thread']} in {spec['channel']}" if spec["thread"] else spec["channel"]
        return f"Slack message to {where}: {spec['text']}"
    if spec["type"] == RUN:
        return f"run: {spec['command']}"
    return f"{spec['tool']} {json.dumps(spec['args'], sort_keys=True)}"


def slack_call(tool_name: str) -> bool:
    return tool_name.startswith("mcp__") and tool_suffix(tool_name) == SLACK_SEND_TOOL


def slack_matches(spec: dict[str, Any], tool_name: str, tool_input: dict[str, Any]) -> bool:
    return (
        slack_call(tool_name)
        and not tool_input.get("reply_broadcast")
        and str(tool_input.get("channel_id", "")).strip() == spec["channel"]
        and str(tool_input.get("thread_ts") or "").strip() == spec["thread"]
        and normalize(str(tool_input.get("message", ""))) == normalize(spec["text"])
    )


def run_matches(spec: dict[str, Any], tool_name: str, tool_input: dict[str, Any]) -> bool:
    return tool_name == "Bash" and str(tool_input.get("command", "")).strip() == spec["command"]


def mcp_matches(spec: dict[str, Any], tool_name: str, tool_input: dict[str, Any]) -> bool:
    return (
        tool_name.startswith("mcp__")
        and tool_suffix(tool_name) == spec["tool"]
        and tool_input == spec["args"]
    )


MATCHERS: dict[str, Callable[[dict[str, Any], str, dict[str, Any]], bool]] = {
    SLACK: slack_matches,
    RUN: run_matches,
    MCP: mcp_matches,
}


def call_matches(spec: dict[str, Any], tool_name: str, tool_input: dict[str, Any]) -> bool:
    """Whether a tool call is exactly the action <spec> stands for."""
    matcher = MATCHERS.get(str(spec.get("type")))
    return bool(matcher and matcher(spec, tool_name, tool_input))


# ---- my words in the session ------------------------------------------------------------------


@dataclass(frozen=True)
class Speaker:
    """How to tell my prompts in the orchestrator's transcript from everything else: what
    bosun pasted there (hashes, `bosun send`), its drain prompt, and what I sent from the phone through
    the relay (hashes, events' phone list: mine, but never a quote); and <since>, how far back a prompt
    can be told apart from those lists at all (events.CLASSIFIED_HOURS: an older one may have lost its
    entry, so it is never a quote unless the approval was checked when recorded; None: no limit)."""

    pasted: frozenset[str] = frozenset()
    drain_prompt: str = ""
    phone: frozenset[str] = frozenset()
    since: datetime | None = None


def is_genuine(text: str, speaker: Speaker) -> bool:
    """A prompt I typed (also by Claude Code's Remote Control, whose prompts are ordinary user turns):
    not pasted by bosun ([bosun ...], "Ledger item", check-in and drain prompts, slash commands), not
    injected (`activity.is_injected`), and not a message from the phone through the relay, which is mine
    but never genuine (activity.who_said must say "you")."""
    who = activity.who_said(
        text, pasted=speaker.pasted, phone=speaker.phone, drain_prompt=speaker.drain_prompt
    )
    return who == "you"


PromptSource = Callable[[datetime], list[claude_state.Prompt]]


def transcript_prompts(transcript: str) -> PromptSource:
    """The prompts delivered to the session of <transcript> since a time (read once, lazily)."""
    cache: dict[str, list[claude_state.Prompt]] = {}

    def since(moment: datetime) -> list[claude_state.Prompt]:
        if "all" not in cache:
            path = Path(transcript) if transcript else None
            cache["all"] = claude_state.delivered_prompts(path) if path and path.is_file() else []
        return [p for p in cache["all"] if p.at >= moment]

    return since


ReplySource = Callable[[], list[claude_state.Reply]]


def transcript_replies(transcript: str) -> ReplySource:
    """The replies of the session of <transcript> (claude_state.reply_texts; read once, lazily)."""
    cache: dict[str, list[claude_state.Reply]] = {}

    def replies() -> list[claude_state.Reply]:
        if "all" not in cache:
            path = Path(transcript) if transcript else None
            cache["all"] = claude_state.reply_texts(path) if path and path.is_file() else []
        return cache["all"]

    return replies


# A yes given to a plan whose proposal was recorded only after it (the plan was shown first) counts when the
# proposal came this soon after the yes, and nothing else came in between (answer_to_plan).
LATE_RECORD = timedelta(minutes=30)
# The action stands whole in the plan: nothing but a space, a quotation mark or a backtick before it, and
# nothing but those or punctuation after it (`touch a.txt-other` does not show `touch a.txt`).
ACTION_EDGE = (r"(?<![^\s`'\"*])", r"(?![^\s`'\"*.,;:!?)])")
QUOTE_MARKS = re.compile(r"^\s*>\s?", re.MULTILINE)
# What the history says once a yes was spent on an item (ledger approve, the guard's use of it, a standing
# class): a later proposal needs a new one.
SPENT_EVENTS = ("approved", "approval-used", "auto-approved")


def exact_action(proposal: dict[str, Any]) -> str:
    """What a plan must show of <proposal> exactly: its call's exact action (a Slack message's text, a
    command; another tool's description), or for a plan with no spec, its own text."""
    spec = proposal.get("spec")
    if not spec:
        return str(proposal.get("action") or "")
    return str({SLACK: spec.get("text"), RUN: spec.get("command")}.get(spec["type"]) or describe(spec))


def shows(exact: str, item_id: str, text: str) -> bool:
    """Whether a reply's <text> shows <exact> (exact_action) as <item_id>'s plan line: it names the item and
    holds the exact action, whitespace aside, and a block quote's marks left out."""
    shown = normalize(QUOTE_MARKS.sub("", text))
    action = re.compile(ACTION_EDGE[0] + re.escape(normalize(exact)) + ACTION_EDGE[1])
    return bool(normalize(exact)) and item_id in shown and action.search(shown) is not None


def answer_to_plan(
    item: Item, prompts: PromptSource, speaker: Speaker, replies: ReplySource
) -> datetime | None:
    """My last prompt before <item>'s proposal (within LATE_RECORD), when the turn it answered showed exactly
    the proposal's action for this item (shows), and no yes was spent on the item since (spent_since); else
    None."""
    mine = mine_before(prompts, speaker, datetime.fromisoformat(item["proposal"]["proposed_at"]))
    if not mine:
        return None
    before = mine_before(prompts, speaker, mine[-1])
    turn_start = before[-1] if before else mine[-1] - LATE_RECORD
    shown = [r.at for r in replies() if turn_start < r.at < mine[-1] and plan_of(item, r.text)]
    return mine[-1] if shown and not spent_since(item, shown[0]) else None


def mine_before(prompts: PromptSource, speaker: Speaker, moment: datetime) -> list[datetime]:
    """When I typed each prompt in the LATE_RECORD before <moment> (is_genuine), oldest first."""
    return [p.at for p in prompts(moment - LATE_RECORD) if p.at < moment and is_genuine(p.text, speaker)]


def plan_of(item: Item, text: str) -> bool:
    """Whether the reply <text> showed <item>'s pending proposal (shows): its exact call, or a plan's text."""
    return shows(exact_action(item["proposal"]), item["id"], text)


def spent_since(item: Item, start: datetime) -> bool:
    """Whether a yes was spent on <item> since <start> before its current proposal: a SPENT_EVENTS entry in
    its history from <start> on (to the second, as the history keeps time) that comes before the last
    `proposed` entry."""
    history = item.get("history") or []
    current = max((i for i, entry in enumerate(history) if entry.get("event") == "proposed"), default=0)
    since = start.replace(microsecond=0)
    return any(
        entry.get("event") in SPENT_EVENTS and datetime.fromisoformat(str(entry["at"])) >= since
        for entry in history[:current]
        if entry.get("at")
    )


def yes_since(item: Item, prompts: PromptSource, speaker: Speaker, replies: ReplySource | None = None) -> str:
    """Where my yes to <item>'s proposal may start (an ISO time): at the proposal, or at my answer to the plan
    that showed it when it was recorded just after (answer_to_plan)."""
    early = answer_to_plan(item, prompts, speaker, replies) if replies is not None else None
    return early.isoformat() if early else str(item["proposal"]["proposed_at"])


def quote_verified(
    approval: dict[str, Any], proposed_at: str, prompts: PromptSource, speaker: Speaker, checked: bool = False
) -> bool:
    """The approval's quote is my words (approval_quote_in) in a genuine prompt made after the proposal and
    before the approval, and no earlier than speaker.since, unless <checked>: the approval was verified
    when it was recorded (verified_when), which lifts only that age limit."""
    start = datetime.fromisoformat(proposed_at)
    if speaker.since is not None and not checked:
        start = max(start, speaker.since)
    end = datetime.fromisoformat(approval["at"]) + APPROVAL_GRACE
    texts = [p.text for p in prompts(start) if p.at <= end and is_genuine(p.text, speaker)]
    return approval_quote_in(str(approval.get("quote", "")), texts)


# The history event `ledger approve` records, and its key that says the quote was verified in the session
# that recorded it (the approval's own "at"): kept on the history entry, which is local whole, so the
# ledger's field table and format do not change.
APPROVED_EVENT = "approved"
VERIFIED_KEY = "verified"


def verified_when(item: Item, approval: dict[str, Any]) -> bool:
    """Whether `ledger approve` verified <approval>'s quote when it recorded it: the item's history holds
    its approved entry with the approval's time and quote (its note). One trimmed from the history no
    longer says so."""
    return any(
        entry.get("event") == APPROVED_EVENT
        and entry.get(VERIFIED_KEY) == approval.get("at")
        and entry.get("note") == approval.get("quote")
        for entry in item.get("history") or []
    )


# ---- verdicts ---------------------------------------------------------------------------------

APPROVED = "approved"
STANDING = "standing"
REFUSED = "refused"


@dataclass(frozen=True)
class Verdict:
    outcome: str
    item_id: str = ""
    reason: str = ""
    cls: str = ""
    comment: str = ""  # the standing PR comment body it allows (pr-housekeeping), recorded with it
    why: str = ""  # why a standing call (ci-infra-retry: what the run's jobs showed), recorded with it

    @property
    def allowed(self) -> bool:
        return self.outcome in (APPROVED, STANDING, AHEAD)


def pending_specs(items: dict[str, Item]) -> Iterable[tuple[Item, dict[str, Any]]]:
    """Open items whose pending proposal carries an action spec."""
    for item in items.values():
        proposal = item.get("proposal") or {}
        if proposal.get("spec") and item.get("state") not in TERMINAL_STATES.get(item.get("kind", ""), ()):
            yield item, proposal


def approval_problem(
    item: Item, prompts: PromptSource, speaker: Speaker, replies: ReplySource | None = None
) -> str | None:
    """Why the approval of <item>'s matching proposal does not let the call through, or None."""
    proposal = item["proposal"]
    approval = proposal.get("approval")
    if not approval:
        return not_approved(item)
    if approval.get("hash") != spec_hash(proposal["spec"]):
        return "was approved in an earlier version; the proposal changed since"
    if approval.get("used_at"):
        return f"had its one approval used at {approval['used_at']}; propose and approve it again"
    if is_phone_approval(approval):
        scope = phone_scope_problem(item)
        return (
            f"has an approval from the phone outside what the phone may approve: {scope}" if scope else None
        )
    since = yes_since(item, prompts, speaker, replies)
    if not quote_verified(approval, since, prompts, speaker, verified_when(item, approval)):
        return f"has an approval whose quote ({approval.get('quote', '')!r}) does not count: {QUOTE_RULE}"
    return None


def not_approved(item: Item) -> str:
    """Why <item>'s proposal, with no approval, lets no call through: none yet, or a yes on a condition."""
    once = once_entry(item)
    if once:
        return f"is {once_label(once)}, which has not been found holding; that yes lets no call through"
    return "is proposed but not approved yet"


def approved(
    items: dict[str, Item],
    call: Call,
    prompts: PromptSource,
    speaker: Speaker,
    replies: ReplySource | None = None,
) -> Verdict:
    """The approved, unused proposal this call carries out, or why there is none."""
    problems = []
    for item, proposal in pending_specs(items):
        if not call_matches(proposal["spec"], call.tool, call.tool_input):
            continue
        problem = approval_problem(item, prompts, speaker, replies)
        if problem is None:
            return Verdict(APPROVED, item["id"])
        problems.append(f"{item['id']} {problem}")
    reason = "; ".join(problems) or "no pending proposal has exactly this action"
    return Verdict(REFUSED, reason=reason)


# ---- standing classes --------------------------------------------------------------------------

PR_REVIEW_TRAFFIC = "pr-review-traffic"
PR_HOUSEKEEPING = "pr-housekeeping"
CI_INFRA_RETRY = "ci-infra-retry"
STANDING_CLASSES = {
    PR_REVIEW_TRAFFIC: (
        "a Slack message (send, not schedule; no broadcast) in a configured channel (never a DM), "
        "mentioning only configured people, with at most one URL, the parent PR's; it is the exact "
        "proposed message of an outreach item (purpose review, info-ack or fyi) whose parent is my "
        "PR in the ledger: open and ready (see pr_ready: a CI-green report after the last "
        "hand-over), or merged for an fyi note"
    ),
    PR_HOUSEKEEPING: (
        "gh pr ready <url>, gh pr edit <url> with only --title, --body and --add-reviewer "
        "<configured reviewers>, or gh pr comment <url> --body <a configured comment> (at most the "
        "configured number per PR), on my open, ready PR in the ledger (pr_ready); one plain "
        "command: no chains, pipes, substitutions or variables"
    ),
    CI_INFRA_RETRY: (
        "the merge proposed again on my open, ready PR after the merge I approved left the merge queue for "
        "infrastructure (or for a conflict, with its window's green report since); or gh run rerun <id> "
        "--failed --repo <owner/repo> of a run of my open PR at its head that failed for infrastructure; at "
        "most the configured number of each, within the configured hours (docs/design/approvals.md section 7)"
    ),
}
STANDING_PURPOSES = ("review", "info-ack", "fyi")
FYI = "fyi"
MY_PR_KIND = "my-pr"
OUTREACH_KIND = "outreach"
# Terminal states per kind, as lib/ledger.py's KINDS has them (kept here so this module stays pure;
# tests check they agree).
TERMINAL_STATES = {
    "review-request": ("closed", "dismissed"),
    "td-review": ("closed", "dismissed"),
    MY_PR_KIND: ("merged", "closed", "dismissed"),
    "mention": ("done", "dismissed"),
    OUTREACH_KIND: ("applied", "no-reply", "dropped"),
    "learning": ("applied", "rejected", "dismissed"),
    "task": ("done", "declined", "dropped"),
    "ticket": ("done", "cancelled"),
    "decision": ("applied", "dropped"),
    "workstream": ("done",),
    "project": ("archived",),
}
MERGED = "merged"
PRODUCES = "produces"
CI_GREEN = "green"
CI_NONE = "none"  # the repo has no checks, which only a pre-approval takes, once GitHub bears it out
HANDOVER_EVENTS = ("delegated", "update", "moved")
REPORT_EVENT = "report"
SLACK_MENTION = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")
SLACK_SPECIAL_MENTION = re.compile(r"<!|(?<![\w@])@(?:here|channel|everyone)\b")
URL = re.compile(r"https?://[^\s<>|\"')\]]+")
URL_TRAILING = ".,;:!?"
DM_PREFIXES = ("D", "U", "W")  # a DM channel, or a user id used as the channel (opens a DM)
PR_URL = re.compile(r"^https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/pull/(?P<number>\d+)/?$")
GH_READY = ["gh", "pr", "ready"]
GH_EDIT = ["gh", "pr", "edit"]
GH_COMMENT = ["gh", "pr", "comment"]
GH_COMMENT_BODY_FLAGS = ("--body", "-b")
COMMENT_SEPARATOR = "|"
DEFAULT_COMMENTS_PER_PR = 3
DEFAULT_INFRA_RETRIES = 2
DEFAULT_INFRA_HOURS = 24
# The ledger event a standing call records on its item (lib/ledger.py uses this one).
AUTO_APPROVED = "auto-approved"
GH_EDIT_TEXT_FLAGS = ("--title", "--body")
GH_ADD_REVIEWER = "--add-reviewer"
SHELL_SPECIALS = ("$", "`", "\n", ";", "&", "|", "<", ">", "\\")


@dataclass(frozen=True)
class Standing:
    """The site's standing approvals (BOSUN_STANDING_*); no classes: none apply."""

    classes: frozenset[str] = frozenset()
    slack_channels: frozenset[str] = frozenset()
    slack_mentions: frozenset[str] = frozenset()
    gh_reviewers: frozenset[str] = frozenset()
    gh_comments: frozenset[str] = frozenset()  # exact PR comment bodies, e.g. a re-review command
    comments_per_pr: int = DEFAULT_COMMENTS_PER_PR  # standing comments per body and PR; 0: no cap
    infra_retries: int = DEFAULT_INFRA_RETRIES  # ci-infra-retry: re-queues per merge on my yes; re-runs a PR
    infra_hours: int = DEFAULT_INFRA_HOURS  # ci-infra-retry: how long after that yes; how old a run

    @classmethod
    def from_settings(
        cls,
        classes: str,
        channels: str,
        mentions: str,
        reviewers: str,
        comments: str = "",
        comments_per_pr: str = "",
    ) -> Standing:
        """From the settings' text: ids and logins space-separated, comment bodies '|'-separated."""
        return cls(
            frozenset(classes.split()) & set(STANDING_CLASSES),
            frozenset(c for c in channels.split() if not c.startswith(DM_PREFIXES)),
            frozenset(mentions.split()),
            frozenset(r.casefold() for r in reviewers.split()),
            frozenset(c.strip() for c in comments.split(COMMENT_SEPARATOR) if c.strip()),
            comment_cap(comments_per_pr),
        )

    def with_infra(self, retries: str, hours: str) -> Standing:
        """With ci-infra-retry's settings (BOSUN_STANDING_INFRA_RETRIES, _RETRY_HOURS): whole numbers,
        else the defaults."""
        return replace(
            self,
            infra_retries=whole(retries, DEFAULT_INFRA_RETRIES),
            infra_hours=whole(hours, DEFAULT_INFRA_HOURS),
        )


def whole(setting: str, default: int) -> int:
    """A setting's whole number, else <default>."""
    text = setting.strip()
    return int(text) if text.isdigit() else default


def comment_cap(setting: str) -> int:
    """BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR: a whole number (0: no cap); else the default."""
    text = setting.strip()
    return int(text) if text.isdigit() else DEFAULT_COMMENTS_PER_PR


@dataclass(frozen=True)
class Call:
    """A tool call as the hooks see it; <commands>: a Bash command's simple commands."""

    tool: str
    tool_input: dict[str, Any]
    commands: list[list[str]] = field(default_factory=list)
    run: ci_infra.RunFacts | None = (
        None  # the run a `gh run rerun` names, as the guard read it (ci-infra-retry)
    )
    # the PR a pre-approved call is on, as the guard read it when its window reported no CI (unchecked_pr)
    checks: no_ci.PrChecks | None = None


def last_work_entry(item: Item) -> dict[str, Any] | None:
    """The item's latest hand-over to a repo session or report from one, whichever came last."""
    return next(
        (
            h
            for h in reversed(item.get("history") or [])
            if h.get("event") in (*HANDOVER_EVENTS, REPORT_EVENT)
        ),
        None,
    )


def producers(pr: Item, items: dict[str, Item]) -> list[Item]:
    """The PR, and the items whose work produced it (a task: `produces` links to the PR)."""
    makers = [
        item
        for item in items.values()
        if any(
            link.get("rel") == PRODUCES and link.get("id") == pr.get("id") for link in item.get("links") or []
        )
    ]
    return [pr, *makers]


def pr_report(pr: Item, items: dict[str, Item]) -> dict[str, Any] | None:
    """The latest report on the PR's work (its own, or the task's that produced it), if nothing
    was handed over again since: None when the newest hand-over awaits a report, or none exists."""
    entries = [entry for item in producers(pr, items) if (entry := last_work_entry(item))]
    newest = max(entries, key=lambda entry: str(entry.get("at", "")), default=None)
    return newest if newest and newest.get("event") == REPORT_EVENT else None


def clean_report(pr: Item, items: dict[str, Item], ci: str) -> dict[str, Any] | None:
    """The latest report on my open PR's work, after its last hand-over, when it says <ci> and leaves
    nothing open; else None."""
    if pr.get("kind") != MY_PR_KIND or pr.get("state") in TERMINAL_STATES[MY_PR_KIND]:
        return None
    report = pr_report(pr, items)
    return report if report is not None and report.get("ci") == ci and not report.get("open") else None


def pr_ready(pr: Item, items: dict[str, Item]) -> bool:
    """My open PR is ready for reviewers: the latest report on its work, after its last hand-over,
    says CI is green (`ledger report --ci green`) and leaves nothing open. The ledger state alone
    (awaiting-review) is not enough: it cannot see CI."""
    return clean_report(pr, items, CI_GREEN) is not None


def pr_url(item_id: str) -> str:
    repo, number = item_id.removeprefix("mypr:").rsplit("#", 1)
    return f"https://github.com/{repo}/pull/{number}"


def same_url(one: str, other: str) -> bool:
    return one.rstrip(URL_TRAILING).rstrip("/").casefold() == other.rstrip("/").casefold()


def slack_text_problem(text: str, parent_id: str, standing: Standing) -> str | None:
    """Why a Slack text is not routine PR traffic for <parent_id>, or None."""
    if SLACK_SPECIAL_MENTION.search(text):
        return "it uses a group mention (@here, @channel, a user group)"
    extra = set(SLACK_MENTION.findall(text)) - standing.slack_mentions
    if extra:
        return f"it mentions people outside the configured list ({len(extra)})"
    urls = URL.findall(text)
    if len(urls) > 1:
        return "it has more than one URL"
    if urls and not same_url(urls[0], pr_url(parent_id)):
        return "its URL is not the parent PR's"
    return None


def outreach_problem(item: Item, items: dict[str, Item]) -> str | None:
    """Why an outreach item's message is not PR review traffic, or None."""
    fields = item.get("fields") or {}
    purpose = fields.get("purpose")
    if fields.get("channel") != SLACK or purpose not in STANDING_PURPOSES:
        return f"{item['id']} is {purpose} outreach by {fields.get('channel')}, not PR review traffic"
    parent = items.get(str(fields.get("parent", "")))
    if parent is None or parent.get("kind") != MY_PR_KIND:
        return f"{item['id']} does not belong to one of my PRs"
    if purpose == FYI and parent.get("state") == MERGED:
        return None
    if not pr_ready(parent, items):
        return (
            f"{parent['id']} is not ready for reviewers in the ledger: the latest report on its work, "
            "after its last hand-over, must say --ci green and leave nothing open"
        )
    return None


def standing_slack(items: dict[str, Item], call: Call, standing: Standing) -> Verdict:
    if PR_REVIEW_TRAFFIC not in standing.classes or not slack_call(call.tool):
        return Verdict(REFUSED, reason="no standing class covers it")
    if str(call.tool_input.get("channel_id", "")) not in standing.slack_channels:
        return Verdict(REFUSED, reason="its channel is not a configured PR-review channel")
    problems = []
    for item, proposal in pending_specs(items):
        if item.get("kind") == OUTREACH_KIND and call_matches(proposal["spec"], call.tool, call.tool_input):
            problem = review_traffic_problem(items, item, proposal, call, standing)
            if not problem:
                return Verdict(STANDING, item["id"], cls=PR_REVIEW_TRAFFIC)
            problems.append(problem)
    return Verdict(REFUSED, reason="; ".join(problems) or "no proposed outreach message matches it exactly")


def review_traffic_problem(
    items: dict[str, Item], item: Item, proposal: dict[str, Any], call: Call, standing: Standing
) -> str | None:
    """Why the outreach message this call sends is not PR review traffic, or None."""
    if proposal.get("auto_approved"):
        return f"{item['id']} was already sent once under a standing approval"
    text = str(call.tool_input.get("message", ""))
    return outreach_problem(item, items) or slack_text_problem(text, item["fields"]["parent"], standing)


def plain_command(call: Call) -> list[str] | None:
    """The one simple command of a Bash call with nothing the shell would expand or chain."""
    command = str(call.tool_input.get("command", ""))
    if call.tool != "Bash" or len(call.commands) != 1 or any(ch in command for ch in SHELL_SPECIALS):
        return None
    return call.commands[0]


def flag_pairs(arguments: list[str]) -> list[tuple[str, str]] | None:
    """--flag value and --flag=value pairs; None if a flag lacks its value."""
    pairs = []
    rest = list(arguments)
    while rest:
        flag, sep, value = rest.pop(0).partition("=")
        if not sep:
            if not rest:
                return None
            value = rest.pop(0)
        pairs.append((flag, value))
    return pairs


def gh_edit_problem(arguments: list[str], standing: Standing) -> str | None:
    """Why gh pr edit's flags are not housekeeping, or None."""
    pairs = flag_pairs(arguments)
    if pairs is None:
        return "a flag has no value"
    for flag, value in pairs:
        if flag == GH_ADD_REVIEWER:
            reviewers = {r.strip().casefold() for r in value.split(",") if r.strip()}
            if not reviewers or not reviewers <= standing.gh_reviewers:
                return "it adds a reviewer outside the configured list"
        elif flag not in GH_EDIT_TEXT_FLAGS:
            return f"{flag} is not one of --title, --body, --add-reviewer"
    return None if pairs else "it changes nothing"


def comment_body(arguments: list[str]) -> str | None:
    """The body of gh pr comment's arguments when they are exactly one --body/-b and its text."""
    pairs = flag_pairs(arguments)
    if not pairs or len(pairs) != 1 or pairs[0][0] not in GH_COMMENT_BODY_FLAGS:
        return None
    return pairs[0][1]


def posted_comment(words: list[str]) -> str | None:
    """The body that `gh pr comment <url> --body <text>` (exactly that) posts, or None."""
    if words[: len(GH_COMMENT)] != GH_COMMENT:
        return None
    return comment_body(words[len(GH_COMMENT) + 1 :])


def standing_comments(item: Item, body: str) -> int:
    """How many comments with <body> standing approvals have let through on <item>."""
    return sum(
        1 for h in item.get("history") or [] if h.get("event") == AUTO_APPROVED and h.get("comment") == body
    )


def gh_comment_problem(item: Item, arguments: list[str], standing: Standing) -> str | None:
    """Why gh pr comment's arguments are not a standing comment on <item>, or None."""
    body = comment_body(arguments)
    if body is None:
        return "gh pr comment takes exactly one --body here"
    if body not in standing.gh_comments:
        return "its body is not one of the configured standing comments"
    cap = standing.comments_per_pr
    if cap and standing_comments(item, body) >= cap:
        return f"{cap} such comments already went out on {item['id']} under a standing approval"
    return None


def gh_target(words: list[str]) -> tuple[str, list[str]] | None:
    """(the PR's ledger id, the remaining arguments) of gh pr ready|edit|comment <PR URL> ..."""
    if words[:3] not in (GH_READY, GH_EDIT, GH_COMMENT) or len(words) < len(GH_READY) + 1:
        return None
    match = PR_URL.match(words[3])
    if not match:
        return None
    return f"mypr:{match['repo']}#{match['number']}", words[4:]


def housekeeping_problem(
    items: dict[str, Item], words: list[str], standing: Standing
) -> tuple[str, str | None]:
    """(the PR's ledger id, why the gh command is not housekeeping on it, or None)."""
    target = gh_target(words)
    if target is None:
        return "", "only a single plain `gh pr ready|edit|comment <PR URL> ...` can be housekeeping"
    item_id, arguments = target
    item = items.get(item_id)
    if item is None or not pr_ready(item, items):
        return item_id, f"{item_id} is not my open PR with a CI-green report after its last hand-over"
    if words[:3] == GH_COMMENT:
        return item_id, gh_comment_problem(item, arguments, standing)
    if words[:3] != GH_READY:
        return item_id, gh_edit_problem(arguments, standing)
    return item_id, ("gh pr ready takes no flags here" if arguments else None)


def standing_gh(items: dict[str, Item], call: Call, standing: Standing) -> Verdict:
    if PR_HOUSEKEEPING not in standing.classes:
        return Verdict(REFUSED, reason="no standing class covers it")
    words = plain_command(call)
    if not words:
        return Verdict(REFUSED, reason="not a plain command")
    item_id, problem = housekeeping_problem(items, words, standing)
    if problem:
        return Verdict(REFUSED, reason=problem)
    return Verdict(STANDING, item_id, cls=PR_HOUSEKEEPING, comment=posted_comment(words) or "")


def standing_verdict(items: dict[str, Item], call: Call, standing: Standing) -> Verdict:
    """The standing class that covers the call, or why none does."""
    if call.tool != "Bash":
        return standing_slack(items, call, standing)
    verdict = standing_gh(items, call, standing)
    if verdict.allowed or CI_INFRA_RETRY not in standing.classes:
        return verdict
    retry = standing_retry(items, call, standing, clock())
    if retry.allowed or not retry.reason:
        return verdict if not retry.allowed else retry
    if PR_HOUSEKEEPING not in standing.classes:
        return retry
    return Verdict(REFUSED, reason=f"{verdict.reason}; {CI_INFRA_RETRY}: {retry.reason}")


def clock() -> datetime:
    """Now, for the pre-approvals' times (tests replace it)."""
    return datetime.now(UTC)


def evaluate(
    items: dict[str, Item],
    call: Call,
    prompts: PromptSource,
    speaker: Speaker,
    standing: Standing,
    replies: ReplySource | None = None,
) -> Verdict:
    """Approved in chat first, then a pre-approval, then a standing class; else refused, with the reasons."""
    verdict = approved(items, call, prompts, speaker, replies)
    if verdict.allowed:
        return verdict
    ahead = pre_approved(items, call, clock(), speaker)
    if ahead.allowed:
        return ahead
    if ahead.reason:
        verdict = Verdict(REFUSED, reason=f"{verdict.reason}; {ahead.reason}")
    covered = standing_verdict(items, call, standing)
    if covered.allowed:
        return covered
    if not standing.classes:
        return verdict
    return Verdict(REFUSED, reason=f"{verdict.reason}; standing approvals: {covered.reason}")


# ---- after the call ----------------------------------------------------------------------------
#
# The PermissionRequest event has no tool_use_id (verified on 2.1.306, docs/design/approvals.md),
# so the approval it uses up records the call's hash, the session and the time; the PostToolUse or
# PostToolUseFailure event of the same call matches on those (and on the tool_use_id once one was
# recorded).

POST_TOOL_USE = "PostToolUse"
POST_TOOL_USE_FAILURE = "PostToolUseFailure"
# A call's result comes at most this long after its approval was used (Bash times out at 10 min).
CALL_WINDOW = timedelta(minutes=30)
# Our timestamps have whole seconds; Claude Code's have milliseconds.
CLOCK_SKEW = timedelta(seconds=5)
MAX_REASON_LENGTH = 200
EXIT_CODE_KEYS = ("exit_code", "exitCode", "returnCode")


def call_spec(call: Call) -> dict[str, Any]:
    """A spec describing a call as it was made: a Bash call by its command (not its description),
    any MCP call (Slack too) by its tool and arguments."""
    if call.tool == "Bash":
        return run_spec(str(call.tool_input.get("command", "")))
    return mcp_spec(call.tool, call.tool_input)


def call_hash(call: Call) -> str:
    return spec_hash(call_spec(call))


def used_grant(proposal: dict[str, Any] | None) -> dict[str, Any] | None:
    """What let a call through for the proposal and was used up by it: the chat approval once used,
    or the standing approval it was sent under (the stored record itself, which the ledger
    updates when the call's result comes)."""
    if not proposal:
        return None
    approval: dict[str, Any] | None = proposal.get("approval")
    if approval and approval.get("used_at"):
        return approval
    standing: dict[str, Any] | None = proposal.get("auto_approved")
    return standing or None


def grant_time(grant: dict[str, Any]) -> str:
    return str(grant.get("used_at") or grant.get("at") or "")


@dataclass(frozen=True)
class Outcome:
    """How a call ended, as the hook event says: ok, failed (with why), or unknown (None)."""

    ok: bool | None
    reason: str = ""


def short_reason(text: object) -> str:
    reason = normalize(str(text or "")) or "no reason given"
    return reason if len(reason) <= MAX_REASON_LENGTH else reason[: MAX_REASON_LENGTH - 3] + "..."


def response_failure(response: dict[str, Any]) -> str | None:
    """Why a tool_response says the call failed, or None. Claude Code reports failures as
    PostToolUseFailure; these fields are a second line of defence."""
    if response.get("is_error") or response.get("isError"):
        return short_reason(response.get("error") or response.get("content") or "the tool reported an error")
    if response.get("interrupted"):
        return "the call was interrupted"
    code = next((response[key] for key in EXIT_CODE_KEYS if key in response), 0)
    return f"exit code {code}" if isinstance(code, int) and code != 0 else None


def call_outcome(event: dict[str, Any]) -> Outcome:
    """Whether a PostToolUse or PostToolUseFailure event's call succeeded. A Bash call sent to the
    background only started, so its outcome is unknown."""
    if event.get("hook_event_name") == POST_TOOL_USE_FAILURE:
        return Outcome(False, short_reason(event.get("error")))
    response = event.get("tool_response")
    if isinstance(response, dict):
        if response.get("backgroundTaskId"):
            return Outcome(None, "it runs in the background")
        failure = response_failure(response)
        if failure:
            return Outcome(False, failure)
    return Outcome(True)


@dataclass(frozen=True)
class CallContext:
    """Where and when a call ran, from its hook event (empty strings when the event lacks them)."""

    session: str = ""
    tool_use_id: str = ""
    transcript: str = ""

    @classmethod
    def of(cls, event: dict[str, Any]) -> CallContext:
        return cls(
            str(event.get("session_id") or ""),
            str(event.get("tool_use_id") or ""),
            str(event.get("transcript_path") or ""),
        )

    def record(self) -> dict[str, str]:
        """What an approval keeps of the call that used it."""
        recorded = {"session": self.session, "tool_use_id": self.tool_use_id, "transcript": self.transcript}
        return {key: value for key, value in recorded.items() if value}


def same_if_both(one: object, other: str) -> bool:
    return not one or not other or one == other


def grant_matches(grant: dict[str, Any], call: Call, context: CallContext, moment: datetime) -> bool:
    """Whether <call>, ending at <moment>, is the one that used <grant>: the same call (hash), the
    same session and tool_use_id where both are known, within CALL_WINDOW after the use, and not
    settled by an earlier result."""
    if grant.get("call") != call_hash(call) or grant.get("carried_out") or grant.get("failed"):
        return False
    if not (
        same_if_both(grant.get("session"), context.session)
        and same_if_both(grant.get("tool_use_id"), context.tool_use_id)
    ):
        return False
    used = datetime.fromisoformat(grant_time(grant))
    return used - CLOCK_SKEW <= moment <= used + CALL_WINDOW


def carried_out_by(items: dict[str, Item], call: Call, context: CallContext, moment: datetime) -> Item | None:
    """The open item whose used approval this call is (the earliest unsettled one, if two items
    proposed the same call), or None."""
    found = [
        (grant_time(grant), item["id"])
        for item, proposal in pending_specs(items)
        if (grant := used_grant(proposal)) and grant_matches(grant, call, context, moment)
    ]
    return items[min(found)[1]] if found else None


# ---- where a proposal stands for me -------------------------------------------------------------

NEEDS_YOU = "needs-you"
APPROVED_UNUSED = "approved"
USED = "used"
PROPOSAL_STATUSES = {
    NEEDS_YOU: "awaiting your approval",
    APPROVED_UNUSED: "approved, not yet made",
    USED: "carried out, closing",
}
FAILED_LABEL = "the approved call failed; needs a new approval"
# A proposal's mark that its step needs the Mac unlocked (`ledger propose --needs-unlocked-mac`): once it is
# approved, lib/unlock_watch.py reports the unlock. It is no part of what my approval is for.
NEEDS_UNLOCKED_MAC = "needs_unlocked_mac"
NEEDS_UNLOCKED_TEXT = "needs the Mac unlocked"


def proposal_status(proposal: dict[str, Any] | None) -> str | None:
    """Where a pending proposal stands: NEEDS_YOU (no approval, an approval for an earlier version,
    or the approved call failed: approvals are single-use), APPROVED_UNUSED (waiting on bosun to
    make the call), USED (made; the PostToolUse hook or `ledger sent` closes it). None: no proposal."""
    if not proposal:
        return None
    grant = used_grant(proposal)
    if grant:
        return NEEDS_YOU if grant.get("failed") else USED
    return APPROVED_UNUSED if approval_holds(proposal) else NEEDS_YOU


def approval_holds(proposal: dict[str, Any]) -> bool:
    """Whether the proposal's approval is for this very proposal: its spec's hash, or for one with no spec
    (a learning change on the phone, a plan on the phone or in chat: plan_approval), its exact text's."""
    approval, spec = proposal.get("approval") or {}, proposal.get("spec")
    if not approval:
        return False
    if spec:
        return bool(approval.get("hash") == spec_hash(spec))
    text = str(proposal.get("action") or "")
    yes = is_phone_approval(approval) or bool(approval.get("quote"))
    return yes and approval.get("hash") == text_hash(text)


PHONE_APPROVED_LABEL = "approved on the phone, not yet made"
# A yes on the phone to a proposal with no spec (a learning change, a plan on a task), tied to its text: the
# item's kind says what carrying it out is (bosun learn apply|done; the plan, then ledger resolve done).
PHONE_APPROVED_TEXT_LABEL = "approved on the phone, not yet carried out"
# The same yes to a plan given in chat (`ledger approve` on a proposal with no spec: plan_approval).
APPROVED_TEXT_LABEL = "approved, not yet carried out"


def proposal_label(proposal: dict[str, Any] | None) -> str:
    status = proposal_status(proposal)
    if status is None:
        return ""
    grant = used_grant(proposal) or {}
    if grant.get("failed"):
        return FAILED_LABEL
    if status == APPROVED_UNUSED:
        return approved_label(proposal or {})
    return PROPOSAL_STATUSES[status]


def approved_label(proposal: dict[str, Any]) -> str:
    """How an approved, unused proposal reads: a call waits to be made, a plan or learning change (no spec)
    to be carried out; one approved on the phone says so."""
    phone = is_phone_approval(proposal.get("approval"))
    if proposal.get("spec"):
        return PHONE_APPROVED_LABEL if phone else PROPOSAL_STATUSES[APPROVED_UNUSED]
    return PHONE_APPROVED_TEXT_LABEL if phone else APPROVED_TEXT_LABEL


def needs_you(proposal: dict[str, Any] | None) -> bool:
    return proposal_status(proposal) == NEEDS_YOU


# ---- a yes on a condition ("yes, once X") ------------------------------------------------------
# My yes to a proposal on a condition (`ledger approve --once`, `learn approve-once`): kept only as a history
# entry (local whole, as VERIFIED_KEY is), never as the proposal's approval, so the guard lets nothing through
# on it and nothing reads it as a yes to carry out now. Tied to the proposal's spec or exact text, as an
# approval is: a changed proposal waits on me again. Until the condition holds the item is mine to know
# about (FYI), not to answer; `ledger approve --met` then turns it into my yes (a plan or a learning change),
# or for an outward call back into a proposal for me to say yes to in the moment.

APPROVED_ONCE_EVENT = "approved-once"
ONCE_MET_EVENT = "once-met"
CONDITION_KEY = "condition"
HASH_KEY = "hash"
ONCE_KEY = "once"  # on the approved entry `--met` records: the condition my recorded yes waited on
APPROVED_ONCE_LABEL = "approved once {condition}"


def proposal_hash(proposal: dict[str, Any]) -> str:
    """What a yes to <proposal> is tied to: its spec's hash, or with no spec its exact text's."""
    spec = proposal.get("spec")
    return spec_hash(spec) if spec else text_hash(str(proposal.get("action") or ""))


def once_entry(item: Item) -> dict[str, Any] | None:
    """My yes on a condition to <item>'s pending proposal while it waits on that condition: its latest
    approved-once entry, for this very proposal (its hash), with no approval since and the condition not met
    since (a once-met entry); None otherwise."""
    proposal = item.get("proposal")
    if not proposal or not needs_you(proposal):
        return None
    last: dict[str, Any] | None = None
    for entry in item.get("history") or []:
        if entry.get("event") == APPROVED_ONCE_EVENT:
            last = entry
        elif entry.get("event") in (APPROVED_EVENT, ONCE_MET_EVENT):
            last = None
    if last is None or last.get(HASH_KEY) != proposal_hash(proposal):
        return None
    return last if str(last.get("at", "")) >= str(proposal.get("proposed_at", "")) else None


def once_label(entry: dict[str, Any]) -> str:
    return APPROVED_ONCE_LABEL.format(condition=entry.get(CONDITION_KEY, ""))


def approved_once(item: Item) -> bool:
    return once_entry(item) is not None


# ---- approvals from the phone -------------------------------------------------------------------
# What I may approve or reject on the phone, behind Face ID (docs/design/phone-relay.md, "Proposals on
# the phone", step 2): a task's acceptance, a plan on a task already accepted, a learning change, and
# `gh pr ready|merge <URL>` on my own PR. Never a message to other people. The approval is its own kind,
# recorded only by `bosun phone answer` (in process: no ledger command writes one), with no quote, tied to
# the spec's hash as a chat approval is (a learning change or a plan, which have no spec, to its exact text).

PHONE_VIA = "phone"
TASK_KIND = "task"
LEARNING_KIND = "learning"
# learning's targets the phone may say yes or no to: all but a message to someone (learn.TARGET_TEXT)
LEARNING_NOT_FROM_PHONE = frozenset({"outreach"})
GH_MERGE = ["gh", "pr", "merge"]
# gh pr merge's flags the phone may approve: how it merges, whether the branch goes, and --auto (merge once
# the branch's rules allow, as the policy proposes where the repository allows it). Never --admin (past the
# branch's rules), --body, --subject or anything else.
PHONE_MERGE_FLAGS = frozenset(
    {"--squash", "-s", "--merge", "-m", "--rebase", "-r", "--delete-branch", "-d", "--auto"}
)


def is_phone_approval(approval: dict[str, Any] | None) -> bool:
    return bool(approval) and (approval or {}).get("via") == PHONE_VIA


def phone_approval(at: str, spec: dict[str, Any], answer: str) -> dict[str, Any]:
    """The approval `bosun phone answer` records: when, the spec's hash, how and which answer."""
    return {"at": at, "hash": spec_hash(spec), "via": PHONE_VIA, "answer": answer}


def text_hash(text: str) -> str:
    """What an approval of a proposal with no spec (a learning change, a plan) is tied to: its exact text."""
    return hashlib.sha256(text.encode()).hexdigest()[:HASH_LENGTH]


def plan_approval(at: str, action: str, quote: str) -> dict[str, Any]:
    """My yes in chat to a plan (a proposal with no spec), quoting my words (`ledger approve`): tied to its
    exact text, as a phone approval of one is. Nothing for the guard to let through (it looks only at
    proposals with a spec): each outward call the plan needs is still proposed with its exact call, and the
    plan closes with `ledger resolve <id> done`."""
    return {"at": at, "quote": quote, "hash": text_hash(action)}


def phone_text_approval(at: str, action: str, answer: str) -> dict[str, Any]:
    """My yes from the phone to a learning change: tied to the proposal's exact text, as a call's is to its
    spec. Nothing for the guard to let through: the orchestrator then runs bosun learn as the item says."""
    return {"at": at, "hash": text_hash(action), "via": PHONE_VIA, "answer": answer}


def plain_words(command: str) -> list[str] | None:
    """The words of <command> when it is one plain command (nothing the shell would expand or chain)."""
    if any(ch in command for ch in SHELL_SPECIALS):
        return None
    try:
        return shlex.split(command)
    except ValueError:
        return None


def pr_call(command: str) -> tuple[list[str], str] | None:
    """(GH_READY or GH_MERGE, the PR's ledger id) of one plain `gh pr ready|merge` with a PR's URL, wherever
    its flags stand; None for any other command (also for a PR named by its number alone: that names no
    repository)."""
    words = plain_words(command) or []
    if words[:3] not in (GH_READY, GH_MERGE):
        return None
    match = next(filter(None, map(PR_URL.match, words[3:])), None)
    return (words[:3], f"mypr:{match['repo']}#{match['number']}") if match else None


def pending_call(item: Item) -> list[str] | None:
    """GH_READY or GH_MERGE when <item>'s proposal is that call and it has not been made yet."""
    proposal = item.get("proposal") or {}
    found = pr_call(str((proposal.get("spec") or {}).get("command", "")))
    return found[0] if found and not used_grant(proposal) else None


def phone_flags_problem(words: list[str]) -> str | None:
    flags = set(words[4:])
    if words[:3] == GH_READY:
        return "gh pr ready takes no flags from the phone" if flags else None
    if not flags <= PHONE_MERGE_FLAGS:
        return f"gh pr merge takes only {', '.join(sorted(PHONE_MERGE_FLAGS))} from the phone"
    return None


def phone_gh_problem(item: Item, command: str) -> str | None:
    """Why <command> is not `gh pr ready|merge <URL of item>` (with only PHONE_MERGE_FLAGS), or None."""
    words = plain_words(command)
    if words is None:
        return "the phone approves only one plain gh command"
    if words[:3] not in (GH_READY, GH_MERGE) or len(words) < len(GH_READY) + 1:
        return "the phone approves only gh pr ready or gh pr merge"
    match = PR_URL.match(words[3])
    if not match or f"mypr:{match['repo']}#{match['number']}" != item.get("id"):
        return f"the phone approves gh pr ready|merge only with {item.get('id')}'s own URL"
    return phone_flags_problem(words)


def phone_scope_problem(item: Item) -> str | None:
    """Why the phone may not approve <item>'s pending proposal, or None: a task's proposal with no spec (a
    proposed task's acceptance, or a plan on a task already accepted: is_task_plan), a learning change, or a
    gh pr ready|merge on my own PR (phone_gh_problem). Pure over the item."""
    proposal = item.get("proposal") or {}
    spec = proposal.get("spec")
    if item.get("kind") == TASK_KIND:
        return None if not spec else "a call on a task is approved at the Mac"
    if item.get("kind") == LEARNING_KIND:
        return learning_scope_problem(item)
    if item.get("kind") != MY_PR_KIND:
        return "the phone approves only a task, a learning change, or gh pr ready|merge on my own PR"
    if not isinstance(spec, dict) or spec.get("type") != RUN:
        return "the phone approves only a gh command on my PR"
    return phone_gh_problem(item, str(spec.get("command", "")))


def is_task_plan(item: Mapping[str, Any]) -> bool:
    """Whether <item>'s pending proposal is a plan on a task past its acceptance: free text with no spec on a
    task no longer proposed (a pre-approval of work to come). Approving it is my yes to its text, which the
    orchestrator carries out; a message or call it needs is proposed and approved on its own."""
    proposal = item.get("proposal") or {}
    return item.get("kind") == TASK_KIND and item.get("state") != "proposed" and not proposal.get("spec")


def learning_scope_problem(item: Item) -> str | None:
    """A proposed learning change with no spec, unless it is a message to someone."""
    if item.get("state") != "proposed" or (item.get("proposal") or {}).get("spec"):
        return "the phone answers only a proposed learning change"
    if (item.get("fields") or {}).get("target") in LEARNING_NOT_FROM_PHONE:
        return "a learning change that messages someone is answered at the Mac"
    return None


def phone_answerable(item: Item) -> bool:
    """Whether the phone may approve or reject <item>'s pending proposal now: open, waiting on me, never
    tried (an approved call that failed needs a new proposal: approvals are single-use), and in scope."""
    proposal = item.get("proposal")
    if not proposal or item.get("state") in TERMINAL_STATES.get(item.get("kind", ""), ()):
        return False
    if not needs_you(proposal) or used_grant(proposal):
        return False
    return phone_scope_problem(item) is None


# ---- pre-approvals: a yes given ahead of time --------------------------------------------------
# "Approve now, and do these as they come": a grant I give in chat on named PRs, for one kind of call
# (AHEAD_ACTIONS), until a time and for at most a number of runs per PR. It approves no call by itself:
# the orchestrator still proposes the exact call (`ledger propose --run`) once it is possible, and the
# guard lets that proposal's call through, once, in place of a fresh yes, while the grant holds and the
# PR is ready (ahead_ready_problem: its window reported CI green with nothing open, after the last hand-over,
# or no CI, `--ci none`, where GitHub shows that the PR gets no checks: lib/no_ci.py). A
# re-queue after an earlier run needs that run to have failed or the PR to have left the merge queue
# (bosun queue-watch's queue-dropped record), so a grant never queues a PR twice for one drop.
#
# A grant is a history entry (`ledger pre-approve`), so the ledger's field table does not change: my words,
# the session's transcript they stand in (which keeps the entry local), and where they may start (my
# answer to the reply that named every covered PR). It ends at its time, after its runs, when revoked
# (`ledger pre-approve --revoke`), when the item closes, or if the history trim drops it.

PRE_APPROVED = "pre-approved"
PRE_APPROVAL_REVOKED = "pre-approval-revoked"
PRE_APPROVAL = "pre-approval"  # the class a call it let through is recorded under (auto-approved)
AHEAD = "ahead"  # the verdict's outcome
QUEUE_DROPPED = "queue-dropped"  # bosun queue-watch's record (lib/queue_watch.py)
APPROVAL_FAILED = "approval-failed"
APPROVAL_USED = "approval-used"
MERGE_ACTION = "run: gh pr merge "
# The calls a grant may cover, by name: their first words. Each is held to the phone's scope too
# (phone_gh_problem): a plain command on the item's own PR, with only PHONE_MERGE_FLAGS.
AHEAD_ACTIONS: dict[str, list[str]] = {"merge": GH_MERGE, "ready": GH_READY}
AHEAD_VERBS = {"merge": "merge", "ready": "mark ready"}  # as I read them
PRE_APPROVAL_OFFERED = "pre-approval-offered"  # a grant offered for my yes on the phone (phone_proposals)
PRE_APPROVAL_DECLINED = "pre-approval-declined"  # my Reject of that offer
MAX_OFFER_ITEMS = 8  # an offer's card lists every PR it covers, whole
MAX_OFFER_LIST = 440  # the PRs' names together, so the card's body (600 characters) holds them all
MAX_AHEAD = timedelta(days=7)
DEFAULT_AHEAD = timedelta(hours=24)
DEFAULT_AHEAD_RUNS = 3
DEFAULT_AHEAD_ACTION = "merge"
MAX_AHEAD_RUNS = 10


@dataclass(frozen=True)
class Grant:
    """A pre-approval as its history entry records it."""

    at: str
    quote: str
    action: str
    until: str
    runs: int
    since: str  # where my words may start: my answer to the reply that named the covered PRs
    transcript: str  # the session they stand in
    verified: bool  # checked in that session when recorded
    via: str = ""  # PHONE_VIA: given on the phone, behind Face ID (phone_proposals), with no words to check
    answer: str = ""  # the phone's Answer record, which a relay's retry is known by

    @property
    def actions(self) -> tuple[str, ...]:
        """The calls it covers by name (AHEAD_ACTIONS): its action field holds them comma-separated."""
        return tuple(a for a in self.action.split(",") if a)

    @classmethod
    def of(cls, entry: dict[str, Any]) -> Grant:
        def text(key: str) -> str:
            return str(entry.get(key) or "")

        return cls(
            at=text("at"),
            quote=text("note"),
            action=text("action"),
            until=text("until"),
            runs=int(entry.get("runs") or 0),
            since=text("since") or text("at"),
            transcript=text("transcript"),
            verified=entry.get(VERIFIED_KEY) == entry.get("at"),
            via=text("via"),
            answer=text("answer"),
        )


def grant_entry(grant: Grant) -> dict[str, Any]:
    """The history entry's fields beside its event and time (ledger.record adds those)."""
    return {
        "action": grant.action,
        "until": grant.until,
        "runs": grant.runs,
        "since": grant.since,
        "transcript": grant.transcript,
        **({VERIFIED_KEY: grant.at} if grant.verified else {}),
        **({"via": grant.via, "answer": grant.answer} if grant.via else {}),
    }


def live_grant(item: Item, moment: datetime) -> Grant | None:
    """<item>'s latest pre-approval while it holds at <moment>: not revoked since, not past its time."""
    for entry in reversed(item.get("history") or []):
        event = entry.get("event")
        if event == PRE_APPROVAL_REVOKED:
            return None
        if event == PRE_APPROVED:
            grant = Grant.of(entry)
            try:
                return grant if datetime.fromisoformat(grant.until) > moment else None
            except ValueError:
                return None
    return None


def runs_since(item: Item, grant: Grant, action: str) -> int:
    """The <action> calls <grant> let through on <item>: auto-approved under PRE_APPROVAL since it was
    given. Counted per action, so that marking a PR ready never uses up a re-queue of its merge."""
    prefix = f"run: {' '.join(AHEAD_ACTIONS.get(action, []))} "
    return sum(
        1
        for entry in item.get("history") or []
        if entry.get("event") == AUTO_APPROVED
        and entry.get("note") == PRE_APPROVAL
        and str(entry.get("at") or "") >= grant.at
        and str(entry.get("action") or "").startswith(prefix)
    )


def spec_action(spec: dict[str, Any] | None) -> str:
    """The AHEAD_ACTIONS name of <spec>'s call (a gh command whose first words are one's), else ""."""
    if not isinstance(spec, dict) or spec.get("type") != RUN:
        return ""
    words = (plain_words(str(spec.get("command") or "")) or [])[:3]
    return next((name for name, first in AHEAD_ACTIONS.items() if first == words), "")


def last_merge_run(history: list[dict[str, Any]]) -> int | None:
    """The index of the last merge run in <history> (approved in chat, standing or ahead), or None."""
    runs = [
        i
        for i, entry in enumerate(history)
        if entry.get("event") in (APPROVAL_USED, AUTO_APPROVED)
        and str(entry.get("action") or "").startswith(MERGE_ACTION)
    ]
    return runs[-1] if runs else None


def requeue_problem(item: Item, reported_at: str = "") -> str | None:
    """Why another merge run on <item> would go too soon: its last merge run (by any approval) neither
    failed nor left the merge queue since (queue-watch's record), so it may still be queued; or the green
    report (<reported_at>) is from before that run, so nothing says the PR was fixed since (a conflict
    taken in, a real failure fixed, a flaky one re-checked). None: no run yet, or it may go again."""
    history = item.get("history") or []
    last = last_merge_run(history)
    if last is None:
        return None
    ran = str(history[last].get("at") or "")
    if not any(entry.get("event") in (APPROVAL_FAILED, QUEUE_DROPPED) for entry in history[last + 1 :]):
        return (
            f"its last merge run ({ran}) has neither failed nor left the merge queue (bosun queue-watch "
            "records a drop), so it may still be queued"
        )
    drop = last_drop(history, last)
    if drop is not None and drop.get("cause") == DROP_INFRA:
        return None  # no fault of the change: nothing to fix, nothing to report
    if reported_at <= ran:
        return (
            f"its window has not reported CI green since its last merge run ({ran}): hand it the fix (or a "
            "re-check of a flaky run) and wait for its report"
        )
    return None


def ahead_names(actions: str) -> list[str]:
    """<actions>' names (comma-separated), when each is one of AHEAD_ACTIONS; else []."""
    names = [a for a in actions.split(",") if a]
    return names if all(a in AHEAD_ACTIONS for a in names) else []


def ahead_scope_problem(item: Item, actions: str, spec: dict[str, Any] | None) -> str | None:
    """Why a grant for <actions> (comma-separated AHEAD_ACTIONS names) does not cover <spec> on <item>, or
    None: a plain `gh pr <action>` on the item's own PR, for one of them (phone_gh_problem's scope)."""
    if item.get("kind") != MY_PR_KIND:
        return "a pre-approval covers only my own PRs"
    names = ahead_names(actions)
    if not names:
        return f"a pre-approval covers only {', '.join(sorted(AHEAD_ACTIONS))}"
    if spec_action(spec) not in names:
        shown = " or ".join(" ".join(AHEAD_ACTIONS[a]) for a in names)
        return f"a pre-approval for {actions} covers only {shown} <its URL>"
    return phone_gh_problem(item, str((spec or {}).get("command") or ""))


def covered(item: Item, moment: datetime) -> Grant | None:
    """The live grant that covers <item>'s pending proposal, with runs left; None if none does. What the
    lists say of a covered proposal: it waits on bosun, not on me (needs_you_now)."""
    grant = live_grant(item, moment)
    proposal = item.get("proposal") or {}
    if grant is None or used_grant(proposal) or proposal.get("approval"):
        return None
    spec = proposal.get("spec")
    if (
        ahead_scope_problem(item, grant.action, spec)
        or runs_since(item, grant, spec_action(spec)) >= grant.runs
    ):
        return None
    return grant


def requeue_grant(item: Item, moment: datetime) -> Grant | None:
    """<item>'s live pre-approval of a merge with runs left: what lets a re-queue after a drop go without a
    new yes (bosun queue-watch's next step says so)."""
    grant = live_grant(item, moment)
    if grant is None or "merge" not in grant.actions or runs_since(item, grant, "merge") >= grant.runs:
        return None
    return grant


# A learning change being made in a task spawned from it (`ledger spawn <learn-id>`): the task's states that
# say it is under way (accepted, which only my word does, delegated) or made (done; `bosun learn done` then
# closes the learn). A task only proposed, declined or dropped makes nothing, so the learn waits on me again.
MAKING_TASK_STATES = ("accepted", "delegated", "done")
SPAWNED_EVENT = "spawned"
IN_PROGRESS_LABEL = "in progress in {task}"
# Its task done: what it made has landed or is ready, so the learn waits to be closed, not on my yes.
MADE_LABEL = (
    "made in {task}; once in effect (bosun's code: merged, bosun update run): bosun learn done '{id}'"
)
# The learning targets made by hand, which a task makes (lib/learn.py's APPLIED_BY_HAND; a test checks
# they agree); the others `bosun learn apply` makes itself.
BY_HAND_TARGETS = ("repo-change", "setup", "outreach", "ledger")


def made_by_hand(item: Item) -> bool:
    """Whether <item> is a learning change made by hand (BY_HAND_TARGETS), which a task makes."""
    return item.get("kind") == LEARNING_KIND and (item.get("fields") or {}).get("target") in BY_HAND_TARGETS


def making_task(item: Item, items: Mapping[str, Item] | None) -> str | None:
    """The task a learning change of <item>'s is made in: the newest one spawned from it since its proposal
    (`ledger spawn <learn-id>`, which records it in the learn's history; a link made otherwise does not
    count), while that task is accepted, delegated or done (MAKING_TASK_STATES). None without <items>."""
    proposal = item.get("proposal") or {}
    if items is None or not proposal or not made_by_hand(item):
        return None
    for task_id in spawned_since(item, str(proposal.get("proposed_at") or "")):
        if (items.get(task_id) or {}).get("state") in MAKING_TASK_STATES:
            return task_id
    return None


def making_label(item: Item, items: Mapping[str, Item] | None) -> str | None:
    """How a learning change made in a task reads (making_task), whether or not my yes to it is recorded: in
    progress there, or, once that task is done, made and waiting for `bosun learn done`; None when no task
    makes it."""
    task = making_task(item, items)
    if task is None:
        return None
    if ((items or {}).get(task) or {}).get("state") == "done":
        return MADE_LABEL.format(task=task, id=item.get("id"))
    return IN_PROGRESS_LABEL.format(task=task)


def spawned_since(item: Item, since: str) -> list[str]:
    """The tasks spawned from <item> (its history's spawned entries: '<task id>: <title>') at or after
    <since>, newest first."""
    entries = reversed(item.get("history") or [])
    found = (e for e in entries if e.get("event") == SPAWNED_EVENT and str(e.get("at") or "") >= since)
    return [str(e.get("note") or "").split(": ", 1)[0] for e in found]


def needs_you_now(
    item: Item, moment: datetime | None = None, items: Mapping[str, Item] | None = None
) -> bool:
    """needs_you, unless a pre-approval covers the proposal (covered), I said yes to it once a condition
    holds (approved_once) or, given the ledger's <items>, a learning change is being made in a task spawned
    from it (making_task)."""
    return (
        needs_you(item.get("proposal"))
        and covered(item, moment or clock()) is None
        and not approved_once(item)
        and making_task(item, items) is None
    )


def ahead_label(grant: Grant) -> str:
    return f"pre-approved until {grant.until}: bosun makes the call once the PR is ready"


def label_now(item: Item, moment: datetime | None = None, items: Mapping[str, Item] | None = None) -> str:
    """proposal_label, or what a covering pre-approval (ahead_label), a yes on a condition (once_label) or,
    for a learning change not yet approved, the task it is made in (making_task) makes of it."""
    grant = covered(item, moment or clock())
    if grant:
        return ahead_label(grant)
    making = making_label(item, items)
    if making:
        return making
    once = once_entry(item)
    return once_label(once) if once else proposal_label(item.get("proposal"))


def grant_covers_problem(item: Item, grant: Grant) -> str | None:
    """Why <grant> does not cover <item>'s pending proposal (its scope, its runs), or None."""
    spec = item["proposal"].get("spec")
    scope = ahead_scope_problem(item, grant.action, spec)
    if scope:
        return f"has a pre-approval that does not cover this call: {scope}"
    action = spec_action(spec)
    if runs_since(item, grant, action) >= grant.runs:
        return f"has used all {grant.runs} {action} runs of its pre-approval; propose it and get a new yes"
    return None


def grant_words_problem(grant: Grant, speaker: Speaker) -> str | None:
    """Why <grant>'s yes does not count now, or None: given on the phone (only `bosun phone answer` writes
    PHONE_VIA, which the guard keeps to the relay), or my quote still in the session it was recorded in."""
    if grant.via == PHONE_VIA:
        return None
    prompts = transcript_prompts(grant.transcript)
    if quote_verified({"at": grant.at, "quote": grant.quote}, grant.since, prompts, speaker, grant.verified):
        return None
    return f"has a pre-approval whose quote ({grant.quote!r}) does not count: {QUOTE_RULE}"


def ahead_ready_problem(
    item: Item, items: dict[str, Item], moment: datetime, checks: no_ci.PrChecks | None
) -> str | None:
    """Why <item>'s PR is not ready for a pre-approved call, or None: pr_ready, or a report of no CI with
    nothing open that GitHub bears out (<checks>, as the guard read the PR)."""
    if pr_ready(item, items):
        return None
    report = clean_report(item, items, CI_NONE)
    if report is None:
        return (
            "the PR is not ready: its window's latest report after the last hand-over must say CI green "
            "(or none, in a repository without CI) with nothing open"
        )
    problem = no_ci.problem(checks, pr_url(item["id"]), str(report.get("at") or ""), moment)
    return f"the PR is not ready: its window reported no CI, but {problem}" if problem else None


def pre_approval_problem(
    item: Item,
    items: dict[str, Item],
    moment: datetime,
    speaker: Speaker,
    checks: no_ci.PrChecks | None = None,
) -> str | None:
    """Why no pre-approval lets <item>'s matching proposal through now, or None."""
    grant = live_grant(item, moment)
    if grant is None:
        return "has no pre-approval that holds now"
    covers = grant_covers_problem(item, grant)
    if covers:
        return covers
    unready = ahead_ready_problem(item, items, moment, checks)
    if unready:
        return f"has a pre-approval, but {unready}"
    if spec_action(item["proposal"].get("spec")) == "merge":
        requeue = requeue_problem(item, str((pr_report(item, items) or {}).get("at") or ""))
        if requeue:
            return f"has a pre-approval, but {requeue}"
    return grant_words_problem(grant, speaker)


def waiting_for_yes(items: dict[str, Item], call: Call) -> list[Item]:
    """The items whose pending proposal is exactly <call>, neither approved in chat (approved() judges those)
    nor already made."""
    return [
        item
        for item, proposal in pending_specs(items)
        if call_matches(proposal["spec"], call.tool, call.tool_input)
        and not (proposal.get("approval") or used_grant(proposal))
    ]


def unchecked_pr(items: dict[str, Item], call: Call, moment: datetime) -> str:
    """The URL of the PR the guard must read on GitHub before pre_approved can judge <call>: one with a live
    pre-approval whose window reported no CI with nothing open. "" for any other call, which needs no read."""
    urls = (
        pr_url(item["id"])
        for item in waiting_for_yes(items, call)
        if live_grant(item, moment) and clean_report(item, items, CI_NONE)
    )
    return next(urls, "")


def pre_approved(items: dict[str, Item], call: Call, moment: datetime, speaker: Speaker) -> Verdict:
    """The pending proposal a pre-approval lets this call carry out, or why there is none."""
    problems = []
    for item in waiting_for_yes(items, call):
        problem = pre_approval_problem(item, items, moment, speaker, call.checks)
        if problem is None:
            return Verdict(AHEAD, item["id"], cls=PRE_APPROVAL)
        problems.append(f"{item['id']} {problem}")
    return Verdict(REFUSED, reason="; ".join(problems))


# After a number: a unit makes it a count or a length, not a PR ("3 runs", "2 days", "8h").
_NOT_A_COUNT = r"(?!\s*(?:runs?|times?|h|hrs?|hours?|d|days?|m|mins?|minutes?|w|weeks?)\b)"


def names_pr(words: str, item_id: str) -> bool:
    """Whether <words> name the PR <item_id> (a `mypr:` id): by that id, its URL, or its number standing
    alone ("253", "#253", "PR 253", "253," but not "2530", "v253", a time ("18:00") or a count or length
    ("3 runs", "8 hours"))."""
    if item_id in words or pr_url(item_id).casefold() in words.casefold():
        return True
    number = item_id.rsplit("#", 1)[-1]
    return re.search(rf"(?<![\w/.:-])#?{re.escape(number)}(?![\w:-]){_NOT_A_COUNT}", words) is not None


def grant_anchor(
    ids: list[str],
    prompts: PromptSource,
    speaker: Speaker,
    replies: ReplySource,
    moment: datetime,
    quote: str = "",
) -> datetime | None:
    """Where my words of a pre-approval may start: my last prompt before <moment> (within LATE_RECORD),
    when every one of <ids> is named, in my own words (<quote>, which the caller checks are in that
    prompt) or by its `mypr:` id in a reply of the turn they answered; else None. Whether the words say
    yes is the orchestrator's reading, by policy.md."""
    mine = mine_before(prompts, speaker, moment)
    if not mine:
        return None
    before = mine_before(prompts, speaker, mine[-1])
    turn_start = before[-1] if before else mine[-1] - LATE_RECORD
    shown = [normalize(r.text) for r in replies() if turn_start < r.at < mine[-1]]
    named = all(names_pr(quote, item_id) or any(item_id in text for text in shown) for item_id in ids)
    return mine[-1] if named else None


# ---- ci-infra-retry: a re-queue or re-run after an infrastructure failure -----------------------------
# docs/design/approvals.md section 7. A standing class, so off unless BOSUN_STANDING_CLASSES names it.

GH_RERUN = ["gh", "run", "rerun"]
RERUN_ACTION = "run: gh run rerun "
DROP_INFRA = ci_infra.INFRA  # bosun queue-watch's causes (lib/queue_watch.py)
PULL_REQUEST_EVENT = "pull_request"
REPO_NAME = re.compile(r"^[\w.-]+/[\w.-]+$")


def last_drop(history: list[dict[str, Any]], after: int) -> dict[str, Any] | None:
    """The last `queue-dropped` record in <history> after index <after>, or None."""
    drops = [entry for entry in history[after + 1 :] if entry.get("event") == QUEUE_DROPPED]
    return drops[-1] if drops else None


def yes_merge_run(history: list[dict[str, Any]]) -> int | None:
    """The index of the last merge run made on my yes (in chat, on the phone, or ahead), or None."""
    runs = [
        i
        for i, entry in enumerate(history)
        if str(entry.get("action") or "").startswith(MERGE_ACTION)
        and (
            entry.get("event") == APPROVAL_USED
            or (entry.get("event") == AUTO_APPROVED and entry.get("note") == PRE_APPROVAL)
        )
    ]
    return runs[-1] if runs else None


def is_retry(entry: dict[str, Any], prefix: str) -> bool:
    """<entry> records a call ci-infra-retry let through whose action starts with <prefix>."""
    return (
        entry.get("event") == AUTO_APPROVED
        and entry.get("note") == CI_INFRA_RETRY
        and str(entry.get("action") or "").startswith(prefix)
    )


def too_old(at: str, moment: datetime, hours: int) -> bool:
    """<at> is more than <hours> before <moment>, or not a time (which counts as too old)."""
    try:
        when = datetime.fromisoformat(at)
    except ValueError:
        return True
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    return moment - when > timedelta(hours=hours)


def requeue_bounds_problem(history: list[dict[str, Any]], standing: Standing, moment: datetime) -> str | None:
    """Why the merge on my yes no longer covers re-queues under ci-infra-retry (none, too old, its re-queues
    used), or None."""
    yes = yes_merge_run(history)
    if yes is None:
        return "has no merge that ran on your yes (in chat, on the phone or ahead of time)"
    at = str(history[yes].get("at") or "")
    if too_old(at, moment, standing.infra_hours):
        return f"had its merge on your yes at {at}, more than {standing.infra_hours} hours ago"
    if any(entry.get("event") == PRE_APPROVAL_REVOKED for entry in history[yes + 1 :]):
        return "had its pre-approval taken back since the merge on your yes"
    used = sum(1 for entry in history[yes + 1 :] if is_retry(entry, MERGE_ACTION))
    if used >= standing.infra_retries:
        cap = standing.infra_retries
        return f"has had {used} re-queues under {CI_INFRA_RETRY} since your yes (at most {cap})"
    return None


def drop_problem(item: Item, items: dict[str, Item], drop: dict[str, Any], command: str) -> str | None:
    """Why <drop> (the record after the last merge run) does not let <command> re-queue the PR, or None."""
    if plain_words(str(drop.get("command") or "")) != plain_words(command):
        return "this is not the merge its drop recorded, word for word"
    if phone_gh_problem(item, command):
        return (
            "only `gh pr merge <its URL>` with no flag but its merge method, --delete-branch or --auto goes "
        )
        "again on its own"
    # infrastructure: nothing to fix; a conflict or a real failure: the window's green report since
    return requeue_problem(item, str((pr_report(item, items) or {}).get("at") or ""))


def infra_requeue_problem(
    item: Item, items: dict[str, Item], command: str, standing: Standing, moment: datetime
) -> str | None:
    """Why ci-infra-retry does not let <item>'s merge proposal (<command>) re-queue it now, or None."""
    if item.get("kind") != MY_PR_KIND or not pr_ready(item, items):
        return "is not my open PR with a CI-green report after its last hand-over"
    history = item.get("history") or []
    bounds = requeue_bounds_problem(history, standing, moment)
    if bounds:
        return bounds
    last = last_merge_run(history)
    drop = last_drop(history, last) if last is not None else None
    if last is None or drop is None:
        return "has not left the merge queue since its last merge run (bosun queue-watch records a drop)"
    return drop_problem(item, items, drop, command)


def standing_requeue(items: dict[str, Item], call: Call, standing: Standing, moment: datetime) -> Verdict:
    """The pending merge proposal ci-infra-retry lets this call carry out, or why there is none."""
    problems = []
    for item, proposal in pending_specs(items):
        spec = proposal["spec"]
        if spec_action(spec) != "merge" or not call_matches(spec, call.tool, call.tool_input):
            continue
        if proposal.get("approval") or proposal.get("auto_approved") or used_grant(proposal):
            continue
        problem = infra_requeue_problem(item, items, str(spec.get("command") or ""), standing, moment)
        if problem is None:
            return Verdict(
                STANDING, item["id"], cls=CI_INFRA_RETRY, why="re-queued after an infrastructure drop"
            )
        problems.append(f"{item['id']} {problem}")
    return Verdict(REFUSED, reason="; ".join(problems) or "no pending merge proposal has exactly this call")


def rerun_target(words: list[str]) -> tuple[str, str] | None:
    """(owner/repo, run id) of exactly `gh run rerun <id> --failed --repo <owner/repo>` (the flags in any
    order, --repo or -R, with or without =), else None."""
    rest = words[len(GH_RERUN) :]
    if words[: len(GH_RERUN)] != GH_RERUN or not rest or not rest[0].isdigit():
        return None
    repo = rerun_repo(rest[1:])
    return (repo, rest[0]) if repo else None


def rerun_repo(flags: list[str]) -> str:
    """The repository of `--failed --repo <owner/repo>` (either order, -R, = or not), when that is all of
    <flags>; else ""."""
    words = [part for flag in flags for part in (flag.split("=", 1) if "=" in flag else [flag])]
    words = ["--repo" if word == "-R" else word for word in words]
    if words[:1] == ["--failed"]:
        words = words[1:] + words[:1]
    shape = words[::2] == ["--repo", "--failed"] and len(words[1::2]) == 1  # --repo <it> --failed, no more
    found = REPO_NAME.match(words[1]) if shape else None
    return found.group(0) if found else ""


def rerun_item(items: dict[str, Item], ci: ci_infra.RunFacts) -> Item | None:
    """The open my-pr item of the PR <ci>'s run is for, or None."""
    item = items.get(f"mypr:{ci.repo}#{ci.pr_number}") if ci.pr_number else None
    if item is None or item.get("kind") != MY_PR_KIND:
        return None
    return None if item.get("state") in TERMINAL_STATES[MY_PR_KIND] else item


def run_problem(ci: ci_infra.RunFacts, standing: Standing, moment: datetime) -> str | None:
    """Why <ci>'s run may not be re-run on its own (not a PR's run at its head, not done, too old, a real
    failure), or None."""
    run = ci.run_id
    if ci.event != PULL_REQUEST_EVENT:
        return f"run {run} is a {ci.event or 'non-PR'} run: only a PR's own runs are re-run on their own"
    if ci.pr_state != "open" or not ci.head_sha or ci.head_sha != ci.pr_head:
        return f"run {run} is not a run of the open PR's current head"
    if ci.status != "completed":
        return f"run {run} has not finished"
    if too_old(ci.created_at, moment, standing.infra_hours):
        return f"run {run} started at {ci.created_at}, more than {standing.infra_hours} hours ago"
    return verdict_problem(run, ci.verdict)


def verdict_problem(run: str, verdict: ci_infra.Verdict) -> str | None:
    """Why what <run>'s jobs say of it (<verdict>) is no reason to re-run it on its own, or None."""
    if verdict.kind == ci_infra.RETRIED:
        return f"run {run} has nothing to run again ({verdict.why})"
    if verdict.kind != ci_infra.INFRA:
        return f"run {run} did not fail for infrastructure ({verdict.why}): that goes to you"
    return None


def standing_rerun(
    items: dict[str, Item],
    words: list[str],
    standing: Standing,
    ci: ci_infra.RunFacts | None,
    moment: datetime,
) -> Verdict:
    """Whether ci-infra-retry lets `gh run rerun` through: a run of my open PR at its head that failed for
    infrastructure (<ci>, as the guard read it), within the re-runs and hours allowed."""
    target = rerun_target(words)
    if target is None:
        return Verdict(
            REFUSED, reason="only `gh run rerun <run id> --failed --repo <owner/repo>` can go on its own"
        )
    if ci is None or (ci.repo, ci.run_id) != target:
        return Verdict(REFUSED, reason=f"bosun could not read run {target[1]} of {target[0]}")
    item = rerun_item(items, ci)
    if item is None:
        return Verdict(REFUSED, reason=f"run {ci.run_id} is not a run of an open PR of mine in the ledger")
    problem = run_problem(ci, standing, moment) or reruns_problem(item, standing, moment)
    if problem:
        return Verdict(REFUSED, reason=problem)
    return Verdict(STANDING, item["id"], cls=CI_INFRA_RETRY, why=ci.verdict.why)


def reruns_problem(item: Item, standing: Standing, moment: datetime) -> str | None:
    """Why <item> has no re-run left under ci-infra-retry (those in the last hours), or None."""
    hours = standing.infra_hours
    recent = [
        entry
        for entry in item.get("history") or []
        if is_retry(entry, RERUN_ACTION) and not too_old(str(entry.get("at") or ""), moment, hours)
    ]
    if len(recent) < standing.infra_retries:
        return None
    return f"{item['id']} has had {len(recent)} re-runs under {CI_INFRA_RETRY} in {hours} hours"


def standing_retry(items: dict[str, Item], call: Call, standing: Standing, moment: datetime) -> Verdict:
    """ci-infra-retry's verdict on a re-run or a merge; no reason for any other call (not its kind)."""
    words = plain_command(call)
    if words and words[: len(GH_RERUN)] == GH_RERUN:
        return standing_rerun(items, words, standing, call.run, moment)
    if words and words[: len(GH_MERGE)] == GH_MERGE:
        return standing_requeue(items, call, standing, moment)
    return Verdict(REFUSED)


# ---- a grant offered on the phone -----------------------------------------------------------------------
#
# The orchestrator may offer a pre-approval for my yes on the phone (`ledger pre-approve <id>... --offer`): a
# `pre-approval-offered` entry on each covered PR, sharing the offer's fields. bosun's report sends it as a
# proposal ask whose card bosun writes from those fields (the PRs, the calls, until when, the runs), never
# from the orchestrator's text; Approve behind Face ID records the grant (`via: phone`) on each, Reject a
# `pre-approval-declined`. It is open while every PR is open and still has it as its latest grant entry.
# My yes to it may also come in chat (`ledger pre-approve <id>... --quote`): the offer already names the PRs,
# the calls, until when and the runs, so my words are checked as for `ledger approve` (typed after the offer),
# not for the PRs' names (offers_on, offer_words_since).


@dataclass(frozen=True)
class Offer:
    """A pre-approval offered for my yes on the phone, as each covered PR's history entry records it."""

    at: str
    items: tuple[str, ...]
    action: str
    until: str
    runs: int

    @classmethod
    def of(cls, entry: dict[str, Any]) -> Offer:
        return cls(
            at=str(entry.get("offered") or entry.get("at") or ""),  # shared by every PR's entry
            items=tuple(i for i in str(entry.get("items") or "").split(",") if i),
            action=str(entry.get("action") or ""),
            until=str(entry.get("until") or ""),
            runs=int(entry.get("runs") or 0),
        )

    def entry(self) -> dict[str, Any]:
        """The history entry's fields beside its event and time."""
        return {
            "offered": self.at,
            "items": ",".join(self.items),
            "action": self.action,
            "until": self.until,
            "runs": self.runs,
        }

    def digest(self) -> str:
        """What a phone answer is tied to: another offer is another ask."""
        return text_hash(json.dumps(self.entry(), sort_keys=True))


GRANT_EVENTS = frozenset({PRE_APPROVED, PRE_APPROVAL_REVOKED, PRE_APPROVAL_OFFERED, PRE_APPROVAL_DECLINED})


def latest_offer(item: Item) -> Offer | None:
    """<item>'s offer, when its latest grant entry is one (no grant, revoke or Reject since)."""
    for entry in reversed(item.get("history") or []):
        if entry.get("event") in GRANT_EVENTS:
            return Offer.of(entry) if entry.get("event") == PRE_APPROVAL_OFFERED else None
    return None


def offer_problem(offer: Offer, items: dict[str, Item], moment: datetime) -> str | None:
    """Why <offer> can no longer be answered, or None: its time past, or a PR closed or offered again."""
    try:
        if datetime.fromisoformat(offer.until) <= moment:
            return "its time has passed"
    except ValueError:
        return "its time is unreadable"
    for item_id in offer.items:
        item = items.get(item_id)
        if not item or item.get("kind") != MY_PR_KIND or item.get("state") in TERMINAL_STATES[MY_PR_KIND]:
            return f"{item_id} is no longer an open PR of mine"
        if latest_offer(item) != offer:
            return f"{item_id} was offered again, granted or declined since"
    return None


def open_offers(items: dict[str, Item], moment: datetime) -> list[tuple[Item, Offer]]:
    """Each open offer once, on its first PR (its anchor), oldest PR first as the ledger lists them."""
    found = []
    for item in items.values():
        offer = latest_offer(item) if isinstance(item, dict) else None
        anchored = offer is not None and offer.items[:1] == (item.get("id"),)
        if offer and anchored and not offer_problem(offer, items, moment):
            found.append((item, offer))
    return found


def offers_on(ids: Iterable[str], items: dict[str, Item], moment: datetime) -> dict[str, Offer]:
    """The open offer of each of <ids>, or none at all unless every one has one: my yes in chat to some offers
    says nothing of a PR that was never offered."""
    found: dict[str, Offer] = {}
    for item_id in ids:
        offer = latest_offer(items[item_id])
        if offer is None or offer_problem(offer, items, moment):
            return {}
        found[item_id] = offer
    return found


def offer_words_since(
    offers: Mapping[str, Offer], quote: str, prompts: PromptSource, speaker: Speaker, moment: datetime
) -> str | None:
    """From when my words count as an answer to every one of <offers> (the last of them), when <quote> is my
    words typed since then (quote_verified, the check `ledger approve` makes); else None. Which of the
    offered PRs they say yes to is the orchestrator's reading, by policy.md."""
    since = max((offer.at for offer in offers.values()), default="")
    words = {"at": moment.isoformat(timespec="seconds"), "quote": quote}
    return since if since and quote_verified(words, since, prompts, speaker) else None


@dataclass(frozen=True)
class AheadTerms:
    """What a pre-approval gives on a PR: the calls (comma-separated, AHEAD_ACTIONS), until when, the runs."""

    action: str
    until: str
    runs: int


def by_terms(terms: Mapping[str, AheadTerms]) -> list[tuple[AheadTerms, list[str]]]:
    """The PRs of <terms> under each distinct terms, in the order given."""
    groups: dict[AheadTerms, list[str]] = {}
    for item_id, given in terms.items():
        groups.setdefault(given, []).append(item_id)
    return list(groups.items())


def ahead_question(terms: Mapping[str, AheadTerms]) -> str:
    """The one question that asks me for a pre-approval on <terms>. It names each PR by its `mypr:` id, so
    that a bare yes to the reply that holds it counts (grant_anchor)."""
    parts = []
    for given, ids in by_terms(terms):
        verbs = " and ".join(AHEAD_VERBS[action] for action in given.action.split(","))
        until = datetime.fromisoformat(given.until).astimezone().strftime("%a %d %b %H:%M")
        parts.append(f"{verbs} {', '.join(ids)} until {until}, up to {given.runs} run(s) per PR and call")
    return f"May bosun {'; and '.join(parts)}, each once its PR is ready, without asking you again?"


def ahead_commands(terms: Mapping[str, AheadTerms]) -> str:
    """What records my yes to ahead_question, a command per distinct terms."""
    return "; then ".join(
        f"bosun ledger pre-approve {' '.join(shlex.quote(i) for i in ids)} --quote '<my words>' "
        f"--action {given.action} --until {given.until} --runs {given.runs}"
        for given, ids in by_terms(terms)
    )
