#!/usr/bin/env python3
"""Work-item ledger for the bosun orchestrator: stable ids, per-kind state machines,
processed-source bookkeeping and pending proposals that need human approval.

Usage and commands: the header of libexec/bosun-ledger (`bosun ledger --help`).
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import activity
import agent_state
import approval_words
import approvals
import change_log
import claude_state
import compact_context
import decisions
import event_model
import events
import findings
import ledger_changes
import lineage
import projects
import redact
import repo_mask
import tickets
import update_gate
import validation
import workstreams
import ws_summary
from change_log import (
    ADOPT,
    ChangeLogError,
    Edit,
    behind,
    changed_outside,
    position_in,
    reader_rebuilds,
    refusal,
    stamped,
    starts_again,
    unencodable,
)
from journal import (
    REPLICA_FILE,
    Journal,
    JournalError,
    Transaction,
    flush_to_disk,
    new_replica_id,
    replace_durably,
    replica_id,
)
from ledger_changes import MAX_HISTORY as MAX_HISTORY, trim_history as trim_history  # noqa: PLC0414 re-exported
from lineage import Index, LineageError, Link
from projects import ProjectError
from tickets import TicketError
from validation import Finding, differing, finding, first_difference
from workstreams import WorkstreamError


DEFAULT_PRUNE_DAYS = 30
DEFAULT_TICKET_STALE_HOURS = 24.0
CHECKIN_OVERLAP = timedelta(minutes=15)
# The Slack scan window (BOSUN_SLACK_LOOKBACK_HOURS, BOSUN_SLACK_MAX_LOOKBACK_HOURS).
DEFAULT_LOOKBACK_HOURS = 24.0
DEFAULT_MAX_LOOKBACK_HOURS = 96.0
SCAN_RUNS = ("check-in", "morning")
# Report fields are one line each; detail belongs in the PR, the review or a report file.
MAX_SUMMARY_LENGTH = 500
MAX_RESULT_LENGTH = 300
# A report's CI status (`report --ci`): what the window saw on its pushed commit. Standing approvals
# (lib/approvals.py) need green on the PR's latest report.
CI_STATES = ("green", "red", "pending", "none")
COMPACT_ROW_CHARS = 220  # one row of the post-compaction block (lib/compact_context.py)
# History events that hand work to a repo session. A hand-over ends with a report, or when the item
# reaches a state that shows the work done (the kind's `work_done`, or a terminal state).
HANDOVER_EVENTS = ("delegated", "update", "moved")
# What the task needs to be sent again (to another window), kept with the delegation.
TASK_HEADER_FIELDS = ("ask", "link", "requester", "details")
REPO_ITEM_ID = re.compile(r"^(?:review|mypr|ghissue):([^/#]+/[^#]+)#\d+$")
FYI_CLASS = "fyi"
# Outreach: the addressee, subject, options, refs and answer are one line each; details may run on.
MAX_LINE_LENGTH = 500
MAX_DETAILS_LENGTH = 4000
# Where an outreach message goes, and what its --ref is. A new channel is one more row here, plus
# its row in the send/reply table of orchestrator/plugin/commands/chores.md.
CHANNELS = {
    "slack": "a Slack message or thread reply; ref: its permalink",
    "email": "an email; ref: its message id, or subject and sent time",
    "jira": "a Jira comment; ref: the comment URL",
    "github": "a GitHub PR or issue comment; ref: the comment URL",
    "confluence": "a Confluence page comment; ref: the comment URL",
    "other": "anything else, e.g. said in a meeting; ref: where and when",
}
# info-ack: they confirm they saw it (a reply is expected); fyi: one-way, done once sent.
PURPOSES = ("question", "decision", "clarification", "approval", "review", "info-ack", "fyi")
ONE_WAY_PURPOSE = "fyi"
REVIEW_PURPOSE = "review"  # a review request: owed no more once its PR merged or closed
# The one-line separator of --field options=... on upsert, as the outreach listing shows them.
OPTIONS_SEPARATOR = "|"
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 86400
WEEKEND_START = 5  # date.weekday(): Monday is 0, Saturday 5
# Slack permalinks: .../archives/<channel>/p<ts without the dot>[?thread_ts=<ts>&cid=<channel>]
SLACK_PERMALINK = re.compile(r"/archives/(?P<channel>[A-Z0-9]+)/p(?P<ts>\d{7,})")
SLACK_THREAD_TS = re.compile(r"[?&]thread_ts=(?P<ts>\d+\.\d+)")
SLACK_TS_DECIMALS = 6
DM_CHANNEL_PREFIX = "D"
# --at: when a message went out or a reply came, if earlier than its recording. A date and a time
# (no seconds needed); without an offset it is local time.
GIVEN_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
CLOCK_TIME = re.compile(r"^\d{1,2}:\d{2}$")  # --since 10:40: today, local time
GIVEN_TIME_HELP = "an ISO 8601 time with an offset (2026-10-15T12:20+01:00) or local 'YYYY-MM-DD HH:MM'"
# Where a message or reply time came from, kept in the history entry next to it (time_from).
TIME_FROM_OPTION = "--at"
TIME_FROM_SLACK = "slack ref"

Item = dict[str, Any]
Ledger = dict[str, Any]

# The version of what ledger.json holds on disk, written to it as "version": bumped, with a
# migration, when format_digest changes (tests/unit/test_store_formats.py; CLAUDE.md, "A data format change").
# 2: a decision's recommended option (fields.recommended) and a proposal's recap (proposal.recap). 3: a
# proposal's mark that its step needs the Mac unlocked (proposal.needs_unlocked_mac). A comment never goes on
# the line itself: another version reads it as text (update_facts.formats_in).
LEDGER_FORMAT = 3
# The journal every write goes through (lib/journal.py, docs/design/sync.md): the ledger's stream;
# the version of the rules its changes are checked against when rebuilt (RULES: KINDS' transitions
# and lineage's link rules), bumped by hand when a change to them would rebuild old changes
# differently (a test pins their digest to it); and the command of the transaction that puts a
# ledger from before journals in it (a change made to ledger.json outside the journal is
# change_log.ADOPT, as in the knowledge base).
LEDGER_STREAM = "ledger"
LEDGER_FILE = "ledger.json"
LOCK_FILE = "ledger.lock"
RULES_VERSION = 3
GENESIS = "genesis"


@dataclass(frozen=True)
class ScanWindow:
    """The morning lookback and the cap after a long absence, in hours."""

    lookback_hours: float = DEFAULT_LOOKBACK_HOURS
    max_lookback_hours: float = DEFAULT_MAX_LOOKBACK_HOURS


@dataclass
class Store:
    """Where the ledger lives and which repositories it tracks. Set by configure(): main() takes
    them from the environment (`bosun ledger` passes them)."""

    state_dir: Path = Path()
    mask: str = ""
    # BOSUN_TICKET_STATUS_MAP and BOSUN_TICKET_STALE_HOURS (tickets).
    status_map: str = ""
    stale_hours: float = DEFAULT_TICKET_STALE_HOURS
    # BOSUN_EVENTS_ENABLED: append events for the orchestrator (lib/events.py); and the tmux
    # window the command runs in, if any (`bosun ledger` finds it), as their origin.
    events_enabled: bool = False
    caller_window: str = ""
    # How far back a chores run's Slack scan reaches (configure_scan).
    scan: ScanWindow = ScanWindow()
    # BOSUN_CONFIG_DIR: where the site's workstream rules live (workstreams.json); unset: none.
    config_dir: Path | None = None
    # BOSUN_TICKET_OWNED_PROJECTS (tickets.parse_owned): empty, every project is ours.
    owned_projects: frozenset[str] = frozenset()
    # BOSUN_ORCHESTRATOR_DIR: whose transcripts resolve-carried-out reads; unset: none.
    orchestrator_dir: str = ""
    # What the journal records as the command of each write ("ledger transition", "guard"): set
    # with configure_command by each command that configures the ledger; unset, unnamed.
    command: str = ""
    # BOSUN_ORCHESTRATOR and BOSUN_DRAIN_PROMPT (configure_approvals): what `ledger approve` needs to
    # tell my prompts from what bosun pasted into the orchestrator, as the guard does.
    orchestrator: str = ""
    drain_prompt: str = ""

    @property
    def rules_file(self) -> Path | None:
        return self.config_dir / workstreams.RULES_FILE if self.config_dir else None

    @property
    def ledger_file(self) -> Path:
        return self.state_dir / LEDGER_FILE

    @property
    def journal_dir(self) -> Path:
        """The journal every write goes through (lib/journal.py); ledger.json is its rebuild."""
        return self.state_dir / "journal" / LEDGER_STREAM

    @property
    def view(self) -> Path:
        return self.state_dir / "ledger.md"

    @property
    def lock(self) -> Path:
        return self.state_dir / LOCK_FILE

    @property
    def backup(self) -> Path:
        """The previous version of ledger.json, kept by every write."""
        return self.state_dir / f"{LEDGER_FILE}.bak"


STORE = Store()
# A repo window's live Claude status, by window name (tests replace it).
STATUS_OF: activity.StatusOf = agent_state.live_status


def configure(
    state_dir: str | os.PathLike[str],
    mask: str = "",
    status_map: str = "",
    stale_hours: float = DEFAULT_TICKET_STALE_HOURS,
    *,
    events_enabled: bool = False,
    caller_window: str = "",
) -> None:
    """Point the ledger at <state_dir> and set the repo mask, ticket and event settings, and the
    default scan window, no site config dir and unnamed writes (used by main and by tests)."""
    STORE.config_dir = None
    STORE.owned_projects = frozenset()
    STORE.orchestrator_dir = ""
    STORE.command = ""
    STORE.orchestrator = ""
    STORE.drain_prompt = ""
    STORE.state_dir = Path(state_dir)
    STORE.mask = mask
    STORE.status_map = status_map
    STORE.stale_hours = stale_hours
    STORE.events_enabled = events_enabled
    STORE.caller_window = caller_window
    STORE.scan = ScanWindow()


def configure_site(config_dir: str | os.PathLike[str] | None) -> None:
    """Set the site's config dir (BOSUN_CONFIG_DIR), where workstreams.json lives."""
    STORE.config_dir = Path(config_dir) if config_dir else None


def configure_tickets(owned_projects: str, orchestrator_dir: str = "") -> None:
    """Set the projects we own (BOSUN_TICKET_OWNED_PROJECTS) and the orchestrator's folder
    (BOSUN_ORCHESTRATOR_DIR, where resolve-carried-out finds its transcripts)."""
    STORE.owned_projects = tickets.parse_owned(owned_projects)
    STORE.orchestrator_dir = orchestrator_dir


def configure_scan(lookback_hours: float, max_lookback_hours: float) -> None:
    """Set the Slack scan window (BOSUN_SLACK_LOOKBACK_HOURS, ..._MAX_LOOKBACK_HOURS)."""
    STORE.scan = ScanWindow(lookback_hours, max_lookback_hours)


def configure_approvals(orchestrator: str, drain_prompt: str) -> None:
    """Set the orchestrator's window (BOSUN_ORCHESTRATOR), whose pasted prompts are not mine, and the
    drain prompt (BOSUN_DRAIN_PROMPT), which `ledger approve` leaves out as the guard does."""
    STORE.orchestrator = orchestrator
    STORE.drain_prompt = drain_prompt


def configure_command(command: str) -> None:
    """Name this process's writes in the journal ("ledger transition", "guard", "hook")."""
    STORE.command = command


def emit(kind: str, item: str = "", window: str = "", summary: str = "", detail: str = "") -> None:
    """With events on, queue an event for the orchestrator; a failure never fails the command.
    <detail> is what the orchestrator needs besides the summary to act on the event's line."""
    if not STORE.events_enabled:
        return
    try:
        event = event_model.new_event(
            kind,
            item=item,
            window=window,
            origin=STORE.caller_window,
            summary=summary,
            detail=detail,
        )
        events.append(STORE.state_dir, event)
    except (OSError, event_model.EventsError) as exc:
        print(f"ledger: warning: could not queue the {kind} event for {item}: {exc}", file=sys.stderr)


# A re-review must point at a request made after my last review.
REREVIEW_EVIDENCE = (
    "a new, explicit request (e.g. GitHub re-requested review at <time>, or Slack <permalink> after "
    "the last review). An old message still in the scan window is not evidence."
)
USER_EVIDENCE = "user:"
REPLY_EVIDENCE = (
    "a reference to the reply on its channel (Slack permalink, email message id, comment URL), "
    "or, if I told you, 'user: <what I said>'"
)

# kind -> id prefix, the Slack class whose messages link to it, initial state, terminal states,
# allowed transitions (from -> set of to), the transitions that must carry --evidence (and what
# counts), fields a state needs, states entered only with a pending proposal, the "escape"
# state that is reachable from every other state, and the terminal states that record a fact
# (a PR merged or closed) and so are allowed while outreach is open (`facts`).
KINDS: dict[str, dict[str, Any]] = {
    "review-request": {
        "description": "Someone asked me to review their PR.",
        "id_format": "review:<owner>/<repo>#<number>",
        "source_class": "pr-review",
        "initial": "requested",
        "terminal": {"closed", "dismissed"},
        "facts": {"closed"},
        "transitions": {
            "requested": {"delegated", "reviewed", "closed"},
            # back to requested when handing it to a repo session failed
            "delegated": {"requested", "reviewed", "closed"},
            "reviewed": {"rereview-requested", "closed"},
            "rereview-requested": {"delegated", "reviewed", "closed"},
            "dismissed": {"requested"},
        },
        "evidence_required": {("reviewed", "rereview-requested")},
        "evidence": REREVIEW_EVIDENCE,
        "work_done": {"reviewed"},
    },
    "td-review": {
        "description": "Someone asked me to review a tech design (usually a Confluence page).",
        "id_format": "td:<confluence-page-id>",
        "source_class": "td-review",
        "initial": "requested",
        "terminal": {"closed", "dismissed"},
        "transitions": {
            "requested": {"prepared", "commented", "closed"},
            "prepared": {"commented", "closed"},
            "commented": {"rereview-requested", "closed"},
            "rereview-requested": {"prepared", "commented", "closed"},
            "dismissed": {"requested"},
        },
        "evidence_required": {("commented", "rereview-requested")},
        "evidence": REREVIEW_EVIDENCE,
        "work_done": {"commented"},
    },
    "my-pr": {
        "description": "My own open PR, tracked until merged or closed.",
        "id_format": "mypr:<owner>/<repo>#<number>",
        "source_class": "my-pr",
        "initial": "awaiting-review",
        "terminal": {"merged", "closed", "dismissed"},
        "facts": {"merged", "closed"},
        "transitions": {
            "awaiting-review": {"changes-requested", "approved", "merged", "closed"},
            "changes-requested": {"addressing", "awaiting-review", "approved", "merged", "closed"},
            "addressing": {"awaiting-review", "changes-requested", "approved", "merged", "closed"},
            "approved": {"changes-requested", "awaiting-review", "merged", "closed"},
            "dismissed": {"awaiting-review"},
        },
        "evidence_required": set(),
        "work_done": {"awaiting-review", "approved"},
    },
    "mention": {
        "description": "Any other mention that may need my attention.",
        "id_format": "slack:<channel-id>/<message-ts>",
        "source_class": "mention",
        "initial": "new",
        "terminal": {"done", "dismissed"},
        "transitions": {
            "new": {"surfaced", "done"},
            "surfaced": {"done"},
            "dismissed": {"new"},
        },
        "evidence_required": set(),
        "work_done": set(),
    },
    "outreach": {
        "description": (
            "Something sent to someone outside this machine that we wait on: a question, decision, "
            "clarification, approval, review or acknowledgement, by Slack, email, a Jira/GitHub/"
            "Confluence comment, or other. Create it with `ledger reach-out` (alias `ask`); record "
            "each message with `ledger sent`, the reply with `ledger replied`. A one-way message "
            "(purpose fyi) waits on nobody: `ledger sent` moves it on to applied."
        ),
        "id_format": "out:<parent-id>/<id>, or out:<YYYY-MM-DD>/<id> for outreach that belongs to no item",
        "source_class": "outreach",
        "initial": "draft",
        "terminal": {"applied", "no-reply", "dropped"},
        "escape": "dropped",
        "transitions": {
            # proposed: the outgoing message is a proposal awaiting my approval (`ledger propose`
            # moves a draft there; rejecting or withdrawing the proposal moves it back)
            "draft": {"proposed", "sent", "replied"},
            "proposed": {"draft", "sent", "replied"},
            # no-reply: given up after the last nudge (my call); a late reply still counts.
            # applied: only a one-way message (purpose fyi), which needs no reply
            "sent": {"replied", "no-reply", "applied"},
            # back to sent: the reply raised a follow-up in the same conversation
            "replied": {"sent", "applied"},
            "no-reply": {"replied"},
        },
        "evidence_required": {(state, "replied") for state in ("draft", "proposed", "sent", "no-reply")},
        "evidence": REPLY_EVIDENCE,
        "required_fields": {"sent": ("messages",), "replied": ("answer",)},
        "requires_proposal": {"proposed"},
        "work_done": set(),
    },
    decisions.KIND: {
        "description": (
            "A choice only I can make, put to me with its options (2-6, each a short button): an open "
            "point of a report, a choice between ways to do the work, a question a window asks me. "
            "Record it with `ledger decide` (a repo session or the orchestrator); it shows on my phone "
            "at once. My answer: `ledger decided` (in chat), or recorded by bosun from the phone; "
            "`bosun delegate --update <decision id>` hands it to the window holding the parent, which "
            "marks it applied. It approves nothing: an action it leads to is still proposed."
        ),
        "id_format": "decision:<parent-id>/<id>, or decision:<YYYY-MM-DD>/<id> for one of no item",
        "source_class": "decision",
        "initial": decisions.OPEN,
        "terminal": {decisions.APPLIED, decisions.DROPPED},
        "escape": decisions.DROPPED,
        "transitions": {
            decisions.OPEN: {decisions.DECIDED},
            # back to open: my answer raised a follow-up question in the same decision
            decisions.DECIDED: {decisions.OPEN, decisions.APPLIED},
            decisions.DROPPED: {decisions.OPEN},
        },
        "evidence_required": {(decisions.OPEN, decisions.DECIDED)},
        "evidence": decisions.EVIDENCE,
        "required_fields": {decisions.DECIDED: ("answer",)},
        "work_done": set(),
    },
    "learning": {
        "description": (
            "A change `bosun learn` proposes from what it saw in recent sessions (a memory note, "
            "a rule, a setup change, outreach), with its evidence; created with the change as its "
            "pending proposal. Close it only with `bosun learn apply|done|reject <id>`."
        ),
        "id_format": "learn:<YYYY-MM-DD>/<id>",
        "source_class": "learning",
        "initial": "proposed",
        "terminal": {"applied", "rejected", "dismissed"},
        "transitions": {"proposed": {"applied", "rejected"}, "rejected": {"proposed"}},
        "evidence_required": set(),
        "work_done": set(),
    },
    "task": {
        "description": (
            "Work we decided to do that has no artifact of its own yet: what a colleague asked of us "
            "in a reply or mention, what I told you to do, a follow-up a repo session found. Create "
            "it with `ledger spawn <from-id>` (provenance: spawned_from). Only my word accepts it; "
            "`bosun delegate` moves an accepted task to delegated (as new-work), and its PR is "
            "linked with `ledger link <task> produces <mypr>`. Done when what it produced landed, or "
            "its report answered the ask."
        ),
        "id_format": "task:<YYYY-MM-DD>/<id>",
        "source_class": "task",
        "initial": "proposed",
        "terminal": {"done", "declined", "dropped"},
        "escape": "dropped",
        "transitions": {
            "proposed": {"accepted", "declined"},
            # accepted -> delegated: `bosun delegate` (record-delegation) does it
            "accepted": {"delegated", "done"},
            # back to accepted: taken back from the window, to hand over again
            "delegated": {"accepted", "done"},
            "declined": {"proposed"},
        },
        "evidence_required": {("proposed", "accepted")},
        "evidence": "my approval, as 'user: <what I said>' (someone else's message never accepts work)",
        "evidence_from_me": {"accepted"},
        # entering accepted carries out the pending proposal; declined rejects it
        "resolves_proposal": {"accepted": "done", "declined": "rejected"},
        "work_done": set(),
    },
    "ticket": {
        "description": (
            "An item in an external tracker (Jira, GitHub issues), mirrored read-only: its state is "
            "the tracker's status category, recorded only by `ledger ticket-sync` from what the "
            "orchestrator read there (never `transition`). Work items point at it with `ledger link "
            "<id> tracks <ticket-id>`; where they disagree, `ledger tickets --mismatch` names the "
            "change to propose. Bosun never changes the ticket itself."
        ),
        "id_format": "<system>:<key>: jira:<PROJECT>-<n>, ghissue:<owner>/<repo>#<n>",
        "source_class": "ticket",
        "initial": tickets.UNSYNCED,
        "terminal": set(tickets.CLOSED),
        "escape": "cancelled",
        "facts": set(tickets.CLOSED),
        "mirror": True,
        "transitions": {
            state: set(tickets.CATEGORIES) - {state} for state in (tickets.UNSYNCED, *tickets.CATEGORIES)
        },
        "evidence_required": set(),
        "work_done": set(),
    },
    "workstream": {
        "description": (
            "A time-bound effort I drive (e.g. 'Widget search'), grouping items for "
            "stand-up summaries and stats. Created with `ledger ws add <slug> --title ...`; an item "
            "joins one with `ledger link <id> part_of <ws>` (one per item; tag the root, what came "
            "from it inherits). Not a Jira epic (a workstream may name one with --epic) and not a "
            "product area (it is part of one, --area). `ledger ws set-state` pauses or finishes it."
        ),
        "id_format": "ws:<slug>",
        "source_class": "workstream",
        "initial": workstreams.ACTIVE,
        "terminal": {workstreams.DONE},
        "escape": workstreams.DONE,
        "transitions": {
            workstreams.ACTIVE: {workstreams.PAUSED, workstreams.DONE},
            workstreams.PAUSED: {workstreams.ACTIVE, workstreams.DONE},
            workstreams.DONE: {workstreams.ACTIVE},
        },
        "evidence_required": set(),
        "work_done": set(),
    },
    "project": {
        "description": (
            "Something I work on that lasts: a name, the repos it lives in, and the windows that work on "
            "it (docs/design/projects.md). Made with `ledger project add <slug> --title ...`, proposed until "
            "I say yes (`ledger project set-state <p> active`, from a terminal or with --quote of my words). "
            "An item belongs to the project its repo is in; one with no repo of its own: `ledger link <id> "
            "in_project <p>`. Beside workstreams, not one of them."
        ),
        "id_format": "proj:<slug>",
        "source_class": "project",
        "initial": projects.PROPOSED,
        "terminal": {projects.ARCHIVED},
        "escape": projects.ARCHIVED,
        "transitions": projects.TRANSITIONS,
        "evidence_required": set(),
        "work_done": set(),
    },
}
OUTREACH_KIND = "outreach"
WORKSTREAM_KIND = "workstream"
PROJECT_KIND = "project"
LEARNING_KIND = "learning"
TASK_KIND = "task"
TICKET_KIND = "ticket"
# The end of a task or outreach id: a number (made before ids were minted) or six Crockford base32
# characters (change_log.mint_suffix).
ID_SUFFIX = r"([1-9]\d*|[0-9a-hjkmnp-tv-z]{6})"
TASK_ID = re.compile(rf"^task:\d{{4}}-\d{{2}}-\d{{2}}/{ID_SUFFIX}$")
# A report result that is a GitHub PR: the PR a task (or other work) produced.
PR_URL = re.compile(r"https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/pull/(?P<number>\d+)(?:[/?#\s]|$)")
# A drop note that names what took the item over, recorded as a link too: its work went on as part
# of the other item (folded_into), or it was the same item twice (duplicate_of).
MERGED_INTO = re.compile(r"\b(?P<how>merged into|folded into|duplicate of)\s+'?(?P<id>[^\s']+)")
NOTE_RELATIONS = {
    "merged into": lineage.FOLDED_INTO,
    "folded into": lineage.FOLDED_INTO,
    "duplicate of": lineage.DUPLICATE_OF,
}
# The delegate command in a proposal: the work it stood for.
DELEGATE_PROPOSAL = "bosun delegate"
# Kinds whose report results name their own PR or review, not new work.
OWN_PR_KINDS = ("my-pr", "review-request")
# out:<scope>/<id>: the scope is the parent's id, or the UTC day it was created for outreach without
# one (no item id looks like a date: every one starts with its kind's prefix and a colon).
OUTREACH_ID = re.compile(rf"^out:(?P<scope>.+)/(?P<suffix>{ID_SUFFIX})$")
PROPOSAL_OUTCOMES = ("done", "rejected", "withdrawn")
SOURCE_CLASSES = (*(spec["source_class"] for spec in KINDS.values()), FYI_CLASS)


def id_prefix(kind: str) -> str:
    return str(KINDS[kind]["id_format"]).split(":", 1)[0] + ":"


class LedgerError(Exception):
    pass


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def parse_given_time(value: str, option: str = TIME_FROM_OPTION) -> str:
    """A time given on the command line, as stored (UTC, like now()); refuses garbage and the future."""
    text = value.strip()
    try:
        if not GIVEN_TIME.match(text):
            raise ValueError(text)
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise LedgerError(f"{option} takes {GIVEN_TIME_HELP}, not {value!r}") from exc
    moment = moment.astimezone(UTC)  # a naive time is local time
    if moment > datetime.now(UTC):
        raise LedgerError(f"{option} {value!r} is in the future; it records when something already happened")
    return moment.isoformat(timespec="seconds")


def slack_time(ref: str) -> str | None:
    """When a Slack message was posted, from its permalink's own ts (p<ts>, not thread_ts); never
    later than now (clock skew)."""
    message = slack_message(ref)
    if message is None:
        return None
    return min(datetime.fromtimestamp(message[2], UTC), datetime.now(UTC)).isoformat(timespec="seconds")


def event_time(given: str | None, ref: str) -> tuple[str, dict[str, str]]:
    """When a message went out or a reply came: --at, else a Slack ref's own time, else now; with
    the history fields that say where a time not taken at recording came from."""
    if given:
        moment = parse_given_time(given)
        return moment, {"happened_at": moment, "time_from": TIME_FROM_OPTION}
    from_ref = slack_time(ref)
    if from_ref:
        return from_ref, {"happened_at": from_ref, "time_from": TIME_FROM_SLACK}
    return now(), {}


def time_hint(provenance: dict[str, str]) -> str:
    """The outcome's note on a time not taken at recording, e.g. "; at 2026-10-15T11:20:59+00:00 (--at)"."""
    return f"; at {provenance['happened_at']} ({provenance['time_from']})" if provenance else ""


def parse_fields(pairs: list[str] | None) -> dict[str, str]:
    fields = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise LedgerError(f"--field expects key=value, got {pair!r}")
        fields[key] = value
    return fields


@contextlib.contextmanager
def lock_at(state_dir: Path, mode: int) -> Iterator[None]:
    """The lock file of the ledger in <state_dir>, held in <mode> (fcntl.LOCK_SH or fcntl.LOCK_EX)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / LOCK_FILE).open("w") as lock:
        fcntl.flock(lock, mode)
        yield


@contextlib.contextmanager
def store_lock(mode: int) -> Iterator[None]:
    """The ledger's lock file, held in <mode> (fcntl.LOCK_SH or fcntl.LOCK_EX)."""
    with lock_at(STORE.state_dir, mode):
        yield


@contextlib.contextmanager
def locked_ledger(write: bool) -> Iterator[Ledger]:
    """The ledger, under its lock. A reader (shared lock) gets ledger.json, or the journal's
    rebuild where the file is behind it, and writes nothing (see for_reading). A writer (exclusive
    lock) gets the same, made whole first (see write_start); what it changes becomes one
    transaction, appended to the journal before ledger.json and ledger.md are saved once (even
    when nothing changed, which `ledger render` relies on). A writer that raises saves nothing."""
    with store_lock(fcntl.LOCK_EX if write else fcntl.LOCK_SH):
        if write:
            yield from for_writing()
        else:
            yield for_reading()


# The transaction of the write in progress, while there is one (ids are minted from it).
_WRITING: list[Transaction] = []


def replica() -> str:
    """This Mac's replica id, as the ledger's journal uses it (and the knowledge base's: one
    replica.json, made once, and anew when a journal starts again, replica_id). Taken under the
    ledger's lock, so a reader waits for a write that is making it. Never call it under
    locked_ledger: it takes the lock on a descriptor of its own, and flock is per open file, so it
    would wait for itself."""
    with store_lock(fcntl.LOCK_EX), journal_errors():
        return replica_id(STORE.state_dir)


def current_transaction() -> Transaction:
    """The journal transaction of the write in progress: only inside locked_ledger(write=True)."""
    if not _WRITING:
        raise LedgerError("no ledger write in progress: this needs locked_ledger(write=True)")
    return _WRITING[-1]


def open_journal(replica: str = "") -> Journal:
    """The ledger's journal; a reader needs no replica (it never begins a transaction)."""
    return journal_at(STORE.journal_dir, replica)


def journal_at(journal_dir: Path, replica: str = "") -> Journal:
    """The ledger's journal in <journal_dir>."""
    return Journal(journal_dir, LEDGER_STREAM, replica, RULES_VERSION)


def start_again() -> str:
    """How to go on when the journal cannot be used: ledger.json is whole, so a new journal can
    start from it. Under a new replica, so that no id is minted twice from the same seq: the write
    that starts it makes one (change_log.starts_again), so replica.json may stay."""
    replica_file = STORE.state_dir / REPLICA_FILE
    return (
        f"move the folder {STORE.journal_dir} aside (keep it): the next write starts a new journal "
        f"from ledger.json, as a new replica ({replica_file} may stay: a new id is made either way)"
    )


@contextlib.contextmanager
def journal_errors() -> Iterator[None]:
    """A journal that cannot be read, or a change it refuses, as a LedgerError: nothing written."""
    try:
        yield
    except JournalError as exc:
        raise LedgerError(
            f"the ledger's journal in {STORE.journal_dir} is damaged: {exc}. Nothing was written. "
            f"To go on from ledger.json as it is, {start_again()}"
        ) from exc
    except ChangeLogError as exc:
        raise LedgerError(f"nothing was written: {exc}") from exc


def has_records(ledger: Ledger) -> bool:
    return any(ledger.get(key) for key in ("items", "sources", "runs", ledger_changes.SAID))


def saved_position(ledger: Ledger) -> dict[str, int]:
    """The journal position ledger.json says it reflects; {} for one written before journals."""
    return position_in(ledger.get(ledger_changes.JOURNAL))


def missing(journal_has: Mapping[str, int], file_has: Mapping[str, int]) -> list[str]:
    """Each journal file that is behind the position ledger.json reflects (change_log.behind)."""
    return behind(journal_has, file_has, STORE.ledger_file.name)


def refuse_if_behind(journal_has: Mapping[str, int], ledger: Ledger) -> None:
    gaps = missing(journal_has, saved_position(ledger))
    if gaps:
        raise LedgerError(
            f"the ledger's journal in {STORE.journal_dir} is behind ledger.json ({'; '.join(gaps)}), "
            f"so it cannot rebuild it. Nothing was written. If journal files were lost, {start_again()}"
        )


def rebuilt(journal: Journal, position: dict[str, int], *, writing: bool = False) -> Ledger:
    """The journal's rebuild at <position>, its keys in order as a saved ledger.json loads them
    (commands and `render` list items in that order), with the file's own keys: the position, and
    this code's format. A migration never rewrites the journal, and its reader reads what an older
    format recorded as this one, so a rebuild is in this format (the empty ledger it starts from has
    the first). A write that rebuilds, and so saves the rebuild, says on stderr how many changes it
    kept but could not apply (with one Mac, each is a bug or damage)."""
    result = ledger_changes.rebuild(journal.changes(), RULES)
    note = validation.unapplied_note(len(result.conflicts), 0, "bosun ledger validate --journal")
    if writing and note:
        print(f"ledger: {note}", file=sys.stderr)
    found = result.ledger
    found["version"] = LEDGER_FORMAT
    found[ledger_changes.JOURNAL] = position
    ordered: Ledger = json.loads(json.dumps(found, sort_keys=True))
    return ordered


def warn_reader(problem: str) -> None:
    print(f"ledger: {problem}; reading ledger.json as it is", file=sys.stderr)


def read_caught_up(ledger: Ledger, journal: Journal) -> Ledger:
    """ledger.json, or the journal's rebuild where the file is behind it (a write cut short between
    the two). A journal behind the file is never rebuilt from (change_log.reader_rebuilds)."""
    position = journal.position()
    rebuild, gaps = reader_rebuilds(
        position, saved_position(ledger), STORE.ledger_file.name, written=journal.written()
    )
    if gaps:
        warn_reader(f"its journal in {STORE.journal_dir} is behind it ({gaps})")
    return rebuilt(journal, position) if rebuild else ledger


def for_reading() -> Ledger:
    """A reader's ledger, never written. An unfinished transaction at the end of the journal is
    left out silently (it was never committed); a journal that cannot be read, or that is behind
    the file, gets one warning on stderr and ledger.json as it is, always a whole version, so that
    readers (the guard among them) keep working; the next write repairs it or says why not."""
    ledger = load()
    try:
        return read_caught_up(ledger, open_journal())
    except JournalError as exc:
        warn_reader(f"its journal in {STORE.journal_dir} is damaged: {exc}")
        return ledger


def refuse_unencodable(edits: Iterable[Edit]) -> None:
    """The write boundary: a change that holds what the journal cannot (a float, text that is not
    valid Unicode) is refused before anything is journaled, naming the item and the field."""
    problem = refusal(edits, ledger_changes.place)
    if problem:
        raise LedgerError(problem)


def commit_edits(transaction: Transaction, edits: Iterable[Edit]) -> None:
    """<edits> as one transaction, refused whole if one holds what the journal cannot."""
    edits = list(edits)
    refuse_unencodable(edits)
    transaction.commit_edits(edits)


def links_ready(item_id: str, item: Item, source: str) -> None:
    """<item>'s stored links, each one that is not a link (an object with a string rel and id,
    written by hand) left out with a note on stderr: the diff and the rebuild read only links."""
    entries = link_entries(item)
    dropped = [entry for entry in entries if not is_stored_link(entry)]
    if not dropped:
        return
    for entry in dropped:
        print(
            f"ledger: {item_id} links: {entry!r} in {source} is not a link (it needs a rel and an id), "
            "which the journal cannot hold; left out",
            file=sys.stderr,
        )
    item["links"] = [entry for entry in entries if is_stored_link(entry)]


def metadata_ready(ledger: Ledger) -> None:
    """<ledger>'s own keys beside what the journal holds (`version`, a key from elsewhere): one
    that canonical bytes cannot hold takes the value a rebuild gives (rebuilt: this code's format,
    which a version the write gate let through is), or goes if the rebuild has none, silently: it is
    the file's, not a record (R70)."""
    for key in [key for key in ledger if key not in COMPARED and key != ledger_changes.JOURNAL]:
        if next(unencodable(ledger[key]), None) is None:
            continue
        if key == "version":
            ledger[key] = LEDGER_FORMAT
        else:
            del ledger[key]


def journal_ready(ledger: Ledger, source: str) -> Ledger:
    """<ledger>, written outside the journal (genesis, adopt), as the journal can hold it: in what
    the journal holds (items, sources, runs, said), what the old ledger took and the journal cannot
    is converted once, a float to its text and a lone surrogate to U+FFFD, and a stored link that
    is not one left out, each with a note on stderr; the file's own keys silently
    (metadata_ready). <ledger> may be changed. A write's own changes are refused instead
    (refuse_unencodable). Converted, a tool call's argument no longer matches its approval: that
    fails closed."""
    metadata_ready(ledger)
    held = {key: ledger[key] for key in COMPARED if key in ledger}
    made, notes = change_log.taken_in(held, source, ledger_changes.ledger_place)
    for note in notes:
        print(f"ledger: {note}", file=sys.stderr)
    converted: Ledger = {**ledger, **made} if notes else ledger
    for item_id, item in sorted(converted["items"].items()):
        if isinstance(item, dict):
            links_ready(item_id, item, source)
    return converted


def stamp(ledger: Ledger, position: Mapping[str, int]) -> None:
    """Record in ledger.json the journal position it reflects and the digest of what it holds, so
    that a change made to the file outside the journal shows (edited_outside)."""
    ledger[ledger_changes.JOURNAL] = stamped(position, ledger_changes.state_hash(ledger))


def edited_outside(ledger: Ledger) -> bool:
    """Whether ledger.json was changed since a write saved it (by hand, or by a bosun that does not
    journal and writes the journal key back as it found it): change_log.changed_outside."""
    return changed_outside(ledger.get(ledger_changes.JOURNAL), lambda: ledger_changes.state_hash(ledger))


def adopted_base(journal: Journal, file: Ledger) -> Ledger:
    """What ledger.json held when a write last saved it, as the journal has it: the rebuild at the
    file's position, with what was adopted from the file since (by a write cut short after it)."""
    return ledger_changes.rebuild(journal.as_saved(saved_position(file), ADOPT), RULES).ledger


def adopt(journal: Journal, file: Ledger) -> None:
    """Put in the journal what was changed in ledger.json outside it, as one transaction ("adopt"):
    the diff from what the file held when it was saved to what it holds now (<file>, as the journal
    can hold it). Nothing when there is nothing to adopt (a write cut short may have adopted it
    already, or the diff cannot express it: history only grows)."""
    edits = ledger_changes.diff(adopted_base(journal, file), file)
    if not edits:
        return
    commit_edits(journal.begin(ADOPT), edits)
    print(
        f"ledger: {STORE.ledger_file} was changed outside its journal (by hand, or by a bosun that "
        f"does not journal); adopted {len(edits)} change(s) into the journal (transaction 'adopt')",
        file=sys.stderr,
    )


def taken_in(journal: Journal, edited: Ledger) -> Ledger:
    """A ledger.json changed outside the journal, taken in: what the diff can express is adopted,
    and the write goes on from the journal's rebuild, so that ledger.json stays its rebuild. What
    the journal could not hold (an entry removed or edited in place: history only grows) is what
    the adopted base still lacks of the file, counted by validate's own comparison in one line on
    stderr (not the journal's changes the file never had: a write cut short); this write's save
    keeps the file as edited in ledger.json.bak, until the next write replaces it."""
    file = journal_ready(edited, "ledger.json")
    adopt(journal, file)
    left_out = compare_findings(adopted_base(journal, file), file)
    if left_out:
        print(
            f"ledger: {len(left_out)} part(s) of {STORE.ledger_file} as edited outside its journal "
            "could not go into the journal and are as the journal has them (history only grows: an "
            f"entry removed or edited in place comes back); {STORE.backup} keeps the file as it was "
            "edited until the next write",
            file=sys.stderr,
        )
    return rebuilt(journal, journal.position(), writing=True)


def genesis(journal: Journal, ledger: Ledger) -> Ledger:
    """Put a ledger from before journals in the journal whole: the diff from the empty ledger
    (items by id, local leaves split off as for any new item); then save ledger.json as it is at
    its new position, and return it. That save writes the file's own content (what the journal
    cannot hold converted), and makes a position it brought from elsewhere (a copy) end here, even
    if the command then fails."""
    ledger = journal_ready(ledger, "ledger.json")
    commit_edits(journal.begin(GENESIS), ledger_changes.diff(ledger_changes.EMPTY, ledger))
    stamp(ledger, journal.position())
    save(ledger)
    return ledger


def unstamp(ledger: Ledger) -> None:
    """ledger.json saved without the position of a journal gone, as from before journals, when its
    journal starts again (change_log.starts_again), before anything is journaled: so a write cut
    short between the new journal's first transaction (genesis) and ledger.json is finished by the
    next write, the file being behind the journal, never refused as a journal that lost lines (the
    old position names seqs the new journal never had)."""
    del ledger[ledger_changes.JOURNAL]
    save(ledger)


def take_replica(journal: Journal, ledger: Ledger, written: Mapping[str, int]) -> None:
    """<journal>'s replica id for this write, decided once (change_log.starts_again, on what the
    journal has <written>): a journal that starts again gets a new one, made just before ledger.json
    is saved without the old position (unstamp), so that a cut between the two makes one more id at
    the next write, never the old one again; any other gets this Mac's (replica_id, made once)."""
    if starts_again(written, saved_position(ledger)):
        journal.replica = new_replica_id(STORE.state_dir)
        unstamp(ledger)
    else:
        journal.replica = replica_id(STORE.state_dir)


def write_start(journal: Journal, ledger: Ledger) -> Ledger:
    """The ledger a write starts from, in memory, from <ledger> as loaded: the command's one save
    writes it, so the backup is always the ledger as it was before the write. Refused when the
    journal lost changes ledger.json reflects (a file deleted, a partial restore); then the journal
    takes its replica id, and one that starts again a new id and ledger.json saved without the old
    position (take_replica); an unfinished transaction is set aside (repair_tail); a ledger from
    before journals is put in it (genesis); a change made to ledger.json outside the journal is
    taken in (adopted where it can be, and the journal's rebuild goes on); and where ledger.json is
    behind the journal (a write cut short between the two), the journal's rebuild replaces it."""
    written = journal.written()
    if written:
        refuse_if_behind(written, ledger)
    take_replica(journal, ledger, written)
    journal.repair_tail()
    position = journal.position()
    if not position:
        return genesis(journal, ledger) if has_records(ledger) else ledger
    refuse_if_behind(position, ledger)
    if edited_outside(ledger):
        return taken_in(journal, ledger)
    if saved_position(ledger) == position:
        return ledger
    return rebuilt(journal, position, writing=True)


def for_writing() -> Iterator[Ledger]:
    """A write: first the store checked and read (writable; refused, nothing is written), then the
    ledger it starts from, then what the command changed
    (diffed against a copy) committed as one transaction under the command's name, then ledger.json
    at the new position, with the digest of what it holds."""
    ledger = writable()
    with journal_errors():
        journal = open_journal()  # its replica id once write_start has read it (take_replica)
        ledger = write_start(journal, ledger)
        transaction = journal.begin(STORE.command)
    before = json.loads(json.dumps(ledger))  # a copy to diff against (plain JSON: faster than deepcopy)
    _WRITING.append(transaction)
    try:
        yield ledger
    finally:
        _WRITING.remove(transaction)
    with journal_errors():
        commit_edits(transaction, ledger_changes.diff(before, ledger))
        stamp(ledger, journal.position())
    save(ledger)


def read_ledger_file(files: Store) -> Any:
    """The parsed ledger file of <files>, {} if there is none yet. A missing file next to a backup
    is an error, not a fresh start, so a lost file never silently empties the ledger."""
    restore = f"restore it from {files.backup} (the previous version) or move it aside"
    try:
        return json.loads(files.ledger_file.read_text())
    except FileNotFoundError:
        if files.backup.exists():
            raise LedgerError(
                f"{files.ledger_file} is missing but {files.backup} exists; restore it"
            ) from None
        return {}
    except json.JSONDecodeError as exc:
        raise LedgerError(f"{files.ledger_file} is not valid JSON ({exc}); {restore}") from exc


def recorded_format(data: Any, path: Path) -> int:
    """The format version <data>, parsed from <path>, records: 0 for none yet ({}), 1 from before
    versions (no "version"), else its "version", a positive whole number; anything else (not a
    JSON object, another version) is a LedgerError. Its shape is not looked at: a newer format may
    have another one."""
    if not isinstance(data, dict):
        raise LedgerError(f"{path} is not a ledger (not a JSON object); restore it or move it aside")
    if not data:
        return 0
    version = change_log.format_version(data.get("version", 1))
    if version is None:
        raise LedgerError(
            f"{path} records version {data.get('version')!r}, not a positive whole number; restore it "
            f"from {path.with_name(path.name + '.bak')} or move it aside"
        )
    return version


def store_format(state_dir: Path) -> int:
    """The format version ledger.json records ("version"); 0 when there is no ledger.json. A file
    that cannot be read, or records no format, is a LedgerError."""
    path = state_dir / LEDGER_FILE
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as exc:  # ValueError: not JSON, or not UTF-8
        raise LedgerError(f"{path} cannot be read for its format version ({exc})") from exc
    return recorded_format(data, path)


def write_format(state_dir: Path, version: int) -> None:
    """Record <version> as the format of the ledger in <state_dir> (ledger.json's "version"), whole
    and flushed (write_atomically): what a migration does once it has moved the ledger there, as
    nothing else changes a store's version. The caller holds the ledger's lock. A ledger.json that a
    write saved stays so (stamp: its digest covers the version); one changed outside the journal
    stays changed, for the next write to adopt."""
    path = state_dir / LEDGER_FILE
    ledger = json.loads(path.read_text())
    saved = ledger_changes.JOURNAL in ledger and not edited_outside(ledger)
    ledger["version"] = version
    if saved:
        stamp(ledger, saved_position(ledger))
    write_atomically(path, json.dumps(ledger, indent=2, sort_keys=True), sync=flush_to_disk)


def writable() -> Ledger:
    """The ledger a write starts from, read once, if the update gate lets the write through
    (update_gate; under the exclusive lock): a freeze first, before anything of the ledger is read;
    then the format ledger.json records, before its shape, which a newer format may change."""
    update_gate.check_freeze(STORE.state_dir)
    data = read_ledger_file(STORE)
    update_gate.check_format("ledger", recorded_format(data, STORE.ledger_file), LEDGER_FORMAT)
    return as_ledger(data, STORE.ledger_file)


def check_writable() -> None:
    """What a write checks first (writable), writing nothing: for a caller that must know before it
    changes anything elsewhere (learn's apply)."""
    with store_lock(fcntl.LOCK_SH):
        writable()


def format_digest() -> str:
    """SHA-256 of what says how ledger.json is laid out: the change envelope, the field table the
    journal's changes are classed by, and the maps it holds."""
    table = {
        "envelope": change_log.ENVELOPE_VERSION,
        "fields": [[list(r.pattern), r.rule, r.klass] for r in ledger_changes.FIELDS],
        "maps": list(ledger_changes.MAPS),
    }
    return hashlib.sha256(change_log.canonical(table)).hexdigest()


def load() -> Ledger:
    return load_at(STORE.state_dir)


def load_at(state_dir: Path) -> Ledger:
    """The ledger in <state_dir>, as load reads the configured one (and the rehearsal of an update
    its copy)."""
    files = Store(state_dir=state_dir)
    return as_ledger(read_ledger_file(files), files.ledger_file)


def as_ledger(ledger: Any, path: Path) -> Ledger:
    """<ledger>, as parsed from ledger.json at <path>, with its shape checked (LedgerError) and the
    parts every ledger has filled in."""
    if not isinstance(ledger, dict) or not all(
        isinstance(ledger.get(key, {}), dict) for key in ("items", "sources", "runs")
    ):
        raise LedgerError(f"{path} is not a ledger (unexpected structure); restore it or move it aside")
    # a new ledger is made in the current format; one from before versions is format 1; a save
    # writes back what was loaded (only a migration changes a store's version)
    ledger.setdefault("version", 1 if ledger else LEDGER_FORMAT)
    ledger.setdefault("items", {})
    ledger.setdefault("sources", {})
    ledger.setdefault("runs", {})
    ledger.setdefault(ledger_changes.SAID, [])  # as the journal's rebuild always has it
    return ledger


def write_atomically(
    path: Path, text: str, backup: Path | None = None, sync: Callable[[int], None] = os.fsync
) -> None:
    """Write <text> to a temporary file, flush it to disk (<sync>), keep the current file as
    <backup> (a hard link, so there is never a moment without <path>), then rename it into place
    and flush the folder (journal.replace_durably)."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w") as handle:
        handle.write(text)
        handle.flush()
        sync(handle.fileno())
    if backup and path.exists():
        backup.unlink(missing_ok=True)
        os.link(path, backup)
    replace_durably(tmp, path)


def save(ledger: Ledger) -> None:
    """ledger.json, flushed to the disk itself before its rename (flush_to_disk), and its view."""
    text = json.dumps(ledger, indent=2, sort_keys=True)
    write_atomically(STORE.ledger_file, text, STORE.backup, flush_to_disk)
    write_atomically(STORE.view, render(ledger))


def check_repo_mask(item_id: str) -> None:
    match = REPO_ITEM_ID.match(item_id)
    if match and not repo_mask.matches(match.group(1), STORE.mask):
        raise LedgerError(
            f"{item_id} is outside BOSUN_REPO_MASK ({STORE.mask}); it is not tracked. "
            "Record the Slack message as fyi and move on."
        )


def get_item(ledger: Ledger, item_id: str) -> Item:
    item: Item | None = ledger["items"].get(item_id)
    if item is None:
        raise LedgerError(f"no item {item_id!r}; create it with: bosun ledger upsert {item_id} --kind <kind>")
    return item


def is_open(item: Item) -> bool:
    return item["state"] not in KINDS[item["kind"]]["terminal"]


def record(item: Item, event: str, note: str = "", **extra: object) -> None:
    entry: dict[str, object] = {"at": now(), "event": event}
    if note:
        entry["note"] = note
    entry.update({k: v for k, v in extra.items() if v})
    item["history"].append(entry)
    trim_history(item)
    item["updated_at"] = entry["at"]


def escape_state(kind: str) -> str:
    """The state reachable from every other state of <kind> (dismissed; dropped for outreach)."""
    return str(KINDS[kind].get("escape", "dismissed"))


def allowed_targets(kind: str, state: str) -> set[str]:
    spec = KINDS[kind]
    targets = set(spec["transitions"].get(state, set()))
    if state != escape_state(kind):
        targets.add(escape_state(kind))
    return targets


def link_problem(items: lineage.Items, link: Link) -> str | None:
    """Why lineage refuses <link> among <items>, or None (also when it exists already)."""
    try:
        lineage.check_link(items, link)
    except LineageError as exc:
        return str(exc)
    return None


# What the journal's rebuild checks again (ledger_changes.rebuild): the transitions of KINDS (an
# unknown kind allows none) and lineage's link rules.
RULES = ledger_changes.Rules(
    allowed=lambda kind, was, to: kind in KINDS and to in allowed_targets(kind, was),
    link_problem=link_problem,
)


def is_outreach(item: Item) -> bool:
    return bool(item["kind"] == OUTREACH_KIND)


def open_outreach(ledger: Ledger, parent_id: str) -> list[Item]:
    """The outreach <parent_id> waits on: not yet applied, given up or dropped; oldest first."""
    return outreach_by_parent(ledger["items"].values()).get(parent_id, [])


def open_decisions(items: Mapping[str, Item], parent_id: str) -> list[Item]:
    """The decisions <parent_id> waits on (lib/decisions.py): not yet applied or dropped; oldest first."""
    return decisions_by_parent(items.values()).get(parent_id, [])


def decisions_by_parent(items: Iterable[Item]) -> dict[str, list[Item]]:
    """Open decisions grouped by the item they belong to, oldest first."""
    grouped: dict[str, list[Item]] = {}
    for item in by_creation(items):
        parent = (item.get("fields") or {}).get("parent")
        if decisions.is_decision(item) and is_open(item) and parent:
            grouped.setdefault(str(parent), []).append(item)
    return grouped


def creation_key(item: Item) -> tuple[str, str]:
    """Items in the order they were made: by created_at, then (made in the same second) by id. A
    minted id says nothing of when it was made, so a listing never sorts by id alone."""
    return str(item.get("created_at") or ""), str(item["id"])


def by_creation(items: Iterable[Item]) -> list[Item]:
    return sorted(items, key=creation_key)


def outreach_by_parent(items: Iterable[Item]) -> dict[str, list[Item]]:
    """Open outreach grouped by the item it belongs to, oldest first."""
    grouped: dict[str, list[Item]] = {}
    for item in by_creation(items):
        if is_outreach(item) and is_open(item) and item["fields"].get("parent"):
            grouped.setdefault(item["fields"]["parent"], []).append(item)
    return grouped


def age(since: str) -> str:
    """How long ago <since> was, coarsely: 5m, 3h, 2d."""
    seconds = max(0, int((datetime.now(UTC) - parse_time(since)).total_seconds()))
    for unit, size in (("d", SECONDS_PER_DAY), ("h", SECONDS_PER_HOUR)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds // SECONDS_PER_MINUTE}m"


def business_days_since(since: str, today: date | None = None, zone: tzinfo | None = None) -> int:
    """Weekdays after <since>'s local date up to and including today (sent on Friday: 1 on Monday).

    Dates are in <zone> (None: this Mac's zone); <today> None is today there."""
    start = parse_time(since).astimezone(zone).date()
    end = today or datetime.now(zone).astimezone(zone).date()
    days = (start + timedelta(days=offset) for offset in range(1, (end - start).days + 1))
    return sum(1 for day in days if day.weekday() < WEEKEND_START)


def last_message_at(messages: list[dict[str, Any]]) -> str:
    """When the latest message went out (by its time, not the order it was recorded in)."""
    return max((str(message["at"]) for message in messages), key=parse_time)


def outreach_status(item: Item) -> str:
    """One phrase for where an outreach stands, e.g. "slack to Dana, 2d, nudged 1x"."""
    fields, state = item["fields"], item["state"]
    how = f"{fields.get('channel', '?')} to {fields.get('to', '?')}"
    messages = fields.get("messages") or []
    if state == "sent" and messages:
        nudges = len(messages) - 1
        expected = f", expected by {fields['expect_by']}" if fields.get("expect_by") else ""
        return (
            f"{how}, {age(last_message_at(messages))}" + (f", nudged {nudges}x" if nudges else "") + expected
        )
    phrases = {
        "draft": f"draft, {how}",
        "proposed": f"{how}: message awaits approval",
        "replied": f"{how}: replied, not applied yet",
        "no-reply": f"{how}: no reply, given up",
    }
    return phrases.get(state, f"{how}: {state}")


# ---- commands -------------------------------------------------------------------------------


def new_item(args: argparse.Namespace, fields: dict[str, str]) -> Item:
    """A fresh item of args.kind, after checking its id format and the repo mask."""
    if args.kind == OUTREACH_KIND:
        raise LedgerError(
            "create outreach with: bosun ledger reach-out [<parent-id>] --channel <channel> "
            "--to <who> --purpose <purpose> --subject <text>"
        )
    refuse_project(args.kind)
    check_new_id(args.kind, args.id)
    check_repo_mask(args.id)
    return fresh_item(args.id, args.kind, args.title or "", args.url or "", fields)


def refuse_project(kind: str | None) -> None:
    """A project changes only through `ledger project`, which holds the rules of its repos and of my yes."""
    if kind == PROJECT_KIND:
        raise LedgerError(
            "a project changes only with bosun ledger project add|set-state|alias|add-repo|remove-repo "
            "(see bosun ledger project --help)"
        )


def check_new_id(kind: str, item_id: str) -> None:
    """Refuse an id that does not fit its kind's format."""
    if kind == TICKET_KIND:
        tickets.parse_id(item_id)
        return
    if kind == WORKSTREAM_KIND and (
        not item_id.startswith(workstreams.PREFIX) or workstreams.ws_id(item_id) != item_id
    ):
        raise LedgerError(f"workstream ids look like ws:<slug>, not {item_id!r}")
    prefix = id_prefix(kind)
    if (
        not item_id.startswith(prefix)
        or len(item_id) == len(prefix)
        or (kind == TASK_KIND and not TASK_ID.match(item_id))
    ):
        raise LedgerError(f"{kind} ids look like {KINDS[kind]['id_format']}, not {item_id!r}")


def fresh_item(item_id: str, kind: str, title: str, url: str, fields: dict[str, Any], note: str = "") -> Item:
    """A new item in its kind's initial state, with its "created" history entry."""
    if kind == TICKET_KIND:
        ticket = tickets.parse_id(item_id)
        fields = {"system": ticket.system, "key": ticket.key, "project": ticket.project, **fields}
    item: Item = {
        "id": item_id,
        "kind": kind,
        "state": KINDS[kind]["initial"],
        "title": title,
        "url": url,
        "fields": fields,
        "proposal": None,
        "created_at": now(),
        "history": [],
    }
    record(item, "created", note, state=item["state"])
    return item


def update_item(item: Item, args: argparse.Namespace, fields: dict[str, Any]) -> str:
    """Apply new fields, title and url to an existing item; returns "updated" or "unchanged"."""
    if args.kind and item["kind"] != args.kind:
        raise LedgerError(f"{args.id} is a {item['kind']}, not a {args.kind}")
    changed = {k: v for k, v in fields.items() if item["fields"].get(k) != v}
    for attribute in ("title", "url"):
        value = getattr(args, attribute)
        if value and value != item[attribute]:
            item[attribute] = changed[attribute] = value
    item["fields"].update(fields)
    if changed:
        record(item, "updated", fields=changed)
    return "updated" if changed else "unchanged"


# Fields a command keeps, by kind: `upsert --field` refuses them and names where they come from.
COMMAND_FIELDS: dict[str, dict[str, str]] = {
    OUTREACH_KIND: {
        "messages": "each message sent is added by bosun ledger sent '<out-id>' --ref '<permalink>'",
        "parent": "it is set by bosun ledger reach-out '<parent-id>' when the outreach is made, and the "
        "outreach's id names it",
    },
    TICKET_KIND: dict.fromkeys(
        ("system", "key", "project"), "a ticket's system, key and project come from its id and never change"
    ),
}


def check_command_fields(kind: str | None, fields: Mapping[str, str]) -> None:
    """Refuse --field for a field a command keeps (a list of messages, the parent, a ticket's key)."""
    owned = COMMAND_FIELDS.get(kind or "", {})
    for name in fields:
        if name in owned:
            raise LedgerError(f"--field {name} is not set by hand on {kind} items: {owned[name]}")


def cmd_upsert(args: argparse.Namespace) -> str:
    if args.kind and args.kind not in KINDS:
        raise LedgerError(f"unknown kind {args.kind!r}; kinds: {', '.join(KINDS)}")
    fields = parse_fields(args.field)
    hint = ""
    with locked_ledger(write=True) as ledger:
        item = ledger["items"].get(args.id)
        check_command_fields(item["kind"] if item else args.kind, fields)
        if item is None:
            if not args.kind:
                raise LedgerError(
                    f"no item {args.id!r}; give --kind to create it (kinds: {', '.join(KINDS)})"
                )
            item = ledger["items"][args.id] = new_item(args, fields)
            outcome = "created"
        elif is_outreach(item):
            outcome = update_item(item, args, outreach_upsert_fields(fields, args))
            hint = one_way_hint(item)
        elif item["kind"] == PROJECT_KIND:
            refuse_project(PROJECT_KIND)
        else:
            outcome = update_item(item, args, fields)
    return f"{outcome}: {args.id} [{item['kind']}] state={item['state']}{hint}"


def check_transition(item: Item, target: str, evidence: str | None, fields: dict[str, Any]) -> None:
    """Refuse a state change the kind does not allow, or one missing its evidence, fields or
    pending proposal."""
    spec, current = KINDS[item["kind"]], item["state"]
    refuse_project(item["kind"])
    if spec.get("mirror"):
        raise LedgerError(
            f"{item['id']} mirrors its tracker; its state changes only with what you read there: "
            f"bosun ledger ticket-sync '{item['id']}' --status '<status as the tracker shows it>'"
        )
    targets = allowed_targets(item["kind"], current)
    if target not in targets:
        raise LedgerError(
            f"{item['id']}: {current} -> {target} is not allowed for {item['kind']}; "
            f"allowed: {', '.join(sorted(targets))}"
        )
    if (current, target) in spec["evidence_required"] and not evidence:
        raise LedgerError(f"{item['id']}: {current} -> {target} needs --evidence: {spec['evidence']}")
    if target in spec.get("evidence_from_me", ()) and not (evidence or "").startswith(USER_EVIDENCE):
        raise LedgerError(
            f"{item['id']}: {target} needs my approval as --evidence '{USER_EVIDENCE} <what I said>'; "
            "a colleague's message never accepts work: propose it to me first (bosun ledger propose)"
        )
    if is_outreach(item):
        check_one_way(item, target)
    check_state_needs(item, target, fields)


def check_state_needs(item: Item, target: str, fields: dict[str, Any]) -> None:
    """Refuse to enter a state without the fields it needs, or the pending proposal it stands for."""
    spec = KINDS[item["kind"]]
    missing = [
        name
        for name in spec.get("required_fields", {}).get(target, ())
        if not fields.get(name) and not item["fields"].get(name)
    ]
    if missing:
        command = OUTREACH_COMMANDS.get(target) if is_outreach(item) else None
        raise LedgerError(
            f"{item['id']}: {target} needs {', '.join(f'--field {name}=...' for name in missing)}"
            + (f"; use: bosun ledger {command}" if command else "")
        )
    if target in spec.get("requires_proposal", ()) and not item.get("proposal"):
        raise LedgerError(
            f"{item['id']}: {target} means a message awaits my approval; record it with "
            f"bosun ledger propose '{item['id']}' '<the exact message and where it goes>', "
            f"which moves the item to {target}"
        )


def transition_item(
    item: Item, target: str, note: str, evidence: str | None, fields: dict[str, Any], **extra: str
) -> str:
    """Validate and apply a state change, recorded in history (plus <extra>); returns the outcome line."""
    current = item["state"]
    if target == current:
        return f"unchanged: {item['id']} already {current}"
    check_transition(item, target, evidence, fields)
    item["state"] = target
    item["fields"].update(fields)
    record(item, "transition", note, **{"from": current, "to": target, "evidence": evidence}, **extra)
    settle_proposal(item, target)
    return f"ok: {item['id']} {current} -> {target}"


def settle_proposal(item: Item, target: str) -> None:
    """A state that carries out (or rejects) the pending proposal closes it as such; a terminal
    state withdraws it. The action is kept in the history."""
    proposal = item.get("proposal")
    if not proposal:
        return
    outcome = KINDS[item["kind"]].get("resolves_proposal", {}).get(target)
    if outcome:
        item["proposal"] = None
        record(item, f"proposal-{outcome}", f"item moved to {target}", action=proposal["action"])
    elif target in KINDS[item["kind"]]["terminal"]:
        item["proposal"] = None
        record(item, "proposal-withdrawn", "item reached a terminal state", action=proposal["action"])


def cmd_transition(args: argparse.Namespace) -> str:
    fields = parse_fields(args.field)
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        note = check_open_outreach(ledger, item, args.state, args.note, args.force_open_outreach)
        outcome = transition_item(item, args.state, note, args.evidence, fields)
        outcome += close_review_outreach(ledger, item, args.state) + drop_decisions(ledger, item, args.state)
        return (
            outcome
            + link_merged_into(ledger, item, args.state, args.note)
            + applied_hint(ledger, item)
            + settled_producer_hints(ledger, item)
        )


def check_open_outreach(ledger: Ledger, item: Item, target: str, note: str, force: bool) -> str:
    """Refuse to finish an item (a terminal state) while outreach it waits on, a decision of it (not
    yet applied), or an item it is blocked_by, is open, unless forced or the state records a fact (a
    PR merged or closed); returns the transition note (then naming what was left open)."""
    if is_outreach(item) or target not in KINDS[item["kind"]]["terminal"]:
        return note
    waiting = open_outreach(ledger, item["id"])
    escaping = target == KINDS[item["kind"]].get("escape")  # dropped with it (drop_decisions)
    pending = [] if escaping else open_decisions(ledger["items"], item["id"])
    blockers = lineage.open_blockers(ledger["items"], Index.of(ledger["items"]), item["id"], is_open)
    if not waiting and not pending and not blockers:
        return note
    if force or target in KINDS[item["kind"]].get("facts", set()):
        left = ", ".join(o["id"] for o in [*waiting, *pending, *blockers])
        return f"{note} [finished while waiting on: {left}]"
    messages = [
        waiting_message(item, waiting),
        decision_message(item, pending),
        blocked_message(item, blockers),
    ]
    raise LedgerError(" ".join(filter(None, messages)))


def decision_message(item: Item, pending: list[Item]) -> str:
    if not pending:
        return ""
    names = ", ".join(f"{d['id']} ({d['state']})" for d in pending)
    return (
        f"{item['id']} waits on its decision: {names}. An open one is mine to answer (on the phone, or "
        "in chat: bosun ledger decided); a decided one, apply it (bosun ledger transition '<decision id>' "
        "applied), or drop one that no longer matters (bosun ledger transition '<decision id>' dropped "
        f"--note '<why>'). To finish {item['id']} anyway, add --force-open-outreach; the note says why."
    )


def drop_decisions(ledger: Ledger, item: Item, target: str) -> str:
    """When <item> is dropped (its kind's escape state), drop its open decisions: no one needs my answer to
    a question of work no longer wanted. Returns the outcome lines."""
    if decisions.is_decision(item) or target != KINDS[item["kind"]].get("escape"):
        return ""
    note = f"{item['id']} is {target}: the decision no longer matters"
    lines = [
        transition_item(d, decisions.DROPPED, note, None, {})
        for d in open_decisions(ledger["items"], item["id"])
    ]
    return "".join(f"\n{line}" for line in lines)


def close_review_outreach(ledger: Ledger, item: Item, target: str) -> str:
    """When <item> reaches a fact state (a PR merged or closed), drop its open review requests:
    nobody owes that review any more (a pending proposal is withdrawn with it; a reply already in
    stays in the history). Other outreach stays open: a question may still matter. Returns the
    outcome lines."""
    if target not in KINDS[item["kind"]].get("facts", set()):
        return ""
    lines = []
    for outreach in open_outreach(ledger, item["id"]):
        if outreach["fields"].get("purpose") != REVIEW_PURPOSE:
            continue
        note = f"{item['id']} is {target}: the review it asked for is no longer owed"
        lines.append(transition_item(outreach, KINDS[OUTREACH_KIND]["escape"], note, None, {}))
    return "".join(f"\n{line}" for line in lines)


def waiting_message(item: Item, waiting: list[Item]) -> str:
    if not waiting:
        return ""
    names = ", ".join(f"{o['id']} ({outreach_status(o)})" for o in waiting)
    return (
        f"{item['id']} is waiting on: {names}. Hand a reply over (bosun delegate --update "
        "'<out-id>', or tell me and transition it to applied), or drop outreach that no longer "
        "matters (bosun ledger transition '<out-id>' dropped --note '<why>'). To finish "
        f"{item['id']} anyway, add --force-open-outreach; the note says why."
    )


def blocked_message(item: Item, blockers: list[Item]) -> str:
    if not blockers:
        return ""
    names = ", ".join(f"{b['id']} ({b['kind']}: {b['state']})" for b in blockers)
    return (
        f"{item['id']} is blocked by: {names}. Finish or drop it first, or, if it no longer blocks: "
        f"bosun ledger unlink '{item['id']}' blocked_by '<id>'. To finish {item['id']} anyway, add "
        "--force-open-outreach; the note says why."
    )


def note_link(note: str) -> tuple[str, str] | None:
    """What a drop note says took the item over, as (phrase, id): 'merged into <id>', 'folded into
    <id>' or 'duplicate of <id>' (NOTE_RELATIONS maps the phrase to its relation)."""
    match = MERGED_INTO.search(note)
    return (match["how"], match["id"].rstrip(".,;)")) if match else None


def link_merged_into(ledger: Ledger, item: Item, target: str, note: str) -> str:
    """Dropped with 'merged into <id>' or 'folded into <id>' (folded_into), or 'duplicate of <id>'
    (duplicate_of): also record the link."""
    named = note_link(note)
    if target != escape_state(item["kind"]) or not named:
        return ""
    rel, other = NOTE_RELATIONS[named[0]], named[1]
    new = Link(item["id"], rel, other, at=now())
    if other not in ledger["items"] or other == item["id"]:
        return f"\nnote: {other} is not a ledger item, so no {rel} link was recorded"
    try:
        if not lineage.check_link(ledger["items"], new):
            return ""
    except LineageError as exc:
        return f"\nnote: no {rel} link recorded: {exc}"
    lineage.add_link(item, new)
    record(item, "linked", f"{rel} {other}")
    return f"; linked {item['id']} {rel} {other}"


def settled_producer_hints(ledger: Ledger, item: Item) -> str:
    """When <item> landed (a PR merged): each delegated task that produced it, now that all it
    produced has landed and nothing it waits on is open, and the command that closes it."""
    if item["state"] not in tickets.LANDED_STATES.get(item["kind"], set()):
        return ""
    items, index = ledger["items"], Index.of(ledger["items"])
    producers = (
        items[link.source] for link in index.into(item["id"], lineage.PRODUCES) if link.source in items
    )
    return "".join(settle_task_line(ledger, index, task, item) for task in producers)


def settle_task_line(ledger: Ledger, index: Index, task: Item, landed: Item) -> str:
    """The next: line that closes <task> now that <landed> landed, or "" while it may not close."""
    if (
        task["kind"] != TASK_KIND
        or task["state"] != "delegated"
        or not landed_products(ledger["items"], index, task["id"])
    ):
        return ""
    waits = [*open_outreach(ledger, task["id"]), *open_decisions(ledger["items"], task["id"])]
    waits += lineage.open_blockers(ledger["items"], index, task["id"], is_open)
    if waits:
        names = ", ".join(w["id"] for w in waits)
        return f"\nnote: all {task['id']} produced has landed, but it still waits on {names}"
    evidence = landed["url"] or landed["id"]
    command = (
        f"bosun ledger transition '{task['id']}' done --note 'all it produced landed' "
        f"--evidence {shlex.quote(evidence)}"
    )
    left = (task.get("report") or {}).get("open")
    caution = f" (its last report left open: {left}; close it once that is settled)" if left else ""
    return f"\nnext: all {task['id']} produced has landed{caution}: {command}"


def needs_work_hint(ledger: Ledger, item: Item) -> bool:
    """Applied outreach with a reply, no task spawned from it, and no window holding its parent
    (a window that holds the parent got the reply as an update)."""
    if not is_outreach(item) or item["state"] != "applied" or not item["fields"].get("answer"):
        return False
    parent = ledger["items"].get(item["fields"].get("parent") or "") or {}
    held = bool(parent.get("delegation")) and is_open(parent)
    return not held and not Index.of(ledger["items"]).into(item["id"], lineage.SPAWNED_FROM)


def applied_hint(ledger: Ledger, item: Item) -> str:
    """An outreach closed after a reply: if the reply asked us to do something (or a delegate
    proposal stood for it), the work needs a task of its own, not just this note."""
    if not needs_work_hint(ledger, item):
        return ""
    proposed_work = any(DELEGATE_PROPOSAL in str(h.get("note", "")) for h in item["history"])
    lead = (
        "a delegate command was proposed for its reply"
        if proposed_work
        else "if its reply asked us to do something"
    )
    return (
        f"\nnext: {lead}, record that work so it has an id: bosun ledger spawn '{item['id']}' "
        f"--title '<one line>' --ask '<one line>' --via '{item['fields'].get('reply_ref', '<reply ref>')}'"
        " (and link a PR that already exists: bosun ledger link '<task id>' produces 'mypr:...')"
    )


MAX_FINDINGS_NOTE = 2000  # a note of what keep-findings kept, cut to this


def check_one_line(option: str, value: str, limit: int) -> None:
    if not value.strip() or "\n" in value or len(value) > limit:
        raise LedgerError(
            f"{option} must be one non-empty line of at most {limit} characters; put the detail in "
            "the PR, the review or a report file, and pass its URL or path with --result"
        )


def check_report(args: argparse.Namespace) -> None:
    check_one_line("--summary", args.summary, MAX_SUMMARY_LENGTH)
    for result in args.result or []:
        check_one_line("--result", result, MAX_RESULT_LENGTH)
    if args.open is not None:
        check_one_line("--open", args.open, MAX_SUMMARY_LENGTH)
    if args.evidence and not args.state:
        raise LedgerError("--evidence goes with --state")


def cmd_report(args: argparse.Namespace) -> str:
    """Record a repo session's outcome as the item's latest report (and in its history); with
    --state, also make that transition."""
    check_report(args)
    fields = parse_fields(args.field)
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        if fields:
            refuse_project(item.get("kind"))
        moved = ""
        if args.state:
            note = check_open_outreach(ledger, item, args.state, args.summary, args.force_open_outreach)
            moved = transition_item(item, args.state, note, args.evidence, fields)
            moved += close_review_outreach(ledger, item, args.state)
        item["fields"].update(fields)
        window = (item.get("delegation") or {}).get("window")
        kept = findings.kept_results(STORE.state_dir, args.id, args.result or [], Path.cwd())
        report = {"at": now(), "summary": args.summary, "results": kept.results, "open": args.open or ""}
        ci = {"ci": args.ci} if args.ci else {}
        item["report"] = {**report, **ci, "window": window}
        record(
            item, "report", args.summary, results=report["results"], open=report["open"], window=window, **ci
        )
    emit("report", args.id, window or "", args.summary, report_detail(report, args.ci))
    done = f"ok: report recorded on {args.id}" + (f"; {moved}" if moved else "")
    return "\n".join([done, *kept.lines()])


def keep_item_findings(item: Item, state_dir: Path, home: Path) -> list[str]:
    """The files <item>'s reports named, kept (findings.py) where a report from before reports kept them left
    them: its latest report's results then name the copies, and a note says what was kept."""
    made: list[str] = []
    left: list[str] = []
    report = item.get("report")
    reports = [entry for entry in item.get("history") or [] if entry.get("event") == "report"]
    for entry in [report, *reports] if isinstance(report, dict) else reports:
        if not entry.get("results"):
            continue
        kept = findings.kept_results(state_dir, item["id"], entry["results"], home, home, once=True)
        if entry is report:
            report["results"] = kept.results
        made += kept.made_lines()
        left += kept.left
    if made:
        # A note that changes nothing the item says: its time of change stays (ledger prune, the phone's
        # "closed in the last day").
        updated_at = item.get("updated_at")
        record(item, "note", "; ".join(made)[:MAX_FINDINGS_NOTE])
        item["updated_at"] = updated_at
    return [f"{item['id']}: {line}" for line in made + sorted(set(left))]


def cmd_keep_findings(args: argparse.Namespace) -> str:
    """A copy kept of each file a report named before reports kept them (`bosun worktrees offer` runs it
    first, so that a worktree held only by such a file may go)."""
    del args
    said: list[str] = []
    with locked_ledger(write=True) as ledger:
        for item in ledger["items"].values():
            said += keep_item_findings(item, STORE.state_dir, Path.home())
    return "\n".join(said) or "ok: every file a report named is kept already, or is no local file"


def report_detail(report: Mapping[str, Any], ci: str | None) -> str:
    """What a report's event carries besides its summary: open points, results, CI."""
    parts = [f"open: {report['open']}"] if report["open"] else []
    parts += [f"result: {result}" for result in report["results"]]
    return "; ".join(parts + ([f"ci: {ci}"] if ci else []))


def parse_since(value: str) -> datetime:
    """An ISO time (naive: UTC), or HH:MM today in local time (as an events summary shows it)."""
    try:
        if CLOCK_TIME.match(value.strip()):
            hours, minutes = (int(part) for part in value.strip().split(":"))
            return datetime.now().astimezone().replace(hour=hours, minute=minutes, second=0, microsecond=0)
        moment = parse_time(value)
    except ValueError as exc:
        raise LedgerError(
            f"--since expects an ISO time like 2026-10-16T05:00:00+00:00, or HH:MM today, not {value!r}"
        ) from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def report_lines(item: Item, index: Index | None = None) -> list[str]:
    report = item["report"]
    origin = f" from {report['window']}" if report.get("window") else ""
    lines = [
        f"{item['id']}  [{item['kind']}: {item['state']}] reported {report['at']}{origin}",
        f"  summary: {report['summary']}",
        *(f"  result:  {result}" for result in report["results"]),
        *([f"  ci:      {report['ci']}"] if report.get("ci") else []),
    ]
    if report.get("open"):
        lines.append(f"  open:    {report['open']}")
    return lines + (produced_pr_lines(item, index) + settle_lines(item, index) if index else [])


def produced_prs(item: Item) -> list[tuple[str, str]]:
    """(mypr id, URL) of each GitHub PR among the report's results, for work that is not itself
    a PR or a review."""
    if item["kind"] in OWN_PR_KINDS or not item.get("report"):
        return []
    found = (PR_URL.search(result) for result in item["report"]["results"])
    return [(f"mypr:{m['repo']}#{m['number']}", m.group(0).rstrip("/?# ")) for m in found if m]


def produced_pr_lines(item: Item, index: Index) -> list[str]:
    """For a PR in the report that is not linked yet (either way: it produced the PR, or the PR was
    spawned from it): the commands that record and link it, without re-creating a recorded PR."""
    linked = {link.target for link in index.out(item["id"], lineage.PRODUCES)}
    linked |= {link.source for link in index.into(item["id"], lineage.SPAWNED_FROM)}
    return [
        "  next:    "
        + (
            ""
            if index.has(pr_id)
            else f"bosun ledger upsert '{pr_id}' --kind my-pr --url '{url}' --title '<PR title>' && "
        )
        + f"bosun ledger link '{item['id']}' produces '{pr_id}'"
        for pr_id, url in produced_prs(item)
        if pr_id not in linked
    ]


def settle_lines(item: Item, index: Index) -> list[str]:
    """For a delegated task whose latest report produced nothing and leaves nothing open: the
    command that closes it (policy: settle a task's state when you act on its report)."""
    report = item.get("report") or {}
    if item["kind"] != "task" or item["state"] != "delegated" or not report or report.get("open"):
        return []
    if produced_prs(item) or index.out(item["id"], lineage.PRODUCES):
        return []
    note = f"report {report['at']} answered the ask"
    command = f"bosun ledger transition '{item['id']}' done --note '{note}'"
    return [f"  next:    the report answered the ask and leaves nothing open; close it: {command}"]


def cmd_reports(args: argparse.Namespace) -> str:
    """The latest report of each open item or, with --since, every report filed since then and
    what I said in a repo window about the item (including items a report itself closed)."""
    with locked_ledger(write=False) as ledger:
        items, said = ledger["items"], ledger.get("said", [])
        index = Index.of(items)
    if args.since:
        return "\n".join(reports_since(items, said, index, parse_since(args.since))) or "(no reports)"
    reported = [item for item in items.values() if item.get("report") and is_open(item)]
    chosen = sorted(reported, key=lambda item: str(item["report"]["at"]))
    return "\n".join(line for item in chosen for line in report_lines(item, index)) or "(no reports)"


def reports_since(
    items: dict[str, Item], said: list[dict[str, Any]], index: Index, since: datetime
) -> list[str]:
    """Every report since <since>, and every user-said entry, grouped by item: each item's
    entries in order, the items by their latest entry (the most recent last)."""
    timeline: dict[str, list[tuple[str, list[str]]]] = {}
    for item_id, at, block in [*report_blocks(items, since), *said_blocks(items, said, since)]:
        timeline.setdefault(item_id, []).append((at, block))
    ordered = sorted(timeline.items(), key=lambda pair: max(parse_time(at) for at, _ in pair[1]))
    lines: list[str] = []
    for item_id, entries in ordered:
        for _, block in sorted(entries, key=lambda pair: parse_time(pair[0])):
            lines += block
        lines += produced_pr_lines(items[item_id], index) + settle_lines(items[item_id], index)
    return lines


Block = tuple[str, str, list[str]]  # item id, when, lines


def report_blocks(items: dict[str, Item], since: datetime) -> list[Block]:
    return [
        (item["id"], entry["at"], report_entry_lines(item, entry))
        for item in items.values()
        for entry in item["history"]
        if entry["event"] == "report" and parse_time(entry["at"]) >= since
    ]


def said_blocks(items: dict[str, Item], said: list[dict[str, Any]], since: datetime) -> list[Block]:
    """What I said since <since>, under the item(s) it is recorded on (`ledger said <id>` also
    finds it under the other items the window held)."""
    recent = [entry for entry in said if parse_time(entry["at"]) >= since]
    return [
        (item_id, entry["at"], [said_line(items[item_id], entry)])
        for entry in recent
        for item_id in entry["items"]
        if item_id in items
    ]


def report_entry_lines(item: Item, entry: dict[str, Any]) -> list[str]:
    """One report from the item's history, shaped like report_lines()."""
    origin = f" from {entry['window']}" if entry.get("window") else ""
    lines = [
        f"{item['id']}  [{item['kind']}: {item['state']}] reported {entry['at']}{origin}",
        f"  summary: {entry.get('note', '')}",
        *(f"  result:  {result}" for result in entry.get("results") or []),
        *([f"  ci:      {entry['ci']}"] if entry.get("ci") else []),
    ]
    return lines + ([f"  open:    {entry['open']}"] if entry.get("open") else [])


def said_line(item: Item, entry: dict[str, Any]) -> str:
    """What I typed in a repo window, recorded on <item>."""
    how = f" (the window also held {', '.join(entry['also_held'])})" if entry.get("also_held") else ""
    return (
        f"{item['id']}  [{item['kind']}: {item['state']}] user said {entry['at']} in {entry['window']}{how}: "
        f"{json.dumps(activity.excerpt(entry['text']))}"
    )


def active_delegation(item: Item) -> dict[str, Any]:
    """The item's delegation, if a repo session is (still) working on it."""
    delegation: dict[str, Any] | None = item.get("delegation")
    if not delegation:
        raise LedgerError(
            f"{item['id']} was never handed to a repo session with bosun delegate, so there is "
            "no window to update. Delegate it first. If it was handed over before delegations "
            f"were recorded: bosun ledger record-delegation {item['id']} --window <window> --task <type>"
        )
    if not is_open(item):
        raise LedgerError(f"{item['id']} is {item['state']}; a finished item takes no updates")
    return delegation


def update_holder(item: Item, items: Mapping[str, Item]) -> Item:
    """The item an update about <item> goes to (`bosun delegate --update`): <item> itself once it was handed
    over; else the open item a window holds whose work produced it (`produces`: the task whose PR it is), the
    one handed over last; else <item> (whose update is then refused: never handed over)."""
    if item.get("delegation"):
        return item
    makers = (items.get(link.source) for link in Index.of(items).into(item["id"], lineage.PRODUCES))
    held = [maker for maker in makers if maker and maker.get("delegation") and is_open(maker)]
    return max(held, key=lambda maker: str(maker["delegation"].get("at") or ""), default=item)


def held_where(item: Item, items: Mapping[str, Item] | None = None) -> tuple[str, str]:
    """(the window, the item id) an update about <item> goes to (update_holder; the window "" when none holds
    it). <items>: the ledger's, where the task that produced it may be; only <item> when None."""
    holder = update_holder(item, {item["id"]: item} if items is None else items)
    return str((holder.get("delegation") or {}).get("window") or ""), str(holder["id"])


def held_by(window: str, item_id: str, holder_id: str) -> str:
    """How a watch's line names the window an update about <item_id> goes to, and the item it goes by
    (update_holder) when that is another: " (held by <window> through <holder_id>)"; "" for no window."""
    if not window:
        return ""
    through = f" through {holder_id}" if holder_id != item_id else ""
    return f" (held by {window}{through})"


def awaiting_report(item: Item) -> bool:
    """Whether the latest hand-over (delegated, update, moved) has had neither a report nor a
    transition to a state that shows the work done (`work_done` or terminal) since. History order,
    not timestamps: a report and an update can share a second. A round trip such as addressing ->
    changes-requested -> addressing does not end it: new comments go to the same window."""
    spec = KINDS[item["kind"]]
    finished = spec["work_done"] | spec["terminal"]
    for entry in reversed(item["history"]):
        if entry["event"] == "report" or (entry["event"] == "transition" and entry.get("to") in finished):
            return False
        if entry["event"] in HANDOVER_EVENTS:
            return True
    return False


def cmd_delegation(args: argparse.Namespace) -> str:
    """Where the item was handed over, whether that hand-over awaits a report, and whether its
    window is working on it now (its window is free only when none of its items is working). With
    --follow-produces, an item never handed over answers for the task that produced it (update_holder):
    `id` is then that task's."""
    with locked_ledger(write=False) as ledger:
        item = get_item(ledger, args.id)
        if args.follow_produces:
            item = update_holder(item, ledger["items"])
        delegation = active_delegation(item)
        working = is_working(item, ledger["items"])
    return json.dumps(
        {
            "id": item["id"],
            "state": item["state"],
            "awaiting_report": awaiting_report(item),
            "working": working,
            "window_status": STATUS_OF(delegation["window"]) or "not running",
            **delegation,
        }
    )


def cmd_record_delegation(args: argparse.Namespace) -> str:
    header = {name: getattr(args, name) for name in TASK_HEADER_FIELDS if getattr(args, name)}
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        check_delegable(item)
        item["delegation"] = {"window": args.window, "task": args.task, "at": now(), "updates": 0, **header}
        record(item, "delegated", args.ask, window=args.window, task=args.task)
        moved = ""
        if item["kind"] == TASK_KIND and item["state"] == "accepted":
            moved = "; " + transition_item(item, "delegated", f"handed to {args.window}", None, {})
    return f"ok: {args.id} delegated to {args.window} ({args.task}){moved}"


def check_delegable(item: Item) -> None:
    """A task is handed over only once I accepted it; outreach is never the work itself."""
    if item["kind"] == TASK_KIND and item["state"] not in ("accepted", "delegated"):
        raise LedgerError(
            f"{item['id']} is {item['state']}; only an accepted task is handed over. Once I approve it: "
            f"bosun ledger transition '{item['id']}' accepted --note '<...>' --evidence "
            f"'{USER_EVIDENCE} <what I said>'"
        )
    if is_outreach(item):
        raise LedgerError(
            f"{item['id']} is outreach, not a work item. The work its reply asks for is a task: "
            f"bosun ledger spawn '{item['id']}' --title '<one line>' --ask '<one line>' --via "
            "'<reply ref>', then delegate that task. A reply for the window holding the parent goes "
            f"with bosun delegate --update '{item['id']}'"
        )


def cmd_record_move(args: argparse.Namespace) -> str:
    """The item's task now lives in another window (delivered there by `delegate --update
    --window`); --notified says the old window was told to stop."""
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        delegation = active_delegation(item)
        old = delegation["window"]
        if args.window == old:
            raise LedgerError(f"{args.id} is already delegated to {old}")
        delegation.update(window=args.window, at=now(), updates=0, moved_from=old)
        delegation.pop("last_update_at", None)
        record(
            item,
            "moved",
            args.text,
            **{"from": old, "to": args.window, "old_window_told": str(args.notified).lower()},
        )
    told = "told to stop" if args.notified else "NOT told to stop"
    return f"ok: {args.id} moved from {old} to {args.window} (the old window was {told})"


def cmd_record_update(args: argparse.Namespace) -> str:
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        delegation = active_delegation(item)
        delegation["updates"] = int(delegation.get("updates", 0)) + 1
        delegation["last_update_at"] = now()
        record(item, "update", args.text, window=delegation["window"])
    return f"ok: update {delegation['updates']} recorded on {args.id}"


# ---- what I said in a repo window, and what a window works on (lib/activity.py) ---------------

MAX_SAID_ENTRIES = 1000
DIRECT_TASK = "direct"  # the task of an item a window took on without a hand-over


def add_user_said(window: str, text: str, session: str = "", via: str = "") -> dict[str, Any]:
    """Record a prompt I typed in <window> (its UserPromptSubmit hook calls this) on the item(s)
    it is about; returns the entry. The text is kept verbatim up to MAX_SAID_LENGTH, redacted. <via>
    "phone": a message I sent from the phone through the relay, kept on the entry."""
    kept = redact.redact(activity.unwrap(text))[: activity.MAX_SAID_LENGTH]
    with locked_ledger(write=True) as ledger:
        holding = activity.held(ledger["items"].values(), window, is_open)
        items, also = activity.attribute(kept, holding)
        entry = {"at": now(), "window": window, "text": kept, "items": items, "also_held": also}
        entry.update({"session": session} if session else {})
        entry.update({"via": via} if via else {})
        said = ledger.setdefault("said", [])
        said.append(entry)
        del said[:-MAX_SAID_ENTRIES]
        for item_id in items:
            record(ledger["items"][item_id], "user-said", activity.excerpt(kept), window=window)
    emit("user-said", ", ".join(items), window, kept)
    return entry


def said_lines(entry: dict[str, Any]) -> list[str]:
    on = ", ".join(entry["items"]) or "(no item held there)"
    also = f" (the window also held {', '.join(entry['also_held'])})" if entry.get("also_held") else ""
    via = " from the phone" if entry.get("via") == "phone" else ""
    return [
        f"{entry['at']} in {entry['window']}{via} on {on}{also}:",
        *(f"  {line}" for line in entry["text"].splitlines()),
    ]


def cmd_said(args: argparse.Namespace) -> str:
    """What I typed in repo windows: about an item (also where the window held it next to
    another), in a window, since a time; oldest first, verbatim."""
    since = parse_since(args.since) if args.since else None
    with locked_ledger(write=False) as ledger:
        said = ledger.get("said", [])
    lines = [line for entry in said if said_matches(entry, args, since) for line in said_lines(entry)]
    return "\n".join(lines) or "(nothing I said in a repo window matches)"


def said_matches(entry: dict[str, Any], args: argparse.Namespace, since: datetime | None) -> bool:
    about = not args.id or args.id in activity.said_items(entry)
    where = not args.window or entry["window"] == args.window
    return about and where and (since is None or parse_time(entry["at"]) >= since)


def working_window(item: Item, given: str | None) -> str:
    """The window that says it works on <item>: --window, else the one holding it, else the
    caller's; never another window than the one holding it."""
    if not is_open(item):
        raise LedgerError(f"{item['id']} is {item['state']}; a finished item is not worked on")
    holder = (item.get("delegation") or {}).get("window", "")
    window = given or holder or STORE.caller_window
    if not window:
        raise LedgerError("give the window you work in: --window <window>")
    if holder and holder != window:
        raise LedgerError(
            f"{item['id']} is held by {holder}; moving it is the orchestrator's call "
            f"(bosun delegate --update '{item['id']}' --window '{window}', with my approval)"
        )
    return str(window)


def cmd_working(args: argparse.Namespace) -> str:
    """A window says it works on the item now (its active item). An item no window holds yet
    (work I asked for directly in that window) gets the window recorded, without a hand-over."""
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        window = working_window(item, args.window)
        delegation = item.get("delegation")
        if not delegation:
            item["delegation"] = {"window": window, "task": DIRECT_TASK, "at": now(), "updates": 0}
        record(item, activity.WORKING_MARK, args.note or "", window=window)
    taken = "" if delegation else f"; {window} now holds it (no hand-over: report it when done)"
    return f"ok: {window} is working on {args.id}{taken}"


def cmd_idle(args: argparse.Namespace) -> str:
    """The window put the item aside: it is not its active item any more, even while busy."""
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        delegation = active_delegation(item)
        record(item, activity.IDLE_MARK, args.note or "", window=delegation["window"])
    return f"ok: {delegation['window']} is not working on {args.id}"


def cmd_note(args: argparse.Namespace) -> str:
    with locked_ledger(write=True) as ledger:
        record(get_item(ledger, args.id), "note", args.text)
    return f"ok: noted on {args.id}"


# The orchestrator's reply on an item I composed on the phone (`ledger reply`): a quiet line in the item's
# thread on the phone, local to the Mac (ledger_changes.LOCAL_HISTORY_EVENTS), never a question (that is a
# decision).
COMPOSE_EVENT = "phone-compose"
REPLY_EVENT = "reply"
REPLY_MAX = 2000


def cmd_reply(args: argparse.Namespace) -> str:
    text = read_stdin("reply") if args.text == STDIN else args.text.strip()
    if not text:
        raise LedgerError("a reply needs its text")
    if len(text) > REPLY_MAX:
        raise LedgerError(f"a reply is at most {REPLY_MAX:,} characters ({len(text):,}); the phone shows 600")
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        if not any(entry.get("event") == COMPOSE_EVENT for entry in item["history"]):
            raise LedgerError(
                f"{args.id} was not composed on the phone; "
                "a reply goes to the thread of an item I sent from it"
            )
        record(item, REPLY_EVENT, redact.redact(text))
    return f"ok: replied on {args.id} (the phone shows it in the item's thread)"


STDIN = "-"
SPEC_OPTIONS = ("send", "run", "tool")
SPEC_PARTS = ("channel", "thread", "text", "args_json")


def read_stdin(what: str) -> str:
    text = sys.stdin.read().strip()
    if not text:
        raise LedgerError(f"{what} - read nothing from stdin; pass it in a quoted heredoc")
    return text


def check_spec_options(args: argparse.Namespace) -> None:
    """At most one action spec, its required parts, and at most one value read from stdin."""
    given = [name for name in SPEC_OPTIONS if getattr(args, name)]
    if len(given) > 1:
        raise LedgerError("give one action spec: --send, --run or --tool")
    if [args.action, args.text, args.args_json, args.recap].count(STDIN) > 1:
        raise LedgerError(
            "only one of the action, --text, --args-json and --recap can be read from stdin (-)"
        )
    if given:
        check_spec_parts(args)
    elif any(getattr(args, name) for name in SPEC_PARTS):
        raise LedgerError("--channel, --thread and --text go with --send slack; --args-json with --tool")
    elif not args.action:
        raise LedgerError("say what is proposed: an action, or an action spec (--send, --run, --tool)")


def check_spec_parts(args: argparse.Namespace) -> None:
    if args.send and not (args.channel and args.text):
        raise LedgerError("--send slack needs --channel <channel id> and --text <exact text | ->")
    if args.tool and not args.args_json:
        raise LedgerError("--tool needs --args-json <the call's arguments as a JSON object | ->")


def tool_arguments(value: str) -> dict[str, Any]:
    raw = read_stdin("--args-json") if value == STDIN else value
    try:
        arguments = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LedgerError(f"--args-json is not valid JSON: {exc}") from exc
    if not isinstance(arguments, dict):
        raise LedgerError("--args-json must be a JSON object: the tool call's arguments")
    return arguments


def proposal_spec(args: argparse.Namespace) -> dict[str, Any] | None:
    """The exact outward call a proposal stands for (lib/approvals.py), from propose's options."""
    check_spec_options(args)
    if args.send:
        text = read_stdin("--text") if args.text == STDIN else args.text
        return approvals.slack_spec(args.channel, text, args.thread or "")
    if args.run:
        return approvals.run_spec(args.run)
    if args.tool:
        return approvals.mcp_spec(args.tool, tool_arguments(args.args_json))
    return None


def check_spec_fits(item: Item, spec: dict[str, Any] | None) -> None:
    channel = item["fields"].get("channel")
    if spec and spec["type"] == approvals.SLACK and is_outreach(item) and channel != approvals.SLACK:
        raise LedgerError(f"{item['id']} goes out by {channel}, not Slack; fix its channel first (upsert)")


def corrected_propose(pr_id: str, args: argparse.Namespace) -> str:
    """<args>, a `propose` of a gh call, as the command that proposes it on <pr_id>."""
    words = ["bosun ledger propose", f"'{pr_id}'", shlex.quote(args.action) if args.action else ""]
    words += ["--run", shlex.quote(args.run)]
    words += ["--recap", shlex.quote(args.recap)] if args.recap else []
    words += ["--needs-unlocked-mac"] if args.needs_unlocked_mac else []
    return " ".join(filter(None, words))


def own_pr_way(pr_id: str, pr: Item | None, call: list[str], args: argparse.Namespace) -> str:
    """What to do instead with a gh call of <pr_id> proposed on another item (<pr>: the PR's item, if any)."""
    corrected = corrected_propose(pr_id, args)
    if pr is None:
        url = approvals.pr_url(pr_id)
        upsert = f"bosun ledger upsert '{pr_id}' --kind my-pr --url '{url}' --title '<PR title>'"
        return f"the ledger has no {pr_id} yet, so record it first: {upsert} && {corrected}"
    if not is_open(pr):
        return f"{pr_id} is {pr['state']}; nothing to propose"
    if call == approvals.GH_MERGE and approvals.pending_call(pr) == approvals.GH_READY:
        return (
            f"{pr_id} has a gh pr ready proposal pending, which the merge would replace: once that call has "
            f"been made, propose the merge there: {corrected}"
        )
    return f"propose it there: {corrected}"


def check_on_own_pr(ledger: Ledger, item: Item, args: argparse.Namespace) -> None:
    """Refuse `gh pr ready|merge <url>` proposed on any item but that PR's own: only there can the phone
    offer it, a pre-approval cover it and the watches follow it. GitHub's names ignore case, so the ids
    are compared without it."""
    found = approvals.pr_call(args.run) if args.run else None
    if found is None or found[1].casefold() == item["id"].casefold():
        return
    call, named = found
    pr_id = next((known for known in ledger["items"] if known.casefold() == named.casefold()), named)
    raise LedgerError(
        f"{' '.join(call)} is proposed only on its PR's own item, {pr_id}, not on {item['id']}, so nothing "
        f"was recorded; {own_pr_way(pr_id, ledger['items'].get(pr_id), call, args)}"
    )


# A proposal's recap (policy.md, "Presenting a plan"): what it is and why it came up, what each answer
# leads to, the recommendation and what happens with no answer; shown first on the phone's card and under
# the proposal in `ledger list`, so the recap in chat and on the phone are one text.
RECAP_MAX = 400
RECAP_LINES = 4


def recap_problem(recap: str) -> str | None:
    """Why <recap> cannot be a proposal's recap: at most RECAP_MAX characters on at most RECAP_LINES lines."""
    lines = [line for line in recap.splitlines() if line.strip()]
    if len(recap) > RECAP_MAX:
        return (
            f"--recap is {len(recap)} characters; at most {RECAP_MAX}: what, why, what each answer leads to"
        )
    if len(lines) > RECAP_LINES:
        return (
            f"--recap has {len(lines)} lines; at most {RECAP_LINES}: what, options, recommendation, no answer"
        )
    return None


def read_recap(value: str | None) -> str:
    """The recap given with --recap (- reads it from stdin), checked; "" for none."""
    if value is None:
        return ""
    recap = read_stdin("--recap") if value == STDIN else value.strip()
    if why := recap_problem(recap):
        raise LedgerError(why)
    return recap


def same_pending(existing: dict[str, Any] | None, action: str, spec: dict[str, Any] | None) -> bool:
    """Whether <existing> already proposes this, and was not used up (approved and carried out)."""
    if not existing or existing["action"] != action or existing.get("spec") != spec:
        return False
    return not ((existing.get("approval") or {}).get("used_at") or existing.get("auto_approved"))


def set_proposal(
    item: Item, action: str, spec: dict[str, Any] | None, recap: str = "", *, unlocked_mac: bool = False
) -> str:
    """Put the proposal on <item>; <unlocked_mac>: its step needs the Mac unlocked (lib/unlock_watch.py)."""
    existing = item.get("proposal")
    if existing:
        record(item, "proposal-replaced", existing["action"])
    item["proposal"] = {
        "action": action,
        "proposed_at": now(),
        **({"spec": spec} if spec else {}),
        **({"recap": recap} if recap else {}),
        **({approvals.NEEDS_UNLOCKED_MAC: True} if unlocked_mac else {}),
    }
    record(item, "proposed", action)
    if is_outreach(item) and item["state"] == "draft":
        return "; " + transition_item(item, "proposed", "outgoing message proposed", None, {})
    return ""


def same_proposal_again(item: Item, existing: dict[str, Any], recap: str, *, unlocked_mac: bool) -> str:
    """The same proposal again: unchanged, but for a new recap, which takes the old one's place, and for
    --needs-unlocked-mac, which it then carries (the action my approval is for stays as it was, so neither
    needs a new yes)."""
    changed = []
    if recap and recap != existing.get("recap"):
        existing["recap"] = recap
        record(item, "recap-updated", recap)
        changed.append("recap of the proposal pending on {id} updated")
    if unlocked_mac and not existing.get(approvals.NEEDS_UNLOCKED_MAC):
        existing[approvals.NEEDS_UNLOCKED_MAC] = True
        record(item, "needs-unlocked-mac", "the approved step needs the Mac unlocked")
        changed.append("the proposal pending on {id} is marked as needing the Mac unlocked")
    if changed:
        return "ok: " + "; ".join(changed).format(id=item["id"])
    return f"unchanged: {item['id']} already has this proposal pending since {existing['proposed_at']}"


def cmd_propose(args: argparse.Namespace) -> str:
    spec = proposal_spec(args)
    if args.action == STDIN:
        args.action = read_stdin("propose")
    action = args.action or approvals.describe(spec or {})
    args.recap = recap = read_recap(args.recap)
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        if not is_open(item):
            raise LedgerError(f"{args.id} is {item['state']}; nothing to propose")
        check_spec_fits(item, spec)
        check_on_own_pr(ledger, item, args)
        existing = item.get("proposal")
        if existing and same_pending(existing, action, spec):
            return same_proposal_again(item, existing, recap, unlocked_mac=args.needs_unlocked_mac)
        moved = set_proposal(item, action, spec, recap, unlocked_mac=args.needs_unlocked_mac)
    then = f". Once I approve it: bosun ledger approve '{args.id}' --quote '<my exact words>'"
    if (
        not spec
    ):  # a plan: my yes recorded the same way, then it is carried out and closed; outreach needs its call
        then = (
            ""
            if is_outreach(item)
            else f"{then}, then carry it out and: bosun ledger resolve '{args.id}' done"
        )
    return f"ok: proposal pending on {args.id}{moved}{then}"


MAX_QUOTE_LENGTH = 500


@dataclass(frozen=True)
class SessionPrompts:
    """The prompts of the agent session a command runs in, and how to tell mine among them."""

    prompts: approvals.PromptSource
    speaker: approvals.Speaker
    replies: approvals.ReplySource | None = None
    transcript: str = ""


def approving_session() -> SessionPrompts | None:
    """The prompts of the agent session that runs `ledger approve` (agent_state.calling_session), to
    check a quote of my words in; None from a terminal (the guard checks the quote when the call is
    made). Refused, as kg refuses a quote it cannot check (knowledge.session_or_refuse), in an agent
    whose prompts bosun cannot read or a session whose transcript is not there: recorded unchecked,
    the approval would only be denied at the call."""
    session = agent_state.calling_session()
    if session is None:
        return None
    if not session.verifies_quotes:
        raise LedgerError(
            f"bosun cannot check my words in {session.agent_name}, so nothing was recorded: record my "
            "approval in the orchestrator's session, where I gave it, or from a terminal"
        )
    if session.transcript is None or not session.transcript.is_file():
        raise LedgerError(
            "this session's transcript is not there to check the quote in, so nothing was recorded"
        )
    speaker = events.speaker(STORE.state_dir, STORE.orchestrator, STORE.drain_prompt)
    transcript = str(session.transcript)
    return SessionPrompts(
        approvals.transcript_prompts(transcript),
        speaker,
        approvals.transcript_replies(transcript),
        transcript,
    )


def check_approval_quote(item: Item, approval: dict[str, Any], session: SessionPrompts | None) -> bool:
    """Refuse an approval whose quote the guard would not take (approvals.quote_verified, from where my yes
    may start: approvals.yes_since), checked in the session that records it; True when it was checked there,
    False from no session, where there is nothing to check it in yet."""
    if session is None:
        return False
    since = approvals.yes_since(item, session.prompts, session.speaker, session.replies)
    if approvals.quote_verified(approval, since, session.prompts, session.speaker):
        return True
    item_id = item["id"]
    raise LedgerError(
        f"the quote {approval['quote']!r} does not count as my approval of {item_id} in this session, so "
        f"nothing was recorded: {approval_words.QUOTE_RULE}. Quote my reply as I typed it: all of it when it "
        "is short, else at least 8 characters of whole words of it that hold my yes to this item"
    )


def learning_yes(item_id: str, quote: str | None) -> str:
    """My yes to applying the learning proposal <item_id> (`bosun learn apply`), as its history records it:
    one I gave on the phone (its proposal approved there), a run from a terminal (me), or from an agent's
    session my words quoted, checked as `ledger approve` checks them. Refused otherwise, so that the
    orchestrator never writes a rule into my policy on its own word (and Claude Code's auto mode may let the
    call through by rule: approval_record_settings in lib/common.sh)."""
    with locked_ledger(write=False) as ledger:
        item = get_item(ledger, item_id)
    proposal = item.get("proposal")
    if not proposal:
        return "nothing to apply"  # learn refuses it in its own words (no pending proposal)
    if approvals.proposal_status(proposal) == approvals.APPROVED_UNUSED and approvals.is_phone_approval(
        proposal.get("approval")
    ):
        return "my yes on the phone"
    met = met_yes(item)
    if met:
        return met
    session = approving_session()
    if session is None:
        return "run by me"
    words = approvals.normalize(quote or "")
    if not words or len(words) > MAX_QUOTE_LENGTH:
        raise LedgerError(
            f"from an agent's session, applying {item_id} takes my words of yes to it: bosun learn apply "
            f"'{item_id}' --quote '<my exact words>' (1 to {MAX_QUOTE_LENGTH} characters); nothing was "
            "applied"
        )
    check_approval_quote(item, {"at": now(), "quote": words}, session)
    return f"my yes: '{words}'"


TERMINAL_YES = "run by me in a terminal"


def approve_by_hand(item_id: str, quote: str | None) -> str:
    """My yes to a learning change I make by hand (bosun's code, setup, outreach, the ledger: `bosun learn
    apply` on one), recorded on its proposal as `ledger approve` records a plan (approvals.plan_approval): it
    no longer waits on me (approved, not yet carried out), the phone withdraws its card, and `bosun learn
    done` closes it once made. From an agent's session my words are checked as for `ledger approve`; from a
    terminal the run is mine. One approved already (on the phone, in chat, or once a condition held) is left
    as it is."""
    session = approving_session()
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, item_id)
        proposal = item.get("proposal")
        if not proposal:
            raise LedgerError(f"{item_id} has no pending proposal")
        if approvals.proposal_status(proposal) == approvals.APPROVED_UNUSED:
            label = approvals.proposal_label(proposal)
            return f"ok: {item_id} is approved already ({label}); nothing recorded"
        words = quoted_words(quote) if session is not None or quote else TERMINAL_YES
        approval = approvals.plan_approval(now(), str(proposal["action"]), words)
        checked = check_approval_quote(item, approval, session)
        proposal["approval"] = approval
        verified = {approvals.VERIFIED_KEY: approval["at"]} if checked else {}
        record(item, approvals.APPROVED_EVENT, words, action=proposal["action"], **verified)
    return f"ok: {item_id} approved ('{words}')"


def met_yes(item: Item) -> str | None:
    """My yes on a condition to <item>'s proposal, whose condition `ledger approve --met` found holding: the
    approval it recorded, still unused and for this very proposal, as its approved entry says."""
    proposal = item.get("proposal") or {}
    approval = proposal.get("approval") or {}
    if approvals.proposal_status(proposal) != approvals.APPROVED_UNUSED:
        return None
    for entry in reversed(item.get("history") or []):
        if entry.get("event") == approvals.APPROVED_EVENT and entry.get("at") == approval.get("at"):
            condition = entry.get(approvals.ONCE_KEY)
            return f"my yes once {condition}: '{approval.get('quote')}'" if condition else None
    return None


PROPOSE_FIRST = (
    "bosun ledger propose '{id}' --send slack --channel <id> [--thread <ts>] --text - <<'EOF' (or --run "
    "'<command>', or --tool <tool> --args-json -)"
)


def approvable(item: Item) -> dict[str, Any]:
    """<item>'s pending proposal that `ledger approve` records my yes to: an exact call (its spec), or a plan
    (one with no spec, plan_approval). Refused: no proposal, a learning change with no spec (bosun learn apply
    --quote), outreach with no exact message, and a call whose approval was used."""
    item_id = item["id"]
    proposal: dict[str, Any] | None = item.get("proposal")
    if not proposal:
        raise LedgerError(
            f"{item_id} has no pending proposal; propose it first: {PROPOSE_FIRST.format(id=item_id)}"
        )
    if not proposal.get("spec") and item["kind"] == LEARNING_KIND:
        raise LedgerError(
            f"{item_id} is a learning proposal: record my yes with bosun learn apply '{item_id}' --quote "
            "'<my words of yes>' (for a change made by hand too; done closes that one once made)"
        )
    if not proposal.get("spec") and is_outreach(item):
        raise LedgerError(
            f"{item_id} has no pending proposal with an action spec; propose the exact call first: "
            + PROPOSE_FIRST.format(id=item_id)
        )
    if (proposal.get("approval") or {}).get("used_at"):
        raise LedgerError(f"{item_id}'s approval was already used; propose it again for another call")
    return proposal


def quoted_words(quote: str | None) -> str:
    words = approvals.normalize(quote or "")
    if not words or len(words) > MAX_QUOTE_LENGTH:
        raise LedgerError(
            f"--quote takes my exact words of approval as I typed them (1 to {MAX_QUOTE_LENGTH} characters)"
        )
    return words


def cmd_approve(args: argparse.Namespace) -> str:
    """Record my approval of the pending proposal, quoting my words: of its action spec, which the guard lets
    through exactly once (lib/approvals.py), or of a plan with no spec, which is then carried out and closed
    with `ledger resolve <id> done`. From an agent's session, a quote the guard would not take is refused
    here (check_approval_quote), for a plan too. With --once, my yes waits on a condition (approve_once);
    with --met, the condition holds (approve_met)."""
    if args.met is not None:
        if args.once or args.quote:
            raise LedgerError("--met takes no --quote or --once: it uses the yes I gave on the condition")
        return approve_met(args.id, args.met)
    if args.once is not None:
        return approve_once(args.id, args.quote, args.once)
    quote = quoted_words(args.quote)
    session = approving_session()
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        proposal = approvable(item)
        spec = proposal.get("spec")
        approval = (
            {"at": now(), "quote": quote, "hash": approvals.spec_hash(spec)}
            if spec
            else approvals.plan_approval(now(), str(proposal["action"]), quote)
        )
        checked = check_approval_quote(item, approval, session)
        proposal["approval"] = approval
        verified = {approvals.VERIFIED_KEY: approval["at"]} if checked else {}
        record(item, approvals.APPROVED_EVENT, quote, action=proposal["action"], **verified)
    if not spec:
        return (
            f"ok: {args.id}'s plan approved ('{quote}'); carry it out, proposing each outward call it needs "
            f"with its exact call, and once the last is proposed: bosun ledger resolve '{args.id}' done"
        )
    return f"ok: {args.id} approved ('{quote}'); make exactly the proposed call now"


MAX_CONDITION_LENGTH = 200


def approve_once(item_id: str, quote: str | None, condition: str) -> str:
    """My yes to <item_id>'s pending proposal once <condition> holds ("yes, once X"), my words checked as for
    `ledger approve`: kept as an approved-once history entry (approvals.once_entry), never as the proposal's
    approval, so nothing is carried out and the guard lets nothing through on it. Until `--met`, the lists
    show the item as approved once <condition>, apart from what waits on me. A learning change takes it too
    (`bosun learn approve-once`)."""
    words = quoted_words(quote)
    condition = " ".join(condition.split())
    if not condition or len(condition) > MAX_CONDITION_LENGTH:
        raise LedgerError(
            f"--once takes the condition my yes waits on (1 to {MAX_CONDITION_LENGTH} characters)"
        )
    session = approving_session()
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, item_id)
        proposal = once_approvable(item)
        entry = {"at": now(), "quote": words}
        checked = check_approval_quote(item, entry, session)
        verified = {approvals.VERIFIED_KEY: entry["at"]} if checked else {}
        record(
            item,
            approvals.APPROVED_ONCE_EVENT,
            words,
            action=proposal["action"],
            **{approvals.CONDITION_KEY: condition, approvals.HASH_KEY: approvals.proposal_hash(proposal)},
            **verified,
        )
    return (
        f"ok: {item_id} approved once {condition} ('{words}'); nothing is carried out until then. It is "
        f"listed as approved once {condition} (FYI), not as waiting on me. Once it holds: bosun ledger "
        f"approve '{item_id}' --met '<what shows it holds>'"
    )


def once_approvable(item: Item) -> dict[str, Any]:
    """<item>'s pending proposal that a yes on a condition may wait on: any pending proposal awaiting me (a
    call, a plan, a learning change, outreach's exact message)."""
    proposal: dict[str, Any] | None = item.get("proposal")
    if not proposal:
        raise LedgerError(
            f"{item['id']} has no pending proposal; propose it first: {PROPOSE_FIRST.format(id=item['id'])}"
        )
    if not approvals.needs_you(proposal):
        raise LedgerError(
            f"{item['id']}'s proposal does not wait on me ({approvals.proposal_label(proposal)})"
        )
    return proposal


def approve_met(item_id: str, evidence: str) -> str:
    """The condition my yes on <item_id> waited on holds now (<evidence>: what shows it). A plan or a learning
    change (no spec) then has my recorded yes as its approval, carried out as any approved one is (approved,
    not yet carried out). An outward call goes back to waiting on me, the condition named: the guard takes
    only a yes given in the session that makes the call."""
    evidence = " ".join(evidence.split())
    if not evidence:
        raise LedgerError("--met takes what shows the condition holds now")
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, item_id)
        once = approvals.once_entry(item)
        if once is None:
            raise LedgerError(f"{item_id} has no yes of mine waiting on a condition")
        proposal = item["proposal"]
        condition = str(once.get(approvals.CONDITION_KEY, ""))
        if proposal.get("spec"):
            record(item, approvals.ONCE_MET_EVENT, evidence, **{approvals.CONDITION_KEY: condition})
            return (
                f"ok: {item_id}'s condition ({condition}) holds; its call waits on my yes again: list it "
                f"under Needs your approval, saying I approved it once {condition} and that it holds now"
            )
        quote = str(once.get("note", ""))
        approval = approvals.plan_approval(now(), str(proposal["action"]), quote)
        proposal["approval"] = approval
        verified = {approvals.VERIFIED_KEY: approval["at"]} if once.get(approvals.VERIFIED_KEY) else {}
        record(
            item,
            approvals.APPROVED_EVENT,
            quote,
            action=proposal["action"],
            met=evidence,
            **{approvals.ONCE_KEY: condition},
            **verified,
        )
    after = (
        f"bosun learn apply '{item_id}' (or done for a change made by hand)"
        if item["kind"] == LEARNING_KIND
        else f"carry it out, then bosun ledger resolve '{item_id}' done"
    )
    return f"ok: {item_id}'s condition ({condition}) holds; my yes ('{quote}') stands: {after}"


APPROVAL_USED = approvals.APPROVAL_USED
AUTO_APPROVED = approvals.AUTO_APPROVED


# ---- pre-approvals: my yes ahead of time (approvals.Grant) -------------------------------------

AHEAD_UNITS = {"h": timedelta(hours=1), "d": timedelta(days=1)}
AHEAD_SPAN = re.compile(r"^(\d+)([hd])$")


def parse_until(value: str | None, moment: datetime) -> datetime:
    """--until: a span (8h, 2d), an ISO time, or HH:MM (today, local; tomorrow once past); at most
    approvals.MAX_AHEAD ahead, and in the future."""
    if not value:
        return moment + approvals.DEFAULT_AHEAD
    span = AHEAD_SPAN.match(value.strip())
    if span:
        until = moment + int(span[1]) * AHEAD_UNITS[span[2]]
    else:
        until = parse_since(value)
        if CLOCK_TIME.match(value.strip()) and until <= moment:
            until += timedelta(days=1)
    if not moment < until <= moment + approvals.MAX_AHEAD:
        raise LedgerError(
            f"--until must be in the future and at most {approvals.MAX_AHEAD.days} days ahead, not {value!r}"
        )
    return until


def ahead_actions(value: str) -> str:
    """--action: one or more of approvals.AHEAD_ACTIONS, comma-separated (merge,ready), in their order."""
    names = [a.strip() for a in value.split(",") if a.strip()]
    if not names or any(a not in approvals.AHEAD_ACTIONS for a in names):
        raise argparse.ArgumentTypeError(f"takes {' or '.join(approvals.AHEAD_ACTIONS)}, comma-separated")
    return ",".join(a for a in approvals.AHEAD_ACTIONS if a in names)


def ahead_items(ledger: Ledger, ids: list[str], actions: str) -> list[Item]:
    """The open items a pre-approval names, each one a PR every action may cover
    (approvals.ahead_scope_problem for the item's own `gh pr <action> <URL>`)."""
    found = []
    for item_id in dict.fromkeys(ids):
        item = get_item(ledger, item_id)
        if not is_open(item):
            raise LedgerError(f"{item_id} is {item['state']}; a pre-approval covers only open PRs")
        url = item.get("url") or (
            approvals.pr_url(item_id) if item.get("kind") == approvals.MY_PR_KIND else ""
        )
        for action in actions.split(","):
            own = {"type": approvals.RUN, "command": f"gh pr {action} {url}"}
            problem = approvals.ahead_scope_problem(item, actions, own)
            if problem:
                raise LedgerError(f"{item_id}: {problem}")
        found.append(item)
    return found


def asked_terms(args: argparse.Namespace, moment: datetime) -> approvals.AheadTerms:
    """The call's --action, --until and --runs, each its default when left out."""
    runs = approvals.DEFAULT_AHEAD_RUNS if args.runs is None else args.runs
    if not 1 <= runs <= approvals.MAX_AHEAD_RUNS:
        raise LedgerError(f"--runs takes 1 to {approvals.MAX_AHEAD_RUNS} runs per PR")
    until = parse_until(args.until, moment).astimezone(UTC).isoformat(timespec="seconds")
    return approvals.AheadTerms(args.action or approvals.DEFAULT_AHEAD_ACTION, until, runs)


def offered_terms(
    offers: Mapping[str, approvals.Offer], args: argparse.Namespace, asked: approvals.AheadTerms
) -> dict[str, approvals.AheadTerms]:
    """Each PR's terms as its own open offer has them, when the call's terms are the same (one left out is the
    offer's); {} when one it gives differs from any offer's, or with no offers."""
    terms = {i: approvals.AheadTerms(offer.action, offer.until, offer.runs) for i, offer in offers.items()}
    same = all(
        (not args.action or t.action == asked.action)
        and (not args.until or t.until == asked.until)
        and (args.runs is None or t.runs == asked.runs)
        for t in terms.values()
    )
    return terms if same else {}


def granting_session(session: SessionPrompts | None) -> SessionPrompts:
    """The orchestrator's session, where a pre-approval is recorded: a grant outlives the session, so its
    words are checked when it is recorded. Refused from a terminal and from any other window, whose words are
    never a yes: by its name (from_repo_window) and by where its transcript stands."""
    if session is None or session.replies is None:
        raise LedgerError(
            "a pre-approval is recorded in the orchestrator's session, where I gave it, so that bosun can "
            "check my words there; nothing was recorded"
        )
    home = claude_state.project_dir(STORE.orchestrator_dir) if STORE.orchestrator_dir else None
    if from_repo_window() or (home is not None and Path(session.transcript).parent != home):
        raise LedgerError(
            "a pre-approval is recorded only in the orchestrator's session: words typed in another window "
            "are not my yes to one; nothing was recorded"
        )
    return session


def grant_terms(
    ledger: Ledger, args: argparse.Namespace, quote: str, session: SessionPrompts, moment: datetime
) -> tuple[str, dict[str, approvals.AheadTerms]]:
    """(since, each PR's terms) for a pre-approval quoting <quote>. When every PR has an open offer of the
    call's terms, my words typed after the offers will do (approvals.offer_words_since); else they must be
    in my last prompt, with every PR named, in them or in the reply they answered (approvals.grant_anchor).
    Refused otherwise, with the question to ask me."""
    ids = list(dict.fromkeys(args.ids))
    asked = asked_terms(args, moment)
    offers = approvals.offers_on(ids, ledger["items"], moment)
    offered = offered_terms(offers, args, asked)
    answered = approvals.offer_words_since(offers, quote, session.prompts, session.speaker, moment)
    if offered and answered:
        return answered, offered
    replies = session.replies or list
    anchor = approvals.grant_anchor(ids, session.prompts, session.speaker, replies, moment, quote)
    words = {"at": moment.isoformat(timespec="seconds"), "quote": quote}
    if anchor is not None and approvals.quote_verified(
        words, anchor.isoformat(), session.prompts, session.speaker
    ):
        return anchor.isoformat(timespec="seconds"), dict.fromkeys(ids, asked)
    raise LedgerError(
        grant_refusal(quote, offered or dict.fromkeys(ids, asked), other_terms=bool(answered and not offered))
    )


def grant_refusal(quote: str, terms: Mapping[str, approvals.AheadTerms], *, other_terms: bool) -> str:
    """Why <quote> records no pre-approval on <terms>, and the one question to ask me. <other_terms>: my words
    do follow an open offer on every PR, but the call's terms are not the offers'."""
    retry = (
        " Every one of these PRs has an open offer made before those words, with other terms than this "
        "call's: if my words said yes to these PRs, run it again without --action, --until and --runs, which "
        "takes each offer's own, and ask me nothing."
        if other_terms
        else ""
    )
    ask = "Only if they did not, ask" if other_terms else "Ask"
    return (
        f"the quote {quote!r} does not count as my pre-approval of {', '.join(terms)} in this session, so "
        "nothing was recorded: it must be my words typed after an open offer of the same terms on every one "
        "of these PRs, or be in my last prompt and name every one of them (its number will do) or answer a "
        f"reply that named them ({approval_words.QUOTE_RULE}).{retry}\n"
        f"{ask} me this one question in this same reply, as written; do not leave it for later:\n"
        f"  {approvals.ahead_question(terms)}\n"
        f"Once I say yes: {approvals.ahead_commands(terms)}"
    )


def cmd_pre_approve(args: argparse.Namespace) -> str:
    """Record my yes ahead of time (approvals.Grant) on each named PR, or with --revoke end it."""
    if args.revoke:
        return revoke_grants(args.ids, args.note)
    if args.offer:
        return offer_grant(args)
    quote = approvals.normalize(args.quote or "")
    if not quote or len(quote) > MAX_QUOTE_LENGTH:
        raise LedgerError(
            f"--quote takes my exact words as I typed them (1 to {MAX_QUOTE_LENGTH} characters)"
        )
    moment = datetime.now(UTC).replace(microsecond=0)
    asked = asked_terms(args, moment)
    session = granting_session(approving_session())
    with locked_ledger(write=True) as ledger:
        ahead_items(ledger, args.ids, asked.action)
        since, terms = grant_terms(ledger, args, quote, session, moment)
        for item_id, given in terms.items():
            [item] = ahead_items(ledger, [item_id], given.action)
            at = moment.isoformat(timespec="seconds")
            grant = approvals.Grant(
                at, quote, given.action, given.until, given.runs, since, session.transcript, False
            )
            record(item, approvals.PRE_APPROVED, quote, **approvals.grant_entry(grant))
            # stamped with the entry's own time, which Grant.of compares it with
            item["history"][-1][approvals.VERIFIED_KEY] = item["history"][-1]["at"]
    scope = "; ".join(
        f"{given.action} on {', '.join(ids)} until {given.until}, up to {given.runs} run(s) each"
        for given, ids in approvals.by_terms(terms)
    )
    return (
        f"ok: pre-approved {scope}. When one is ready (its window reports CI green, or "
        "none in a repository without CI, with nothing open), propose the exact call "
        "(bosun ledger propose '<id>' --run '<command>') and make it: no new yes is needed"
    )


def offer_grant(args: argparse.Namespace) -> str:
    """Offer the pre-approval for my yes on the phone (approvals.Offer): bosun's report sends it as a card
    that lists the PRs, the calls and until when; Approve there records it. No words of mine yet."""
    if args.quote:
        raise LedgerError("--offer records no words of mine: it asks for my yes on the phone; drop --quote")
    ids = list(dict.fromkeys(args.ids))
    if len(ids) > approvals.MAX_OFFER_ITEMS:
        raise LedgerError(
            f"an offer covers at most {approvals.MAX_OFFER_ITEMS} PRs, so its card lists them all"
        )
    if len("\n- ".join(ids)) > approvals.MAX_OFFER_LIST:
        raise LedgerError(
            "those PRs' names are too long for one card to list them all; offer fewer at a time"
        )
    moment = datetime.now(UTC).replace(microsecond=0)
    asked = asked_terms(args, moment)
    at = moment.isoformat(timespec="seconds")
    offer = approvals.Offer(at, tuple(ids), asked.action, asked.until, asked.runs)
    with locked_ledger(write=True) as ledger:
        for item in ahead_items(ledger, ids, asked.action):
            record(item, approvals.PRE_APPROVAL_OFFERED, "offered for my yes on the phone", **offer.entry())
    return (
        f"ok: offered a pre-approval of {asked.action} on {', '.join(ids)} until {asked.until}, up to "
        f"{asked.runs} run(s) each, for my yes on the phone. Nothing is approved until I answer it there or "
        "say yes in chat, after this and in any words: then record it with --quote on the PRs my words say "
        "yes to, without --action, --until and --runs (the offer has them)"
    )


def revoke_grants(ids: list[str], note: str) -> str:
    with locked_ledger(write=True) as ledger:
        ended = []
        for item_id in dict.fromkeys(ids):
            item = get_item(ledger, item_id)
            moment = datetime.now(UTC)
            offered = approvals.offers_on([item_id], ledger["items"], moment)
            if offered or approvals.live_grant(item, moment) is not None:
                record(item, approvals.PRE_APPROVAL_REVOKED, note or "revoked")
                ended.append(item_id)
    return (
        f"ok: pre-approval revoked on {', '.join(ended)}" if ended else "no pre-approval holds on those items"
    )


def grant_line(item: Item, grant: approvals.Grant) -> str:
    used = ", ".join(
        f"{approvals.runs_since(item, grant, action)} of {grant.runs} {action} run(s) used"
        for action in grant.actions
    )
    given = "on the phone" if grant.via == approvals.PHONE_VIA else f"('{grant.quote}')"
    return f"{item['id']}  {grant.action} until {grant.until}, {used}, given {grant.at} {given}"


def cmd_pre_approvals(_args: argparse.Namespace) -> str:
    """The pre-approvals that hold now, one line per PR."""
    moment = datetime.now(UTC)
    with locked_ledger(write=False) as ledger:
        lines = [
            grant_line(item, grant)
            for item in by_creation(ledger["items"].values())
            if is_open(item) and (grant := approvals.live_grant(item, moment))
        ]
        offers = [
            f"offered on the phone: {offer.action} on {', '.join(offer.items)} until {offer.until}, "
            f"{offer.runs} run(s) each (since {offer.at})"
            for _item, offer in approvals.open_offers(ledger["items"], moment)
        ]
    return "\n".join(lines + offers) or "no pre-approval holds now"


APPROVAL_CARRIED_OUT = "approval-carried-out"
APPROVAL_FAILED = "approval-failed"
CARRIED_OUT_NOTE = "carried out by the approved call ({tool})"
# Kinds whose proposal only their own command closes (resolve_proposal refuses them): the call's
# success marks it carried out instead.
KEEPS_PROPOSAL_OPEN = {OUTREACH_KIND: "ledger sent", LEARNING_KIND: "bosun learn"}
FAILED_NOTE = "{reason}; approvals are single-use: propose it again and get a new approval"


def approval_note(approval: dict[str, Any]) -> str:
    """What an approval's history notes: my words, or that I approved it on the phone (no quote)."""
    if approvals.is_phone_approval(approval):
        return PHONE_APPROVAL_NOTE
    return str(approval.get("quote") or "")


PHONE_APPROVAL_NOTE = "Approve, on the phone (Face ID)"
# The acceptance of a task I composed on the phone and sent behind Face ID (lib/phone_compose.py): my yes,
# never my words, which stay in its local `phone-compose` entry.
PHONE_COMPOSE_NOTE = "Sent from the phone (Face ID)"


def use_approval(
    item: Item,
    verdict: approvals.Verdict,
    call: approvals.Call,
    context: approvals.CallContext | None = None,
) -> None:
    """The guard let <call> through for <item>: an approval is used up; a standing class is noted,
    on the proposal it carried out if any (`ledger approvals` lists both, the check-in the
    standing ones). Either way the proposal's record keeps the call's hash and <context> (session,
    transcript), so the call's result can settle it (settle_call)."""
    proposal = item.get("proposal")
    used = {"call": approvals.call_hash(call), **(context or approvals.CallContext()).record()}
    if verdict.outcome == approvals.APPROVED and proposal:
        proposal["approval"].update(used_at=now(), **used)
        record(
            item,
            APPROVAL_USED,
            approval_note(proposal["approval"]),
            action=proposal["action"],
            tool=call.tool,
        )
        return
    carried_out = bool(
        proposal and approvals.call_matches(proposal.get("spec") or {}, call.tool, call.tool_input)
    )
    if proposal and carried_out:
        proposal["auto_approved"] = {"at": now(), "class": verdict.cls, **used}
    action = proposal["action"] if proposal and carried_out else approvals.describe(approvals.call_spec(call))
    record(
        item,
        AUTO_APPROVED,
        verdict.cls,
        action=action,
        tool=call.tool,
        comment=verdict.comment,
        why=verdict.why,
    )


def settle_call(
    item: Item, call: approvals.Call, outcome: approvals.Outcome, context: approvals.CallContext
) -> str:
    """The call that used <item>'s approval ended (approvals.carried_out_by found it). Success
    closes the proposal as done; outreach keeps it for `ledger sent` (which records the message
    ref and resolves it), marked carried out so it no longer waits on me. Failure leaves it open
    and records approval-failed: it needs a new proposal and approval. Unknown: nothing."""
    proposal = item["proposal"]
    grant = approvals.used_grant(proposal)
    if outcome.ok is None or grant is None:
        return ""
    ids = {"tool": call.tool, "tool_use_id": context.tool_use_id}
    if not outcome.ok:
        grant["failed"] = {"at": now(), "reason": outcome.reason, **ids}
        record(
            item, APPROVAL_FAILED, FAILED_NOTE.format(reason=outcome.reason), action=proposal["action"], **ids
        )
        return f"{item['id']}: approval-failed"
    note = CARRIED_OUT_NOTE.format(tool=call.tool)
    closer = KEEPS_PROPOSAL_OPEN.get(item["kind"])
    if closer:
        grant["carried_out"] = {"at": now(), **ids}
        record(
            item,
            APPROVAL_CARRIED_OUT,
            f"{note}; {closer} closes the proposal",
            action=proposal["action"],
            **ids,
        )
        return f"{item['id']}: carried out ({closer} closes the proposal)"
    item["proposal"] = None
    record(item, "proposal-done", note, action=proposal["action"], **ids)
    return f"{item['id']}: proposal done"


def approval_rows(items: dict[str, Item], kinds: tuple[str, ...], since: datetime | None) -> list[str]:
    found = [
        (entry["at"], item["id"], entry)
        for item in items.values()
        for entry in item["history"]
        if entry["event"] in kinds and (since is None or parse_time(entry["at"]) >= since)
    ]
    rows = sorted(found, key=lambda row: (row[0], row[1]))
    return [
        f"{at}  {item_id}  {entry['event']} ({entry.get('note', '')}) {entry.get('tool', '')}: "
        f"{activity.excerpt(entry.get('action', ''))}"
        for at, item_id, entry in rows
    ]


def cmd_approvals(args: argparse.Namespace) -> str:
    """Calls the guard let through (approved in chat, or under a standing class), newest last."""
    since = parse_since(args.since) if args.since else None
    kinds = (AUTO_APPROVED,) if args.auto else (APPROVAL_USED, AUTO_APPROVED)
    with locked_ledger(write=False) as ledger:
        lines = approval_rows(ledger["items"], kinds, since)
    return "\n".join(lines) or "no calls approved by the guard" + (
        f" since {args.since}" if args.since else ""
    )


def cmd_resolve(args: argparse.Namespace) -> str:
    return resolve_proposal(args.id, args.outcome, args.note)


def resolve_proposal(item_id: str, outcome: str, note: str, *, by_learn: bool = False) -> str:
    """Close the pending proposal on <item_id>. A learning proposal only through `bosun learn`
    (<by_learn>), which also applies the change and closes the item, so the two cannot drift."""
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, item_id)
        proposal = item.get("proposal")
        if not proposal:
            raise LedgerError(f"{item_id} has no pending proposal")
        if item["kind"] == LEARNING_KIND and not by_learn:
            raise LedgerError(
                f"{item_id} is a learning proposal: close it with bosun learn apply '{item_id}' --quote "
                "'<my words of yes>' "
                f"(or done '{item_id}' for a change made by hand, reject '{item_id}' --note '<why>')"
            )
        if is_outreach(item) and outcome == "done":
            raise LedgerError(
                f"{item_id} is outreach: once its message is sent, record it with bosun ledger "
                f"sent '{item_id}' --ref '<permalink or message id>', which resolves the proposal"
            )
        item["proposal"] = None
        record(item, f"proposal-{outcome}", note, action=proposal["action"])
        moved = ""
        if is_outreach(item) and item["state"] == "proposed":
            moved = "; " + transition_item(item, "draft", f"message {outcome}", None, {})
    return f"ok: proposal on {item_id} {outcome}{moved}"


# ---- approved calls carried out before the PostToolUse hook (one-time cleanup) ----------------

# The transcript's tool_use comes before the PermissionRequest hook uses the approval; its time
# and ours (whole seconds) differ by a few seconds.
EVIDENCE_WINDOW = timedelta(minutes=5)


@dataclass(frozen=True)
class Unsettled:
    """A pending proposal whose approval was used, with no result recorded yet."""

    item_id: str
    spec: dict[str, Any]
    used_at: str
    transcript: str


def unsettled(items: dict[str, Item]) -> list[Unsettled]:
    found = []
    for item, proposal in approvals.pending_specs(items):
        grant = approvals.used_grant(proposal)
        if grant and not grant.get("carried_out") and not grant.get("failed"):
            found.append(
                Unsettled(
                    item["id"],
                    proposal["spec"],
                    approvals.grant_time(grant),
                    str(grant.get("transcript") or ""),
                )
            )
    return sorted(found, key=lambda u: (u.used_at, u.item_id))


def evidence_paths(candidate: Unsettled, given: list[str]) -> list[Path]:
    """Where to look for the call: --transcript paths, else the transcript recorded at use, else
    the orchestrator's transcripts written since shortly before the use."""
    if given:
        return [Path(path) for path in given]
    if candidate.transcript:
        return [Path(candidate.transcript)]
    if not STORE.orchestrator_dir:
        return []
    since = (parse_time(candidate.used_at) - EVIDENCE_WINDOW).timestamp()
    return [t.path for t in claude_state.transcripts_since(STORE.orchestrator_dir, since)]


def call_evidence(candidate: Unsettled, given: list[str]) -> claude_state.CallResult | None:
    """The call the approval let through, as the transcript shows it with its result: the exact
    proposed call nearest the use, within EVIDENCE_WINDOW; None when no such call has a result."""
    used = parse_time(candidate.used_at)
    found = [
        call
        for path in evidence_paths(candidate, given)
        if path.is_file()
        for call in claude_state.call_results(
            path,
            used - EVIDENCE_WINDOW,
            used + EVIDENCE_WINDOW,
            lambda name, tool_input: approvals.call_matches(candidate.spec, name, tool_input),
        )
        if call.failed is not None
    ]
    return min(found, key=lambda call: abs((call.at - used).total_seconds()), default=None)


def settle_from_transcript(ledger: Ledger, candidate: Unsettled, call: claude_state.CallResult) -> str:
    """Settle the proposal by the transcript's result, if it is still the same unsettled one."""
    item = ledger["items"].get(candidate.item_id)
    still = item and is_open(item) and any(u == candidate for u in unsettled({candidate.item_id: item}))
    if not item or not still:
        return f"{candidate.item_id}: changed since; left alone"
    outcome = approvals.Outcome(not call.failed, approvals.short_reason(call.error) if call.failed else "")
    context = approvals.CallContext(tool_use_id=call.tool_use_id)
    return settle_call(item, approvals.Call(call.name, call.tool_input), outcome, context)


def evidence_line(candidate: Unsettled, call: claude_state.CallResult | None, dry_run: bool) -> str:
    if call is None:
        return (
            f"{candidate.item_id}: approval used at {candidate.used_at}, no result found in a "
            f"transcript; resolve it by hand: bosun ledger resolve '{candidate.item_id}' "
            "done|withdrawn --note '<why>'"
        )
    how = "failed" if call.failed else "succeeded"
    would = "would settle" if dry_run else "settling"
    return f"{candidate.item_id}: the approved call ({call.name}) {how} at {call.at.isoformat()}; {would} it"


def cmd_resolve_carried_out(args: argparse.Namespace) -> str:
    """Settle the proposals whose approval was used before the PostToolUse hook existed (or while
    it did not run), by the call's result in the transcript; see the usage above."""
    with locked_ledger(write=False) as ledger:
        candidates = unsettled(ledger["items"])
    if not candidates:
        return "no pending proposal has a used approval waiting for its result"
    found = [(candidate, call_evidence(candidate, args.transcript or [])) for candidate in candidates]
    lines = [evidence_line(candidate, call, args.dry_run) for candidate, call in found]
    settled = [(candidate, call) for candidate, call in found if call is not None]
    if not args.dry_run and settled:
        lines += settle_all(settled)
    verb = "would settle" if args.dry_run else "settled"
    return "\n".join(
        [*lines, f"({len(settled)} {verb}, {len(found) - len(settled)} left for you to resolve)"]
    )


def settle_all(settled: list[tuple[Unsettled, claude_state.CallResult]]) -> list[str]:
    with locked_ledger(write=True) as ledger:
        return [settle_from_transcript(ledger, candidate, call) for candidate, call in settled]


# ---- outreach ---------------------------------------------------------------------------------

# The command that moves an outreach item into a state that needs fields.
OUTREACH_COMMANDS = {
    "sent": "sent '<out-id>' --ref '<permalink or message id of what was sent>' [--at '<when, if earlier>']",
    "replied": (
        "replied '<out-id>' --evidence '<reference to the reply>' --summary '<the answer>' "
        "[--at '<when, if earlier>']"
    ),
}


LONGER_IN_DETAILS = "longer context goes in --details"
LONGER_IN_A_NOTE = "longer context goes in a note afterwards: bosun ledger note <id> '<text>'"


def check_line(option: str, value: str, longer: str = "") -> None:
    """<value> as one line, or LedgerError that says where longer text goes when the command has a place
    for it (<longer>: --details for reach-out, a note on the new item for spawn)."""
    if not value.strip() or "\n" in value or len(value) > MAX_LINE_LENGTH:
        where = f"; {longer}" if longer else ""
        raise LedgerError(
            f"{option} must be one non-empty line of at most {MAX_LINE_LENGTH} characters{where}"
        )


def read_details(details: str | None) -> str:
    """--details as given, or from stdin for "-"."""
    text = (sys.stdin.read() if details == "-" else details or "").strip()
    if len(text) > MAX_DETAILS_LENGTH:
        raise LedgerError(f"--details is limited to {MAX_DETAILS_LENGTH} characters; link a document instead")
    return text


def check_expect_by(value: str | None) -> None:
    if value:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise LedgerError(f"--expect-by takes a date like 2026-10-20, not {value!r}") from exc


def get_outreach(ledger: Ledger, outreach_id: str) -> Item:
    prefixed = f"{id_prefix(OUTREACH_KIND)}{outreach_id}"
    if outreach_id not in ledger["items"] and prefixed in ledger["items"]:
        raise LedgerError(f"no item {outreach_id!r}; outreach ids start with out: ({prefixed!r})")
    item = get_item(ledger, outreach_id)
    if not is_outreach(item):
        raise LedgerError(f"{outreach_id} is a {item['kind']}, not an outreach item")
    return item


def outreach_upsert_fields(fields: dict[str, str], args: argparse.Namespace) -> dict[str, Any]:
    """Changes to outreach, e.g. to keep it in line with the message actually sent: a known channel
    or purpose, one-line recipient and subject, options as one line ("a | b"; empty: none), and the
    subject and title kept the same (either one sets both)."""
    for name, known in (("channel", tuple(CHANNELS)), ("purpose", PURPOSES)):
        if name in fields and fields[name] not in known:
            raise LedgerError(f"unknown outreach {name} {fields[name]!r}; one of: {', '.join(known)}")
    changed: dict[str, Any] = dict(fields)
    if args.title and "subject" not in changed:
        changed["subject"] = args.title
    if "subject" in changed:
        args.title = changed["subject"]
    for name in ("to", "subject"):
        if name in changed:
            check_line(f"--field {name}", changed[name])
    if "options" in changed:
        changed["options"] = parse_options(fields["options"])
    return changed


def parse_options(value: str) -> list[str]:
    """--field options='a | b' as the list of options; empty: none."""
    options = [option.strip() for option in value.split(OPTIONS_SEPARATOR) if option.strip()]
    for option in options:
        check_line("--field options", option)
    return options


def is_one_way(item: Item) -> bool:
    return bool(item["fields"].get("purpose") == ONE_WAY_PURPOSE)


def one_way_hint(item: Item) -> str:
    """After a retag to fyi: a one-way message already sent waits on nobody, so it can be closed."""
    if not is_one_way(item) or item["state"] != "sent":
        return ""
    return (
        f"\nnext: {item['id']} is one-way ({ONE_WAY_PURPOSE}) and already sent; close it: bosun "
        f"ledger transition '{item['id']}' applied --note 'one-way message sent'"
    )


def check_one_way(item: Item, target: str) -> None:
    """sent -> applied skips the reply, so only a one-way message (purpose fyi) may take it."""
    if item["state"] == "sent" and target == "applied" and not is_one_way(item):
        raise LedgerError(
            f"{item['id']}: sent -> applied is only for one-way messages (purpose {ONE_WAY_PURPOSE}); "
            f"record the reply first: bosun ledger {OUTREACH_COMMANDS['replied']}, or retag a "
            f"message that needs no reply: bosun ledger upsert '{item['id']}' --field "
            f"purpose={ONE_WAY_PURPOSE}"
        )


def check_outreach_parent(parent: Item, purpose: str) -> None:
    """Outreach belongs to open work items. A one-way note (fyi) may also follow a fact, such as
    "merged and deployed" on a merged PR: it waits on nothing, so it never holds the parent."""
    if is_outreach(parent):
        owner = parent["fields"].get("parent")
        raise LedgerError(
            f"{parent['id']} is itself outreach; reach out for the work item it belongs to"
            + (f" ({owner})" if owner else ", or without a parent")
        )
    after_fact = purpose == ONE_WAY_PURPOSE and parent["state"] in KINDS[parent["kind"]].get("facts", ())
    if not is_open(parent) and not after_fact:
        raise LedgerError(f"{parent['id']} is {parent['state']}; outreach belongs to open work items")


def utc_today() -> str:
    return datetime.now(UTC).date().isoformat()


def mint_id(items: Mapping[str, Item], prefix: str) -> str:
    """<prefix> and a suffix minted by the write in progress (only inside locked_ledger(write=True)).
    The suffix hashes this Mac's replica and the journal position, so no other Mac makes it and a
    pruned id never comes back; one that names an item already (a hash collision) is minted again."""
    transaction = current_transaction()
    minted = f"{prefix}{transaction.mint()}"
    while minted in items:
        minted = f"{prefix}{transaction.mint()}"
    return minted


def next_outreach_id(items: Mapping[str, Item], scope: str) -> str:
    """out:<scope>/<id>: <scope> is the parent's id, or the UTC day for outreach without a parent."""
    return mint_id(items, f"{id_prefix(OUTREACH_KIND)}{scope}/")


def new_outreach(outreach_id: str, args: argparse.Namespace, details: str) -> Item:
    fields: dict[str, Any] = {
        "channel": args.channel,
        "purpose": args.purpose,
        "to": args.to,
        "subject": args.subject,
        "messages": [],
    }
    optional = {
        "parent": args.parent,
        "options": args.option,
        "details": details,
        "expect_by": args.expect_by,
    }
    fields.update({name: value for name, value in optional.items() if value})
    item: Item = {
        "id": outreach_id,
        "kind": OUTREACH_KIND,
        "state": KINDS[OUTREACH_KIND]["initial"],
        "title": args.subject,
        "url": "",
        "fields": fields,
        "proposal": None,
        "created_at": now(),
        "history": [],
    }
    record(item, "created", f"{args.purpose} by {args.channel} to {args.to}: {args.subject}", state="draft")
    return item


def same_outreach(item: Item, args: argparse.Namespace) -> bool:
    fields = item["fields"]
    return (
        is_outreach(item)
        and is_open(item)
        and (
            fields.get("parent"),
            fields["channel"],
            fields["to"],
            fields["subject"],
        )
        == (args.parent, args.channel, args.to, args.subject)
    )


def check_reach_out(args: argparse.Namespace) -> str:
    """Validate the one-line values and the date; returns the details."""
    check_line("--to", args.to, LONGER_IN_DETAILS)
    check_line("--subject", args.subject, LONGER_IN_DETAILS)
    for option in args.option or []:
        check_line("--option", option, LONGER_IN_DETAILS)
    check_expect_by(args.expect_by)
    return read_details(args.details)


def cmd_reach_out(args: argparse.Namespace) -> str:
    """Record an outreach in draft, for a parent item or on its own; prints its id first."""
    details = check_reach_out(args)
    with locked_ledger(write=True) as ledger:
        if args.parent:
            parent = get_item(ledger, args.parent)
            check_outreach_parent(parent, args.purpose)
        existing = next((item for item in ledger["items"].values() if same_outreach(item, args)), None)
        if existing:
            return (
                f"{existing['id']}\nunchanged: {existing['id']} already exists ({outreach_status(existing)})"
            )
        overlapping = overlapping_outreach(ledger, args)
        outreach_id = next_outreach_id(ledger["items"], args.parent or utc_today())
        ledger["items"][outreach_id] = new_outreach(outreach_id, args, details)
        if args.parent:
            record(parent, "outreach", f"{outreach_id}: {args.channel} to {args.to}: {args.subject}")
    emit(
        "reach-out",
        outreach_id,
        summary=f"{args.purpose} by {args.channel} to {args.to}: {args.subject}",
        detail=details,
    )
    if args.purpose == ONE_WAY_PURPOSE:
        then = "; it needs no reply: once sent, it is done"
    else:
        then = f"; hold the work on {args.parent} that depends on the reply" if args.parent else ""
    return (
        f"{outreach_id}\ncreated: {outreach_id} [outreach] state=draft ({args.purpose} by {args.channel} "
        f"to {args.to}). Next, the orchestrator proposes the exact message: bosun ledger propose "
        f"'{outreach_id}' '<channel, where, the exact text>'{then}."
    ) + overlap_warning(outreach_id, args.parent, overlapping)


def same_person(one: str, other: str) -> bool:
    """Whether two recipients name the same person, loosely: "Dana" and "Dana (product)", "Marco"
    and "Marco Rossi" (one's words start the other's, ignoring case and parentheses)."""
    shorter, longer = sorted(
        (re.sub(r"\([^)]*\)", " ", name).lower().split() for name in (one, other)), key=len
    )
    return bool(shorter) and longer[: len(shorter)] == shorter


def overlapping_outreach(ledger: Ledger, args: argparse.Namespace) -> list[Item]:
    """Open outreach of the same parent to the same person as a new draft, oldest first. One-way
    messages (fyi) on either side do not count: they wait on nothing, so they neither compete for
    a reply nor add a wait clock."""
    if not args.parent or args.purpose == ONE_WAY_PURPOSE:
        return []
    return [
        o
        for o in open_outreach(ledger, args.parent)
        if not is_one_way(o) and same_person(o["fields"]["to"], args.to)
    ]


def overlap_warning(outreach_id: str, parent: str | None, overlapping: list[Item]) -> str:
    """A new draft next to open outreach of the same parent to the same person: one conversation,
    usually. A warning, not a refusal: it may be a separate question."""
    if not overlapping:
        return ""
    names = "; ".join(
        f"{o['id']} ({o['fields']['purpose']}, {o['state']}: {o['fields']['subject']})" for o in overlapping
    )
    return (
        f"\nwarning: {parent} already has open outreach to the same person: {names}. If this adds to "
        "that conversation, keep one item: the orchestrator says it there as a follow-up recorded on "
        "the existing item (bosun ledger sent '<existing id>' --ref '<message ref>') and folds this "
        f"draft into it (bosun ledger fold '{outreach_id}' --into '<existing id>'). If it asks exactly "
        f"what that one asks, drop it as a duplicate (bosun ledger transition '{outreach_id}' dropped "
        "--note 'duplicate of <existing id>'). Keep both only for a genuinely separate question."
    )


def cmd_sent(args: argparse.Namespace) -> str:
    """One message went out for one or more outreach items (a combined message, e.g. one nudge
    for several questions, counts on each): see record_message. All or none are recorded."""
    check_line("--ref", args.ref)
    at, provenance = event_time(args.at, args.ref)
    ids = list(dict.fromkeys(args.ids))
    note = args.note or (f"one message for {', '.join(ids)}" if len(ids) > 1 else "")
    with locked_ledger(write=True) as ledger:
        items = [get_outreach(ledger, outreach_id) for outreach_id in ids]
        return "\n".join(record_message(item, args, note, (at, provenance)) for item in items)


def record_message(item: Item, args: argparse.Namespace, note: str, when: tuple[str, dict[str, str]]) -> str:
    """A message for the outreach went out: the first one (draft or proposed -> sent) or, once
    sent, a follow-up (a nudge). Resolves the pending proposal for it. A ref already recorded is
    unchanged, unless --at corrects its time. A one-way message (fyi) is then done (applied)."""
    at, provenance = when
    messages = item["fields"].setdefault("messages", [])
    recorded = next((message for message in messages if message["ref"] == args.ref), None)
    if recorded:
        return correct_message_time(item, recorded, provenance if args.at else {})
    if item["state"] not in ("draft", "proposed", "sent"):
        raise LedgerError(
            f"{item['id']} is {item['state']}; only outreach waiting to be sent or answered takes messages"
        )
    if item.get("proposal"):
        proposal, item["proposal"] = item["proposal"], None
        record(item, "proposal-done", note, action=proposal["action"])
    message = {"ref": args.ref, "channel": args.channel or item["fields"]["channel"], "at": at}
    if item["state"] == "sent":
        messages.append(message)
        record(item, "follow-up", note, ref=args.ref, **provenance)
        outcome = f"ok: follow-up {len(messages) - 1} recorded on {item['id']}"
    else:
        outcome = transition_item(
            item, "sent", note or "message sent", None, {"messages": [*messages, message]}, **provenance
        )
    return outcome + finish_one_way(item) + time_hint(provenance)


def finish_one_way(item: Item) -> str:
    """A one-way message (fyi) that went out waits on nobody: sent -> applied."""
    if not is_one_way(item) or item["state"] != "sent":
        return ""
    transition_item(item, "applied", "one-way message sent: no reply expected", None, {})
    return f" -> applied ({ONE_WAY_PURPOSE}: one-way, no reply expected)"


def correct_message_time(item: Item, message: dict[str, Any], given: dict[str, str]) -> str:
    """A message recorded before: --at (<given>) corrects its time, e.g. one recorded late."""
    if not given or given["happened_at"] == message["at"]:
        return f"unchanged: {item['id']} already recorded {message['ref']} (at {message['at']})"
    previous, message["at"] = message["at"], given["happened_at"]
    record(item, "message-time-corrected", f"was {previous}", ref=message["ref"], **given)
    return f"ok: {item['id']}: {message['ref']} now at {message['at']} (was {previous})"


def cmd_replied(args: argparse.Namespace) -> str:
    """Record the reply (with a reference to it as evidence) and say where it goes next."""
    check_line("--summary", args.summary)
    check_line("--evidence", args.evidence)
    at, provenance = event_time(args.at, args.evidence)
    with locked_ledger(write=True) as ledger:
        item = get_outreach(ledger, args.id)
        fields = {"answer": args.summary, "reply_ref": args.evidence, "replied_at": at}
        if item["state"] == "replied":
            item["fields"].update(fields)
            record(item, "reply-updated", args.summary, evidence=args.evidence, **provenance)
            outcome = f"ok: reply on {args.id} updated"
        else:
            if item.get("proposal"):
                item["proposal"] = None
                record(item, "proposal-withdrawn", "replied before the message was sent")
            outcome = transition_item(item, "replied", args.summary, args.evidence, fields, **provenance)
        return f"{outcome}{time_hint(provenance)}\n{handover_hint(ledger, item)}"


def handover_hint(ledger: Ledger, item: Item) -> str:
    """Where the reply goes next: the window holding the parent, or me."""
    applied = f"bosun ledger transition '{item['id']}' applied --note '<what follows from it>'"
    mine = f"tell me the reply (if I gave it to you, I know it already), then: {applied}"
    parent_id = item["fields"].get("parent")
    if not parent_id:
        return f"next: {item['id']} belongs to no work item; {mine}"
    parent = ledger["items"].get(parent_id) or {}
    window = (parent.get("delegation") or {}).get("window") if parent and is_open(parent) else None
    if window:
        return (
            f"next: window {window} holds {parent_id}; hand the reply over with bosun delegate "
            f"--update '{item['id']}' (if you are that window, apply it yourself, then: {applied})"
        )
    return f"next: {parent_id} is not with a repo session; {mine}"


def message_lines(item: Item) -> list[str]:
    """The messages sent (the first, then nudges) and, while waiting, for how long."""
    messages = item["fields"].get("messages") or []
    lines = [
        f"  {'sent:    ' if number == 0 else f'nudge {number}:'} {message['ref']} "
        f"({message['channel']}, {message['at']})"
        for number, message in enumerate(messages)
    ]
    if messages and item["state"] == "sent":
        waited = business_days_since(last_message_at(messages))
        lines.append(f"  waiting:  {waited} business day(s) since the last message")
    return lines


def outreach_lines(item: Item, items: dict[str, Item]) -> list[str]:
    fields = item["fields"]
    parent_id = fields.get("parent")
    parent = items.get(parent_id or "")
    where = (
        f"for {parent_id}{delegation_marker(parent) if parent else ' (missing)'}"
        if parent_id
        else "no parent item"
    )
    lines = [
        f"{item['id']}  [{item['state']}] {fields['purpose']}: {outreach_status(item)}; {where}",
        f"  subject:  {fields['subject']}",
    ]
    if fields.get("options"):
        lines.append("  options:  " + " | ".join(fields["options"]))
    lines += message_lines(item)
    if fields.get("answer"):
        lines.append(f"  reply:    {fields['answer']} ({fields['reply_ref']})")
    if item.get("proposal"):
        lines.append(f"  PENDING:  {item['proposal']['action']}")
        lines += [
            f"  recap:    {line.strip()}" for line in str(item["proposal"].get("recap") or "").splitlines()
        ]
    return lines


def in_flight(items: dict[str, Item], window: str) -> list[Item]:
    """The open items handed to <window> whose work is not done: awaiting a report since the latest
    hand-over, or what the window is working on now."""
    held = activity.held(items.values(), window, is_open)
    return [item for item in held if awaiting_report(item) or is_working(item, items)]


def cmd_in_flight(args: argparse.Namespace) -> str:
    """The ids of the items <window> holds with work in flight, one per line (nothing if none)."""
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
    return "\n".join(item["id"] for item in in_flight(items, args.window))


def window_rows(items: dict[str, Item], window: str) -> list[str]:
    """One list row per open item handed to <window>, the ones in flight first, oldest first."""
    view = View.of(items)
    flying = {item["id"] for item in in_flight(items, window)}
    held = sorted(
        by_creation(activity.held(items.values(), window, is_open)), key=lambda item: item["id"] not in flying
    )
    return [shorten(item_row(item, view)) for item in held]


def pending_approval_rows(items: dict[str, Item]) -> list[str]:
    """One row per proposal waiting for my approval, oldest item first: the item and the action."""
    pending = by_creation(item for item in items.values() if approvals.needs_you_now(item, items=items))
    return [shorten(f"{item['id']}: {item['proposal']['action']}") for item in pending]


def held_counts(items: dict[str, Item]) -> list[str]:
    """'<window> <n>' for each window that holds open items, busiest first."""
    counts: dict[str, int] = {}
    for item in items.values():
        window = (item.get("delegation") or {}).get("window")
        if window and is_open(item):
            counts[window] = counts.get(window, 0) + 1
    return [f"{window} {count}" for window, count in sorted(counts.items(), key=lambda pair: -pair[1])]


def shorten(line: str, limit: int = COMPACT_ROW_CHARS) -> str:
    return line if len(line) <= limit else line[: limit - 3] + "..."


def cmd_compact_context(args: argparse.Namespace) -> str:
    """The block a session gets back after a compaction (lib/compact_context.py)."""
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
    if args.orchestrator:
        block = compact_context.orchestrator_block(pending_approval_rows(items), held_counts(items))
    else:
        block = compact_context.window_block(args.window, window_rows(items, args.window))
    return block.render(args.max_chars)


def cmd_outreach(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
    chosen = by_creation(
        item
        for item in items.values()
        if is_outreach(item)
        and (not args.open or is_open(item))
        and (not args.parent or item["fields"].get("parent") == args.parent)
    )
    return "\n".join(line for item in chosen for line in outreach_lines(item, items)) or "(no outreach)"


def decision_parent(ledger: Ledger, parent_id: str | None) -> None:
    """A decision belongs to an open work item (or to none): never to outreach or another decision."""
    if not parent_id:
        return
    parent = get_item(ledger, parent_id)
    if is_outreach(parent) or decisions.is_decision(parent):
        raise LedgerError(
            f"{parent_id} is a {parent['kind']}; put the decision on the work item it belongs to"
        )
    if not is_open(parent):
        raise LedgerError(f"{parent_id} is {parent['state']}; a decision belongs to open work")


def from_repo_window() -> bool:
    """Whether this command runs in a repo window: a bosun window (BOSUN_CALLER_WINDOW) other than the
    orchestrator's; never from a terminal."""
    return bool(STORE.caller_window) and STORE.caller_window != STORE.orchestrator


def decide_problem(options: list[str], recommended: str | None) -> str | None:
    """Why these options cannot be put to me, or None: the phone's limits, a recommendation that is no option,
    and from a repo window an option labelled "as built" (decisions.departure_problem)."""
    if why := decisions.option_problem(options) or decisions.recommended_problem(options, recommended):
        return why
    return decisions.departure_problem(options, recommended) if from_repo_window() else None


def repeat_problem(items: Mapping[str, Item], parent_id: str) -> str | None:
    """Why a new decision on <parent_id> is likely a second one on the same question, or None: another
    window has one open there, or the orchestrator asks while the window holding the item is busy (its turn
    runs), which records its own. --another skips this."""
    if others := decisions.open_from_others(items.values(), parent_id, STORE.caller_window):
        return decisions.duplicate_text(parent_id, others)
    if not STORE.orchestrator or STORE.caller_window != STORE.orchestrator:
        return None
    window, _ = held_where(items[parent_id], items)
    if window in ("", STORE.orchestrator):  # its own turn runs while it asks: there is no report to wait for
        return None
    return decisions.busy_text(parent_id, window) if STATUS_OF(window) == "busy" else None


def cmd_decide(args: argparse.Namespace) -> str:
    """Put a choice to me with its options, or a question for my words (no --option); prints its id first.
    Refuses a likely duplicate (repeat_problem) without --another."""
    check_line("--subject", args.subject, LONGER_IN_DETAILS)
    if why := decide_problem(args.option or [], args.recommend):
        raise LedgerError(why)
    details = read_details(args.details)
    with locked_ledger(write=True) as ledger:
        decision_parent(ledger, args.parent)
        existing = decisions.same_open(ledger["items"].values(), args.parent, args.subject)
        if existing:
            return f"{existing['id']}\nunchanged: {existing['id']} is already open, put to me"
        if args.parent and not args.another and (why := repeat_problem(ledger["items"], args.parent)):
            raise LedgerError(why)
        decision_id = mint_id(ledger["items"], f"{decisions.PREFIX}{args.parent or utc_today()}/")
        asked = decisions.Question(args.subject, args.option or [], details, args.recommend)
        item = decisions.new_item(decision_id, asked, args.parent, now(), STORE.caller_window)
        fields = item["fields"]
        record(
            item,
            "created",
            f"{args.subject} ({decisions.options_text(fields['options'], fields.get('recommended'))})",
            state=decisions.OPEN,
        )
        ledger["items"][decision_id] = item
        if args.parent:
            record(ledger["items"][args.parent], "decision", f"{decision_id}: {args.subject}")
    emit_decision(decision_id, asked, args.parent)
    return f"{decision_id}\n{decisions.asked(decision_id)}"


def emit_decision(decision_id: str, asked: decisions.Question, parent: str | None) -> None:
    """The decision's event: the orchestrator learns of it as soon as the phone does, with or without a
    report, so both list it among what waits on me."""
    on = f" (on {parent})" if parent else ""
    options = f"options: {decisions.options_text(asked.options, asked.recommended)}"
    detail = options + (f"; details: {asked.details}" if asked.details else "")
    emit("decision", decision_id, summary=f"{asked.subject}{on}", detail=detail)


def get_decision(ledger: Ledger, decision_id: str) -> Item:
    item = get_item(ledger, decision_id)
    if not decisions.is_decision(item):
        raise LedgerError(f"{decision_id} is a {item['kind']}, not a decision")
    return item


def cmd_decided(args: argparse.Namespace) -> str:
    """Record my answer to a decision (in chat) and say where it goes next."""
    check_line("--choice", args.choice)
    check_line("--evidence", args.evidence)
    if why := decisions.evidence_problem(args.evidence):
        raise LedgerError(why)
    with locked_ledger(write=True) as ledger:
        item = get_decision(ledger, args.id)
        # The option itself when the answer names one, so whatever carries it out matches it.
        choice = decisions.as_option(args.choice, item["fields"].get("options") or [])
        fields = {"answer": choice, "reply_ref": args.evidence, "replied_at": now()}
        if item["state"] == decisions.DECIDED:
            item["fields"].update(fields)
            record(item, "answer-updated", choice, evidence=args.evidence)
            outcome = f"ok: answer on {args.id} updated"
        else:
            outcome = transition_item(item, decisions.DECIDED, choice, args.evidence, fields)
        return f"{outcome}\n{handover_hint(ledger, item)}"


def cmd_decisions(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
    chosen = by_creation(
        item
        for item in items.values()
        if decisions.is_decision(item)
        and (args.all or is_open(item))
        and (not args.parent or item["fields"].get("parent") == args.parent)
    )
    return "\n".join(decisions.line(item) for item in chosen) or "(no decisions)"


def slack_message(permalink: str) -> tuple[str, str, float] | None:
    """(channel, thread ts, message ts) of a Slack permalink; a top-level message is its own thread."""
    found = SLACK_PERMALINK.search(permalink)
    if not found:
        return None
    digits = found["ts"]
    ts = f"{digits[:-SLACK_TS_DECIMALS]}.{digits[-SLACK_TS_DECIMALS:]}"
    thread = SLACK_THREAD_TS.search(permalink)
    return found["channel"], thread["ts"] if thread else ts, float(ts)


def same_conversation(message: tuple[str, str, float], sent: tuple[str, str, float]) -> bool:
    """In the thread we wrote in or, in a DM, any later message."""
    if message[0] != sent[0]:
        return False
    return message[1] == sent[1] or (message[0].startswith(DM_CHANNEL_PREFIX) and message[2] > sent[2])


def in_conversation(message: tuple[str, str, float], sent: dict[str, Any]) -> bool:
    """Whether a Slack message is in the conversation of a message we sent (on Slack)."""
    ours = slack_message(sent["ref"]) if sent["channel"] == "slack" else None
    return bool(ours and same_conversation(message, ours))


def outreach_for_message(ledger: Ledger, permalink: str) -> list[tuple[Item, str]]:
    """Every open Slack outreach whose thread (or DM) a Slack message is in, with the time of its
    latest message there; the latest first (on a tie, the oldest item first)."""
    message = slack_message(permalink)
    if message is None:
        return []
    found = []
    for item in (i for i in ledger["items"].values() if is_outreach(i) and is_open(i)):
        times = [
            str(sent["at"]) for sent in item["fields"].get("messages", []) if in_conversation(message, sent)
        ]
        if times:
            found.append((item, max(times, key=parse_time)))
    return sorted(found, key=lambda match: (-parse_time(match[1]).timestamp(), *creation_key(match[0])))


def thread_hint(matches: list[tuple[Item, str]]) -> str:
    """What `seen` says about a new message in the conversation of open outreach: the one item, or
    all of them when several share it (I pick the one it answers)."""
    if len(matches) == 1:
        oid, fields = matches[0][0]["id"], matches[0][0]["fields"]
        return (
            f"not processed yet; it is in the conversation of {oid} ({fields['purpose']} to "
            f"{fields['to']}: {fields['subject']})\n"
            f"If it answers: bosun ledger replied '{oid}' --evidence '<this permalink>' --summary "
            f"'<the answer>'. Either way record it: bosun ledger record-source '<this permalink>' "
            f"--class outreach --item '{oid}'"
        )
    head = (
        f"not processed yet; it is in a conversation shared by {len(matches)} open outreach items "
        "(latest message first). Read it and pick the one it answers; ask me when unclear:"
    )
    rows = [
        f"  {item['id']} [{item['state']}] {item['fields']['purpose']} to {item['fields']['to']}: "
        f"{item['fields']['subject']} (last message {at})"
        for item, at in matches
    ]
    tail = (
        "If it answers one: bosun ledger replied '<that out-id>' --evidence '<this permalink>' "
        "--summary '<the answer>' (one call per item it answers, each with its own summary). Either "
        "way record it: bosun ledger record-source '<this permalink>' --class outreach --item "
        "'<the out-id it answers, else the first>'"
    )
    return "\n".join([head, *rows, tail])


def scan_start(name: str, runs: dict[str, str], moment: datetime) -> tuple[datetime, str]:
    """Where the Slack scan of a <name> run at <moment> starts, and why. The last completed scan
    ended at the later of the previous check-in and morning runs; a check-in starts there (minus
    some overlap; `ledger seen` makes overlap harmless), a morning at the earlier of that and the
    lookback, so a failed morning or a day away loses nothing. Never earlier than the maximum
    lookback, so a long absence does not scan weeks."""
    window = STORE.scan
    lookback = moment - timedelta(hours=window.lookback_hours)
    earlier = [parse_time(runs[run]) for run in SCAN_RUNS if runs.get(run)]
    if not earlier:
        start, why = lookback, f"no earlier run: the last {window.lookback_hours:g}h"
    else:
        last = max(earlier) - CHECKIN_OVERLAP
        start, why = last, "the last scan, with some overlap"
        if name != "check-in" and lookback < last:
            start, why = lookback, f"the last {window.lookback_hours:g}h (the last scan was more recent)"
    cap = moment - timedelta(hours=window.max_lookback_hours)
    if start < cap:
        start, why = cap, f"capped at {window.max_lookback_hours:g}h (the last scan was longer ago)"
    return start, why


def cmd_mark_run(args: argparse.Namespace) -> str:
    """Record a chores run, and print where its Slack scan starts (scan_start)."""
    with locked_ledger(write=True) as ledger:
        runs = dict(ledger["runs"])
        ledger["runs"][args.name] = now()
    this_run = ledger["runs"][args.name]
    start, why = scan_start(args.name, runs, parse_time(this_run))
    return (
        f"previous {args.name} run: {runs.get(args.name) or 'never'}; this run: {this_run}\n"
        f"scan from: {start.isoformat(timespec='seconds')} ({why})"
    )


def processed_source(ledger: Ledger, key: str) -> dict[str, Any] | None:
    """The record of a processed source: by its key or, for a Slack permalink, by any recorded
    permalink of the same message (channel and ts; the query part, e.g. thread_ts, may differ)."""
    found: dict[str, Any] | None = ledger["sources"].get(key)
    message = slack_message(key) if found is None else None
    if message is None:
        return found
    for other, source in ledger["sources"].items():
        theirs = slack_message(other)
        if theirs and theirs[0] == message[0] and theirs[2] == message[2]:
            return dict(source)
    return None


def cmd_seen(args: argparse.Namespace) -> tuple[str, int]:
    with locked_ledger(write=False) as ledger:
        source = processed_source(ledger, args.key)
        waiting = [] if source else outreach_for_message(ledger, args.key)
    if source is None:
        return (thread_hint(waiting) if waiting else ""), 1
    return json.dumps(source), 0


def cmd_record_source(args: argparse.Namespace) -> str:
    with locked_ledger(write=True) as ledger:
        if args.item:
            item = ledger["items"].get(args.item)
            if item is None:
                raise LedgerError(f"no item {args.item!r}; upsert it first")
            if args.cls != KINDS[item["kind"]]["source_class"]:
                raise LedgerError(
                    f"{args.item} is a {item['kind']}; its messages are class "
                    f"{KINDS[item['kind']]['source_class']}, not {args.cls}"
                )
        elif args.cls != FYI_CLASS:
            raise LedgerError(f"class {args.cls} needs --item; only {FYI_CLASS} sources stand alone")
        previous = ledger["sources"].get(args.key)
        ledger["sources"][args.key] = {
            "classification": args.cls,
            "item": args.item or None,
            "seen_at": previous["seen_at"] if previous else now(),
        }
        if args.item:
            record(ledger["items"][args.item], "source", args.key, classification=args.cls)
    return f"{'updated' if previous else 'recorded'}: {args.key} -> {args.item or '-'} ({args.cls})"


def linked_to_open(items: dict[str, Item]) -> set[str]:
    """Items linked to or from an open item: kept by prune, so live lineage stays whole (belonging
    to an open workstream keeps nothing: workstreams themselves are never pruned)."""
    index = Index.of(items)
    return {
        end
        for item_id, item in items.items()
        if is_open(item)
        for link in [*index.out(item_id), *index.into(item_id)]
        if link.rel != lineage.PART_OF
        for end in (link.source, link.target)
    }


def linked_from(item_id: str, item: Item) -> list[str]:
    """The items <item> names in its own record: its stored links' targets, and an outreach's
    parent (the computed link its parent field stands for)."""
    return [link.source if link.computed else link.target for link in lineage.item_links(item_id, item)]


def kept_by_prune(items: dict[str, Item], cutoff: datetime) -> set[str]:
    """What prune keeps: what is not finished before <cutoff>, what is linked to or from an open
    item, and, to a fixpoint, whatever a kept item names, so that no kept item is left holding a
    link to a pruned one."""
    kept = {item_id for item_id, item in items.items() if not prunable(item, cutoff)}
    kept |= linked_to_open(items) & items.keys()
    todo = list(kept)
    while todo:
        item_id = todo.pop()
        named = {other for other in linked_from(item_id, items[item_id]) if other in items}
        todo += named - kept
        kept |= named
    return kept


def prune_said(ledger: Ledger, cutoff: datetime) -> None:
    if "said" in ledger:
        ledger["said"] = [entry for entry in ledger["said"] if parse_time(entry["at"]) >= cutoff]


def prunable(item: Item, cutoff: datetime) -> bool:
    """Finished before <cutoff>; never a workstream (few, and the key of every summary)."""
    finished = not is_open(item) and parse_time(item["updated_at"]) < cutoff
    return finished and item["kind"] != WORKSTREAM_KIND


def cmd_prune(args: argparse.Namespace) -> str:
    """Drop what finished before the cutoff unless prune keeps it (kept_by_prune), the sources as
    old whose item is gone, and the said entries as old."""
    cutoff = datetime.now(UTC) - timedelta(days=args.days)
    with locked_ledger(write=True) as ledger:
        kept = kept_by_prune(ledger["items"], cutoff)
        stale_items = [item_id for item_id in ledger["items"] if item_id not in kept]
        for item_id in stale_items:
            del ledger["items"][item_id]
        stale_sources = [
            key
            for key, source in ledger["sources"].items()
            if parse_time(source["seen_at"]) < cutoff and source.get("item") not in ledger["items"]
        ]
        for key in stale_sources:
            del ledger["sources"][key]
        prune_said(ledger, cutoff)
    return f"pruned {len(stale_items)} item(s) and {len(stale_sources)} source(s) older than {args.days} days"


def cmd_diff(args: argparse.Namespace) -> str:
    """Items added, or with a new state or proposal, compared with an earlier copy of the ledger."""
    try:
        before = json.loads(Path(args.before).read_text()).get("items", {})
    except (OSError, json.JSONDecodeError):
        before = {}
    with locked_ledger(write=False) as ledger:
        after = ledger["items"]
    lines = [
        line for item_id, item in sorted(after.items()) for line in diff_lines(item, before.get(item_id))
    ]
    lines.append(f"({len(lines)} change(s); full view: {STORE.view})")
    return "\n".join(lines)


def diff_lines(item: Item, old: Item | None) -> list[str]:
    """What changed in <item> since <old>: added (+), state or proposal (~), delegated or updated
    (>), reported (*)."""
    proposal = f"  [proposed: {item['proposal']['action']}]" if item.get("proposal") else ""
    lines = []
    if old is None:
        lines.append(f"+ {item['id']} [{item['kind']}: {item['state']}] {item.get('title', '')}{proposal}")
    elif old["state"] != item["state"] or old.get("proposal") != item.get("proposal"):
        lines.append(f"~ {item['id']} {old['state']} -> {item['state']}{proposal}")
    return lines + handover_diff_lines(item, old or {})


def handover_diff_lines(item: Item, old: Item) -> list[str]:
    """Delegation (>) and report (*) changes in <item> since <old>."""
    lines = []
    delegation = item.get("delegation")
    if delegation and delegation != old.get("delegation"):
        updates = f"{delegation['updates']} update(s)"
        lines.append(f"> {item['id']} delegated to {delegation['window']} ({updates})")
    report = item.get("report")
    if report and report != old.get("report"):
        lines.append(f"* {item['id']} reported: {report['summary']}")
    return lines


def delegation_marker(item: Item, items: dict[str, Item] | None = None) -> str:
    """For an open item handed to a repo session: ' @<window>', with ' (awaiting report)' while
    awaiting_report(), or ' (reported)' when its latest report or transition is a report; given
    all <items>, also ' (working)' while its window works on it (see lib/activity.py)."""
    delegation = item.get("delegation")
    if not delegation or not is_open(item):
        return ""
    words = [handover_word(item), "working" if items is not None and is_working(item, items) else ""]
    shown = ", ".join(word for word in words if word)
    return f" @{delegation['window']}" + (f" ({shown})" if shown else "")


def handover_word(item: Item) -> str:
    """'awaiting report', 'reported' (its latest report or transition is a report), or ''."""
    if awaiting_report(item):
        return "awaiting report"
    latest = next(
        (h["event"] for h in reversed(item["history"]) if h["event"] in ("report", "transition")), ""
    )
    return "reported" if latest == "report" else ""


def is_working(item: Item, items: dict[str, Item]) -> bool:
    window = (item.get("delegation") or {}).get("window", "")
    return activity.is_working(item, activity.held(items.values(), window, is_open), STATUS_OF)


@dataclass
class View:
    """What a listing needs besides the item: open outreach and open decisions by parent, and the links."""

    items: dict[str, Item]
    waiting: dict[str, list[Item]]
    index: Index
    decisions: dict[str, list[Item]]

    @classmethod
    def of(cls, items: dict[str, Item]) -> View:
        return cls(
            items, outreach_by_parent(items.values()), Index.of(items), decisions_by_parent(items.values())
        )


def waiting_marker(item: Item, view: View) -> str:
    """For outreach: where it stands. For an item with open outreach: ' | waiting on <out-id>
    (<channel> to <who>, <age>), ...'; with open items it is blocked_by: ' | blocked by <id>'."""
    if is_outreach(item):
        return f" ({outreach_status(item)})" if is_open(item) else ""
    waiting = view.waiting.get(item["id"], [])
    pending = view.decisions.get(item["id"], [])
    blockers = lineage.open_blockers(view.items, view.index, item["id"], is_open)
    marker = (
        " | waiting on " + ", ".join(f"{o['id']} ({outreach_status(o)})" for o in waiting) if waiting else ""
    )
    if pending:
        marker += " | waits on decision " + ", ".join(f"{d['id']} ({d['state']})" for d in pending)
    if blockers:
        marker += " | blocked by " + ", ".join(f"{b['id']} ({b['state']})" for b in blockers)
    return marker


def pending_marker(item: Item, items: dict[str, Item]) -> str:
    """' | PENDING: <action>' for a proposal awaiting my approval; one I approved, whose approved call
    failed, or that a pre-approval covers, says so: ' | PENDING (carried out, closing): <action>'. A learning
    change being made in a task spawned from it waits on that task, not on me: ' | in progress in <task>:
    <its first line>'."""
    proposal = item.get("proposal")
    if not proposal:
        return ""
    once = approvals.once_entry(item)
    if once:
        return f" | {approvals.once_label(once)}: {proposal['action'].splitlines()[0]}"
    making = approvals.making_label(item, items)
    if making:
        return f" | {making}: {proposal['action'].splitlines()[0]}"
    plain = approvals.needs_you_now(item) and not (approvals.used_grant(proposal) or {}).get("failed")
    label = "" if plain else f" ({approvals.label_now(item)})"
    needs = f" [{approvals.NEEDS_UNLOCKED_TEXT}]" if proposal.get(approvals.NEEDS_UNLOCKED_MAC) else ""
    return f" | PENDING{label}: {proposal['action']}{needs}{recap_marker(proposal)}"


def recap_marker(proposal: Item) -> str:
    """The proposal's recap, on lines of their own under its item's line in `ledger list`."""
    recap = str(proposal.get("recap") or "")
    return "".join(f"\n      {line.strip()}" for line in recap.splitlines() if line.strip())


def item_row(item: Item, view: View) -> str:
    pending = pending_marker(item, view.items)
    title = f" - {item['title']}" if item["title"] else ""
    return (
        f"{item['id']}  [{item['kind']}: {item['state']}]{delegation_marker(item, view.items)}{title}"
        f"{waiting_marker(item, view)}{lineage.list_hint(view.index, item['id'])}{pending}"
    )


def listed(item: Item, args: argparse.Namespace) -> bool:
    """Whether <item> passes the --open, --kind and --proposals filters."""
    return (
        (not args.open or is_open(item))
        and (not args.kind or item["kind"] == args.kind)
        and (not args.proposals or bool(item.get("proposal")))
    )


def cmd_list(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        view = View.of(ledger["items"])
    in_ws = ws_filter(view.items, args.ws)
    in_project = project_filter(view.items, args.project)
    items = sorted(view.items.values(), key=lambda i: (i["kind"], *creation_key(i)))
    shown = [i for i in items if listed(i, args) and in_ws(i["id"]) and in_project(i["id"])]
    rest, once = apart_once(shown)
    rows = [item_row(i, view) for i in rest]
    return (
        "\n".join([*rows, *([ONCE_HEADER, *(item_row(i, view) for i in once)] if once else [])])
        or "(no items)"
    )


def apart_once(items: Iterable[Item]) -> tuple[list[Item], list[Item]]:
    """<items> in their order, split: the rest, then those whose proposal I said yes to on a condition."""
    rest: list[Item] = []
    once: list[Item] = []
    for item in items:
        (once if approvals.approved_once(item) else rest).append(item)
    return rest, once


# The group `ledger list` (and so `bosun context`) ends with: proposals I said yes to on a condition, which
# the plan lists under FYI, never under Needs your approval.
ONCE_HEADER = (
    "FYI, approved once a condition holds (not waiting on me; `ledger approve <id> --met` once it does):"
)


def ws_filter(items: dict[str, Item], name: str | None) -> Callable[[str], bool]:
    """`list --ws`: items resolved into the workstream or one under it; 'unassigned': in no
    workstream (workstreams and tickets are in none either way)."""
    if not name:
        return lambda _item_id: True
    resolver = resolver_for(items)
    if name == workstreams.UNASSIGNED_NAME:
        unassigned = set(resolver.unassigned())
        return lambda item_id: item_id in unassigned
    wanted = workstreams.family(items, workstreams.find(items, name))
    return lambda item_id: resolver.resolve(item_id).ws in wanted


def cmd_show(args: argparse.Namespace) -> str:
    """The item as stored, plus what is derived from the rest of the ledger (under "derived"):
    links to it, its lineage tree and hints, and what I said about it in a repo window."""
    with locked_ledger(write=False) as ledger:
        item = get_item(ledger, args.id)
        derived = derived_view(ledger["items"], args.id)
        said = [e for e in ledger.get("said", []) if args.id in activity.said_items(e)]
        derived.update({"user_said": said} if said else {})
    return json.dumps({**item, **({"derived": derived} if derived else {})}, indent=2)


def derived_view(items: dict[str, Item], item_id: str) -> dict[str, Any]:
    index = Index.of(items)
    tree = lineage.TreeView(items, index, item_id, delegation_marker).lines()
    derived: dict[str, Any] = {
        "workstream": workstream_view(items, index, item_id),
        "project": project_view(items, index, item_id),
        "computed_links": [link.outward() for link in index.out(item_id) if link.computed],
        "linked_from": [link.inward() for link in index.into(item_id)],
        "lineage": tree if len(tree) >= MIN_TREE_LINES else [],
        "hints": item_hints(items, index, item_id),
    }
    return {key: value for key, value in derived.items() if value}


def workstream_view(items: dict[str, Item], index: Index, item_id: str) -> dict[str, Any]:
    """`show`: the item's resolved workstream and how it was found; for a workstream, its parent,
    the workstreams under it and how many items belong to it."""
    item = items[item_id]
    if item["kind"] == TICKET_KIND:
        return {}
    resolver = resolver_for(items, index)
    if item["kind"] != WORKSTREAM_KIND:
        return resolver.resolve(item_id).as_dict()
    members = resolver.members(workstreams.family(items, item_id))
    shown = {
        "parent": workstreams.parent(items, item_id),
        "children": workstreams.children(items, item_id),
        "items": len(members),
        "open_items": sum(1 for m in members if is_open(items[m])),
    }
    return {key: value for key, value in shown.items() if value}


def describe_kind(kind: str, spec: dict[str, Any]) -> list[str]:
    terminal = ", ".join(sorted(spec["terminal"]))
    done = ", ".join(sorted(spec["work_done"] | spec["terminal"]))
    return [
        f"{kind}: {spec['description']} (initial: {spec['initial']}; terminal: {terminal})",
        f"  ids: {spec['id_format']}; Slack messages about it: --class {spec['source_class']}",
        *(f"  {state} -> {', '.join(sorted(allowed_targets(kind, state)))}" for state in spec["transitions"]),
        *requirement_lines(spec),
        f"  a hand-over to a repo session ends with its report, or on reaching: {done}",
    ]


def requirement_lines(spec: dict[str, Any]) -> list[str]:
    """What entering a state needs: evidence, fields, a pending proposal."""
    lines = []
    for target in sorted({to for _, to in spec["evidence_required"]}):
        sources = ", ".join(sorted(src for src, to in spec["evidence_required"] if to == target))
        lines.append(f"  -> {target} (from {sources}) requires --evidence: {spec['evidence']}")
    for state, names in spec.get("required_fields", {}).items():
        command = f" (set by: ledger {OUTREACH_COMMANDS[state]})" if state in OUTREACH_COMMANDS else ""
        lines.append(f"  {state} needs {', '.join(names)}{command}")
    lines += [
        f"  {state}: entered when you propose its message (ledger propose), left when it is sent "
        "(ledger sent) or the proposal is rejected"
        for state in sorted(spec.get("requires_proposal", ()))
    ]
    return lines


def cmd_kinds(_args: argparse.Namespace) -> str:
    return "\n".join(line for kind, spec in KINDS.items() for line in describe_kind(kind, spec))


def render_pending(open_items: list[Item], items: dict[str, Item]) -> list[str]:
    """Proposals awaiting my approval; then those I approved (not made yet, or closing) or that are being made
    in a task (approvals.making_task), if any."""
    with_proposal, once = apart_once(i for i in open_items if i.get("proposal"))
    pending = [
        f"- **{i['id']}**: {i['proposal']['action']} (since {i['proposal']['proposed_at']})"
        + (
            ""
            if approvals.proposal_label(i["proposal"]) == approvals.PROPOSAL_STATUSES[approvals.NEEDS_YOU]
            else f" ({approvals.proposal_label(i['proposal'])})"
        )
        for i in with_proposal
        if approvals.needs_you_now(i, items=items)
    ]
    approved = [
        f"- **{i['id']}**: {i['proposal']['action']} ({approvals.label_now(i, items=items)})"
        for i in with_proposal
        if not approvals.needs_you_now(i, items=items)
    ]
    lines = ["## Awaiting your approval", "", *(pending or ["- none"])]
    lines += ["", "## Approved", "", *approved] if approved else []
    return [*lines, *once_section(once)]


def once_section(once: list[Item]) -> list[str]:
    """ledger.md's FYI group: the proposals I said yes to once a condition holds, if any."""
    rows = [f"- **{i['id']}**: {i['proposal']['action']} ({approvals.label_now(i)})" for i in once]
    return ["", "## Approved once a condition holds (FYI)", "", *rows] if rows else []


def render_item(item: Item, view: View) -> str:
    link = f" ([link]({item['url']}))" if item["url"] else ""
    last = item["history"][-1]
    report = f"\n  - report: {item['report']['summary']}" if item.get("report") else ""
    return (
        f"- `{item['state']}` **{item['id']}**{delegation_marker(item)} {item['title']}{link}"
        f"{waiting_marker(item, view)}{lineage.list_hint(view.index, item['id'])} - last: "
        f"{last['event']} {last['at']}{report}"
    )


def render_kinds(open_items: list[Item], view: View) -> list[str]:
    lines = []
    for kind in KINDS:
        rows = by_creation(i for i in open_items if i["kind"] == kind)
        if rows:
            lines += ["", f"## {kind}", "", *(render_item(item, view) for item in rows)]
    return lines


def render(ledger: Ledger) -> str:
    """The readable view, ledger.md."""
    items = list(ledger["items"].values())
    open_items = [i for i in items if is_open(i)]
    finished = len(items) - len(open_items)
    runs = ", ".join(f"{name} {at}" for name, at in sorted(ledger["runs"].items())) or "none"
    footer = (
        f"_{finished} finished item(s), {len(ledger['sources'])} processed source(s). Last runs: {runs}._"
    )
    return "\n".join(
        [
            "# Bosun ledger",
            "",
            f"_Generated {now()}. Do not edit; use `bosun ledger`._",
            "",
            *render_pending(open_items, ledger["items"]),
            *render_kinds(open_items, View.of(ledger["items"])),
            "",
            footer,
            "",
        ]
    )


def cmd_render(_args: argparse.Namespace) -> str:
    with locked_ledger(write=True):
        pass
    return f"wrote {STORE.view}"


# ---- tasks and links ----------------------------------------------------------------------------

MIN_TREE_LINES = 2  # a tree of the item alone says nothing
TASK_FIELDS = ("ask", "requester", "repo", "area", "done_when")


def check_spawn(args: argparse.Namespace) -> None:
    for option, value in (("--title", args.title), ("--ask", args.ask)):
        check_line(option, value, LONGER_IN_A_NOTE)
    for option, value in (
        ("--via", args.via),
        ("--requester", args.requester),
        ("--done-when", args.done_when),
    ):
        if value is not None:
            check_line(option, value)
    if not args.source and not args.via:
        raise LedgerError(
            "a task spawned from no item needs --via: where it came from, e.g. --via 'user: <what I said>'"
        )
    if args.blocks and not args.source:
        raise LedgerError("--blocks says the task blocks the item it was spawned from; give that item")


def next_task_id(items: Mapping[str, Item]) -> str:
    """task:<UTC day>/<id>, minted by the write in progress."""
    return mint_id(items, f"{id_prefix(TASK_KIND)}{utc_today()}/")


def add_checked_link(items: dict[str, Item], new: Link, note: str = "") -> bool:
    """Validate and store a link on its source, recorded in its history; False if it existed."""
    if not lineage.check_link(items, new):
        return False
    lineage.add_link(items[new.source], new)
    record(items[new.source], "linked", note or f"{new.rel} {new.target}", via=new.via)
    return True


def cmd_spawn(args: argparse.Namespace) -> str:
    """A proposed task spawned from an item (or from what I said); prints its id first."""
    check_spawn(args)
    # Without a source item, where it came from (what I said) stays on the task itself.
    fields = {name: getattr(args, name) for name in TASK_FIELDS if getattr(args, name)}
    fields.update({} if args.source else {"via": args.via})
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        source = get_item(ledger, args.source) if args.source else None
        similar = by_creation(lineage.similar_tasks(items, Index.of(items), args.source, args.title, is_open))
        same = next((t for t in similar if t["title"].strip().lower() == args.title.strip().lower()), None)
        if same:
            return f"{same['id']}\nunchanged: {same['id']} already exists ({same['state']}): {same['title']}"
        cited = same_origin_tasks(items, args, similar)
        task_id = next_task_id(items)
        items[task_id] = fresh_item(task_id, TASK_KIND, args.title, "", fields, f"ask: {args.ask}")
        if source:
            link_spawned(items, task_id, source, args)
    emit_spawn(task_id, args)
    return spawn_output(task_id, args, similar) + same_origin_warning(task_id, cited)


# A task closed this recently still counts when a new one comes from the same source.
RECENTLY_CLOSED_DAYS = 14


def ref_keys(ref: str) -> set[str]:
    """How a reference is compared across tasks: a Slack permalink by its channel and thread (and
    the message itself), another URL without its query, nothing for free text."""
    message, found = slack_message(ref), SLACK_PERMALINK.search(ref)
    if message and found:
        digits = found["ts"]
        ts = f"{digits[:-SLACK_TS_DECIMALS]}.{digits[-SLACK_TS_DECIMALS:]}"
        return {f"slack:{message[0]}/{message[1]}", f"slack:{message[0]}/{ts}"}
    if ref.startswith(("http://", "https://")):
        return {"url:" + ref.split("?", 1)[0].rstrip("/")}
    return set()


def origin_keys(items: dict[str, Item], origins: list[tuple[str, str]]) -> set[str]:
    """What tasks came from, comparable: each (source item, via) as the item, and the Slack threads
    or URLs of the via and of the source's own links (a mention's id is its Slack message)."""
    keys: set[str] = set()
    for source_id, via in origins:
        source = items.get(source_id) if source_id else None
        refs = [via]
        if source:
            keys.add(f"item:{source_id}")
            fields = source["fields"]
            refs += [
                source.get("url") or "",
                fields.get("request_permalink", ""),
                fields.get("reply_ref", ""),
            ]
        if source_id.startswith(id_prefix("mention")):
            keys.add(source_id)  # slack:<channel>/<ts>, like a permalink's message key
        keys.update(key for ref in refs if ref for key in ref_keys(ref))
    return keys


def task_origins(index: Index, task: Item) -> list[tuple[str, str]]:
    found = [(link.target, link.via) for link in index.out(task["id"], lineage.SPAWNED_FROM)]
    return found + ([("", str(task["fields"]["via"]))] if task["fields"].get("via") else [])


def emit_spawn(task_id: str, args: argparse.Namespace) -> None:
    emit(
        "spawn", task_id, summary=f"{args.title} (from {args.source or args.via})", detail=f"ask: {args.ask}"
    )


def same_origin_tasks(items: dict[str, Item], args: argparse.Namespace, known: list[Item]) -> list[Item]:
    """Open or recently closed tasks that came from the same source item, Slack thread or URL as
    the task <args> would spawn (other than the <known> similar ones)."""
    index = Index.of(items)
    wanted = origin_keys(items, [(args.source or "", args.via or "")])
    found = [task for task in recent_tasks(items) if wanted & origin_keys(items, task_origins(index, task))]
    return [task for task in found if task not in known]


def recent_tasks(items: dict[str, Item]) -> list[Item]:
    cutoff = datetime.now(UTC) - timedelta(days=RECENTLY_CLOSED_DAYS)
    tasks = (item for item in items.values() if item["kind"] == TASK_KIND)
    return by_creation(task for task in tasks if is_open(task) or parse_time(task["updated_at"]) >= cutoff)


def same_origin_warning(task_id: str, cited: list[Item]) -> str:
    if not cited:
        return ""
    names = "; ".join(f"{t['id']} ({t['state']}{delegation_marker(t)}: {t['title']})" for t in cited)
    return (
        f"\nwarning: a task already comes from the same source or thread: {names}. If it is the same "
        f"work, keep that one: bosun ledger transition '{task_id}' dropped --note 'duplicate of "
        "<kept id>' (a task held by another window stays there; name it in your report)"
    )


def link_spawned(items: dict[str, Item], task_id: str, source: Item, args: argparse.Namespace) -> None:
    """The new task points at its source (spawned_from); the source records it, and with
    --blocks waits for it (blocked_by)."""
    add_checked_link(items, Link(task_id, lineage.SPAWNED_FROM, source["id"], args.via or "", now()))
    record(source, "spawned", f"{task_id}: {args.title}")
    if args.blocks:
        add_checked_link(items, Link(source["id"], lineage.BLOCKED_BY, task_id, at=now()))


def spawn_output(task_id: str, args: argparse.Namespace, similar: list[Item]) -> str:
    origin = f", spawned from {args.source}" if args.source else ""
    blocks = f"; {args.source} is not finished while it is open (blocked_by)" if args.blocks else ""
    if (args.via or "").startswith(USER_EVIDENCE):
        then = (
            f"my instruction is the approval: bosun ledger transition '{task_id}' accepted --note "
            f"'<what I asked>' --evidence '{args.via}', then hand it over with bosun delegate "
            f"new-work --id '{task_id}' ... (which moves it to delegated)"
        )
    else:
        then = (
            f"the orchestrator proposes it to me (bosun ledger propose '{task_id}' '<accept it, and "
            f"the exact delegate command>'); once I say yes: bosun ledger transition '{task_id}' "
            "accepted --note '<...>' --evidence 'user: <what I said>'. A repo session that found it: "
            "do not start it; name it in your report"
        )
    warning = ""
    if similar:
        names = "; ".join(f"{t['id']} ({t['state']}: {t['title']})" for t in similar)
        warning = (
            f"\nwarning: similar open task(s) from the same source: {names}. If it is the same work, keep "
            f"one: bosun ledger transition '{task_id}' dropped --note 'duplicate of <kept id>'"
        )
    return (
        f"{task_id}\ncreated: {task_id} [task] state=proposed{origin}{blocks}. Not accepted work yet.\n"
        f"next: {then}.{warning}"
    )


def ensure_ticket(ledger: Ledger, ticket_id: str) -> str:
    """A ticket named by a tracks link is created (unsynced) if it is new; returns a note."""
    if ticket_id in ledger["items"]:
        return ""
    tickets.parse_id(ticket_id)
    check_repo_mask(ticket_id)
    ledger["items"][ticket_id] = fresh_item(ticket_id, TICKET_KIND, "", "", {})
    return (
        f"; created {ticket_id} [ticket: {tickets.UNSYNCED}]: read it and record what it shows with "
        f"bosun ledger ticket-sync '{ticket_id}' --status '<status>'"
    )


def cmd_link(args: argparse.Namespace) -> str:
    lineage.check_relation(args.rel)
    if args.via is not None:
        check_line("--via", args.via)
    with locked_ledger(write=True) as ledger:
        get_item(ledger, args.id)
        other, moved = link_target(ledger["items"], args)
        created = ensure_ticket(ledger, other) if args.rel == lineage.TRACKS else ""
        new = Link(args.id, args.rel, other, args.via or "", now())
        if not add_checked_link(ledger["items"], new):
            return f"unchanged: {args.id} already {args.rel} {other}"
        hints = item_hints(ledger["items"], Index.of(ledger["items"]), args.id)
        if args.rel == lineage.PART_OF:
            resolver = resolver_for(ledger["items"])
            hints += [finding.message for finding in workstreams.item_findings(resolver, args.id)]
    return f"ok: {args.id} {args.rel} {other}{created}{moved}" + "".join(f"\nhint: {hint}" for hint in hints)


def link_target(items: dict[str, Item], args: argparse.Namespace) -> tuple[str, str]:
    """The link's target (for part_of, the workstream a slug or alias names) and, with --move, the
    workstream the item leaves."""
    if args.rel != lineage.PART_OF:
        if args.move:
            raise LedgerError(f"--move is for {lineage.PART_OF}: an item's one workstream")
        return args.other, ""
    other = workstreams.find(items, args.other)
    return other, move_out(items[args.id], other) if args.move else ""


def move_out(item: Item, target: str) -> str:
    """`link --move`: the item leaves the workstream it was part of (recorded), for <target>."""
    left = [ws for ws in lineage.stored_part_of(item) if ws != target]
    for ws in left:
        lineage.remove_link(item, lineage.PART_OF, ws)
        record(item, "unlinked", f"{lineage.PART_OF} {ws} (moved to {target})")
    return f" (moved from {', '.join(left)})" if left else ""


def cmd_unlink(args: argparse.Namespace) -> str:
    lineage.check_relation(args.rel)
    with locked_ledger(write=True) as ledger:
        item = get_item(ledger, args.id)
        if args.rel == lineage.PART_OF:
            args.other = workstreams.find(ledger["items"], args.other)
        if not lineage.remove_link(item, args.rel, args.other):
            computed = any(
                link.computed and link.target == args.other
                for link in Index.of(ledger["items"]).out(args.id, args.rel)
            )
            if computed:
                raise LedgerError(
                    f"{args.other} is outreach for {args.id} (its parent field); it stops blocking once "
                    f"it is applied or dropped: bosun ledger transition '{args.other}' dropped "
                    "--note '<why>'"
                )
            return f"unchanged: {args.id} has no link {args.rel} {args.other}"
        record(item, "unlinked", f"{args.rel} {args.other}")
    return f"ok: {args.id} no longer {args.rel} {args.other}"


# ---- folding one item into another ---------------------------------------------------------------


def is_folded(item: Item, target_id: str) -> bool:
    """Already folded into <target_id>: closed in its escape state with the link stored."""
    return item["state"] == escape_state(item["kind"]) and any(
        (entry["rel"], entry["id"]) == (lineage.FOLDED_INTO, target_id) for entry in item.get("links") or []
    )


def check_fold(item: Item, target: Item, force_closed_target: bool) -> None:
    """Refuse a fold that is none: into itself, a learning proposal or a ticket (each closes its own
    way), an item already finished, or a finished target (unless --force-closed-target)."""
    item_id, target_id = item["id"], target["id"]
    if item_id == target_id:
        raise LedgerError(f"{item_id} cannot be folded into itself")
    if item["kind"] == LEARNING_KIND:
        raise LedgerError(
            f"{item_id} is a learning proposal: close it with bosun learn reject '{item_id}' --note "
            f"'folded into {target_id}'"
        )
    if KINDS[item["kind"]].get("mirror"):
        raise LedgerError(f"{item_id} mirrors its tracker; fold the work item that tracks it instead")
    if not is_open(item):
        raise LedgerError(
            f"{item_id} is already {item['state']}. To record where its work went: bosun ledger "
            f"link '{item_id}' {lineage.FOLDED_INTO} '{target_id}'"
        )
    if not is_open(target) and not force_closed_target:
        raise LedgerError(
            f"{target_id} is {target['state']}, so nothing carries {item_id}'s work on. Fold it into "
            f"open work; if {target_id} already carried it (e.g. it landed in its PR), add "
            "--force-closed-target"
        )


def withdraw_for_fold(item: Item, note: str) -> str:
    """Withdraw <item>'s pending proposal: what it proposed for the item is neither done on it nor
    rejected; the work goes on under the other item. Returns what was withdrawn."""
    proposal = item.get("proposal")
    if not proposal:
        return ""
    item["proposal"] = None
    record(item, "proposal-withdrawn", note, action=proposal["action"])
    return f"\nproposal withdrawn: {proposal['action']}"


def fold_update_hint(item: Item, target: Item) -> str:
    """For a target held by a repo session: the update that carries the folded item's ask there."""
    delegation = target.get("delegation")
    if not delegation or not is_open(target):
        return ""
    ask = item["fields"].get("ask") or (item.get("delegation") or {}).get("ask") or ""
    text = f"Also carry {item['id']} here (folded into {target['id']}): {item['title'] or item['id']}" + (
        f". Ask: {ask}" if ask else ""
    )
    return (
        f"\nnext: {target['id']} is with window {delegation['window']}; carry the work there: "
        f"bosun delegate --update '{target['id']}' --details {shlex.quote(text)}"
    )


def fold_window_hint(item: Item, target: Item) -> str:
    """The folded item's own window, if it had one other than the target's: it should stop."""
    window = (item.get("delegation") or {}).get("window")
    if not window or window == (target.get("delegation") or {}).get("window"):
        return ""
    return (
        f"\nnote: {item['id']} was handed to window {window}; if it still works on it, tell it to stop: "
        f"bosun send --id '{item['id']}' {window} 'folded into {target['id']}: stop work on it'"
    )


def cmd_fold(args: argparse.Namespace) -> str:
    """<id>'s work goes on as part of <into>: link folded_into, withdraw <id>'s pending proposal,
    close <id> in its kind's escape state. Idempotent."""
    with locked_ledger(write=True) as ledger:
        item, target = get_item(ledger, args.id), get_item(ledger, args.into)
        if is_folded(item, args.into):
            return f"unchanged: {args.id} already folded into {args.into} ({item['state']})"
        check_fold(item, target, args.force_closed_target)
        escape = escape_state(item["kind"])
        what = f"folded into {args.into}" + (f": {args.note}" if args.note else "")
        note = check_open_outreach(ledger, item, escape, what, args.force_open_outreach)
        add_checked_link(ledger["items"], Link(args.id, lineage.FOLDED_INTO, args.into, at=now()))
        withdrawn = withdraw_for_fold(item, what)
        outcome = transition_item(item, escape, note, None, {})
    return (
        f"ok: {args.id} {lineage.FOLDED_INTO} {args.into}; {outcome.removeprefix('ok: ')}{withdrawn}"
        f"{fold_update_hint(item, target)}{fold_window_hint(item, target)}"
    )


def cmd_tree(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
        get_item(ledger, args.id)
        index = Index.of(items)
        view = lineage.TreeView(items, index, args.id, delegation_marker)
        lines = view.lines()
        hints = [hint for node in view.shown for hint in item_hints(items, index, node)]
    return "\n".join([*lines, *(f"hint: {hint}" for hint in dict.fromkeys(hints))])


def task_hints(items: dict[str, Item], index: Index, item: Item) -> list[str]:
    """A task whose products all landed is done; a report's PR that is not linked yet."""
    hints = [line.strip().removeprefix("next:").strip() for line in produced_pr_lines(item, index)]
    if item["kind"] == TASK_KIND and is_open(item):
        hints += landed_task_hint(items, index, item["id"])
    return hints


def landed_task_hint(items: dict[str, Item], index: Index, task_id: str) -> list[str]:
    landed = landed_products(items, index, task_id)
    if not landed:
        return []
    return [f"all {task_id} produced has landed ({landed[0]['id']}): transition it to done"]


def landed_products(items: Mapping[str, Item], index: Index, item_id: str) -> list[Item]:
    """What <item_id> produced that landed (a PR merged, a task done), once nothing it produced is
    still open; [] while something is, or when nothing landed."""
    produced = [items[link.target] for link in index.out(item_id, lineage.PRODUCES) if link.target in items]
    landed = [p for p in produced if p["state"] in tickets.LANDED_STATES.get(p["kind"], set())]
    return [] if any(is_open(p) for p in produced) else landed


def tracked_tickets(index: Index, item_id: str) -> list[str]:
    """Tickets that track <item_id>, or the item that produced it."""
    sources = [item_id, *(link.source for link in index.into(item_id, lineage.PRODUCES))]
    return list(dict.fromkeys(link.target for s in sources for link in index.out(s, lineage.TRACKS)))


def linked_work(items: dict[str, Item], index: Index, ticket_id: str) -> list[Item]:
    """The items that track a ticket, and what they produced."""
    trackers = [link.source for link in index.into(ticket_id, lineage.TRACKS)]
    produced = [link.target for t in trackers for link in index.out(t, lineage.PRODUCES)]
    return [items[i] for i in dict.fromkeys([*trackers, *produced]) if i in items]


def ticket_hints(items: dict[str, Item], index: Index, ticket_id: str) -> tickets.Hints:
    """What to propose for a ticket (and what to re-read); another team's mismatches as FYI."""
    stale = tickets.Staleness(timedelta(hours=STORE.stale_hours), datetime.now(UTC))
    work = linked_work(items, index, ticket_id)
    return tickets.ticket_hints(items[ticket_id], work, is_open, stale, STORE.owned_projects)


def item_hints(items: dict[str, Item], index: Index, item_id: str) -> list[str]:
    """Derived hints for an item: its task hints, and those of the tickets tracking it."""
    item = items.get(item_id)
    if item is None:
        return []
    if item["kind"] == TICKET_KIND:
        return ticket_hints(items, index, item_id).lines()
    found = [t for t in tracked_tickets(index, item_id) if t in items]
    return task_hints(items, index, item) + [
        hint for t in found for hint in ticket_hints(items, index, t).lines()
    ]


# ---- migration -----------------------------------------------------------------------------------

ID_TOKEN = re.compile(r"[^\s,;()'\"]+")


def origin_target(items: dict[str, Item], item_id: str, origin: str) -> str | None:
    """The one ledger item an `origin` field names (the whole value, or a single id in it)."""
    if origin.strip() in items:
        return origin.strip()
    found = {token.rstrip(".") for token in ID_TOKEN.findall(origin)} & set(items)
    found.discard(item_id)
    return found.pop() if len(found) == 1 else None


def migrate_origin(items: dict[str, Item], item_id: str, origin: str) -> str:
    target = origin_target(items, item_id, origin)
    if target is None or target == item_id:
        return f"left: {item_id} origin {origin!r} names no single ledger item (link it by hand)"
    via = "" if origin.strip() == target else origin.strip()
    try:
        add_checked_link(
            items, Link(item_id, lineage.SPAWNED_FROM, target, via, now()), "migrated from origin"
        )
    except LineageError as exc:
        return f"left: {item_id} origin {origin!r}: {exc}"
    del items[item_id]["fields"]["origin"]
    record(items[item_id], "links-migrated", f"field origin {origin!r} -> {lineage.SPAWNED_FROM} {target}")
    return f"{item_id}: origin -> {lineage.SPAWNED_FROM} {target}"


MIGRATED_FROM_NOTE = "migrated from note"


def merged_notes(item: Item) -> list[tuple[str, str]]:
    """What the notes of transitions to the escape state say took the item over, as (phrase, id)."""
    escape = escape_state(item["kind"])
    notes = (
        str(h.get("note", ""))
        for h in item["history"]
        if h.get("event") == "transition" and h.get("to") == escape
    )
    return [named for note in notes if (named := note_link(note))]


def merged_duplicate(item: Item, other: str, named: list[tuple[str, str]]) -> bool:
    """Whether <item>'s duplicate_of <other> was recorded from a drop note that said 'merged into
    <other>', from before such notes recorded folded_into: the link was recorded by a drop or by
    this migration (its "linked" entry), and no drop note calls it a duplicate."""
    stored = any(
        (entry["rel"], entry["id"]) == (lineage.DUPLICATE_OF, other) for entry in item.get("links") or []
    )
    recorded = any(
        h.get("event") == "linked"
        and h.get("note") in (f"{lineage.DUPLICATE_OF} {other}", MIGRATED_FROM_NOTE)
        for h in item["history"]
    )
    return stored and recorded and ("merged into", other) in named and ("duplicate of", other) not in named


def refold_duplicate(items: dict[str, Item], item_id: str, other: str) -> str:
    """Turn a duplicate_of <other> recorded from a 'merged into' note into folded_into <other>."""
    new = Link(item_id, lineage.FOLDED_INTO, other, at=now())
    try:
        missing = lineage.check_link(items, new)
    except LineageError as exc:
        return f"left: {item_id} {lineage.DUPLICATE_OF} {other}: {exc}"
    item = items[item_id]
    lineage.remove_link(item, lineage.DUPLICATE_OF, other)
    if missing:
        lineage.add_link(item, new)
    change = f"{lineage.DUPLICATE_OF} {other} -> {lineage.FOLDED_INTO} {other}"
    record(item, "links-migrated", f"{change} (its drop note said 'merged into')")
    return f"{item_id}: 'merged into' note: {change}"


def migrate_merged(items: dict[str, Item], item_id: str) -> list[str]:
    changes = []
    named = merged_notes(items[item_id])
    for how, other in named:
        if other not in items or other == item_id:
            continue
        if merged_duplicate(items[item_id], other, named):
            changes.append(refold_duplicate(items, item_id, other))
            continue
        rel = NOTE_RELATIONS[how]
        try:
            added = add_checked_link(items, Link(item_id, rel, other, at=now()), MIGRATED_FROM_NOTE)
        except LineageError as exc:
            changes.append(f"left: {item_id} {how} {other}: {exc}")
            continue
        if added:
            changes.append(f"{item_id}: '{how}' note -> {rel} {other}")
    return changes


def cmd_migrate_links(args: argparse.Namespace) -> str:
    """Move ad hoc provenance into links: fields.origin -> spawned_from; drop notes 'merged into'
    or 'folded into' -> folded_into, 'duplicate of' -> duplicate_of; and duplicate_of links
    recorded from a 'merged into' note (before such notes meant folded_into) -> folded_into.
    Idempotent; --dry-run writes nothing."""
    with locked_ledger(write=not args.dry_run) as ledger:
        items = ledger["items"]
        changes = []
        for item_id in sorted(items):
            origin = items[item_id]["fields"].get("origin")
            if origin:
                changes.append(migrate_origin(items, item_id, str(origin)))
            changes += migrate_merged(items, item_id)
    if not changes:
        return "nothing to migrate"
    done = "dry run: nothing written" if args.dry_run else f"written; the previous ledger is {STORE.backup}"
    return "\n".join([*changes, f"({len(changes)} change(s); {done})"])


# ---- tickets -------------------------------------------------------------------------------------


def ticket_changes(item: Item, args: argparse.Namespace, category: str) -> dict[str, Any]:
    wanted = {"state": category, "external_status": args.status, "title": args.title, "url": args.url}
    wanted["assignee"] = args.assignee
    if args.parent:
        parent = tickets.ticket_ref(args.parent, item["fields"]["system"])
        if parent == item["id"]:
            raise LedgerError(f"{item['id']} cannot be its own parent")
        wanted[workstreams.PARENT_TICKET_FIELD] = parent
    current = {**item["fields"], "state": item["state"], "title": item["title"], "url": item["url"]}
    return {key: value for key, value in wanted.items() if value is not None and current.get(key) != value}


def apply_ticket_sync(item: Item, changes: dict[str, Any]) -> str:
    """Store what the tracker shows; history only on a change. synced_at is stamped either way."""
    before = item["state"]
    for key, value in changes.items():
        if key in ("state", "title", "url"):
            item[key] = value
        else:
            item["fields"][key] = value
    item["fields"]["status_category"] = item["state"]
    item["fields"]["synced_at"] = now()
    if not changes:
        status = item["fields"].get("external_status")
        return f"unchanged: {item['id']} {item['state']} ('{status}'); synced_at stamped"
    record(
        item,
        "synced",
        f"{before} -> {item['state']}",
        **{"from": before, "to": item["state"]},
        fields=changes,
    )
    return f"ok: {item['id']} {before} -> {item['state']} ('{item['fields']['external_status']}')"


def cmd_ticket_sync(args: argparse.Namespace) -> str:
    ticket = tickets.parse_id(args.id)
    for option, value in (("--status", args.status), ("--title", args.title), ("--assignee", args.assignee)):
        if value is not None:
            check_line(option, value)
    category = tickets.categorize(
        ticket, args.status, args.category, tickets.parse_overrides(STORE.status_map)
    )
    with locked_ledger(write=True) as ledger:
        ensure_ticket(ledger, args.id)
        item = ledger["items"][args.id]
        if item["kind"] != TICKET_KIND:
            raise LedgerError(f"{args.id} is a {item['kind']}, not a ticket")
        outcome = apply_ticket_sync(item, ticket_changes(item, args, category))
        hints = ticket_hints(ledger["items"], Index.of(ledger["items"]), args.id)
    return outcome + "".join(
        [*(f"\nhint: {hint}" for hint in hints.propose), *(f"\nfyi: {hint}" for hint in hints.fyi)]
    )


def ticket_lines(ticket: Item, work: list[Item], hints: tickets.Hints) -> list[str]:
    fields = ticket["fields"]
    synced = f"synced {age(fields['synced_at'])} ago" if fields.get("synced_at") else "never synced"
    status = f" '{fields['external_status']}'," if fields.get("external_status") else ""
    title = f" - {ticket['title']}" if ticket["title"] else ""
    url = f" ({ticket['url']})" if ticket["url"] else ""
    backend = tickets.BACKENDS[fields["system"]]
    return [
        f"{ticket['id']}  [{ticket['state']}]{status} {synced}{title}{url}",
        *(f"  tracked by: {w['id']} [{w['kind']}: {w['state']}]" for w in work),
        f"  read:  {backend.read}",
        *(f"  hint:  {hint}" for hint in hints.propose),
        *(f"  fyi:   {hint}" for hint in hints.fyi),
    ]


def ticket_rows(items: dict[str, Item], index: Index, ticket: Item, args: argparse.Namespace) -> list[str]:
    """One ticket's lines, if it is listed: open or tracking open work (or --all), and with
    --mismatch only when there is something to propose (or, for another team's ticket, an FYI)."""
    work = linked_work(items, index, ticket["id"])
    if not args.all and not (is_open(ticket) or any(is_open(w) for w in work)):
        return []
    hints = ticket_hints(items, index, ticket["id"])
    return ticket_lines(ticket, work, hints) if hints.lines() or not args.mismatch else []


def cmd_tickets(args: argparse.Namespace) -> str:
    """Tickets of open work (or --all), how to read each, and where they disagree with our work."""
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
        index = Index.of(items)
        ordered = sorted((i for i in items.values() if i["kind"] == TICKET_KIND), key=lambda i: i["id"])
        rows = [line for ticket in ordered for line in ticket_rows(items, index, ticket, args)]
    return "\n".join(rows) or "(no tickets)"


# ---- workstreams ----------------------------------------------------------------------------------


def read_rules(items: dict[str, Item]) -> workstreams.RuleSet:
    """The site's workstream rules ($BOSUN_CONFIG_DIR/workstreams.json; none if it is missing),
    with each workstream's own channel."""
    path = STORE.rules_file
    data = None
    if path and path.exists():
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise LedgerError(f"{path} is not valid JSON ({exc}); fix it or move it aside") from exc
    return workstreams.parse_rules(items, data)


def resolver_for(items: dict[str, Item], index: Index | None = None) -> workstreams.Resolver:
    return workstreams.Resolver(items, read_rules(items), index)


def check_day(option: str, value: str | None) -> None:
    if value:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise LedgerError(f"{option} takes a date YYYY-MM-DD, not {value!r}") from exc


def ws_given_fields(args: argparse.Namespace) -> dict[str, Any]:
    """The fields `ws add` was given (only those, so a repeat changes nothing else)."""
    for option in ("started", "ended", "target"):
        check_day(f"--{option}", getattr(args, option))
    for option, value in (("--title", args.title), ("--area", args.area)):
        if value is not None:
            check_line(option, value)
    fields: dict[str, Any] = {
        "epic": tickets.ticket_ref(args.epic, "jira") if args.epic else None,
        "channels": sorted(set(args.channel)) if args.channel else None,
        "repos": sorted(set(args.repo)) if args.repo else None,
        "started": args.started,
        "ended": args.ended,
        "target": args.target,
        "area": args.area,
    }
    return {key: value for key, value in fields.items() if value is not None}


def add_aliases(items: dict[str, Item], ws: str, names: Iterable[str]) -> list[str]:
    """Add aliases to <ws>, refusing one another workstream answers to; returns those added."""
    item, added = items[ws], []
    for name in names:
        check_line("--alias", name)
        owner = workstreams.alias_owner(items, name)
        if owner and owner != ws:
            raise LedgerError(f"{owner} already answers to {name!r}; an alias names one workstream")
        if name.casefold() not in {a.casefold() for a in workstreams.aliases(item)} and owner != ws:
            item["fields"].setdefault("aliases", []).append(name)
            added.append(name)
    return added


def create_or_update_ws(
    items: dict[str, Item], ws: str, args: argparse.Namespace, fields: dict[str, Any]
) -> tuple[Item, str]:
    """A new workstream (it needs a title; without --started its rules reach back to any date), or
    the given fields and title applied to the existing one."""
    item = items.get(ws)
    if item is None:
        if not args.title:
            raise LedgerError(f"a new workstream needs --title: bosun ledger ws add '{ws}' --title '<what>'")
        item = items[ws] = fresh_item(ws, WORKSTREAM_KIND, args.title, "", fields)
        return item, "created"
    if item["kind"] != WORKSTREAM_KIND:
        raise LedgerError(f"{ws} is a {item['kind']}, not a workstream")
    args.id, args.kind, args.url, args.field = ws, None, None, None
    return item, update_item(item, args, fields)


def ws_add(args: argparse.Namespace) -> str:
    """Create a workstream, or update the fields given; idempotent."""
    ws = workstreams.ws_id(args.name or "")
    fields = ws_given_fields(args)
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        item, outcome = create_or_update_ws(items, ws, args, fields)
        added = add_aliases(items, ws, args.alias or [])
        parented = ws_parent(items, ws, args.parent) if args.parent else ""
        if (added or parented) and outcome == "unchanged":
            outcome = "updated"
    aliases = f"; aliases added: {', '.join(added)}" if added else ""
    return f"{outcome}: {ws} [workstream: {item['state']}] {item['title']}{aliases}{parented}"


def ws_parent(items: dict[str, Item], ws: str, name: str) -> str:
    target = workstreams.find(items, name)
    if add_checked_link(items, Link(ws, lineage.PART_OF, target, at=now())):
        return f"; part_of {target}"
    return ""


def ws_counts_line(resolver: workstreams.Resolver, ws: str) -> str:
    members = resolver.members({ws})
    rollup = resolver.members(workstreams.family(resolver.items, ws))
    bases = workstreams.basis_counts(resolver, members)
    how = ", ".join(f"{basis} {count}" for basis, count in bases.items() if count)
    total = (
        f"; with the workstreams under it: {len(rollup)} item(s), {open_count(resolver.items, rollup)} open"
        if len(rollup) != len(members)
        else ""
    )
    return f"{len(members)} item(s) ({how or 'none'}), {open_count(resolver.items, members)} open{total}"


def open_count(items: Mapping[str, Item], ids: Iterable[str]) -> int:
    return sum(1 for item_id in ids if is_open(items[item_id]))


def ws_list_lines(resolver: workstreams.Resolver, show_all: bool) -> list[str]:
    items, lines = resolver.items, []
    for top in workstreams.top_level(items):
        for ws in [top, *workstreams.children(items, top)]:
            item = items[ws]
            if item["state"] == workstreams.DONE and not show_all:
                continue
            indent = "  " * (workstreams.depth(items, ws) - 1)
            lines.append(f"{indent}{ws}  [{item['state']}] {item['title']} | {ws_counts_line(resolver, ws)}")
    unassigned = resolver.unassigned()
    lines.append(
        f"unassigned: {len(unassigned)} item(s), {sum(1 for i in unassigned if is_open(items[i]))} open"
    )
    return lines


def ws_list(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        resolver = resolver_for(ledger["items"])
    return "\n".join(ws_list_lines(resolver, args.all))


def ws_show(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
        ws = workstreams.find(items, args.name or "")
        resolver = resolver_for(items)
    item, fields = items[ws], items[ws]["fields"]
    shown = [f"{key}: {', '.join(v) if isinstance(v, list) else v}" for key, v in sorted(fields.items()) if v]
    above, below = workstreams.parent(items, ws), workstreams.children(items, ws)
    return "\n".join(
        [
            f"{ws}  [{item['state']}] {item['title']}",
            *(f"  {line}" for line in shown),
            *([f"  part of: {above}"] if above else []),
            *([f"  holds: {', '.join(below)}"] if below else []),
            f"  items: {ws_counts_line(resolver, ws)}",
            *ws_member_lines(resolver, ws),
        ]
    )


def ws_member_lines(resolver: workstreams.Resolver, ws: str) -> list[str]:
    """`ws show`: its items by kind (open of all), and the ones tagged explicitly."""
    items, members = resolver.items, resolver.members({ws})
    by_kind: dict[str, list[str]] = {}
    for member in members:
        by_kind.setdefault(items[member]["kind"], []).append(member)
    lines = [
        f"  {kind}: {len(ids)} ({sum(1 for i in ids if is_open(items[i]))} open)"
        for kind, ids in sorted(by_kind.items())
    ]
    return lines + [f"  tagged: {i}" for i in members if resolver.resolve(i).basis == workstreams.EXPLICIT]


def ws_set_state(args: argparse.Namespace) -> str:
    """Pause, finish or reopen a workstream; finishing records its end date if it has none."""
    if not args.value or not args.note:
        raise LedgerError("usage: bosun ledger ws set-state <ws> active|paused|done --note '<why>'")
    with locked_ledger(write=True) as ledger:
        ws = workstreams.find(ledger["items"], args.name or "")
        item = ledger["items"][ws]
        ended = (
            {"ended": date.today().isoformat()}
            if args.value == workstreams.DONE and not item["fields"].get("ended")
            else {}
        )
        return transition_item(item, args.value, args.note, None, ended)


def ws_alias(args: argparse.Namespace) -> str:
    if not args.value:
        raise LedgerError("usage: bosun ledger ws alias <ws> <alias> [--remove]")
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        ws = workstreams.find(items, args.name or "")
        if args.remove:
            kept = [a for a in workstreams.aliases(items[ws]) if a.casefold() != args.value.casefold()]
            if len(kept) == len(workstreams.aliases(items[ws])):
                return f"unchanged: {ws} has no alias {args.value!r}"
            items[ws]["fields"]["aliases"] = kept
            record(items[ws], "updated", f"alias removed: {args.value}")
            return f"ok: {ws} no longer answers to {args.value!r}"
        if not add_aliases(items, ws, [args.value]):
            return f"unchanged: {ws} already answers to {args.value!r}"
        record(items[ws], "updated", f"alias added: {args.value}")
    return f"ok: {ws} also answers to {args.value!r}"


WS_ACTIONS: dict[str, Callable[[argparse.Namespace], str]] = {
    "add": ws_add,
    "list": ws_list,
    "show": ws_show,
    "set-state": ws_set_state,
    "alias": ws_alias,
}


def cmd_ws(args: argparse.Namespace) -> str:
    if args.action != "list" and not args.name:
        raise LedgerError(f"usage: bosun ledger ws {args.action} <ws> ...")
    return WS_ACTIONS[args.action](args)


# ---- projects (lib/projects.py; docs/design/projects.md) ------------------------------------------


def project_resolver(items: dict[str, Item], index: Index | None = None) -> projects.Resolver:
    """Projects resolved over one snapshot; an item's workstream (with the site's rules) is the last
    way in."""
    ws = resolver_for(items, index)
    return projects.Resolver(items, ws.index, lambda item_id: ws.resolve(item_id).ws or "")


MY_YES_HOURS = 24  # a quote of my words counts from a prompt this recent (knowledge.QUOTE_MAX_AGE)


def check_yes_session(session: agent_state.CallingSession, words: str, refusal: str) -> None:
    """Refuse a quote that cannot be checked: an agent whose prompts bosun cannot read, no transcript,
    or too few or too many characters."""
    if not session.verifies_quotes:
        raise LedgerError(
            f"{refusal}: bosun cannot check my words in {session.agent_name}; run it at a terminal"
        )
    if session.transcript is None or not session.transcript.is_file():
        raise LedgerError(f"{refusal}: this session's transcript is not there to check the quote in")
    if len(words) > MAX_QUOTE_LENGTH:  # a short one only as all of a prompt: approval_quote_in
        raise LedgerError(f"{refusal}: --quote takes 1 to {MAX_QUOTE_LENGTH} characters of my exact words")


def my_yes(quote: str | None, what: str) -> dict[str, str]:
    """My yes to <what> (a project becoming active, or an active one gaining a repo): the command typed
    at a terminal (no agent session runs it, its input is a terminal and no agent's environment is set:
    agent_state.at_terminal), or, from a session whose prompts bosun can read, --quote of my words in a
    prompt I typed there, by the rule an approval's quote follows (approval_words.approval_quote_in),
    never text bosun pasted into any window. Anything else is refused, and the project stays as it was.
    Returns what the history keeps of it: the quote as evidence ('user: ...'), which stays on this Mac
    (docs/design/sync.md)."""
    refusal = f"{what} needs my yes, so nothing was changed"
    session = agent_state.calling_session()
    if session is None:
        if agent_state.at_terminal():
            return {"yes": "terminal"}
        raise LedgerError(
            f"{refusal}: no agent session runs this, but it was not typed at a terminal either (its input is "
            "not one, or an agent's environment is set); run it at a terminal"
        )
    words = approvals.normalize(quote or "")
    if not words:
        raise LedgerError(
            f"{refusal}: run it at a terminal, or pass --quote '<my exact words>' from the session where I "
            "said it; until then the project stays as it is"
        )
    check_yes_session(session, words, refusal)
    speaker = events.speaker(STORE.state_dir, None, STORE.drain_prompt)
    prompts = approvals.transcript_prompts(str(session.transcript))(
        datetime.now(UTC) - timedelta(hours=MY_YES_HOURS)
    )
    texts = [p.text for p in prompts if approvals.is_genuine(p.text, speaker)]
    if not approval_words.approval_quote_in(words, texts):
        raise LedgerError(
            f"{refusal}: the quote {words!r} is not my own words in anything I typed in this session "
            f"in the last {MY_YES_HOURS} hours"
        )
    return {"yes": "quote", "evidence": f"{USER_EVIDENCE} {words}"}


def project_fields(args: argparse.Namespace) -> dict[str, Any]:
    if args.title is not None:
        check_line("--title", args.title)
    if args.area is not None:
        check_line("--area", args.area)
    return {"area": args.area} if args.area else {}


def project_add(args: argparse.Namespace) -> str:
    """Make a project (proposed, in no scope until I say yes), or update its title and area; idempotent.
    --repo adds repos as add-repo does; --active makes it active at once, by my yes (my_yes): what the
    orchestrator does with my words as --quote when I named the repo or folder myself."""
    project = projects.project_id(args.name or "")
    fields = project_fields(args)
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        item, outcome = made_or_updated_project(items, project, args.title, fields)
        added = add_project_aliases(items, project, args.alias or [])
        repos = add_project_repos(items, project, args.repo or [], args.quote)
        if (added or repos) and outcome == "unchanged":
            outcome = "updated"
        if args.active and item["state"] != projects.ACTIVE:
            set_project_state(
                items, project, projects.ACTIVE, args.note or "made active as it was made", args.quote
            )
    return f"{outcome}: {project} [project: {item['state']}] {item['title']}{project_repos_text(item)}"


def made_or_updated_project(
    items: dict[str, Item], project: str, title: str | None, fields: dict[str, Any]
) -> tuple[Item, str]:
    item = items.get(project)
    if item is not None:
        return item, update_project(item, title, fields)
    if not title:
        raise LedgerError(
            f"a new project needs --title: bosun ledger project add '{project}' --title '<what>'"
        )
    fields.setdefault("area", projects.default_area(project))
    items[project] = fresh_item(project, PROJECT_KIND, title, "", fields | {"repos": []})
    return items[project], "created"


def update_project(item: Item, title: str | None, fields: dict[str, Any]) -> str:
    changed = {k: v for k, v in fields.items() if item["fields"].get(k) != v}
    if title and title != item["title"]:
        changed["title"] = title
        item["title"] = title
    item["fields"].update({k: v for k, v in changed.items() if k != "title"})
    if not changed:
        return "unchanged"
    record(item, "updated", ", ".join(sorted(changed)))
    return "updated"


def project_repos_text(item: Item) -> str:
    listed = projects.repos(item)
    return f"; repos: {', '.join(listed)}" if listed else "; no repos yet"


def add_project_aliases(items: dict[str, Item], project: str, names: Iterable[str]) -> list[str]:
    item, added = items[project], []
    for name in names:
        check_line("--alias", name)
        owner = projects.alias_owner(items, name)
        if owner and owner != project:
            raise LedgerError(f"{owner} already answers to {name!r}; an alias names one project")
        if owner != project:
            item["fields"].setdefault("aliases", []).append(name)
            record(item, "updated", f"alias added: {name}")
            added.append(name)
    return added


def add_project_repos(
    items: dict[str, Item], project: str, repos: Iterable[str], quote: str | None
) -> list[str]:
    """Add repos to <project> (each in one project only); an active or paused project gains one only by my
    yes (my_yes)."""
    item = items[project]
    wanted = [
        projects.check_repo(r)
        for r in repos
        if r.casefold() not in {x.casefold() for x in projects.repos(item)}
    ]
    if not wanted:
        return []
    for repo in wanted:
        projects.check_claim(items, project, repo)
    yes = (
        my_yes(quote, f"adding {', '.join(wanted)} to {project}, which is {item['state']},")
        if (projects.needs_my_yes(item, adds_repo=True))
        else {}
    )
    item["fields"]["repos"] = sorted([*projects.repos(item), *wanted], key=str.casefold)
    covered = {"repos": wanted} if yes else {}
    record(item, "updated", f"repos added: {', '.join(wanted)}", **yes, **covered)
    return wanted


def project_add_repo(args: argparse.Namespace) -> str:
    if not args.value:
        raise LedgerError(
            "usage: bosun ledger project add-repo <project> <owner/repo> [--quote '<my words>']"
        )
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        project = projects.find(items, args.name or "")
        added = add_project_repos(items, project, [args.value], args.quote)
        item = items[project]
    if not added:
        return f"unchanged: {project} already lists {args.value}"
    return f"ok: {project} [{item['state']}]{project_repos_text(item)}"


def project_remove_repo(args: argparse.Namespace) -> str:
    if not args.value:
        raise LedgerError("usage: bosun ledger project remove-repo <project> <owner/repo>")
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        project = projects.find(items, args.name or "")
        item = items[project]
        kept = [r for r in projects.repos(item) if r.casefold() != args.value.casefold()]
        if len(kept) == len(projects.repos(item)):
            return f"unchanged: {project} does not list {args.value}"
        item["fields"]["repos"] = kept
        record(item, "updated", f"repo removed: {args.value}")
    return f"ok: {project} [{item['state']}]{project_repos_text(item)}"


def project_set_state(args: argparse.Namespace) -> str:
    """Activate, pause, archive or reopen a project; active only by my yes (my_yes)."""
    if not args.value or not args.note:
        raise LedgerError(
            "usage: bosun ledger project set-state <project> proposed|active|paused|archived --note '<why>' "
            "[--quote '<my words>']"
        )
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        return set_project_state(
            items, projects.find(items, args.name or ""), args.value, args.note, args.quote
        )


def set_project_state(items: dict[str, Item], project: str, state: str, note: str, quote: str | None) -> str:
    item = items[project]
    current = item["state"]
    if state == current:
        return f"unchanged: {project} already {current}"
    projects.check_transition(item, state)
    if state in projects.COUNTING:
        for repo in projects.repos(item):
            projects.check_claim(items, project, repo)
    yes: dict[str, Any] = {}
    if projects.needs_my_yes(item, state):
        yes = {**my_yes(quote, f"making {project} active"), "repos": projects.repos(item)}
    item["state"] = state
    record(item, "transition", note, **{"from": current, "to": state}, **yes)
    return f"ok: {project} {current} -> {state}"


def project_alias(args: argparse.Namespace) -> str:
    if not args.value:
        raise LedgerError("usage: bosun ledger project alias <project> <alias> [--remove]")
    with locked_ledger(write=True) as ledger:
        items = ledger["items"]
        project = projects.find(items, args.name or "")
        item = items[project]
        if args.remove:
            kept = [a for a in projects.aliases(item) if a.casefold() != args.value.casefold()]
            if len(kept) == len(projects.aliases(item)):
                return f"unchanged: {project} has no alias {args.value!r}"
            item["fields"]["aliases"] = kept
            record(item, "updated", f"alias removed: {args.value}")
            return f"ok: {project} no longer answers to {args.value!r}"
        if not add_project_aliases(items, project, [args.value]):
            return f"unchanged: {project} already answers to {args.value!r}"
    return f"ok: {project} also answers to {args.value!r}"


def project_counts(resolver: projects.Resolver, project: str) -> str:
    members = resolver.members(project)
    return f"{len(members)} item(s), {open_count(resolver.items, members)} open"


def project_list(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
        resolver = project_resolver(items)
    lines = [
        f"{p}  [{item['state']}] {item['title']} | {project_counts(resolver, p)}{project_repos_text(item)}"
        for p, item in sorted(projects.projects(items).items())
        if args.all or item["state"] != projects.ARCHIVED
    ]
    unassigned = resolver.unassigned()
    lines.append(f"unassigned: {len(unassigned)} item(s), {open_count(items, unassigned)} open")
    return "\n".join(lines)


def project_show(args: argparse.Namespace) -> str:
    with locked_ledger(write=False) as ledger:
        items = ledger["items"]
        project = projects.find(items, args.name or "")
        resolver = project_resolver(items)
    item = items[project]
    shown = [
        f"{k}: {', '.join(v) if isinstance(v, list) else v}" for k, v in sorted(item["fields"].items()) if v
    ]
    by_basis: dict[str, int] = {}
    for member in resolver.members(project):
        basis = resolver.resolve(member).basis
        by_basis[basis] = by_basis.get(basis, 0) + 1
    how = ", ".join(f"{basis} {n}" for basis, n in sorted(by_basis.items()))
    return "\n".join(
        [
            f"{project}  [{item['state']}] {item['title']}",
            *(f"  {line}" for line in shown),
            f"  items: {project_counts(resolver, project)}{' (' + how + ')' if how else ''}",
        ]
    )


PROJECT_ACTIONS: dict[str, Callable[[argparse.Namespace], str]] = {
    "add": project_add,
    "list": project_list,
    "show": project_show,
    "set-state": project_set_state,
    "alias": project_alias,
    "add-repo": project_add_repo,
    "remove-repo": project_remove_repo,
}


def cmd_project(args: argparse.Namespace) -> str:
    if args.action != "list" and not args.name:
        raise LedgerError(f"usage: bosun ledger project {args.action} <project> ...")
    return PROJECT_ACTIONS[args.action](args)


def project_filter(items: dict[str, Item], name: str | None) -> Callable[[str], bool]:
    """`list --project`: items resolved into the project; 'unassigned': in none (projects are in none)."""
    if not name:
        return lambda _item_id: True
    resolver = project_resolver(items)
    wanted = projects.UNASSIGNED_NAME if name == projects.UNASSIGNED_NAME else projects.find(items, name)
    return lambda item_id: (
        not projects.is_project(items[item_id]) and projects.matches(resolver.resolve(item_id), wanted)
    )


def project_view(items: dict[str, Item], index: Index, item_id: str) -> dict[str, Any]:
    """`show`: the item's project and how it was found (none for a project itself)."""
    if items[item_id]["kind"] == PROJECT_KIND:
        return {}
    return project_resolver(items, index).resolve(item_id).as_dict()


def cmd_assign(args: argparse.Namespace) -> str:
    """Turn epic and rule resolutions into explicit part_of links on the topmost items (dry run
    unless --apply); uncertain cases are printed as proposals, never applied."""
    if args.apply and args.dry_run:
        raise LedgerError("give --dry-run or --apply, not both")
    with locked_ledger(write=args.apply) as ledger:
        items = ledger["items"]
        only = workstreams.family(items, workstreams.find(items, args.ws)) if args.ws else None
        changes, uncertain = workstreams.assign_plan(resolver_for(items), only)
        applied = [change for change in changes if args.apply and apply_assignment(items, change)]
    return "\n".join(assign_lines(changes, uncertain, len(applied) if args.apply else None))


def assign_lines(
    changes: list[workstreams.Change], uncertain: list[workstreams.Finding], applied: int | None
) -> list[str]:
    """What `assign` did or would do (<applied>: None for a dry run), and what it proposes."""
    verb = "would assign" if applied is None else "assigned"
    lines = [f"{verb}: {change.line()}" for change in changes]
    lines += [f"propose: {finding.item}: {finding.message}" for finding in uncertain]
    tail = (
        "dry run: nothing written (--apply records them)"
        if applied is None
        else f"{applied} link(s) recorded"
    )
    return [*lines, f"({len(changes)} change(s), {len(uncertain)} proposal(s); {tail})"]


def apply_assignment(items: dict[str, Item], change: workstreams.Change) -> bool:
    try:
        return add_checked_link(
            items,
            Link(change.item, lineage.PART_OF, change.ws, at=now()),
            f"assigned: {change.basis}: {change.why}",
        )
    except LineageError as exc:
        print(f"ledger: skipped {change.item}: {exc}", file=sys.stderr)
        return False


def summary_since(value: str | None) -> datetime:
    """--since: a date (local midnight), an ISO time, HH:MM today; default: this week's Monday."""
    local_now = datetime.now().astimezone()
    if not value:
        return ws_summary.week_start(local_now)
    try:
        day = date.fromisoformat(value.strip())
    except ValueError:
        return parse_since(value)
    return datetime(day.year, day.month, day.day, tzinfo=local_now.tzinfo)


def cmd_summary(args: argparse.Namespace) -> str:
    since = summary_since(args.since)
    with locked_ledger(write=False) as ledger:
        resolver = resolver_for(ledger["items"])
        if args.ws and args.ws != workstreams.UNASSIGNED_NAME:
            found = [
                ws_summary.workstream_summary(
                    resolver, workstreams.find(resolver.items, args.ws), since, is_open
                )
            ]
        elif args.ws:
            found = [ws_summary.unassigned_summary(resolver, since, is_open)]
        else:
            found = ws_summary.all_summaries(resolver, since, is_open)
    return ws_summary.render_all(found, args.markdown)


def project_findings(items: dict[str, Item]) -> list[workstreams.Finding]:
    """The projects' lint (projects.lint), as workstreams' findings so both print alike."""
    found = projects.lint(project_resolver(items))
    return [workstreams.Finding(code, workstreams.WARN, item, message) for code, item, message in found]


def cmd_lint(args: argparse.Namespace) -> tuple[str, int]:
    """What is doubtful in the ledger's workstreams (findings; proposals never applied)."""
    with locked_ledger(write=False) as ledger:
        resolver = resolver_for(ledger["items"])
        findings = workstreams.lint(resolver, is_open, datetime.now(UTC))
        findings += project_findings(ledger["items"])
    code = 1 if args.strict and findings else 0
    if args.json:
        return json.dumps([f.as_dict() for f in findings], indent=2), code
    return "\n".join(f.line() for f in findings) or "(no findings)", code


# validate's findings have one shape, severity and line for both stores (lib/validation.py); the
# rule findings, and how the rebuild and ledger.json are compared, are the ledger's own.


def kind_states(kind: str) -> set[str]:
    spec = KINDS[kind]
    transitions = spec["transitions"]
    return {
        spec["initial"],
        escape_state(kind),
        *transitions,
        *(target for targets in transitions.values() for target in targets),
    }


def state_findings(item_id: str, item: Item) -> list[Finding]:
    kind, state = item.get("kind"), item.get("state")
    if kind not in KINDS:
        return [finding("state", f"its kind {kind!r} is not a kind of this version", item_id)]
    if state not in kind_states(kind):
        return [finding("state", f"state {state!r} is not a state of {kind}", item_id, "state")]
    return []


def link_entries(item: Item) -> list[Any]:
    links = item.get("links")
    if isinstance(links, list):
        return links
    return [links] if links else []


def is_stored_link(entry: Any) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("rel"), str) and isinstance(entry.get("id"), str)


def stored_links(item_id: str, item: Item) -> list[Link]:
    return [
        Link(item_id, entry["rel"], entry["id"], str(entry.get("via", "")), str(entry.get("at", "")))
        for entry in link_entries(item)
        if is_stored_link(entry)
    ]


def malformed_link_findings(item_id: str, item: Item) -> list[Finding]:
    """Each stored link without its relation or other end (written by hand, or damaged)."""
    return [
        finding(
            "link",
            f"a stored link that is not a link (it needs a rel and an id): {entry!r}",
            item_id,
            "links",
        )
        for entry in link_entries(item)
        if not is_stored_link(entry)
    ]


def well_formed(items: lineage.Items) -> lineage.Items:
    """<items> as the link rules can read them (they walk every item's links): each stored link
    that is not one left out, as it is a finding of its own."""
    return {
        item_id: item
        if all(map(is_stored_link, link_entries(item)))
        else {**item, "links": [entry for entry in link_entries(item) if is_stored_link(entry)]}
        for item_id, item in items.items()
    }


def link_finding(items: lineage.Items, item: Item, links: list[Link], link: Link) -> Finding | None:
    """Why lineage would refuse <link> as if it were being added now (every entry for the same
    relation and target left out, so two Macs' copies count once), or None."""
    others = [entry for entry in links if (entry.rel, entry.target) != (link.rel, link.target)]
    # another part_of is reported once, by link_findings, not as a refusal of each of them
    rest = [entry for entry in others if not (link.rel == lineage.PART_OF and entry.rel == lineage.PART_OF)]
    trial = {**items, link.source: {**item, "links": [{"rel": e.rel, "id": e.target} for e in rest]}}
    problem = link_problem(trial, link)
    if not problem:
        return None
    if link.target in items:
        return finding("link", problem, link.source, "links")
    # A prune from before it kept lineage whole (kept_by_prune) left links like this.
    unlink = f"bosun ledger unlink '{link.source}' {link.rel} '{link.target}'"
    return finding(
        "link-target",
        f"{problem}. A link to an item that is gone: clear it with {unlink}",
        link.source,
        "links",
    )


def link_findings(items: lineage.Items, item_id: str, item: Item) -> list[Finding]:
    """What lineage would refuse about each link <item> stores. More than one part_of, counted by
    distinct targets, is one finding."""
    links = stored_links(item_id, item)
    parts = sorted({link.target for link in links if link.rel == lineage.PART_OF})
    many = len(parts) > 1
    found = [finding("part_of", f"part_of {', '.join(parts)}: an item has one workstream", item_id, "links")]
    checked = (link_finding(items, item, links, link) for link in links)
    return [*found[: int(many)], *(f for f in checked if f)]


def rule_findings(ledger: Ledger) -> list[Finding]:
    items = well_formed(ledger["items"])
    return [
        found
        for item_id, item in sorted(items.items())
        for found in (
            *state_findings(item_id, item),
            *malformed_link_findings(item_id, ledger["items"][item_id]),
            *link_findings(items, item_id, item),
        )
    ] + [
        validation.finding(code, message, item_id) for code, item_id, message in projects.yes_findings(items)
    ]


COMPARED = ("items", "sources", "runs", ledger_changes.SAID)


def compare_findings(rebuilt_ledger: Ledger, saved: Ledger) -> list[Finding]:
    """Where the journal's rebuild and ledger.json (both at the same position) differ: each item
    by its first differing path, the other sections as a whole."""
    found: list[Finding] = []
    for section in COMPARED:
        left, right = rebuilt_ledger.get(section, {}), saved.get(section, {})
        if section == "items":
            found += differing(left, right, LEDGER_FILE)
            continue
        path = first_difference(left, right)
        if path is not None:
            detail = f"the rebuild and ledger.json differ in {section}"
            found.append(finding("differs", detail, "", "/".join([section, *path])))
    return found


EDITED = (
    "ledger.json was changed outside its journal (by hand, or by a bosun that does not journal); "
    "the next write adopts it"
)


def journal_findings(saved: Ledger, journal_dir: Path) -> list[Finding]:
    """The journal in <journal_dir> against ledger.json as saved (validation.journal_findings): its
    damage, the conflicts of its rebuild, an outside edit, and, at the same position, each item that
    differs (unless ledger.json was edited outside the journal: the next write adopts the
    difference)."""
    try:
        journal = journal_at(journal_dir)
        changes, position, written = journal.changes(), journal.position(), journal.written()
    except JournalError as exc:
        return [validation.damage_finding(exc)]
    result = ledger_changes.rebuild(changes, RULES)
    against = validation.Against(
        file_name=LEDGER_FILE,
        position=position,
        saved=saved_position(saved),
        written=written,
        conflicts=result.conflicts,
        pending=[],
        has_records=has_records(saved),
        edited=edited_outside(saved),
        edited_detail=EDITED,
        differences=lambda: compare_findings(result.ledger, saved),
    )
    return validation.journal_findings(against)


def validate_unlocked(state_dir: Path, *, journal: bool = True) -> list[Finding]:
    """What `ledger validate --journal` finds in the ledger in <state_dir> (without <journal>, what
    `ledger validate` finds): every rule, and the journal against ledger.json. It reads the folder
    it is given, not the configured one, takes no lock and writes nothing: the caller holds the
    lock, or the folder is a copy no one else writes (an update's rehearsal). Under a lock its own
    process holds, a lock of its own would wait for ever (flock is per open file)."""
    files = Store(state_dir=state_dir)
    saved = load_at(state_dir)
    found = rule_findings(saved)
    if journal:
        found += journal_findings(saved, files.journal_dir)
    return found


def cmd_validate(args: argparse.Namespace) -> tuple[str, int]:
    """Check the ledger against every rule; with --journal, the journal too, under the shared lock.
    Exit 1 on findings (a note aside); --json carries each finding's severity and line (bosun
    doctor prints it)."""
    with store_lock(fcntl.LOCK_SH):
        found = validate_unlocked(STORE.state_dir, journal=args.journal)
    return validation.report(found, args.json, "ledger is valid")


Handler = Callable[[argparse.Namespace], "str | tuple[str, int]"]
Arguments = list[tuple[tuple[str, ...], dict[str, Any]]]
REACH_OUT_ARGUMENTS: Arguments = [
    (("parent",), {"nargs": "?"}),
    (("--channel",), {"choices": tuple(CHANNELS), "default": "slack"}),
    (("--to",), {"required": True}),
    (("--purpose",), {"choices": PURPOSES, "default": "question"}),
    (("--subject", "--question"), {"dest": "subject", "required": True}),
    (("--option",), {"action": "append"}),
    (("--details",), {}),
    (("--expect-by",), {}),
]
# subcommand -> (handler, arguments as (flags, add_argument options))
COMMANDS: dict[str, tuple[Handler, Arguments]] = {
    "list": (
        cmd_list,
        [
            (("--open",), {"action": "store_true"}),
            (("--kind",), {}),
            (("--proposals",), {"action": "store_true"}),
            (("--ws",), {}),
            (("--project",), {}),
        ],
    ),
    "show": (cmd_show, [(("id",), {})]),
    "upsert": (
        cmd_upsert,
        [
            (("id",), {}),
            (("--kind",), {}),
            (("--title",), {}),
            (("--url",), {}),
            (("--field",), {"action": "append"}),
        ],
    ),
    "transition": (
        cmd_transition,
        [
            (("id",), {}),
            (("state",), {}),
            (("--note",), {"required": True}),
            (("--evidence",), {}),
            (("--field",), {"action": "append"}),
            (
                ("--force-open-outreach", "--force-blocked"),
                {"action": "store_true", "dest": "force_open_outreach"},
            ),
        ],
    ),
    "note": (cmd_note, [(("id",), {}), (("text",), {})]),
    "reply": (cmd_reply, [(("id",), {}), (("text",), {})]),
    "report": (
        cmd_report,
        [
            (("id",), {}),
            (("--summary",), {"required": True}),
            (("--result",), {"action": "append"}),
            (("--open",), {}),
            (("--ci",), {"choices": CI_STATES}),
            (("--state",), {}),
            (("--evidence",), {}),
            (("--field",), {"action": "append"}),
            (
                ("--force-open-outreach", "--force-blocked"),
                {"action": "store_true", "dest": "force_open_outreach"},
            ),
        ],
    ),
    "reports": (cmd_reports, [(("--since",), {})]),
    "keep-findings": (cmd_keep_findings, []),
    "delegation": (cmd_delegation, [(("id",), {}), (("--follow-produces",), {"action": "store_true"})]),
    "said": (
        cmd_said,
        [(("id",), {"nargs": "?"}), (("--since",), {}), (("--window",), {})],
    ),
    "working": (cmd_working, [(("id",), {}), (("--window",), {}), (("--note",), {})]),
    "idle": (cmd_idle, [(("id",), {}), (("--note",), {})]),
    "record-delegation": (
        cmd_record_delegation,
        [
            (("id",), {}),
            (("--window",), {"required": True}),
            (("--task",), {"required": True}),
            (("--ask",), {"default": ""}),
            (("--link",), {}),
            (("--requester",), {}),
            (("--details",), {}),
        ],
    ),
    "record-update": (cmd_record_update, [(("id",), {}), (("--text",), {"required": True})]),
    "record-move": (
        cmd_record_move,
        [
            (("id",), {}),
            (("--window",), {"required": True}),
            (("--text",), {"required": True}),
            (("--notified",), {"action": "store_true"}),
        ],
    ),
    "propose": (
        cmd_propose,
        [
            (("id",), {}),
            (("action",), {"nargs": "?"}),
            (("--send",), {"choices": (approvals.SLACK,)}),
            (("--channel",), {}),
            (("--thread",), {}),
            (("--text",), {}),
            (("--run",), {}),
            (("--tool",), {}),
            (("--args-json",), {}),
            (("--recap",), {}),
            (("--needs-unlocked-mac",), {"action": "store_true"}),
        ],
    ),
    "approve": (cmd_approve, [(("id",), {}), (("--quote",), {}), (("--once",), {}), (("--met",), {})]),
    "approvals": (cmd_approvals, [(("--since",), {}), (("--auto",), {"action": "store_true"})]),
    "pre-approve": (
        cmd_pre_approve,
        [
            (("ids",), {"nargs": "+", "metavar": "id"}),
            (("--quote",), {}),
            (("--action",), {"type": ahead_actions}),
            (("--until",), {}),
            (("--runs",), {"type": int}),
            (("--revoke",), {"action": "store_true"}),
            (("--offer",), {"action": "store_true"}),
            (("--note",), {"default": ""}),
        ],
    ),
    "pre-approvals": (cmd_pre_approvals, []),
    "resolve": (
        cmd_resolve,
        [(("id",), {}), (("outcome",), {"choices": PROPOSAL_OUTCOMES}), (("--note",), {"default": ""})],
    ),
    "resolve-carried-out": (
        cmd_resolve_carried_out,
        [(("--dry-run",), {"action": "store_true"}), (("--transcript",), {"action": "append"})],
    ),
    "reach-out": (cmd_reach_out, REACH_OUT_ARGUMENTS),
    # The same command, for prompts that read "ask Dana ...".
    "ask": (cmd_reach_out, REACH_OUT_ARGUMENTS),
    "sent": (
        cmd_sent,
        [
            (("ids",), {"nargs": "+", "metavar": "id"}),
            (("--ref",), {"required": True}),
            (("--channel",), {"choices": tuple(CHANNELS)}),
            (("--note",), {"default": ""}),
            (("--at",), {}),
        ],
    ),
    "replied": (
        cmd_replied,
        [
            (("id",), {}),
            (("--evidence",), {"required": True}),
            (("--summary",), {"required": True}),
            (("--at",), {}),
        ],
    ),
    "outreach": (cmd_outreach, [(("--open",), {"action": "store_true"}), (("--parent",), {})]),
    "decide": (
        cmd_decide,
        [
            (("parent",), {"nargs": "?"}),
            (("--subject", "--question"), {"dest": "subject", "required": True}),
            (("--option",), {"action": "append"}),
            (("--recommend",), {}),
            (("--details",), {}),
            (("--another",), {"action": "store_true"}),
        ],
    ),
    "decided": (
        cmd_decided,
        [(("id",), {}), (("--choice",), {"required": True}), (("--evidence",), {"required": True})],
    ),
    "decisions": (cmd_decisions, [(("--all",), {"action": "store_true"}), (("--parent",), {})]),
    "in-flight": (cmd_in_flight, [(("window",), {})]),
    "compact-context": (
        cmd_compact_context,
        [
            (("--window",), {"default": ""}),
            (("--orchestrator",), {"action": "store_true"}),
            (("--max-chars",), {"type": int, "default": compact_context.DEFAULT_MAX_CHARS}),
        ],
    ),
    "mark-run": (cmd_mark_run, [(("name",), {})]),
    "seen": (cmd_seen, [(("key",), {})]),
    "record-source": (
        cmd_record_source,
        [
            (("key",), {}),
            (("--class",), {"dest": "cls", "required": True, "choices": SOURCE_CLASSES}),
            (("--item",), {}),
        ],
    ),
    "spawn": (
        cmd_spawn,
        [
            (("source",), {"nargs": "?"}),
            (("--title",), {"required": True}),
            (("--ask",), {"required": True}),
            (("--via",), {}),
            (("--requester",), {}),
            (("--repo",), {}),
            (("--area",), {}),
            (("--done-when",), {}),
            (("--blocks",), {"action": "store_true"}),
        ],
    ),
    "link": (
        cmd_link,
        [
            (("id",), {}),
            (("rel",), {}),
            (("other",), {}),
            (("--via",), {}),
            (("--move",), {"action": "store_true"}),
        ],
    ),
    "unlink": (cmd_unlink, [(("id",), {}), (("rel",), {}), (("other",), {})]),
    "fold": (
        cmd_fold,
        [
            (("id",), {}),
            (("--into",), {"required": True}),
            (("--note",), {"default": ""}),
            (("--force-closed-target",), {"action": "store_true"}),
            (
                ("--force-open-outreach", "--force-blocked"),
                {"action": "store_true", "dest": "force_open_outreach"},
            ),
        ],
    ),
    "tree": (cmd_tree, [(("id",), {})]),
    "migrate-links": (cmd_migrate_links, [(("--dry-run",), {"action": "store_true"})]),
    "ticket-sync": (
        cmd_ticket_sync,
        [
            (("id",), {}),
            (("--status",), {"required": True}),
            (("--category",), {}),
            (("--title",), {}),
            (("--url",), {}),
            (("--assignee",), {}),
            (("--parent", "--epic"), {"dest": "parent"}),
        ],
    ),
    "tickets": (
        cmd_tickets,
        [(("--all",), {"action": "store_true"}), (("--mismatch",), {"action": "store_true"})],
    ),
    "project": (
        cmd_project,
        [
            (("action",), {"choices": tuple(PROJECT_ACTIONS)}),
            (("name",), {"nargs": "?"}),
            (("value",), {"nargs": "?"}),
            (("--title",), {}),
            (("--repo",), {"action": "append"}),
            (("--area",), {}),
            (("--alias",), {"action": "append"}),
            (("--note",), {}),
            (("--quote",), {}),
            (("--remove",), {"action": "store_true"}),
            (("--all",), {"action": "store_true"}),
            (("--active",), {"action": "store_true"}),
        ],
    ),
    "ws": (
        cmd_ws,
        [
            (("action",), {"choices": tuple(WS_ACTIONS)}),
            (("name",), {"nargs": "?"}),
            (("value",), {"nargs": "?"}),
            (("--title",), {}),
            (("--epic",), {}),
            (("--channel",), {"action": "append"}),
            (("--repo",), {"action": "append"}),
            (("--started",), {}),
            (("--ended",), {}),
            (("--target",), {}),
            (("--area",), {}),
            (("--parent",), {}),
            (("--alias",), {"action": "append"}),
            (("--note",), {}),
            (("--remove",), {"action": "store_true"}),
            (("--all",), {"action": "store_true"}),
        ],
    ),
    "assign": (
        cmd_assign,
        [
            (("--dry-run",), {"action": "store_true"}),
            (("--apply",), {"action": "store_true"}),
            (("--ws",), {}),
        ],
    ),
    "summary": (
        cmd_summary,
        [
            (("--ws",), {}),
            (("--all",), {"action": "store_true"}),
            (("--since",), {}),
            (("--markdown",), {"action": "store_true"}),
        ],
    ),
    "lint": (
        cmd_lint,
        [(("--json",), {"action": "store_true"}), (("--strict",), {"action": "store_true"})],
    ),
    "validate": (
        cmd_validate,
        [(("--journal",), {"action": "store_true"}), (("--json",), {"action": "store_true"})],
    ),
    "kinds": (cmd_kinds, []),
    "prune": (cmd_prune, [(("--days",), {"type": int, "default": DEFAULT_PRUNE_DAYS})]),
    "render": (cmd_render, []),
    "diff": (cmd_diff, [(("before",), {})]),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bosun ledger", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, (handler, arguments) in COMMANDS.items():
        command = sub.add_parser(name)
        for flags, options in arguments:
            command.add_argument(*flags, **options)
        command.set_defaults(func=handler)
    return parser


def configure_from_environment(command: str = "") -> None:
    """The settings `bosun ledger` passes (load_config does not export them); <command> names
    the writes in the journal."""
    configure(
        os.environ["BOSUN_STATE_DIR"],
        os.environ.get("BOSUN_REPO_MASK", ""),
        os.environ.get("BOSUN_TICKET_STATUS_MAP", ""),
        hours_setting("BOSUN_TICKET_STALE_HOURS", DEFAULT_TICKET_STALE_HOURS),
        events_enabled=os.environ.get("BOSUN_EVENTS_ENABLED") == "1",
        caller_window=os.environ.get("BOSUN_CALLER_WINDOW", ""),
    )
    configure_command(command)
    configure_site(os.environ.get("BOSUN_CONFIG_DIR") or None)
    configure_tickets(os.environ.get(tickets.OWNED_SETTING, ""), os.environ.get("BOSUN_ORCHESTRATOR_DIR", ""))
    configure_approvals(os.environ.get("BOSUN_ORCHESTRATOR", ""), os.environ.get("BOSUN_DRAIN_PROMPT", ""))
    configure_scan(
        hours_setting("BOSUN_SLACK_LOOKBACK_HOURS", DEFAULT_LOOKBACK_HOURS),
        hours_setting("BOSUN_SLACK_MAX_LOOKBACK_HOURS", DEFAULT_MAX_LOOKBACK_HOURS),
    )


def hours_setting(name: str, default: float) -> float:
    value = os.environ.get(name) or str(default)
    try:
        return float(value)
    except ValueError as exc:
        raise LedgerError(f"{name} must be a number of hours, not {value!r}") from exc


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not os.environ.get("BOSUN_STATE_DIR"):
        print("ledger: BOSUN_STATE_DIR is not set; run it as `bosun ledger`", file=sys.stderr)
        return 2
    handler: Handler = args.func
    try:
        configure_from_environment(command=f"ledger {args.command}")
        result = handler(args)
    except (LedgerError, LineageError, TicketError, WorkstreamError, ProjectError) as exc:
        print(f"ledger: {exc}", file=sys.stderr)
        return 1
    output, code = result if isinstance(result, tuple) else (result, 0)
    if output:
        print(output)
    return code


if __name__ == "__main__":
    sys.exit(update_gate.guarded("ledger", main, sys.argv[1:]))
