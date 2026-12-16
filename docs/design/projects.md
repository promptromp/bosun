# Design note: projects, and repo windows on any mix of agents

Status: a plan, written 2026-12-06 for `task:2026-12-06/m78hs0`, approved the same day with every decision as
recommended, and the live-run budget (15) set the same day. Stages A0, A1 and B1 are built; each stage is its
own pull request, handed out through the orchestrator.

Read first: [Agents](harnesses.md), [Antigravity windows](antigravity.md),
[Resuming only bosun's own conversations](own-conversations.md), [Workstreams](workstreams.md),
[Ontology](knowledge.md), [the phone app](phone.md), [its Waiting screen](phone-waiting.md) and
[the phone relay](phone-relay.md).

## What was asked

1. A first stage that brings a repo outside today's repo mask under bosun as a Codex window that **resumes a Codex
   conversation started by hand**.
2. Repo windows on any mix of Claude Code, Codex and `agy` at once. The orchestrator stays on Claude Code. Next after
   the Codex window: a repo an `agy` session runs outside bosun.
3. **Project** as a first-class type: one or more repos each, made for new work when none matches, with ledger items,
   ontology facts and learnings aware of it, and its relation to workstreams stated.
4. What replaces or extends `BOSUN_REPO_MASK`, as part of the Project model.
5. The iPhone app: the project and the agent on cards, the Live Activity and notifications; History with a search bar
   and grouped by project.
6. A staged plan, one pull request per stage, with QA, migration and the decisions left to you.

## How mature mixed windows are today

Plainly: **Claude Code and Codex windows side by side work at the launch, status, send and refresh layer. That was
last proven with the real Codex on 2026-11-11, and the only Codex version a pull request names is 0.166.0, eight
releases behind the one installed here. `agy` is a preview that has never passed its live suite. Above that layer
(task wording, waiting, the phone, learning) the other two agents get less, and taking over a conversation bosun did
not start is not built for any agent.**

| | Claude Code | Codex | `agy` |
|---|---|---|---|
| Last whole live run in the Mac VM | 119 of 121 on 2.1.336 (#116, 2026-12-05; both failures the suite's own) | 96 of 96 (#36, 2026-11-11); the only version a PR states is 0.166.0 (#12) | never passed (#37 merged it as a preview) |
| Other evidence with the real agent | `--only windows` 37/0 (#112), `--only phone-answer` 46/0 (#129) | none since 2026-11-11 | a discovery run of 1.5.5 in the VM, hand-run sessions of 1.5.13 (#104) |
| Built since, against the stand-in only | an update from an older bosun (#112) | the worktrees writable root (#89), plugins off (#91), asks on the phone (#114), the direct-ask rule (#162) | all of bosun's windows end to end, the plugin installed by launch, the dialog stamps (#157) |
| Installed here / minimum bosun checks | 2.1.337 / 2.1.283 | 0.174.0 / 0.166.0 | 1.5.25 / 1.5.5 |

What the code shows (file and line references are in the task's working notes; the main ones are named here):

- **Works for all three:** a window's agent from `harness:` in `sessions.yml` (`window_specs`), preflight and doctor
  for every agent in use, the launch flow, `bosun sessions`, `bosun send` (each agent's `Screen`), refresh and an
  update's restart on the agent a window was launched on, connectors per agent.
- **No test runs them together.** The smoke suite has one dry run with a Codex and a Claude Code window in one
  `sessions.yml`; the Docker first day and the live suite run a Claude Code orchestrator with every repo window on
  *one* other agent. Nothing starts Claude Code, Codex and `agy` windows at once.
- **Task and policy wording assume Claude Code.** `orchestrator/tasks/_common.md` names Claude Code's tools (subagents,
  the Monitor tool, `SendMessage`), `orchestrator/policy.md` calls a window a target when its state starts with
  `claude:` or `codex:` (so not `agy:`), and `orchestrator/repo-window.md` reaches Codex and `agy` only with their
  first task.
- **On `agy`, tasks ask for commands its allowlist does not pass:** `git worktree`, `gh pr ready`, and the update's
  `bosun update note` with a here-document. What `agy` does then is unverified.
- **Codex never reads as `waiting`,** so the watchdog, the menu bar and the phone never hear of a Codex question.
  (Since 2026-12-16 a window bosun launched does, at its approvals and questions: `docs/design/prompt-answers.md`.)
  `agy` waits are reported as "asks something at the Mac"; only Claude Code's prompts can be answered from the phone.
  (`docs/design/phone-relay.md` says Codex and `agy` "have readers only"; the code has no reader for either.)
- **Events differ in when.** What I type in a window becomes an event at Return on Claude Code, at the end of the
  turn on Codex (so a long turn's prompt is known late, and Codex lists every prompt of the conversation each time),
  and at the turn's first hook on `agy`.
- **Hooks and the guard.** The guard is the orchestrator's hook, so it stays Claude Code's. A Codex window is held
  by Codex's sandbox and its reviewer, with `notify` as bosun's only hook; an `agy` window by the allowlist in
  bosun's plugin. `ledger approve` and a quote of my words for `kg` are refused from a Codex or `agy` session
  (`Profile.verifies_quotes`): only a Claude Code session's prompts can be checked as mine.
- **Claude Code only:** rules at launch, per-task model and effort on a running window, learning, Impact,
  `spend-limit`, `context-size`, `no-credit`, `bosun resolve`, autocompact.
- **`bosun init` sets one agent for all repo windows** (`Answers.harness`); a per-window agent is a hand edit.
- **Codex's session files may have moved on.** bosun knows a person's Codex session by `source: cli` in its first
  line. No terminal session on this Mac has that (see Part 1). Whether the sessions bosun itself starts on 0.174
  still do is unknown until a live run.
- **Adopting a conversation:** `adopt` and `keep` do nothing on Codex and `agy`, and no command or key says "this
  window's conversation is session X" for any agent. (Since built: `bosun adopt`, A2 for Claude Code and Codex, B5
  for `agy`.)

## Goals, non-goals, anti-goals

Goals: the first Codex window resumes the conversation named and is a window like any other (status, send, hand-over,
report, update); any mix of the three agents is tested as a mix; a project is one thing the ledger, the ontology,
learning, the console and the phone all name the same way; a new project's repo needs no edit of `bosun.env`.

Non-goals: the orchestrator on another agent; answering Codex or `agy` prompts from the phone (a later stage);
projects that share one repo by path; syncing History from the ledger.

Anti-goals: a window that starts blank under an adopted name; two processes writing one conversation; the
orchestrator widening where bosun works without your own yes; an item counted in two projects; a phone build that
cannot open because a record lacks a project.

## Part 1: the first Codex window (the PoC)

### What exists, and what stops it

`bosun launch` resumes a Codex conversation only from bosun's own table, `codex-sessions.json` in the state folder:
`{"<window>": {"id", "cwd", "prompts"}}`, written by bosun's turn-end hook for conversations bosun started
(`codex_state.resolve`, `remember`). There is no way to put a conversation there by hand that bosun supports.

Writing the entry by hand would start `codex resume <id>` in the window, and by the code the window would then be
one bosun cannot use, because of what the conversation's own file says. Read on this Mac (metadata only):

- Its first line says `source: "vscode"`, `originator: "codex-tui"`, `thread_source: "user"`. Every terminal
  session on this Mac says the same, and none says `cli`. **Why is not established:** Codex's shared background
  server, which runs here, is the likely cause, and a change in Codex since 0.166 is the other (A0, item 1).
- `lib/codex_state.py` took a session for a person's only when `source == "cli"` (`TERMINAL_SOURCE`), which is what
  Codex 0.166.0 wrote under `--no-daemon` in the VM. That one test fed `record`, `registered`, `running`,
  `live_pid`, `is_terminal_session` and `turn_report`. (Stage A1 changed it: a `vscode` session with a `user` thread
  is a person's too.)
- So for this conversation, if a resume goes on writing the same file with the same first line (A0, item 2):
  `bosun sessions` shows no agent; `bosun send` and `bosun delegate` stop at "window is not running an agent"; every
  turn's report is logged as "one of Codex's helpers" and dropped, so no events and no table upkeep; the refusal of
  a second copy cannot see it; `bosun refresh` says "relaunch (not running)" and then leaves the pane alone because
  it runs a command (`relaunch_in_window`), so nothing is killed (since 2026-12-08 it says the window is still
  starting, as its launch runs, and leaves it alone without counting a failure). Degraded to useless, not dangerous.
- The same test makes `bosun init` count no Codex prompts on a Mac whose Codex runs through the server
  (`prompt_history`).

If A0 shows that 0.174 writes `vscode` under `--no-daemon` too, bosun's own Codex windows are affected as well, and
A1 is a fix, not only a step towards adoption.

**The mask is not what stops the window.** No launch, start or refresh asks it, and Codex already trusts the folder.
The mask decides what is tracked: without the repo in it the ledger refuses the `mypr:` item of the window's first
pull request, and `bosun my-prs` and the review watcher leave the repo out. So it is needed before the window's
first pull request, not before its first start.

So the smallest correct path is one live check and two small pull requests, then your steps.

### Stage A0: what Codex 0.174 does (live, no product change)

A new paid part of `tests/sandbox/live.sh` (`tests/sandbox.sh mac live codex --only adopt-facts`), which only records
facts, with real Codex in the VM. It must settle, before any command touches a real conversation:

1. What `source`, `thread_source` and `originator` a new `--no-daemon` session records on 0.174, and what the
   reviewer's and a subagent's files record. (This also re-checks bosun's own Codex windows, last live on 0.166.0.)
2. A session started through the server, then closed: does `codex resume --no-daemon <id>` append to the same file,
   is the first line unchanged, does the process hold the file before and after its first prompt (`lsof`), does
   `notify` fire with the same `thread-id`, and does `input-messages` still list every prompt of the conversation?
3. Whether the server, still running, keeps such a conversation loaded, what happens when both write, and which
   command makes it let go.
4. Whether the flags of a resume (`--approve-for-me`, the writable roots, the model and the effort) replace the
   settings the conversation was last run with. The session file records `thread_settings_applied` events, so a
   conversation last run with full access might keep it; then bosun's sandbox would silently not apply.
5. `codex fork --no-daemon <id>`: the new id, its file's first line, and what it carries over.
6. Whether 0.174 moves or rewrites an older session file when it resumes it (`codex migrate-rollouts` exists, and
   "paginated thread history" is under development).
7. The screens of a question and of the trust prompt on 0.174, kept as fixtures (stage B3 reads them).

QA: the run is the QA; about 30 to 45 minutes and about a dollar (an estimate; check at twice that). Its facts go in
`docs/design/harnesses.md` and the note at the top of `lib/codex_state.py`, and the stand-in
(`tests/sandbox/codex-stand-in`) learns each one.

### Stage A1: recognising a person's Codex session, by what A0 found

**Done (2026-12-06).** What was built, and where it departs from what was expected:

- The rule is `persons_conversation` in `lib/codex_state.py`: `thread_source == "user"` and `source` either `cli`
  or `vscode`, or `source == "cli"` in a file with no `thread_source`. "`thread_source == "user"`" alone, as
  expected below, would have taken `codex exec`'s sessions too: A0 recorded `exec` with `thread_source` `user`.
- `main_rollout` (and through it `record`, `registered`, `running`, `live_pid`), the turn-end report and
  `prompt_history` go through it. `is_terminal_session` is gone.
- The question is every agent's, not Codex's: `whose_conversation` in `Agent` (`lib/agent_state.py`), answered by
  each agent's module, Claude Code's from its transcripts' `entrypoint` and `isSidechain`, and `agy`'s as
  unsupported for now. A2 asks the table ([Agents](harnesses.md#whose-a-session-is)).
- The minimum Codex version stays 0.166.0: A0 found that its files read the same.
- QA as planned: unit tests over the recorded first lines (`tests/fixtures/codex/first-lines/`; the `vscode` line
  and the line with neither field are made from a recorded one, since A0 recorded neither), the smoke sections
  `codex-launch` and `three-agents` with the stand-in holding its reviewer's file open and a subagent reporting,
  and `tests/sandbox.sh mac live codex` on 0.174.
- The live run (2026-12-06, whole, `gpt-6-luna`): 57 passed, 41 failed. Every failure had one of two causes, both
  0.174.0 facts outside A1's rule, and none was the rule itself:
  - 0.174.0 draws the input box between two rules, with its status lines right under the lower one. bosun read
    those lines as unsent text, so `bosun send` never pasted into the repo window: the windows, hand-over and
    update parts. Fixed here: the box ends at the rule (`codex_typed_text`, harnesses.md, "Screens").
  - Switching off a trusted repo's own MCP server stopped the window ("invalid transport"): the connectors part.
    Fixed in its own pull request, stacked on this one.
  - A second run of the windows, connectors and off-again parts, on both fixes, passed 70 of 72. The two failures
    were checks that read wrong (0.174's `/mcp` words for a plugin's server, and a partial run's ledger with no
    item), fixed in the stacked pull request.
  - A third, whole run on both fixes (the stacked pull request's tree) passed 89 of 98. The windows, connectors
    and off-again parts passed, both check fixes included. All 9 failures had one cause: in the VM, the Codex
    repo window's shell tool timed out before opening a session ("the shell tool repeatedly timed out"), so
    the hand-over (no branch, no report) and the update's Codex parts (no `sleep 300`, no `bosun update
    note`) could not run a command. Why is open (task:2026-12-06/4x6ah4); A1's rule was not the cause.

What was planned:

`lib/codex_state.py`: one function says whether a session file is a person's terminal conversation, by what A0 found
(expected: `thread_source == "user"`, or `source == "cli"` for older files; never a subagent's or the reviewer's).
Every caller of `main_rollout` goes through it. The minimum Codex version in `lib/harnesses/codex.sh` rises if A0
shows 0.166 and 0.174 differ in a way bosun cannot serve both.

QA: unit tests over recorded first lines (`cli`; `vscode` with `thread_source: user`; a subagent's; the reviewer's;
one with neither field) in `tests/unit/test_codex_state.py`; the smoke suite's Codex sections with the stand-in
writing the 0.174 shape; then `tests/sandbox.sh mac live codex` whole on 0.174, the first since 2026-11-11.

### Stage A2: `bosun adopt`

**Done (2026-12-06)** against the stand-ins: `libexec/bosun-adopt`, `lib/adopt.py`, `lib/adoption.py` and
`lib/sessions_file.py`, guide in [commands](../commands.md#adopting-a-conversation-of-yours). Where it went beyond or
away from the design below:

- **`--add` writes the window's entry itself**, in the same run and after the claim, instead of printing it for you
  to paste: a backup first, and only when the file read back with Ruby's YAML (as bosun reads it) is what it was plus
  that one entry; a list in flow style, an alias or tabs are refused with the file left as it is. A write that fails
  takes the claim back. `--forget` takes the entry out again while it is as written. So "adopt first, then add the
  window" still holds, with no hand edit between.
- **The mark is a record of its own**, `adopted.json`, not a field in the agents' tables: those are rewritten whole
  by every turn-end hook, and by older versions that would drop a field they did not know. It is written before the
  agent's table (a claim that fails takes it back), only when it changes, durably, and never over a file it cannot
  read. Codex's table now has a lock (`codex-sessions.lock`) that `claim`, `unclaim` and `restore` wait for and
  refuse without; the turn-end hook's `remember` waits two seconds and, when it stays taken, says so and writes as
  before, since a turn's end must never fail.
- **One window per conversation**: an id another name has on record, in its agent's table or `adopted.json`, is
  refused.
- **`--forget` undoes what it did**: `--replace` keeps what it put aside in the adoption (the table's entry, Codex's
  `prompts` with it, and the adoption it replaced), which `--forget` puts back, its undo line then saying
  `--replace`. Claude Code's `unclaim` leaves `{"forgotten": <id>}` under the name, so that the launch's older
  `adopt` (bosun's SessionStart signals, the transcript titled with the window's name) never takes a forgotten
  conversation back; the launch records the window's next conversation over it.
- **Refused while the window is open in bosun's session**, not only with `--replace` while its agent runs: a running
  window's next turn end would write over the claim.
- **`agy`** (B5) tells whose a conversation is, and its folder, from its own index,
  `~/.gemini/antigravity-cli/conversation_summaries.db`, read read-only (see [Antigravity windows](antigravity.md)),
  and claims it in `agy-sessions.json`.
- **The preflight is `--dry-run`**, a line per check (whose, held, folder and origin, the agent installed and logged
  in, the mask with the `bosun settings set` that widens it, what the window has on record), and `bosun doctor` says
  an adopted window's state: adopted, its adoption prompt still to send, a conversation that no longer resolves
  (fail), the mask, and an adoption whose window is not in `sessions.yml`.
- QA: unit tests per agent (a sparse 300 MB session file read at its first line), the smoke section `adopt` (the
  Codex stand-in: the refusals, the preflight, the mask set, `--add` with its backup, a flow-style refusal, the
  window resumed with the adoption prompt and no new conversation, a lost one refused, `--forget`), and the VM part
  `run/adopt` (the same steps on a real Mac with the stand-in). The paid `mac live codex --only adopt` is not run yet.

A command, for every agent: `bosun adopt <window> <conversation id> [--harness <agent>] [--dry-run] [--replace]`, and
`bosun adopt --forget <window>`. It records a conversation that bosun did not start as a window's, and starts
nothing. It is the explicit other half of [own conversations](own-conversations.md): a window never takes a
conversation by its title, and takes one by its id only when you say so.

**Adopt first, then add the window.** For a window that is not in `sessions.yml` yet, `--harness` says the agent, the
folder is the conversation's own, and the command prints the entry to add. That order leaves no moment at which the
window is in the list with no conversation on record, which is when a start, a morning run or an update would give
it a new, blank one. For a window already in the list, the agent is the list's and the folder must match.

It refuses, each with one line that says what to do:

- an agent that is not installed, or a window whose agent in the list is another;
- an id the agent has no conversation for, or one that is a helper's, a subagent's or a reviewer's;
- a conversation whose folder is not the window's (real paths compared), or is no git repository;
- a conversation some process holds (the pid named: "close it there first");
- a window that already has a conversation on record, without `--replace`; and with it, while that window's agent
  runs.

It holds the `windows` lock, so no start or refresh runs beside it. Per agent, a new function of `Agent`
(`claim`): Claude Code writes `claude-sessions.json`; Codex writes `codex-sessions.json` **without `prompts`**, so
that the first turn's report takes only its last prompt for new (`new_prompts`), never the conversation's old
prompts as things you just said; `agy` writes `agy-sessions.json` after checking the conversation's file, and
refuses while any `agy` runs in that folder, since its `live` sees only processes bosun started.

Two things the launch does differently for an entry marked as adopted (the mark stays, through Codex's `remember`
too):

- **It never starts a blank conversation under that name.** Today a record that does not resolve (the folder in
  `sessions.yml` differs, the agent's file is gone) means "none yet", and the launch starts a new conversation and
  the table forgets the old one. For an adopted entry it refuses instead, with the reason in the window's error
  file, until you `--replace` or `--forget` it.
- **Its first start sends an adoption prompt, not the drain prompt.** Today a window that `bosun refresh` creates is
  resumed with the drain prompt ("if work in this session was cut off, resume it and finish"), which to a
  conversation that has never heard of bosun is an invitation to pick up something old. The adoption prompt says
  that bosun now runs the conversation in this window, that nothing is asked yet and nothing earlier is to be
  resumed, and asks for one line back. On an agent with no system prompt it carries the repo-window rules too (B2).
  The reply also proves the window end to end: the turn's report arrives, and the table is kept.

Alternative considered: a `resume:` key on the `sessions.yml` entry, used when the window has no conversation on
record. One edit and no order to get wrong, but its refusals would surface at launch, in a pane, with no dry run,
and the key would sit in the file meaning nothing after its first use. The command is recommended.

QA: unit tests per agent for each refusal and the entry written; a smoke section `adopt` with the stand-ins (adopt,
add the window, `bosun refresh` resumes that id with the adoption prompt; a second copy is refused; a changed folder
is refused, not started blank; no old prompt becomes an event with events on); in the VM, `mac live codex --only
adopt`: a session made through the server, adopted, resumed, handed a task, its report read. Docs:
`docs/commands.md`, `docs/day.md` ("How sessions are resumed"), `harnesses.md`, `own-conversations.md`, `bin/bosun`'s
usage.

### Stage A3: the window goes live (your steps, tier 2)

In order, every step a bosun command that prints what it changed and how to undo it, so none is a hand edit:
close the conversation where it is open; the preflight; the mask through `bosun settings set` if the preflight says
it leaves the repo out (for tracking; the window starts without it); `bosun adopt --add`, which records the
conversation and writes the window's entry; then `bosun refresh <window>`, which creates the window and resumes the
conversation with the adoption prompt. With placeholders (one install's own values stay out of the repo):

```sh
# 0. Close the conversation wherever it is open (in its Codex terminal or editor: /quit). The preflight names any
#    process that still holds its file.

# 1. The preflight: reads only. Whose it is, held or not, its folder and origin, whether Codex trusts the folder,
#    Codex logged in, the mask, the entry. A folder Codex does not trust would leave the window at the trust screen:
#    the preflight then prints the bosun trust line, to run after step 3 (bosun trust trusts a folder the mask
#    covers, for the agents sessions.yml names).
bosun adopt my-synth <conversation id> --harness codex --add --dry-run

# 2. The mask, if the preflight says it leaves the repo out (it prints this line with your current value).
bosun settings set 'BOSUN_REPO_MASK=my-org my-user/my-synth'
#    undo: the line it prints, bosun settings set BOSUN_REPO_MASK=<the value before>

# 3. TIER 2 FROM HERE. Record the conversation as the window's and add the window to sessions.yml (a backup first;
#    --model / --effort add those lines; without them Codex's own default and BOSUN_EFFORT).
bosun adopt my-synth <conversation id> --harness codex --add
#    undo: bosun adopt --forget my-synth (with my-synth closed: it takes the record and the sessions.yml entry back,
#    and prints the bosun adopt line that adopts the conversation again)
#    Then, only if the preflight said Codex does not trust the folder, the bosun trust line it printed (with --any
#    when step 2 was skipped). It trusts the folder for every agent sessions.yml names, Claude Code too.
#    (undo: bosun trust --revoke ~/Development/my-synth)

# 4. Read-only checks.
bosun doctor                             # my-synth: its conversation <id> was adopted; its next start sends ...
bosun launch --fingerprint my-synth      # exits 4 with the reason if a launch would be refused
bosun refresh --dry-run my-synth         # expect: create the missing window

# 5. Start the window now. It resumes the conversation with the adoption prompt (one turn, one line back).
bosun refresh my-synth

# 6. Check it.
bosun sessions                           # my-synth: codex, idle, the adopted session id
bosun send --no-item my-synth "Reply with one line: which branch are you on?"
```

Then one small real task through the orchestrator, and its report read from the ledger. To take it out again:
`/quit` in the window and close it, then `bosun adopt --forget my-synth`, which takes the entry out of
`sessions.yml` too while it is as `--add` wrote it; the conversation is still Codex's own and resumes by hand as
before. An `agy` window (B5) is the same with
`--harness agy` and the id from `agy conversations list` (or `/resume` inside `agy`), once `agy` has quit: adopt
refuses a conversation an `agy` holds open.

**Tier 2 begins at the `sessions.yml` entry (`adopt --add`), not at the refresh.** Once the window is in the list, the next start,
morning run or update creates it whether or not anyone runs `bosun refresh`. So the sandbox, the connectors and the
model (decisions 2 and 3) are settled before that edit.

**What changes for the conversation once bosun runs it** (each a decision below):

- **Its sandbox.** bosun starts Codex with `--no-daemon --approve-for-me`: the workspace sandbox, the repo's `.git`,
  the worktrees folder and bosun's state as writable roots, network on, and Codex's automatic reviewer deciding what
  may go past. `BOSUN_CODEX_FLAGS` is one value for every Codex window; `sessions.yml` has no flags per window.
- **Its connectors.** A repo window reaches no MCP server by default (`BOSUN_CONNECTORS=""`), so every server in
  Codex's own configuration is switched off for this window, with all plugins and ChatGPT's connectors. A window's
  `connectors:` list names the ones it keeps; naming a plugin's server keeps every plugin.
- **Its model and effort.** Codex's own default model, unless the entry says `model:` or `BOSUN_CODEX_MODEL` is
  set; and `BOSUN_EFFORT`, or the entry's `effort:`, as Codex's reasoning effort. Whether a resume without `--model`
  keeps the model the conversation last used is A0's item 4.
  Once the window is listed, `bosun window set <window> --model <model>` changes the entry's `model:` (and
  `--effort` its `effort:`), after a backup, keeping `adopted.json`'s copy of the entry in step; `bosun refresh
  <window>` applies it.
- **Its `notify`.** bosun passes its own; a `notify` of yours in Codex's configuration does not run in this window.
- **bosun's prompts.** The drain prompt whenever bosun creates the window (a start after a stop, a quit or a
  restart of the Mac) and whenever a restart finds it holding a task not yet done; an update's prompts; and tasks
  with their rules. A window that stays up idle overnight gets none.
- **Its size.** Nothing: bosun reads the file from its end. `BOSUN_FRESH_CONVERSATIONS` is off by default; if it
  were on, an idle window past `BOSUN_FRESH_CONTEXT_TOKENS` would be given a fresh conversation, which would end the
  adoption quietly. An adopted window is left out of that until you say otherwise (part of A2).
- **Where you work in it.** In its bosun window (`bosun attach <window>`). Opening it with plain `codex resume`
  elsewhere while the window runs is the two-writers case A0 looks at.

## Part 2: any mix of agents

What must change for a mix to be dependable, as stages. The inventory is the section "How mature" above.

**B1. The three together, in the tests.** A smoke section with a Claude Code, a Codex and an `agy` stand-in in one
`sessions.yml`: start, `sessions --json`, send to each, a hand-over and its report from each, refresh, an update's
restart of each. The same day in the Docker sandbox (`tests/sandbox/fresh_user.sh`). Tests first, since they will say
what else is broken; fixes it finds are in the same pull request when small, their own when not.

**B2. Wording that fits the agent.** The Claude Code lines of `orchestrator/tasks/_common.md` move to a file per
agent that `Profile` names (its equivalents for Codex and `agy` beside it), and `lib/delegate.py` appends the one for
the target window's agent. `orchestrator/policy.md` calls a target "a window where an agent runs", whatever the
agent. The repo-window rules go to an agent with no system prompt at the first prompt of *each new conversation*
(`first_prompt` in `lib/launch/<harness>.sh`), not only with its first task. QA: unit tests on the rendered task per
agent and `tests/unit/test_task_table.py`; the free-text cases that touch the policy's target rule
(`tests/llm/free_text.py --only ...`) with a case for an `agy:` window; a live hand-over on Codex. There is no eval
yet for how Codex or `agy` follow a task's rules; that is listed under "Later".

**B3. Codex `waiting`.** While a Codex window reads busy, its status path asks the profile's `Screen.question` (which
`bosun send` already uses) and reports `waiting`, as `agy`'s does. The watchdog, the menu bar and the phone then show
it, as "asks something at the Mac". QA: unit tests over the screens A0 recorded; the smoke suite's stand-in at a
question; one live check.

**B4. `agy` out of preview.** Its live run in the VM (`tests/sandbox.sh mac live agy`), signed in with an API key
rather than a person; then what a read of `agy`'s changelog on 2026-12-04 pointed at, each to be confirmed in that
run before it is acted on: a newer minimum version (a fix to resuming the wrong conversation), and hooks that may
now fire in subagents, which would have to be filtered so that one cannot rename a window or overwrite its status;
and a decision per command a task needs that the allowlist refuses (`git worktree`, `gh pr ready`, the update's
note): pass it, or word the task so `agy` does not need it. Two pull requests: the facts, then the allowlist.
Done ahead of the run, from 1.5.30 on a Mac (2026-12-14) and its changelog: the hooks go by the conversation a
subagent serves, and a skill's own files in `~/.agents/skills/` no longer keep every window from starting. Built
(2026-12-14) for the key: `agy` runs on a Gemini API key with `modelProvider` `gemini` in its settings (its
changelog), which the live run takes from the Keychain as `bosun-sandbox-gemini`, and bosun takes for a login and
starts without `--remote-control`, which `agy` refuses on a key; the run itself waits for a key.

**B5. The `agy` window goes live** (your steps, tier 2): as A3, with `bosun adopt <window> <conversation id>
--harness agy`, the id from `agy conversations list`. Built: whose and the folder from `agy`'s index, the
holders by `lsof`, the claim in `agy-sessions.json`, and the smoke section `adopt-agy`. bosun's plugin is installed into `agy` at the first launch,
and `agy` loads it in every session on the Mac, bosun's or not; what it does in a session of your own is in
[Antigravity windows](antigravity.md).

**B6. `bosun init` asks an agent per repo** when more than one is ready, writes `harness:` per window, and trusts
each folder for the agent that runs there. `bosun trust` does the same: today it asks every agent in use about
every folder, so with a mix it marks a Codex window's folder as trusted by Claude Code too, and `--check` fails
until it has.

**Later, each its own design:** answering Codex and `agy` prompts from the phone (`Profile.asks`); learning and
Impact from their transcripts (`learn_digest.Harness`); flags per window; Codex's hooks in place of `notify` (the
same changelog read suggested `notify` is on its way out; unconfirmed); an effort per agent; an eval of task rules
on the real Codex and `agy`.

## Part 3: Project

### What a project is

A **project** is something I work on that lasts: a name, the repos it lives in (none yet, one, or several), and on
each Mac the windows that work on it. `bosun` is one; a synthesizer in its own repo is another.

| | Project | Workstream | Ontology area |
|---|---|---|---|
| Lasts | until archived | a while (`started`, `ended`, `target`) | as long as the product |
| Says | where work lives and who works on it | which effort an item serves | what is true about a part of the product |
| An item has | exactly one, or none | at most one | any number of facts |
| Found by | its repo, first | where it came from, first | the fact's subject |

### Projects and workstreams: layer, merge or replace

1. **Layer (recommended).** A project is its own kind. An item resolves to one project and, separately, to at most
   one workstream. A workstream may sit inside one project or span several.
2. **Merge:** a project as a top-level workstream. It reuses `part_of`, the rules file and the console's filter. But
   a workstream is time-bound by definition, with lint for one past its target; `MAX_WORKSTREAM_DEPTH` is 2, and
   project over umbrella over workstream needs 3; an item has one `part_of`, so it could not be in a project and in
   a workstream; and an item with no link of its own takes its workstream from where it came from before any rule
   by repo is asked, so a task for repo B spawned from repo A's item would land in A's project.
3. **Replace:** projects instead of workstreams. It loses the effort that spans repos and ends, which the stand-up
   summary, the epic link and the Monday drafts are built on.

Layered, the two axes answer different questions and neither changes the other: workstreams keep their kind, their
links, their rules and their depth.

### Data model

- **Kind `project`**, id `proj:<slug>`. States: `proposed` (initial), `active`, `paused`, `archived` (terminal, can
  be reopened). Never pruned. Fields, by the names workstreams already use so the ledger's field table stays as it
  is: `repos` (a list of `owner/repo`; a repo is in at most one project, and a second claim is refused), `aliases`,
  `area` (an ontology entity id, by default `project/<slug>`).
- **Relation `in_project`** (inverse `has_work`, its own family, one per item). For a work item it is the explicit
  tie, needed only when the item names no repo. A workstream takes it too, when it sits inside one project.
- **Windows stay configuration.** A `sessions.yml` entry belongs to the project that owns its folder's `origin`
  repo. An optional `project:` key says so for a folder with no remote yet. Folders and agents differ per Mac, so
  they are not in the ledger.
- **A word already in use:** a ticket's `fields.project` is its tracker's project key, and
  `BOSUN_TICKET_OWNED_PROJECTS` lists those. Neither is renamed (that would be a format migration for a word); the
  docs say "tracker project" for them, and no item gets a field called `project` for this.

One repo per project is today's case. Several repos per project works from the start (several windows, one
project). Two projects in one repo, split by path, is left out; `repos` entries could take a path later.

### Resolution (computed on read, never copied)

An item's project is the first of these that gives one:

1. **explicit:** its own `in_project` link;
2. **repo:** a repo of the item (its id, its `repo` field, a GitHub link: `workstreams.item_repos`, as today) that
   an active or paused project lists. Repos of two projects: unassigned, with both named;
3. **inherited:** the project of where it came from (the same lineage walk as workstreams), reached only by an item
   with no repo of its own;
4. **workstream:** its workstream's `in_project`;
5. **unassigned:** shown everywhere, never hidden.

Repo comes before lineage, the opposite of workstreams, because a project is where the work is: a task for repo B
that came out of repo A's review belongs to B. `ledger show` prints `derived.project` with its basis; `ledger list
--project <p|unassigned>` filters; lint reports an explicit tie that differs from the item's repo, and a repo two
projects claim.

### Scope: what replaces the repo mask

The mask does two jobs today, in these places:

| Job | Where | Outside the mask |
|---|---|---|
| What is tracked | `ledger.check_repo_mask`: new `review:`, `mypr:` and `ghissue:` items and tickets; `bosun my-prs`; the repo list in `bosun context` | refused, or left out |
| Where bosun may set work up | `bosun trust`, and through it `send --new` and `--start` (`BOSUN_TRUST_MASKED_REPOS`) | not trusted without `--any` |

A task's `repo` field is free text that nothing checks, and `--window` to an existing window is tier 1 whatever its
repo.

Options:

1. **A longer list.** `BOSUN_REPO_MASK` already takes owners and `owner/repo` entries across owners. Works today,
   and the PoC uses it. Every project then costs an edit of `bosun.env`, and the list says nothing a project does
   not already say.
2. **Scope from projects only.** One source. But an owner-wide entry ("everything in my organization", repos with
   no window) has no home, and an empty mask, which means every repository, cannot be kept.
3. **Projects' repos plus the mask (recommended).** A repo is in scope when an **active or paused project lists
   it**, or it **matches `BOSUN_REPO_MASK`**. The mask keeps its name, syntax and meaning (empty: every repository)
   and becomes "what else to track": owners I want whole. One pure function (`lib/scope.py`, over the mask and the
   projects' repos; `lib/repo_mask.py` stays the pattern match) replaces every call of the mask.
4. **Option 3 with the key renamed and empty meaning "nothing more".** Cleaner for a new install, which would then
   be held to its projects by default. It changes what an empty value means, so an update must write an explicit
   `*` for installs that relied on it. Worth doing once projects have settled; not in the first pass.

**Who may widen the scope.** With option 3 a project's `repos` are part of the boundary, and the orchestrator can
write the ledger. So: a project becomes `active`, and an active project gains a repo, only by your own yes: the
command run at a terminal (no agent session calls it: `calling_session`), or from a Claude Code session with a
quote of your words that passes the genuine-prompt test `ledger approve` and `kg` already use (a Codex or `agy`
session cannot pass it today, so from those a project stays `proposed`). Anything else makes or leaves the
project `proposed`, which is in no scope. This is the one new rule in code; whether a request means a new project
is the orchestrator's judgment, by its policy (below).

**How each user reads it:**

- **The ledger** refuses a `review:`, `mypr:`, `ghissue:` or ticket id outside the scope, and its message names
  both ways in: "add its repo to a project, or to BOSUN_REPO_MASK".
- **Trust for a hand-over** (`bosun trust`, `send --new|--start`) trusts a folder whose `origin` is in scope.
- **`bosun my-prs`**, review-watch and queue-watch filter by scope.
- **`bosun context`** prints the scope as it is made up, and lists projects with their repos, window, agent and
  status in place of "Repositories within the repo mask".
- **`bosun doctor`** names a mask entry that only repeats a project's repo, and says when the mask is empty.

**Migration for an install that sets the mask:** none. `bosun.env` is not touched, everything it tracked stays
tracked, and a project adds its repos. Nothing leaves scope at the update.

### A project for new work

Prompt-level, in `orchestrator/policy.md` and the chores, checked with free-text cases (`tests/llm/cases.py`), not
with pattern matching (the standing rule for a judgment of behaviour, ontology fact [f-eh78cx]):

- Work for a repo an active project lists: that project, silently.
- Work for a repo or a product no project lists, where I named the repo or folder myself: make the project with my
  words as its quote, and say so in one line.
- Named by someone else, or not obvious: a `proposed` project under "Needs your approval", and the work waits or
  goes ahead unassigned, as I say.
- A window for a new project is still tier 2, and an entry in `sessions.yml` is still mine to add; the orchestrator
  shows the exact entry.

### Ontology and learning

- **Ontology:** a built-in entity type `project` on the product axis, id `project/<slug>`, the same slug as the
  ledger's. It holds what is true of the project as a whole (rules, decisions, lessons). The repo list is **not**
  repeated as facts; a pack takes the repos from the ledger. `part_of` accepts a project as its object, for a
  feature or a service. Facts already about `repo/<name>` stay where they are. `delegate.pack_targets_of` adds the
  item's project between its repos and its `area`; `kg context --for proj:<slug>` gives the project's pack.
- **Learning:** the digest's windows carry their project, `orchestrator/learn.md` (its version raised) asks a
  finding that holds for one project to name it, and a `learn:` item for one gets an `in_project` link, so the
  report groups by project and a lesson becomes a fact about `project/<slug>`.

### Stages

**C1. The ledger.** The kind, the relation, resolution, `ledger project add|list|show|set-state|alias|add-repo|
remove-repo`, `list --project`, `show`'s `derived.project`, lint, the yes rule above; pure in `lib/projects.py`.
`RULES_VERSION` goes to 2 with its digest; `LEDGER_FORMAT` stays 1 if no field name is new (the two digest tests
say). QA: unit tests for every resolution rule, each conflict and each refusal; a smoke section; the corpus fixture
where a ledger step changes. Docs: `docs/ledger.md`, the item ids in `docs/orchestrator.md`.

**C2. Scope.** `lib/scope.py` and every call site in the table above. QA: unit tests for the pure function (the
mask alone, projects alone, both, empty mask, a `proposed` project counting for nothing) and for each caller; smoke
sections for trust, `my-prs` and the ledger's refusal. Docs: `docs/configuration.md`, `docs/permissions.md`.

**C3. Windows know their project.** `project:` in `sessions.yml`; `project` beside `harness` in `bosun sessions
--json` and in `bosun context`; `ledger project add --from-windows`, which makes a project per window whose repo
is already in scope (active) or not (proposed); a line in an update's summary and in doctor while a window has no
project. QA: unit and smoke; the contract fixtures if `status --json` grows a field.

**C4. The orchestrator's part.** The policy and chores wording above, and the hand-over target named by project.
QA: free-text cases: work for a known repo; "start a project for X in <folder>"; a project named in a Slack
message; an ambiguous one. Two runs each.

**C5. The console.** `project` on `/api/items` rows, `?project=`, stats per project, and the filter in the page
(which has none for workstreams either). QA: unit tests on the models, `tests/js_check.sh`.

**C6. The ontology.** The entity type, `part_of`'s object, the pack. QA: `tests/unit/test_knowledge_schema.py`,
the pack's tests, the rules-digest test if it trips (`KG_RULES_VERSION`).

**C7. Learning.** As above. QA: `tests/llm/learn_eval.py` with a planted finding that belongs to one project.

## Part 4: the iPhone app

### What the phone knows today

An ask carries its window's name and nothing else about where it came from: no agent, no repo, no ledger id (the
relay drops a proposal's `item`). The Mac's side already knows each window's agent (`phone_live._window`) and sends
only a per-Mac summary. A notification's title is the Mac and the window ("Home orchestrator"), and its thread is
per window. History is a file on the phone (`history.json`: 30 days, 500 entries, each `askId`, Mac, window, title,
time, outcome), grouped by day, with no search anywhere in the app; a request's text is gone from its History page
after 25 hours, which is the first item of [the next build](phone.md#the-next-build). The relay never deletes an
`Ask` record.

### Project and agent on every surface

**D1. What the Mac sends** (`lib/phone_report.py`): each ask and each `activity` entry gains `project` (the
project's title, cleaned and cut as a window's name is) and `agent` (the profile's display name). A window's ask
takes its window's project; a proposal takes its ledger item's. Both optional, `contract` stays 1, and the relay of
today ignores them. QA: unit tests for a Claude Code, a Codex and an `agy` window and for a proposal; the contract
fixtures (`tools/contract_samples.py`) written again.

**D2. The relay and the app.** How the two values travel is a decision (below): packed in `meta` as a new version,
which both pushes already carry, or as a new field on the `Ask` record beside it (recommended), which needs
your manual schema deploy in the CloudKit Console first: **a stop, before any relay that writes the field runs**,
and the relay drops the field and says so when a save is refused for it. Then:

- **Cards and rows** (`WaitingCard`, `RequestView`, the Working rows, History): one line, the project then the agent
  ("my-synth · Codex"), built in one place instead of today's three; the window's name only when a project has
  more than one window, the Mac's name only with more than one Mac. With no project, today's line.
- **The Lock Screen card and the Dynamic Island** (`CardState`): the same line in the header it has. No new row:
  the card is already taller than the Lock Screen allows at the largest text size.
- **Notifications:** the title leads with the project, in the spoken form the app uses (no "·"); the thread is the
  project's, so a window's asks and the orchestrator's proposals about one project stack together.

QA: codec tests over the shared fixtures, old and new shapes, and a record with neither value; UI tests in demo mode
(`DemoData` with three projects on three agents) for Waiting, the request page and the card; `phone/build.sh test`
and `uitest`; a TestFlight build and a check on the device, with the relay's `watch` open.

### History

**D3. History's own source.** History reads `Ask` records by time, a page at a time, beyond the 25 hours Waiting
needs, and keeps what it shows in its own store, so an entry keeps its text. Entries gain `project`, `window` and
`agent`, all optional. Decoding becomes lenient per entry: today one unknown outcome sets the whole file aside.
Bounds: a decision (below).

**D4. Search, and grouped by project.**

- **A search field at the top**, always shown. It filters as you type over **every entry in the store**, shown or
  not, by title, project, window, Mac and the answer's text, ignoring case and accents, every word having to match.
  A few thousand short entries filter in memory with no visible delay.
- **Grouped by project by default:** a section per project, the one with the latest entry first, "Other" last for
  entries with none (everything from before this build). Each shows its **5 most recent** and a row "Show 5 more",
  which adds five each time; the section's header carries its count.
- **While searching,** sections show every match, and the header the number of matches.
- "By day" stays, as the other choice of one control.

The grouping, the paging and the match are pure, in the shared codec package, and carry the tests. QA: codec tests
(order of sections, five then ten, a match in an entry not shown, "Other", accents); a new `HistoryUITests` in demo
mode with seven or more entries in one project and old ones; VoiceOver labels and the largest text size checked on
the Simulator; then the device.

## The plan in one table

Each stage is one pull request unless it says "your steps". "Unit" is the commit hook's selection; "smoke" is
`tests/smoke.sh --only <its sections>` while iterating and the pre-push selection after; live runs cost about a
dollar each.

| Stage | What | Needs | QA beyond unit |
|---|---|---|---|
| A0 | Codex 0.174 facts, live | - | the live part itself |
| A1 | Recognising a person's Codex session | A0 | smoke (Codex sections); `mac live codex` whole |
| A2 | `bosun adopt` (done 2026-12-06) | A1 | smoke `adopt`; VM `run/adopt`; `mac live codex --only adopt` |
| A3 | The Codex window goes live (your steps, tier 2) | A2 released, `bosun update` | the checklist in A3 |
| B1 | Three agents at once in smoke and Docker | - | smoke; `tests/sandbox.sh init` |
| B2 | Wording per agent; rules at each new conversation | B1 | free-text cases; a live Codex hand-over |
| B3 | Codex `waiting` from its screen | A0 | smoke; one live check |
| B4 | `agy` out of preview (two pull requests) | your API key for the VM | `mac live agy` |
| B5 | The `agy` window goes live (your steps, tier 2) | A2, B4 | as A3 |
| B6 | `bosun init`: an agent per repo | B1 | `tests/sandbox.sh init`; VM `run` parts it reaches |
| C1 | Ledger: kind, link, resolution, commands | - | smoke; corpus |
| C2 | Scope: projects' repos plus the mask | C1 | smoke (trust, my-prs, ledger) |
| C3 | Windows know their project | C2 | smoke; contract fixtures |
| C4 | Policy: a project for new work | C3 | free-text cases, two runs |
| C5 | Console: project filter and stats | C1 | `tests/js_check.sh` |
| C6 | Ontology: project entity and packs | C1 | - |
| C7 | Learning by project | C3, C6 | `learn_eval.py` |
| D1 | Mac report: project and agent | C3 (the agent alone: nothing) | contract fixtures |
| D2 | Relay and app: cards, Live Activity, notifications | D1; your CloudKit deploy first (decision 11) | codec tests; UI tests; TestFlight; device |
| D3 | History's own source | - | codec tests; UI tests |
| D4 | History: search and by project | D2, D3 | codec tests; `HistoryUITests`; device |

A sensible order: A0, A1, A2, A3; then C1, C2, C3 with B1 beside them; D1, D2; B2, B3; D3, D4; C4, C5; B4, B5; C6,
C7, B6. A0, B1, C1 and D3 depend on nothing and can start at once in separate worktrees.

Every stage is handed to a repo window through the orchestrator, the phone's stages too [f-gky9dm], and every
default it changes (a config key, a minimum version, the wording of a task) reaches an install through its pull
request and an update, never by a local edit [f-3tw1xm]. Every stage updates the docs it touches in its own pull
request, and `ROADMAP.md`. The Mac VM suites gain a check only where a stage touches what only a Mac shows: A2
(live), B6 and C3 (`run`), nothing in C1, C2, C5 to C7.

## Migration of what exists

- **`bosun.env`:** unchanged. The mask keeps working as it does.
- **The ledger:** no item is rewritten. An item's project is computed from its repo, so every existing item with a
  repo gains its project the moment the project exists; the rest read "unassigned" until tied or inherited.
  `RULES_VERSION` 2 is an addition (a kind and a relation), which needs no rebuild decision.
- **Windows:** `ledger project add --from-windows` once, at a terminal; the update's summary and doctor say so
  until it is done. No file of yours is edited.
- **Workstreams:** untouched. Lint suggests `in_project` for one whose repos are all one project's.
- **The ontology:** no fact moves. `project/<slug>` appears with its first fact.
- **The phone:** entries from before D3 have no project and show under "Other". The app is alpha with one user, so
  no older build is served; what must hold is that no record, old or odd, stops the app opening.
- **Codex windows bosun already runs:** A1 changes how a session is recognised, not how one is started, so nothing
  restarts for it.

## Risks

- **Codex moves under us.** Session files may move to a database and `notify` may go. A0 and A1 are also the
  fact refresh Codex has not had since 2026-11-11; one per Codex update should be a habit, not a stage.
- **Two writers on one conversation** (bosun's process and Codex's server, or a second terminal). A0 item 3
  decides whether `bosun adopt`'s check is enough or the docs must say more.
- **The sandbox that does not apply** (A0 item 4). If a resumed conversation keeps its old settings, the window
  must not start until bosun can tell, and A2 refuses instead.
- **The automatic reviewer and a build that writes outside the repo.** A project whose build installs or signs
  outside its folder will meet the reviewer on every run. See the flags decision.
- **A long conversation's `notify`.** Codex passes every prompt so far on the command line each turn. The
  conversation adopted first holds about 70 KB of them against a 1 MB limit: far off, and it only grows.
- **The scope in the ledger.** The yes rule of C1 is the boundary; it needs the adversarial review the approvals
  got.
- **Live-run budget.** A0, A1, A2 and B3 are four Codex runs and B4 at least two `agy` runs, against a cap of 20
  dollars for all live runs, some of it spent.

## Decisions

Taken on 2026-12-06, each as recommended; 15, which had no recommendation, as stated there.

1. **Resume the conversation in place, or fork it?** In place: one conversation, what you asked for, and the
   original keeps growing under bosun. Fork (`codex fork`): the original is left as it is and can be gone back to,
   and a fork made with `--no-daemon` may need no change to bosun's test at all. **Taken:** in place, if A0
   shows a resume appends cleanly and the server lets go; else fork.
2. **The Codex window's sandbox.** (a) bosun's default, sandbox and automatic reviewer; (b) your own flags for
   every Codex window (`BOSUN_CODEX_FLAGS`), full access with no approval, as that conversation runs today; (c) a
   `flags:` key per window, built first. **Taken:** (a), and (b) if the reviewer gets in the build's way; (c)
   when a second Codex window wants something else.
3. **That window's connectors.** None (the default), or the servers it needs by name. **Taken:** none, unless
   the conversation uses one today; you know which.
4. **Adopting: a command or a `sessions.yml` key.** **Taken:** the command.
5. **Project and workstream: layer, merge or replace.** **Taken:** layer.
6. **Where projects live.** The ledger (shared between Macs, items point at them) or a file in the config folder
   (yours alone to edit, but two sources once items name a project). **Taken:** the ledger, with the scope rule
   that only your yes activates one.
7. **Scope.** A longer mask; projects only; projects plus the mask; that with the key renamed. **Taken:**
   projects plus the mask, the rename later if at all.
8. **Who makes a project.** The orchestrator freely; the orchestrator with your quoted words, else a proposal; you
   only. **Taken:** the middle one.
9. **A project in the ontology:** its own entity type, or facts stay on repos. **Taken:** the entity type; the
   repo list stays in the ledger.
10. **Is the phone app a project of its own?** It shares bosun's repo. **Taken:** one project, `bosun`, for now.
11. **How project and agent reach the phone.** (a) `meta` version 5: no schema step and in both pushes already,
    but a build older than it cannot read the string at all and falls back to the record's own fields, so it loses
    a choice's options until it is updated; (b) one new field on `Ask` beside `meta` (project and agent): additive,
    no build is affected and no subscription changes, since the notification extension and the card both fetch
    the record already; but it needs your manual deploy in the CloudKit Console *before* any relay writes it (a
    save with a field production does not know fails, and then no ask reaches the phone). **Taken:** (b), since
    nothing can then break for a build already installed; the CloudKit deploy comes before D2's relay change.
12. **History's bounds.** 30 days and 500 entries as now; a year and 5,000; or search that asks the Mac's ledger
    (not near real time, and the Mac must be awake). **Taken:** a year and 5,000, on the phone.
13. **The card's line.** "project · agent", the window only when a project has several. **Taken:** as
    written.
14. **`agy`.** Its live run needs an API key in the VM, and the note on unattended use and account terms in
    `docs/limits.md` still stands. **Taken:** go ahead once the Codex window has run a week.
15. **The live-run budget:** what is left of the 20 dollars, and whether these runs may use it. **Taken:** 10 dollars
    in all, shared with the phone's paid live parts; about 6 of it for A0 to A2.
