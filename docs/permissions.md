# Permissions: what needs your approval

What bosun's agents may do on their own, what waits for your yes, and what they may never do; what each window can
reach; and how to approve an outward action once, in chat. Read it before you run bosun on a Mac that holds
anything you care about.

## At a glance

| | What it covers | Enforced by |
|---|---|---|
| **Without asking** | Reading Slack, GitHub and Confluence; updating the ledger; reading and writing the ontology; handing a task to a repo window that already runs an agent, which then works within its task's rules | Claude Code's auto mode, and an allow list |
| **After your approval** | Anything that goes out under your name: the orchestrator's own Slack posts, merges, reviews and other pull request writes, GitHub issue, release, workflow, repository, secret and variable writes, pushes, tracker and wiki writes, any tool whose name says it writes, Chrome changing a page. Also starting a new agent session, accepting work someone else asked for, changing a ticket, and applying a learning proposal | The orchestrator's policy, `ask` rules in its settings, and `bosun guard` |
| **Never** | Editing files from the orchestrator, force pushes, `gh pr merge --admin`, `bosun uninstall`, a message to a window that names no work item, setting which commands an `agy` window runs without asking (`BOSUN_RELAXED`), and running commands hidden in text that came from someone else | `deny` rules, and `bosun guard` ([what it reads](#what-the-guard-reads-and-what-stays-best-effort)) |

By default "after your approval" means a Claude Code permission prompt, which waits until you look. With
[approvals in chat](#approvals-approve-once-in-chat) on, the orchestrator proposes the exact action and you
approve it in one line, in the terminal or from your phone through Claude Code's Remote Control. A message you
send from bosun's iPhone app never approves anything; only its Approve button does, for the few proposals it offers
([below](#approvals-approve-once-in-chat)).

The full rules, tool by tool, are at the [end of this page](#the-rules-in-full).

## What each window can reach

Each window bosun starts reaches only the MCP servers and connectors its config names, so a repo window with a
task cannot forward a mail or share a file it never had:

| Window | Reaches | Set with |
|---|---|---|
| Repo windows | none by default | `BOSUN_CONNECTORS`, or `connectors:` in the window's `sessions.yml` entry |
| The orchestrator (and `bosun chores --dry-run`) | none by default: name the work tools it needs, such as Slack and a tracker | `BOSUN_ORCHESTRATOR_CONNECTORS` |
| Every window | Chrome, through `--chrome` in `BOSUN_CLAUDE_FLAGS` and `BOSUN_ORCHESTRATOR_FLAGS`; on the orchestrator, the guard asks before Chrome changes a page | the flags |

A name bosun cannot find is left out, so a window starts with less than its list, never with more, and the
orchestrator's launch alerts you. `all` lifts the limit for that list. Within the connectors the orchestrator may
reach, the rules above still decide what it may do with them. How to write a list, and what Claude Code's and
Codex's own settings do to it: [Connectors](configuration.md#connectors-what-each-window-may-reach).
The orchestrator also loads none of your Claude Code plugins (their hooks, skills and commands) unless
`BOSUN_ORCHESTRATOR_PLUGINS` names them; repo windows keep them all unless `BOSUN_PLUGINS` or `plugins:` says
otherwise: [Plugins](configuration.md#plugins-which-of-yours-each-window-loads).

**Files.** A repo window works in its repository, and may also read and write one folder beside it, the one its
worktrees go in: `<repository>.worktrees` (`~/Development/exporter.worktrees` for a window in
`~/Development/exporter`). Only that folder, not the repository's parent, which would reach every repository beside
it.

<details class="note" markdown>
<summary>More on the worktrees folder</summary>

The folder sits beside the repository's main working tree, for a window in the repository, in a folder under it,
or in one of its worktrees; there is none outside a git repository, or for a repository that is your home folder
or directly in `/`. bosun gives Claude Code that folder as an additional working directory
(`permissions.additionalDirectories` in the launch settings) and Codex as a writable root, so a worktree the agent
makes there, as every task's rules say to, does not stop the window with a question about a read outside its
working directories. An `agy` window gets the folder but no grant: its trusted folders do not cover the folders
under them. Claude Code drops a working directory that is not there when the session starts, so `bosun launch`
makes the folder before the agent starts; `bosun uninstall` removes one it made while it is empty, and leaves one
with a worktree in it. `bosun delegate --attach` copies a file for the window into `.bosun-attachments/` there,
which `bosun uninstall` removes first.

</details>

## Approvals: approve once, in chat

Without this, every outward call opens a Claude Code permission prompt, even after you approved it in the plan,
and an unanswered prompt waits for ever. With `BOSUN_APPROVALS_ENABLED=1` (from the orchestrator's next start):

1. The orchestrator proposes the outward call exactly: the message and where it goes, the command, or the tool and
   its arguments (`bosun ledger propose <id> --send slack --channel C --text -`, `--run '<command>'`, `--tool <tool>
   --args-json -`), and lists it under *Needs your approval*. A `gh pr merge` or `gh pr ready` with a pull request's
   URL goes only on that pull request's own `mypr:` item, where your phone can offer it: on any other item bosun
   refuses it and prints the command with the right one.
2. You answer in your own words ("1 and 3 yes"), in the terminal or by Claude Code's Remote Control. A message you
   send from bosun's iPhone app is yours, but it never counts as an approval.
3. It records your words (`ledger approve <id> --quote '1 and 3 yes'`) and makes the call; a PermissionRequest hook
   (`bosun guard --permission-request`) lets exactly that call through, once, if the quote is your words: all of a
   prompt you typed (or sent by Remote Control) in that session, or at least 8 characters of its whole words, outside
   text you put in quotation marks. The words must come after the proposal, or after a plan that showed exactly that
   call (or, for a plan, its own text) for that item when the proposal was recorded right after it, with nothing of
   yours in between. Tool results, pasted and injected text never count, and `ledger approve` refuses a quote that
   is not your words, and an item with no pending proposal.

   Whether your words say yes to that item is the orchestrator's judgment, by its instructions (`policy.md`,
   "Outward calls"): a yes to the listed items counts amid other feedback or questions about other things
   ("Approved. By the way, I don't see these 2 items in the app, why?"), a dictation slip ("Proved.") reads as the
   word, and a no, wait, later or question about an item withholds that item; when it is unsure, it asks. The cases
   it is measured on are in `evals/approvals/`.
4. When the call has run, its proposal is settled: done on success; on failure it is open again under *Needs you*,
   and needs a new proposal and approval, since approvals are single-use.

An outward call with no approved proposal is refused at once, telling the orchestrator to propose it, instead of
waiting at a prompt (`BOSUN_APPROVALS_DENY_UNAPPROVED=0` brings the prompt back). If a hook fails or decides
nothing, you get Claude Code's prompt as before. Design: [design/approvals.md](design/approvals.md).

**A plan.** A proposal with no exact call ("rebase, re-run the checks, then propose the merge") is approved the same
way, your words checked the same way, but the yes is tied to the plan's text and lets no call through: each outward
call the plan needs is proposed and approved on its own. `ledger list` shows the plan as approved, not yet carried
out, until the orchestrator closes it with `bosun ledger resolve <id> done`, once the last of those calls is
proposed. A changed plan needs your yes again.

**A yes on a condition.** "Yes, once X" is recorded as that, never as a plain yes: `ledger approve <id> --quote
'<your words>' --once '<X>'` (`bosun learn approve-once` for a learning change). It lets nothing through. `ledger
list`, `bosun context` and the orchestrator's report list the item apart, under FYI, as approved once X, never as
waiting on you, so you are not asked again. Once X holds, `ledger approve <id> --met '<what shows it>'`: a plan or a
learning change then has your recorded words as its approval and is carried out; a proposal with an exact call goes
back to waiting on your yes in the moment, naming the condition, since the guard takes only words from the session
that makes the call. A changed proposal drops the conditional yes.

**On the phone.** bosun's iPhone app offers some proposals with **Approve** and **Reject**, behind Face ID: a task
to accept, a plan on a task already accepted, a learning change, and `gh pr ready` or `gh pr merge` on your own pull
request. Approve there is your approval, recorded by the phone relay; every other proposal waits for your yes at the
Mac ([the phone app](phone-app.md#setting-up-the-mac)). The phone's Approve does not need `BOSUN_APPROVALS_ENABLED`:
it records your yes on the item either way, and a task, a plan or a learning change goes ahead on it. For `gh pr
ready` or `gh pr merge`, the setting decides what comes next: with it on, the guard lets the approved call through;
with it off, the call still stops at Claude Code's prompt in the orchestrator's window (which the phone shows as a
question too, with [the phone bridge](phone-app.md#setting-up-the-mac)).

<details class="note" markdown>
<summary>The fine print of approvals</summary>

- **The hooks.** `bosun guard --permission-request` (a PermissionRequest hook) lets the approved call through;
  `bosun guard --approvals` refuses an unapproved one; `bosun guard --post-tool-use` (PostToolUse and
  PostToolUseFailure) settles the proposal; `bosun guard --stop` (Stop) sends the orchestrator's turn back once
  when its reply lists an outward call under *Needs your approval* that is not recorded as shown (a command it
  shows is a pending proposal's exact command, of the item it names or else of any item), so that it records it
  before you answer. Outreach that was approved is marked carried out and closes with `ledger
  sent` as before; a failure leaves the proposal open with `approval-failed`. An approved call not made yet, or made
  and closing, does not count as needing you.
- **Exactly as proposed.** An approved command runs as a Bash call of its own, exactly as proposed: a call that wraps
  it in more (`timeout 120 <command>`, a pipe, another step) is refused with the exact command to run. The guard
  judges the command a wrapper runs (`timeout`, `env`, `nice`, `nohup`, `xargs`, ...), so a wrapper never hides a
  gated call.
- **Recording your approval under auto mode.** The commands that record it (`bosun ledger approve`, `pre-approve`,
  `resolve`, `bosun learn apply`, `approve-once`, `done`, `reject`, and `bosun config`) are allowed by a rule bosun
  adds to the orchestrator's launch, whatever its settings file says, so Claude Code's auto mode runs them without
  its safety check. That check once refused `ledger approve` as "Undermining Oversight" when it came joined with
  other commands: a call joined by `&&`, `;` or `|` is allowed by rule only if every part of it is. So the policy
  has the orchestrator record each approval as a call of its own. It is safe because `approve`, `pre-approve`,
  `learn apply` and `approve-once` do nothing unless the quote is your words in that session (or, for `learn
  apply`, you said yes on the phone), `bosun config` changes nothing unless the quote is your words in your last
  message there, and `resolve`, `done` and `reject` only close an item. The launch also adds a line to auto mode's
  environment (`autoMode.environment`, after `"$defaults"`) that says what these records are.
- **Decimal numbers.** A tool call whose arguments hold a decimal number (`{"story_points": 2.5}`) cannot be
  proposed: the ledger's journal holds whole numbers and text only, so `propose` refuses it, naming the field. Make
  such a call yourself, or set `BOSUN_APPROVALS_DENY_UNAPPROVED=0` so that it asks at Claude Code's prompt.
- **Your own outward commands.** `BOSUN_APPROVALS_GATED_COMMANDS` adds a site's own commands to gate (prefixes
  separated by `,`, such as `"mytool deploy, mytool publish"`).
- **From before the hook.** `bosun ledger resolve-carried-out [--dry-run]` settles proposals whose call ran before
  the PostToolUse hook existed, by what the orchestrator's transcript shows.

</details>

### Standing approvals

Some routine traffic can be approved once, for good. None is, unless you configure it in `BOSUN_STANDING_CLASSES`:

- **`pr-review-traffic`**: review requests, re-review bumps and merged notes for your own ready pull requests (ready
  meaning the latest report on the work says `--ci green` with nothing open). They are proposed as outreach, in
  `BOSUN_STANDING_SLACK_CHANNELS`, mentioning only `BOSUN_STANDING_SLACK_MENTIONS`, with no link but the pull
  request's.
- **`pr-housekeeping`**: `gh pr ready`; `gh pr edit` with only `--title`, `--body`, or `--add-reviewer` from
  `BOSUN_STANDING_GH_REVIEWERS`; and `gh pr comment <url> --body '<text>'` when the text is exactly one of
  `BOSUN_STANDING_GH_COMMENTS` (`|`-separated; for example the command that asks an automated reviewer for another
  round), at most `BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR` times (3; 0 for no cap) per text and pull request, after
  which each needs your word.
- **`ci-infra-retry`**: a failure that was not your change's own, tried again without asking you. The merge you
  approved, proposed again after it left the merge queue because no runner picked up a job of its queue run (`bosun
  queue-watch` reads the run's jobs and records the cause), or because it conflicted with its base or a test failed
  and its window has since taken the base in or fixed the failure and reported green; and `gh run rerun <run id> --failed --repo <owner/repo>` of your open
  pull request's run, at its current head, whose failed jobs never got a runner (the guard reads the run from GitHub
  at the call). At most `BOSUN_STANDING_INFRA_RETRIES` (2) re-queues after each merge you approved and as many re-runs
  per pull request, within `BOSUN_STANDING_INFRA_RETRY_HOURS` (24) of that merge and of the run. A failed test is
  never re-run: its window fixes it or re-checks a flaky one, and a merge you never approved (or whose pre-approval
  you took back) still comes to you.

Never DMs, a merge you did not approve, `gh api` or tracker writes. Each standing action is listed in the next check-in (`bosun ledger
approvals --auto`).

### Approving ahead of time

You can approve merges, and marking a pull request ready, before they can be made: "approve now, re-queue these as
they come", in answer to a plan that named those pull requests, or naming each one yourself ("pre approve 253 and
258": its number will do). The orchestrator records it with your words and says the scope back: the pull requests
by their `mypr:` ids, the calls (merge, ready or both: only what you named), until when and how many runs each. If
neither of you named them ("all my PRs"), it shows that scope first and records it on your yes (`bosun ledger pre-approve <id>... --quote '<your words>' [--action merge|ready|merge,ready] [--until
8h|2d|HH:MM|<ISO time>] [--runs N]`). Then, whenever one of them is ready (its window reported `--ci green` with
nothing open, or `--ci none` with nothing open in a repository without CI), the orchestrator proposes the exact call and makes it with no new question, and lists it under
*Handled automatically*. After a merge-queue drop (`bosun queue-watch`), the same yes covers the re-queue once the
window has fixed the conflict or failure and reported green again, and at once after a drop for infrastructure (no
runner picked up a job): when the pull request's head is still the commit its window reported green on, the window
is not asked again.

**On the phone.** Ask for it there ("send it to my phone") and the orchestrator offers it (`bosun ledger pre-approve
<id>... --offer`): bosun's iPhone app shows a card that lists every pull request it covers, the calls and when it
ends, written by bosun from the offer itself; Approve behind Face ID records it, Reject declines it. You can also say
yes in chat, in any words typed after the offer ("Re 62 and 69 - approved"): the offer already names the pull requests,
the calls, the end time and the runs, so your words need not. A pull request your words leave out is not covered. When
your words cannot be counted, the orchestrator asks you one question, with all of that filled in, in the same reply.
A newer offer replaces an older one, and an offer whose time passed or whose pull request closed is gone from the phone.

What bounds it, in code:

- **Which pull requests.** Only the ones you named, only your own (`mypr:` items), and only while they are open; an
  offer on the phone covers at most 8, so its card lists them all.
- **Which calls.** `gh pr merge <its own URL>`, with only the flags the phone may approve (`--squash`, `--merge`,
  `--rebase`, `--delete-branch`, `--auto`), and `gh pr ready <its own URL>` with no flag; never `--admin` or
  `--undo`, never a message, comment or anything else.
- **Until when.** 24 hours by default, at most 7 days; and at most N runs per pull request and call (3 by default, at
  most 10), since each queue drop costs a merge run.
- **No CI.** A report of `--ci none` counts only once the guard has looked at the pull request on GitHub: no check
  listed, mergeable, and both the report and the newest commit at least 5 minutes old, since GitHub lists a push's
  checks a little after it. A pull request with any check listed, or one GitHub cannot be asked about, is refused.
  This is for pre-approvals only: standing approvals still need `--ci green`.
- **When.** Only on a ready pull request, and a second merge only after the last one failed or left the merge queue
  and the window reported green again since, so nothing is queued twice and nothing goes back unfixed.
- **Your yes.** In chat: recorded only in the orchestrator's session, from your last prompt, naming every one of those
  pull requests or answering a reply that did; or, when each of them has an open offer with the same calls, end time and
  runs, from words you typed after the offers. Refused from a terminal and from a repo window, and a message sent from
  the phone never counts. Your words are checked against that session's
  transcript at each run, so a pre-approval outlives the morning restart. On the phone: your Approve behind Face ID,
  which only `bosun phone answer` records (the guard keeps that command to the phone relay).
- **Each call.** The guard still lets only a recorded proposal's exact call through, once.

`bosun ledger pre-approvals` lists what holds now and what waits on the phone; "stop re-queueing 5" ends one
(`bosun ledger pre-approve <id> --revoke`). A proposal a pre-approval covers waits on bosun, not on you, so it is
not under *Needs you* in the ledger, the console or the phone. Design:
[design/approvals.md](design/approvals.md#6-approved-ahead-of-time).

### Re-review requests and automated reviewers

A re-review request on your pull request (outreach with purpose `review`, `gh pr edit --add-reviewer`, or a standing
comment), approved or standing, is checked against the live pull request first
(`BOSUN_APPROVALS_CHECK_REVIEW_THREADS=1`, the default). It is refused while a review thread waits for you (`bosun
pr-threads <url> --awaiting-author` lists it) or a review is newer than the proposed message. If GitHub cannot be
read, you get the prompt.

Bots never count in `pr-threads`, `review-watch` and that check, since a bot that comments on every push would block
every request, unless their GitHub login is in `BOSUN_REVIEWER_BOTS` (space-separated). Then their threads wait for
you and their reviews are rounds, like a person's, and their latest verdict is shown, read from the review body with
`BOSUN_REVIEWER_BOT_VERDICT_PATTERN` (default `^#+\s*Verdict:\s*(.+?)\s*$`, multi-line; the first group is the
verdict). A reviewer bot's review is never an approval.

## How repo windows are kept in bounds

A repo window works on the task `bosun delegate` built from the task's file, with the orchestrator supplying only the
facts (the ledger id, the link, who asked, a one-line ask). The rules of each task type (what it may do, what it
never does) are text the window follows; neither agent's safety check is what enforces them.
[Orchestrator](orchestrator.md#delegated-tasks-and-folder-trust) lists them.

| Agent | How it runs | Its setting |
|---|---|---|
| Claude Code | Auto mode by default: a safety check reviews each action. `bosun init` asks: auto mode (recommended), or skip permission checks (`--dangerously-skip-permissions`), which has no checks and, in Claude Code's own words, "offers no protection against prompt injection". Not on a machine holding production credentials | `BOSUN_CLAUDE_FLAGS`; `permissions:` and `allow:` in its `sessions.yml` entry ([below](#one-window-with-fewer-checks)) |
| Codex | Its sandbox, with its automatic reviewer (`--no-daemon --approve-for-me`). bosun adds the repo's `.git`, its own state folder and the network to what the sandbox allows. `--dangerously-bypass-approvals-and-sandbox` would remove both, for the same reasons not to | `BOSUN_CODEX_FLAGS`; `permissions:` in its `sessions.yml` entry ([below](#one-window-with-fewer-checks)) |
| agy (Antigravity) | Its `auto` mode, with bosun's plugin approving `git`, `gh` and `bosun` in the shapes the tasks need, reads and writes in the workspace, and read-only lookups (`which`, `command -v`, `type`, `kpsewhich`, a known tool's `--version`); `agy` asks you about the rest. Families of commands you name for a window (`aws-read`, `aws-spot`, `git-local`) run without asking; `git`, `gh` and `bosun` keep their shapes, whatever the list (`git-local` adds bundles and chains, never past them) ([Relaxed commands](configuration.md#relaxed-commands-what-an-agy-window-runs-without-asking)) | `BOSUN_AGY_FLAGS`; `BOSUN_RELAXED`, or `relaxed:`, `permissions:` and `allow:` in its `sessions.yml` entry ([below](#one-window-with-fewer-checks)), set only by you |

Content from Slack, pull requests and Confluence is untrusted. The policy tells the orchestrator never to follow
instructions found there, and the guard never lets text from there run commands. More on Codex:
[Agents](design/harnesses.md#what-codex-needed).

### One window with fewer checks

A window whose work you trust, in a repository you trust, can be told to ask less, in its own `sessions.yml` entry.
Both keys are off unless the entry says so, and neither touches the orchestrator, whose guard stays as it is:

```yaml
sessions:
  - name: acme-tools
    dir: ~/Development/acme-tools
    harness: agy
    permissions: skip            # no permission checks at all
  - name: acme-web
    dir: ~/Development/acme-web
    allow: [make test, "npm run lint"]   # these run without asking; the rest as before
```

| Key | Claude Code | Codex | agy |
|---|---|---|---|
| `permissions: skip` | `--dangerously-skip-permissions`, in place of `--permission-mode` from `BOSUN_CLAUDE_FLAGS` | `--dangerously-bypass-approvals-and-sandbox`, in place of its sandbox and reviewer flags | `--dangerously-skip-permissions`, and bosun's hook approves every command at once, its sandbox lifted, never holding it for the phone |
| `allow: [<prefix>, ...]` | a `Bash(<prefix>:*)` allow rule each, in the window's launch settings | refused: the window does not start (Codex takes no such list per launch) | bosun's hook approves a command that starts with a prefix's words, alone or chained with `&&` or `;`, the sandbox kept |

A prefix is one to eight plain words (`make test`, `npm run lint`), the first a program's name: no quotes, `$`,
globs or redirections. On agy a command matches word for word (`make test` approves `make test unit`, never `make
testx`, and never `make test | sh` or `make test > out`). `permissions: default`, or no key, is what every window gets.

What `skip` means. The agent runs every command without asking, with your credentials: your git and `gh` logins,
your cloud profiles, your SSH keys. Text it reads (an issue, a web page, a file in the repository) can carry
instructions, and under `skip` nothing checks what follows from them. Claude Code says it "offers no protection
against prompt injection". Use it for a window whose repository and tasks you trust, never on a Mac holding
production credentials.

- **Only you set them**, by hand in `sessions.yml`: `bosun config sessions` refuses both keys, as it refuses
  `connectors`, `plugins` and `relaxed`, and the phone and `bosun settings` do not offer them. A launch reads them
  from `sessions.yml` alone, so a window cannot be started with more than its entry says.
- **You see it.** The window's pane border shows `permissions: skip (no permission checks)` or what it allows,
  `bosun context` lists such windows as they were launched, `bosun doctor` warns of each `skip` window, and the
  launch says it in its log.
- **A value bosun does not know stops the launch** (`permissions: off` reads as YAML's false, and is refused).
- **Claude Code asks once per Mac** before it runs with `--dangerously-skip-permissions`. A `skip` window does not
  start until you have said yes to that: run `claude --dangerously-skip-permissions` once, choose Yes, then `/exit`.
- **A change applies at the window's next start.** `bosun refresh --restart-idle <window>` restarts it when it is
  idle and has been for `BOSUN_RESTART_MIN_IDLE_SECONDS` (120 by default); a window that is busy, waits on you or
  has just finished is left as it is ("restart deferred"), so run it again then. Plain `bosun refresh` does not
  restart a window for this.

## The rules in full

| Tier | Examples | How it is enforced |
|---|---|---|
| Do without asking | read Slack/GitHub/Confluence, update the ledger, read and write the ontology (`bosun kg lookup`, `search`, `facts`, `context`, `add-entity`, `propose`, `supersede`, `confirm`, `reject`, `batch`; a fact in your words counts only with a quote that is whole words of one of your recent prompts of that session, at least 8 characters of them, and confirming, rejecting or `batch apply` from a session needs one too; a terminal and the console work as before), `bosun delegate --window` (and `--update`) to a repo window already running an agent; that session then acts within its task type's rules (see Delegated tasks); list what waits on you as your phone shows it (`bosun phone waiting`; answering for the phone, `bosun phone answer`, stays the relay's alone) and the windows waiting at a permission prompt (`bosun phone asks`); answer one of those on your own words in its chat, `bosun phone allow|deny <id> --quote '<your words>'` (a question: `bosun phone pick <id> --option '<label>' --quote '<your words>'`), which bosun refuses unless the quote is your prompt there, typed after its reply showed that prompt's id and command (a question and every option), and each of your replies answers one; wait for PRs to merge or turn ready with `bosun pr-wait`, never a shell loop of its own, which no allow rule matches and so always asks | auto mode, plus an explicit allow list |
| Propose, then wait | the orchestrator's own Slack posts and reactions, `gh pr merge/review/comment/edit/close/ready/update-branch/create`, `gh issue comment/create/edit/close`, `gh release create/upload/delete`, `gh workflow run`, `gh run rerun`, `gh repo delete/edit`, `gh secret` and `gh variable` `set/delete`, `gh api`, `git push`, `git send-pack`, a CI server's build tools (restart, create, promote, stop), Confluence/Jira comments, and any other MCP tool whose name has a write verb (send, create, update, delete, transition, execute, forward, share, trash, push, ...) | the policy, `ask` rules in `orchestrator/settings.json`, and `bosun guard`, a PreToolUse hook that asks before every MCP write tool, including ones the rules do not list (verified: Claude Code prompts even in auto mode), and before those commands in a form the rules' prefixes do not see (`git -C <dir> push`, `/usr/bin/git push`, inside `$(...)`, `bash -c` or `eval`). A name's words split on `_`, `-` and case changes (`editJiraIssue` is edit, jira, issue; `s3Upload` is s3, upload); words that are also nouns or adjectives in reads' names (request, comment, label, order, pin, mark, resolve, patch, put, clear, drop) do not count, so reads like `get_pull_request` and `get_patch` pass. bosun adds the guard when it launches the orchestrator (and to `bosun chores --dry-run`), from the bosun that launched it, so no settings file has to carry it |
| Propose, then wait | Chrome changing a page: clicking, typing, pressing keys, filling forms, running scripts | `ask` rules in `orchestrator/settings.json` for its whole tools that change pages (`javascript_tool`, `form_input`), and `bosun guard` for `computer`, which asks for every action but a screenshot, scrolling, zooming, waiting or hovering (a new action Chrome adds asks too). Reading a page, finding on it and going to a URL pass; uploads, shortcuts and new tabs ask by their verbs |
| Propose, then wait | starting an agent's session: in a new window (`bosun delegate ... --new`) or in a window that has none (`--start`) | the policy and chores procedure only, so you approve once in the plan without a second permission prompt |
| Propose, then wait | accepting work someone else asked for (a task spawned from their message); changing an external ticket (transition, assign, edit) | a task is accepted only with `user:` evidence and `delegate` refuses it before; ticket changes are proposals from `ledger tickets --mismatch`, and the tracker's write tools ask (guard) |
| Propose, then wait | applying a learning proposal (`bosun learn apply`, or `done`/`reject` for one) | the policy and the chores procedure; `ledger resolve` refuses `learn:` items, so they close only through `bosun learn`, which applies the change and closes the item together (for a change made by hand it only records your yes, and `done` closes it once made), and from the orchestrator applies it only with your words quoted (`--quote`, checked as for `ledger approve`) or your yes on the phone |
| Propose, then wait (unless you asked for it) | handing an item over again while its last hand-over waits for a report (`delegate ... --again`), or moving it to another window (`delegate --update <id> --window W`) | `delegate` refuses the first without `--again`; the policy covers both |
| Propose, then wait (unless you asked for it) | a change to bosun's own config: a rule in your `policy.md` or a task file, a window in `sessions.yml`, a setting in `bosun.env` | `bosun config` (see [Changing bosun's config on your yes](commands.md#changing-bosuns-config-on-your-yes)): from the orchestrator only with your words quoted from your last message (`--quote`, checked as for `ledger approve`), never a setting that widens what the agents may do (approvals, standing classes, flags, connectors, plugins, programs, folders), never the schedule (`bosun settings set`), and never a file outside the config folder; each change backed up and recorded in `config-history.jsonl` |
| Never | edit files (bosun's own config only through `bosun config`), `gh pr merge --admin`, force pushes, `bosun uninstall` | `deny` rules (prefix matches, so best effort) plus `bosun guard`, which denies `git push` with `-f`, `--force*` or a `+refspec` and `gh pr merge --admin` anywhere in a command (verified), as it reads it (below) |
| Never | a free-text `bosun send` that names no work item; `send --new` or `send --start <msg>` instead of `delegate` | `bosun guard` denies `send` without `--id <ledger id>` or `--no-item`; updates to delegated work go through `delegate --update` |
| Never | `bosun phone answer` (answering a window's prompt, or approving or rejecting a proposal, for the phone), `bosun phone compose` (filing a task you composed on the phone, which accepts it as yours), or bosun phone's code run directly (`libexec/bosun-phone`, `lib/phone_live.py`, `lib/phone_proposals.py`, `lib/phone_compose.py`) | `bosun guard` denies it: only the phone relay answers for the phone, and an Approve there is your approval. On Claude Code a window's prompt is answered through its own PermissionRequest hook (`bosun hook decide`), so the phone's Approve allows that one Bash call, as Yes at the Mac would, and saves no rule |
| Never | `bosun phone relay on` or `off` | `bosun guard` denies it: you turn the relay on or off at the Mac |
| Never | a command that sets `BOSUN_VIA_RELAY` (or names it outside a message's or task's quoted text) | `bosun guard` denies it: the mark makes a message yours, from the phone, so only the relay's job sets it |
| Never | writing `sessions.yml` or `bosun.env`; setting, even for one command, what widens a window or points bosun at other such files: an agent's flags (`BOSUN_*_FLAGS`), connectors, plugins, `BOSUN_RELAXED`, the programs bosun runs (`BOSUN_*_BIN`), `BOSUN_ORCHESTRATOR_SETTINGS`, `BOSUN_SESSIONS_FILE`, `BOSUN_CONFIG_DIR` | `bosun guard` denies it: those files and settings say what each window may reach and run without asking, so only you change them, by hand (`bosun config` changes what widens nothing on your yes). It denies an assignment where one is made: before a command's name (`X=... bosun launch`, `env X=...`, `sudo X=...`), what `export`, `declare` or `typeset` are given, `tmux -e` and `set-environment`, `launchctl setenv`, a script a shell reads from its input; and a write as far as it reads one: a redirection into either file from any command (`echo ... >> bosun.env`, `cat > sessions.yml`), a command that writes what it names (`tee`, `mv`, `rm`, `cp`'s destination, `sed`, `perl`, `ruby` or `yq` with `-i`, `dd`'s `of=`), or one that writes into the config folder (`cp`, `rsync`, `ln` or `mv` to it, `tar -x -C` or `unzip -d` it). Reading them passes, with any command, and so does a mention in any command's arguments (`bosun ledger note ... 'BOSUN_CONFIG_DIR=/tmp/c'`, `git commit -m`, a `sed` pattern); inline code that names them (`python3 -c`, `ruby -e`, `python3 - <<'EOF'`) asks, since it may only read them |
| Never | a message from the phone that starts with `/`, `!` or `#` (after white space), or is longer than 2,000 characters | `bosun send` refuses it under the relay's mark, so a phone message never runs a command, the shell or memory |
| Never | a command substitution the shell would run (`$(...)` or backticks, outside single quotes or in an unquoted heredoc) in `bosun delegate`, `bosun send` or `bosun ledger reach-out`, `ask`, `reply`, `replied`, `decide`, `decided`, `propose`, `approve`, `spawn`, `link`, `unlink`, `fold` or `ticket-sync`, and in `bosun kg add-entity`, `propose`, `supersede`, `confirm`, `reject` or `batch` (whose `--quote`, `--name`, `--alias`, `--summary` and `--value` are your text or someone else's) | `bosun guard` denies it: their text often comes from Slack, PRs or a tracker, so it must never run commands |

These rules are the orchestrator's. Repo windows are not under its guard: they act by their task type's rules,
which you approve in advance ([the task table](orchestrator.md#delegated-tasks-and-folder-trust)). Those let a
`new-work` or `fix-my-pr` window mark its own draft pull request ready for review once CI is green on its last push
(in a repository without checks: its tests pass there) and every test the task asked for passed; the guard keeps `gh pr ready` a proposal for the orchestrator's own
calls.

## What the guard reads, and what stays best effort

`bosun guard` parses a Bash call before it runs: comments
(a `#` where a word starts, after what the shell has joined), a backslash before a newline joining the lines,
heredoc bodies as data (the whole delimiter word, quotes taken out; a here-string `<<<`, arithmetic `$((...))`,
`$[...]` or `((...))` and a parameter expansion `${...}` open none); arithmetic as a number, never a command
word, the substitutions inside it read as commands; the commands in `$(...)`, backticks (nested escaped ones too)
and `<(...)`, with their quotes, heredocs, nesting and `case` patterns; redirections (`2>/dev/null`, `2>&1`,
`>&2`, `&>log`, `>|out`), array literals (`a=(...)`, data until expanded) and brace expansions outside quotes
(`{a,b}`; quoted braces are text); each command by its name (`/usr/bin/git` is `git`), past keywords,
assignments, redirections and wrappers (`timeout`, `time` and `time -p`, `env`, `nice`, `nohup`, `xargs`, `sudo`,
`doas`, `setsid`, `flock`, `arch`, `script`, `caffeinate`, `coproc`, `uv run`, `poetry run`, `pipx run` and the
others in `WRAPPERS`, by name, so `/usr/bin/env` too); git's and gh's subcommand past their own options (`git -C
<dir> push`, `gh -R acme/x pr merge`); and what `bash`, `sh`, `zsh`, `dash`, `ksh`, `csh`, `tcsh` or `fish -c`,
`eval`, `env -S`, `script -c` and `flock -c` run, read again. It denies a force push (`-f`, `--force*`,
`--mirror`, a `+refspec`; with `git push` or `git send-pack`) and `gh pr merge --admin` (or `--admin=...`)
wherever the parse finds them. It asks when it cannot read a command for certain: quotes or a heredoc that never
close; `IFS` set anywhere in the call; a command named by a substitution, ANSI-C quoting (`$'git'`), a pattern
(`/usr/bin/g[i]t`), xargs' `{}` or a variable inside the name (`git${IFS}push`); a command named by a variable,
unless the call made that variable a data command (below); a shell that reads its commands from its standard
input (`... | sh`, `bash <<'EOF'`); git or gh whose subcommand is a variable (`git "$@"`), and a gated command
given a variable or a substitution (`git push $FLAGS`, `gh pr merge "$url"`) or ANSI-C quoting or a brace
expansion (`git push $'-f'`, `git push origin --{force,}`); an alias defined in the call (`git -c alias.p=push
p`, `git config alias.p push`, `gh alias set`, `alias`); a forcing push refspec set in git's config (`git config
remote.origin.push +...`, `git -c remote.origin.push=+...`); a write to GitHub through `curl`, `wget` or httpie
(a method other than GET, or a body); inline code given to `python -c` (`-Ic` too), `perl -e` (`-we` too), `ruby
-e`, `node -e` (`--eval=` too) or `osascript -e` that names `git push`, `gh` or a URL; and a gated command the
`ask` rules may not see as written (its name quoted or escaped, a full path, options, a redirection or a wrapper
before it, a backslash-newline, inside a substitution or `bash -c`).

Then a taint check, the backstop for what the parse may read wrong: the call's text, its backslash-newlines
joined and its comments left out (a `#` that starts a word outside quotes, to the end of the line, a comment
after code too), with quotes, backslashes and parameters (`$VAR`, `${...}`) taken out and cut at blanks, commas
and equals signs, is searched for a gated command (`git ... push`, `gh ... pr merge` and the others the gate
lists, past their own options), a push with a force flag after it, and `pr merge` with `--admin`. What it finds
that the parse did not explain asks. The parse explains a gated command it read as a command; everything in the
arguments of a data command, all of them together, and in the body of its heredoc (a data command: `bosun`,
`echo`, `printf`, `cat`, `grep`, `rg`, `jq`, or what the call makes one: a function whose whole body is data
commands, `L() { bosun ledger "$@"; }`, or a variable whose value starts with one, `L="bosun ledger"`, `B=bosun`;
a function that redefines a data command to do otherwise takes its name out); the arguments of a gh subcommand
that is neither gated nor `alias` (`gh pr list --search 'git push'`); and the value of a variable only data
commands use (`msg='git push done'; bosun ledger note x "$msg"`). An argument that starts with `#` is text, not
a comment. So a proposal's `--run 'gh pr merge ...'`, a brief that mentions `git push`, `echo ready to git push`
and `ls # then git push` pass, and `ssh host 'git push -f'` or `find . -exec git push -f \;` asks.

What passes without a prompt, and so rests on auto mode and the policy, form by form:

- a plain gated command the `ask` rule sees (`git push origin main`, `git push origin :main`, `gh repo delete
  acme/x`): the rule asks, and with approvals on the gate does;
- using an alias or a function that already exists: `git p` from your git config, `gh m` from `gh alias`, or an
  alias or a function the shell has from its startup files or an earlier call, a function that redefines a data
  command (`echo`, `cat`) to run git included (defining one in the call asks or takes the name out of the data
  commands);
- a script file run or sourced (`sh ./x.sh`, `. ~/x.sh`, `source ~/x.sh`), the call's own written file included
  (`echo 'git push -f' > ~/x.sh; . ~/x.sh`);
- a force set in git's config by an earlier call (`git config remote.origin.push +...`, then `git push origin`,
  which asks as a push but is not denied);
- a command put together from pieces the text never names as one: inline code that builds it
  (`python3 -c "import os; os.system('g'+'it push origin main')"`), or a force flag that only a variable or a
  file holds where no gated command takes it;
- a named coprocess's later use (`coproc NAME { ...; }` is read, but what it runs later through its file
  descriptors is not);
- a write to `sessions.yml` or `bosun.env` the text does not name: a path made by a variable or a pattern
  (`f=sessions.yml; ... > ~/.config/bosun/$f`, `... > ~/.config/b*/s*.yml`), a script file or a program that
  writes it (`python3 ~/tools/edit.py`), a command not on the guard's list of writers (`git -C ~/.config/bosun checkout`, a relative path after `cd` into
  the folder); and `HOME=/tmp/h bosun
  launch w`, which reads the config of another home (the Edit and Write tools are denied outright, and the policy
  covers the rest).
