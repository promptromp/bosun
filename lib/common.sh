# shellcheck shell=bash
# Settings defined here are used by the scripts that source this file.
# shellcheck disable=SC2034
# Shared helpers for every bosun command. Source this file; do not execute it.

BOSUN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOSUN="$BOSUN_ROOT/bin/bosun"
# Two paths (lib/install_paths.py): this process runs its own folder, BOSUN_ROOT. What outlives it
# (hook commands, the launch command, plists, the link in ~/.local/bin) names the install link,
# BOSUN_INSTALL, which an update points at a newer version. In a checkout they are the same.
# A version is a folder in <install>-versions, beside the bare repository (bosun.git) it is a
# worktree of; a checkout in a folder that is only named so is none.
BOSUN_INSTALL="$BOSUN_ROOT"
bosun_versions="$(dirname "$BOSUN_ROOT")"
case "${bosun_versions##*/}" in
  ?*-versions) if [ -d "$bosun_versions/bosun.git" ]; then BOSUN_INSTALL="${bosun_versions%-versions}"; fi ;;
esac
unset bosun_versions
BOSUN_CMD="$BOSUN_INSTALL/bin/bosun"

# launchd starts jobs with a bare PATH; make the usual tool locations visible.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.rbenv/shims:$HOME/.rbenv/bin:/usr/bin:/bin:/usr/sbin:/sbin${PATH:+:$PATH}"
export LANG="${LANG:-en_US.UTF-8}"

# Defaults. Every value can be overridden in $BOSUN_CONFIG_DIR/bosun.env,
# and an BOSUN_* variable already set in the environment beats both.
set_harness_defaults() {
  BOSUN_HARNESS="claude"
  BOSUN_CLAUDE_BIN="claude"
  BOSUN_CODEX_BIN="codex"
  BOSUN_CODEX_FLAGS="--no-daemon --approve-for-me"
  BOSUN_CODEX_MODEL=""
  BOSUN_AGY_BIN="agy"
  BOSUN_AGY_FLAGS=""
  BOSUN_AGY_MODEL=""
  # The priority (nice, 0 to 20) a repo window's agent runs at, and with it all it starts (tests, builds), so that
  # their parallel runs never starve the Mac: under load, your apps and the orchestrator come first. 0: normal
  # priority, as before. Read at launch (restart a window).
  BOSUN_WINDOW_NICE="10"
  # 1: before a window starts, bosun launch takes macOS's download mark off its agent's own programs where codesign
  # confirms Apple notarized them for the agent's team (a Homebrew cask marks them, and macOS then holds their first
  # launch from a window for a prompt nobody answers: Codex's programs, Claude Code). 0: leave the marks; bosun
  # doctor warns.
  BOSUN_CLEAR_DOWNLOAD_MARKS="1"
  # 1: before a repo window starts, bosun launch fetches its checkout's default branch and fast-forwards the
  # checkout to it, when it is on that branch with no changes in tracked files and is not where bosun runs from
  # (lib/window_checkout.py): the window reads CLAUDE.md and its project settings from there. 0: leave checkouts
  # as they are; bosun doctor warns of one behind. A sessions.yml entry's `fast_forward` wins for its window.
  BOSUN_FAST_FORWARD_CHECKOUTS="1"
}

# What each window may reach (docs/configuration.md, "Connectors"): a comma-separated list of MCP servers and
# connectors, by the name `claude mcp list` shows (claude.ai Acme Mail, plugin:acme-tracker:tracker,
# acme-local) or a URL pattern (https://mcp.example.com/*). Empty: none; all: no limit. Read at launch.
set_connector_defaults() {
  # Every repo window's; a sessions.yml entry's `connectors` wins for its window.
  BOSUN_CONNECTORS=""
  # The orchestrator's (and `bosun chores --dry-run`'s): the work ones it needs, such as Slack and a tracker.
  BOSUN_ORCHESTRATOR_CONNECTORS=""
  # Which of my own Claude Code plugins (enabledPlugins in my settings and a repo's) each window loads: a
  # comma-separated list of plugin ids (acme-helper@acme-market) or bare names (any marketplace). Empty: none;
  # all: every one, as without bosun. A plugin whose server a window's connectors name stays on. bosun's own
  # orchestrator plugin always loads. Every repo window's; a sessions.yml entry's `plugins` wins for its window.
  BOSUN_PLUGINS="all"
  # The orchestrator's (and `bosun chores --dry-run`'s): a plugin's hooks, skills and commands can stop an
  # unattended run at a question, so none by default.
  BOSUN_ORCHESTRATOR_PLUGINS=""
  # The families of relaxed commands (lib/relaxed.py) every agy window's hook approves without asking: a
  # comma-separated list of names (aws-read, aws-spot), each optionally pinned to an AWS profile
  # (aws-spot@<profile>). Empty: none. A sessions.yml entry's `relaxed` wins for its window. Only I set it.
  BOSUN_RELAXED=""
}

set_update_defaults() {
  # What `bosun update` follows: releases (the newest dated tag, v<YYYY.MM.DD>) or main (the head of the
  # branch, for developers). Anything else makes the update refuse.
  BOSUN_UPDATE_CHANNEL="releases"
  # The morning run leaves the session alone if you typed in an attached tmux client this recently; check-ins and
  # events wait while you typed in the orchestrator's window this recently (not in any other window).
  BOSUN_ACTIVE_CLIENT_MINUTES="10"
}

set_schedule_defaults() {
  BOSUN_DAYS="MTWRF"
  BOSUN_START_TIME="08:00"
  BOSUN_WAKE_DELAY_MINUTES="1"
  # 1: the Mac's repeating wake (pmset) is bosun's to set, and `bosun doctor` fails while it is not; 0: bosun sets
  # none (said no to in `bosun init`, or another app's repeating wake stays: pmset keeps one), and doctor says so.
  BOSUN_WAKE="1"
  BOSUN_AWAKE_UNTIL="20:00"
  BOSUN_LAUNCHD_LABEL="com.bosun.morning"
}

set_defaults() {
  BOSUN_CONFIG_DIR="${BOSUN_CONFIG_DIR:-$HOME/.config/bosun}"
  BOSUN_SESSION_NAME="bosun"
  BOSUN_SESSIONS_FILE="$BOSUN_CONFIG_DIR/sessions.yml"
  BOSUN_SETUP_FILE="$BOSUN_CONFIG_DIR/setup.sh"
  BOSUN_STATE_DIR="$HOME/.local/state/bosun"
  BOSUN_LOG_DIR="$BOSUN_STATE_DIR/logs"
  # tmux server (socket name) for the session. A dedicated server keeps it apart from other tmux
  # sessions: windows inherit the environment of whatever started the server, and other tools can
  # kill a shared server. Empty: the default server. Attach with `bosun attach`.
  BOSUN_TMUX_SOCKET="bosun"

  set_schedule_defaults

  BOSUN_NETWORK_PROBE_URL="https://www.apple.com/library/test/success.html"
  BOSUN_NETWORK_TIMEOUT="120"
  BOSUN_LOGIN_TIMEOUT="300"
  # An AWS SSO login still waiting for its browser approval after this many seconds alerts you
  # (`bosun alert`); one the browser approves on its own finishes well before.
  BOSUN_AWS_SSO_ALERT_AFTER="60"
  BOSUN_START_TIMEOUT="30"
  # Let `bosun send --new|--start` trust a repo's folder for Claude Code (see `bosun trust`)
  # when the repo is inside BOSUN_REPO_MASK. 0: fail instead and ask you to trust it.
  BOSUN_TRUST_MASKED_REPOS="1"

  BOSUN_ON_EXISTING="refresh"
  BOSUN_RESTART_MIN_IDLE_SECONDS="120"
  # With BOSUN_FRESH_CONVERSATIONS=1, refresh starts a fresh conversation for a repo window
  # that is idle, holds nothing in flight, and whose conversation grew past this many tokens (each
  # prompt re-reads all of it). The ledger and its memory carry what it needs.
  BOSUN_FRESH_CONVERSATIONS="0"
  BOSUN_FRESH_CONTEXT_TOKENS="200000"
  # Claude Code compacts a conversation by itself once its context passes this many tokens
  # (`claude --autocompact`, 100000 to 1000000, or auto), mid-task, keeping a summary. Every prompt
  # re-reads the whole conversation, so a window left to grow to 300k-900k tokens costs that much
  # per turn; fresh conversations above only start at the next refresh. A sessions.yml entry can set
  # its own `autocompact`. Empty or 0: Claude Code's own default. Read at launch (restart a window).
  BOSUN_AUTOCOMPACT_TOKENS="300000"
  BOSUN_ORCHESTRATOR_AUTOCOMPACT_TOKENS="300000"
  # After a compaction a SessionStart hook adds back, in at most this many characters, the ledger
  # items the window holds (the orchestrator: what waits for my approval). 0: no hook.
  BOSUN_COMPACT_CONTEXT="1"
  BOSUN_COMPACT_CONTEXT_MAX_CHARS="1500"
  set_harness_defaults
  set_connector_defaults
  set_update_defaults
  BOSUN_CLAUDE_FLAGS="--permission-mode auto --chrome"
  # Model and effort for the repo sessions; sessions.yml entries can override them per window.
  # Model: an alias (opus, sonnet, haiku, fable) or a full model name. Effort: low, medium, high,
  # xhigh or max. Empty: Claude Code's own default, i.e. your last /model and /effort choice.
  BOSUN_MODEL="opus"
  BOSUN_EFFORT="medium"
  # Claude Code's advisor (its /advisor): a stronger model the session consults at key moments, for every
  # Claude window (the orchestrator and the repo windows; their subagents inherit it). An alias (fable, opus,
  # sonnet) or a full model name: on, with that model. off: off in bosun's windows. Empty: Claude Code's own
  # choice (your /advisor, saved in ~/.claude/settings.json), which may be an advisor too. Its effort cannot
  # be set. Read at launch (restart a window). lib/launch/claude.sh's advisor_settings.
  BOSUN_ADVISOR_MODEL=""
  BOSUN_DRAIN_PROMPT="Bosun resumed or restarted this session (for example after sleep, a Claude Code update or a settings change). This is not a new day or a new task. If work in this session was cut off, resume it and finish. Otherwise reply with a one-line status and stay idle for my next command."

  BOSUN_REPOS_DIR="$HOME/Development"
  # Space-separated owner/repo glob patterns the orchestrator works on; a bare owner means all of
  # its repos. Empty: every repo. Example: "my-org/*" or "my-org other-org/one-repo".
  BOSUN_REPO_MASK=""

  # Orchestrator window (empty name disables it). Its directory must be a folder Claude Code
  # already trusts, because a trust prompt would block an unattended start.
  BOSUN_ORCHESTRATOR="orchestrator"
  BOSUN_ORCHESTRATOR_DIR=""
  BOSUN_ORCHESTRATOR_FLAGS="--chrome --permission-mode auto"
  BOSUN_ORCHESTRATOR_MODEL="opus"
  BOSUN_ORCHESTRATOR_EFFORT="medium"
  BOSUN_ORCHESTRATOR_SETTINGS=""
  BOSUN_CHECKIN_MINUTES="60"
  # 1: each day's new orchestrator conversation starts with /bosun:chores morning; 0: it starts
  # idle (launch without a prompt), and the chores run only when you or a check-in ask for them.
  BOSUN_ORCHESTRATOR_MORNING_CHORES="1"
  # A check-in goes out only when something is new since the last one (lib/checkin_gate.py), or
  # after this many hours without one, so the chores still run; 0 sends every check-in.
  BOSUN_CHECKIN_MAX_QUIET_HOURS="4"
  # When a Claude window (the orchestrator: check-ins pause meanwhile) has waited this long at a
  # permission prompt, a question or a dialog of its own, the watchdog alerts you with `bosun alert`. 0: never.
  BOSUN_ALERT_WAITING_MINUTES="30"
  # Your Slack member id: alerts also DM you there (see `bosun alert --help`). Empty: macOS
  # notification only.
  BOSUN_ALERT_SLACK_USER=""
  BOSUN_ALERT_MODEL="haiku"
  # The watchdog (`bosun watchdog`, run every 5 minutes by its own launchd agent) alerts when
  # there is no morning run this many minutes after it was due (start time + wake delay).
  BOSUN_WATCHDOG_GRACE_MINUTES="15"
  # ... and when a ledger item has been delegated to a repo session for this many awake hours
  # (inside the awake window on scheduled days, so nights and weekends do not count). 0: never.
  BOSUN_WATCHDOG_DELEGATED_HOURS="8"
  # ... and when a background command has kept a Claude window in "shell" (turn over, the command
  # still running) for this many awake hours: is it still wanted? 0: never.
  BOSUN_LONG_SHELL_HOURS="4"
  set_housekeeping_defaults
  BOSUN_MY_PR_WINDOW="48h"
  BOSUN_NUDGE_AFTER_BUSINESS_DAYS="1"
  BOSUN_MAX_NUDGES="2"
  BOSUN_MAX_REVIEW_NUDGES="0"
  BOSUN_REVIEW_ESCALATE_AFTER_NUDGES="3"
  set_feature_defaults

  BOSUN_AWS_BIN="aws"
  BOSUN_LAUNCH_DRY_RUN="0"
  BOSUN_SEND_DRY_RUN="0"
  BOSUN_SETUP_DRY_RUN="0"
}

# The disk and the worktrees beside the repo windows: the watchdog's disk checks and the morning's offer.
set_housekeeping_defaults() {
  # The watchdog alerts when the free space on your home folder's volume falls below this many GB (a warning),
  # and again below the second (an error), naming bosun's biggest folders. 0: never.
  BOSUN_DISK_WARN_GB="20"
  BOSUN_DISK_CRITICAL_GB="5"
  # The morning run offers, as one decision for you, to remove the repo windows' worktrees that are done
  # (`bosun worktrees`): a pull request merged or closed, nothing uncommitted, no commits past the pull
  # request, nothing running in it; and detached ones named like these globs (space-separated; `*`: any)
  # untouched for this many days whose commit is on a remote branch. Nothing goes before you answer (but see
  # _AUTO below). 0: no offer.
  BOSUN_WORKTREE_PRUNE="1"
  BOSUN_WORKTREE_PRUNE_DETACHED="testflight-* tf-*"
  BOSUN_WORKTREE_PRUNE_DETACHED_DAYS="2"
  # 1: instead of the decision, the morning run removes them itself, each checked again just before, and logs
  # each one it removed (worktrees-<date>.log). 0: it asks.
  BOSUN_WORKTREE_PRUNE_AUTO="0"
}

set_feature_defaults() {
  set_learn_defaults
  set_ticket_defaults
  set_event_defaults
  set_slack_defaults
  set_console_defaults
  set_quit_defaults
  set_app_defaults
  set_login_defaults
  set_phone_defaults
  set_impact_defaults
  set_knowledge_defaults
  set_approval_defaults
  set_reviewer_bot_defaults
  set_delivery_defaults
  set_signal_defaults
}

# Claude Code's own signals, recorded by async hooks (`bosun hook signal`, lib/signals.py;
# design: docs/design/signals.md): what a waiting window was asked, what a finished turn left
# running, a turn that failed on a usage limit. The watchdog and events read them next to the
# session records and transcripts. 0: no hooks, and readers ignore what was recorded. Read at
# launch (restart a window). Each window's file keeps its newest half past BOSUN_SIGNALS_MAX_KB.
set_signal_defaults() {
  BOSUN_HOOK_SIGNALS="1"
  BOSUN_SIGNALS_MAX_KB="256"
}

# Getting prompts to Claude windows: pasting safely, and the orchestrator being there to read them.
set_delivery_defaults() {
  # `bosun send` pastes only into a window nobody typed in (a client showing it) for this many
  # minutes and whose Claude input line is empty, waiting up to BOSUN_SEND_WAIT_SECONDS
  # (checking every BOSUN_SEND_RETRY_SECONDS), then fails so the caller can resend. After the
  # Enter it waits up to BOSUN_SEND_CONFIRM_SECONDS for Claude to take the prompt (the line
  # empties, no "Unknown command"), else it fails. 0 minutes: never wait for typing.
  BOSUN_SEND_TYPING_MINUTES="2"
  BOSUN_SEND_WAIT_SECONDS="90"
  BOSUN_SEND_RETRY_SECONDS="10"
  BOSUN_SEND_CONFIRM_SECONDS="5"
  # The watchdog also alerts when the orchestrator's Claude has not run for this many awake minutes
  # after the morning run (0: never). With BOSUN_WATCHDOG_ORCHESTRATOR_RESTART=1 it then
  # relaunches it once per outage (`bosun refresh --unless-active <orchestrator>`).
  BOSUN_WATCHDOG_ORCHESTRATOR_DOWN_MINUTES="15"
  BOSUN_WATCHDOG_ORCHESTRATOR_RESTART="1"
}

set_learn_defaults() {
  # Learning (`bosun learn`): once a day at BOSUN_LEARN_AT on BOSUN_DAYS, a headless
  # Claude reads a digest of the sessions, the ledger and the logs since the last run (at most
  # BOSUN_LEARN_HOURS back) and proposes memory notes, rules and setup changes for your
  # approval. BOSUN_LEARN_ENABLED=1 makes install.sh load its launchd agent and the watchdog
  # check it; `bosun learn` by hand works either way.
  BOSUN_LEARN_ENABLED="0"
  BOSUN_LEARN_AT="18:30"
  BOSUN_LEARN_HOURS="24"
  BOSUN_LEARN_MODEL="opus"
  BOSUN_LEARN_EFFORT="medium"
  BOSUN_LEARN_MAX_BUDGET_USD="2"
  BOSUN_LEARN_MAX_PROPOSALS="5"
  BOSUN_LEARN_MAX_EVENTS="250"
  BOSUN_LEARN_MAX_DIGEST_KB="400"
  BOSUN_LEARN_TIMEOUT_MINUTES="30"
  # Claude session ids (space-separated) learn never reads, e.g. a private conversation.
  BOSUN_LEARN_EXCLUDE_SESSIONS=""
}

set_ticket_defaults() {
  # External tickets (`bosun ledger ticket-sync`): your tracker's status names that the
  # built-in mapping does not know, as '<system>[/<project>]:<status name>=<category>' entries
  # separated by ';' (categories: todo, in-progress, in-review, done, cancelled), e.g.
  # "jira:Ready for Review=in-review; jira/EXP:On Hold=todo". And when a ticket of open work
  # counts as read too long ago (hours).
  BOSUN_TICKET_STATUS_MAP=""
  BOSUN_TICKET_STALE_HOURS="24"
  # The tracker projects you own (Jira project keys like EXP, GitHub owner/repo), separated by
  # spaces or commas. A ticket in another project is another team's to move: `ledger tickets
  # --mismatch` shows its mismatches as FYI and the console does not count them as needing you.
  # Empty: every project counts as yours.
  BOSUN_TICKET_OWNED_PROJECTS=""
}

set_event_defaults() {
  # Events (docs/design/events.md). 1: repo sessions launched from then on get a UserPromptSubmit
  # hook that records what you type there (`ledger said`); the ledger queues events (reports, what
  # you said, outreach drafts, follow-up tasks, windows waiting at a prompt); and the check-in loop
  # (restart it after changing this) pushes them to the orchestrator as one summary. A repo window
  # waiting WAITING seconds at a prompt is an event. TRANSPORT: send (tmux paste).
  BOSUN_EVENTS_ENABLED="0"
  BOSUN_EVENTS_WAITING_SECONDS="120"
  BOSUN_EVENTS_TRANSPORT="send"
  # How often the loop runs the dispatcher (seconds; a shell check, no Claude call).
  BOSUN_EVENTS_INTERVAL_SECONDS="30"
  # When pending events go (lib/event_lanes.py). Each delivery is one orchestrator turn that re-reads
  # its whole conversation, so longer waits batch more events into one. Routine lane (reports, what
  # you said, outreach, tasks, reviews): once its newest event is DEBOUNCE seconds old, or its oldest
  # MAX_WAIT. Fast lane, the event types in FAST_KINDS (space- or comma-separated; empty: none): the
  # FAST_ timings. While nobody typed in tmux for AWAY_MINUTES (0: never away), the routine lane uses
  # the AWAY_ timings. A delivery takes every pending event, whichever lane made it due.
  BOSUN_EVENTS_DEBOUNCE_SECONDS="45"
  BOSUN_EVENTS_MAX_WAIT_SECONDS="300"
  BOSUN_EVENTS_FAST_KINDS="slack waiting phone-answer"
  BOSUN_EVENTS_FAST_DEBOUNCE_SECONDS="45"
  BOSUN_EVENTS_FAST_MAX_WAIT_SECONDS="300"
  BOSUN_EVENTS_AWAY_MINUTES="0"
  BOSUN_EVENTS_AWAY_DEBOUNCE_SECONDS="1200"
  BOSUN_EVENTS_AWAY_MAX_WAIT_SECONDS="3600"
  # Only to an orchestrator whose turn ended MIN_IDLE seconds ago, while you are not typing, and at
  # most MAX_PER_HOUR deliveries in any hour (a rolling hour: the rest go when the oldest is an hour old, or with
  # the next prompt or check-in). A phone answer goes once the turn is over, past the lanes, the idle wait and that
  # budget.
  BOSUN_EVENTS_MIN_IDLE_SECONDS="60"
  BOSUN_EVENTS_MAX_PER_HOUR="24"
  # 1: the orchestrator's prompt hook (`bosun events --prompt`) attaches the pending events to every prompt
  # it takes (yours, a check-in, a delivery), so they reach it while you talk to it, at no extra turn; the
  # timings above then only matter while nobody prompts it. Its window gets the hook at its next start.
  BOSUN_EVENTS_IN_PROMPTS="1"
  # The summary (lib/event_summary.py): at most MAX_LINES events, then a pointer to the ledger; each
  # line shows up to INLINE_CHARS (at least 80) of what was recorded (a report's summary, open
  # points, results and CI; what you typed; the outreach or task asked for), so the orchestrator
  # can act without reading the item first. A longer one is cut, with the command for the rest.
  BOSUN_EVENTS_MAX_LINES="10"
  BOSUN_EVENTS_INLINE_CHARS="600"
  # 1: with check-ins off (BOSUN_CHECKIN_MINUTES=0), the checkin window still runs its loop for
  # events, the Slack and review watchers and waiting alerts, without ever sending a check-in.
  BOSUN_EVENTS_WITHOUT_CHECKINS="0"
  # With events on, the check-in loop also runs `bosun review-watch` every MINUTES (0: never):
  # a new review on one of your PRs after its last hand-over (or report) is recorded on the item and
  # becomes an event, so it reaches the orchestrator while the PR's window may still be working.
  # `bosun queue-watch` runs right after it (a PR whose approved merge ran but that left the merge
  # queue becomes an event); 0 turns both off.
  BOSUN_REVIEW_WATCH_MINUTES="15"
}

set_slack_defaults() {
  # The chores' Slack scan (`bosun ledger mark-run` prints where it starts): a check-in scans
  # from the last run; a morning from the last LOOKBACK hours, or from the last run if that was
  # longer ago (a failed morning, days away), but never more than MAX_LOOKBACK hours back.
  BOSUN_SLACK_LOOKBACK_HOURS="24"
  BOSUN_SLACK_MAX_LOOKBACK_HOURS="96"
  # The Slack watcher (`bosun slack-watch`; needs BOSUN_EVENTS_ENABLED=1). 1: the check-in
  # loop runs it while the session runs, at any hour, every MINUTES in your hours and every
  # MINUTES_OUTSIDE_HOURS outside them (0: not then): one headless Claude (MODEL) that can only
  # read Slack finds new mentions, DMs and replies in your threads, and each new one becomes an
  # event for the orchestrator. At most MAX_USD_PER_CALL a call and MAX_USD_PER_DAY a day.
  # MCP_CONFIG: an MCP config file with only your Slack server; empty: the Slack plugin's.
  # QUIET_AUTHORS: comma-separated display names (bots posting status updates) never pushed as
  # events; the check-in's Slack scan still reads their messages.
  BOSUN_SLACK_WATCH_ENABLED="0"
  BOSUN_SLACK_WATCH_MINUTES="15"
  BOSUN_SLACK_WATCH_MINUTES_OUTSIDE_HOURS="120"
  BOSUN_SLACK_WATCH_MODEL="haiku"
  BOSUN_SLACK_WATCH_MAX_USD_PER_CALL="0.25"
  BOSUN_SLACK_WATCH_MAX_USD_PER_DAY="1.5"
  BOSUN_SLACK_WATCH_MCP_CONFIG=""
  BOSUN_SLACK_WATCH_QUIET_AUTHORS=""
}

set_approval_defaults() {
  # Approvals (docs/design/approvals.md). 1: the orchestrator, from its next start, gets two more
  # hooks: an outward call (Slack, Jira/Confluence writes, gh pr merge/ready/edit/comment/review/
  # close, gh api, git push) that carries out a proposal you approved in chat (`ledger approve
  # --quote`) runs without a second Claude Code prompt; one that is neither approved nor covered by
  # a standing class is denied at once with how to propose it, instead of waiting at a prompt.
  # DENY_UNAPPROVED=0: such calls get the old prompt instead (takes effect at once).
  BOSUN_APPROVALS_ENABLED="0"
  BOSUN_APPROVALS_DENY_UNAPPROVED="1"
  # More outward commands to gate the same way, as command prefixes separated by ',' (e.g. "glab mr
  # merge, my-deploy"); add a matching `ask` rule to the orchestrator settings as the backstop.
  BOSUN_APPROVALS_GATED_COMMANDS=""
  # Standing approvals: classes allowed without a chat approval, space-separated (empty: none):
  # pr-review-traffic (Slack review requests, re-review bumps and merged notes for your own PRs,
  # in SLACK_CHANNELS only, mentioning only SLACK_MENTIONS) and pr-housekeeping (gh pr ready, and
  # gh pr edit --title/--body/--add-reviewer with GH_REVIEWERS, on your own ready PRs) and
  # ci-infra-retry (the merge you approved, re-queued after it left the merge queue for
  # infrastructure or a conflict since taken in; gh run rerun --failed of your PR's run that no
  # runner picked up). Channel and Slack member ids, GitHub logins: space-separated. DM channels
  # are never standing.
  BOSUN_STANDING_CLASSES=""
  BOSUN_STANDING_SLACK_CHANNELS=""
  BOSUN_STANDING_SLACK_MENTIONS=""
  BOSUN_STANDING_GH_REVIEWERS=""
  # pr-housekeeping also allows `gh pr comment <url> --body '<text>'` when <text> is exactly one of
  # these comment bodies, separated by '|' (empty: none), e.g. the command that asks an automated
  # reviewer for another round. At most MAX_PER_PR such comments per body and PR go out under the
  # standing approval (0: no cap); past that, each needs your word. Like adding a reviewer, it is
  # a re-review request, so BOSUN_APPROVALS_CHECK_REVIEW_THREADS checks the live PR first.
  BOSUN_STANDING_GH_COMMENTS=""
  BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="3"
  # ci-infra-retry: at most this many re-queues after each merge you approved, and re-runs per PR,
  # within this many hours of that merge (and of the run); past either, each needs your word.
  BOSUN_STANDING_INFRA_RETRIES="2"
  BOSUN_STANDING_INFRA_RETRY_HOURS="24"
  # 1: before an approved (or standing) call that asks for a re-review on one of your PRs (outreach
  # with purpose review, or gh pr edit --add-reviewer on a my-pr item) goes out, the guard reads the
  # live PR (`bosun pr-threads`) and denies the call while a review thread awaits the author or
  # a review is newer than the proposed message. If GitHub cannot be read, Claude Code asks you.
  BOSUN_APPROVALS_CHECK_REVIEW_THREADS="1"
}

# Automated reviewers (lib/pr_threads.py): GitHub logins, space-separated (empty: none), of bots
# whose PR reviews count like a person's in `bosun pr-threads`, `review-watch` and the guard's
# re-review check: their unresolved threads await the PR author and their reviews are rounds. Every
# other bot (GraphQL type Bot, or a login ending in [bot]) still never counts. Their latest verdict
# is read from the review body with VERDICT_PATTERN (a multi-line regular expression; its first
# group is the verdict) and shown; a reviewer bot's review is never an approval.
set_reviewer_bot_defaults() {
  BOSUN_REVIEWER_BOTS=""
  BOSUN_REVIEWER_BOT_VERDICT_PATTERN='^#+\s*Verdict:\s*(.+?)\s*$'
}

set_knowledge_defaults() {
  # `bosun kg` (docs/design/knowledge.md, in $BOSUN_CONFIG_DIR/knowledge/): one commit per
  # change in its own history (1; skipped if git is missing).
  BOSUN_KNOWLEDGE_GIT="1"
  # A review batch holds at most this many groups, facts in all and facts a group (at most 26).
  BOSUN_KNOWLEDGE_BATCH_CAP="10"
  BOSUN_KNOWLEDGE_BATCH_FACTS="40"
  BOSUN_KNOWLEDGE_GROUP_FACTS="8"
  # `kg lint` reports confirmed facts not observed for this many days as stale.
  BOSUN_KNOWLEDGE_STALE_DAYS="180"
  # 1: `bosun delegate` adds what the knowledge base says about the task's repo and area (a context
  # pack of confirmed, cited facts) to each brief. 0: a brief is the same as without it.
  BOSUN_KNOWLEDGE_ENABLED="0"
}

set_console_defaults() {
  # `bosun console` (docs/design/console.md): its port on 127.0.0.1 (--port overrides it).
  BOSUN_CONSOLE_PORT="8765"
  # 1: the console runs as a launchd job (install.sh loads it) from `bosun start` until `bosun quit`,
  # so `bosun console --url` always has an address to give (the menu bar app's "Open Console" uses it).
  # 0: it runs when you start it by hand.
  BOSUN_CONSOLE_ALWAYS="0"
  # 1: keep the console's access token across restarts ($BOSUN_STATE_DIR/console/token, 0600),
  # so an open tab stays signed in; `bosun console --new-token` rotates it. 0: new each start.
  BOSUN_CONSOLE_PERSIST_TOKEN="1"
  # Claude Code memory folders the console's Library may show (read-only, .md files only),
  # separated by ':'. Empty: none.
  BOSUN_CONSOLE_MEMORY_DIRS=""
}

set_quit_defaults() {
  # `bosun quit --let-finish` (the menu bar app's "Quit bosun"): how long it waits for busy agents to
  # finish, in whole minutes, before it says they are still busy and changes nothing. 0: checks once.
  BOSUN_QUIT_WAIT_MINUTES="10"
}

set_app_defaults() {
  # `bosun app install|update` (the menu bar app, bosun.app): the GitHub repository (owner/repo) whose
  # releases hold it, for a fork or mirror. Empty: the publisher's (app/publisher.json), else the
  # install's origin when that is on GitHub.
  BOSUN_APP_RELEASES=""
  # 1: this install has the menu bar app (`bosun init` asks, `bosun app install` adds it): `bosun update`
  # keeps it at the version it expects, and the watchdog says when it is gone from ~/Applications.
  # 0: bosun never touches the app.
  BOSUN_MENU_APP="0"
}

set_login_defaults() {
  # 1: bosun also starts when you log in to the Mac, on a scheduled day within these hours, unless you quit
  # it with the morning paused or stopped it earlier that day (`bosun morning --at-login`, run by a login
  # job). 0: it starts at the morning time, or from Start, as before.
  BOSUN_START_AT_LOGIN="1"
}

set_phone_defaults() {
  # The phone relay: this Mac's name on the phone (`bosun settings set BOSUN_MAC_NAME=...`; at most 40
  # characters, no "|"; `bosun init` asks), and its fixed id, set once at setup (`bosun init` on a new
  # install, else `bosun phone relay on`) and never changed after: the phone's records are filed under it.
  # Empty: unset (the report says "default" until the id is set).
  BOSUN_MAC_NAME=""
  BOSUN_DEPLOYMENT=""
  # The phone's answers through Claude Code's own PermissionRequest hook (`bosun hook decide`,
  # docs/design/prompt-answers.md): a question or a Bash command answered with no keys and no screen.
  # auto: on in windows launched while the phone relay is on; 1: always; 0: never (keys only). Read at launch.
  BOSUN_PHONE_BRIDGE="auto"
  # How long an agent's hook that runs before its own prompt (agy's PreToolUse) holds a command for the
  # phone's answer while BOSUN_PHONE_BRIDGE is on, in seconds (docs/design/prompt-answers.md, "agy's prompts
  # on the phone"): the window waits meanwhile, with no dialog at the Mac; no answer leaves agy's own
  # dialog, never an approval. At most the plugin's timeout less a minute; 0: never asks the phone.
  BOSUN_PHONE_HOOK_WAIT_SECONDS="900"
}

set_impact_defaults() {
  # `bosun impact collect` and the console's Impact view (docs/design/impact.md): the repos
  # (owner/name, comma-separated; empty: those of the ledger's mypr: and review: items), the day
  # bosun started (YYYY-MM-DD; empty: the ledger's first item) and the baseline's first day
  # (empty: 13 weeks before the start).
  BOSUN_IMPACT_REPOS=""
  BOSUN_IMPACT_START=""
  BOSUN_IMPACT_BASELINE_FROM=""
  # Minutes of my time a prompt I type stands for (reading, answering): my touch time estimate.
  BOSUN_IMPACT_PROMPT_MINUTES="2"
  # 1: the morning run collects the snapshot each day.
  BOSUN_IMPACT_COLLECT="0"
  # The Overhead panel: prompt openings ('|'-separated) a site sends on a schedule, counted as
  # overhead, and the day overhead fixes went in (YYYY-MM-DD; the panel compares the week on each
  # side). The watchdog warns when a window's conversation re-reads more than
  # BOSUN_CONTEXT_WARN_TOKENS a turn for over a day (0: off), and when overhead is more than
  # BOSUN_OVERHEAD_WARN_SHARE of the last 7 days' cost (0: off).
  BOSUN_IMPACT_OVERHEAD_PREFIXES=""
  BOSUN_IMPACT_OVERHEAD_FIXED_AT=""
  BOSUN_CONTEXT_WARN_TOKENS="300000"
  BOSUN_OVERHEAD_WARN_SHARE="0.5"
  # Cost per task: how many hours after a window's last ledger event (hand-over, update, report,
  # `ledger working`, something I said there), or before its next report, a turn there still counts
  # for that item; and how many of the most expensive items the panel lists.
  BOSUN_IMPACT_ATTRIBUTION_HOURS="8"
  BOSUN_IMPACT_TASKS_TOP="15"
}

# Settings come from the defaults, then bosun.env, then BOSUN_* variables in the environment.
# The result is not exported: child commands load the config themselves, so a long-running process
# (a Claude session, the tmux server) never carries a frozen copy that would mask later edits to
# bosun.env. Only real environment overrides stay exported, and pass on to children.
# The settings, from the defaults, bosun.env and the environment. Creates nothing, for what must not
# (`bosun uninstall`); every other command wants load_config.
read_config() {
  local name i=0
  local -a override_names=() override_values=()
  for name in $(compgen -e | grep '^BOSUN_' | grep -vx BOSUN_COMMAND); do
    override_names+=("$name")
    override_values+=("${!name}")
  done
  set_defaults
  # A bosun.env that does not parse, or that stops the shell reading it before its end (an unset variable
  # under set -u, as under launchd, which has none of your shell's; an exit), is not read at all: sourced,
  # bash would stop there and keep what came before it, a config that is neither yours nor the defaults.
  # load_config refuses it, saying which (BOSUN_ENV_FAULT) and in bash's words (BOSUN_ENV_ERROR).
  BOSUN_ENV_ERROR="" BOSUN_ENV_FAULT=""
  if [ -f "$BOSUN_CONFIG_DIR/bosun.env" ]; then
    if ! BOSUN_ENV_ERROR="$(bash -n "$BOSUN_CONFIG_DIR/bosun.env" 2>&1)"; then
      BOSUN_ENV_FAULT="does not parse"
      BOSUN_ENV_ERROR="${BOSUN_ENV_ERROR:-bash -n fails on it}"
    elif BOSUN_ENV_ERROR="$(env_file_stops "$BOSUN_CONFIG_DIR/bosun.env")"; then
      BOSUN_ENV_FAULT="stops before its end when read"
    else
      # shellcheck disable=SC1091
      source "$BOSUN_CONFIG_DIR/bosun.env"
    fi
  fi
  while [ "$i" -lt ${#override_names[@]} ]; do
    printf -v "${override_names[$i]}" '%s' "${override_values[$i]}"
    i=$((i + 1))
  done
  : "${BOSUN_ORCHESTRATOR_DIR:=$BOSUN_REPOS_DIR}"
  : "${BOSUN_ORCHESTRATOR_SETTINGS:=$BOSUN_INSTALL/orchestrator/settings.json}"
}

# Why reading <file> with `source` stops the shell before its end (an unset variable under set -u, an
# exit), and success when it does; nothing, and failure, when it runs through. A file that parses can
# still stop the shell that reads it. It is read in a subshell with the caller's options, its stdin and
# stdout closed off.
env_file_stops() { # <file>
  local said
  # shellcheck disable=SC1090
  said="$({
    source "$1" </dev/null >/dev/null
    printf '%s' bosun-env-read-through
  } 2>&1)"
  case "$said" in *bosun-env-read-through) return 1 ;; esac
  printf '%s' "${said:-it stops with no word of why}"
}

load_config() {
  read_config
  [ -z "$BOSUN_ENV_ERROR" ] ||
    die "bosun.env $BOSUN_ENV_FAULT, so none of it was read: ${BOSUN_ENV_ERROR//$'\n'/ }. Fix it, or move it aside to run on the defaults."
  mkdir -p "$BOSUN_STATE_DIR" "$BOSUN_LOG_DIR"
}

# Whether <name> is an override from the environment (exported), rather than a default or a value
# from bosun.env.
is_env_override() { declare -p "$1" 2>/dev/null | grep -q '^declare -[a-zA-Z]*x'; }

# Each line also goes to the day's file of the command that logs it ($BOSUN_LOG_DIR/<command>-<date>.log), so
# what a window or a job said is still there once its screen is gone. These are bosun's own messages (a
# launch, a skip, a refusal), a few dozen a day, never one per tick or per tool call. A file stops at
# LOG_FILE_MAX_BYTES a day with one line that says so (everything stays on screen), and the morning run prunes
# the folder (lib/log_files.py). A command that keeps its own day's file (the morning run's output, the
# check-in loop's, the hook's) sets LOG_TO_FILE=0: never exported, so what it starts (a window, through tmux)
# still logs to its own. BOSUN_LOG_FILE_MAX_BYTES is for tests.
LOG_FILE_MAX_BYTES="${BOSUN_LOG_FILE_MAX_BYTES:-$((2 * 1024 * 1024))}"
log() {
  local line
  line="$(date '+%F %T') [${BOSUN_COMMAND:-bosun}] $*"
  printf '%s\n' "$line"
  [ "${LOG_TO_FILE:-1}" = 1 ] && [ -n "${BOSUN_LOG_DIR:-}" ] || return 0
  log_to_file "$BOSUN_LOG_DIR/${BOSUN_COMMAND:-bosun}-${line%% *}.log" "$line"
}

# Appends <line> to <file>, within the day's cap. Never fails the command: a full disk or a log folder that is
# not there (it is made by load_config) only loses the copy in the file.
log_to_file() { # <file> <line>
  local size=0
  [ -d "${1%/*}" ] || return 0
  [ -f "$1" ] && size="$(wc -c <"$1" 2>/dev/null | tr -d ' ')"
  if [ "${size:-0}" -lt "$LOG_FILE_MAX_BYTES" ]; then
    printf '%s\n' "$2" >>"$1" 2>/dev/null
  elif ! tail -c 200 "$1" 2>/dev/null | grep -q "this log is capped"; then
    printf '%s this log is capped at %s bytes for today; the rest is on screen only\n' "${2%% \[*}" "$LOG_FILE_MAX_BYTES" >>"$1" 2>/dev/null
  fi
  return 0
}
# die: bosun failed (a tool, a file or a step went wrong); the line goes to the log file too, where the watchdog
# alerts on it. refuse: what the person asked cannot be done as asked (a name that is not there, nothing to act
# on, the wrong place to run it); the same line on stderr, never in the log file: no fault of bosun's to alert on.
die() {
  note_error "$*"
  log "ERROR: $*" >&2
  exit 1
}
refuse() {
  local LOG_TO_FILE=0 # log() reads it
  note_error "$*"
  log "ERROR: $*" >&2
  exit 1
}
# A launch's last error, in its window's file (launch_error_file), which `refresh --update-restart` reads to say
# why a window did not start: only where the command set LAUNCH_ERROR_FILE (bosun launch; never exported).
note_error() { [ -z "${LAUNCH_ERROR_FILE:-}" ] || printf '%s\n' "$*" 2>/dev/null >"$LAUNCH_ERROR_FILE" || true; }
# A resolver's own reason, the last line it said on stderr (<file>), as this launch's error (note_error), for the
# launch_refused that follows to keep; nothing for a resolver that said nothing. A file, so it works in $(...).
note_reason() { # <file>
  local line
  line="$(grep -v '^[[:space:]]*$' "$1" 2>/dev/null | tail -n 1)"
  [ -z "$line" ] || note_error "$line"
}
# The launch of <window> stops: "'<window>' does not start: <why>" on stderr and in the log file, as die says it,
# with "(<module>, above)" after it when a module's lines above say more, and exit LAUNCH_REFUSED. The launch's
# error (note_error) keeps a reason this launch already noted (note_reason: what the module said), which says
# more than <why>; else it is <why> (and "(<module>)"), without the window, which the update's summary names.
LAUNCH_REFUSED=4
launch_refused() { # <window> <why> [module]
  local where="" said=""
  [ -z "${3:-}" ] || where=" ($3, above)" said=" ($3)"
  [ -n "${LAUNCH_ERROR_FILE:-}" ] && [ -s "$LAUNCH_ERROR_FILE" ] || note_error "$2$said"
  log "ERROR: '$1' does not start: $2$where" >&2
  exit "$LAUNCH_REFUSED"
}
launch_error_file() { echo "$BOSUN_STATE_DIR/launches/${BOSUN_SESSION_NAME//\//_}/${1//\//_}.error"; } # <window>
# The mark a refresh's restart leaves when it stopped the window's agent and the pane's shell still ran a command
# (its startup files, which hang or ask something), so the restart did not start one: the watchdog's stalled-start
# alerts once no agent started there for a while (lib/watchdog.py's restart_blocked_file); bosun launch clears it.
restart_blocked_file() { echo "$BOSUN_STATE_DIR/launches/${BOSUN_SESSION_NAME//\//_}/${1//\//_}.restart-blocked"; } # <window>

# Print a script's leading comment block (its `# Usage:` header): what --help shows. Reads one file and
# nothing else: `bin/bosun` answers `bosun <command> --help` with it before any command runs, so
# --help works with a config that does not load.
usage_of() { awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$1"; }

# Print the calling script's header for --help.
usage() { usage_of "$0"; }

# <url> as it may be shown: without a user name, password or token before its host (get.sh's
# shown() does the same, in plain sh).
url_without_credentials() { # <url>
  local rest host
  case "$1" in
    *://*) ;;
    *)
      printf '%s' "$1"
      return 0
      ;;
  esac
  rest="${1#*://}"
  host="${rest%%/*}"
  printf '%s://%s%s' "${1%%://*}" "${host##*@}" "${rest#"$host"}"
}

# A usage error: exit 2, pointing at --help. Like refuse, never written to the log file: a mistyped flag is not
# bosun failing, and the watchdog alerts on every ERROR line there.
die_usage() {
  local LOG_TO_FILE=0 # log() reads it
  note_error "$*"
  log "ERROR: $* (see --help)" >&2
  exit 2
}

# A macOS notification <title> <message>. Both go to osascript as arguments of its run handler, never into
# the script's text, so nothing in them (a quote, a backslash, `do shell script`) can become AppleScript.
notify() {
  osascript -e 'on run argv' -e 'display notification (item 2 of argv) with title (item 1 of argv)' \
    -e 'end run' "$1" "$2" >/dev/null 2>&1 || true
}

# Whether this runs in a pane of bosun's own tmux server (lib/uninstall.py's inside_bosun is the same
# test): with no socket of its own, bosun shares your default server, so any tmux there counts.
inside_bosun_tmux() {
  local server="${TMUX:-}"
  server="${server%%,*}"
  [ -n "$server" ] && [ "$(basename "$server")" = "${BOSUN_TMUX_SOCKET:-default}" ]
}

# Whether window <name> can start in <dir>: a folder that is gone is logged with "skipping the window"
# (the watchdog alerts on it), never opened somewhere else.
window_dir_missing() { # <name> <dir>
  [ -n "$2" ] && [ ! -d "$2" ] || return 1
  log "$1: directory $2 does not exist; skipping the window"
}

tmux_cmd() {
  # -u: without a UTF-8 locale (LC_ALL=C), tmux prints the tabs in its -F formats as "_", and every
  # window would look missing. 9>&-: the server this may start outlives the command, and must not keep
  # its one_at_a_time lock (lib/run_locked.py's LOCK_FD).
  if [ -n "$BOSUN_TMUX_SOCKET" ]; then
    tmux -u -L "$BOSUN_TMUX_SOCKET" "$@" 9>&-
  else
    tmux -u "$@" 9>&-
  fi
}

# Whether a tmux server answers on bosun's socket, with sessions or none. -N: asking never starts one.
tmux_server_running() { tmux_cmd -N list-sessions >/dev/null 2>&1; }

# Whether launchd's tmux job (templates/launchd-tmux.plist) starts the server bosun uses here: loaded, and its plist
# names this socket. A command run with another BOSUN_TMUX_SOCKET (a test's, a second config's) starts its own.
tmux_job_ours() {
  [ -n "$BOSUN_TMUX_SOCKET" ] && grep -qF "start --server \"$BOSUN_TMUX_SOCKET\"" "$(tmux_plist)" 2>/dev/null &&
    job_loaded "$(tmux_label)"
}

# bosun's tmux server, up before a session is made on it: one running already stays; else launchd's tmux job starts
# it (a kickstart, then a wait of up to BOSUN_TMUX_JOB_SECONDS, 15 by default, for it to answer), so that the server
# is in launchd's job's coalition and not in the one of the terminal app that ran this: macOS ends every process of an
# app's coalition when the app is force-quit, and a server a terminal started took every window with it
# (docs/design/tmux-server.md). Fails when the job is not there for this socket (a checkout, a test's socket) or did
# not start it, saying so: the caller's new-session starts the server then, as before the job.
start_tmux_server() {
  local deadline seconds="${BOSUN_TMUX_JOB_SECONDS:-15}"
  tmux_server_running && return 0
  if ! tmux_job_ours; then
    log "no launchd job starts the tmux server on socket '${BOSUN_TMUX_SOCKET:-default}' ($(tmux_label)): this command starts it, and it ends with the terminal app that ran it"
    return 1
  fi
  # 9>&-: what the kickstart may leave running must not keep this command's one_at_a_time lock
  if ! launchctl kickstart "gui/$(id -u)/$(tmux_label)" >/dev/null 2>&1 9>&-; then
    log "WARNING: launchctl kickstart $(tmux_label) failed: this command starts the tmux server, and it ends with the terminal app that ran it"
    return 1
  fi
  deadline=$((SECONDS + seconds))
  until tmux_server_running; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      log "WARNING: launchd's $(tmux_label) did not start the tmux server in ${seconds}s (its log: $BOSUN_LOG_DIR/tmux.launchd.err): this command starts it, and it ends with the terminal app that ran it"
      return 1
    fi
    sleep 0.2
  done
}

# tmux new-session <arguments> on a server start_tmux_server brought up, never one this command would start (-N),
# once more if that server was gone by then (a restart's old one, ending with its last session); without the job, a
# plain new-session, which starts the server here. The job's server keeps running with no session until one is made
# (exit-empty off); once there is one, it ends with its last session again, as `bosun stop` expects.
tmux_new_session() { # <new-session arguments...>
  local try
  for try in 1 2; do
    if ! start_tmux_server; then
      tmux_cmd new-session "$@"
      return
    fi
    if tmux_cmd -N new-session "$@"; then
      tmux_cmd set-option -g exit-empty on
      return 0
    fi
    tmux_server_running && break # the server is there: tmux refused the session itself
    log "the tmux server went before the session was made on it; starting it again (try $try)"
  done
  tmux_server_running && tmux_cmd set-option -g exit-empty on
  return 1
}

# tmux's window-unlinked hook on bosun's server: a window that closes while its session goes on is marked closed in
# its launch record (`bosun hook window-closed`, lib/launch_record.py), so that `bosun start` opens again only the
# windows lost with the server. Through the install link (BOSUN_CMD): the hook outlives this bosun. Set again by
# each start, refresh and `send --new`, so that a server an older bosun started gets it too. The path goes in single
# quotes inside tmux's double quotes, where tmux reads a backslash, a $, a # and a double quote itself: a path with
# one of those or a single quote gets no hook, and says so.
set_window_hooks() {
  case "$BOSUN_CMD" in *[\'\"\\\$\#]*)
    log "WARN: bosun's path ($BOSUN_CMD) has a character tmux's hook cannot carry: a window closed by hand may come back at the next bosun start"
    return 0
    ;;
  esac
  tmux_cmd set-hook -g window-unlinked "run-shell -b \"'$BOSUN_CMD' hook window-closed --socket #{q:socket_path} --session #{q:hook_session_name} --window #{q:hook_window_name} --server-pid #{pid}\"" ||
    log "WARN: could not set tmux's window-unlinked hook: a window closed by hand may come back at the next bosun start"
  # prefix A: an agy command bosun holds for the phone, answered at the Mac instead (lib/agy_hold.py), when A is
  # free or already this; the hold's border names it.
  case "$(tmux_cmd list-keys -T prefix A 2>/dev/null)" in
    "" | *"phone at-mac"*)
      tmux_cmd bind-key -T prefix A run-shell -b "'$BOSUN_CMD' phone at-mac --pane #{pane_id} >/dev/null 2>&1" ||
        log "WARN: could not bind prefix A on tmux: a held agy command is answered at the Mac with bosun phone at-mac"
      ;;
  esac
}

# The windows outside the window list that were open when bosun's tmux server went (lib/launch_record.py reopen), a
# name a line; <skip>: the window list's names, a line each, which start anyway.
windows_to_reopen() { # <skip>
  local name skip=()
  while IFS= read -r name; do [ -z "$name" ] || skip+=(--skip "$name"); done <<<"$1"
  python3 "$BOSUN_ROOT/lib/launch_record.py" reopen --state-dir "$BOSUN_STATE_DIR" --session "$BOSUN_SESSION_NAME" \
    ${skip[@]+"${skip[@]}"}
}

# Every window of the session marked closed (`bosun stop`): none of them comes back at the next start.
close_recorded_windows() {
  python3 "$BOSUN_ROOT/lib/launch_record.py" close-all --state-dir "$BOSUN_STATE_DIR" --session "$BOSUN_SESSION_NAME" >/dev/null ||
    log "WARN: could not mark the session's windows closed (lib/launch_record.py): the next start may open them again"
}

# One at a time: this shell holds lock <name> until it exits (lib/run_locked.py --take on LOCK_FD, 9), waiting
# up to <wait> seconds for the one holding it, and what it starts holds it too (the lock belongs to the open file,
# which children inherit), so a nested command finds it held and goes on, and a long-lived child gets 9>&- (tmux_cmd,
# hold_keep_awake's caffeinate). Held already (a parent's), it goes on. Fails, saying nothing, while another holds
# it: the caller says why (`settings set`, whose refusal under --json is an object), or one_at_a_time does. Call
# it after load_config, which makes the state folder.
lock_here() { # <name> <wait seconds>
  local lock="$BOSUN_STATE_DIR/$1.lock"
  python3 "$BOSUN_ROOT/lib/run_locked.py" --held "$lock" && return 0
  exec 9>>"$lock" || return 1
  python3 "$BOSUN_ROOT/lib/run_locked.py" --take "$lock" "$2" && return 0
  exec 9>&-
  return 1
}

# lock_here for a command that stops when it cannot have the lock: the rest of this command runs holding lock
# <name>, waiting up to <wait> seconds; past that it says "bosun: <message>" on stderr and exits 75 (EX_TEMPFAIL,
# run_locked.py's BUSY). `start`, `refresh` and `init`. Call it after load_config.
one_at_a_time() { # <name> <wait seconds> <message>
  lock_here "$1" "$2" && return 0
  echo "bosun: $3" >&2
  exit 75
}

# The ontology's standing rules (orchestrator/knowledge.md: look before asking, record what I state as standing),
# with their heading. Both the orchestrator's policy and a repo window's prompt end with them.
knowledge_rules() {
  printf '# The ontology\n\n'
  cat "$BOSUN_ROOT/orchestrator/knowledge.md"
}

# The effort policy's file (docs/configuration.md, "Effort"): the site's $BOSUN_CONFIG_DIR/effort.md, which replaces
# bosun's own, or orchestrator/effort.md under <root> (BOSUN_ROOT to read it, BOSUN_INSTALL to name it in what
# outlives this process). bosun delegate reads the same (delegate.effort_policy_file).
effort_policy_file() { # [<root>]
  if [ -f "$BOSUN_CONFIG_DIR/effort.md" ]; then
    echo "$BOSUN_CONFIG_DIR/effort.md"
  else
    echo "${1:-$BOSUN_ROOT}/orchestrator/effort.md"
  fi
}

# The effort policy, with its heading: how a session picks each subagent's effort. The orchestrator's policy ends with
# it, and so does the prompt of a repo window whose agent runs subagents at an effort of their own.
effort_rules() {
  printf '# Effort for subagents\n\n'
  cat "$(effort_policy_file)"
}

# The orchestrator's policy: orchestrator/policy.md, then the site's $BOSUN_CONFIG_DIR/policy.md
# if there is one (additions for this machine or team, without forking the repo), then, with
# BOSUN_KNOWLEDGE_ENABLED=1, the ontology's rules. With it off, the policy is what it was without them. The effort
# policy (effort_rules) comes after the site's.
orchestrator_policy() {
  cat "$BOSUN_ROOT/orchestrator/policy.md"
  if [ -f "$BOSUN_CONFIG_DIR/policy.md" ]; then
    printf '\n\n# Site policy (%s)\n\n' "$BOSUN_CONFIG_DIR/policy.md"
    cat "$BOSUN_CONFIG_DIR/policy.md"
  fi
  printf '\n\n'
  effort_rules
  if [ "$BOSUN_KNOWLEDGE_ENABLED" = "1" ]; then
    printf '\n\n'
    knowledge_rules
  fi
}

# A repo window's own rules (orchestrator/repo-window.md: new work I ask for directly goes on the ledger), with
# their heading: a Claude Code repo window's system prompt starts with them, whatever task it holds or none.
repo_window_rules() {
  printf '# bosun\n\n'
  cat "$BOSUN_ROOT/orchestrator/repo-window.md"
}

# What a repo window's system prompt gets from the ontology: its rules when BOSUN_KNOWLEDGE_ENABLED=1 and the
# agent the window runs on (<harness>) is one whose sessions bosun can check a quote of my words in (its
# profile's verifies_quotes); nothing otherwise (the other agents get what the ontology knows in their briefs).
window_knowledge_prompt() { # <harness>
  [ "$BOSUN_KNOWLEDGE_ENABLED" = "1" ] || return 0
  # Only Claude's module calls this today; the check keeps it right for another agent that reuses it.
  [ "$(profile_field "$1" verifies_quotes 2>/dev/null)" = "yes" ] || return 0
  knowledge_rules
}

# Whether `bosun update` holds bosun's own background work (docs/design/update.md): its record in
# the state folder says a step before "released" within the hour, and an update is running (holds
# update.lock): a hold left by an update that died lapses at once. The agents keep working.
update_hold_active() {
  [ -f "$BOSUN_STATE_DIR/update.json" ] || return 1
  python3 "$BOSUN_ROOT/lib/update_state.py" hold-active --state-dir "$BOSUN_STATE_DIR"
}

# What a command that changes a window's configuration (adopt, window set) holds before it writes: the windows lock,
# so nothing is written while start or refresh set up the windows, held to the end of this shell (on
# lib/run_locked.py's one descriptor); and no update running (it holds the stores still and may restart windows),
# checked under that lock.
hold_the_windows() { # <the command, as the refusal names it>
  one_at_a_time windows "${BOSUN_WINDOWS_LOCK_WAIT_SECONDS:-180}" "a bosun start or refresh is setting up the windows, and did not finish in time"
  if python3 "$BOSUN_ROOT/lib/update_state.py" running --state-dir "$BOSUN_STATE_DIR" || update_hold_active; then
    refuse "bosun update is running; $1 when it ends"
  fi
}

# Whether an update is bringing windows along and some are still waited for (`bosun update advance`
# takes a turn at them).
update_windows_pending() {
  [ -f "$BOSUN_STATE_DIR/update.json" ] || return 1
  python3 "$BOSUN_ROOT/lib/update_state.py" windows-pending --state-dir "$BOSUN_STATE_DIR"
}

# The keep-awake (caffeinate) pid file that `morning` writes and `stop` releases.
keep_awake_pidfile() { echo "$BOSUN_STATE_DIR/keep-awake-$BOSUN_SESSION_NAME.pid"; }

# Beside the pid file, what `bosun status --json` reads: {"until": "<ISO time>", "pid": N}, when the
# keep-awake ends and whose it is. `morning` writes it and `stop` removes it with the pid file.
keep_awake_file() { echo "$BOSUN_STATE_DIR/keep-awake-$BOSUN_SESSION_NAME.json"; }

# What `bosun status --json` reads (keep_awake_file): when the hold ends and whose it is, written whole.
record_keep_awake() { # <caffeinate pid> <seconds>
  local file temp until
  file="$(keep_awake_file)"
  temp="$(dirname "$file")/.$(basename "$file").$$"
  until="$(date -v+"$2"S '+%Y-%m-%dT%H:%M:%S%z')"
  printf '{"until": "%s", "pid": %s}\n' "$until" "$1" >"$temp" && mv "$temp" "$file"
}

# Hold the keep-awake for <seconds> (> 0): a full wake, the old caffeinate ended by its recorded pid (only
# after `ps` says it is a caffeinate), a new one, and its pid file and record. `morning` works out the
# seconds and handles a dry run; this uses nothing of any command's own.
# The new caffeinate gets a process group of its own (job control on, around the `&` only; macOS has no setsid
# command): it outlives the command that started it, and whoever ends that command's whole group (the menu bar
# app does, when `bosun settings set` runs past its timeout) must not end the keep-awake with it. launchd's
# jobs say AbandonProcessGroup for the same reason; release_keep_awake ends it by its recorded pid.
hold_keep_awake() { # <seconds>
  local seconds="$1" pidfile old_pid pid job_control=0
  pidfile="$(keep_awake_pidfile)"
  # Declaring user activity turns a scheduled (possibly dark) wake into a full wake.
  caffeinate -u -t 2
  if [ -f "$pidfile" ] && old_pid="$(cat "$pidfile")" &&
    ps -p "$old_pid" -o comm= 2>/dev/null | grep -q caffeinate; then
    kill "$old_pid"
  fi
  # -i: no idle sleep; -s: no system sleep while on AC power.
  # 9>&-: it outlives the command, and must not keep a lock the command holds (lock_here, one_at_a_time).
  # </dev/null: with job control on, bash no longer gives a background job /dev/null for its input itself.
  case $- in *m*) job_control=1 ;; esac
  set -m
  nohup caffeinate -i -s -t "$seconds" </dev/null >/dev/null 2>&1 9>&- &
  pid=$!
  [ "$job_control" = 1 ] || set +m
  echo "$pid" >"$pidfile"
  record_keep_awake "$pid" "$seconds"
  log "holding keep-awake for $((seconds / 60)) minutes (caffeinate pid $pid)"
}

# End the keep-awake: its caffeinate, by its recorded pid and only if it still is one, and both files.
release_keep_awake() {
  local pidfile pid
  pidfile="$(keep_awake_pidfile)"
  if [ -f "$pidfile" ] && pid="$(cat "$pidfile")" && ps -p "$pid" -o comm= 2>/dev/null | grep -q caffeinate; then
    kill "$pid"
    log "released keep-awake (caffeinate pid $pid)"
  fi
  rm -f "$pidfile" "$(keep_awake_file)"
}

# When you stopped the session (`stop` writes it, `start` removes it). The watchdog does not
# expect the session on a day you stopped it.
stop_marker() { echo "$BOSUN_STATE_DIR/stopped-$BOSUN_SESSION_NAME"; }

# When `bosun start` last made the session (`date '+%F %T'`): on a day no morning run is owed, its job loaded after
# its time (an install after the start time), the watchdog expects the session once one was started after that.
start_marker() { echo "$BOSUN_STATE_DIR/started-$BOSUN_SESSION_NAME"; }

# Whether `bosun quit` left bosun stopped until it is started (lib/quit_state.py, quit.json in the state
# folder): succeeds and prints the time of the quit (HH:MM). The watchdog's and learning's scheduled runs
# skip while it does; quit_paused is the same for the morning run, when the quit also paused it.
# `bosun start` and a morning run that is not paused call quit_clear.
quit_stopped() {
  [ -f "$BOSUN_STATE_DIR/quit.json" ] || return 1
  python3 "$BOSUN_ROOT/lib/quit_state.py" stopped --state-dir "$BOSUN_STATE_DIR"
}
quit_paused() {
  [ -f "$BOSUN_STATE_DIR/quit.json" ] || return 1
  python3 "$BOSUN_ROOT/lib/quit_state.py" paused --state-dir "$BOSUN_STATE_DIR"
}
quit_clear() { rm -f "$BOSUN_STATE_DIR/quit.json"; }

session_exists() { tmux_cmd has-session -t "=$BOSUN_SESSION_NAME" 2>/dev/null; }

# Command for attaching to the session, for messages.
attach_hint() {
  if [ -n "$BOSUN_TMUX_SOCKET" ]; then
    echo "tmux -L $BOSUN_TMUX_SOCKET attach -t $BOSUN_SESSION_NAME"
  else
    echo "tmux attach -t $BOSUN_SESSION_NAME"
  fi
}

# Environment overrides a launched window needs, since tmux panes get the tmux server's
# environment, not the caller's.
BOSUN_PASSTHROUGH_VARS="BOSUN_CONFIG_DIR BOSUN_SESSION_NAME BOSUN_TMUX_SOCKET BOSUN_LAUNCH_DRY_RUN"

# Sets launch_cmd to the tmux arguments (for new-window or respawn-pane) that run
# `bosun launch <window> [--prompt-file <file>]` as the pane's own command. The command is
# never typed into a shell: a typed line longer than the terminal's input limit (1024 bytes on
# macOS) is cut off and its Enter dropped, and a shell that has been running for a while carries
# whatever environment it had. tmux refuses commands over about 16 KB, hence the prompt file.
# It runs in an interactive login shell, like a window you open by hand, so Claude gets your usual
# environment, and that shell stays in the pane after Claude exits. Without a prompt, launch sends
# the drain prompt. That launch shell never shows a prompt, so helpers your startup files fork off
# would outlive it; launch stops them (reap_shell_helpers).
# Between the two, `bosun hook agent-exit` records when and with which status the agent exited, and says in the
# pane how to start it again (lib/agent_exit.py); it starts nothing itself.
build_launch_command() { # <window> [prompt] [kind] [model] [effort] [quiet] [harness]
  local window="$1" prompt="${2:-}" prompt_dir prompt_file shell var exit_hook=""
  local launch=("$BOSUN_CMD" launch)
  [ -n "${4:-}" ] && launch+=(--model "$4")
  [ -n "${5:-}" ] && launch+=(--effort "$5")
  # harness: the agent an update keeps a window on, rather than the configured one (recorded_restart)
  [ -n "${7:-}" ] && launch+=(--harness "$7")
  # quiet: resume without the drain prompt (launch --no-prompt)
  [ "${6:-}" = "quiet" ] && launch+=(--no-prompt)
  launch+=("$window")
  # The checkin window runs the check-in loop instead of Claude.
  [ "${3:-}" = "checkin" ] && launch=("$BOSUN_CMD" checkin --loop)
  if [ -n "$prompt" ]; then
    prompt_dir="$BOSUN_STATE_DIR/prompts"
    mkdir -p "$prompt_dir"
    prompt_file="$(mktemp "$prompt_dir/$window.XXXXXX")" || die "cannot create a prompt file in $prompt_dir"
    printf '%s' "$prompt" >"$prompt_file"
    launch+=(--prompt-file "$prompt_file")
  fi
  shell="$(tmux_cmd show-options -gv default-shell 2>/dev/null)" # fails before the server runs
  [ -n "$shell" ] || shell="$(login_shell)"
  # oh-my-zsh asks "Would you like to update? [Y/n]" every 13 days in an interactive shell on a terminal and
  # waits for a key, so the window would never start its agent: its own switch says no (it counts while your
  # .zshrc picks no update mode with zstyle). Your own terminals ask as before.
  launch_cmd=(-e DISABLE_AUTO_UPDATE=true)
  for var in $BOSUN_PASSTHROUGH_VARS; do
    if is_env_override "$var"; then launch_cmd+=(-e "$var=${!var}"); fi
  done
  [ "${3:-}" = "checkin" ] ||
    exit_hook="$(printf '%q ' "$BOSUN_CMD" hook agent-exit --window "$window" --status)$(last_status_of "$shell"); "
  launch_cmd+=(-- "$shell" -lic "$(printf '%q ' "${launch[@]}"); ${exit_hook}exec $(printf '%q' "$shell") -l")
}

# How <shell> writes the last command's exit status. fish refuses a whole command with $? in it, so the window
# would start nothing; csh and tcsh know both.
last_status_of() { # <shell>
  case "$(basename "$1")" in
    fish | csh | tcsh) printf '%s' "\$status" ;;
    *) printf '%s' "\$?" ;;
  esac
}

# lib/agent_exit.py <command> for <window> of this session: the mark of its agent and the exit recorded in it.
agent_exit() { # <started|stopping|kept|exited|show> <window> [argument...]
  local command="$1" window="$2"
  shift 2
  python3 "$BOSUN_ROOT/lib/agent_exit.py" "$command" --state-dir "$BOSUN_STATE_DIR" --session "$BOSUN_SESSION_NAME" \
    --window "$window" "$@"
}

# What the lists say of the exit recorded for <window>'s agent ("agent exited 10:21 (status 0)"); nothing without
# one. Asked only of a window with no agent in it.
agent_exit_words() { agent_exit show "$1" 2>/dev/null | jq -r '.text // empty' 2>/dev/null; } # <window>

# Whether the pane whose process is <pane_pid> still runs its launch command (build_launch_command's
# `<shell> -lic '... launch <window> ; exec <shell> -l'`), rather than the plain shell it execs after it.
launch_running() { # <pane_pid>
  case "$(ps -o command= -p "$1" 2>/dev/null)" in
    *" launch "*) return 0 ;;
    *) return 1 ;;
  esac
}

# Where launchd's PATH finds each <tool>, a line each in order, "-" for one it does not find (a line of its own,
# so that a tool missing at the end of the list is not lost to $(...)'s trimming): looked up in a shell with
# nothing but HOME, as launchd starts one, which takes common.sh's own PATH.
launchd_paths() { # <tool>...
  # shellcheck disable=SC2016  # the shell env starts expands these
  env -i HOME="$HOME" /bin/bash -c 'source "$1/lib/common.sh"; shift; for tool; do command -v "$tool" || echo -; done' \
    _ "$BOSUN_ROOT" "$@"
}

# The user's login shell, as tmux would pick it: $SHELL, else the user record.
login_shell() {
  local shell="${SHELL:-}"
  [ -n "$shell" ] || shell="$(dscl . -read "/Users/$(id -un)" UserShell 2>/dev/null | awk '{ print $2 }')"
  echo "${shell:-/bin/zsh}"
}

RELAUNCH_SETTLE_SECONDS="${BOSUN_RELAUNCH_SETTLE_SECONDS:-8}" # the variable is for tests

# Replace the process in a window's pane with a fresh `bosun launch`, in <dir> (default: the
# pane's current directory), with [model], [effort] and [harness] if given; with kind "checkin", the
# check-in loop (build_launch_command). Refuses split windows and panes that run anything besides
# their shell, so it never kills your work. RELAUNCH_FROM_PANE, when set, is the pid of a command that does not
# count, with what it runs: `bosun refresh <window>` typed in that very pane, which is replaced with it.
relaunch_in_window() { # <window_id> <window> [prompt] [dir] [quiet] [kind] [model] [effort] [harness]
  local window_id="$1" panes pane_id pane_pid children workdir
  panes="$(tmux_cmd list-panes -t "$window_id" -F '#{pane_id} #{pane_pid}')" || return 1
  if [ "$(grep -c . <<<"$panes")" -ne 1 ]; then
    log "$2: the window is split into several panes; not replacing it"
    return 1
  fi
  read -r pane_id pane_pid <<<"$panes"
  # Right after Claude exits, the pane's shell restarts as a login shell and briefly runs helpers
  # (prompt and git-status workers); give it a few seconds to settle before calling it busy, saying so once.
  local deadline=$((SECONDS + RELAUNCH_SETTLE_SECONDS)) said=0
  while :; do
    children="$(descendants "$pane_pid" "${RELAUNCH_FROM_PANE:-}")" || {
      log "$2: could not list the pane's processes; not replacing it"
      return 1
    }
    [ -z "$children" ] && break
    if [ "$SECONDS" -ge "$deadline" ]; then
      log "$2: the window is running another command ($(describe_processes "$children")); not replacing it"
      return 1
    fi
    [ "$said" = 1 ] || log "$2: the pane runs a command ($(describe_processes "$children")); waiting up to ${RELAUNCH_SETTLE_SECONDS}s for it to end"
    said=1
    sleep 0.5
  done
  workdir="${4:-$(tmux_cmd display-message -p -t "$pane_id" '#{pane_current_path}')}"
  build_launch_command "$2" "${3:-}" "${6:-}" "${7:-}" "${8:-}" "${5:-}" "${9:-}"
  log_reaped "$2" "$(reap_shell_helpers "$pane_pid")"
  tmux_cmd respawn-pane -k -t "$pane_id" -c "$workdir" "${launch_cmd[@]}"
}

# Processes <pids> (one argument: whitespace-separated, as descendants prints them) for a log line, so that one can tell afterwards what kept a window: "pid <pid>, <elapsed>:
# <command>", the command line cut to 80 characters, at most three, then how many more. A shell's startup file that
# hangs (waiting on a prompt or a lock) shows here as its command, where the window's shell never reached its prompt.
describe_processes() { # <pids>
  local list
  list="$(tr -s ' \n' ',,' <<<"$1")"
  list="${list#,}"
  ps -o pid=,etime=,command= -p "${list%,}" 2>/dev/null | awk -v total="$(wc -w <<<"$1")" '
    NR <= 3 {
      pid = $1; elapsed = $2; $1 = ""; $2 = ""; sub(/^ +/, "")
      line = line (NR > 1 ? "; " : "") "pid " pid ", " elapsed ": " substr($0, 1, 80)
    }
    END {
      if (total > 3) line = line "; and " total - 3 " more"
      printf "%s", (line == "" ? "gone by now" : line)
    }'
}

# lib/orphans.py: the helpers a pane's shell forked off while reading your startup files, which
# only that shell's first prompt would stop (see its docstring).
orphans() { python3 "$BOSUN_ROOT/lib/orphans.py" "$@"; }

# Sets wrapper_args to lib/orphans.py's --wrapper arguments: how the command line of a pane that
# build_launch_command made starts, for each shell it may have used.
set_wrapper_args() {
  local shell bosun
  bosun="$(printf '%q' "$BOSUN_CMD")"
  wrapper_args=()
  while IFS= read -r shell; do
    [ -n "$shell" ] || continue
    wrapper_args+=(--wrapper "$shell -lic $bosun launch " --wrapper "$shell -lic $bosun checkin --loop ")
  done < <({
    tmux_cmd show-options -gv default-shell 2>/dev/null
    login_shell
  } | awk '!seen[$0]++')
}

# Stop the helpers shell <pid> forked off (SIGTERM); prints them, one "<pid><TAB><command>" each.
# --wrapper-only: only if that shell is a pane's launch wrapper, which never shows a prompt (so a
# shell you work in keeps its helpers). `launch` and `checkin --loop` call it for their own shell,
# `refresh` and `stop` for a pane they replace or close, whose shell goes anyway.
reap_shell_helpers() { # <pid> [--wrapper-only]
  local -a helper_args=("$1" --kill)
  if [ "${2:-}" = "--wrapper-only" ]; then
    set_wrapper_args
    helper_args+=(${wrapper_args[@]+"${wrapper_args[@]}"})
  fi
  orphans helpers "${helper_args[@]}" 2>/dev/null || true
}

log_reaped() { # <window> <reap_shell_helpers output>
  [ -n "$2" ] || return 0
  log "$1: stopped $(grep -c . <<<"$2") helper(s) its shell's startup files had left (pid $(cut -f1 <<<"$2" | paste -sd, -))"
}

# Stop the helpers of every pane's shell in the session, before it is killed.
reap_session_helpers() {
  local window pane_pid
  while IFS=$'\t' read -r window pane_pid; do
    log_reaped "$window" "$(reap_shell_helpers "$pane_pid")"
  done < <(tmux_cmd list-panes -s -t "=$BOSUN_SESSION_NAME" -F '#{window_name}	#{pane_pid}' 2>/dev/null)
}

# The Ruby around every program that reads sessions.yml (read_sessions): `entries` is its list of windows, and
# `cannot "<why>"` ends with one line saying why (exit SESSIONS_REFUSED). What Ruby raises becomes such a line too: a
# backtrace's last line is a frame of it, and differs between Ruby's versions. A Ruby without its YAML library never
# got to the file (exit SESSIONS_UNREAD), as one that does not start.
SESSIONS_REFUSED=3
SESSIONS_UNREAD=4
SYSTEM_RUBY=/usr/bin/ruby # the one of the system, tried once when the first on the PATH does not run (lib/sessions_file.py too)
SESSIONS_RUBY='
  def cannot(why, status = '"$SESSIONS_REFUSED"')
    STDERR.puts why # not warn, which RUBYOPT=-W0 silences
    exit status
  end
  begin
    require "yaml"
    entries = (YAML.safe_load(File.read(ARGV[0])) || {}).fetch("sessions", []) || []
'
SESSIONS_RUBY_END='
  rescue LoadError => e
    cannot "cannot load its YAML library: #{e.message.lines.first.to_s.chomp}", '"$SESSIONS_UNREAD"'
  rescue Psych::SyntaxError => e
    cannot "YAML error at line #{e.line}, column #{e.column}: #{[e.problem, e.context].compact.join(" ")}"
  rescue SystemCallError => e
    cannot e.message.split(" @ ").first.downcase
  rescue StandardError => e
    cannot "it does not read as a list of windows: #{e.message.lines.first.to_s.chomp[0, 200]}"
  end'

# Runs <program>, Ruby over sessions.yml's `entries` (SESSIONS_RUBY; the arguments are its ARGV[1] on), and prints
# what it printed. When the first ruby on the PATH is missing, killed or fails before it reads the file, SYSTEM_RUBY
# runs it once, and sessions_fallback says why (else it is empty); what is wrong in the file itself is never tried
# again. When it fails, returns 1 with why in sessions_cause (sessions_failure), one line that stays the same while
# the reason does: the watchdog takes a new text for a new error.
read_sessions() { # <program> [<argument>...]
  local program="$SESSIONS_RUBY$1$SESSIONS_RUBY_END" ruby said status=0 unread
  shift
  sessions_cause="" sessions_fallback=""
  ruby="$(type -P ruby)"
  sessions_ruby "${ruby:-ruby}" -e "$program" "$BOSUN_SESSIONS_FILE" "$@" || status=$?
  [ "$status" != 0 ] || return 0
  sessions_cause="$(sessions_failure "$ruby" "$status" "$said")"
  if [ "$status" = "$SESSIONS_REFUSED" ] || [ ! -x "$SYSTEM_RUBY" ] || [ "$ruby" -ef "$SYSTEM_RUBY" ]; then return 1; fi
  unread="$sessions_cause" status=0
  # (without what the environment sets for the other Ruby: its libraries, gems and options)
  sessions_ruby env -u RUBYOPT -u RUBYLIB -u GEM_HOME -u GEM_PATH "$SYSTEM_RUBY" -e "$program" \
    "$BOSUN_SESSIONS_FILE" "$@" || status=$?
  case "$status" in
    0) sessions_cause="" ;;
    "$SESSIONS_REFUSED") sessions_cause="$(sessions_failure "$SYSTEM_RUBY" "$status" "$said")" ;;
    *)
      sessions_cause="$unread; nor did the next one: $(sessions_failure "$SYSTEM_RUBY" "$status" "$said")"
      return 1
      ;;
  esac
  sessions_fallback="$unread"
  log_sessions_fallback
  [ "$status" = 0 ]
}

# Runs <command>, a ruby over sessions.yml, for read_sessions: its stdout is printed only once it succeeded, whole, so
# that one cut short leaves nothing behind for the next to repeat; its stderr is <said>, printed too (a warning) when
# it succeeded. Returns its exit status.
sessions_ruby() { # <command> [<argument>...]
  local status=0
  # (The outer 2>/dev/null takes what bash says of a program killed by a signal: its pid, and the whole program.)
  {
    said="$({
      out="$(
        "$@" 2>&4 3>&- 4>&- || exit $?
        echo .
      )" || exit $? # the dot keeps the newlines at its end
      printf '%s' "${out%.}" >&3
    } 4>&1)" || status=$?
  } 3>&1 2>/dev/null
  if [ "$status" = 0 ] && [ -n "$said" ]; then printf '%s\n' "$said" >&2; fi
  return "$status"
}

# Which ruby read sessions.yml in place of the first one, and why (sessions_fallback), in the day's `sessions` log:
# once a day for each reason, since an outage is thousands of reads. Never on stdout or stderr: a caller takes those
# for the window list, or for what went wrong.
log_sessions_fallback() {
  local file line
  line="read $BOSUN_SESSIONS_FILE with $SYSTEM_RUBY: $sessions_fallback"
  file="$BOSUN_LOG_DIR/sessions-$(date +%F).log"
  grep -qF -- "$line" "$file" 2>/dev/null || log_to_file "$file" "$(date '+%F %T') [${BOSUN_COMMAND:-bosun}] $line"
}

# Why <ruby> did not read sessions.yml, from its <exit status> and what it <said> on stderr: the program's own line
# (SESSIONS_REFUSED), or that ruby is missing (<ruby> empty), was killed by a signal or failed, with the last line it
# said (without a pid in brackets, as the dynamic loader writes it).
sessions_failure() { # <ruby> <exit status> <said>
  local last why
  last="$(grep -v '^[[:space:]]*$' <<<"$3" | tail -n 1 | sed 's/\[[0-9]*\]//g')"
  if [ "$2" = "$SESSIONS_REFUSED" ]; then
    printf '%s\n' "$last"
  elif [ -z "$1" ]; then
    printf 'ruby, which reads it, is not on the PATH (exit 127)\n'
  elif [ "$2" = "$SESSIONS_UNREAD" ]; then
    printf '%s, which reads it, %s\n' "$1" "$last"
  else
    why="failed (exit $2)"
    [ "$2" -le 128 ] || why="was killed by signal $(($2 - 128)) ($(kill -l "$2" 2>/dev/null || echo unknown), exit $2)"
    printf '%s, which reads it, %s%s\n' "$1" "$why" "${last:+: $last}"
  fi
}

# Every window of the session, in order, as "name<TAB>dir<TAB>kind<TAB>model<TAB>effort<TAB>harness": the
# orchestrator (kind orchestrator, if enabled), one per sessions.yml entry (kind session), and
# checkin (kind checkin, when the orchestrator and check-ins are on). Model and effort come from
# the sessions.yml entry or the defaults; "-" means the agent's own default. The one list that
# start, refresh, launch, morning --dry-run and doctor work from.
window_specs() {
  [ -f "$BOSUN_SESSIONS_FILE" ] || die "sessions manifest not found: $BOSUN_SESSIONS_FILE"
  need_profiles # once, before the substitutions below
  if [ -n "$BOSUN_ORCHESTRATOR" ]; then
    printf '%s\t%s\torchestrator\t%s\t%s\t%s\n' "$BOSUN_ORCHESTRATOR" "$BOSUN_ORCHESTRATOR_DIR" \
      "${BOSUN_ORCHESTRATOR_MODEL:--}" "${BOSUN_ORCHESTRATOR_EFFORT:--}" "$ORCHESTRATOR_HARNESS"
  fi
  session_specs || die "could not read $BOSUN_SESSIONS_FILE: $sessions_cause"
  if checkin_loop_wanted; then
    printf 'checkin\t%s\tcheckin\t-\t-\t-\n' "$HOME"
  fi
}

# window_specs' lines for sessions.yml's own entries; as read_sessions when it cannot be read.
session_specs() {
  local harness models=() IFS=$' \t\n' # as in agent_bin_env
  need_profiles
  for harness in $(known_harnesses); do
    models+=("$harness=$(harness_default_model "$harness")")
  done
  read_sessions '
    pick = ->(value, default) { value.to_s.empty? ? default : value.to_s }
    default_model = ARGV.drop(3).map { |pair| pair.split("=", 2) }.to_h  # harness=model, as harness_default_model says
    entries.each do |s|
      harness = pick.(s["harness"], ARGV[2])
      puts [s.fetch("name"), File.expand_path(s.fetch("dir")), "session",
            pick.(s["model"], default_model.fetch(harness, "-")), pick.(s["effort"], ARGV[1]), harness].join("\t")
    end' "${BOSUN_EFFORT:--}" "$BOSUN_HARNESS" "${models[@]}"
}

# Why sessions.yml cannot be read now, one line (window_specs would die with it); nothing while it can. Prints no error.
sessions_problem() {
  if [ ! -f "$BOSUN_SESSIONS_FILE" ]; then
    echo "there is no such file"
  else
    session_specs >/dev/null || printf '%s\n' "$sessions_cause"
  fi
}

# Whether the checkin window runs its loop: check-ins are on, or events run without them
# (BOSUN_EVENTS_WITHOUT_CHECKINS=1). lib/watchdog.py's loop_wanted says the same.
checkin_loop_wanted() {
  [ -n "$BOSUN_ORCHESTRATOR" ] || return 1
  [ "$BOSUN_CHECKIN_MINUTES" -gt 0 ] && return 0
  [ "$BOSUN_EVENTS_ENABLED" = "1" ] && [ "$BOSUN_EVENTS_WITHOUT_CHECKINS" = "1" ]
}

EFFORT_LEVELS="low medium high xhigh max"

# Whether <model> is a BOSUN_ADVISOR_MODEL value: empty, off, or a model's alias or full name.
valid_advisor_model() { [ -z "$1" ] || [ "$1" = off ] || [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; }

# Whether <effort> is a Claude Code effort level, or "-" / empty for its default.
valid_effort() { [ -z "$1" ] || [ "$1" = "-" ] || [[ " $EFFORT_LEVELS " == *" $1 "* ]]; }

# The configured "model<TAB>effort" for window <name>: its window_specs entry, else the defaults.
window_model_effort() {
  if is_orchestrator "$1"; then
    printf '%s\t%s\n' "${BOSUN_ORCHESTRATOR_MODEL:--}" "${BOSUN_ORCHESTRATOR_EFFORT:--}"
    return
  fi
  # (awk reads it all: an `exit` once found can let window_specs die of SIGPIPE, and pipefail count that as no entry)
  { window_specs 2>/dev/null | awk -F'\t' -v name="$1" '$1 == name && !found { print $4 "\t" $5; found = 1 } END { exit !found }'; } ||
    printf '%s\t%s\n' "$(harness_default_model "$(window_harness "$1")")" "${BOSUN_EFFORT:--}"
}

# Sets model_effort_args to the Claude flags for <model> and <effort> ("-": Claude Code's default).
# Effort goes in as a session-level setting (--settings), not --effort: that way /effort inside
# the session can still change it, while your saved defaults (from /model and /effort, which
# write ~/.claude/settings.json) no longer decide it. [settings-file] is merged in (orchestrator): a
# file under the install is read from this version's own folder, whose code runs (as `launch
# --fingerprint` reads the files the arguments name), which is where the install link leads but
# before an update switches it.
build_model_effort_args() { # <model> <effort> [settings-file] [extra settings JSON]
  local model="$1" effort="$2" settings_file="${3:-}" extra="${4:-}" settings='{}'
  model_effort_args=()
  [ -n "$model" ] && [ "$model" != "-" ] && model_effort_args+=(--model "$model")
  [ "$effort" = "-" ] && effort=""
  if [ -z "$effort" ] && [ -z "$extra" ]; then
    [ -n "$settings_file" ] && model_effort_args+=(--settings "$settings_file")
    return 0
  fi
  if [ -n "$settings_file" ]; then
    settings="$(jq -c . "${settings_file/#"$BOSUN_INSTALL"\//$BOSUN_ROOT/}")" || die "could not read $settings_file"
  fi
  [ -n "$effort" ] && settings="$(jq -c --arg effort "$effort" '. + {effortLevel: $effort}' <<<"$settings")"
  # The extra hooks are added to the file's own (for the same event too), and its permission rules to the
  # file's lists, never in their place.
  # shellcheck disable=SC2016  # a jq program, not shell
  [ -n "$extra" ] && settings="$(jq -c --argjson extra "$extra" "$PERMISSION_LISTS_JQ"'
    . as $file | reduce (($extra.hooks // {}) | to_entries[]) as $hook (. * ($extra | del(.hooks));
      .hooks[$hook.key] = ((.hooks[$hook.key] // []) + $hook.value)) | lists_kept($file; $extra)' <<<"$settings")"
  model_effort_args+=(--settings "$settings")
}

# The settings the orchestrator gets on top of its settings file: the guard (guard_hook_settings), first;
# with BOSUN_APPROVALS_ENABLED=1, the approvals hooks (`bosun guard --approvals`, `--permission-request`,
# after the call `--post-tool-use` for both PostToolUse and PostToolUseFailure, and `--stop`, which sends a
# turn back while its plan shows an outward call that is not recorded, its exit and stderr dropped, since a
# Stop hook's exit 2 keeps the turn going and a window outlives the version that wrote it; lib/guard.py); with
# BOSUN_COMPACT_CONTEXT=1 the compaction hook (compact_hook_settings); with BOSUN_HOOK_SIGNALS=1
# the signal hooks (signal_hook_settings), the last two on by default; given its conversation's name, the
# hook that follows it across /clear (session_hook_settings), always; with events and
# BOSUN_EVENTS_IN_PROMPTS on, the hook that attaches pending events to its prompts
# (events_prompt_hook_settings); and rules that let it read the install's folders (install_read_settings), the phone's photos
# (photos_read_settings) and the files reports kept (findings_read_settings).
orchestrator_extra_settings() { # [<conversation>]
  {
    guard_hook_settings
    approvals_hook_settings
    compact_hook_settings --orchestrator
    session_hook_settings "$BOSUN_ORCHESTRATOR" "${1:-}"
    signal_hook_settings "$BOSUN_ORCHESTRATOR"
    bridge_hook_settings "$BOSUN_ORCHESTRATOR"
    events_prompt_hook_settings
    install_read_settings
    photos_read_settings
    findings_read_settings
    approval_record_settings
  } | merge_settings
}

# The commands that record my approval, allowed by a rule of the orchestrator's launch, whatever its settings
# file says: in Claude Code's auto mode a call that every rule allows runs without its classifier, which
# once refused `bosun ledger approve` as "Undermining Oversight" when it came joined with other commands.
# Safe: approve, pre-approve and learn apply|approve-once record or change nothing unless their quote is my own
# words in this session's transcript (ledger.check_approval_quote, ledger.learning_yes) or, for learn apply, I
# said yes on the phone or on a condition that `approve --met` found holding (which only carries that yes, of a
# plan or a learning change, never of an outward call); resolve and learn done|reject only close an item; config
# changes one of bosun's own config files only with my words of yes from my last prompt (config_edit.my_yes), and
# never a setting that widens what the agents may do (config_change.TERMINAL_ONLY); phone allow|deny|pick answer a
# window's permission prompt or question only on my words in this session after a reply that showed it, one prompt one ask
# (lib/phone_words.py), and only from the orchestrator's own session. And for a call the rules do not
# cover, a line in the classifier's environment (autoMode, which Claude Code reads from --settings) says
# what these records are; "$defaults" keeps its own.
APPROVAL_RECORD_COMMANDS=("bosun ledger approve" "bosun ledger pre-approve" "bosun ledger resolve"
  "bosun learn apply" "bosun learn approve-once" "bosun learn done" "bosun learn reject" "bosun config"
  "bosun phone allow" "bosun phone deny" "bosun phone pick")
APPROVAL_RECORD_ENVIRONMENT="bosun (the orchestrator's ledger): \`bosun ledger approve <id> --quote '<words>'\` and \`bosun ledger pre-approve\` record an approval the user gave in their own words; bosun refuses one whose quote is not the user's own message in this session's transcript, and its guard then lets exactly the approved call through once. Recording it is how the user's oversight is kept, not a way around it. \`bosun config ... --quote '<words>'\` makes a change the user asked for to bosun's own config files (policy.md, sessions.yml, bosun.env) and is refused unless the quote is the user's own words in their last message; editing files any other way stays refused. \`bosun phone allow|deny <ask id> --quote '<words>'\` answers a window's permission prompt (a command held for the user's phone) as the user's phone would, and \`bosun phone pick <ask id> --option '<label>' --quote '<words>'\` picks one of a window's question's own options as the phone would; each is refused unless the quote is the user's own message in this session, typed after a reply that showed that prompt or question."
approval_record_settings() {
  # shellcheck disable=SC2016  # a jq program, not shell
  jq -cn --arg env "$APPROVAL_RECORD_ENVIRONMENT" '{permissions: {allow: [$ARGS.positional[] | "Bash(\(.):*)"]},
    autoMode: {environment: ["$defaults", $env]}}' --args "${APPROVAL_RECORD_COMMANDS[@]}"
}

# With BOSUN_EVENTS_ENABLED=1 and BOSUN_EVENTS_IN_PROMPTS=1, the orchestrator's UserPromptSubmit hook that
# attaches the pending events to the prompt it is about to take (`bosun events --prompt`, lib/events.py).
# `|| true` and stderr dropped: an exit 2 from that hook erases the prompt, and a window outlives the
# version that wrote its hook (`bosun update --back` to one without --prompt answers with a usage error).
events_prompt_hook_settings() {
  [ "$BOSUN_EVENTS_ENABLED" = "1" ] && [ "$BOSUN_EVENTS_IN_PROMPTS" = "1" ] || return 0
  jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" events --prompt)2>/dev/null || true" \
    '{hooks: {UserPromptSubmit: [{hooks: [{type: "command", command: $command, timeout: 10}]}]}}'
}

# The orchestrator may read the install, and the versions folder beside it where there is one (a read
# through the link is of the folder it leads to): an update's prompt asks it to re-read files there
# (policy.md, the task files), and Claude Code asks first before it reads outside its working directories,
# which would keep the update waiting at that question. Read rules only, added to its settings' own allow
# list: it may read there, nothing more. Not --add-dir, which would let it edit there as in its working
# directory, and whose path inside the install would put every file of it in the launch's fingerprint.
install_read_settings() {
  local dirs=("$BOSUN_INSTALL")
  [ -d "$BOSUN_INSTALL-versions" ] && dirs+=("$BOSUN_INSTALL-versions")
  # An absolute path is written //<path> in a permission rule.
  jq -cn '{permissions: {allow: [$ARGS.positional[] | "Read(/\(.)/**)"]}}' --args "${dirs[@]}"
}

# The orchestrator may read the photos sent from the phone (lib/phone_photos.py), to route their item (the
# owner's choice, decision:task:2026-12-08/1amcsr/f7krmk): a Read rule for that folder only, as for the install.
# A repo window gets its copies in its own worktrees folder from bosun delegate instead.
photos_read_settings() {
  # An absolute path is written //<path> in a permission rule.
  jq -cn --arg dir "$BOSUN_STATE_DIR/phone-attachments" '{permissions: {allow: ["Read(/\($dir)/**)"]}}'
}

# The orchestrator may read the files repo windows reported, which `bosun ledger report` keeps in bosun's state
# folder (lib/findings.py) so that they outlive the worktree they were written in: a report's result names the
# copy there. A Read rule for that folder only, as for the photos.
findings_read_settings() {
  # An absolute path is written //<path> in a permission rule.
  jq -cn --arg dir "$BOSUN_STATE_DIR/findings" '{permissions: {allow: ["Read(/\($dir)/**)"]}}'
}

# The orchestrator's PreToolUse guard (`bosun guard`, lib/guard.py), from the bosun that launches the window
# (BOSUN_CMD: a checkout's own, the install link's for an install), for the orchestrator and `bosun chores
# --dry-run` alike. Not in orchestrator/settings.json, whose hook named the installed bosun's, so a checkout's
# rehearsal ran another version's guard, and a site's own settings file dropped it unless it copied the hook.
guard_hook_settings() {
  jq -cn --arg command "$(printf '%q' "$BOSUN_CMD") guard" \
    '{hooks: {PreToolUse: [{matcher: "Bash|mcp__.*", hooks: [{type: "command", command: $command}]}]}}'
}

approvals_hook_settings() {
  [ "$BOSUN_APPROVALS_ENABLED" = "1" ] || return 0
  jq -cn --arg guard "$(printf '%q ' "$BOSUN_CMD" guard)" '
    def hook($mode; $timeout): [{matcher: "Bash|mcp__.*", hooks: [{type: "command", command: ($guard + $mode), timeout: $timeout}]}];
    {hooks: {
      PreToolUse: hook("--approvals"; 30),
      PermissionRequest: hook("--permission-request"; 30),
      PostToolUse: hook("--post-tool-use"; 10),
      PostToolUseFailure: hook("--post-tool-use"; 10),
      Stop: [{hooks: [{type: "command", command: ($guard + "--stop 2>/dev/null || true"), timeout: 15}]}]
    }}'
}

# The settings a repo session on Claude Code gets on top of its model and effort: with
# BOSUN_EVENTS_ENABLED=1, the UserPromptSubmit hook that records what you type in <window> (`bosun
# hook`); with BOSUN_COMPACT_CONTEXT=1 the compaction hook (compact_hook_settings); and with
# BOSUN_HOOK_SIGNALS=1 the signal hooks (signal_hook_settings). The last two are on by default. Given its
# conversation's name, the hook that follows it across /clear (session_hook_settings), always.
# Nothing when all three are off and no name is given. Its worktrees folder is lib/launch/claude.sh's
# (worktrees_folder_settings).
repo_session_settings() { # <window> [<conversation>]
  {
    if [ "$BOSUN_EVENTS_ENABLED" = "1" ]; then
      jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" hook user-prompt --window "$1")" \
        '{hooks: {UserPromptSubmit: [{hooks: [{type: "command", command: $command, timeout: 10}]}]}}'
    fi
    compact_hook_settings --window "$1"
    session_hook_settings "$1" "${2:-}"
    signal_hook_settings "$1"
    bridge_hook_settings "$1"
  } | merge_settings
}

# The folder a repo window's worktrees go in, beside its repository's main working tree: <parent>/<its
# name>.worktrees, so ~/Development/exporter.worktrees for a window in ~/Development/exporter, in a folder
# under it, or in one of its linked worktrees (no nesting). The main tree is the folder that holds the
# repository's common git folder when that is a .git; anything else (a bare repository's worktree, a
# submodule) goes by its own top folder. Nothing outside a git repository, for a top folder that is your home
# folder, or one whose parent is /. Read-only git and the path only: building a launch's arguments never
# writes to the disk (launch --fingerprint and a dry run build them too). A real launch makes the folder
# before its agent starts (make_worktrees_folder, libexec/bosun-launch), and each agent's module grants it its
# way.
worktrees_folder() {
  local common top parent
  common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null </dev/null)" || return 0
  case "$common" in
    */.git) top="${common%/.git}" ;;
    *) top="$(git rev-parse --show-toplevel 2>/dev/null </dev/null)" || return 0 ;;
  esac
  [ -n "$top" ] && [ "$top" != "$HOME" ] && [ "$top" != "$(cd "$HOME" 2>/dev/null && pwd -P)" ] || return 0
  parent="$(dirname "$top")"
  case "$parent" in "" | / | .) return 0 ;; esac
  printf '%s/%s.worktrees\n' "$parent" "$(basename "$top")"
}

# The repositories of bosun's windows, each once: "<its main working tree>\t<its worktrees folder>"
# (worktrees_folder), for `bosun worktrees` and the watchdog's disk checks. A window whose folder is in no git
# repository, or whose sessions file cannot be read, adds nothing.
window_repos() {
  local dir seen=" " top folder
  while IFS=$'\t' read -r _ dir _; do
    [ -d "$dir" ] || continue
    folder="$(cd "$dir" && worktrees_folder)" || continue
    [ -n "$folder" ] || continue
    case "$seen" in *" $folder "*) continue ;; esac
    seen="$seen$folder "
    top="$(dirname "$folder")/$(basename "$folder" .worktrees)"
    printf '%s\t%s\n' "$top" "$folder"
  done < <(window_specs 2>/dev/null)
}

# bosun's own big folders, which a disk alert names, one per line: the windows' worktrees folders that exist,
# and the Mac VM suites' kept runs (tests/sandbox/mac.sh's, on a Mac that runs them).
bosun_folders() {
  local folder
  while IFS=$'\t' read -r _ folder; do
    [ -d "$folder" ] && printf '%s\n' "$folder"
  done < <(window_repos)
  [ -d "$HOME/Library/Logs/bosun-sandbox" ] && printf '%s\n' "$HOME/Library/Logs/bosun-sandbox"
  return 0
}

# With BOSUN_HOOK_SIGNALS=1, async hooks that record Claude Code's own signals for <window>
# (`bosun hook signal`): they never block or change anything, so the session never waits on them. A tool
# call's start and end are recorded only for the tools a permission can ask for (SIGNAL_CALL_TOOLS): the
# call a prompt is about, by its id, while the transcript lags (lib/claude_prompts.py).
SIGNAL_CALL_TOOLS="Bash|Edit|Write|MultiEdit|NotebookEdit|Read|Glob|Grep|WebFetch|WebSearch|AskUserQuestion|ExitPlanMode|mcp__.*"
signal_hook_settings() { # <window>
  [ "$BOSUN_HOOK_SIGNALS" = "1" ] || return 0
  jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" hook signal --window "$1")" --arg tools "$SIGNAL_CALL_TOOLS" '
    {type: "command", command: $command, async: true, timeout: 10} as $run
    | [{hooks: [$run]}] as $hook | [{matcher: $tools, hooks: [$run]}] as $call
    | {hooks: {Notification: $hook, PermissionRequest: $hook, Stop: $hook, StopFailure: $hook,
        SessionStart: $hook, SessionEnd: $hook, PreToolUse: $call, PostToolUse: $call, PostToolUseFailure: $call}}'
}

# The PermissionRequest hook that takes the phone's answer to a question or a Bash command in <window> (`bosun
# hook decide`, lib/claude_bridge.py; design: docs/design/prompt-answers.md): with BOSUN_PHONE_BRIDGE=1, or auto
# while the phone relay is on (its plist there), and only with the signal hooks, which it binds a request to its
# call by. Sync, as it must be to answer, with an hour's timeout: it waits while the dialog shows, and a hook
# that prints nothing or times out leaves the dialog to the keyboard, which answers it as before.
BRIDGE_TOOLS="Bash|AskUserQuestion"
BRIDGE_TIMEOUT_SECONDS=3600 # lib/claude_bridge.py's HOOK_TIMEOUT_SECONDS
bridge_wanted() { [ "$BOSUN_HOOK_SIGNALS" = "1" ] && phone_bridge_on; }
# Whether bosun's hooks ask the phone (BOSUN_PHONE_BRIDGE): 1, or auto while the phone relay is installed.
phone_bridge_on() {
  case "$BOSUN_PHONE_BRIDGE" in
    1) return 0 ;;
    auto) [ -e "$(relay_plist)" ] ;;
    *) return 1 ;;
  esac
}
# The seconds an agent's hook that runs before its own prompt holds a command for the phone, now: 0 unless
# the phone bridge is on (read by each run of the hook, so the relay going on or off counts at once).
phone_hook_wait() {
  if phone_bridge_on; then echo "${BOSUN_PHONE_HOOK_WAIT_SECONDS:-0}"; else echo 0; fi
}
bridge_hook_settings() { # <window>
  bridge_wanted || return 0
  jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" hook decide --window "$1")" --arg tools "$BRIDGE_TOOLS" \
    --argjson timeout "$BRIDGE_TIMEOUT_SECONDS" \
    '{hooks: {PermissionRequest: [{matcher: $tools, hooks: [{type: "command", command: $command, timeout: $timeout}]}]}}'
}

# The SessionStart hook that moves bosun's record of <conversation> to the conversation that follows a /clear
# in <window> (`bosun hook session`, claude_state.follow), always on in bosun's Claude launches: only there,
# so it never runs in a conversation bosun did not launch. Sync, so the record has moved before the next
# prompt; short, and it always exits 0, so it never holds up or fails the session's start. Nothing without a
# name (`bosun doctor` asks for the rest of the settings).
session_hook_settings() { # <window> <conversation>
  [ -n "$2" ] || return 0
  jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" hook session --window "$1" --conversation "$2")" \
    '{hooks: {SessionStart: [{hooks: [{type: "command", command: $command, timeout: 10}]}]}}'
}

# With BOSUN_COMPACT_CONTEXT=1, the SessionStart hook (matcher compact) that adds back what the
# window holds once Claude Code compacts its conversation (`bosun hook compact-context`).
compact_hook_settings() { # --window <window> | --orchestrator
  [ "$BOSUN_COMPACT_CONTEXT" = "1" ] || return 0
  jq -cn --arg command "$(printf '%q ' "$BOSUN_CMD" hook compact-context "$@")" \
    '{hooks: {SessionStart: [{matcher: "compact", hooks: [{type: "command", command: $command, timeout: 15}]}]}}'
}

# Settings objects on stdin (one per line) merged into one: keys from later ones win, hooks for the
# same event are concatenated. Prints nothing when there is nothing to merge.
merge_settings() {
  # shellcheck disable=SC2016  # a jq program, not shell
  jq -cs "$PERMISSION_LISTS_JQ"'
    reduce .[] as $s ({}; . as $before | (. * ($s | del(.hooks))) as $merged
      | $merged | .hooks = (reduce (($s.hooks // {}) | to_entries[]) as $e ($merged.hooks // {};
          .[$e.key] = ((.[$e.key] // []) + $e.value))) | lists_kept($before; $s))
    | if .hooks == {} then del(.hooks) else . end
    | select(. != {})'
}

# jq's `*` replaces a list: a settings object's permission lists (allow, deny, ask, additionalDirectories) and
# auto mode's (autoMode's environment, allow, soft_deny, hard_deny) are made the first one's, then the second
# one's added, each entry once, in that order.
# shellcheck disable=SC2016  # a jq program, not shell
PERMISSION_LISTS_JQ='def lists_kept($first; $second): reduce (["permissions", "allow"], ["permissions", "deny"],
  ["permissions", "ask"], ["permissions", "additionalDirectories"], ["autoMode", "environment"], ["autoMode", "allow"],
  ["autoMode", "soft_deny"], ["autoMode", "hard_deny"]) as $k (.;
  if ($first | getpath($k)) == null and ($second | getpath($k)) == null then .
  else setpath($k; reduce ((($first | getpath($k)) // []) + (($second | getpath($k)) // []))[] as $rule
    ([]; if any(.[]; . == $rule) then . else . + [$rule] end)) end);'

# Sets autocompact_flag to `--autocompact <n>` for window <name>: the orchestrator's setting, else
# its sessions.yml `autocompact`, else BOSUN_AUTOCOMPACT_TOKENS; empty when that is empty or 0.
set_autocompact_flag() { # <name>
  local tokens
  if is_orchestrator "$1"; then
    tokens="$BOSUN_ORCHESTRATOR_AUTOCOMPACT_TOKENS"
  else
    tokens="$(window_autocompact "$1")"
  fi
  autocompact_flag=()
  if [ -z "$tokens" ] || [ "$tokens" = "0" ]; then return 0; fi
  valid_autocompact "$tokens" || die "autocompact for $1 must be auto or 100000-1000000 tokens (got '$tokens')"
  autocompact_flag=(--autocompact "$tokens")
}

valid_autocompact() { [ "$1" = "auto" ] || { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge 100000 ] && [ "$1" -le 1000000 ]; }; }

# Window <name>'s sessions.yml `autocompact`, else BOSUN_AUTOCOMPACT_TOKENS.
window_autocompact() { # <name>
  [ -f "$BOSUN_SESSIONS_FILE" ] || {
    printf '%s\n' "$BOSUN_AUTOCOMPACT_TOKENS"
    return 0
  }
  read_sessions '
    entry = entries.find { |s| s["name"] == ARGV[1] } || {}
    puts entry.key?("autocompact") ? entry["autocompact"].to_s : ARGV[2]' \
    "$1" "$BOSUN_AUTOCOMPACT_TOKENS" 2>/dev/null ||
    printf '%s\n' "$BOSUN_AUTOCOMPACT_TOKENS"
}

# Sets permissions_mode (default or skip), permissions_allow (a JSON list of command prefixes),
# permissions_env_allow (the same, a prefix a line) and permissions_label ("" for the default) for window <name>,
# from its sessions.yml entry's `permissions` and `allow` alone (lib/window_permissions.py; docs/permissions.md,
# "Per-window permissions"); the orchestrator's are always the default. Once per process, in the launch's own
# shell: a value bosun does not know stops the launch (launch_refused), as a connectors list does.
set_window_permissions() { # <name>
  [ "${permissions_window-}" = "$1" ] && return 0
  local found='{"mode": "default", "allow": [], "env_allow": "", "label": ""}'
  if ! is_orchestrator "$1"; then
    found="$(python3 "$BOSUN_ROOT/lib/window_permissions.py" --sessions-file "$BOSUN_SESSIONS_FILE" \
      --window "$1" 2>&1)" || launch_refused "$1" "${found%%$'\n'*}" lib/window_permissions.py
  fi
  if ! permissions_mode="$(jq -r .mode <<<"$found")" || ! permissions_allow="$(jq -c .allow <<<"$found")" ||
    ! permissions_env_allow="$(jq -r .env_allow <<<"$found")" || ! permissions_label="$(jq -r .label <<<"$found")"; then
    launch_refused "$1" "could not read its permissions" lib/window_permissions.py
  fi
  permissions_window="$1"
}

# Sets kept_flags to the words of <flags> without each of the options <valued> (and the value after it, or given
# as <option>=<value>) and without each of the flags <bare>: what a window with `permissions: skip` keeps of the
# flags BOSUN_<AGENT>_FLAGS gives every window, so that its agent's own permission flags never meet the skip flag.
flags_without() { # <flags> <valued options, space-separated> <bare flags, space-separated>
  local word words=() drop_next=0
  kept_flags=()
  read -ra words <<<"$1"
  for word in ${words[@]+"${words[@]}"}; do
    if [ "$drop_next" = 1 ]; then
      drop_next=0
      continue
    fi
    case " $2 " in *" $word "*)
      drop_next=1
      continue
      ;;
    esac
    case "$word" in *=*) case " $2 " in *" ${word%%=*} "*) continue ;; esac ;; esac
    case " $3 " in *" $word "*) continue ;; esac
    kept_flags+=("$word")
  done
}

# What a launch of window <name> says of its permissions (set_window_permissions), just before its agent starts:
# a warning in the log for any but the default, and the window's pane border, which shows it as long as the
# window runs; a default launch takes an earlier launch's border off. The label is kept in the window option
# @bosun-permissions, which `bosun context` lists. Outside tmux, only the log. Never fails the launch.
PERMISSIONS_OPTION="@bosun-permissions"
show_window_permissions() { # <name>
  local pane="${TMUX_PANE-}" label="${permissions_label-}"
  if [ "${permissions_mode-}" = skip ]; then
    log "WARN: '$1' runs with no permission checks (permissions: skip in sessions.yml): its agent runs every command and edit without asking, with your credentials, and a prompt injection meets no check (docs/permissions.md)"
  elif [ -n "$label" ]; then
    log "'$1' runs these commands without asking ($label in sessions.yml)"
  fi
  [ -n "$pane" ] || return 0
  if [ -n "$label" ]; then
    tmux_cmd set-option -w -t "$pane" "$PERMISSIONS_OPTION" "$label" \; \
      set-option -w -t "$pane" pane-border-format " #[reverse] #{$PERMISSIONS_OPTION} #[default] " \; \
      set-option -w -t "$pane" pane-border-status top >/dev/null 2>&1 ||
      log "warning: '$1': could not show its permissions on its pane border"
  else
    tmux_cmd show-options -w -v -t "$pane" "$PERMISSIONS_OPTION" 2>/dev/null | grep -q . || return 0
    tmux_cmd set-option -w -u -t "$pane" "$PERMISSIONS_OPTION" \; \
      set-option -w -u -t "$pane" pane-border-format \; \
      set-option -w -u -t "$pane" pane-border-status >/dev/null 2>&1 || true
  fi
}

# Window <name>'s list of the MCP servers and connectors it may reach (docs/design/connectors.md): the
# orchestrator's BOSUN_ORCHESTRATOR_CONNECTORS; else its sessions.yml `connectors`; else BOSUN_CONNECTORS
# (window_list).
window_connectors() { # <name>
  window_list "$1" connectors "$BOSUN_ORCHESTRATOR_CONNECTORS" BOSUN_CONNECTORS
}

# Window <name>'s list of the plugins of mine it loads (docs/design/connectors.md, "Plugins"): the
# orchestrator's BOSUN_ORCHESTRATOR_PLUGINS; else its sessions.yml `plugins`; else BOSUN_PLUGINS (window_list).
window_plugins() { # <name>
  window_list "$1" plugins "$BOSUN_ORCHESTRATOR_PLUGINS" BOSUN_PLUGINS
}

# Window <name>'s list under sessions.yml key <key>: <orchestrator's> for the orchestrator; else its entry's
# <key> (a string as written, a list joined with ", ", [] for none); else the value of the config key
# <default key>. Fails when sessions.yml cannot be read, so a window never gets the default its entry
# narrowed, and on a value that is neither a string nor a list of strings (`connectors: no` is YAML's false)
# or a list entry that holds a comma, which the list's reader would split into two names: it says which, on
# stderr.
window_list() { # <name> <key> <orchestrator's> <default key>
  if is_orchestrator "$1"; then
    printf '%s\n' "$3"
    return 0
  fi
  [ -f "$BOSUN_SESSIONS_FILE" ] || {
    printf '%s\n' "${!4}"
    return 0
  }
  read_sessions '
    entry = entries.find { |s| s["name"] == ARGV[1] } || {}
    value = entry.fetch(ARGV[2], ARGV[3])
    names = value.is_a?(Array) ? value : [value]
    unless names.all? { |name| name.is_a?(String) } && !(value.is_a?(Array) && names.any? { |name| name.include?(",") })
      cannot "the #{ARGV[2]} of #{ARGV[1]} must be a comma-separated string or a list of names, " \
        "none holding a comma (it is #{value.inspect}): [] for none, " \
        "or leave the key out for #{ARGV[4]}"
    end
    puts names.join(", ")' "$1" "$2" "${!4}" "$4" || {
    printf '%s: %s\n' "$BOSUN_SESSIONS_FILE" "$sessions_cause" >&2
    return 1
  }
}

# Sets connector_settings_json to the Claude Code settings that limit window <name>, launched in this
# folder, to its list (window_connectors): {"allowedMcpServers": [...]}, or {} for `all`. Once per
# process: a launch builds its arguments twice, and the second time reuses the first lookup. Call it in
# the shell itself, not in $(...), which would lose both the result and a die. With CONNECTOR_LOOKUP=0
# (`launch --fingerprint`) it runs no lookup and alerts nobody.
set_connector_settings() { # <name>
  [ "${connector_settings_window-}" = "$1" ] && return 0
  local list alert=0
  list="$(window_connectors "$1")" || die "could not read the connectors of '$1' in $BOSUN_SESSIONS_FILE"
  is_orchestrator "$1" && [ "${CONNECTOR_LOOKUP:-1}" != 0 ] && alert=1
  connector_settings_json="$(resolve_connectors "$1" "$list" "$PWD" "$alert")" ||
    launch_refused "$1" "its connectors were refused or could not be resolved" lib/connectors_claude.py
  connector_settings_list="$list" # its list as read, for set_plugin_settings
  connector_settings_window="$1"
}

# Window <name>'s settings from set_connector_settings, printed. It never resolves them itself: in $(...),
# where it runs, a die would be lost and the window started without its limit, so a window that
# set_connector_settings did not resolve in the shell itself is refused.
connector_settings() { # <name>
  [ "${connector_settings_window-}" = "$1" ] ||
    die "the connectors of '$1' were not resolved before its settings were built (set_connector_settings)"
  printf '%s\n' "$connector_settings_json"
}

# Sets plugin_settings_json to the Claude Code settings that hold window <name>, launched in this folder, to
# its plugin list (window_plugins), as resolve_plugins makes them: {"enabledPlugins": {...}}, or {} for
# `all`. Its connectors list is the one set_connector_settings read, when it ran for this window. The
# orchestrator's settings file (BOSUN_ORCHESTRATOR_SETTINGS, read from this version's folder as
# build_model_effort_args reads it) keeps the plugins it enables on. Once per process, as
# set_connector_settings, and in the shell itself, not in $(...), which would lose both the result and a die.
# Reads files only, so a fingerprint (CONNECTOR_LOOKUP=0) runs it as a launch does.
set_plugin_settings() { # <name>
  [ "${plugin_settings_window-}" = "$1" ] && return 0
  local list connectors="${connector_settings_list-}" site=""
  list="$(window_plugins "$1")" || die "could not read the plugins of '$1' in $BOSUN_SESSIONS_FILE"
  if [ "${connector_settings_window-}" != "$1" ]; then
    connectors="$(window_connectors "$1")" || die "could not read the connectors of '$1' in $BOSUN_SESSIONS_FILE"
  fi
  is_orchestrator "$1" && site="${BOSUN_ORCHESTRATOR_SETTINGS/#"$BOSUN_INSTALL"\//$BOSUN_ROOT/}"
  plugin_settings_json="$(resolve_plugins "$1" "$list" "$connectors" "$PWD" "$site")" ||
    launch_refused "$1" "its plugins were refused or could not be resolved" lib/plugins_claude.py
  plugin_settings_window="$1"
}

# Window <name>'s settings from set_plugin_settings, printed; refused, as connector_settings is, for a window
# set_plugin_settings did not resolve in the shell itself.
plugin_settings() { # <name>
  [ "${plugin_settings_window-}" = "$1" ] ||
    die "the plugins of '$1' were not resolved before its settings were built (set_plugin_settings)"
  printf '%s\n' "$plugin_settings_json"
}

# The Claude Code settings that hold <window> to <plugin list>, given its <connector list> (a plugin they need
# stays on) and, for the orchestrator, its <settings file> (a plugin it enables stays on), as
# lib/plugins_claude.py makes them in <dir>; its lines (a name not found, a plugin managed settings force on, a
# settings file that does not parse) are logged (log_connector_lines). Prints nothing and fails on a list it
# cannot read, on an installed_plugins.json that does not parse, on a failure of its own, and on anything but
# one JSON object: {} for `all` (lists_everything), else one with an enabledPlugins object, so a garbled
# answer is never taken for no limit.
resolve_plugins() { # <window> <plugin list> <connector list> <dir> [settings file]
  local errors json code=0
  local -a site=()
  [ -z "${5:-}" ] || site=(--settings-file "$5")
  errors="$(mktemp "${TMPDIR:-/tmp}/bosun-plugins.XXXXXX")" || return 1
  # Each list is its own argument, so one that starts with "-" is no flag.
  json="$(python3 "$BOSUN_ROOT/lib/plugins_claude.py" --plugins="$2" --connectors="$3" --cwd "$4" \
    ${site[@]+"${site[@]}"} 2>"$errors")" || code=$?
  log_connector_lines "$1" "$errors"
  [ "$code" = 0 ] || note_reason "$errors"
  rm -f "$errors"
  [ "$code" = 0 ] && plugin_settings_valid "$2" "$json" || return 1
  printf '%s\n' "$json"
}

# Whether <resolver output> is what lib/plugins_claude.py prints for <plugin list>: {} for `all`, else one JSON
# object whose enabledPlugins is an object of `false`s.
plugin_settings_valid() { # <plugin list> <resolver output>
  jq -se 'length == 1 and (.[0] | type == "object")' <<<"$2" >/dev/null 2>&1 || return 1
  if lists_everything "$1"; then
    jq -e '. == {}' <<<"$2" >/dev/null 2>&1
  else
    jq -e '.enabledPlugins | type == "object" and all(.[]; . == false)' <<<"$2" >/dev/null 2>&1
  fi
}

# The Claude Code settings that limit <window> to <list>, as lib/connectors_claude.py resolves them in <dir>: it
# runs `claude mcp list` there only for a name nothing else resolves, never with CONNECTOR_LOOKUP=0 (then
# from what earlier lookups kept). Its lines are logged (log_connector_lines). A name not found is left out;
# with <alert> 1, `bosun alert` says which (alert_missing_connectors). Prints nothing and fails on a list it
# cannot read, on one that another settings scope of <dir> would widen (lib/connectors_claude.py says which), and
# on anything but a JSON object with an allowedMcpServers list, which only `all` may lack (R7: a failure
# is never taken for `all`).
resolve_connectors() { # <window> <list> <dir> <alert: 0|1>
  local work json code=0
  local -a kept_only=()
  [ "${CONNECTOR_LOOKUP:-1}" = 0 ] && kept_only=(--kept-only)
  work="$(mktemp -d "${TMPDIR:-/tmp}/bosun-connectors.XXXXXX")" || return 1
  json="$(python3 "$BOSUN_ROOT/lib/connectors_claude.py" --agent-bin "$BOSUN_CLAUDE_BIN" --list="$2" \
    --cwd "$3" --state-dir "$BOSUN_STATE_DIR" --missing-to "$work/missing.json" \
    ${kept_only[@]+"${kept_only[@]}"} 2>"$work/errors")" || code=$?
  log_connector_lines "$1" "$work/errors"
  if [ "$code" -lt 2 ] && connector_settings_valid "$2" "$json"; then
    [ "$code" = 1 ] && [ "$4" = 1 ] && alert_missing_connectors "$1" "$work/missing.json" "$2"
    rm -rf "$work"
    printf '%s\n' "$json"
    return 0
  fi
  [ "$code" -lt 2 ] || note_reason "$work/errors"
  rm -rf "$work"
  return 1
}

# Whether <resolver output> is what lib/connectors_claude.py prints for <list>: one JSON object, holding an
# allowedMcpServers list unless <list> is `all` (lists_everything), the only list that may have no limit.
connector_settings_valid() { # <list> <resolver output>
  jq -se 'length == 1 and (.[0] | type == "object")' <<<"$2" >/dev/null 2>&1 || return 1
  lists_everything "$1" || jq -e '.allowedMcpServers | type == "array"' <<<"$2" >/dev/null 2>&1
}

# Whether a window's <list> is `all`, which lifts its limit (spaces aside). A resolver's answer of no limit
# is taken for that list only, so another spelling of it is refused, never taken for no limit.
lists_everything() { [ "${1//[[:space:]]/}" = all ]; } # <list>

# The day's launch log: what a window's launch says beyond its screen (connectors' lines, alerts' output).
launch_log() { echo "$BOSUN_LOG_DIR/launch-$(date +%F).log"; }

# <window>'s lines from its agent's connectors module (lib/connectors_<agent>.py; <file>, its stderr: a name
# not found, a lookup that failed, a list refused) logged where the launch's own go (stderr, the window's
# screen, and log()'s day's file), but not in the file for a fingerprint (CONNECTOR_LOOKUP=0), which starts
# nothing.
log_connector_lines() {                      # <window> <file>
  local line LOG_TO_FILE="${LOG_TO_FILE:-1}" # log() reads it: a fingerprint's lines stay off the file
  [ "${CONNECTOR_LOOKUP:-1}" = 0 ] && LOG_TO_FILE=0
  while IFS= read -r line; do log "$1: $line"; done <"$2" >&2
}

# `bosun alert` that <window> started without the names lib/connectors_claude.py left out (<missing file>, a JSON
# array; all of <list> if it cannot be read). Detached, its output in the day's launch log: never on the
# window's screen, never a child of the agent the launch becomes, never holding a $(...) open.
alert_missing_connectors() { # <window> <missing file> <list>
  local names log_file
  names="$(jq -er 'if type == "array" and length > 0 then join(", ") else error end' "$2" 2>/dev/null)" || names="$3"
  log_file="$(launch_log)"
  log "$1: alerting you that it started without connector(s) it may use: $names (see $log_file)" >&2
  ("$BOSUN" alert "$1: started without connector(s) it may use: $names" </dev/null >>"$log_file" 2>&1 &)
}

# Dies unless the launch settings in model_effort_args (build_model_effort_args) hold <connector JSON>'s
# allowedMcpServers when it has one: a merge that failed must never start a window with every server. A
# <connector JSON> jq cannot read is refused too, never taken for one with no limit to check.
require_connector_limit() { # <window> <connector JSON>
  local i settings='{}' has=0
  jq -e 'has("allowedMcpServers")' <<<"$2" >/dev/null 2>&1 || has=$?
  case "$has" in
    0) ;;
    1) return 0 ;;
    *) die "the connector settings of '$1' cannot be read; not starting it with every server" ;;
  esac
  for ((i = 0; i < ${#model_effort_args[@]}; i++)); do
    [ "${model_effort_args[$i]}" != --settings ] || settings="${model_effort_args[$((i + 1))]}"
  done
  jq -e --argjson want "$2" '.allowedMcpServers == $want.allowedMcpServers' <<<"$settings" >/dev/null 2>&1 ||
    die "the launch settings of '$1' lost its connector limit; not starting it with every server"
}

# Dies unless the launch settings in model_effort_args hold every `false` of <plugin JSON>'s enabledPlugins
# (set_plugin_settings): a merge that lost one must never start a window with a plugin its list leaves out.
require_plugin_limit() { # <window> <plugin JSON>
  local i settings='{}'
  jq -e 'has("enabledPlugins")' <<<"$2" >/dev/null 2>&1 || return 0
  for ((i = 0; i < ${#model_effort_args[@]}; i++)); do
    [ "${model_effort_args[$i]}" != --settings ] || settings="${model_effort_args[$((i + 1))]}"
  done
  jq -e --argjson want "$2" '(.enabledPlugins // {}) as $have | $want.enabledPlugins | to_entries
    | all(.[]; $have[.key] == false)' <<<"$settings" >/dev/null 2>&1 ||
    die "the launch settings of '$1' lost its plugin limit; not starting it with every plugin"
}

# The bosun window this command runs in (from tmux's TMUX_PANE, when the pane belongs to the
# bosun tmux server), or nothing.
caller_window() {
  [ -n "${TMUX_PANE:-}" ] && [ -n "${TMUX:-}" ] || return 0
  [ "$(basename "${TMUX%%,*}")" = "${BOSUN_TMUX_SOCKET:-default}" ] || return 0
  tmux_cmd display-message -p -t "$TMUX_PANE" '#{window_name}' 2>/dev/null
}

source "$BOSUN_ROOT/lib/agents.sh"

# lib/login.py: whether Claude Code is still logged in, and whether a window's session gets real
# replies or only login errors.
claude_login() {
  BOSUN_STATE_DIR="$BOSUN_STATE_DIR" BOSUN_CLAUDE_BIN="$BOSUN_CLAUDE_BIN" \
    python3 "$BOSUN_ROOT/lib/login.py" "$@"
}

# owner/repo of the git repository in <dir>, from its origin remote URL.
repo_slug_of_dir() {
  local remote
  remote="$(git -C "$1" remote get-url origin 2>/dev/null)" || return 1
  sed -E 's#(\.git)?$##; s#^.*[:/]([^/:]+/[^/]+)$#\1#' <<<"$remote"
}

is_orchestrator() { [ -n "$BOSUN_ORCHESTRATOR" ] && [ "$1" = "$BOSUN_ORCHESTRATOR" ]; }

# Claude session name a window should be running: the orchestrator starts a fresh, dated
# conversation each day; every other window keeps its name, or the name of the fresh conversation
# `bosun refresh` last started for it (BOSUN_FRESH_CONVERSATIONS).
expected_session_name() {
  local recorded
  if is_orchestrator "$1"; then
    echo "$1-$(date +%F)"
  elif recorded="$(cat "$(conversation_file "$1")" 2>/dev/null)" && [ -n "$recorded" ]; then
    echo "$recorded"
  else
    echo "$1"
  fi
}

# Where a repo window's current conversation name is kept once refresh started a fresh one.
conversation_file() { echo "$BOSUN_STATE_DIR/conversations/$1"; }

# Whether the background work the agent <agent_pid> in window <name> runs is only `bosun pr-wait` runs, which
# its next conversation can start again (lib/carried_waits.py: its last turn's Stop signal). Prints them, one
# per line; otherwise fails, printing why not. With a conversation name, saves them for it (or clears any saved
# when there are none): the check-in loop hands them to that conversation (carried_waits_once in bosun-checkin).
only_pr_waits() { # <name> <agent_pid> [conversation to carry them into]
  local how=check
  [ -n "${3:-}" ] && how=carry
  python3 "$BOSUN_ROOT/lib/carried_waits.py" "$how" --state-dir "$BOSUN_STATE_DIR" --window "$1" --pid "$2" \
    ${3:+--conversation "$3"}
}

# The next fresh conversation name for window <name>: <name>-<date>-<n>.
next_conversation_name() { # <name>
  echo "$1-$(date +%F)-$(($(conversations_today "$1") + 1))"
}

conversations_today() { # <name>: how many fresh conversations it started today
  local recorded
  recorded="$(cat "$(conversation_file "$1")" 2>/dev/null)"
  case "$recorded" in
    "$1-$(date +%F)-"*) echo "${recorded##*-}" ;;
    *) echo 0 ;;
  esac
}

# Seconds from now until BOSUN_AWAKE_UNTIL, the end of the current awake window. An end at or
# before BOSUN_START_TIME is past midnight (01:00 = 1 am): the coming one, so tonight's when it
# has passed today, or today's when yesterday's window is still running.
seconds_until_awake_end() {
  local -r seconds_per_day=86400
  local target now
  target="$(date -j -f '%Y-%m-%d %H:%M:%S' "$(date +%F) $BOSUN_AWAKE_UNTIL:00" +%s)" || return 1
  now="$(date +%s)"
  if [[ ! "$BOSUN_AWAKE_UNTIL" > "$BOSUN_START_TIME" ]] && [ "$target" -le "$now" ]; then
    target=$((target + seconds_per_day))
  fi
  echo $((target > now ? target - now : 0))
}

# The morning run's log for now (lib/awake.py's morning-log, the one owner of its name): the workday's, the day the
# awake window that now is in began, so a run past midnight in a window that runs past it is that day's, as the
# watchdog, the status and the console read it.
morning_log_file() {
  local name
  if ! name="$(python3 "$BOSUN_ROOT/lib/awake.py" morning-log --days "$BOSUN_DAYS" --start "$BOSUN_START_TIME" --until "$BOSUN_AWAKE_UNTIL" 2>/dev/null)" || [ -z "$name" ]; then
    name="morning-$(date +%F).log" # today's: the run still has its log
    log "WARN: lib/awake.py did not name the morning log; using $name" >&2
  fi
  echo "$BOSUN_LOG_DIR/$name"
}

# Seconds left in the awake window that now is in: the one rule (lib/awake.py, which the watchdog and the status
# use too), so `bosun morning --now` and they agree on what "inside" is. Exits 3 (awake.OUTSIDE) printing
# nothing outside every window; 2 printing one line when BOSUN_DAYS, BOSUN_START_TIME or BOSUN_AWAKE_UNTIL does
# not parse; any other status is a failure of the command itself.
awake_seconds_left() {
  python3 "$BOSUN_ROOT/lib/awake.py" remaining --days "$BOSUN_DAYS" --start "$BOSUN_START_TIME" --until "$BOSUN_AWAKE_UNTIL"
}

# Seconds from now until HH:MM today (0 if already past).
seconds_until() {
  local target now
  target="$(date -j -f '%Y-%m-%d %H:%M:%S' "$(date +%F) $1:00" +%s)" || return 1
  now="$(date +%s)"
  echo $((target > now ? target - now : 0))
}

# Run a command, killing it after N seconds. Returns the command's exit code (143 on timeout).
run_with_timeout() {
  local seconds="$1" pid watcher rc
  shift
  "$@" &
  pid=$!
  (sleep "$seconds" && kill "$pid") 2>/dev/null &
  watcher=$!
  wait "$pid"
  rc=$?
  pkill -P "$watcher" 2>/dev/null
  kill "$watcher" 2>/dev/null
  return "$rc"
}

# Whether the check-in loop (`bosun checkin --loop`) runs under tmux pane <pane_pid>.
checkin_loop_running() { [ -n "$(checkin_loop_pid "$1")" ]; }

# The pid of the check-in loop in tmux pane <pane_pid> (the pane's own process, or one under it), if
# one runs there: the outermost process showing its command line (its subshells show the same one).
checkin_loop_pid() {
  local pid
  for pid in "$1" $(descendants "$1"); do
    ps -o command= -p "$pid" 2>/dev/null | grep -q "bosun-checkin --loop" || continue
    ps -o command= -p "$(ps -o ppid= -p "$pid")" 2>/dev/null | grep -q "bosun-checkin --loop" && continue
    echo "$pid"
    return 0
  done
  return 1
}

# The processes under <pid>, one a line; without <skip> and those under it.
descendants() { # <pid> [skip]
  ps -Ao pid=,ppid= | awk -v root="$1" -v skip="${2:-}" '
    { parent[$1] = $2 }
    END {
      for (pid in parent) {
        p = pid
        while (p in parent && p != root && p != skip && p > 1) p = parent[p]
        if (p == root && pid != root) print pid
      }
    }'
}

# StartCalendarInterval XML for HH:MM on the given pmset-style days (e.g. MTWRF).
launchd_calendar_xml() {
  local hour=$((10#${1%%:*})) minute=$((10#${1##*:})) days="$2" i letter
  local weekday_letters="UMTWRFS"
  if [ "$days" = "MTWRFSU" ]; then
    printf '  <dict><key>Hour</key><integer>%d</integer><key>Minute</key><integer>%d</integer></dict>\n' "$hour" "$minute"
    return
  fi
  printf '  <array>\n'
  for ((i = 0; i < ${#days}; i++)); do
    letter="${days:i:1}"
    local prefix="${weekday_letters%%"$letter"*}"
    printf '    <dict><key>Weekday</key><integer>%d</integer><key>Hour</key><integer>%d</integer><key>Minute</key><integer>%d</integer></dict>\n' \
      "${#prefix}" "$hour" "$minute"
  done
  printf '  </array>\n'
}

# The EnvironmentVariables entries of a launchd plist: BOSUN_CONFIG_DIR plus KEY=VALUE pairs.
launchd_env_xml() {
  local pair env_xml=""
  for pair in "BOSUN_CONFIG_DIR=$BOSUN_CONFIG_DIR" "$@"; do
    env_xml+="    <key>${pair%%=*}</key><string>${pair#*=}</string>"$'\n'
  done
  printf '%s' "${env_xml%$'\n'}"
}

# The watchdog's launchd agent runs `bosun watchdog` every WATCHDOG_INTERVAL_SECONDS,
# independent of the tmux session. Its label is the morning job's plus ".watchdog".
WATCHDOG_INTERVAL_SECONDS=300
watchdog_label() { echo "$BOSUN_LAUNCHD_LABEL.watchdog"; }
watchdog_plist() { echo "$HOME/Library/LaunchAgents/$(watchdog_label).plist"; }

# The settings lib/watchdog.py reads. load_config does not export them, so `watchdog` and `console`
# pass them explicitly, from settings_lines.
WATCHDOG_SETTINGS="BOSUN_STATE_DIR BOSUN_LOG_DIR BOSUN_SESSION_NAME BOSUN_ORCHESTRATOR
  BOSUN_DAYS BOSUN_START_TIME BOSUN_WAKE_DELAY_MINUTES BOSUN_AWAKE_UNTIL
  BOSUN_ALERT_WAITING_MINUTES BOSUN_CHECKIN_MINUTES BOSUN_EVENTS_WITHOUT_CHECKINS
  BOSUN_WATCHDOG_GRACE_MINUTES
  BOSUN_WATCHDOG_DELEGATED_HOURS BOSUN_LONG_SHELL_HOURS BOSUN_WATCHDOG_ORCHESTRATOR_DOWN_MINUTES
  BOSUN_DISK_WARN_GB BOSUN_DISK_CRITICAL_GB
  BOSUN_WATCHDOG_ORCHESTRATOR_RESTART BOSUN_HOOK_SIGNALS BOSUN_LEARN_ENABLED BOSUN_LEARN_AT BOSUN_LEARN_TIMEOUT_MINUTES
  BOSUN_EVENTS_ENABLED BOSUN_EVENTS_INTERVAL_SECONDS BOSUN_SLACK_WATCH_ENABLED
  BOSUN_SLACK_WATCH_MINUTES BOSUN_SLACK_WATCH_MINUTES_OUTSIDE_HOURS BOSUN_CLAUDE_BIN BOSUN_CONTEXT_WARN_TOKENS
  BOSUN_OVERHEAD_WARN_SHARE BOSUN_MENU_APP"

# "NAME=value" for each setting named, one per line (for `env`).
settings_lines() { # <setting names...>
  local name
  for name in "$@"; do printf '%s=%s\n' "$name" "${!name}"; done
}

render_watchdog_plist() {
  ENV_XML="$(launchd_env_xml)" LABEL="$(watchdog_label)" INTERVAL="$WATCHDOG_INTERVAL_SECONDS" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"]).gsub("__INTERVAL__", ENV["INTERVAL"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-watchdog.plist"
}

# The learning agent runs `bosun learn --scheduled` daily at BOSUN_LEARN_AT on
# BOSUN_DAYS; install.sh loads it only with BOSUN_LEARN_ENABLED=1.
learn_label() { echo "$BOSUN_LAUNCHD_LABEL.learn"; }
learn_plist() { echo "$HOME/Library/LaunchAgents/$(learn_label).plist"; }

# `bosun wake-test`'s own job, which it removes when it finishes.
waketest_label() { echo "$BOSUN_LAUNCHD_LABEL.waketest"; }

# The console's launchd job, with BOSUN_CONSOLE_ALWAYS=1 (templates/launchd-console.plist). The marker file
# is its KeepAlive condition: `bosun start` makes it (console_mark_wanted); `bosun quit` removes it, and
# stops the console with `launchctl kill TERM gui/$(id -u)/$(console_label)`.
console_label() { echo "$BOSUN_LAUNCHD_LABEL.console"; }
console_wanted_marker() { echo "$BOSUN_STATE_DIR/console/wanted"; }

# Whether the console's job is one to restart: loaded, and wanted (its marker is there).
console_restartable() {
  [ -e "$(console_wanted_marker)" ] && job_loaded "$(console_label)"
}

# The console's job restarted, so that it serves the code now installed (`bosun update` runs this, from the
# new version, after the switch); nothing to do, and no failure, when it is not one to restart.
console_restart() {
  console_restartable || return 0
  launchctl kickstart -k "gui/$(id -u)/$(console_label)"
}

# The marker as BOSUN_CONSOLE_ALWAYS says: made with 1, removed otherwise.
console_mark_wanted() {
  local marker
  marker="$(console_wanted_marker)"
  if [ "$BOSUN_CONSOLE_ALWAYS" != "1" ]; then
    rm -f "$marker"
    return 0
  fi
  mkdir -p "$(dirname "$marker")" && chmod 700 "$(dirname "$marker")" && : >"$marker"
}

# The job that runs `bosun morning --now` (templates/launchd-now.plist): always there, started by nothing but
# a kickstart, which `bosun morning --now --background` makes (what the menu bar app's Start runs). launchd,
# not the caller, is then the parent of the morning run and of the tmux server and agents it starts, which
# decides whom macOS names in its privacy prompts.
now_label() { echo "$BOSUN_LAUNCHD_LABEL.now"; }

# The job that starts bosun's tmux server (templates/launchd-tmux.plist, start_tmux_server): always there, started by
# nothing but the kickstart a start makes when it finds no server, so that the server is launchd's and not the
# terminal app's that ran the start. Its plist names the socket; none for a socket it cannot carry plainly.
tmux_label() { echo "$BOSUN_LAUNCHD_LABEL.tmux"; }
tmux_plist() { echo "$HOME/Library/LaunchAgents/$(tmux_label).plist"; }
tmux_socket_plain() { [[ "$1" =~ ^[A-Za-z0-9._-]+$ ]]; } # <socket>

# The job that runs `bosun morning --at-login` (templates/launchd-login.plist) at login, while
# BOSUN_START_AT_LOGIN=1. launchd runs it at a reload too, so a reload leaves a marker the run tells it by.
login_label() { echo "$BOSUN_LAUNCHD_LABEL.login"; }
login_reload_marker() { echo "$BOSUN_STATE_DIR/login-reload"; }

# The menu bar app's Open at Login job (templates/launchd-app.plist): there while its plist is, which
# `bosun app login on` makes and `login off` removes. install.sh and `bosun update` keep a present one
# current (render_job) and never make one.
app_label() { echo "$BOSUN_LAUNCHD_LABEL.app"; }
app_plist() { echo "$HOME/Library/LaunchAgents/$(app_label).plist"; }
app_bundle() { echo "$HOME/Applications/bosun.app"; }

# The phone relay's job (templates/launchd-relay.plist): there while its plist is, which `bosun phone relay on`
# makes and `relay off` removes; install.sh and `bosun update` keep a present one current and never make one. Its
# bundle lives outside the install and every version's folder, so an update or a prune never moves it, and `off`
# keeps it and the relay's state ($BOSUN_STATE_DIR/relay, its --state); uninstall removes both.
relay_label() { echo "$BOSUN_LAUNCHD_LABEL.relay"; }
relay_plist() { echo "$HOME/Library/LaunchAgents/$(relay_label).plist"; }
relay_bundle() { echo "$HOME/.local/share/bosun-relay/BosunRelay.app"; }
relay_state_dir() { echo "$BOSUN_STATE_DIR/relay"; }

# Every launchd job bosun can have loaded: what `bosun uninstall` looks for.
# Each launchd job's label and what it runs, a line each, tab-separated: `bosun`, a bosun command through the
# install link; `app`, the menu bar app's own binary (its Open at Login job); `relay`, the phone relay's own binary,
# which runs bosun commands itself. An update unloads a `bosun` job the version it goes to does not list, as it
# would run a command that version lacks, and never an `app` or `relay` one, which no reload makes again: a relay
# left to an older bosun says that bosun is too old (lib/update_facts.py, dropped_jobs).
job_kinds() {
  local label
  for label in "$BOSUN_LAUNCHD_LABEL" "$(watchdog_label)" "$(learn_label)" "$(console_label)" "$(now_label)" "$(tmux_label)" "$(login_label)" "$(waketest_label)"; do
    printf '%s\tbosun\n' "$label"
  done
  printf '%s\tapp\n' "$(app_label)"
  printf '%s\trelay\n' "$(relay_label)"
}
job_labels() { job_kinds | cut -f1 | paste -sd ' ' -; } # every label, on one line (bosun uninstall's list)

render_console_plist() {
  ENV_XML="$(launchd_env_xml)" LABEL="$(console_label)" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" WANTED="$(console_wanted_marker)" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"]).gsub("__WANTED__", ENV["WANTED"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-console.plist"
}

render_now_plist() {
  ENV_XML="$(launchd_env_xml)" LABEL="$(now_label)" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-now.plist"
}

# Nothing for a socket the plist cannot name plainly (tmux_socket_plain): start then starts the server itself.
render_tmux_plist() {
  tmux_socket_plain "$BOSUN_TMUX_SOCKET" || return 0
  ENV_XML="$(launchd_env_xml)" LABEL="$(tmux_label)" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" SOCKET="$BOSUN_TMUX_SOCKET" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"]).gsub("__SOCKET__", ENV["SOCKET"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-tmux.plist"
}

render_login_plist() {
  ENV_XML="$(launchd_env_xml)" LABEL="$(login_label)" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-login.plist"
}

render_app_plist() {
  ENV_XML="$(launchd_env_xml)" LABEL="$(app_label)" PROGRAM="$(app_bundle)/Contents/MacOS/bosun" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__PROGRAM__", ENV["PROGRAM"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-app.plist"
}

# The relay's plist: its bundle's program (CFBundleExecutable is the product's name, BosunRelay), run with the
# install link, its state folder, its label and this Mac's deployment id (`default` while unset, as the phone
# cleans an empty one); the environment of bosun's other jobs, and BOSUN_VIA_RELAY=1, which marks what it sends
# as mine, from the phone (bin/bosun keeps it for send and phone alone).
render_relay_plist() {
  local bundle_id
  bundle_id="$(jq -r '.bundle_id // empty' "$BOSUN_ROOT/app/publisher.json")" && [ -n "$bundle_id" ] || return 1
  ENV_XML="$(launchd_env_xml BOSUN_VIA_RELAY=1)" LABEL="$(relay_label)" PROGRAM="$(relay_bundle)/Contents/MacOS/BosunRelay" \
  BOSUN="$BOSUN_CMD" STATE="$(relay_state_dir)" DEPLOYMENT="${BOSUN_DEPLOYMENT:-default}" BUNDLE_ID="$bundle_id.probe" \
  LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__PROGRAM__", ENV["PROGRAM"]).gsub("__BOSUN__", ENV["BOSUN"])
      .gsub("__STATE__", ENV["STATE"]).gsub("__DEPLOYMENT__", ENV["DEPLOYMENT"]).gsub("__BUNDLE_ID__", ENV["BUNDLE_ID"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-relay.plist"
}

render_learn_plist() {
  ENV_XML="$(launchd_env_xml)" CALENDAR="$(launchd_calendar_xml "$BOSUN_LEARN_AT" "$BOSUN_DAYS")" \
  LABEL="$(learn_label)" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"]).gsub("__CALENDAR__", ENV["CALENDAR"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd-learn.plist"
}

# The setting that job <label> is there for, while it is 1 (render_job renders it only then); nothing for a job
# that is always there, or the app's login job (there while `bosun app login on` keeps its plist).
job_setting() { # <label>
  case "$1" in
    "$(learn_label)") echo BOSUN_LEARN_ENABLED ;;
    "$(console_label)") echo BOSUN_CONSOLE_ALWAYS ;;
    "$(login_label)") echo BOSUN_START_AT_LOGIN ;;
  esac
}

# Whether job <label>'s setting wants it: 1, or it has none.
job_wanted() { # <label>
  local setting
  setting="$(job_setting "$1")"
  [ -z "$setting" ] || [ "${!setting}" = "1" ]
}

# The plist of the launchd job <label> as this version renders it from the config: the morning job,
# the watchdog, learning with BOSUN_LEARN_ENABLED=1, the console with BOSUN_CONSOLE_ALWAYS=1, the job
# that runs the morning run now, the tmux server's (for a socket its plist can name), the login job with
# BOSUN_START_AT_LOGIN=1 (job_setting), and the app's login
# job and the phone relay's while each one's plist is there; nothing for a job not wanted.
render_job() { # <label>
  case "$1" in
    "$BOSUN_LAUNCHD_LABEL") render_launchd_plist "$1" "$BOSUN_START_TIME" "$BOSUN_DAYS" "" BOSUN_TRIGGER=launchd ;;
    "$(watchdog_label)") render_watchdog_plist ;;
    "$(learn_label)") if job_wanted "$1"; then render_learn_plist; fi ;;
    "$(console_label)") if job_wanted "$1"; then render_console_plist; fi ;;
    "$(now_label)") render_now_plist ;;
    "$(tmux_label)") render_tmux_plist ;;
    "$(login_label)") if job_wanted "$1"; then render_login_plist; fi ;;
    "$(app_label)") if [ -e "$(app_plist)" ]; then render_app_plist; fi ;;
    "$(relay_label)") if [ -e "$(relay_plist)" ]; then render_relay_plist; fi ;;
  esac
}

job_loaded() { launchctl print "gui/$(id -u)/$1" >/dev/null 2>&1; } # <label>

JOB_GONE_SECONDS="${BOSUN_JOB_GONE_SECONDS:-15}" # the variable is for tests

# Whether launchd let go of job <label> within JOB_GONE_SECONDS. `launchctl bootout` can return while launchd still
# stops the job's process (SIGTERM, which a job such as the relay answers by finishing its pass), and until it is
# gone a bootstrap of the label fails with 5 (Input/output error).
job_gone() { # <label>
  local deadline=$((SECONDS + JOB_GONE_SECONDS))
  while job_loaded "$1"; do
    [ "$SECONDS" -lt "$deadline" ] || return 1
    sleep 0.2
  done
}

# Load job <label> from <plist>. A bootstrap that fails with 5 is tried once more, after waiting for launchd to let
# go of the label: it can still be stopping the job's old process after job_gone said it was gone.
bootstrap_job() { # <label> <plist>
  local status=0
  launchctl bootstrap "gui/$(id -u)" "$2" || status=$?
  [ "$status" = 5 ] || return "$status"
  log "launchctl bootstrap of $1 failed with 5; trying once more once launchd has let go of it" >&2
  job_gone "$1"
  launchctl bootstrap "gui/$(id -u)" "$2"
}

# Job <label>'s state and last exit code, as `launchctl print` shows them, tab-separated (empty if it is not
# loaded). Its first, top-level "state" and "last exit code" lines are the job's: the lines under it (a
# process, a dispatch source) say state too. The watchdog and job_running read the job this way.
job_fields() { # <label>
  launchctl print "gui/$(id -u)/$1" 2>/dev/null |
    awk -F' = ' '$1 == "\tstate" && state == "" { state = $2 }
      $1 == "\tlast exit code" && code == "" { code = $2 }
      END { printf "%s\t%s\n", state, code }'
}

# Whether job <label> is running now.
job_running() { [ "$(job_fields "$1" | cut -f1)" = running ]; } # <label>

# When reload_job last loaded bosun's launchd job for <role> (`date '+%F %T'`): the morning job, learning and the
# watchdog. The watchdog owes no run due before its job was loaded, which launchd would not run (lib/watchdog.py's
# loaded_after: a first install, or a start time moved to before now), and a watchdog job that has not run three
# intervals after it was loaded is not working (lib/menu_status.py's watchdog_stale).
job_loaded_stamp() { echo "$BOSUN_STATE_DIR/loaded-$1"; } # <role>

# The role job_loaded_stamp knows job <label> by; nothing for a job it keeps no stamp of.
job_role() { # <label>
  case "$1" in
    "$BOSUN_LAUNCHD_LABEL") echo morning ;;
    "$(learn_label)") echo learn ;;
    "$(watchdog_label)") echo watchdog ;;
  esac
}

# The stamp of job <label>, which has just been loaded. One that cannot be written is a line on stderr, never a
# failed reload: reload_changed_jobs' stdout is the labels it reloaded, which install.sh and `bosun update` read.
stamp_job_loaded() { # <label>
  local role
  role="$(job_role "$1")"
  [ -n "$role" ] || return 0
  if ! { mkdir -p "$BOSUN_STATE_DIR" && date '+%F %T' >"$(job_loaded_stamp "$role")"; } 2>/dev/null; then
    log "WARN: could not write $(job_loaded_stamp "$role")" >&2
  fi
}

# When a job's plist runs it: every entry of its calendar (launchd_calendar_xml's: the weekday, if it names one, and
# the hour and minute), one a line, in order: what a reload compares.
job_calendar() { # <plist>
  grep -oE '<dict>(<key>Weekday</key><integer>[0-9]+</integer>)?<key>Hour</key><integer>[0-9]+</integer><key>Minute</key><integer>[0-9]+</integer></dict>' "$1" 2>/dev/null | sort
}

# Job <label> unloaded (and waited for, job_gone), then, from the plist <rendered> (checked already; empty: the job is no longer
# wanted), written as <installed> and loaded again; or its plist removed. A fresh load, or one that moves the job's
# calendar (its time or its days), is stamped (stamp_job_loaded): launchd runs no time that passed before it. A
# job that was loaded on its calendar already and keeps it (the log folder or a template changed) keeps its
# stamp, so the run due today stays owed. The put-back of a failed Settings change moves the calendar back, so it
# is stamped too, as the change before it was.
reload_job() { # <label> <rendered> <installed>
  local kept=0 before after
  before="$(job_calendar "$3")" after="$(job_calendar "$2")"
  # kept only for a calendar both plists say, and alike: one it cannot read counts as moved, and is stamped
  if [ -n "$before" ] && [ "$before" = "$after" ] && job_loaded "$1"; then kept=1; fi
  launchctl bootout "gui/$(id -u)/$1" 2>/dev/null
  job_gone "$1" || log "WARNING: launchd still has $1 ${JOB_GONE_SECONDS}s after unloading it" >&2
  if [ ! -s "$2" ]; then
    rm -f "$3"
    return 0
  fi
  mkdir -p "$(dirname "$3")" # a new macOS account may not have it yet
  # launchd runs the login job as it loads; the marker is how that run knows it is a reload, not a login
  if [ "$1" = "$(login_label)" ]; then
    mkdir -p "$BOSUN_STATE_DIR"
    date '+%F %T' >"$(login_reload_marker)"
  fi
  if cp "$2" "$3" && bootstrap_job "$1" "$3"; then
    [ "$kept" = 1 ] || stamp_job_loaded "$1"
    return 0
  fi
  log "ERROR: launchctl bootstrap failed for $3" >&2
  return 1
}

# Whether job <label> must be reloaded from <rendered>: it differs from <installed> or is not loaded,
# or it is no longer wanted (<rendered> empty) and still installed. A rendered plist is checked
# (plutil) before anything else happens to the job: one that is not valid is an error (exit 2), and the
# job stays as it is.
job_changed() { # <label> <rendered> <installed>
  if [ ! -s "$2" ]; then
    [ -e "$3" ]
    return
  fi
  cmp -s "$2" "$3" && job_loaded "$1" && return 1
  plutil -lint -s "$2" >&2 && return 0
  log "ERROR: the rendered plist of $1 is invalid" >&2
  return 2
}

# Each launchd job (render_job) written and reloaded where its plist differs from the installed one,
# or it is not loaded; one no longer wanted unloaded and its plist removed. Prints the label of each
# it changes; with --dry-run, only prints them. A job whose plist cannot be rendered, or renders
# invalid, fails it (exit 1, said on stderr) and is left as it is, never unloaded or removed; the
# others go on. install.sh and `bosun update` (its plan, then its release, from the new version's
# templates) use it.
reload_changed_jobs() { # [--dry-run]
  local label installed rendered status=0 changed
  rendered="$(mktemp)" || return 1
  for label in "$BOSUN_LAUNCHD_LABEL" "$(watchdog_label)" "$(learn_label)" "$(console_label)" "$(now_label)" "$(tmux_label)" "$(login_label)" "$(app_label)" "$(relay_label)"; do
    installed="$HOME/Library/LaunchAgents/$label.plist"
    if ! render_job "$label" >"$rendered"; then
      log "ERROR: could not render the plist of $label" >&2
      status=1
      continue
    fi
    job_changed "$label" "$rendered" "$installed"
    changed=$?
    [ "$changed" = 2 ] && status=1
    [ "$changed" = 0 ] || continue
    echo "$label"
    [ "${1:-}" = "--dry-run" ] || reload_job "$label" "$rendered" "$installed" || status=1
  done
  rm -f "$rendered"
  return "$status"
}

# Each launchd job <label> that is loaded or has its plist installed, unloaded and its plist deleted, its
# label said once it is (with --dry-run, said only): what an update's release does to the jobs the version
# it updates to has none of (lib/update.py, _unload_jobs), as each would run a command that version lacks.
unload_jobs() { # [--dry-run] <label...>
  local dry=0 label plist status=0
  if [ "${1:-}" = "--dry-run" ]; then
    dry=1
    shift
  fi
  for label in "$@"; do
    plist="$HOME/Library/LaunchAgents/$label.plist"
    job_loaded "$label" || [ -e "$plist" ] || continue
    if [ "$dry" = 0 ] && job_loaded "$label" && ! launchctl bootout "gui/$(id -u)/$label" 2>/dev/null; then
      log "ERROR: could not unload $label" >&2
      status=1
      continue
    fi
    [ "$dry" = 1 ] || rm -f "$plist"
    echo "$label"
  done
  return "$status"
}

# render_launchd_plist <label> <HH:MM> <days> <morning-args> [KEY=VALUE ...]
render_launchd_plist() {
  local label="$1" time="$2" days="$3" args="$4" env_xml calendar
  shift 4
  env_xml="$(launchd_env_xml "$@")"
  calendar="$(launchd_calendar_xml "$time" "$days")"
  ENV_XML="$env_xml" CALENDAR="$calendar" LABEL="$label" ARGS="$args" ROOT="$BOSUN_INSTALL" LOGS="$BOSUN_LOG_DIR" \
    ruby -e 'print STDIN.read
      .gsub("__LABEL__", ENV["LABEL"]).gsub("__BOSUN_ROOT__", ENV["ROOT"]).gsub("__ARGS__", ENV["ARGS"])
      .gsub("__ENV__", ENV["ENV_XML"]).gsub("__CALENDAR__", ENV["CALENDAR"]).gsub("__LOG_DIR__", ENV["LOGS"])' \
    <"$BOSUN_ROOT/templates/launchd.plist"
}

# HH:MM shifted by N minutes (negative allowed), wrapping around midnight.
shift_time() {
  local total=$(((10#${1%%:*} * 60 + 10#${1##*:} + $2 + 1440) % 1440))
  printf '%02d:%02d' $((total / 60)) $((total % 60))
}

# Print "<pane_pid> <window_id>" for the window named exactly <name> in the bosun session; with --pane,
# "<pane_pid> <window_id> <pane_id>": the pid and the id of the same pane, its active one, read together.
# (tmux target lookups fall back to the current window for unknown names, so match by hand.)
find_window() { # [--pane] <name>
  local format='#{pane_pid} #{window_id}'
  if [ "$1" = --pane ]; then
    format="$format #{pane_id}"
    shift
  fi
  tmux_cmd list-windows -t "=$BOSUN_SESSION_NAME" -F "#{window_name}	$format" 2>/dev/null |
    awk -F'\t' -v name="$1" '$1 == name && !found { print $2; found = 1 } END { exit !found }'
}

# Note that <text> is bosun's, not yours, so it is never taken for something you said: by <window>'s
# prompt hook (`ledger said`, user-said events) or as your words in a quote (`kg --from-user`, which
# runs whatever the events key says): every prompt bosun gives a window, pasted (`send`) or passed at
# launch (refresh's fresh conversation, `send --new`).
note_bosun_prompt() { # <window> <text>
  [ -n "$2" ] || return 0
  BOSUN_STATE_DIR="$BOSUN_STATE_DIR" python3 "$BOSUN_ROOT/lib/events.py" pasted "$1" <<<"$2" ||
    log "warning: could not note bosun's prompt for $1's prompt hook"
}

# What window <name> of this session was last launched with, as JSON (lib/launch_record.py: its
# directory, the --model / --effort it was given, the fingerprint); fails if nothing was recorded.
launch_recorded() { # <window>
  python3 "$BOSUN_ROOT/lib/launch_record.py" show --state-dir "$BOSUN_STATE_DIR" --session "$BOSUN_SESSION_NAME" --window "$1"
}

record_field() { jq -r --arg key "$2" '.[$key] // ""' <<<"$1"; } # <record JSON> <key>

# How an update starts window <name> again, from its last recorded launch; empty means as configured.
# RESTART_HARNESS: the agent it was launched on, which it keeps (a restart onto another agent lands in
# a blank conversation mid-work; the configured one takes over at the next restart not for an update).
# RESTART_MODEL / RESTART_EFFORT: the model and effort it ran with when that agent is no longer the
# configured one (the configured model is meant for the other), else for a window outside the window
# list (<listed> 0, opened by `send --new`) the --model / --effort it was given. RESTART_DIR: such a
# window's directory. Fails, all of them empty, if nothing was recorded.
RESTART_HARNESS="" RESTART_MODEL="" RESTART_EFFORT="" RESTART_DIR=""
recorded_restart() { # <name> <listed: 1 or 0>
  local record
  RESTART_HARNESS="" RESTART_MODEL="" RESTART_EFFORT="" RESTART_DIR=""
  record="$(launch_recorded "$1")" || return 1
  RESTART_HARNESS="$(record_field "$record" harness)"
  if [ "$RESTART_HARNESS" != "$(window_harness "$1")" ]; then
    RESTART_MODEL="$(record_field "$record" model)"
    RESTART_EFFORT="$(record_field "$record" effort)"
  elif [ "$2" = "0" ]; then
    RESTART_MODEL="$(record_field "$record" model_override)"
    RESTART_EFFORT="$(record_field "$record" effort_override)"
  fi
  [ "$2" = "1" ] || RESTART_DIR="$(record_field "$record" dir)"
}

INPUT_TYPED=3     # lib/pane_input.py typed: the input line holds text
INPUT_ELSEWHERE=5 # lib/pane_input.py typed: a paste would not reach the input line, and it printed why

# The text in the agent's input line in window or pane <id> (lib/pane_input.py); exit 0 empty, 3 text, 4 no
# input line found (not a screen we can read: the checks are skipped), 5 a paste would not reach it (another
# pane beside it may have the keys), printing why.
input_line() { # <pane> [agent]: read as that agent shows its screen; with none, as any agent does
  local args=(typed)
  [ -z "${2:-}" ] || args+=(--harness "$2")
  tmux_cmd capture-pane -e -p -t "$1" 2>/dev/null | python3 "$BOSUN_ROOT/lib/pane_input.py" "${args[@]}"
}

# Prints why nothing should be pasted into window <window_id> now, or fails if it may be: someone typed
# there within BOSUN_SEND_TYPING_MINUTES (their text and our Enter would merge into one prompt), or
# the input line of its pane <pane_id> (by default the active one) holds unsent text, or a paste would not
# reach that line (another pane beside it, or a view in its place, may have the keys; read as <agent> shows
# its screen, which a caller passes when it knows it). `send` waits on it; an update's restart leaves the
# window be.
paste_blocker() { # <window_id> [pane_id] [agent]
  local minutes typed
  if [ "$BOSUN_SEND_TYPING_MINUTES" -gt 0 ] && minutes="$(minutes_since_client_input "$1")" &&
    [ "$minutes" -lt "$BOSUN_SEND_TYPING_MINUTES" ]; then
    echo "someone typed in it $minutes minute(s) ago"
    return 0
  fi
  typed="$(input_line "${2:-$1}" "${3:-}")"
  case $? in
    "$INPUT_TYPED")
      echo "its input line holds unsent text ($(printf '%s' "$typed" | head -c 80 | tr '\n' ' '))"
      return 0
      ;;
    "$INPUT_ELSEWHERE")
      echo "$typed"
      return 0
      ;;
  esac
  return 1
}

# Minutes since the last keystroke from any client attached to the session, or with a window id
# only from clients showing that window; fails if no such client is attached.
minutes_since_client_input() { # [window_id]
  local latest
  latest="$(tmux_cmd list-clients -t "=$BOSUN_SESSION_NAME" -F '#{client_activity} #{window_id}' 2>/dev/null |
    awk -v window="${1:-}" 'window == "" || $2 == window { print $1 }' | sort -n | tail -1)"
  [ -n "$latest" ] || return 1
  echo $((($(date +%s) - latest) / 60))
}

# Succeeds if owner/repo matches BOSUN_REPO_MASK (see lib/repo_mask.py; empty mask matches all).
repo_in_mask() { [ -n "$(printf '%s\n' "$1" | repo_mask_filter "")" ]; }

# Print the lines on stdin whose repository matches BOSUN_REPO_MASK: the first field of each
# line, or with a key, that key of each JSON line.
repo_mask_filter() { # <json-key, or "" for the first field>
  python3 "$BOSUN_ROOT/lib/repo_mask.py" "$BOSUN_REPO_MASK" ${1:+--json-key "$1"}
}

# The Mac's repeating wake: just after the job time, since launchd runs a calendar job missed during sleep as
# soon as the Mac wakes, so the job starts within seconds of the wake and the Mac has no chance to doze off
# first. wake_args_for puts pmset's arguments for it in wake_args, for <days> and <start> (the config's when not
# given), so that what `bosun settings set` asks sudo about before it writes is what set_wake then runs.
wake_args_for() { # [days] [start HH:MM]
  wake_args=(repeat wakeorpoweron "${1:-$BOSUN_DAYS}" "$(shift_time "${2:-$BOSUN_START_TIME}" "$BOSUN_WAKE_DELAY_MINUTES"):00")
}

# The wake helper (templates/bosun-wake) and its sudoers rule, where `bosun settings allow-wake` puts them
# (lib/wake_helper.py's HELPER and RULE): root's, so that sudo may run the helper with no password, and the helper
# runs only pmset repeat wakeorpoweron. BOSUN_TEST_WAKE_ROOT (TEST ONLY) puts both under a test's folder; it is
# read here, from the environment, before bosun.env is.
WAKE_HELPER="${BOSUN_TEST_WAKE_ROOT:-}/Library/PrivilegedHelperTools/bosun-wake"
WAKE_RULE="${BOSUN_TEST_WAKE_ROOT:-}/etc/sudoers.d/bosun-wake"

# Whether the wake helper moves the wake for <days> and <start> (wake_args_for; the config's when not given)
# with no password: its --check, run through sudo -n for real, which runs nothing but fails at once where sudo
# would ask for the password. Not sudo -l: that says yes to any command a rule allows, with a password too, as
# soon as one of your rules has NOPASSWD (sudoers' listpw). `bosun settings set` asks it before it writes, and
# `bosun phone report` to tell the phone whether the wake needs a password. Succeeds when it does.
wake_helper_allowed() { # [days] [start HH:MM]
  [ -x "$WAKE_HELPER" ] || return 1
  wake_args_for "$@"
  sudo -n "$WAKE_HELPER" --check "${wake_args[@]:2}" >/dev/null 2>&1
}

# Whose the Mac's repeating wake is, for the settings in force (bosun.env and the environment): lib/settings.py's
# wake-owner, which `bosun settings`, doctor and install.sh share. ours, leftover (bosun's, though BOSUN_WAKE=0),
# other or none. <schedule>: what `pmset -g sched` printed; "": it is asked.
wake_owner() { # <schedule>
  python3 "$BOSUN_ROOT/lib/settings.py" wake-owner --config-dir "$BOSUN_CONFIG_DIR" ${1:+--schedule "$1"} \
    --set "BOSUN_DAYS=$BOSUN_DAYS" --set "BOSUN_START_TIME=$BOSUN_START_TIME" \
    --set "BOSUN_WAKE_DELAY_MINUTES=$BOSUN_WAKE_DELAY_MINUTES" --set "BOSUN_WAKE=$BOSUN_WAKE"
}

# The repeating events in <schedule> (`pmset -g sched`), one a line, trimmed: the lines under "Repeating power
# events", as lib/init_detect.py's repeating_events reads them.
repeating_events() { # <schedule>
  awk '/^Repeating power events/ { on = 1; next } on && /^[^ \t]/ { on = 0 }
    on && NF { sub(/^[ \t]+/, ""); sub(/[ \t]+$/, ""); print }' <<<"$1"
}

# The repeating event <event> cancelled: the one bosun init judged bosun's own wake (as pmset prints it), after a no
# to the wake. `pmset repeat cancel` cancels every repeating event, and init's plan was made when it started, against
# the schedule bosun.env had then (another app may add an event while the wizard is open; the flag can be given by
# hand), so it looks again first: it cancels only while pmset's repeating events are exactly <event>, and otherwise
# refuses, saying why. sudo is asked before it looks (sudo -v; the cancel then runs sudo -n), so an event added
# while its prompt waits is seen. None left is nothing to do; a schedule pmset cannot give is a warning, and
# nothing is cancelled. Fails when it refuses or sudo or pmset fails.
cancel_wake() { # <event>
  local schedule events
  sudo -v || return 1
  if ! schedule="$(pmset -g sched)"; then
    log "WARN: could not read pmset's schedule (pmset -g sched failed), so no wake was cancelled" >&2
    return 0
  fi
  events="$(repeating_events "$schedule")"
  if [ -z "$events" ]; then
    log "pmset has no repeating event: there is no wake to cancel"
    return 0
  fi
  if [ "$(grep -c . <<<"$events")" != 1 ]; then
    log "not cancelling the repeating wake: pmset has $(grep -c . <<<"$events") repeating events, and cancelling takes them all" >&2
    return 1
  fi
  if [ "$events" != "$1" ]; then
    log "not cancelling the repeating wake: pmset's ($events) is not the one bosun init judged bosun's ($1)" >&2
    return 1
  fi
  log "cancelling bosun's repeating wake ($1): sudo pmset repeat cancel"
  sudo -n pmset repeat cancel
}

# `set_wake helper` sets the wake through the wake helper, with sudo -n (no password: wake_helper_allowed);
# `set_wake password` with sudo pmset, which asks for the password where sudo has none; `set_wake` the first
# where the helper is allowed, else the second; `set_wake print` only says the command to run once.
set_wake() { # [print|helper|password]
  local wake_cmd existing_repeat mode="${1:-}"
  wake_args_for
  [ -n "$mode" ] || ! wake_helper_allowed "$BOSUN_DAYS" "$BOSUN_START_TIME" || mode=helper
  wake_cmd=(sudo pmset "${wake_args[@]}")
  [ "$mode" = helper ] && wake_cmd=(sudo -n "$WAKE_HELPER" "${wake_args[@]:2}")
  existing_repeat="$(pmset -g sched | sed -n '/Repeating power events/,/^[A-Z]/p' | grep -iE 'wake|power' || true)"
  [ -n "$existing_repeat" ] && log "note: pmset already has a repeating event (pmset keeps only one):$existing_repeat"
  if [ "$mode" = print ]; then
    log "to wake the Mac on schedule, run once:  ${wake_cmd[*]}"
  else
    log "setting repeating wake: ${wake_cmd[*]}"
    "${wake_cmd[@]}" || die "pmset failed"
  fi
}
