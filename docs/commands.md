# Commands

Every `bosun` command, grouped by what you use it for, with a line or two on each. `bosun <command> --help` prints a
command's full usage. The longer commands have [details](#details) below the tables, and the menu bar app's
commands print JSON for it, as described there.

## Setting up

| Command | What it does |
|---|---|
| `bosun preflight [--quiet]` | Check what bosun needs on this Mac, for each agent in use (Claude Code, Codex, Antigravity), and say exactly what to do about anything missing. It changes nothing. `bosun init` and `bosun doctor` start with the same check. See [Setup](setup.md#requirements) |
| `bosun init [--recommended [--unattended] \| --answers <file>] [--force] [--dry-run]` / `--detect` / `--print-answers [--answers <file>]` | Set bosun up from what this Mac shows: the repos you use your agents in, the connectors `claude mcp list` shows, your usual hours, your logins. In a terminal it asks a few questions and shows the plan before it changes anything; otherwise it only prints the plan. See [Setup](setup.md#install) and [details](#bosun-init) |
| `bosun setup [--dry-run]` | Run (or just check) the morning's setup steps from `setup.sh`. Each step's outcome is recorded for `bosun context`; a dry run's check of an AWS profile or the Claude login clears a step you fixed by hand ([A setup step that failed](configuration.md#a-setup-step-that-failed)) |
| `bosun trust [--check\|--revoke] [--any] <dir>...` | Mark repo folders inside the repo mask as trusted by each agent in use, so an unattended start does not stop at its trust prompt (Antigravity has nothing to record: each launch passes its folder as trusted for that session) |
| `bosun app install [--build]` / `app update` / `app remove` / `app login on\|off` / `app status [--json]` | The menu bar app, `bosun.app` in `~/Applications`: install the publisher's notarized build, keep it current, remove it, turn Open at Login on or off, say what is installed. See [The menu bar app](menu-bar-app.md) and [details](#bosun-app) |
| `bosun settings get [--json]` / `settings set KEY=VALUE... [--replace-wake] [--json]` / `settings allow-wake [--off]` | Show or change the settings the menu bar app's Settings window shows: the days, start time, "awake until", starting at login and the update channel; also the Mac's name on the phone and the repository mask. Each change says its backup and the `settings set` that undoes it. `allow-wake`, once in Terminal, lets bosun move the Mac's wake with no password (`--off` takes that back). See [Changing settings](#changing-settings) |
| `bosun adopt <window> <id> [--harness <agent>] [--add [--model M] [--effort E]] [--replace] [--dry-run]` / `adopt --forget <window> [--dry-run]` | Hand a conversation you started yourself (Claude Code, Codex or `agy`) to a repo window: its next start resumes it with the adoption prompt instead of starting a new one. `--dry-run` is the read-only preflight; `--add` also writes the window's `sessions.yml` entry, after a backup. Starts nothing. See [Adopting a conversation of yours](#adopting-a-conversation-of-yours) |
| `bosun window set <window> [--model <model>\|-] [--effort <level>\|-] [--dry-run]` | Change a listed window's model or effort, in its `sessions.yml` entry, after a backup; `-` takes the key out, so the window gets the default again. Starts nothing: `bosun refresh <window>` applies it. See [Changing a window's model](#changing-a-windows-model) |
| `bosun config policy replace\|remove (<learn-id>\|--old <text>)` / `config policy add --text <text>` / `config sessions add\|set\|remove <window> [key=value...]` / `config env set BOSUN_<NAME>=<value>...` (each `[--quote <words>] [--dry-run]`) | Change bosun's own config on your yes, so the orchestrator can make it instead of asking you to paste it: a rule in your `policy.md` (or with `--file tasks/<name>.md` a task file), a window's entry in `sessions.yml`, a setting in `bosun.env`. Prints the diff, backs the file up (`<name>.pre-config-<stamp>`), checks it, writes it and records it in `config-history.jsonl`. From an agent's session it needs `--quote` with your words from your last message. See [Changing bosun's config on your yes](#changing-bosuns-config-on-your-yes) |
| `bosun phone report [--json]` | The report the phone relay sends the phone, as one JSON object: this Mac's status (running or stopped, the schedule, each window's activity and agent version, whether a newer bosun exists, whether the wake needs a password) and what each waiting window asks (a permission, a question or a dialog), with each orchestrator proposal that waits for your approval (kind `proposal`: at the Mac, or `answerable` for a task's acceptance, a learning change that messages no one, or `gh pr ready|merge` on your own PR, which you approve or reject on the phone behind Face ID; each card says what Approve does), and each open decision (`bosun ledger decide`) as a question with its options as buttons and room for your own words. Its status also says that this bosun takes the phone's compose (`compose`), the projects a compose may hint at, and the items you composed on the phone (open, or closed in the last day, with what they started and their thread). It also says what settled each proposal, decision and Claude Code window prompt that left the report in the last day (the answer, where and when; it keeps what it sent in `phone-sent.json`, and reads a window prompt's answer from its transcript). It only reads, also while bosun is stopped. Whether a newer bosun exists and whether the wake needs a password take a moment to learn, so a detached refresh finds them out (cached in `phone-slow.json`) and the first report leaves them out; the wake's password only with `BOSUN_WAKE=1`. It always prints JSON, so `--json` changes nothing. Design: [the phone relay](design/phone-relay.md) |
| `bosun phone waiting` | What waits on you from the ledger, as your phone shows it, one line each: each proposal that waits for your approval (Approve on the phone, or at the Mac), each pre-approval offer, each open decision and each approved step that waits for the Mac to be unlocked; then the ledger's proposals and decisions the phone leaves out on purpose, with why (approved, pre-approved, approved once, decided but not yet applied). `bosun context` prints it, so the orchestrator's list of what waits on you is the phone's. It only reads. Design: [one list of what waits on you](design/phone-relay.md#one-list-of-what-waits-on-me) |
| `bosun phone relay on [--bundle <path>] \| off \| status [--json]` | The phone relay as a launchd job. `on` checks the relay's bundle (its bundle id is the publisher's plus `.probe`, its signature whole; a warning, not a refusal, when it is not the publisher's Developer ID), places it at `~/.local/share/bosun-relay/BosunRelay.app` (without `--bundle`, the one placed already), writes `BOSUN_DEPLOYMENT` to `bosun.env` if it is unset, then loads the job and checks it is loaded; exit 1 refused. `off` unloads the job and removes its plist, keeping the bundle and the relay's state; quit and stop leave the relay running. `status` shows the job, the Login Items switch (`unknown` until the relay reports it) and the relay's own status, or `relay: null` with why; always exit 0. `bosun uninstall` removes the job, the bundle and the state |
| `bosun phone answer <ask id> (--choice <label> \| --text -) [--answer <record>] [--json]` | Types the phone's answer into the window that waits at that ask (the report's id), only while it still does: it reads the ask again just before the first key and checks the screen before every key. `--choice` is exactly one of the ask's own labels; `--text -` (stdin) is for a prompt that takes text, on Claude Code's permission No and then the text as a new prompt of its own. Text is noted as bosun's paste, never as the phone's. On a Claude Code window launched with `BOSUN_PHONE_BRIDGE` (on while the relay is), a question or a Bash command is answered through the window's own PermissionRequest hook instead, with no keys (`bosun hook decide`). Exit 0 answered, 1 another answer held the lock, 2 usage, 3 gone or changed (`partial` once a key was pressed; never retried), 4 refused (a dialog, a proposal the phone may not answer, a label not among the ask's, text where none is taken). A proposal's id takes `--choice Approve` or `Reject`, which bosun records in the ledger itself (a task accepted or declined; a call approved for the orchestrator to make once, or dropped; a learning change approved for the orchestrator to apply, or rejected as `bosun learn reject` does), with `--answer`, the phone's record, when given; A proposal's id with `--text -` (the phone's Other…) is your words about it, at most 1,500 characters: a phone note on the item, sent on to the orchestrator, never an approval. A decision's id takes `--choice` with one of its options, or `--text -` for your own words: the decision is recorded as decided, the orchestrator told, and nothing approved. For a proposal or a decision, 1 is the ledger refusing writes during an update and 3 changed or settled meanwhile. With `--json`, one object on every exit, with a fixed `reason` on 3 and 4 (`gone`, `changed`, `unverifiable`, `text-not-sent`, `error`, `kind-not-answered`, `label-unknown`, `text-refused`), never screen text; its `confirmed` means the window stopped waiting within 5 s, or for a text answer that the prompt was sent |
| `bosun phone at-mac (<window> \| --pane <pane id>)` | Answers at the Mac an `agy` command that bosun holds for the phone: the hold ends at once and `agy`'s own dialog asks in the window, with all its choices; it approves nothing, and the phone's card goes. While a hold lasts, the window's top border says so and names the way to answer here; prefix `A` in the window runs it with `--pane` (bosun binds the key on its tmux server when it is free). Exit 0 released, 2 usage, 3 nothing held there. Design: [agy's prompts on the phone](design/prompt-answers.md#agys-prompts-on-the-phone) |
| `bosun phone asks` | Each window waiting at a permission prompt or a question that the orchestrator may answer on your words (a command bosun holds for your phone, `agy`'s own dialog, a Claude Code permission; a Claude Code or Codex question the phone answers): the window, since when, its id, what it asks, whole, and what allow and deny do, or a question's every option; and how many other asks (dialogs) only the phone or the Mac answers. `bosun context` prints it. It only reads. Design: [answered in the orchestrator's chat](design/prompt-answers.md#answered-in-the-orchestrators-chat) |
| `bosun phone (allow \| deny) <ask id> --quote '<your words>'` | The orchestrator's: answers that permission prompt as the phone's Yes or No would, only on your words. Run from the orchestrator's own session (a terminal, launchd, another window or a detached process is refused), the quote your own prompt there (never bosun's paste, an events line or a phone message), typed after a reply that showed the prompt's id and what it asks; each prompt of yours answers one ask (`phone-words.json` keeps the ones used). The guard lets it through and keeps `bosun phone answer` to the relay. Exit 0 answered, 1 another answer held the lock, 2 usage, 3 the ask is gone or changed, 4 refused. Design: [answered in the orchestrator's chat](design/prompt-answers.md#answered-in-the-orchestrators-chat) |
| `bosun phone pick <ask id> --option '<label>' --quote '<your words>'` | The orchestrator's: answers that question as the phone's option would, only on your words, as `allow` does: `--option` exactly one of the question's options as `asks` lists them, after a reply that showed the question and every option. Text, "Other" and "None of the above" stay the phone's or the Mac's. Exits as `allow`'s; 4 also for an option that is not the question's. Design: [answered in the orchestrator's chat](design/prompt-answers.md#answered-in-the-orchestrators-chat) |
| `bosun phone compose --command <record> [--late] [--json] [--photos <folder>]` | The relay's: new work you composed on the phone (its arguments as a JSON object on stdin: `text`, and optionally a `hint` of `task`, `question`, `reach-out` or `note`, a `project` and a `window`; or `item`, a reply on an item you composed; and `photos`, how many JPEGs the relay put in the `--photos` folder, 1 to 4, which are kept with the item in `phone-attachments/<item>/` until 14 days after it ends). It files a `task:` item with your words as its ask and accepts it in the same write (Send behind Face ID is your yes; the evidence is the fixed `user: Sent from the phone (Face ID)`, never your words), or with `--late` (the relay's, for a compose that reached the Mac an hour or more after you sent it) leaves it proposed, with a card to approve on the phone. A reply is a `phone-note` on the item, never an approval. A retry of the same command record files nothing again. Then the orchestrator is told (a `phone-answer` event, or a phone message with events off). Always one JSON object: `exit`, `item`, `state` (`accepted`, `proposed` or `noted`), `repeat`, `error`. Exit 0 filed or noted, 1 the ledger takes no writes now, 2 usage, 3 the reply's item is gone or was not composed on the phone, 4 the words refused, 5 the photos could not be kept. The orchestrator's guard refuses it. Design: [the phone relay](design/phone-relay.md#compose-on-the-phone-task2026-12-07kyg4gd) |
| `bosun phone diagnostics --command <record> [--json]` | The relay's: the phone's diagnostics, sent from Send diagnostics at the bottom of its Status page (its arguments as a JSON object on stdin, whose `bundle` is the phone's state as a JSON object, at most 64,000 bytes: iCloud's account, the outbox and what is in flight, the Retry outbox caption, the last failed save and its CloudKit code, the Macs, the versions, the log's last lines). It keeps them, their strings redacted, in `phone-diagnostics/<record>.json` in the state folder (the newest 20 stay) and tells the orchestrator: a `phone-diagnostics` event, or with events off a phone message to its window. What the phone saw, never your words: it approves nothing. A retry of the same command record tells no one again. Always one JSON object: `exit`, `file`, `repeat`, `error`. Exit 0 kept, 2 usage, 4 refused (not a JSON object, or too big), 5 kept but the orchestrator could not be told (the phone then offers Share and Copy). The orchestrator's guard refuses it. Design: [the phone relay](design/phone-relay.md#diagnostics-from-the-phone-task2026-12-16jwtfnb) |
| `bosun doctor` | Check everything bosun depends on, from the tools and the login to the ledger and the ontology against their journals, and what each window may reach. See [details](#bosun-doctor) |
| `bosun wake-test [N] [--full]` / `--report` / `--cleanup` | Test a real sleep and wake on this Mac: schedule a wake N minutes ahead (3 by default), put the Mac to sleep, and say afterwards what happened |

## Every day

| Command | What it does |
|---|---|
| `bosun start [--restart] [--unless-active] [--unless-quit]` / `bosun stop [--keep-awake]` | Start the tmux session, or refresh it if it exists; or stop it. A start also reopens the windows opened with `send --new` that were open when the tmux server went without a stop (a crash, a restart of the Mac); never a window you closed, nor one open at a `stop` or `quit` ([When the windows went without a stop](day.md#when-the-windows-went-without-a-stop)). The tmux server is started by launchd's job `<label>.tmux`, so it never ends with the terminal app you started bosun from. `stop` also releases the keep-awake, unless `--keep-awake`. One start or refresh at a time: a second waits for the first, up to 3 minutes. A start also ends a `bosun quit`, so the watchdog, learning and the morning job run again; `--unless-quit` (what the morning run passes) instead logs that bosun was quit and starts nothing, checked under the same lock, so a quit made while the morning was setting up is not undone. `--restart` refuses inside bosun's own windows, which it would stop; `stop` works there, stopping its own window last |
| `bosun awake [longer <minutes> \| sleep] [--json]` | The Mac's keep-awake for today: until when it holds; `longer <minutes>` (1 to 720) moves its end that much later, or holds one from now when none runs; `sleep` ends it, so the Mac may sleep as it would without bosun. Your hours and tomorrow's start stay as they are, and a Start later today never cuts a longer keep-awake short. The menu bar app's Keep awake longer and Let the Mac sleep now run it |
| `bosun quit --plan [--json]` / `quit (--let-finish[=<minutes>] \| --stop-now) [--pause-morning] [--sleep] [--json]` | Stop bosun until `bosun start`, with your say over busy windows, the morning start and the keep-awake. It never touches the ledger, the ontology or the config. See [How a day runs](day.md#stopping-and-starting-again) and [details](#bosun-quit) |
| `bosun morning [--now [--background]] [--dry-run] [--skip-setup] [--awake-minutes N]` / `morning --at-login` | The morning run: keep the Mac awake, run the setup steps, update the agents that need it, then start or refresh the windows. Its launchd job runs it on your days; `--now` runs it at any hour. See [details](#bosun-morning) |
| `bosun attach [<window>]` | Attach to bosun's tmux session, on its own tmux server (`tmux -L <socket> attach -t <session>`). With a window's exact name it selects that window first (a name the session has no window of is refused, with the names it has): where you answer what a window asks (a first-run screen, a question of your shell's startup files, a prompt). Detach with the tmux prefix and `d`; the windows run on. Refused inside tmux. The menu bar app's "Open <window>" runs it in Terminal |
| `bosun status [--json]`, `status --clear [--json]` | How bosun is: the schedule, recent sleep and wake, the windows and their login, the watchdog's checks, proposals waiting for you, open outreach, today's log. `--json` is the one object the menu bar app polls; `--clear` clears the warnings listed now. See [details](#bosun-status) |
| `bosun sessions [--json]` | Every window, configured or open, with its kind, folder, agent and status, session id and transcript path (`.agent` in `--json`, whose `.waitingFor` says what a waiting agent waits at: `dialog open` for a dialog of Claude Code's own; `.conversation` is the one its next launch takes up). An agent that has run 30 seconds without a session, on its folder trust, sign-in or first-run screen, is listed `waiting` at `start screen`, with no session id; one bosun's launch did not start (typed in the window's shell), at once at `started outside bosun`. A window whose agent is gone says when it exited and with which status (`agent exited 10:21 (status 0)`; `.exit` in `--json`), or that bosun stopped it: [Steady state](day.md#steady-state-the-session-already-exists) |
| `bosun console [--port N] [--open] [--new-token] [--url] [--job]` | The local web console over the ledger, the sessions, bosun's health and the ontology; read-only but for the ontology's review decisions. `--url` prints the running console's address, token included ("the console is not running", exit 1, when none runs); run by hand while one serves, it prints that address instead of failing on the port. With `BOSUN_CONSOLE_ALWAYS=1` a launchd job runs it from `bosun start` until `bosun quit` (`--job` is how that job runs it, always serving: not for typing). See [Console](console.md#console) |
| `bosun refresh [--dry-run] [--drain-only] [--restart-idle] [--unless-active] [window...]` | Per window, those in `sessions.yml` and those `send --new` or `delegate --new` opened: restart idle windows on an outdated agent or with a changed model or effort, prompt idle ones with work in flight, start exited ones again. See [Steady state](day.md#steady-state-the-session-already-exists) and [details](#bosun-refresh-and-bosun-launch) |
| `bosun send --list` / `send [--id <ledger id>\|--no-item] <window> <msg>` / `send --new [--model M] [--effort E] <window> <dir> <msg>` / `send --start <window> [msg]` | List the windows with their agent, status and version; hand a message to a running window; open a new window; or start the agent in a window that has none. See [details](#bosun-send) |
| `bosun alert [--dry-run] <message>` | Notify you: a macOS notification and, with `BOSUN_ALERT_SLACK_USER` set, a Slack DM to yourself, sent by a headless Claude that can use only Slack's send-message tool, loads none of your plugins but the Slack plugin and never waits for an approval |

## Work and records

| Command | What it does |
|---|---|
| `bosun delegate <type>[,<type>] --id <ledger id> [--id ...] --ask "<one line>" [--link <url>] [--requester <who>] [--details ...] [--model M] [--effort E] (--print\|--window W\|--new W DIR\|--start W) [--again] [--attach PATH ...]` / `--update <ledger id> --details ... [--window W\|--print] [--attach PATH ...]` / `--list [--markdown]` | Hand a task to a repo window, with the rules for its task type from `orchestrator/tasks/`, and record the window on each item. Refused while the item's last hand-over waits for a report, unless `--again`. With `BOSUN_KNOWLEDGE_ENABLED=1` the task also carries what the ontology says about its repo and area. `--update` sends an addendum to that window, framed with the item's id and kept in its history (an item never handed over itself, a pull request, goes to the open task whose work produced it, `produces`, which is then the item updated, and it says so; a move never follows that link); with `--window` it moves the item: the new window gets the whole task, the old one is told to stop. `--update <out-id>` hands an outreach reply to the window holding its parent, and marks it applied. `--attach` hands a file over with the task or update (a screenshot, a log): it is copied into the window's worktrees folder, in `.bosun-attachments/<item>/`, which the window reads without a permission prompt, and the task names the copy; it needs a window, not `--print`, and refuses an `agy` window, a folder outside a git repository, a file over 25 MB, one in bosun's own folders, or one on a hidden path (`~/.ssh`, a `.env`; `~/.claude/uploads/` is fine). A hand-over not delivered takes its copies back. See [Orchestrator](orchestrator.md) |
| `bosun chores [morning\|check-in] [--dry-run [--fresh\|--continue]]` | Tell the orchestrator to run its chores now, or rehearse them headless with no side effects |
| `bosun checkin [--loop] [--dry-run]` | Send `/bosun:chores check-in` if the orchestrator is idle and you are not typing (the `checkin` window loops this) |
| `bosun ledger <command>` | The work ledger: list, show, record and move items, reports, outreach, decisions, tasks and links, tickets, workstreams, projects, approvals, checks. See [The ledger](ledger.md) and [the subcommands](#bosun-ledger) |
| `bosun kg <command>` | The ontology, what bosun knows about your organization: propose and confirm facts, the daily review, lookups and context packs, import, forget. See [Ontology](knowledge.md#ontology) and [the subcommands](#bosun-kg) |
| `bosun context` | The orchestrator's working context: the version of bosun installed and since when, how the last `bosun update` ended or that it still runs, and how many commits of the branch are not installed ([Updating](updating.md#whether-an-update-went-through)), what today's morning run and setup failed at and has not done since, with each fix and whether it needs the Mac ([A setup step that failed](configuration.md#a-setup-step-that-failed)), config, windows (each as `<agent>:<status>`), the `owner/repo` to folder map, open items, the items nobody moved on (**Stuck**: a delegated one whose report nobody acted on, or with no report for `BOSUN_WATCHDOG_DELEGATED_HOURS` awake hours, as [`ledger-stuck`](watchdog.md#the-checks) finds, and an accepted task that an idle window holds with no report for 24 hours; and a window whose last turn ended on an API error with work unfinished), the approved steps that wait for the Mac to be unlocked, the windows launched with widened permissions (`permissions: skip` or `allow:`, [Permissions](permissions.md#one-window-with-fewer-checks)), and the end of the screen of each idle repo window that holds no working item (its last reply may wait on you) |
| `bosun my-prs [--since 48h\|7d\|2w\|YYYY-MM-DD] [--by updated\|created] [--include-drafts]` | Your open pull requests within the repo mask and time window, as JSON lines |
| `bosun pr-threads <pr-url> [--awaiting-author] [--json]` | A pull request's review threads (read-only): each unresolved thread with its replies and last commenter, whether it waits for the author (unresolved, the last comment not by the author; bots are shown, marked, and never count, except the reviewer bots in `BOSUN_REVIEWER_BOTS`), the threads per review round, and each reviewer bot's latest verdict. `--awaiting-author` lists only those, and exits 3 while any are listed: the check before saying a review is addressed |
| `bosun review-watch [--dry-run] [--quiet] [--id <mypr id> ...]` | New reviews (changes requested or comments, by people other than the author or by reviewer bots, never other bots) on your pull requests in `addressing`, `awaiting-review` or `approved` since their last hand-over (or report): recorded once on the item as `review-arrived` (no state change) and, with events on, queued as `review` events. It prints each one still to act on, with its next step (a `delegate --update` names the task that produced a pull request never handed over itself, and its window). The chores run it; with events on, the check-in loop every `BOSUN_REVIEW_WATCH_MINUTES`. See [Events](events.md#events-from-repo-sessions) |
| `bosun queue-watch [--dry-run] [--quiet] [--id <mypr id> ...]` | Your pull requests whose approved merge was run but that left the merge queue: still open, not in the queue now, no merge-queue run going, and GitHub says it conflicts with its base, or (auto-merge off) the latest queue run since the merge failed: for infrastructure when every failed run's jobs that did not pass never got a runner (read with `gh api`, the run's jobs), which needs no fix and, with the standing class `ci-infra-retry`, no new yes for the re-queue; and when the pull request's head is still the commit its window last reported `--ci green` on (a run on that commit and branch was created before the report), it says so and records it (`green_head`), so the re-queue needs nothing of the window either. Only runs created after the pull request's latest enqueue count, so a run of an earlier entry that failed before a re-queue is never taken for the current one, even on the same queue branch. Read with `gh pr view`, `gh api` (the pull request's merge-queue events, a failed run's jobs, its head's runs) and `gh run list` only. Each drop is recorded once per merge run on the item (`queue-dropped`, no state change) and, with events on, queued as a `merge-queue` event, with the next step: the window takes the base branch or fixes the failure, then a fresh merge proposal (none while auto-merge is still on); its `delegate --update` names the task that produced a pull request never handed over itself, and its window. The check-in loop runs it with `--quiet` after `review-watch` |
| `bosun pr-wait <PR URL>... [--until merged\|ready] [--every <s>] [--for <s>] [--since <time>]` | Wait for pull requests to merge (default) or turn ready (mergeable, every check passed; a pull request with no checks listed yet waits for them, and one with none 5 minutes into the wait counts as getting none), read-only with `gh pr view`, `gh api` and `gh run list`. A line whenever a PR changes, then one last line: `done` (exit 0), `action: <url>: ...` at the first PR that needs something done, saying what: closed unmerged, a conflict with its base, a failed merge-queue run with auto-merge off, a failed check (exit 3; of each workflow's newest run on the head only, so the jobs a newer run of the workflow cancelled do not end it; a check whose jobs no runner picked up is named as an infrastructure failure with the `gh run rerun <id> --failed --repo <owner/repo>` call that covers it, after its run ends, or counts as passed when its second try in the same run, `<name>, again`, passed; and a merge-queue run that failed so says to propose the merge again), or `time limit` (exit 4, after `--for`, 7200 s at most). The merge-queue verdict is `queue-watch`'s, over the current queue entry only: a pull request in the queue is waited on, and only the runs after its latest enqueue count, so a run that failed before a re-queue does not end it. When GitHub names no enqueue, without `--since`, a merge group that started before the wait counts only if the wait saw it still running; with it, every group from then on. The orchestrator runs it in the background instead of its own loops; its settings allow it |
| `bosun events [--once\|--dry-run\|--status\|--list [--all]\|--covered\|--prompt]` | Push events from repo windows (reports, what you typed there, outreach drafts, follow-up tasks, windows waiting at a prompt, windows that stopped on an API error with work unfinished, the Mac unlocked while an approved step waits for it) to the idle orchestrator as one summary. The check-in loop runs it with `BOSUN_EVENTS_ENABLED=1`; `--prompt` is the orchestrator's prompt hook, which attaches what is pending to the next prompt it takes. See [Events](events.md) |
| `bosun slack-watch [--once\|--scheduled] [--dry-run]` / `--status` | Look for new Slack mentions, DMs and replies in your threads with a headless Claude that can only read Slack, and queue each new one as an event. The check-in loop runs it with `BOSUN_SLACK_WATCH_ENABLED=1`. See [Slack watcher](events.md#slack-watcher) |
| `bosun learn [--since 24h\|3d\|<ISO time>] [--until <ISO time>] [--dry-run\|--collect-only] [--out <dir>]` / `--scheduled` / `--status` (also `status`, `list`) / `apply <learn-id> [--quote <words>]` / `approve-once <learn-id> --quote <words> --once <condition>` / `done\|reject <learn-id> [--note <text>]` | Look back over the sessions, ledger and logs since the last run, and propose memory notes, rules and setup changes, each a `learn:` item waiting for your approval (`approve-once` records a yes on a condition, listed apart under FYI as approved once that condition holds; `bosun ledger approve <id> --met` says it does). `--scheduled` is what its launchd job runs: once a day after `BOSUN_LEARN_AT`, and not while bosun is quit. See [Learning](learning.md#learning) |
| `bosun impact collect [--since YYYY-MM-DD] [--dry-run]` | Collect the console's Impact snapshot: your merged pull requests and reviews (GitHub, read-only) and, per window and day, agent time, your prompts and tokens. Daily from the morning run with `BOSUN_IMPACT_COLLECT=1`. See [Impact](console.md#impact) |

## Health

| Command | What it does |
|---|---|
| `bosun watchdog [--once\|--dry-run\|--status\|--list\|--facts] [--only <check>,...]` | Look for problems that need you and alert you once per problem: a missing or failed morning run, a missing session or check-in loop, an agent stopped at a screen or waiting at a prompt, errors in the logs, stuck ledger items, an expired login, a window whose every reply is "Credit balance too low", and more. Its launchd job runs it every 5 minutes. `--list` prints the checks, `--status` each one's current result; `--facts` prints what it reads of tmux, ps and launchd, as JSON (what the console reads). See [Watchdog](watchdog.md#watchdog) |
| `bosun worktrees [--json]` / `worktrees offer [--dry-run]` / `worktrees apply` | The windows' worktrees (in `<repo>.worktrees` beside each window's repository), and which are done and may go, each with why, or why it stays. `offer` is what the morning run runs: one decision for you to remove those that may go; `apply` is what the check-in loop runs: your answer carried out, each worktree checked again. Nothing is removed before you answer, unless `BOSUN_WORKTREE_PRUNE_AUTO=1`, with which `offer` removes them itself and logs each one ([Worktrees that are done](day.md#worktrees-that-are-done)) |
| `bosun orphans [--apply]` | List the helpers that earlier window starts left behind: what a pane's launch shell (`<shell> -lic <checkout>/bin/bosun launch ...` or `... checkin --loop ...`) forked off while reading your startup files (a prompt theme's git-status daemon, say), adopted by launchd, with no children and not tmux itself. `--apply` stops them (SIGTERM, after checking the pid again). `launch`, `checkin --loop`, `refresh` and `stop` stop such helpers themselves |
| `bosun resolve <dir> <name>` / `<dir> --list` / `--live <uuid>` | Show the Claude Code conversation bosun recorded under a name in a folder, from its own record `claude-sessions.json`, never a title (exit 3: no such conversation, or none live). Codex windows are not covered: bosun's table for those is `codex-sessions.json` |

## Updating and removing

| Command | What it does |
|---|---|
| `bosun update [--dry-run] [--yes] [--json]` / `update --back [...]` / `update --branch <name> [...]` / `update --check [--json]` / `update --skip <version>` / `update note --window <w> --stock\|--status [-]` / `update advance` | Update bosun to the newest release (or, on the `main` channel, the head of its branch) while the agents keep working, without losing a write: it shows its plan and asks, backs up and migrates your data, switches versions, and brings the windows along. It ends with a short summary, saved as `summary.md` in the backup's folder. `--back` goes back to the version the last update came from, keeping what was written since wherever the older version can read it; `--branch` follows a branch of the origin from now on and updates to its head. `--check` says whether there is an update and changes nothing; `--skip` stops a release (or a head of `main`) being offered; `--json` prints one object with the plan, the update's record and the summary (`null` unless an update ended in that run). See [Updating](updating.md) and [details](#bosun-update) |
| `bosun uninstall [--dry-run] [--yes] [--delete-ledger] [--delete-knowledge] [--purge]` | Take bosun off this Mac, the menu bar app and its Open at Login job too. It says what goes and what stays, asks whether you are sure and whether to keep your ledger and ontology, and changes nothing until you have answered. See [Uninstall](updating.md#uninstall) |

## Run by bosun and its agents

You rarely type these: bosun's windows, hooks and jobs run them.

| Command | What it does |
|---|---|
| `bosun launch [--model M] [--effort E] [--harness H] [--no-prompt] <name> [prompt \| --prompt-file <file>]` / `launch --fingerprint <name>` | Start or resume a named session in the current folder, with the window's model and effort, and record what the agent was launched with. See [details](#bosun-refresh-and-bosun-launch) |
| `bosun guard [--approvals\|--permission-request\|--post-tool-use\|--stop]` | The orchestrator's PreToolUse hook (see [Permissions](permissions.md)); with `BOSUN_APPROVALS_ENABLED=1` also its approval hooks, `--stop` among them, which sends a turn back once when its reply lists an outward call for your approval that is not a pending proposal (see [Approvals](permissions.md#approvals-approve-once-in-chat)) |
| `bosun start --server <socket>` | What launchd's job `<label>.tmux` runs: starts a tmux server on `<socket>`, which waits for a start to make its session, and exits. See [The tmux server](design/tmux-server.md) |
| `bosun hook user-prompt\|compact-context\|signal\|session\|turn-end\|agent\|decide\|window-closed\|agent-exit` | `agent-exit --window <window> --status <status>` is what a window's own launch command runs when its agent has ended: it records when and with which status, and says in the window how to start it again. `window-closed --socket <path> --session <session> --window <window>` is tmux's hook for a window that closed: while its session goes on, its launch record is marked closed, so `bosun start` does not reopen it. What the agents call: Claude Code's hooks (`decide --window <window>`, the PermissionRequest hook of Claude windows started with `BOSUN_PHONE_BRIDGE`, which waits while a question's or Bash command's dialog shows and prints the phone's answer as Claude Code's decision, or nothing: [Answering a window's prompts](design/prompt-answers.md); `session --window <window> --conversation <name>`, in every Claude window bosun starts, moves bosun's record of the window's conversation to the one that follows a `/clear`: [How sessions are resumed](day.md#how-sessions-are-resumed)); `user-prompt [--harness <agent>] --window <window>` records what you typed in a window (Claude Code's when no agent is named); `turn-end --harness <agent>`, what an agent that reports its turns (Codex) runs when one ends (Codex windows started before keep `codex-turn-end`, which works as before); and `agent --harness <agent> --event <event>`, an agent's own hooks (the plugin bosun installs into Antigravity runs it). The hook's JSON comes in on stdin and the answer goes out on stdout, in the foreground whether or not events are on; it always exits 0, since the agent takes any other exit as a refusal of its tool, and an error is a line in the hook log. Among them is what records what you type in a window (see [Events](events.md#events-from-repo-sessions)) |

## Details

### `bosun init`

- `--recommended` carries out the recommended plan without questions; `--answers <file>` uses your answers from a
  file (`--print-answers` writes one to start from); `--detect` prints what it found as JSON.
- `--unattended` (with `--recommended`; `get.sh --unattended` sets `BOSUN_INIT_UNATTENDED=1`, the same) sets up no
  repo windows, connectors or menu bar app on a first run, since nobody chose them.
- The menu bar app is offered (and its `bosun app install` and `login on` run after `install.sh`) only while
  `app/publisher.json` has a valid `team_id`, so that a signed build exists to install; otherwise `bosun.env` says
  `BOSUN_MENU_APP="0"` and the plan says why. A refused install (no network, say) puts `BOSUN_MENU_APP` back to `0`
  and `BOSUN_CONSOLE_ALWAYS` back to what it was, says how to add the app later, and init still succeeds. Answering
  No where the app is installed leaves it there, and says that `bosun app remove` takes it away.
- **Exit status:** 0 done (or only printed); 1 blocked, or `install.sh` stopped at a step (its `ERROR` line said
  again); 2 bad usage or answers; 3 set up, but `bosun doctor` found problems, said again last. `install.sh` exits 3
  for that too, and 1 when a step stopped it.

How it decides: [design/init.md](design/init.md).

### `bosun morning`

The scheduled entry point: it keeps the Mac awake, runs the setup steps, updates the agents that bosun starts with
their own auto-update off (`agy update`, once, before the windows start or refresh; a failure is a problem in the
notification and stops nothing), then starts or refreshes the windows. `--skip-setup` skips the setup steps only.
A setup step that waits for you (`ensure_aws_sso`'s browser login, a `run_sign_in` step) does not hold the windows
back: the run logs what waits and until when, starts them, notifies you of what still waits, and ends once setup
does, its failure still a problem of the run's.
With `BOSUN_WORKTREE_PRUNE=1` (the default) it then offers, in the background, to remove the worktrees that are done
(`bosun worktrees offer`; with `BOSUN_WORKTREE_PRUNE_AUTO=1` it removes them without asking and logs each one), and
never counts that as a problem of the run.

- **After a `bosun quit`** that paused the morning start, it logs that and exits 0 before doing anything, until
  `bosun start`. Its line, `morning run skipped: ...`, ends the run for the watchdog, as a quit during the run does.
  After a quit that did not pause the morning start, it starts as usual and ends the quit.
- **`--now`** is the same run at any hour or day, as you start it: it ends a `bosun quit`, paused or not, instead of
  stopping for one. It holds the keep-awake until `BOSUN_AWAKE_UNTIL` only while now is inside your hours
  (`BOSUN_DAYS`, from `BOSUN_START_TIME` to `BOSUN_AWAKE_UNTIL`), and none outside them, saying so in one line;
  `--awake-minutes` still wins. Its log header says `trigger=now`, and `--now --dry-run` changes nothing and says
  what it would do, the keep-awake included.
- **`--now --background`** (what the menu bar app's Start runs; with `--now` alone) has launchd run it: it
  kickstarts bosun's own job `<BOSUN_LAUNCHD_LABEL>.now` (`templates/launchd-now.plist`, which runs `bosun morning
  --now` and nothing else) and returns at once, so the run, and the tmux server and agents it starts, are launchd's
  children and not the caller's (a process the app starts keeps the app as the responsible process for macOS's
  privacy prompts, which would then name the app). The run's log is the day's morning log.
- **`--at-login`** (alone; what bosun's login job runs) is the scheduled run behind the checks of
  `lib/login_start.py`, in this order, the first that holds winning: `BOSUN_START_AT_LOGIN` is 0, the run is a
  reload of bosun's jobs (a marker younger than two minutes) and not a login, a `bosun quit` paused the morning
  start, today is not one of `BOSUN_DAYS`, now is outside your hours, you ran `bosun stop` earlier today, or the
  session is running already. It logs one line, that it starts or why not; a skip exits 0 before the run's header is
  written (the watchdog reads a header as a run), and a start is the scheduled run, its header saying
  `trigger=login`. A start you make yourself (`--now`, `bosun start`) never goes through these checks.

<details class="note" markdown>
<summary>Edge cases and exit codes</summary>

- A quit made while the run sets up is kept, as for the scheduled run: its start is skipped and the run says so
  (with other problems in the run, its problems line names the quit too).
- A morning run that launchd started, by either job (the scheduled one or `.now`), is not started again: it says so
  and exits 0. A `bosun morning --now` typed in a terminal is no job and is not seen; the script takes no lock, so a
  scheduled run that starts in the seconds between that check and the kickstart overlaps.
- `--background` exits 0 when launchd took the kickstart or such a run is going; 1, in one line, when the job is not
  loaded (run `install.sh` again, or `bosun init`) or launchd would not start it; 2 for `--background` without
  `--now`, or with `--dry-run`, `--skip-setup` or `--awake-minutes`.

</details>

### `bosun quit`

- **`--plan`** changes nothing: it says which windows are open, busy and waiting for you, when the keep-awake ends,
  and why a quit is refused.
- **`--let-finish[=<minutes>]`** waits until no window is `busy`, checking every 5 seconds for up to `<minutes>`
  (default `BOSUN_QUIT_WAIT_MINUTES`, 10; 0 checks once). A window waiting at a prompt does not hold the wait (it is
  listed and stopped with the rest), one at `shell` has only background work and counts as done, and no key is
  ever sent to a window. If the minutes run out it changes nothing, names the windows still busy and exits 3. A
  line on stderr says who it waits for. Refused inside one of bosun's own windows, where it would wait on itself.
- **`--stop-now`** quits at once.
- **`--sleep`** lets the Mac sleep now (a plain `bosun stop`); without it the morning's keep-awake runs to its time.
- **`--pause-morning`** keeps the morning start off until `bosun start`; without it the next morning run starts
  bosun again.

A quit writes `quit.json` first (from then on the watchdog, scheduled learning and a paused morning skip their runs,
and never restart what is being stopped), takes away the console job's `console/wanted` marker and stops the job
(a console you started by hand is not the job: if one still runs, it says so), then runs `bosun stop
--keep-awake`. Run it from outside bosun's windows.

<details class="note" markdown>
<summary>Locks, failures and its JSON</summary>

- **The lock.** The steps after the wait hold the `windows` lock that `bosun start` takes, waiting up to
  `BOSUN_WINDOWS_LOCK_WAIT_SECONDS` for a start in the middle of setting up the windows (saying so on stderr), and
  failing with nothing changed if it does not come free. Under it they look at the windows and for an update once
  more: an update that began refuses the quit, and with `--let-finish` a window busy again lets the lock go and goes
  back to waiting, to the same deadline. The wait for busy windows holds no lock.
- **Failures.** While an update runs, a quit is refused (exit 1). A step after `quit.json` failing fails the quit
  (exit 1), saying the record stays and how to finish (`bosun quit --stop-now` again, or `bosun start`); `bosun
  status --json` also calls that an error ("bosun quit did not finish") while windows are open.
- **`--json`** prints one object with `contract` 1: the plan, and for a quit its `result` (`stopped`, `busy`,
  `refused` or `failed`) and its `error` (the reason for `failed`, else `null`, in every result), and when it stopped
  bosun the console's state (`console`: `stopped`, `not running` or `still running`, and `console_port` for one
  still running, else null). The plan's `wait_minutes` (the `--let-finish` minutes of that run, else
  `BOSUN_QUIT_WAIT_MINUTES`), `lock_wait_seconds` (`BOSUN_WINDOWS_LOCK_WAIT_SECONDS`) and `steps_seconds` (the most
  its other steps take) are what a caller times a quit by: a `--let-finish` quit takes at most the minutes plus the
  lock wait plus the steps, a `--stop-now` one the lock wait plus the steps. `relay_loaded` says the phone relay's
  job is loaded: a quit leaves it running, and its text says so.

</details>

### `bosun refresh` and `bosun launch`

`bosun refresh` handles each window on its own, as [Steady state](day.md#steady-state-the-session-already-exists)
describes. A restart waits while someone is typing in the window (typed in it within `BOSUN_SEND_TYPING_MINUTES`, or
unsent text in its input box), or while a pane beside its input box, or a view in its place, may have the keys (Codex's sidebar), as
`send` does.

With no window named, it also goes over every other window open in the session. A window that `send --new` or
`delegate --new` opened is restarted the same way when it is idle and on an outdated agent. It is started again with
what its launch recorded: its folder, its `--model` and `--effort`, and its agent. It is never moved to the
configured model, effort or agent, nor to a fresh conversation. One whose agent has exited is left as it is: only an
update starts it again. A window bosun did not start (no launch recorded, such as a shell), one whose running agent
bosun did not launch (one started by hand there), one split into panes and one whose recorded folder is gone are
left as they are, and refresh says so: a restart that then failed would leave the window without an agent until an
update. A window name that is neither in the window list nor open makes refresh fail, with a line saying so.

Two modes are for `bosun update`, and neither takes another mode, `--unless-active` included:

- **`refresh --update-restart <prompt-file> <window>`** restarts one window now if its turn is over (idle, or `shell`:
  only background work runs) and nobody is typing there, resuming its conversation with the prompt in the file
  instead of the drain prompt. A busy or waiting window, or one whose input box holds unsent text, is left running
  and refresh exits 3, so the caller can try again. Once it started a launch it waits for the agent (up to
  `BOSUN_START_TIMEOUT`): a launch that ends without one, or whose agent exits at once, makes it exit 5, with the
  launch's own error line last on stderr (`bosun launch` leaves its last error in `launches/<session>/<name>.error`
  in the state folder, cleared as each launch starts).
- **`refresh --checkin-loop`** restarts the check-in loop in the `checkin` window, which otherwise keeps the code it
  started with. It stops the loop at once, even in the middle of a tick, so call it while an update holds bosun's
  background work.

`bosun launch` resumes a named session in the current folder, with the window's model and effort (`--harness`: on
that agent instead of the configured one): only a conversation bosun started for it, which its agent's record names
(on Claude Code a new one starts with an id bosun chose, `--session-id`, recorded before it starts; see
[How sessions are resumed](day.md#how-sessions-are-resumed)). It records what the agent was launched with in
`launches/<session>/<name>.json` in the state folder: bosun's commit, the agent, model and effort, the folder, any
`--model` or `--effort` it was given, and a fingerprint of the agent's arguments and the files they name (with the
conversation's name and the orchestrator's policy text left out). A repo window's launch first makes the folder its
worktrees go in, beside its repository (`<repository>.worktrees`;
[Permissions](permissions.md#what-each-window-can-reach)), and before that brings a checkout on its default branch up
to date with it, a fetch (at most 15 seconds) and a fast-forward, unless its entry says `fast_forward: false`
([Checkouts](configuration.md#checkouts-a-repo-window-starts-on-the-current-default-branch)). `--fingerprint` prints the fingerprint a launch would
record now, and launches nothing; one the launch would refuse exits 4 with the reason last on stderr, which an update
shows for a window it leaves running.

<details class="note" markdown>
<summary>How an update's restart picks the conversation and the agent</summary>

- An orchestrator still on yesterday's conversation starts today's with the morning chores instead, as on a new day,
  and a repo window with a fresh conversation pending starts that one. A window started into its next conversation
  gets that one's own prompt, not the update's, so refresh exits 4. So does a running window whose conversation bosun
  has no record of (none kept before it stopped, or its transcript gone): it would start blank, so it starts as a new
  conversation does, and the update's summary says it started its next conversation.
- A window whose agent is not running is started again (a missing one created) with the update's prompt only when
  its launch resumes a conversation, and otherwise starts as a new conversation does.
- Every window starts on the agent its last launch ran, even if `harness:` or `BOSUN_HARNESS` now names another
  (that one takes over at the next `refresh` or `start` not for an update).
- A window outside the window list (opened by `send --new`) keeps the folder and `--model` / `--effort` its launch
  recorded; one with no launch recorded is refused, as bosun did not start it. `launch --fingerprint` works the same
  way for such a window.

</details>

### `bosun send`

- **`send --list`** lists the windows with their agent, status and version (`claude:idle`, `codex:busy`,
  `no-agent`, then when its agent exited and with which status, which `send` also says when it refuses the window).
  `agy:outside` is an agent typed in the window's shell rather than started by bosun (say after it
  exited): bosun can neither read it nor send to it, `send` refuses it and `bosun refresh` leaves it alone. Quit it
  there, then `bosun refresh <window>` starts it again under bosun.
- **`send <window> <msg>`** hands work to a running window as a bracketed paste, so multi-line text arrives as one
  prompt. It is refused while Claude waits at a permission prompt, a question or a dialog of its own, also one that
  opens while `send` waits. It waits while someone typed in that window within `BOSUN_SEND_TYPING_MINUTES`, its
  input line holds unsent text or a pane beside it, or a view in its place, may have the keys (a Codex window's
  sidebar with the keys takes a paste in its search, and fills a pane narrower than 100 columns), up to `BOSUN_SEND_WAIT_SECONDS`, and fails unless Claude took the prompt, so the
  caller resends. Claude Code's own hint in an empty input line, `Press up to edit queued messages`, is not unsent
  text. A busy Claude queues the message and keeps showing it in its input line until its turn ends; when
  the session's transcript has it, queued since the paste, it counts as delivered (the log says "queued"), so
  `delegate` records the hand-over. A message of `-` is read from stdin.
- **`send --new`** opens a new window; **`send --start`** starts Claude in a window that has none, in its folder from
  the window list (the pane's own folder for a window outside the list, or without a `sessions.yml`), resuming its
  named session (with no message, it gets the drain prompt). Both run `bosun launch` as the pane's own command, with
  the task in a prompt file, and exit 0 only once Claude is running. A pane still running a command (its shell's
  helpers, right after an agent exits) is waited for, saying so once, up to 8 seconds; past that, `--start` refuses,
  replacing nothing.
- **`--id <ledger id>`** names the work item (checked, prefixed, noted in its history); the orchestrator must give
  `--id` or `--no-item`.
- **From the phone relay** (`BOSUN_VIA_RELAY=1`, set only in the relay's launchd job): the message is noted as
  mine, from the phone (it counts for the window's activity, never as an approval's quote), and refused when it is
  empty, over 2,000 characters, or starts with `/`, `!` or `#`. See [the phone app](phone-app.md#setting-up-the-mac).

### `bosun status`

`bosun status` prints, in text, the schedule, recent sleep and wake events, the keep-awake, the windows, the Claude
Code login per window, the watchdog's checks, proposals waiting for your approval, open outreach and today's log.

`bosun status --json` prints one object, `contract` 1, that says how bosun is; the menu bar app polls it. It only
reads, always prints the object and exits 0.

Each problem starts by saying whether it is still going on ("Still going on: ...") or over, and when it last
happened ("Over, last at 08:01: ..."; with the day if it was another day). ERROR lines in a log count as over when
none came in the last 10 minutes.

`bosun status --clear` clears (acknowledges) the warnings it lists now, and the errors that are over, as the menu's
What's Wrong dialog does with Clear:

- A watchdog finding at warning level stays hidden until it goes away. When it is found again, it shows again.
- An error that is over (today's morning run that reported problems, or no morning run today while bosun runs)
  stays hidden until it happens again: a later run that fails the same day shows again.
- ERROR lines logged up to now are no longer counted, and a new one shows.
- An error still going on is never cleared, since a clear would hide it for exactly as long as it is true: bosun
  not running, the orchestrator down, a morning run that hangs or crashed, the login, an update or a start stuck,
  a spend limit or no credit, a quit that did not finish. Neither is a problem that is the state bosun is in: the
  watchdog not running, or a part that could not be read.

It says what it cleared; with `--json` it prints the object as it is after the clear. It writes only the
watchdog's state, under the watchdog's lock.

<details class="note" markdown>
<summary>The fields of <code>bosun status --json</code></summary>

- **`level`**: `ok`, `warning`, `error`, or `stopped` after a `bosun quit` (an `error` if windows are still open:
  the quit did not finish) or a `bosun stop` today; with the `sentence` and `detail` lines.
- **`windows`** (the open ones) and **`waiting`** (those waiting for you).
- **`running`**: whether the windows are open: `false` when none is, `null` when they could not be read. With the
  level it tells a bosun to start from one that runs with an error.
- **`starting`**: `true` exactly when the sentence says "bosun is starting (the morning run)": no window open yet,
  the morning run going or about to, inside your hours or after Start bosun now outside them, and no error (which
  names the run as failed instead). The app then shows no Start and, outside your hours, no grey resting dot.
- **`keep_awake`**: `{"until": ...}`, the keep-awake's end as a full ISO 8601 time (past midnight too), or `null` when
  the Mac may sleep. It is always there, so an app that finds it knows [`bosun awake`](#every-day) can change it.
- **`setup_waits`**: a sign-in of the morning's setup that still waits for you in the browser once the windows are up
  (an AWS SSO login, a `run_sign_in` step), as `{"what", "until"}` (`until`: when it gives up, ISO 8601 to the minute),
  or `null`. A detail line says it too ("Setup waits for you: ..., until 08:05").
- **`keep_awake_until`**, and the **`schedule`**: `in_hours` (whether now is inside your hours, `null` when the
  settings did not load) and `next_start` (the next automatic start, ISO 8601 to the minute, or `null`).
- **`stopped`**: `{"since", "morning_paused"}` after a quit (or, with the morning not paused, a `bosun stop` today),
  else `null`.
- **`update`**: `state` (`none` or `running`), the windows it is `waiting_for`, and `last` (the record the last
  update left: its `id`, `started_at` and `step`, which stays after it ended, or null).
- **`console`**: `{"running", "url"}`, the `url` always `null`, since the address carries the token (`bosun console
  --url` prints it).
- **`problems`**: the watchdog's findings (but for its `log-errors` one), ERROR lines logged in the last hour, the
  watchdog itself not running, and whatever could not be read.
- **`attention`**: the windows that need you, each as `{"window", "problem"}`: a finding about one window (such as
  `stalled-start` or `waiting`), in the order of the problems, then a window waiting at a prompt that the `waiting`
  check has not named yet, which no level counts. `bosun attach <window>` opens it.
- **`clearable`**: how many of the problems `bosun status --clear` would hide now: the warnings and the errors that
  are over. At 0 the app offers no Clear.
- **`orchestrator`**: the orchestrator's window name while that window is open, else `null`. The app's Open
  Orchestrator runs `bosun attach` with it.
- **`logs`**: the log folder.

A missing session is judged by the watchdog's own gate: an error only when it should be running, not while resting,
starting or quit (`bosun watchdog --status` and the console's health judge it the same way). ERROR lines logged in
the last hour are a warning at any hour, read by the status itself: the watchdog's `log-errors` finding is never
counted, since outside your hours the watchdog holds its log offsets and the finding would stay until its next run
inside them. A warning also lists the watchdog itself not running: its launchd job installed and not loaded, or
loaded with no run for three of its five-minute intervals of the Mac being awake, counted from the latest of its
last run, the Mac's last wake and its boot (a time later than now, after the clock moved back, is left out).

</details>

### `bosun doctor`

It checks, in order: the tools (on launchd's PATH), the Claude Code login, the config, names, the schedule, the
watchdog's and learning's jobs, power (on AC, the lid open), the login keychain, shells left behind by earlier window
starts, the setup steps, the ontology and the ledger against their journals, what each window may reach, whether each repo window's checkout is behind
its default branch, and what the last `bosun update` left to you. It judges the watchdog as `bosun status` does: it skips runs while bosun is quit
or an update holds it, and a watchdog job that never ran warns three intervals after it was loaded.

<details class="note" markdown>
<summary>What fails and what only warns</summary>

- **The ontology and the ledger** are checked against their journals (`bosun kg validate` once there is an
  ontology, `bosun ledger validate --journal` once there is a ledger), each finding's line shown. Journal damage, a
  position that does not match or a rebuild that differs fails, since writes are refused or data is at risk. A broken
  rule, a conflict, an update waiting for its fact, an outside edit the next write adopts, or a knowledge file that
  does not parse (which the next write writes again) warns.
- **What each window may reach** (its connectors): what it reaches, what it only allows by name or by pattern, and
  each name not found. It warns while the orchestrator's list is `all` or `bosun.env` does not set it, and for a
  Claude Code window that another settings file would widen, which does not start. See
  [Connectors](configuration.md#connectors-what-each-window-may-reach).
- **Which of your plugins each window loads**: all of yours, or none or the ones it keeps, how many it switches off,
  what it keeps for its connectors. It warns while the orchestrator's list is `all` (a plugin's hook or skill can
  stop its unattended runs at a question: name the ones it needs, or set it empty for none), for a name not found, a
  plugin managed settings force on and a settings file that does not parse (what it says of plugins is not read),
  and says a window with a list does not start while `installed_plugins.json` does not parse. See
  [Plugins](configuration.md#plugins-which-of-yours-each-window-loads).
- **What the last `bosun update` left to you**: what to change by hand in your own files (warns), the config keys
  it added that `bosun.env` does not set, with the value each has now and what it means, and each window it left to
  the check-in loop that is still owed its restart (warns: a window busy past the update's 10-minute wait, or
  waiting for your answer), until the loop has brought it along.
- **The phone relay**: "not installed", "off" (its bundle placed, its job not loaded), or running with its last
  good poll and last error. A job that is loaded but not running warns. A relay that cannot give its own status
  (none, a failure, no answer within 10 seconds) is said with why, not as an error.
- **Each window's conversation**: the one it resumes (only one bosun started for it, from its record), or the new one
  it starts. A conversation running in its own window is fine; one open somewhere else, such as `claude --resume` in
  another terminal, warns, since bosun starts no second copy of it while that runs.

</details>

### `bosun update`

How to use it: [Updating](updating.md). What each part does:

- **Channels.** On `BOSUN_UPDATE_CHANNEL=releases` (the default) it moves to the newest release, a dated tag
  `v<YYYY.MM.DD>` (a second one the same day `.2`); on `main`, to the head of the branch it tracks (`git config
  bosun.branch` in the versions folder's `bosun.git`, `main` by default; an install from before releases keeps
  following it). An install already past the newest release says so and changes nothing.
- **`--check`** changes nothing (no version folder, no hold, no lock): it looks the newest release up with `git
  ls-remote`, fetches its tag to resolve the commit it points at, reads its notes from the tag's message, and prints
  one line, or with `--json` one object. It exits 0 whatever it finds; a problem, such as an origin that cannot be
  reached, is its `error`.
- **`--skip <version>`** records a release not to be offered again (`update-skip.json` in the state folder), or on
  the `main` channel a head, by the name `--check` gives it (its commit's first 12 characters): `--check` then
  reports it as `skipped`, and the next one as usual. It does not stop an update you run.
- **`--back`** goes back to the version the last finished update came from, one step, never further: a second
  `--back` is refused (`bosun update` goes forward again), and so is one with no finished update. The version
  installed runs it and fetches nothing; the older version's folder is added again from `bosun.git` if it is gone
  (never by a dry run, which reads what it can of that version there and says what it cannot tell). It restores
  that update's
  backup only for what the older version cannot read: a store whose format or rules version differs between the two
  (the changes written since then go, kept in a backup it takes first), and `bosun.env`, whose changes by that update
  are taken back where they still read as it wrote them (the file kept as `bosun.env.pre-back-<time>`). Everything
  else stays, with what was written since; with nothing to restore it only switches back. The plan says which, and
  what restoring loses, before it asks. The windows come along as for an update, its summary says "bosun went
  back", and the version it left is recorded as skipped, so `--check` and the menu bar app no longer offer it.
- **`--branch <name>`** follows the branch `<name>` of the origin from now on (`bosun.branch` in `bosun.git`, and
  `BOSUN_UPDATE_CHANNEL=main` through `bosun settings set` if it is not), then updates to its head. A branch the
  origin does not have is refused before anything changes; `--dry-run` writes nothing; said no to, the install still
  follows the branch. `--branch main` follows `main` again.
- **A target older than the data.** Before it hands over to the new version, the version installed checks that it
  would not read the data in an older format, or under older rules, than the data is in (a branch from before a
  migration, a revert on `main`), and refuses, pointing at `--back`.
- **The plan** lists the commits, the stores' migrations, the prompts that changed, what each window gets, the
  launchd jobs to reload, a console to restart, and what stops it (something the new version needs and this Mac
  lacks, a store it cannot read, a link a backup cannot copy, a `kg forget` cut short). In a terminal it asks first;
  without one, or with `--dry-run`, it stops at the plan; `--yes` goes ahead without asking.
- **The update** rehearses the migrations and the stores' checks on a copy of the data, holds bosun's own background
  work and pauses writes briefly: it backs the data up (`backups/` in the state folder, the last 3 kept), migrates
  it, switches the install link to the new version and checks each store, and on any failure puts everything back
  as it was.
- **After the switch** it makes sure the install leads to the new version, reloads the launchd jobs whose plist
  changed and unloads those the new version has none of, restarts the check-in loop, runs the new version's `bosun
  app update` (never to an app older than the one installed), restarts the console's job when it is loaded and
  wanted, lifts the hold, and keeps what `bosun doctor` finds. Then it brings the windows along, each as the plan
  says but decided again from what it is doing now ([After an
  update](orchestrator.md#after-an-update-the-windows-brought-along)).
- **The summary** lists the commits and how long it took, each store's migrations and version bumps, the config it
  changed and its new keys, what to change by hand in your own files, how many prompts changed, the jobs reloaded,
  the handed tasks that keep their old text, what came of each window, what fails after the switch that did not
  before, and where the backup is.

<details class="note" markdown>
<summary>The windows' answers, a cut update, the JSON, and old versions</summary>

- **The windows' answers.** Each window gets a prompt to check for anything it missed and carry on, and answers with
  `bosun update note --window <w> --status` (the text on stdin, also with `--status -`; `--stock` is the list of background work before a
  restart). The update waits for every answer, saying which windows it waits for. Ctrl-C stops the wait and leaves
  them to the check-in loop, whose `bosun update advance` takes a turn at them each tick (nothing while an update
  runs; without a check-in loop, run it by hand); so does the update itself once only windows waiting for your
  answer at a prompt are left, naming each. The next update takes over the windows still pending: its plan lists
  them as still owed from the last update. A window whose restart did not start (its launch refused, or its agent
  exited at once) is not waited for: the summary says why.
- **The app and the console.** `bosun app update` goes by the app being in `~/Applications`, not by
  `BOSUN_MENU_APP`, which is only your wish: an app you added by hand is kept current, and with none it does nothing.
  A failure (a Team ID not filled in yet, no network) is a line in the summary and stops nothing. The console's job
  is restarted (`launchctl kickstart -k`) when it is loaded and its `console/wanted` marker is there, so the console
  serves the new version; a job that is not loaded is never started, and a console you started by hand is left to
  you.
- **The summary** is saved as `summary.md` in the backup's folder once the update is done (by the update, the next
  `bosun update` or the check-in loop, whichever finishes it). What fails after the switch is each `bosun doctor`
  FAIL with its detail that a doctor run before the hold did not show, with a count of those it did and of doctor's
  warnings. A failed update names its backup too.
- **Cut short.** An update cut short is put back by the next write to a store, or by the next `bosun update`, which
  also finishes one whose checks had passed. A dry run never carries on or puts back an update cut short; it says
  one is there.
- **`--json`** prints one object on every path: `contract` 1 (a number that only grows), the plan (`null` when none
  was made, as when it is up to date or refused), the update's record as it stands, the summary (`null` unless an
  update ended in that run), and `error`, `null` there. A failure of the command's own wrapper before any of that (no
  network, no release yet, Python too old, a checkout, a version folder it could not make) prints the same object
  with `plan`, `update` and `summary` `null` and `error` the one line it says, and exits as it does without
  `--json`. With `--check --json` the object is the check's: `contract`, `channel`, `installed` and `latest` as
  `{version, commit}` with `latest`'s `notes`, `available`, `skipped`, `ahead` and `error`. `update.json_object`
  builds it. An origin that lists no peeled line for an annotated tag, such as a git bundle, is read as rightly as
  GitHub.
- **Installs and checkouts.** It needs an install with its versions side by side (`~/.local/share/bosun-versions`,
  which `get.sh` makes); in a checkout of your own, update with git. The install line run again hands over to it.
  A checkout an older `get.sh` made, before versions side by side, is installed again, never updated
  ([An install from before versions](updating.md#an-install-from-before-versions)).
- **Old versions.** An update deletes older version folders, but keeps one with a change or a commit of its own in
  it, and its summary says so. One a running process still uses is left to a later update.

Design: [design/update.md](design/update.md).

</details>

### `bosun app`

bosun acts on the menu bar app only through these commands ([design/menu-bar.md](design/menu-bar.md)):

- **`install`** downloads the release `app/VERSION` names, verifies it, and places it in `~/Applications`. It accepts
  only the publisher's notarized build, and anything else is refused in one line (exit 1), leaving `~/Applications`
  as it was. A running app is asked to quit once the new one is verified, and is opened again.
- **`install --build`** (developers, with Swift installed) builds the app from the source of the bosun it is run from,
  ad hoc signed, and installs it with no team or Gatekeeper check, saying it is a development build. See
  [Building the app](development.md#building-the-app).
- **`update`** installs `app/VERSION` when the installed version differs; with the same version, or no app, it says
  so and downloads nothing (`bosun update` runs it every time).
- **`remove`** quits the app, turns Open at Login off and deletes `~/Applications/bosun.app`; bosun keeps running.
- **`login on|off`** makes or removes the launchd job that opens the app at login (`<BOSUN_LAUNCHD_LABEL>.app`).
- **`status --json`** prints one object, `contract` 1: `installed` (the app's version, or null), `wanted`
  (`app/VERSION`), `path` and `login`.

These commands never write `bosun.env` (`bosun init` is its only writer); `install` ends, when `BOSUN_MENU_APP` is
not 1, with a line on how to have the watchdog watch the app.

<details class="note" markdown>
<summary>How <code>install</code> checks what it downloads</summary>

- **Where from.** The release `app-v<version>` of the repository `BOSUN_APP_RELEASES` names, else
  `app/publisher.json`'s, else the install's origin when that is on GitHub, downloaded with `curl -q` (no
  `~/.curlrc`), https only, also after a redirect; a failure says the HTTP status.
- **The archive** is unpacked in a hidden folder of its own in `~/Applications`, where it must be exactly one
  `bosun.app` and nothing else but macOS's `__MACOSX`. It refuses an archive with an absolute path, a `..` or a
  symbolic link, or one whose entries do not read back as its central directory lists them (a local header naming
  another path, a name twice), before unpacking it, and after unpacking, one with a symbolic link anywhere in it.
- **The signature.** It places the app only once `codesign --verify --deep --strict -R` passes against the
  publisher's Developer ID requirement (Apple's Developer ID chain, the bundle id, and the Team ID of
  `app/publisher.json` as the leaf certificate's organizational unit: checked in the signature's certificates, never
  from what `codesign` prints, which a signer can write into), `spctl --assess --type execute -vv` exits 0 and prints
  `source=Notarized Developer ID`, and its Info.plist's bundle id is the publisher's. It refuses with
  "app/publisher.json has no team_id yet" until the publisher's Team ID is filled in.
- **Placing it.** The app is renamed in, the old one set aside first, deleted once the new one is in, and put back
  if the rename fails or the install is ended by SIGTERM or SIGHUP. A killed install leaves a hidden
  `.bosun-app-<pid>-*` folder in `~/Applications`; the next `install` or `remove` removes those whose install is gone,
  giving the old app back first if a killed install left none, and `bosun uninstall` lists and removes them.
- **Not the publisher's app.** A `~/Applications/bosun.app` that is not the publisher's (another bundle id, or an
  Info.plist it cannot read) is never replaced or removed by `install`, `update`, `remove` or `uninstall`: it is
  left, with the reason.
- **Quitting the app.** It is asked to quit by its bundle id through `osascript` (never found by a process name). An
  answer `osascript` cannot give (as opposed to a clean not-running) refuses the install rather than replace an app
  that may be running, and macOS refusing the quit (Automation is not allowed) says where to allow it, or to quit
  the app by hand.
- **`--build`** runs `app/build.sh --identity - --out <a temporary folder>` and says when the build starts and, if it
  fails, shows the last 20 lines of its output. From an install it builds the installed version's source, not a
  checkout of yours, and SwiftPM's build folder (`app/.build`, hundreds of megabytes) stays there, which `bosun
  update`'s pruning and `bosun uninstall` do not count as your work.
- **`update`** decides before any Team ID check and whatever `BOSUN_MENU_APP` says.
- **`login on`** loads the job (RunAtLoad, not kept alive, `--at-login`), refused while no app is installed; with the
  job there, unchanged and loaded, it does nothing but say it is already on (a reload would restart an app the job
  started, so `bosun init` run again never does). Open at Login is on while that plist is in `~/Library/LaunchAgents`:
  `install.sh` and `bosun update` keep a present one current and never make one.

</details>

### `bosun ledger`

`list`, `show`, `upsert`, `transition`, `note`, `reply` (the orchestrator's line in the phone's thread of an item you
composed there), `report` and `reports` (repo windows' outcomes, with `--ci` the CI status of a pushed pull request;
`--since` lists every one, with what you said in the window; a file a report names is
[kept in bosun's state folder](ledger.md#handing-work-to-an-agent-and-hearing-back), and `keep-findings` keeps
those earlier reports named), `delegation` (where an item was handed over, and
whether its window is working on it), `said` (what you typed in repo windows), `working` and `idle` (which item a
window works on), `in-flight` (whether a window holds work), `compact-context` (what a window gets back after
compaction), `record-delegation`, `record-update` and `record-move` (used by `bosun delegate`), `seen`,
`record-source`, `kinds` (id formats, Slack classes, state machines), `mark-run` (also prints where the Slack scan
starts), `prune`, `render`, `diff`.

- **Approvals** ([Approvals](permissions.md#approvals-approve-once-in-chat)): `propose` (with `--send`, `--run` or
  `--tool`: the exact outward call; `--recap`: the short recap your phone's card shows; `--needs-unlocked-mac`: the step needs the Mac unlocked, and the
  [unlock is reported](events.md#events-from-repo-sessions)), `approve <id> --quote
  '<your words>'`, `approve <id> --quote '<your words>' --once '<condition>'` (a yes on a condition: nothing is
  approved yet, and the item is listed apart under FYI as approved once that condition holds), `approve <id> --met
  '<what shows it holds>'` (the condition holds now: a plan or a learning change then has that yes as its approval,
  and a call waits for your yes again, the condition named), `approvals`, `resolve`, `resolve-carried-out`
  (one-time: settle proposals whose approved call ran before the PostToolUse hook, by the transcript).
- **Approving ahead of time** ([Approving ahead of time](permissions.md#approving-ahead-of-time)): `pre-approve
  <id>... --quote '<your words>'` (merges or ready of your own pull requests, before they can be made; when each has an
  open offer, any words typed after it will do, on the offer's own terms),
  `pre-approve ... --offer` (offered for your yes on the phone), `pre-approve ... --revoke`, `pre-approvals`.
- **Outreach** ([Waiting on someone](orchestrator.md#waiting-on-someone-outreach)): `reach-out` (alias `ask`),
  `sent`, `replied`, `outreach`.
- **Decisions** ([Decisions for you](orchestrator.md#decisions-for-you)): `decide`,
  `decided`, `decisions`.
- **Tasks and links** ([Tasks and links](orchestrator.md#work-we-take-on-tasks-and-links)): `spawn`, `link`,
  `unlink`, `fold`, `tree`, `migrate-links`.
- **Tickets** ([External tickets](orchestrator.md#external-tickets)): `ticket-sync`, `tickets`.
- **Workstreams** ([Workstreams](orchestrator.md#workstreams-what-an-item-is-for)): `ws add|list|show|set-state|alias`,
  `assign`, `summary`, `lint`, `list --ws`.
- **Projects** ([Projects](ledger.md#projects)): `project add|list|show|set-state|alias|add-repo|remove-repo`,
  `list --project`.
- **Checks:** `validate [--journal]`.

### `bosun kg`

- **Writing:** `add-entity`, `propose` (with `--from-user --quote`: your own words, verified in the transcript, which
  inside an agent session is the one that ran `kg`, so `--transcript` may be left out; `confirm`, `reject` and `batch
  apply` need the same from a session), `confirm`, `reject`, `supersede`, `batch` and `batch apply` (the daily
  review), `import` (proposals only, a dry run unless `--apply`), `identify`, `forget`, `expire`.
- **Reading:** `lookup` (with where each of its reviewers, owners and approvers prefers to be asked), `facts`
  (`--as-of`), `search` (by words too), `neighbors`, `context --for` (repeatable: one pack, one
  budget), `lint`, `validate` (the files against the journal they are the rebuild of), `stats`, `schema`.

See [Ontology](knowledge.md#ontology).

## Adopting a conversation of yours

`bosun adopt` hands a conversation you started yourself, in Claude Code, Codex or `agy`, to a repo window, so that the
window resumes it instead of starting a new one. It is the explicit half of
[your own conversations](design/own-conversations.md): a window never takes a conversation by its title, and takes
one by its id only through this command. It starts nothing itself; `bosun refresh <window>` opens the window.

```sh
bosun adopt my-synth <conversation id> --harness codex --add --dry-run   # the preflight: reads only
bosun settings set 'BOSUN_REPO_MASK=my-org my-user/my-synth'               # if the preflight says the mask leaves it out
bosun adopt my-synth <conversation id> --harness codex --add             # undo: bosun adopt --forget my-synth
bosun trust ~/Development/my-synth                                       # if it said the agent does not trust the folder (--any if the mask leaves it out)
bosun refresh my-synth                                                   # opens the window, resuming it
```

- **The preflight** (`--dry-run`) says a line for each thing it checks: whose the conversation is (a person's, never
  a script's, a subagent's or a reviewer's) and its file; that no process holds it open (an editor's Codex, a
  terminal); its folder and that folder's git origin; whether the agent trusts that folder (one it does not would
  leave the window at the agent's trust screen: it prints the `bosun trust` to run once the window is in
  `sessions.yml`, since `bosun trust` trusts a folder for the agents it names, and with `--any` when the mask leaves
  the repository out, since it trusts only what the mask covers otherwise); that the agent is installed and
  logged in; whether
  `BOSUN_REPO_MASK` covers the repository, and if not the `bosun settings set` that adds it; what the window has on
  record; and what it would write. It reads only the head of the agent's file: a Codex session file grows to
  hundreds of MB.
- **Refused**, one line each on stderr, with nothing written: a window that cannot be one (letters, digits, `_` and
  `-`, as `bosun init` asks), the orchestrator or check-in window, a window open in bosun's tmux session (close it
  first: its conversation changes only while it is closed), an agent other than the window's in `sessions.yml`, an
  agent not installed, a conversation that is missing, not a person's or held open, a conversation another window
  has on record (in its agent's table or adopted: a conversation runs in one window only), a folder that is not the
  window's or no git repository, a window with another conversation on record (without `--replace`; with it, while
  that one runs), an `--effort` that `bosun launch` would refuse, and while `bosun update` runs. An `agy`
  conversation is known by `agy`'s own index of them, read only: a subagent's is refused, and one an `agy` has open
  (`lsof` on its file and its presence lock) until that `agy` has quit; its id is in `agy conversations list`.
- **What it writes**, holding the windows lock (as `start` and `refresh` do) and `bosun init`'s lock: the adoption
  record (`adopted.json`), then the conversation under the window's name in its agent's table in the state folder
  (`codex-sessions.json`, `claude-sessions.json`, `agy-sessions.json`); a table write that fails takes the record back. With `--replace`,
  the adoption keeps what it put aside (the table's entry as it was, and the adoption it replaced). With `--add`,
  the window's entry at the end of `sessions.yml` (name, folder, agent, and `--model` / `--effort` if given), after
  a backup (`sessions.yml.pre-init-<stamp>`); only when the file read back as bosun reads it is what it was plus
  that entry, every other line and comment kept, and otherwise it refuses and leaves the file as it is (a list in
  flow style, an alias, tabs). Each change is printed with how to undo it.
- **In the window**: its first start resumes the conversation with the adoption prompt (bosun runs it now, nothing
  is asked yet, nothing from earlier is to be resumed; reply with one line) instead of the drain prompt, and not
  again once a turn has ended. A conversation that no longer resolves (its file gone, its folder moved) stops the
  window from starting, with the reason in its error file and in `bosun doctor`, rather than a blank conversation
  taking its place. A fresh conversation (`BOSUN_FRESH_CONVERSATIONS`) never puts it aside.
- **`--forget`** takes back the record, the agent's table entry and the `sessions.yml` entry `--add` wrote, while
  that entry is still as written (one changed since is refused: take it out yourself first). What `--replace` put
  aside goes back on record (Codex's count of prompts too, so no earlier prompt reads as new), and the undo line it
  prints says `--replace`. With nothing replaced, the window's next start begins a new conversation, never the
  forgotten one: on Claude Code a mark stays under the window's name, so the launch does not take the conversation
  back from the window's own signals once the window has run it. The conversation stays the agent's own and resumes
  by hand as before. It is refused while the window is open or the conversation held.

Exit status: 0 done (with `--dry-run`: would be done), 1 refused, 2 usage, 75 the windows lock stayed taken or
`bosun init` or `bosun settings set` was running.

## Changing a window's model

`bosun window set` changes the `model` or `effort` of a window that `sessions.yml` lists, so that you never edit the
file by hand:

```bash
bosun window set my-synth --model gpt-6.3-astra --dry-run   # says what it would change; writes nothing
bosun window set my-synth --model gpt-6.3-astra             # undo: bosun window set my-synth --model -
bosun refresh my-synth                                      # applies it, once the window's turn is over
```

- **What it changes:** only those lines of the window's entry, after a backup (`sessions.yml.pre-init-<stamp>`).
  Every other line and comment is kept, and a comment after the value too. It writes only when the file, read back
  as bosun reads it, is what it was with that one change. Otherwise it refuses and leaves the file as it is: for
  an entry written on one line, or a value over more lines.
- **`-`** takes the key out, so the window gets the default again (`BOSUN_MODEL`, or `BOSUN_CODEX_MODEL` and
  `BOSUN_AGY_MODEL` on those agents; `BOSUN_EFFORT`). Both options in one call are one change, with one backup.
  A value the file has already changes nothing.
- **What it prints:** the values before and after, the backup, and the undo. The undo is the same command with the
  old values, not the backup, which would also take back later changes to the file. It also prints the `bosun
  refresh <window>` that applies the change.
- **An adopted window:** an entry `bosun adopt --add` wrote is copied in the adoption record. The copy is kept in
  step, so that `bosun adopt --forget` still takes the entry out.
- **Starts and stops nothing.** The window may be running: `bosun refresh <window>` restarts it with the new model
  once its turn is over and it has been idle `BOSUN_RESTART_MIN_IDLE_SECONDS`, in the same conversation. A window
  that is not running starts with it.
- **Refused**, with one line on stderr:
  - a window `sessions.yml` does not list (the orchestrator's model and effort are `BOSUN_ORCHESTRATOR_MODEL` and
    `BOSUN_ORCHESTRATOR_EFFORT` in `bosun.env`);
  - a name that cannot be a model's, or an effort that is not one of `low`, `medium`, `high`, `xhigh` and `max`;
  - while `bosun update` runs.

  It holds the windows lock and `bosun init`'s lock, as `bosun adopt` does.

## Changing bosun's config on your yes

`bosun config` makes a change you asked for to bosun's own config files, so that the orchestrator can make it on
your yes rather than ask you to paste it. It changes only the config folder (`$BOSUN_CONFIG_DIR`): your
`policy.md` and the task files in `tasks/`, `sessions.yml` and `bosun.env`.

```bash
bosun config policy replace 'learn:2026-12-12/25q7wt' --dry-run --text - <<'EOF'
- A no on one item of a plan holds that item only, never the others.
EOF
bosun config policy remove --old 'Always say which PR.' --file tasks/_common.md
bosun config sessions add acme-web dir=~/src/acme-web effort=high
bosun config sessions set acme-web model=sonnet effort=          # effort= takes the key out
bosun config sessions set acme-web fast_forward=false            # a restart leaves its checkout where it is
bosun config env set BOSUN_CHECKIN_MINUTES=45
```

- **policy:** `replace` rewords the rule under a `<!-- <learn-id> (bosun learn) -->` marker (the marker stays; the
  rule is the paragraph under it, up to the first blank line, and its new text is one paragraph too), or the text
  given with `--old`, which must be there exactly once; `remove` takes it out (the marker too); `add` appends a rule
  of its own. `--text -` or `--old -` reads the text from stdin. `--file tasks/<name>.md` changes a task file instead
  of `policy.md`, one that is there: a new task file would add or replace a task type, which stays yours.
- **sessions:** add a window (`dir=` needed), set its `dir`, `harness`, `model`, `effort` or `fast_forward` (`true` or
  `false`: whether a start may bring [its checkout](configuration.md#checkouts-a-repo-window-starts-on-the-current-default-branch)
  up to date; `key=` takes one out), or remove it. Every other line and comment is kept, and it writes only when the file, read back as bosun reads it,
  is what it was with that one change. `connectors`, `plugins`, `relaxed`, `permissions` and `allow` widen what a
  window may do, and stay yours to edit by hand: it refuses them. A window `bosun adopt
  --add` listed is changed with `bosun window set` and removed with `bosun adopt --forget`. `bosun refresh <window>`
  applies a change; `bosun start` starts a new window.
- **env:** a setting bosun knows (`examples/generic/bosun.env`), never a secret (a key named `..._TOKEN`, `_KEY`,
  `_PASSWORD` and the like); the value is written double-quoted, so the shell only reads it. The days, the start time and the other keys of `bosun settings set` go through that command,
  which also reloads the jobs and moves the wake.
- **What it does:** prints the diff (a secret's value and a webhook's URL masked, and for `bosun.env` only the
  changed lines); `--dry-run` stops there. Otherwise it backs the file up beside itself
  (`<name>.pre-config-<stamp>`), checks the new text (`bosun.env` parsed by bash, `sessions.yml` read back), writes
  it whole and records the change in the state folder's `config-history.jsonl`: when, the file, the diff, the
  backup and whose yes.
- **Your yes, from an agent's session:** the orchestrator passes `--quote '<your words>'`, which must be your
  own words in your last message in its session, as typed (checked as for `bosun ledger approve`: never words
  bosun pasted, or a message from the phone). From a terminal no quote is needed. From an agent's session it sets only the
  settings listed as the orchestrator's (models and efforts, check-ins, events, the watchers' and learning's
  settings, limits and timeouts); those that widen what the agents may do, what bosun runs or what it spends
  (approvals, standing classes, flags, connectors, plugins, programs, folders, budgets and the like) you set yourself.
- **Refused**, one line on stderr and nothing written: a file outside the config folder (a link out of it
  included), `setup.sh` and the knowledge base, a change it cannot make with certainty, and while `bosun update`
  runs. It holds the windows lock, as `window set` does, and `bosun init`'s, as `settings set`, `adopt` and `window
  set` do (exit 75 while one of them runs).

## Changing settings

`bosun settings` is the one way the menu bar app, and you at a terminal, change bosun's settings without `bosun
init`. The app never writes `bosun.env`: `set` writes it through `bosun init`'s own writer, with a backup
(`bosun.env.pre-init-<stamp>` beside it) and every other line and comment kept, and only for the keys it offers:
`BOSUN_DAYS`, `BOSUN_START_TIME`, `BOSUN_AWAKE_UNTIL`, `BOSUN_START_AT_LOGIN` (`0` or `1`),
`BOSUN_UPDATE_CHANNEL` (`releases` or `main`), `BOSUN_MAC_NAME` (this Mac's name on the phone: at most 40
characters, no `|`, no white space at either end) and `BOSUN_REPO_MASK` (the
[repo mask](orchestrator.md#which-repositories-and-pull-requests): `owner` or `owner/repo` words, globs allowed,
space-separated; empty for every repository). Each change it prints ends with the backup and the `settings set`
that puts the old values back (`undo: bosun settings set BOSUN_REPO_MASK=my-org`). Anything else (the windows,
connectors, agents, models) is `bosun init`'s, or for one window `bosun adopt --add`.

```sh
bosun settings get
bosun settings set BOSUN_START_TIME=09:00 BOSUN_AWAKE_UNTIL=18:00
bosun settings set BOSUN_UPDATE_CHANNEL=main --json
bosun settings set 'BOSUN_REPO_MASK=my-org my-user/my-synth'
```

- **`get`** shows each setting's value (what `bosun.env` sets, else the default; none, never the default, when
  `bosun.env` cannot be read), whether it is one bosun can use, and whose the Mac's repeating wake is.
- **The checks**: the days in pmset's letters (`MTWRFSU`, each at most once), the times as `HH:MM`, the days and
  times checked together (an "awake until" equal to the start is refused), `0` or `1`, `releases` or `main`. An
  unknown key, a key without `=` or one given twice is refused, and nothing is written.
- **What follows a change**: a move of the start or the "awake until" moves `BOSUN_LEARN_AT` too, as a re-run of
  `bosun init` does; the days, times and starting at login reload bosun's launchd jobs (the morning job runs at the
  new time); a change of `BOSUN_AWAKE_UNTIL` moves the end of a keep-awake that is held now, or releases it when
  now is outside your hours.
- **The wake**: when the days or the start time change and the Mac's repeating wake is bosun's, `set` moves it with
  `pmset repeat wakeorpoweron`. Once `bosun settings allow-wake` has set up the wake helper (below), it needs no
  password, so the phone and the app change the days and the start time too. Without it, `set` asks for your
  password first at a terminal (`sudo -v`) and runs `sudo pmset`; with no terminal it is refused, naming
  `allow-wake`. When sudo is cancelled or refuses, nothing is written. Another app's repeating wake is left as it
  is, and said, unless `--replace-wake`. A wake `set` sets is bosun's to set from then on: `BOSUN_WAKE=1` is written
  with the change (`bosun doctor` then checks it). With `BOSUN_WAKE=0`, bosun's own wake left from before is not
  moved either (`--json` shows it as `other`), and the note says that `sudo pmset repeat cancel` cancels it (and any
  other repeating event).
- **One at a time**: `set` is refused while `bosun update`, `bosun init` or another `set` runs (exit 1), and the
  wizard is refused while a `set` runs. A value or key it does not take is exit 2.

<details class="note" markdown>
<summary>The wake without a terminal, whose wake it is, the put-back, and the JSON</summary>

- **Without a terminal** to ask in, `set` moves the wake only through the wake helper: it first runs the helper's
  check through sudo for the new days and start (`sudo -n /Library/PrivilegedHelperTools/bosun-wake --check <days>
  <HH:MM:00>`, which runs nothing as root and fails at once where sudo would want a password), then the helper
  itself with `sudo -n`. Without the helper it is refused, even where a `NOPASSWD` rule of your own (for `pmset`,
  or for everything) would let `sudo -n pmset` run: a rule for an exact `pmset` command line allows only the days
  and the time it names, so it would stop working at the first change, and `sudo -n -l`, which could ask about it,
  says yes to any command a rule allows, with a password too, as soon as one of your rules has `NOPASSWD` (sudoers'
  `listpw`).
- **Whose wake it is.** pmset keeps one repeating event. The wake is bosun's only when `pmset -g sched` shows exactly
  the one bosun sets: `wakepoweron`, at the start time plus `BOSUN_WAKE_DELAY_MINUTES`, on `BOSUN_DAYS`. pmset names
  every day, weekdays, weekends and a single day, and prints any other days only as "Some days": such a wake at
  bosun's minute counts as bosun's, since its days cannot be read (another app's wake at that very minute would be
  taken for it).
- **The put-back.** If pmset or the reload of the jobs fails, `bosun.env` is put back from the backup that write made
  (or removed, when the write made it) and the jobs reloaded again, so the file, the jobs and the wake stay together;
  it fails in one line that says so.
- **The lock.** `set` holds `bosun init`'s lock from the check of the values to its last step, since the wizard
  writes `bosun.env` from what it read when it started, and would write over the change. The check for a running
  `bosun update` is made under the same lock.
- **`--json`**: `get` prints `{"contract": 1, "readable", "error", "config_dir", "wake": "ours"|"none"|"other",
  "settings": {KEY: {"value", "default", "set", "valid", "meaning"}}}`. A value it cannot show is never shown as the
  default: a `bosun.env` that cannot be read is `readable: false` with its `error`, and every setting's `value` is
  `null` and `valid` false. One the shell cannot load (it does not parse, or stops before its end) is `readable:
  true` with `error` saying why bosun cannot load it (bosun then runs on none of it), and each setting shows what the
  file assigns, as written. `set` prints `{"contract": 1, "changed": {KEY: [before, after]}, "notes": [...]}`
  (`changed` names `BOSUN_LEARN_AT` too when it moved along, and is empty when `bosun.env` said so already), or
  `{"contract": 1, "error": "..."}` when it refused or failed, the reason on stderr too. Exit 0 done, 1 refused or
  failed, 2 a value or key it does not take.

</details>

### The wake without a password

The phone and the menu bar app run `bosun settings set` with no terminal, so on their own they cannot type your
password to move the Mac's wake. Once, in Terminal:

```sh
bosun settings allow-wake          # asks for your password once
bosun settings allow-wake --off    # takes it back
```

It puts two files in place, both root's, and checks them:

- **The wake helper**, `/Library/PrivilegedHelperTools/bosun-wake` (from `templates/bosun-wake`; the folder is
  made, root's, where it is not there yet): a short script
  that runs only `/usr/bin/pmset repeat wakeorpoweron <days> <HH:MM:00>`. It refuses anything else: days other
  than one to seven of `MTWRFSU`, each at most once; a time other than 24-hour `HH:MM:00`; any other argument.
  `--check` says the command and runs nothing.
- **A sudoers rule**, `/etc/sudoers.d/bosun-wake`, that lets you, and only you (by your user id), run exactly that
  script as root with no password. It is written beside its place under a name sudo skips, checked with `visudo
  -cf`, and only then renamed into place.

`allow-wake` refuses where someone other than root could change either folder, refuses to run as root, and after
putting them in place forgets your typed password (`sudo -k`) and checks that `sudo -n` runs the helper. Run it
again after an update that changes the helper: `bosun doctor` says when the helper is not this bosun's, is half
there, or is not safe, and once it is all in place, says so. `--off` removes the rule, then the helper, and moving
the wake needs your password again; `bosun uninstall` removes both too.

What it allows: any program running as you can move or replace the Mac's one repeating wake, at any days and
minute, with no password (pmset keeps one repeating wake, so that may replace another app's), and nothing else.
See [SECURITY.md](../SECURITY.md) for the reasoning.
