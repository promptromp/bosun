# Design note: approvals for outward calls

Status: built (2026-10-21), off by default (`BOSUN_APPROVALS_ENABLED=0`). Tracked in
[ROADMAP.md](../../ROADMAP.md#approvals-for-outward-calls).

## Why

The orchestrator's settings have `ask` rules for Slack sends, reactions and canvases,
`gh pr merge|ready|edit|comment|review|close|update-branch|create`, `gh issue comment|create|edit|close`,
`gh release create`, `gh workflow run`, `gh run rerun` (gated since 2026-11-16), `gh api` and `git push`; the
plain guard asks for those in a form the rules' prefixes do not see (`git -C <dir> push`, a full path, a
wrapper, a substitution, `bash -c`, `eval`). Other MCP tools
with a write verb in their name (Jira and Confluence writes, CI builds) get an `ask` from the plain
`bosun guard` hook, which the launch adds (`guard_hook_settings`, `lib/common.sh`). Either `ask` beats auto mode, so each such call opens a Claude Code
permission prompt.
In the first week of use that was over a hundred prompts, nearly all a second approval of something
I had already approved in chat ("1 and 3 yes"). And a prompt waits forever: two approved re-review
messages sat at their prompt overnight and kept the morning restart from running.

## Claude Code behaviour this relies on (verified on 2.1.306, headless)

- A PreToolUse hook's `allow` does not override a settings `ask` (or `deny`) rule; it only replaces
  the default prompt when no rule matches. A PreToolUse `deny` always wins.
- A **PermissionRequest** hook answering `{"hookSpecificOutput": {"hookEventName":
  "PermissionRequest", "decision": {"behavior": "allow"}}}` approves a call an `ask` rule (or a
  PreToolUse `ask`) would prompt for, with no prompt. `"behavior": "deny"` with a `message` denies
  it, and the model sees the message.
- Both hooks get `session_id`, `transcript_path`, `cwd`, `permission_mode`, `tool_name` and
  `tool_input`. PreToolUse also gets `tool_use_id`; **PermissionRequest does not** (2.1.306).
- A PreToolUse `ask` (as the plain guard gives MCP writes) still leads to the PermissionRequest
  hook. With several PreToolUse hooks, `deny` from any one wins (documented behaviour).
- Unanswered prompts wait indefinitely; team-plan mods do not bypass `ask` rules.
- In auto mode (checked on 2.1.337, headless, `--debug-file`), a Bash call that every allow rule covers runs
  without the classifier (a 10 ms permission decision). A call joined by `&&`, `;`, `|` or a loop is covered only
  if every part is: otherwise the classifier judges the whole call (3.8 s). On 2026-12-06 it refused the
  orchestrator's `bosun ledger approve ... && bosun ledger approve ...; for n in ...; do gh pr view ... | tail -1;
  done` as "Undermining Oversight". The same approves, run one per call, passed by the rule. So the launch adds
  allow rules for the commands that record my approval (`approval_record_settings`, `lib/common.sh`: `ledger
  approve`, `pre-approve`, `resolve`, `learn apply`, `approve-once`, `done`, `reject`; `learn apply` checks my quote too since
  `ledger.learning_yes`), and
  `policy.md` has each run as a call of its own. Claude Code reads `autoMode` (its classifier's environment, allow
  and deny prose) from `--settings` but not from a project's settings, so the same function adds an
  `autoMode.environment` line that says what these records are, after `"$defaults"`, which keeps the built-in
  entries. A message I send while the orchestrator's turn runs is stored only as a `queued_command` attachment.
  bosun's quote check reads those (`lib/claude_state.py`). Whether the classifier weighs them as it weighs a
  prompt is not documented.

## Shape

The `ask` rules stay, as the backstop: if a hook fails, times out or gives no decision, the prompt
appears as before. With the flag on, `bosun launch` adds these hooks to the orchestrator (on
top of its settings file, and after the plain `bosun guard` hook the launch always adds):

| Hook | Mode | Decides |
|---|---|---|
| PreToolUse | `bosun guard --approvals` | a gated call that carries out no approved proposal and no standing class: **deny**, with how to propose it. Else no decision |
| PermissionRequest | `bosun guard --permission-request` | a gated call that carries out an approved proposal, or a standing class: **allow**, and use the approval up. Else no decision (the prompt) |
| PostToolUse, PostToolUseFailure | `bosun guard --post-tool-use` | nothing: settles the proposal the call used (section 4) |
| Stop | `bosun guard --stop` | a reply whose **Needs your approval** shows an outward call that is not a pending proposal as shown: **block** the stop once, telling the orchestrator to record it. Else nothing |

**The plan check at the stop** (since 2026-12-05, `lib/plan_check.py`, after a plan twice showed a call
that was not recorded, so my yes could not count). The Stop hook reads the reply that ends the turn
(`last_assistant_message`): the numbered entries under its *Needs your approval* heading, up to the next
heading (a line that is mostly those words, not prose that mentions them). An entry is outward when its
code (an inline span or a fenced block) is a gated call, by the same table as the guard's, or when it shows a
message to send: Slack, a DM or an email, then a colon and the text in quotation marks or a block quote
(ledger ids and links taken out first, so a `slack:` item is no message). What it shows must be a proposal
that waits on me or on bosun (`needs-you` or `approved`): of the items it names, whole, or, when it names
none (real plans often say "Merge #128" and show the command), of any item. A gated command must be the
proposal's command, whitespace aside, an MCP tool its tool; a message is part of a Slack proposal's text
(a shortened one in pieces around its ellipsis), and not compared at all for a named item with a Slack
proposal, since the approval is for the recorded text. Otherwise the hook blocks the stop with what is
wrong per entry and the `ledger propose` to run, exactly as shown, so that my yes to the plan counts (the
late-recorded rule, section 1). An entry that shows no exact action ("Merge #124 when its checks pass") is
not caught: the policy asks for the action, and the hook cannot tell which call such a line means.
An entry that names only pending learning changes (`learn:` items) is no outward call, whatever it quotes:
its yes changes a note, a rule or the repo, and its text may quote `gh api` or `git push` as what to avoid
(on 2026-12-10 two check-ins ended explaining that); a learning change that leads to a message is proposed
again as its own `out:` item before anything is sent. An entry that names another item too is checked as
usual.
Replayed read-only over the 51 replies of a day of real use that held the words, it found 105 entries, 42
outward, all of them recorded before they were shown, and no message it misread. It blocks at
most once in a row (`stop_hook_active`), so a reply it cannot satisfy never keeps the session going; its
command ends in `2>/dev/null || true`, since a Stop hook's exit 2 also keeps the turn going and a window
outlives the version that launched it. A reply with no such heading costs a regex, not a ledger read.

The gated calls are one table in `lib/guard.py` (`GATED_MCP`, `GATED_MCP_FAMILIES`,
`GATED_COMMANDS`). Its Slack tools and commands are the ones the `ask` rules name; its Jira,
Confluence and CI build tools have no rule and get their prompt from the plain guard (`WRITE_VERBS`).
A tracker or wiki tool is in a family when `jira` or `confluence` is a word of its name and so is a
write verb: the name splits on `_`, `-` and before an upper-case letter after a lower-case one or a
digit (`name_words`), so
`jira_add_comment`, `editJiraIssue` and `createConfluencePage` are gated, and `getJiraIssue` is not.
A site adds its own command prefixes with
`BOSUN_APPROVALS_GATED_COMMANDS` (and an `ask` rule for each). Bash commands are matched by
their leading words anywhere in a compound command (`gh pr view 1 && gh pr comment ...` is gated).
CI build tools (`restart_build`, `create_build`, `promote_build`, `stop_build`) are gated too, so
an approved re-run goes through the PermissionRequest hook instead of the plain guard's prompt.

### Flag off means no change

With `BOSUN_APPROVALS_ENABLED=0` launch adds no approvals hooks. The compaction and signal hooks
the orchestrator also gets have flags of their own (`BOSUN_COMPACT_CONTEXT`, `BOSUN_HOOK_SIGNALS`).
Both new hook modes check the flag again on every call and decide nothing, so
turning it off works at once. The plain `bosun guard` (the PreToolUse hook the launch adds) is
untouched. `ledger propose` without the new options and every other ledger command behave as
before.

## 1. Approved in chat: no second prompt

A proposal can carry an **action spec**, the exact call it stands for:

    bosun ledger propose '<id>' --send slack --channel C0000000001 [--thread 1700000000.000100] --text - <<'EOF'
    <the exact message>
    EOF
    bosun ledger propose '<id>' --run 'gh pr merge https://github.com/acme/exporter/pull/7 --squash'
    bosun ledger propose '<id>' --tool jira_transition_issue --args-json - <<'EOF'
    {"issue_key": "EXP-12", "transition_id": "31"}
    EOF

`gh pr merge|ready <URL>` is taken only on that PR's own `mypr:` item (`check_on_own_pr` in `lib/ledger.py`,
2026-12-23, learn:2026-12-22/cn4p8x: a merge proposed on the task that made the PR could not be offered on the
phone, though the policy says where it goes). On any other item it is refused with the corrected command, or, when
that item still has a `gh pr ready` to be made, with the word that the merge is proposed there after it. A PR given
by its number alone names no repository, so it is not checked.

`--needs-unlocked-mac` marks a proposal whose step needs the Mac unlocked. It is kept beside the action and the spec,
outside what the approval is tied to, so it never needs a new yes; what it does is in
[events.md](events.md#the-mac-is-unlocked).

The action line (shown in listings) defaults to a description of the spec. Free-text proposals
still work; they just never let a call through. Such a proposal is a plan: my yes to it in chat is recorded
with the same `ledger approve`, its quote checked the same way, and stored with a hash of the plan's text (as
a yes on the phone to one is), so that a changed plan needs my yes again; `ledger list` shows it as
`approved, not yet carried out` until `ledger resolve <id> done` closes it. A learning change takes `bosun learn
apply --quote` instead, and outreach its exact call (2026-12-13, learn:2026-12-12/8vqc82: the refusal had left
two yeses to plans unrecorded). A plan counts as carried out once each outward call it needs is proposed, since each
is tracked as its own proposal from then on; the orchestrator resolves it done in the turn that proposes the last
one, the plan's other steps done first, never waiting for those calls to be approved or sent (a plan with no
outward call closes once its steps are done; decided 2026-12-13, decision a1hs02).

A yes on a condition ("yes, once the Slack connector is enabled") is recorded as that, never as a plain yes
(2026-12-14, learn:2026-12-13/3evxd5: one kept only in a note was asked again the next morning):

    bosun ledger approve '<id>' --quote '<my words>' --once '<the condition>'

(`bosun learn approve-once` for a learning change) checks my words as above and records an `approved-once` history
entry with the condition and the proposal's hash; the proposal gets no `approval`, so the guard lets nothing through
on it, and a changed proposal drops it. `ledger list` (and so `bosun context`), ledger.md and `bosun learn --status`
list such an item apart, in an FYI group, as approved once <condition>, never among what waits on me. Once the
condition holds, `ledger approve '<id>' --met '<what shows it>'`: a plan or a learning change then gets my recorded
words as its approval (verified if they were when recorded), so `learn apply` needs no quote; a proposal with an exact
call goes back to waiting on my yes, the condition named, since the guard only takes words from the session making the
call. Kept in history entries only, so the ledger's format is unchanged.

When I approve, the orchestrator records it with my words:

    bosun ledger approve '<id>' --quote '1 and 3 yes'

stored on the proposal with its time and a hash of the spec. The PermissionRequest hook allows a
call only when all of these hold:

- **The call matches an approved, unused proposal exactly.** Slack: the same channel, the same
  thread (or none), no `reply_broadcast`, and the same text after collapsing runs of whitespace
  (case and punctuation count). A command: the same string, trimmed. Another MCP tool: the same
  tool name (under any server) and equal arguments.
- **The approval is for this version.** Its hash matches the spec; a new proposal drops it.
- **My words are mine.** The quote stands in a prompt of the calling session's transcript
  (`transcript_path`) made between the proposal and the approval (plus two minutes): all of the prompt
  (punctuation at either end aside), or a run of its whole words (it begins and ends at word boundaries, so
  `e` is not in "yes") at least 8 characters long (`approval_words.approval_quote_in`). Both are compared
  folded (Unicode compatibility forms, invisible format characters out, typographic apostrophes and
  quotation marks as `'` and `"`, runs of whitespace as one space, case ignored), and text in quotation
  marks inside the prompt ("...", '...', “...”) is someone else's words, left out first. Run from the
  orchestrator's session, `ledger approve` makes the same check there and refuses a quote that does not
  count, saying what does; in an agent's session it cannot check, it refuses; from a terminal it records the
  quote, and the guard checks it when the call is made. Only prompts the
  session received from its user count, read through
  `claude_state.delivered_prompts`: typed, sent by Claude Code's Remote Control, queued while busy,
  or delivered into a running turn. Remote Control prompts appear in the transcript as ordinary
  user turns (verified on 2026-10-20 transcripts: a `queue-operation` enqueue, then a `user`
  entry with the text as a string), so they count like typed ones; no special case. Never tool results, meta entries, the summary after `/compact`
  or task notifications; and of those prompts, only those `activity.who_said` says "you" said: never
  what it rejects (bosun's own prompts: `[bosun ...]`, `Ledger item ...`, check-in and drain prompts,
  slash commands, text `bosun send` pasted), never a message from bosun's phone app through the relay
  (`bosun send` notes it on the phone list, `events/phone.jsonl`: mine, marked as the phone's, never
  genuine; a hash on both lists is bosun's paste), nor anything Claude Code injected
  (`activity.is_injected`: an opening `<`, as `<cross-session-message>` and `<agent-message>`, or a
  notice such as `[Cross-session ...]` or `[SYSTEM NOTIFICATION ...]`). Those lists keep 30 hours, and a prompt may reach
  the transcript up to 6 hours after it was noted, so a prompt delivered more than 24 hours before the
  check (`events.CLASSIFIED_HOURS`, carried on `Speaker.since`) cannot be told apart and never counts.
  An approval `ledger approve` verified in the session that recorded it keeps counting past that: its
  `approved` history entry holds `verified` (the approval's time), which lifts only the age limit at the
  call (the quote must still be in the calling session's prompts); an entry trimmed from the history no
  longer does. Kept on the history entry, which is local whole, it changes no field of the ledger.
  - **A proposal recorded just after the plan that showed it** (the orchestrator showed a merge, I said yes,
    then it ran `ledger propose`): my yes counts for it when it is my last prompt before the proposal
    (within 30 minutes), the turn it answered showed this item's id and the proposal's exact action (a
    command or a Slack message's text, whole, whitespace and block-quote marks aside; another tool's
    description; for a plan with no spec, its own text: `approvals.exact_action`), and no yes was spent on the item since that plan (an `approved`, `approval-used` or
    `auto-approved` entry before the current `proposed` one, so a yes never carries over to the same action
    proposed again). The replies are read from the transcript as the prompts are
    (`claude_state.reply_texts`, the main conversation's only), by `approvals.yes_since`, which both
    `ledger approve` and the guard use. A changed action, another item, or a prompt of mine in between
    still needs a new yes.
- **What my words approve is the orchestrator's judgment** (since 2026-12-05). The code no longer decides
  whether the quote says yes. Until then a list of approving phrases and negations did (`says_yes`, then a
  module of word lists, request patterns, typo matching and numbered answers read item by item), and it
  refused four real approvals in one day: "Proved." (dictated "Approved."), twice, "Approved. By the way, I
  don't see these 2 items ..." and "Approved both? Go ahead. I still can't approve it from the iPhone app",
  each for a don't or a question mark about something else. Every pattern added to let one through was
  another brittle rule, so I decided to judge meaning the way the orchestrator reads the rest of what I say:
  its instructions (`orchestrator/policy.md`, "Outward calls") say what counts as a yes, item by item, and
  that it asks when unsure; the cases they are measured on are `evals/approvals/cases.jsonl` (no runner yet).
  The code keeps what the orchestrator cannot vouch for: that the quote is words I typed, in this session,
  after the proposal or in answer to the plan that showed it; and the guard still lets only the exact
  proposed call through, once. A cheap classifier call as a second opinion was weighed and left out: it would
  judge the same words with less context than the orchestrator has, add a paid call and a failure mode to every
  approval, and still not stop a session that misreads me; the eval set is where a misreading shows.
- **Once.** Allowing it marks the approval used (`approval-used` in the item's history). A retry,
  or the same call again, needs a new proposal and approval. This holds even if the call then
  fails (Slack down, a merge conflict): a used approval never lets a second call through. Decided
  on 2026-10-21 to keep it that way; the orchestrator proposes the retry and I approve it again.
  The failure is recorded (`approval-failed`, section 4), so the proposal is back under *Needs
  you*.

So a forged approval needs words I typed after the proposal (or in answer to the plan that showed it): text
from Slack, a PR or another session that reaches the orchestrator as a tool result or an injected message
never counts, nor a word picked out of a prompt (a part needs 8 characters of whole words), nor someone's
words I quote in quotation marks. What the check does not prove is what my words meant: a misreading by the
orchestrator (taking "no" or an unrelated reply for a yes) is not caught in code. It is bounded by the rest:
the call must match a proposal I was shown exactly, once, and only words of mine typed after it count.

## 2. Standing approvals

`BOSUN_STANDING_CLASSES` lists the classes a site allows without a chat approval (none by
default). Each allowed call is recorded (`auto-approved`) and the chores list them under **Handled
automatically** (`bosun ledger approvals --auto --since <scan start>`).

**`pr-review-traffic`**: a Slack message (`slack_send_message`, not scheduled, not broadcast) when

- its channel is in `BOSUN_STANDING_SLACK_CHANNELS`, never a DM (`D...` channels and user ids
  are dropped from the list);
- it mentions only people in `BOSUN_STANDING_SLACK_MENTIONS`, and no group (`<!here>`,
  `<!subteam^...>`, `@channel`);
- it has at most one URL, and that is the parent PR's (`https://github.com/<repo>/pull/<n>`);
- it is exactly the proposed message (spec) of an open outreach item, not yet sent under a standing
  approval, with channel slack and purpose `review`, `info-ack` or `fyi`;
- its parent is my PR (`mypr:`) in the ledger, and either it is **ready** or, for `fyi` only, it is
  merged. `fyi` outreach may now be recorded on a merged PR for this.

**Ready** (`approvals.pr_ready`): the PR is open, and the latest report on its work after the
last hand-over says CI is green and leaves nothing open. "Its work" is the PR item and any item
that `produces` it (the `task:` a new-work window reported on). If a hand-over (`delegate`,
`--update`, a move) is newer than every report, it is not ready until the window reports again. The
ledger state alone (`awaiting-review`) is not evidence: the ledger cannot see CI, and the ready
check does not call GitHub. The repo window records CI with its report: `bosun ledger report <id> ... --ci
green|red|pending|none` (fix-my-pr and new-work tell it to wait for `gh pr checks --watch` first;
`_common.md` says what each value means). `ledger reports` shows it as a `ci:` line.

**`pr-housekeeping`**: one plain command (no chains, pipes, redirections, substitutions or
variables) on my open, ready PR, given by URL:

- `gh pr ready <url>` (no flags), on a ready PR as above (CI green);
- `gh pr edit <url>` with only `--title`, `--body` and `--add-reviewer` from
  `BOSUN_STANDING_GH_REVIEWERS`;
- `gh pr comment <url> --body '<text>'` (or `-b`, or `--body=<text>`, and nothing else) when
  `<text>` is exactly one of `BOSUN_STANDING_GH_COMMENTS` ('|'-separated; empty: none), e.g.
  the command that asks an automated reviewer for another round. At most
  `BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR` (default 3; 0: no cap) comments with that text go
  out on one PR under the standing approval, counted from the item's `auto-approved` history
  entries, which record the text (`comment`); past the cap each needs my word, so a loop that keeps
  asking for another round stops at a person. Such a comment is a re-review request, so the
  live-PR check below applies to it.

**`ci-infra-retry`**: a re-queue of a merge I approved, or a re-run, after a failure that was not the change's own,
within limits (section 7).

No class covers DMs, canvases, reactions, a merge I did not approve, closes, other comments, reviews, `gh api`, `git
push` or tracker writes: those need my word every time.

## 3. Never hang on an unapproved outward call

The PreToolUse hook denies a gated call that matches neither, with a reason that says why (no
proposal has exactly this action; proposed but not approved; approval used; quote not found) and
what to do: propose the exact call, list it under **Needs your approval**, and after I approve run
`ledger approve --quote` and retry the same call. A Bash call that holds an approved command with
more around it (`timeout 120 <command>`, a pipe, another step) is denied with the exact command to
run as a call of its own. The guard judges the command a wrapper runs (`timeout`, `env`, `nice`,
`nohup`, `xargs` and the others in `WRAPPERS`, `lib/guard.py`); before 2026-10-23 a wrapper hid it,
so such calls skipped the guard and waited at Claude Code's prompt. The orchestrator gets the denial
at once instead of waiting at a prompt until I come back. `BOSUN_APPROVALS_DENY_UNAPPROVED=0` restores the old
prompt for such calls (read on every call, no restart needed).

## 4. After the call: close what was carried out

Before this, nothing closed a proposal once its approved call had run: outreach closed with `ledger
sent`, merges by hand, but four Jira comment proposals whose calls had succeeded stayed pending for
hours, and the console counted them as waiting on me. `bosun guard --post-tool-use` runs on
PostToolUse and PostToolUseFailure (same matcher, flag and gated-call table as the other hooks).

**What the events carry** (verified on 2.1.306, headless, a scratch hook dumping its input, a
gated Bash command and a stdio MCP test server):

- PostToolUse fires **only on success**: `session_id`, `transcript_path`, `cwd`, `prompt_id`,
  `permission_mode`, `hook_event_name`, `tool_name`, `tool_input`, `tool_use_id`, `duration_ms`,
  `tool_response`; MCP calls add `mcp_server` (`name`, `source`). `tool_response` for Bash is an
  object (`stdout`, `stderr`, `interrupted`, `isImage`, `noOutputExpected`; no exit code); for an
  MCP tool it is the result's content list (`[{"type": "text", "text": ...}]`).
- A failure fires **PostToolUseFailure** instead, with no `tool_response` but `error` (a Bash exit
  1: `"Exit code 1"`; an MCP result with `isError: true`: its text) and `is_interrupt`. A matcher
  for PostToolUse alone never sees failures.

**Matching the call.** PermissionRequest has no `tool_use_id`, so using an approval records, on it
(or on `auto_approved`), the call's hash (`approvals.call_hash`: the command for Bash, the tool and
arguments otherwise), the session and the transcript path. The post hook settles the open item whose
used, unsettled approval has the same hash, the same session (when both are known), and was used
at most `CALL_WINDOW` (30 minutes) before; if two items proposed the same call, the earliest use.
Nothing else is touched: no other item, no proposal without a used approval, nothing once settled.

**Settling it** (`ledger.settle_call`):

- success: the proposal is resolved `done`, "carried out by the approved call (<tool>)". Outreach
  (and `learn:` items) keep their own closing command: the approval is marked `carried_out`
  (`approval-carried-out` in the history) and `ledger sent` records the ref and resolves it, as
  before; no double close.
- failure (PostToolUseFailure, or a response with `is_error`, a non-zero exit code or
  `interrupted`): the proposal stays open, the approval is marked `failed` and the history gets
  `approval-failed` with the reason and that a new approval is needed.
- a Bash call sent to the background only started: nothing is recorded.

The hook reads the ledger first and takes the write lock only on a match (checking again under
it), always exits 0 with no output, and with the flag off does nothing.

**Where a proposal stands for me** (`approvals.proposal_status`, used by the console's *Needs you*
and Ledger groups, `ledger list` and `ledger.md`):

| Proposal | Status | Needs me? |
|---|---|---|
| no approval, or one for an earlier version | awaiting your approval | yes |
| approved, not used | approved, not yet made (bosun makes the call) | no |
| used, no result yet, or carried out (outreach waiting for `sent`) | carried out, closing | no |
| used, then `approval-failed` | the approved call failed; needs a new approval | yes |

An outreach item in `proposed` waits on me only while its proposal does.

## 5. A re-review request must match the live PR

A message asking a reviewer for another look says their review is addressed. Once, such a bump was
written after the first review round, carried into a proposal after a second round had arrived
(three new threads), regenerated from the same old text the next morning and sent: approved and
standing approvals alike only check that the call is the proposed one, and the ledger cannot see a
review that came after the last report. So with `BOSUN_APPROVALS_CHECK_REVIEW_THREADS=1` (the
default; read on every call) the hooks check the live PR before such a call goes out:

- **Which calls:** an allowed call (approved in chat or standing) that carries out the proposal of
  outreach with purpose `review` about a PR (its parent `mypr:` item, else a PR URL in its url,
  subject or details), `gh pr edit ... --add-reviewer` on a `mypr:` item, or `gh pr comment` on a
  `mypr:` item with one of the standing comment texts (`BOSUN_STANDING_GH_COMMENTS`). Nothing
  else touches the network.
- **The check** (`guard.check_bump`, over `lib/pr_threads.py`, read-only GraphQL through `gh`
  within `BUMP_CHECK_SECONDS`, 20 s, under the hooks' 30 s timeout): no review thread awaits the
  author (unresolved, last comment not by the PR's author), and no review by someone else was
  submitted after the proposal was recorded (`proposed_at`; the author's own thread replies are
  reviews too and do not count). Bots never count either way (GraphQL type Bot, or a login ending
  in `[bot]`): a review or AI bot that comments on every push would otherwise deny every
  legitimate bump, so its threads never await the author and its reviews are never newer. The
  exception is a reviewer bot the site relies on (`BOSUN_REVIEWER_BOTS`, its logins): its
  threads await the author and its reviews can be newer, like a person's, so a re-review request
  waits until its comments are answered. Its review is never an approval (`pr_threads.approvals`).
- **It disagrees:** `--approvals` denies the call, naming the threads (up to three URLs), the
  newer review and the threads per round, and what to do: run `bosun pr-threads <url>
  --awaiting-author`, hand those threads to the PR's window, then write and propose the message
  again from that output. `--permission-request` decides nothing, so the approval is not used up.
- **GitHub cannot be read** (gh fails, times out, or is missing): `--approvals` answers `ask` with
  the error and `--permission-request` decides nothing, so Claude Code's prompt asks me. This
  follows how the hooks fail elsewhere (a hook that cannot decide leaves the prompt), and neither
  sends the message unchecked nor blocks it until GitHub is back.
- `ledger sent` is not checked: it records a message that already went out.

The PermissionRequest hook reads the PR again rather than trusting the PreToolUse result: the two
hooks share no state, and a review can land in between. That is one more read-only GraphQL call
per re-review request, about a second.

**Cleanup.** `ledger resolve-carried-out [--dry-run] [--transcript PATH ...]` settles proposals
whose approval was used without a result recorded (calls made before this hook): it looks for the
exact proposed call within five minutes of the use in the transcript recorded at use, else the
given paths, else the orchestrator's transcripts written since, and settles it by the tool
result's `is_error`. Without such evidence it lists the item for resolving by hand and changes
nothing.

## 6. Approved ahead of time

Built 2026-12-05. "Approve now, and do all of these as they come": until then the closest I had was a proposal
recorded before its call was possible (a re-queue of a PR not yet green), approved and kept valid for the day; and a
merge that ran and then dropped out of the merge queue (a conflict after earlier merges, a failed queue run) had
used its approval up, so every re-queue asked again.

**A grant, not an early approval.** `bosun ledger pre-approve <id>... --quote '<my words>' [--action merge|ready|merge,ready] [--until
8h|2d|HH:MM|ISO] [--runs N]` records, on each named item, a `pre-approved` history entry: my words, the action, until
when, the runs per item, where my words may start and the session's transcript they stand in (which keeps the entry
local, `CALL_CONTEXT`). It approves no call. When a covered PR becomes ready, the orchestrator proposes the exact
merge as for any call, and the guard (after `approved`, before the standing classes: `approvals.pre_approved`) lets
that proposal's call through, once, in place of a fresh yes, recorded as `auto-approved (pre-approval)` on the item
and the proposal (the standing path of `ledger.use_approval`), so `settle_call`, `ledger approvals --auto` and the
check-in's *Handled automatically* treat it like a standing class. Keeping the proposal as the trigger keeps exact
matching, single use per proposal and the post-call settling as they are; the grant only stands in for the yes.

**What the code bounds** (since #139 the code no longer judges what my words mean, so a misread yes would unlock
several calls instead of one; the scope is what limits that):

| Bound | Rule (`lib/approvals.py`) |
|---|---|
| Which items | the ids named when it is recorded, each an open `mypr:` item; never "all PRs" |
| Which call | `AHEAD_ACTIONS` (`merge` and `ready`, decided 2026-12-05; only those the grant names): a plain `gh pr merge <the item's own URL>` with only the phone's merge flags, or `gh pr ready <its URL>` with none (`phone_gh_problem`), never `--admin` or `--undo` |
| Until when | `--until`, 24 hours by default, at most `MAX_AHEAD` (7 days) |
| How often | `--runs` per item and call, 3 by default, at most 10 (`auto-approved (pre-approval)` entries since the grant whose action is that call, `runs_since`), so a ready never uses up a re-queue |
| When | `ahead_ready_problem`: the latest report on its work after the last hand-over says CI green with nothing open (`pr_ready`), or no CI with nothing open and GitHub shows that the PR gets no checks (below) |
| No double queueing | after a merge run (approved in chat, standing or ahead), another only once that run failed (`approval-failed`) or the PR left the merge queue (`queue-dropped`, from `bosun queue-watch`), and its window reported CI green after that run (`requeue_problem`): the conflict taken in, the failure fixed, or a flaky run re-checked; after a drop for infrastructure (section 7) no report, since nothing needs fixing |
| Ended | `ledger pre-approve <id> --revoke`, the item closing, or the history trim dropping the entry |

**A repository without CI** (2026-12-23). A window there can only report `--ci none`, so a grant never let its merge
through and each one asked me again. A grant now takes that report too, with nothing open, once GitHub bears it out:
the guard reads the PR (`gh pr view`, `pr_wait.read_pr_checks`) before it takes the ledger's lock, and only for a
call that a live grant and such a report wait on (`approvals.unchecked_pr`), so no other call pays for it. An empty
list of checks is not enough (`lib/no_ci.py`): GitHub lists a push's checks a little after it, and runs none on a PR
that conflicts with its base. So the PR must also be mergeable, and the report and the newest commit at least
`NO_CHECKS_GRACE` old (5 minutes, as for `bosun pr-wait`). A PR with any check listed, even a passed one, or one that
cannot be read is refused, and the reason says what to do. One gap stays: GitHub gives the commit's time, not the
push's, so a commit made earlier and pushed after the report counts as old at once. That is no weaker than a report of
`--ci green`, which is not tied to the head commit either. The same rule holds for a `ready` the grant names.
`pr_ready` itself stays green only: the standing classes, `ci-infra-retry` and `queue-watch` do not take a report of
no CI.

The ledger decides "mergeable again", not GitHub (as decided on 2026-10-21 for CI): the window's green report after
the hand-over that took the base branch in, plus queue-watch's drop record. The orchestrator still reads `gh pr view`
before it proposes and runs a merge, as for any approved one (policy, "Outward calls").

**Provenance.** The rules of section 1 hold, anchored differently: a grant has no proposal for my words to follow.
`ledger pre-approve` is refused outside the orchestrator's session (a grant outlives the session, so it is checked
where it is recorded). In the session, my words must be in my last prompt (within `LATE_RECORD`), and every covered
item named, in my quoted words (its `mypr:` id, URL or number standing alone, `approvals.names_pr`) or by its id in a
reply of the turn they answer (`approvals.grant_anchor`), with the same quote rule (`approval_quote_in`). Whether
the words say yes is the orchestrator's reading by the policy, not a phrase the code looks for. The entry
records that transcript, and at each run the guard checks the quote there again, with the age limit lifted (it was
verified when recorded), not in the calling session's: the orchestrator starts a new conversation each morning and
after an update, and a grant meant for "as they come" has to outlive that. A forged grant still needs my words in a
session's transcript, naming those PRs or after a reply naming them.

**A chat yes to an offer** (2026-12-24). Two PRs were each offered on the phone, 45 minutes apart, and I answered a
later plan in chat by its line numbers. Neither my words nor the reply before them named the PRs, so the quote was
refused and both waited overnight. An open offer already fixes what a name would have: the PRs, the calls, until when
and the runs. So when every PR of the call has one (`approvals.offers_on`) and the call's terms are the offers', my
words need only pass the check of `ledger approve`: typed in the orchestrator's session after the last of those offers
(`approvals.offer_words_since`), not in my last prompt, and with no PR named. `--action`, `--until` and `--runs` left
out are each PR's own offer's, since two offers of 24 hours never end at the same time; one that is given must be equal
to every offer's. With other terms, or a PR with no open offer, the rule above holds. Which PRs my words say yes to is
still the orchestrator's reading: it names only those in the call, and leaving a PR out of an offer that covers several
ends that offer for the rest. The grant keeps the offer's time as `since`, so the guard's check at each run is the same.
`ledger pre-approve --revoke` ends an open offer as well as a grant.

A refusal prints the one question to ask me (`approvals.ahead_question`: the PRs by id, the calls, until when, the
runs) and the command that records my yes, and tells the orchestrator to ask it in the same reply. The question names
each PR, so a bare "yes" to it counts. Words from another window never do: the command is refused where bosun knows the
window is not the orchestrator's (`from_repo_window`) or the session's transcript is not in the orchestrator's folder
(`granting_session`). Until then a repo window's own words could record one, if they named the PRs.

**Where it shows.** A proposal a live grant covers (`approvals.covered`: in scope, runs left) waits on bosun, not on
me: `needs_you_now` and `label_now` ("pre-approved until <time>: bosun makes the call once the PR is ready") are what
`ledger list`, `ledger.md`, the console's *Needs you* and the phone's proposals use. On the phone such a proposal
gets no card, since there is nothing for me to answer; a merge it does not cover (its runs used, its time past, a
flag outside the scope) shows as before, and Approve there approves that one call. `bosun queue-watch` records the grant's end time on a drop (`pre_approved`) and its next step says the
re-queue needs no new yes; `QUEUE_TAIL` and the policy tell the orchestrator to make the call once the window reports
green.

**Given on the phone** (decided 2026-12-05: behind Face ID, as its own card listing the PRs and when it ends). The
orchestrator offers a grant (`ledger pre-approve <id>... --offer [--action] [--until] [--runs]`, no quote): a
`pre-approval-offered` history entry on each covered PR, with the offer's fields (`approvals.Offer`). bosun's report
sends each open offer (`approvals.open_offers`: every PR still an open `mypr:` item whose latest grant entry is this
offer, its time ahead) as a `proposal` ask on its first PR, answerable, whose card `phone_proposals.offer_card`
writes from the offer's fields alone, never from the orchestrator's text: the calls, every PR (at most
`MAX_OFFER_ITEMS`, 8, so the list is never cut), until when and the runs. Its ask id hashes those fields
(`Offer.digest`), so a changed offer is another ask, and the phone needs no change: it shows any answerable proposal
behind Face ID. `bosun phone answer` finds the offer again under the ledger's lock and records, on Approve, the grant
on each PR with `via: phone` and the Answer record (which a relay's retry is known by), or on Reject a
`pre-approval-declined`. A grant with `via: phone` has no words to check (`grant_words_problem`), as for an approval
from the phone; only `phone_proposals` writes it, and the guard keeps `bosun phone answer` to the relay. A grant
with neither words that count nor `via: phone` lets nothing through. A grant given in chat, a revoke or a newer
offer closes an open offer. A live grant gets no card of its own yet: `ledger pre-approvals` lists it.

## 7. Infrastructure failures: re-queue and re-run within limits

Built 2026-12-14. A merge I approved that GitHub took out of the merge queue used my approval up, and so did a
re-run of CI that failed for no fault of the change: a job no runner ever picked up (GitHub's hosted macOS runners
ran short), a queue run that lost its runner. Each re-queue or re-run asked me again, for a call I could not refuse
on its merits. A grant ahead of time (section 6) covers re-queues of PRs I named; this covers every PR of mine, and a
re-run too, without a word from me each time, inside limits the code holds.

**What counts as infrastructure** (`lib/ci_infra.py`, pure, read from GitHub's jobs of the run's latest attempt):
the run ended `failure`, and every job that did not pass (`success`, `skipped`, `neutral`) ended `cancelled` or
`timed_out` without a runner (`runner_id` 0) and without a step. That is what GitHub shows for a job no runner
acquired (its annotation says "The job was not acquired by Runner"; bosun reads the fields, not the words). A job
that ran a step and failed, or timed out after it started (a hang the change may have caused), makes the run a
real failure, unless that job only gathers a matrix of its own name whose jobs never got a runner (the required
`smoke` check, which `needs` its shards `smoke (1 of 3)`, ... and fails when one never started: in this
repository's merge queue that was every infrastructure failure of the week it was built). A run that ended
`cancelled` (a person, or a newer push) or has no jobs is unknown. A re-run is for infrastructure only. A flaky test is not infrastructure to the code: whether a failure was flaky
is a judgment, so the PR's window re-checks it and reports, and the re-queue after that follows the rules below.

**A second try that passed** (2026-12-25). This repository's CI runs a job that never got a runner once more
in the same run, as `<name>, again`, and its required checks pass when that one did, but GitHub still ends the
run `failure` with the first job `cancelled`. Such a job (never started, and a job of its name with `, again`
in the same attempt that ended `success`) counts as passed: `bosun pr-wait` calls the PR ready and names it,
and the guard refuses the re-run, since there is nothing to run again. GitHub merges a PR from the queue on
such a run, some seconds after it ends, and shows it as queued until then, so `bosun queue-watch` and pr-wait
wait for it; one that is open and out of the queue all the same (the queue's time limit) is an infrastructure
drop, to be queued again. It is no more than that: a job that ran and failed stays a failure whatever a second
try says, a second try that ran and failed is one too, one that was lost as well leaves infrastructure, and
any other failure in the run is judged as it was. The rule reads the jobs and not which checks the ruleset
requires, because a check that is not required (`clean-mac`, `sandbox`) can fail for a real reason too.

**`ci-infra-retry`**, a standing class (off unless `BOSUN_STANDING_CLASSES` names it), covers two calls:

- **A re-queue** (`approvals.standing_requeue`): the exact merge command of a pending proposal on my open, ready
  PR (`pr_ready`), when the item's last merge run was followed by a `queue-dropped` record whose cause is
  `infrastructure` (bosun queue-watch classifies the failed queue run), or `conflict` or `failed-run` with the
  window's CI-green report after that run (`requeue_problem`: the base branch taken in, the failure fixed or a
  flaky run re-checked, and re-tested). The command is the one the drop recorded, word for word, and only `gh pr
  merge <its URL>` with the flags the phone may approve (`phone_gh_problem`: no `--admin`). The proposal is still made (`ledger propose --run`, the
  command the drop recorded), so that its call settles it and queue-watch watches the new run.
- **A re-run** (`approvals.standing_rerun`): exactly `gh run rerun <id> --failed --repo <owner/repo>`, one plain
  command, of a run the guard reads at the call (`queue_watch.read_rerun_facts`: the run, its latest attempt's
  jobs, the PR): a `pull_request` run of my open PR in the ledger, at the PR's current head, completed and
  classified infrastructure. `bosun pr-wait --until ready` reads a failed check's run the same way
  (`read_rerun_facts`, and while the run still goes, its jobs that ended so far) and, when every failed check
  failed for infrastructure, names it and gives this exact call, once the run has ended; its merge-queue
  verdict names an infrastructure drop as queue-watch does, with the re-queue as its next step, never a
  re-run.

| Bound | Rule |
|---|---|
| Whose yes | a re-queue only after a merge run made on my yes (`approval-used`, or a grant's `auto-approved (pre-approval)`); the class never starts a merge I did not approve, and a grant taken back since (`pre-approval-revoked`) ends it |
| How often | `BOSUN_STANDING_INFRA_RETRIES` (2) re-queues under the class since that merge run, and as many re-runs per PR in the time below, counted from the item's `auto-approved (ci-infra-retry)` entries |
| Until when | `BOSUN_STANDING_INFRA_RETRY_HOURS` (24): from that merge run for a re-queue; for a re-run, the run's age and the window over which re-runs are counted |
| Once per drop | the re-queue becomes the item's last merge run, so the next one needs a new drop |
| Not read | the guard reads the run for a re-run only; a run it cannot read is refused, never allowed |

**Still green** (2026-12-15). An infrastructure drop needs nothing of the window, but the orchestrator still sent
it a `delegate --update` to confirm CI, and over 13 drops of one PR each round trip only found the same green head
and woke a busy session; the hand-over also made `pr_ready` wait for a new report. So queue-watch records on an
infrastructure drop whether the PR's head is the commit its window last reported green on (`green_head`: a
workflow run on that commit and branch was created before the report, so it was the head then, and it is the head
now), and its next step then says to send the window no update. The guard's rules are unchanged: its re-queue
already goes on the window's green report after the last hand-over, which the drop leaves standing.

Each call is recorded on the item as `auto-approved (ci-infra-retry)` and listed under **Handled automatically**,
as every standing class is. A re-run is the second place the guard reads GitHub (after the re-review check of
section 5): whether a run's jobs had a runner is by definition not in the ledger. It reads only for `gh run rerun`
with the class on.

## Repo sessions

Repo sessions on Claude Code run with `BOSUN_CLAUDE_FLAGS` (by default `--permission-mode auto
--chrome`). Auto mode prompts only after blocking several actions in a row, and bypass mode never does,
so they rarely hang on these calls (a week of real transcripts in bypass mode had no permission prompt
in a repo session other than questions; the watchdog's `waiting` check reports the rest). Repo sessions
on Codex run with `BOSUN_CODEX_FLAGS`, whose automatic reviewer decides without a prompt
([harnesses.md](harnesses.md#what-codex-needed)). A site that runs Claude Code sessions in a prompting
mode could get the same pair of hooks through `repo_session_settings` (which only Claude Code windows
get), behind the same flag; the
quote check would then read the repo window's own transcript, and `pasted_hashes` for that window.
Not wired.

## Cost

Each gated call runs the hook three times (PreToolUse, PermissionRequest, and PostToolUse or
PostToolUseFailure), and with the flag on the PreToolUse and post hooks run for every Bash and MCP
call: 0.15 to 0.4 s each, mostly `load_config`; the post hook reads the ledger only for a gated call. The quote
check reads the session's transcript (tens of MB late in a day) only for a call that matches an
approved proposal.

## Decisions (2026-10-21) and what to revisit

- **CI evidence comes from the window's report** (`--ci green`), not from the hook calling GitHub:
  the hook stays fast, offline and deterministic over the ledger, and the window that pushed is the
  one that watched the checks. Three exceptions read GitHub, each only for its own call: the re-review
  check (section 5), since a review newer than the report is by definition not in the ledger, which asks
  me when it cannot read the PR; a re-run under `ci-infra-retry` (section 7), since whether a job had
  a runner is not in it either, which is refused when the run cannot be read; and a pre-approved call on a PR
  whose window reported no CI (section 6), since a report cannot tell a repository without CI from checks not
  listed yet, which is refused when the PR cannot be read.
- **The standing classes stay as strict as described above.** The replay of a week of history
  showed what they leave to me: re-review bumps sent while the item showed a newer hand-over than
  its report, and notes about other people's PRs in the PR channel. Revisit after a week of real
  `bosun ledger approvals --auto` data, before widening anything.
- **Remote Control approvals need no special case** (Remote Control prompts are ordinary user turns,
  above). A message from bosun's phone app through the relay never approves: approving from the phone
  takes an approval of its own kind ([phone-relay.md](phone-relay.md#proposals-on-the-phone)).
- **An approval from the phone** (`{"at", "hash", "via": "phone", "answer"}`, no quote) is recorded only by
  `bosun phone answer` on my Approve behind Face ID, in process under the ledger's lock; no ledger command
  writes one. The guard takes it without a quote check, but only while its hash matches the spec, it is unused,
  and `approvals.phone_scope_problem` still allows it: `gh pr ready <url>` or `gh pr merge <url>` (only
  `--squash`, `--merge`, `--rebase`, `--delete-branch`, `--auto`) on that `mypr:` item's own PR. A task's
  acceptance from the phone is a transition with `user:` evidence, not an approval. Single use, as any approval.
  On a plan on a task already accepted (a proposal with no spec, `approvals.is_task_plan`) it is tied to the
  proposal's exact text as for a learning change, below: the orchestrator carries the plan out, any message to
  other people or gated call in it still proposed on its own, then resolves it; nothing passes the guard on it.
  On a learning change (never one that messages someone) the phone approval is tied to the proposal's exact text
  (`text_hash`), since it has no spec: `proposal_status` counts it approved only while that text is unchanged, and
  the orchestrator then runs `bosun learn apply|done`; nothing passes the guard on it.
- **An approval is used even if its call fails** (above, "Once"); the failure puts the proposal
  back under *Needs you* (section 4).
