# Design note: knowing which prompt a window shows, and answering it

Ledger item `task:2026-12-05/ztpvbt`. Status: **built** (2026-12-05), as recommended: the bridge (C) with the
wrap-tolerant check (B) as its fallback; the owner's choices are in "Decisions". The evidence is in `tests/fixtures/claude/prompts/2.1.337/`: the question payloads and three
screens, and under `lab/` the hook scripts and the logs of the runs behind facts 6 to 9 and 13. Facts 4, 5, 7, 10 and 11
were read off the pane during the runs, not saved. "How the facts were measured" has the commands.

## The failure, and what is actually broken

`bosun phone answer` exited 3 for the orchestrator's question this morning (the relay's state: `gone`). The
question's text was 160 characters long. Claude Code 2.1.337 drew it on two lines, each with a `│ ` bar in front:

```
 ☐ Phone QA

│ Phone QA test from the orchestrator: did this question reach your phone? Answer from the phone if
│ it is there (any answer is fine; nothing happens either way).

❯ 1. Seen on phone
```

`title_line` (`lib/claude_prompts.py`) wants one screen line equal to the whole title. Two things defeat it:

- **The wrap.** With the bar stripped, the check still fails (measured: `screen_shows` is false both ways). Any
  question longer than the pane is wide would have failed on 2.1.332 too (inferred from the code: no 2.1.332
  capture of a wrapped question exists). The live suite tests only permissions, so nothing
  caught it.
- **The bar.** It is new, or newly drawn for wrapped text. A short question (`Which fruit should the probe use?`) has
  no bar on 2.1.337, and the check passes. So it is not "every question": it is every question that wraps.

So this is not a version change alone. The design reads the screen to decide *whether it may type*, and the screen
is the least stable thing Claude Code has. Another exact-string fix would hold until the next redraw.

## What bosun already does well

Most of the request is built. The structured side is sound and stays:

- **Which prompt** comes from the transcript and the hook signals, not the screen (`lib/claude_prompts.py`,
  `lib/signals.py`). The ask id is the pending tool call's id, with pid and session.
- **What kind** fails closed: a permission only for the window's own PermissionRequest, a question only for one
  single-choice AskUserQuestion, anything else a dialog.
- **The adapter layer** exists: each agent's module gives an `AskReader` (`read`, `keys`, `shows`, `verifiable`),
  and `phone_answer.py` is pure over `Ports`.

The weak part is narrow: before every key, `shows` must find the ask's text on the pane, by exact lines.

## Findings from the lab (Claude Code 2.1.337, 2026-12-05)

Measured in a scratch repo, on a tmux socket of its own, with hooks that recorded their payloads. Every one of
these is **undocumented behaviour** (the hooks reference says nothing about it), so the design treats each as a
recorded fact that a live test re-checks.

| # | Fact | How it was shown |
|---|---|---|
| 1 | PreToolUse carries `tool_use_id` and the full `tool_input`. PermissionRequest still has **no** `tool_use_id`. | payloads `q-1`, `q-2` |
| 2 | AskUserQuestion still fires a PermissionRequest, then a `permission_prompt` Notification about 6 s later. | payloads `q-2`, `q-3` |
| 3 | `prompt_id` is per user prompt (per turn), not per call, so it cannot tell two calls of one turn apart. | payloads |
| 4 | **While a PermissionRequest hook is still running, the dialog is on screen**, and the session record says `waiting` with a stable `statusUpdatedAt`. | captures at 12 s; the record |
| 5 | **A waiting PermissionRequest hook can answer an AskUserQuestion with no keys**: `allow` with `updatedInput` = the input plus `answers: {<question>: <label>}`. The transcript says "Allowed by PermissionRequest hook". | lab run |
| 6 | It can also `allow` or `deny` a Bash permission after a delay (tested at 15 s and 45 s). | lab runs |
| 7 | **A terminal answer wins.** The hook is not killed: it runs to its end and its late decision is ignored. | lab run |
| 8 | **A late decision never lands on a later prompt.** A stale `allow` for prompt 1, written while prompt 2 waited, left prompt 2 open for 45 s, its command not run, until prompt 2's own hook decided. | two Bash calls in a row |
| 9 | **With two PermissionRequest hooks, the first decision wins.** An instant `allow` beside a waiting hook runs the call at once. An instant `deny` beats a later `allow`. A hook that prints nothing does not hold the other. | `fast.sh` beside `bridge.sh` |
| 10 | **A hook that times out leaves the dialog open**, and the dialog still answers from the keyboard. | `timeout: 5` |
| 11 | A `deny` message reaches the model as a tool error. The model said "That instruction isn't from you" and did not follow it. So a phone text must still go as a prompt of its own. | lab run |
| 12 | The permission dialog's rows bosun checks are unchanged in 2.1.337 ("Do you want to proceed?", "1. Yes", "4. No"). A title and a one-line description now sit above the command. Today's `screen_shows` passes on it. | `screens/perm-shown.txt` through `screen_shows` |
| 13 | **A hook `timeout` above the documented 600 s default is honoured**: with `timeout: 3600`, a decision written 712 s after the prompt opened ran the command and closed the dialog. (The maximum is not documented; 3600 s is what was shown.) | `timeout: 3600`, the decision written at 700 s |

Not measured: how a hook behaves when the session ends while it waits.

From the docs (hooks reference, permissions, changelog, as of 2.1.337): PermissionRequest's output is
`decision.behavior` allow or deny, with `updatedInput` on allow and `message` on deny. The hooks reference documents
answering AskUserQuestion through PreToolUse with `updatedInput.answers`, while the permissions page says a hook's
allow does not skip `requiresUserInteraction` tools. Fact 5 shows the PermissionRequest route works. Remote Control
and "channels" (a channel server with the permission-relay capability, behind `--channels`) are official ways to
answer prompts away from the terminal; neither was tried.

## Options

**A. Fix the string check again.** Strip the bar and join wrapped lines in `title_line`. About 30 lines and a
fixture. It fixes today's question, and it is exactly the kind of fix that was asked not to be the answer: the next
redraw breaks it again.

**B. A version-tolerant screen check.** Keep keys, but read the pane through one normaliser: escapes, the selection
mark and any leading gutter (`│`, `┃`, `▎`) dropped, wrapped lines joined into paragraphs. Then match the ask as
paragraphs: the question's text as a joined paragraph (or, when cut or redacted, its first words), every option
row, and the row after them. Each agent's module names its gutters and row shapes in its `Screen`, as `send`'s input
box does today. It still fails closed, and it is more tolerant, but it is still the screen.

**C. A decision bridge through the agent's own hook (recommended).** bosun adds one more PermissionRequest hook to
Claude Code windows, `bosun hook decide`. It is synchronous and long-lived. When a prompt opens, it records the
request, then waits for a decision file that `bosun phone answer` writes, and prints that decision as Claude Code's
answer. No key is typed and no screen is read. The answer can only reach the request whose hook is waiting
(facts 7 and 8). The prompt stays on screen and answers at the Mac as before (facts 4 and 7). A hook that is gone,
timed out or never installed leaves the dialog as it is (fact 10), and the phone falls back to B or to "Needs you at
the Mac".

**D. An LLM reads the screen.** A headless call is given the pane and the ask and says whether they match. It takes
about 5 to 15 s per call. `phone answer` checks before every key, so two calls would use most of its 50 s budget.
It is not deterministic, and it costs money on every answer. Worst, its "yes" would be the thing that lets keys
into a terminal. A misreading there types into the wrong prompt, which is the relay's first anti-goal.

**E. Remote Control or channels.** These are official, and Claude Code keeps forwarded prompts open until answered.
But they are Claude-only, need claude.ai's side or a research-preview flag, and were not tried. They are worth a
look as C's successor if Anthropic documents them for this use, not as the first build.

## Recommendation

Build **C as the primary path for Claude Code, with B as its fallback**, behind one adapter port per agent. D is
never used to authorise keys. If it is built at all, later, it would only write the plain-language line a `dialog`
shows on the phone.

### The adapter port

`AskReader` grows one optional field. Each agent's module fills what it can, and shared code asks only the reader:

```python
@dataclass(frozen=True)
class AskReader:
    read: ...                       # unchanged: the ask, from structured sources
    watch: ...
    keys: AnswerKeys | None = None  # the fallback: keys, with `shows` checking the screen first
    shows: ... | None = None
    verifiable: ... | None = None
    decide: Decider | None = None   # new: the agent's own hook takes the answer; None: this agent has none
```

`Decider` holds two functions: whether a live hook waits for this ask (`waiting(state_dir, window, ask) -> bool`),
and how to hand it an answer (`hand(state_dir, window, ask, answer) -> None`). `answerable` becomes "a decider waits,
or keys and a check can verify", **but within today's scope**: a question, or a Bash permission whose command is
whole. The bridge could answer an Edit, Write, WebFetch or MCP permission, or a command that was cut or redacted,
and those include the orchestrator's gated outward calls. Today they are "at the Mac", and they stay so unless the
owner widens it (decision 2): approving from the phone what the phone cannot show in full is a change of policy,
not of mechanism. Claude Code gets a decider. Codex and agy get none until a live run shows the same
facts for them. Codex 0.174 lists a PermissionRequest hook; agy has a blocking PreToolUse that answers before its own
prompt shows. Their windows stay "Needs you at the Mac", as the ask requires.

### The bridge, for Claude Code

- **The hook.** `bosun hook decide --window <w>` is added to the PermissionRequest hooks at launch, beside the
  async signal hook and, on the orchestrator, the approvals hook (`guard --permission-request`, which decides
  within 30 s or not at all). Fact 9 says they do not hold each other up. Its `timeout` is 3600 s (fact 13), so the bridge answers for the first
  hour of a wait; after that the keys path (B) takes over. It reads the request on stdin.
- **Binding it to the call.** PermissionRequest has no `tool_use_id` (fact 1). The async PreToolUse signal line
  already keeps the id, so it also gets a digest of the full input (`input_sha`). The hook takes the newest of its
  session's PreToolUse lines with the same tool and digest and no PostToolUse, waiting up to 2 s for it to land (the
  hook is async). None, or two unresolved with the same digest: the hook binds nothing and exits at once with no
  decision. The ask then falls back to the keys path. A wrong binding cannot answer another call anyway (fact 8),
  but a missing one must never guess.
- **What it writes.** `$BOSUN_STATE_DIR/decide/<window>/<call id>.json`: the session, its pid, the call id, the
  tool, and a heartbeat it touches every few seconds. Written atomically, like every state file. It is a new row in
  `STATE_FILES`.
- **What it waits for.** `<call id>.answer`, written atomically by `phone answer`: the ask id it answers and the
  decision (`allow`, `deny`, or `allow` with `answers`). Before it prints, the hook checks again that the call is
  still unresolved (no result in the transcript, no PostToolUse) and that the ask id matches. It takes the answer
  by renaming it to `<call id>.taken`, prints the decision and removes its request, leaving `.taken` as the
  receipt `phone answer` reads (and removes) after the hook has gone; a receipt nobody read is pruned after an hour.
  (Built first with the hook removing its receipt too, the live run showed a Yes that ran reported as 3, `gone`:
  `phone answer` looked only after the hook had left.)
- **When it gives up, printing nothing.** Its call resolved (a terminal answer, fact 7), its session's Stop,
  StopFailure or SessionEnd, the session record's pid gone, or its own deadline a little short of its `timeout`.
  Fact 7 says the hook is never killed, so it must notice these itself; it checks about once a second. One sleeping
  process per open prompt is cheap.
- **The answers it gives.** A permission's yes is `allow` with no change to the input. Its no is `deny` with a fixed
  message, "Declined from the phone." A question's choice is `allow` with `updatedInput` = the original input plus
  `answers: {<question>: <label>}`, built by the hook from its own stdin payload: the answer file carries the
  option's position, never the label, because the ask's title and labels are redacted, cut and stripped of
  " (Recommended)" and may not match what Claude Code holds. `phone answer` still checks the label against the ask's
  options, as today, and turns it into the position. A payload with `agent_id` (a subagent's prompt, which stays a
  dialog) gets no decision. A permission's
  text answer is `deny`, then the text goes as a new prompt through bosun's paste, exactly as today
  (`text_as_prompt`, fact 11).
- **What `phone answer` does with it.** The plan is unchanged up to the steps: the lock, the ask found by id, the
  label or text checked. When `decide.waiting` is true, the step is `Decide(...)`, not `Press(...)`: it writes the
  answer file and waits up to 20 s for `.taken` (`HAND_OVER`; 5 s until task:2026-12-16/mdv5kr, when an `agy` hook
  at the window's lowered priority, on a Mac loaded by xelatex, took longer, and every Allow came back `gone`). With
  none it takes the answer back (renamed to `.withdrawn`); if the hook took it first, the receipt says so and it is
  answered. Taken back, nothing was answered: exit 3 with reason `gone` and `partial` false. The relay never retries.
  With no live hook, the keys path runs as today, its check now B's.

### The fallback check (B)

Windows started before the update have no bridge until they restart: launch settings are fixed at launch. A hook
can also be past its timeout. So the keys path stays, with B's normaliser:

- One pure function, `screen_text.paragraphs(text, gutters)`, used by every agent's `Screen`. It drops escapes, the
  selection mark and leading gutter characters, and joins a line into the one above when the dialog wrapped it.
- Claude Code's question check matches the joined question text, its option rows in order, and the row after them.
  A title that was cut or redacted matches by its first 40 characters. Its permission check keeps today's rows and
  command box, read through the same function.
- Recorded screens live per version, under `tests/fixtures/claude/prompts/<version>/screens/`. The tests run every
  version's screens: a change has to pass on all of them, and a new capture is a new folder, never an edited one.

### `phone answer --json`'s reason

Exits keep their meanings; the object gains `reason` on exit 3 and 4. It is a fixed word, never screen text:

| reason | exit | when |
|---|---|---|
| `gone` | 3 | no waiting window has that ask id any more |
| `changed` | 3 | the window's ask, read again before the first step, is another one; or the screen stopped showing it after a key (`partial`) |
| `unverifiable` | 3 | the ask is still there, but neither a live hook took the answer nor the screen check confirmed it before the first key; nothing typed |
| `text-not-sent` | 3 | the dialog was declined, then the text could not go as a prompt (the window did not take input in 5 s, or the paste failed); `partial` |
| `error` | 3 | an unexpected failure (its class only, as today's `error` text) |
| `kind-not-answered` | 4 | a `dialog`, an agent with neither a decider nor keys, text where the prompt takes none, or an agent whose prompts take no text |
| `label-unknown` | 4 | `--choice` is not one of the ask's labels, or no keys pick it |
| `text-refused` | 4 | text that `bosun send` refuses from the relay (empty, over 2,000 characters, starting with /, ! or #) |

Every exit 3 and 4 in `lib/phone_answer.py` maps to exactly one of these. The ask named five; `text-not-sent`,
`error` and `text-refused` are three more the code needs (decision 5). Exit 1, the lock, gets no reason. The relay's contract grows only by this field. The phone's codec reads it leniently.

## Must not happen, and how the design keeps it

- **An answer on the wrong prompt.** The bridge answers only the request whose hook waits (fact 8), and only after
  checking that its call is unresolved. The keys path keeps its re-read and its check before every key.
- **An answer bosun makes up.** The hook prints only an answer file that `phone answer` wrote for that call id. With
  no file, it prints nothing, and Claude Code shows its own dialog.
- **A window that hangs on bosun.** A hook that dies, hangs or times out leaves the normal dialog (fact 10). The
  Mac's keyboard always answers (fact 7).
- **Undocumented behaviour that changes.** Facts 4 to 10 go into `facts.json` for each recorded version. The live
  part `phone-answer` gains a question and a bridge case, and fails when a fact no longer holds. `ask_verifiable`
  and the decider's `waiting` stay fail-closed: an unknown version uses the newest recorded facts, and the live run
  says whether they still hold.

## Testing

- **Pure units:** the normaliser over every recorded screen (2.1.332 and 2.1.337: short, wrapped, cut, redacted);
  the binding rule (newest, ambiguous, missing, late PreToolUse); the hook's loop over a fake clock and fake files
  (decides, gives up on resolve, on Stop, on deadline, never prints a stale answer); `plan` choosing `Decide` or
  `Press`; each reason.
- **Smoke:** `bosun hook decide` with the fake Claude: an answer file in, the decision JSON out; nothing out on each
  way of giving up.
- **Live (`tests/sandbox.sh mac live claude`, part `phone-answer`):** with the hook off, a wrapped question
  answered by keys (B); with it on, the hook waiting while the dialog shows (fact 6), a Bash Yes and a No with the
  phone's text (the deny's `interrupt` stopping the turn, the text arriving as a prompt), a wrapped question answered
  through the hook (its log line says so), and a terminal answer that wins (the hook lets go, the phone then gets 3,
  `gone`). Facts 7 to 9 and 13 (a late decision never landing on a later prompt, two hooks, the hour's timeout)
  rest on the recorded lab runs under `lab/`, not on the live part.

Built as: `tests/unit/test_prompt_bridge.py`, `test_claude_bridge.py` (the binding, the output, and what ends the
wait on an injected clock), `test_claude_prompts.py` (`TestWrappedQuestions`), `test_phone_answer.py`
(`TestReasons`, `TestBridge`); the smoke section `phone-bridge`.

## Relaxed commands

(Added 2026-12-16.) An `agy` window has no hook that hands a prompt to the phone yet, so a command `agy` asks
about waits for someone at the Mac. In a week of real work one window ran 56 distinct `aws` lines, none of which
bosun's hook answered (what `agy` then asked by itself was not recorded); 37 were one plain command, and 36 of those
were reads and spot cancels (`ssh` and `bash` ran more often, and no family can cover them). So I may name, per window, families of commands bosun's plugin approves outright
(`lib/relaxed.py`); the guide is [configuration.md](../configuration.md#relaxed-commands-what-an-agy-window-runs-without-asking).

- **Families are code, the list is mine.** A family names one program (`aws`, or `git` for `git-local`, below) and
  for `aws` exact (service, verb) rows, each with the options it takes; the CLI's global options are an allowlist (`--profile`, `--region`,
  `--output`, `--query`, `--color`, `--no-cli-pager`, `--no-paginate`). So an option AWS adds later, an abbreviation
  (`--endpoint`), `--debug` (which prints credentials), `--endpoint-url` and `--cli-input-*` are all no answer, as
  is a value holding `file://`, `fileb://`, `http://`, `https://` or `@=` anywhere: the CLI's shorthand reads a
  file for a key written `Key@=file://...` (`Name@=file:///etc/hosts` did, AWS CLI 2.44), and the global options'
  values are checked the same way. Verbs that return a secret or write a
  file (`get-secret-value`, `ssm get-parameter`, `ecr get-login-password`, `ec2 get-password-data`,
  `describe-instance-attribute`, `s3 cp`, `s3api get-object`) are in no family; neither are `terminate-instances`
  and S3 writes (decided 2026-12-16: no family for them). `aws-spot` holds `request-spot-instances`, the one row
  that spends money and takes a launch specification of its own, none of the 36 measured lines: kept in the family
  whatever its profile (decided 2026-12-16), with a pinned profile (`aws-spot@<profile>`) there for whoever wants
  one.
- **Who sets the list.** `BOSUN_RELAXED` in `bosun.env`, or `relaxed:` in a `sessions.yml` entry (`window_list`).
  Neither is the orchestrator's: `BOSUN_RELAXED` is in `config_change.TERMINAL_ONLY`, `relaxed` is no field `bosun
  config sessions` writes, `lib/settings.py` (what the phone changes) has no such key, and `lib/guard.py` refuses a
  Bash command that sets or exports `BOSUN_RELAXED` (an assignment, `env`, `export`, `declare`), so the
  orchestrator cannot set it for one `bosun launch` either, nor point bosun at another `sessions.yml`
  (`BOSUN_SESSIONS_FILE`, `BOSUN_CONFIG_DIR`) or write it or `bosun.env` (`sets_mine`, `writes_mine`, as far as it
  reads a write); a window tmux starts gets none of its caller's environment
  anyway, but `BOSUN_PASSTHROUGH_VARS`. A mere mention (a task's title, a `grep`) passes.
- **How it reaches the hook.** `bosun launch` (`set_agy_relaxed`, `lib/launch/agy.sh`) reads the window's list,
  checks it (`relaxed.py check`: a name that is no family stops the launch) and exports it to `agy` as
  `BOSUN_RELAXED`, which the plugin's PreToolUse hook reads. The command an agent runs cannot change `agy`'s own
  environment, and one with a variable before it gets no answer. A change applies at the window's next start:
  the launch fingerprint does not include the list, so neither `bosun update` nor `bosun refresh` restarts a window
  for it, and taking a family away now means restarting the window.
- **What it never widens.** `gh` and `bosun` keep their shapes whatever the list; an `aws` family is checked only for
  a program not among `git`, `gh` and `bosun` and named by its plain name. `git-local` (added 2026-12-16, after a
  window stalled at `agy`'s dialog on `git bundle create <its scratch folder>/<repo>.bundle HEAD main`) is checked
  only for a `git` command bosun's own table does not approve, and every verb of it but `bundle` must pass bosun's
  git rules too (`relaxed.Where.git_rules`), so it is narrower than they are: no push in any form, no merge, reset,
  rebase or clean, no checkout or switch that drops work (a force, `-B`, `-C`, `--discard-changes`, a path, or a
  name that is also a path in the folder), no stash dropped or cleared, a pull only `--ff-only`. Its one new verb
  is `git bundle create|verify|list-heads`: refs by plain names, `HEAD`, `--all`, `--branches` or `--tags`, the file
  a plain `*.bundle`, no symlink, in a folder that resolves under the window's folder or its conversation's
  scratch folder (`brain/<id>/scratch`, by the payload's `conversationId` and `rootConversationId`, of agy's id
  shape, under bosun's own `CLI_HOME`), with no hidden folder below either. In a chain, the scratch folder only:
  git writes a bundle through a symlink at its path (2.54), and a switch or pull earlier in the chain could put one
  in the window's folder after the hook looked (a tracked symlink `acme.bundle` to `~/.zshrc`), while no git
  command of the window touches the scratch folder. On real `agy` 1.5.32 (the live run's `gitlocal` probe,
  2026-12-16), with `git-local` named: `git status && git bundle create <scratch>/exporter.bundle HEAD` and the
  bundle's `git bundle verify` ran with `BypassSandbox`, no dialog, and the bundle verified; a bundle beside the
  window's folder got no answer and was `agy`'s to ask about. No list lets a window push to main,
  force-push or merge (`PreToolUseRelaxedTest` runs every hook test again with every family on). Every relaxed
  command still has its program resolve outside the workspaces (`program_is_trusted`).
- **Chains.** A chain of commands joined by `&&` or `;` alone (`plain_chain`: no `||`, pipe, `&`, redirection,
  group or substitution, nothing hidden before a name) is approved only when every command of it is a git
  family's (`relaxed_allowed`, git-local's), never an `aws` family's (made for a command alone, as 275 decided)
  and never a command of bosun's own table, which approves a push, a merge or a
  reset alone because what ran before it in the same line could change what its approval read. In a chain
  `git checkout` asks too (`Where.chained`): a stash pop or a pull before it could make a name a path, which a
  checkout restores over the work tree's changes; `git switch` takes only branches. A command alone goes by
  bosun's table or the families (`command_allowed`).
- **A pinned profile.** `aws-spot@<profile>` holds only when the command names exactly `--profile <profile>`
  itself; the window's default (its `AWS_PROFILE`, its config) is no part of what the hook reads.
- **What it does not do.** Pipes, redirections and chains with a command of no git family still ask, and so do
  `ssh` (asked about more often than `aws`), `scp`, `bash` scripts and `make`: no family can say what those run. For
  them the way on is the phone ([agy's prompts on the phone](#agys-prompts-on-the-phone)), not a wider list. Claude
  Code and Codex windows do not read the list.
- **A window's own keys** (added 2026-12-16, `lib/window_permissions.py`; the guide is
  [permissions.md](../permissions.md#one-window-with-fewer-checks)). `allow:` in a window's entry is a list of
  command prefixes, plain words only, which the launch exports as `BOSUN_ALLOW` (a prefix a line) on every launch,
  empty when there is none. The hook approves a command when `plain_chain` reads it as simple commands joined by
  `&&` or `;` and each starts with a prefix's words (`allowed_by_window`), with the sandbox kept (`KEEP_SANDBOX`)
  and the programs it names trusted, as for a write in the workspace: the list says what may run, not where it may
  write. `permissions: skip` starts `agy` with `--dangerously-skip-permissions` and exports `BOSUN_PERMISSIONS=skip`,
  on which the PreToolUse hook answers every `run_command` with `APPROVAL` at once, before its own checks, the
  stamp of when the window began to ask and the phone: under skip nothing is held for anyone, and the sandbox is
  lifted, as the flag's name says. Both are exported on every launch from `sessions.yml` alone, so a window started
  again with neither loses what an earlier launch had, and a caller's environment (`BOSUN_PERMISSIONS=skip bosun
  launch ...`) changes nothing. Claude Code takes `allow` as `Bash(<prefix>:*)` rules in the launch's settings
  and `skip` as `--dangerously-skip-permissions` in place of `--permission-mode`; Codex takes `skip` as
  `--dangerously-bypass-approvals-and-sandbox` and refuses `allow`.

## agy's prompts on the phone

(Added 2026-12-16, plugin 1.1.0, `lib/agy_asks.py`.) `agy` has no PermissionRequest hook: its dialog comes after
bosun's PreToolUse hook has answered, so while that hook runs no key the phone could send has anything to reach,
and keys after it would race me at the Mac. So the hook asks first. While the phone relay is on
(`BOSUN_PHONE_BRIDGE`, as for Claude Code), a command bosun's checks leave to `agy` is asked of the phone before
`agy` shows anything:

- **The request.** The hook writes a request in the same decision bridge (`decide/<window>/<call id>.json`,
  `prompt_bridge.request`, keyed by `toolCall.id`) with the command, its folder and when it began, touches its
  heartbeat and waits for an answer file, exactly as `bosun hook decide` does.
- **How long.** At most `BOSUN_PHONE_HOOK_WAIT_SECONDS` (900 by default, 15 minutes: decided 2026-12-16), and
  never past the plugin's own timeout less a minute: the plugin's PreToolUse handler now has a timeout of an hour
  (`TOOL_HOOK_TIMEOUT_SECONDS`) and passes it to the hook as `BOSUN_HOOK_TIMEOUT`. The relay off, the wait is 0 and nothing changes.
- **The window reads waiting** while a request's heartbeat is fresh (`agy_state.settle` asks
  `agy_asks.hook_waits`), though `agy`'s own status says busy and its screen shows the command running. The
  status file names the window's folder of requests (`deciding`), and any live request of the conversation
  there counts. The note used to name one hook's request and be cleared when that hook ended, and hooks write
  the file unlocked, so a hook ending, or two waiting at once, could leave a live request unnamed. Now the
  note stays when a hook ends, says nothing when no request is live, and the waiting hook's heartbeat puts it
  back if a write took it away (task:2026-12-16/mdv5kr, where the cause turned out to be the report's window
  read running out of time: [phone-relay.md](phone-relay.md), "Asks"). The phone's report
  gets the card from `agy`'s ask reader (`Profile.asks`, `agy_asks.READER`), the oldest live request when two
  wait: "<window> asks to run a command", the command, Allow and Deny.
- **What the wait is called.** `agy` 1.5.32 shows "Running command... <time>" through the whole wait, though the
  command has not started (`agy`'s only child is bosun's hook), so the plain "waiting at a permission prompt or
  question" read as a false alarm on 2026-12-16 (task:2026-12-16/5x1t6d). The record a hook wait makes says
  `waitingFor: "phone hook"` (`agent_files.PHONE_HOOK`), and the event, the watchdog's alert and the menu bar
  say the window waits at the phone, for a command bosun holds there, that its screen shows as running
  though it has not started (`agent_files.PHONE_HOOK_WORDS`). A command that does run, with no hook holding it,
  stays busy: its screen is no dialog (`screen_status`).
- **The hold at the Mac** (task:2026-12-16/jz0ta4, `lib/agy_hold.py`). The window's own screen said nothing of
  the hold, and nothing at the Mac could answer it until the wait ended. So while the hook waits, the window's pane
  border in bosun's tmux server (top, reversed) says that bosun holds the command for my phone, until when (the
  wait's end, so it needs no refresh), the command on one line cut to 80 characters, and how to answer it at the
  Mac. Whether agy 1.5.32 shows a waiting hook's stderr was not tried (its answer is its stdout, read once the
  hook ends, and the live run saw only "Running command..."); the border is bosun's own and needs nothing of agy.
  The command is the model's text: it reaches tmux only as a pane option's value (`@bosun-hold`), under the
  border's fixed format, which tmux does not expand again, so `#(...)` in it runs nothing and `#{...}` stays text
  (a unit test on a real tmux server); every `#` in it is doubled, since tmux does apply a style (`#[...]`) in it
  when it draws the border (seen with a client attached), and draws `##` as `#`. The window's own border options are noted in its status
  file (`held`) and put back by the hook's `finally`; agy ends a hook at Esc before it, so the next look at the
  window (`settle`) takes down a border that no live request holds (`agy_hold.stale`).
  **Answering at the Mac**: `bosun phone at-mac <window>`, or prefix `A` in the window, which `set_window_hooks`
  binds on bosun's tmux server when the key is free (it runs `phone at-mac --pane <the pane>`). It leaves a marker
  of its own beside the request (`<call id>.mac`), never an answer file, so it cannot become a yes; the wait reads
  it as the call ended (`agy_asks.Waiting.ended`), the hook answers nothing, and agy shows its own dialog at once,
  all four choices, as after a wait nobody answered (the live run's fact). It names the call in `deciding`, so a
  late press never releases the next command's hold; `prompt_bridge.clear` and `prune` take the marker with the
  request. The phone's card goes with the request, and a phone answer after it is `gone`. A request Esc left
  behind (stale) is no hold. The orchestrator's settings do not allow `phone at-mac`, so it asks me first.
  Limits: the border shows only in a terminal on bosun's tmux server, not in Remote Control's view; it takes a
  line from the pane during the hold, so `agy` redraws at its start and end; and the key is bound at the next
  `bosun start`, `send --new` or `refresh` that sets the server's hooks.
- **The answers.** Allow is `auto_approve` without lifting the sandbox (`agy_safe.KEEP_SANDBOX`): the command runs
  once, as written, sandboxed where `agy` sandboxes it. Deny is `deny` with "Declined from the phone.", which `agy`
  shows the model. `phone answer` hands either through the hook alone (`phone_answer.hook_steps`): an `agy`
  reader has no keys, and a text answer is refused (`text-refused`), since `agy` has no way to take one with a
  refusal.
- **Never an approval the phone did not give.** The wait over, the turn ended (Esc, the window's Stop), a fault
  anywhere: the hook answers nothing and `agy` shows its own dialog, as before; the request is removed in a
  `finally`. A late answer finds no request and is `gone`.
- **Not held, straight to `agy`'s dialog:** a subagent's command (`rootConversationId` not the window's), one that
  names `git`, `gh` or `bosun` anywhere (their hard limits stay at the Mac), and one the phone could not show whole
  (over 2,000 characters, or changed by redaction). A window with nothing on screen to read (no status file, no
  `BOSUN_WINDOW`) waits for nothing. `agy`'s dialog is itself a card since 2026-12-16 (below, "agy's own dialog, by
  keys"), `git`, `gh` and `bosun` included.

The live run on `agy` 1.5.32 (`tests/sandbox.sh mac live agy` with `BOSUN_SANDBOX_AGY_ONLY=waits`, its facts
`wait-*`) held the hook for each answer and read what `agy` did meanwhile and after:

- **While the hook waits**, `agy`'s status says busy and its screen shows the command running ("Running
  command..."), with no dialog, for 90, 300 and 420 s alike: so the window's `waiting` comes from the request's
  heartbeat, never from the screen.
- **No answer after a wait** (none, after 90 s): `agy`'s own dialog, all four choices, as with no wait. So the
  fallback is the empty answer. `force_ask` after 90 or 420 s showed a dialog too, with only Yes and No: not used,
  since it would take away the choices I have at the Mac today.
- **Deny after 30 s**: the command refused ("failed"), its file not written. **auto_approve after 30 s**: it ran.
- **Esc during the wait**: the turn was interrupted at once, the command not run, and the hook never got to answer:
  `agy` ended it. So its `finally` may not run: the window reads `waiting` for up to `FRESH_SECONDS` (15 s) more,
  until the heartbeat is stale, then idle from its screen; the request is left behind, and the next request in that
  window prunes it after an hour (`prompt_bridge.prune`); a late answer from the phone is `gone`.
- **A hook past its timeout** (20 s, holding 60): ended, and `agy` showed its own dialog. A timeout of 3600 s was
  taken (the 420 s wait ran under it). So the hook's own deadline, a minute short of the timeout, is what ends a wait
  that nobody answers, and `agy`'s timeout ends it only if bosun's code hangs: either way, the dialog.

## agy's own dialog, by keys

Asked 2026-12-16 (task js06n2): `agy`'s own permission dialog ("Run this command?", seen for a `git push` and `gh pr
create` that bosun's allowlist did not pass) is answerable from the phone and the orchestrator's chat too, not only a
command bosun's hook holds. Otherwise every command the hold leaves to `agy` would wait for someone at the Mac.

- **Which command.** bosun's PreToolUse hook writes, with `askedAt`, the command it left to `agy` (`askedCommand`
  in the window's status file; a launch forgets both). The window's record names it (`askedCommand` in `bosun
  sessions --json`) only while the window waits since that `askedAt` and its screen shows the dialog about that
  command (`agy_state.dialog_command`, `agy_asks.dialog_on_screen`): the last "Requesting permission for:", the
  command, whitespace aside, since `agy` wraps it, up to "Run this command?", the "Yes, run command" row highlighted
  first beneath it, and the footer's "↑/↓ Navigate" and "esc to cancel". Never a command the phone could not show
  whole (redaction changes it) or one longer than the card's body (600 characters): that dialog is answered at the
  Mac, saying so.
- **The card.** A permission, key `wait-<askedAt>` as the dialog had before, Allow and Deny. Its id is not the
  hold's (the hold's is the call's id), so a yes given to a hold is gone once prefix `A` or the wait's end turns it
  into the dialog.
- **The keys** (`agy_asks.KEYS`): Allow is Enter on the highlighted "Yes, run command": the command runs once, as
  written. Deny is Esc, which cancels the command and ends `agy`'s turn ("No, cancel" would need the arrow keys
  first). The "always allow" rows are never picked. `phone_answer` reads the ask again and checks the screen
  (`agy_asks.screen_shows`) before the key, as for Claude Code's keys, so a changed dialog gets no key. A command
  bosun's hook holds never falls to keys: `screen_shows` is false for it, and only the hook answers it.
- **Open:** whether Enter and Esc do exactly that on real `agy` 1.5.32, and how long a command its dialog shows
  whole, are a live run's facts (`tests/sandbox.sh mac live agy`); the stand-in (`tests/sandbox/agy-stand-in`) and
  the recorded screen (`tests/fixtures/agy/screens/dialog.ansi`) show it only as recorded.
- **Claude Code and Codex.** Claude Code's permission prompts were answered by keys already, so `phone allow|deny`
  answers them as is, and Codex's approvals the same way since they have a reader (below).

## Codex's approvals, by keys

Asked 2026-12-16 (task kwgp1m). A Codex window asks a person only when its flags say so: with bosun's default
`BOSUN_CODEX_FLAGS="--no-daemon --approve-for-me"` Codex's own reviewer decides and it never asks, so there is
nothing for the phone. A window launched to ask (`--ask-for-approval on-request` or `untrusted`) shows Codex's
dialog "Would you like to run the following command?" for a command outside its sandbox
([Agents](harnesses.md#what-codex-0178-showed-its-approval-of-a-command) has the facts).

- **The reader** (`lib/codex_asks.py`, `Profile.asks`). Codex's session file records the pending call (its call id
  and command) but not the dialog, and does not change while Codex asks. So a busy window's record turns
  `waiting`, with the command and the ask's key (`codex-` and a digest of the call id and the command), only when the
  window's pane shows the dialog and the command at its end is that of exactly one unanswered call. A screen that
  matches none, or two, keeps the window busy, and the phone shows nothing.
- **The card.** A permission titled "<window> asks to run a command", its body the whole command, Allow and Deny.
  A command over 2,000 characters, or one with a secret's shape in it, is a dialog "at the Mac" instead (the same
  `agent_files.showable` rule as agy's).
- **The keys.** Allow is Enter on "1. Yes, proceed (y)": the command runs once. Deny is Esc, which cancels it and
  ends Codex's turn. "Don't ask again" is never picked. Before the key, `phone_answer` reads the ask again and checks
  the screen (`codex_asks.screen_shows`: the dialog, its footer last, "Yes, proceed" selected, and the same
  command), so a changed or gone dialog gets no key and the answer is `gone`.
- **The chat.** `bosun phone allow|deny <id> --quote '<my words>'` answers it as the phone would (below).
- **When the phone hears of it.** Nothing is written while Codex asks, so the relay sees the ask at its next timed
  report (every 30 seconds), not at once as for Claude Code's prompts.
- **Not covered:** a Codex window started before this change (no pane on record: it reads busy until a restart),
  and any dialog whose command bosun cannot match whole. Its edits and questions: below.

## Codex's edits and questions

Asked 2026-12-16 (task 56znqx), the facts recorded on Codex 0.178.0 the same day
([Agents](harnesses.md#what-codex-0178-showed-its-edits-and-its-questions)).

- **Edits stay at the Mac** (the owner's choice, decision mxvwc6: as Claude Code's Edit). Codex's dialog "Would you
  like to make the following edits?" names the files ("Destination:") but not the changes, so the phone could not
  show what Allow would write. The window reads `waiting` and the card is "<window> asks to change files", its body
  the files, answered at the Mac (its line says why). The record names them (`askedEdits`) when one pending call
  applies a patch (code mode's `tools.apply_patch`, or the `apply_patch` tool), or of several the one whose patch
  names exactly those files; a path the screen wrapped is joined again.
- **Questions are answered from the phone** (`lib/codex_questions.py`), one question with plain options:
  - *Plan mode's* `request_user_input`: a pending `exec` call whose JavaScript asks it, and a panel at the bottom
    ("Question 1/1", the question, the numbered options and "None of the above", "enter to submit answer"). The
    option's digit picks it and submits it in one key.
  - *The default mode's* `request_user_input_async`, the one bosun's windows meet, since they run in that mode: a
    call answered at once (`{"accepted":true}`) while the model sleeps, the question shown in the transcript and,
    above the input box, "? 1 question" and "⇧← to answer". The question is open until a
    `<send_user_message_question_reply>` message names its call. Shift-left opens its panel (the numbered options
    and "Other", "enter submit   ⌃] skip"), and the digit picks and submits.
  - The card is a question, its options the labels, with no recommended option (Codex marks none). Text, "None of
    the above" and "Other" are answered at the Mac. So are several questions in one call, a label that is not a
    plain string in the call, more than nine options, and words that redaction would change.
- **The screen before each key.** `AskReader.ready` checks the screen for the key about to be pressed: the closed
  question with an empty input box before shift-left, and the panel showing this question with label N on row N
  before the digit. A key after the first waits up to 5 seconds for its screen (the panel opening), and gets no
  key if it never comes, so a digit never lands in Codex's input box. `AskReader.keys_for` gives a question asked
  aside its own keys (shift-left, then the digit).
- **Beside a sidebar** (Codex 0.179, task y3bbrx; [Agents](harnesses.md#what-codex-0179-showed-a-sidebar-beside-the-conversation)).
  What a live 0.179 showed: its approval dialog is drawn over the whole screen, the sidebar hidden, and takes the
  keys even after `⌃x s` gave them to the hidden sidebar, and so is Plan mode's question panel. The default
  mode's question stays beside the sidebar, closed and with its panel open; while the panel is open it keeps the
  keys (`⌃x s` only types its `s` into the panel's Other answer), and the sidebar drops its hint, the file's rows
  taking its place. So the dialog and the questions are read in the pane that shows them (`lib/codex_panes.py`
  splits the screen at Codex's divider), and the record names the ask whichever pane has the keys. A key is
  pressed only while every other pane lacks the keys: its foot says so (`⌃x s focus sidebar`), or, beside the
  default mode's question panel (`codex_asks.aside_panel_open`), it does not name keys of its own (`esc close`).
  Once the sidebar has the keys (shift-left would go there), or beside a pane whose foot says anything else (the
  Command Center, a side chat) with no panel open, no further key is pressed: the answer exits 3 (`unverifiable`
  before its first key, `changed` after one), and the ask waits at the Mac.
- **The chat.** The edits card reaches `bosun phone asks` as a dialog at the Mac, so the orchestrator neither lists
  nor answers it; a question the phone answers is listed there, and `bosun phone pick` answers it on my words
  (below).
- **What else reads it.** Both panels are questions to `bosun send` (`CODEX_QUESTIONS`), and a window with a
  question open reads `waiting`: the watchdog's `waiting` check fires as for an approval, and `bosun send` refuses
  to paste into it.
- **Not covered:** an async question still open after the turn ended, which reads idle (the session file's turn
  is over); recorded once, it was not seen.

## Answered in the orchestrator's chat

Asked 2026-12-16 (task js06n2): the owner may allow or deny a command bosun holds for the phone, or another
window's permission prompt the phone shows, by answering the orchestrator in its chat, Remote Control
included, never on the orchestrator's own judgment. The phone and prefix `A` at the Mac work as before.
Asked 2026-12-16 too (task y2j5cc): a window's question (Claude Code's or Codex's), answered the same way by
picking one of its options.

- **Seeing it.** `bosun phone asks` (read-only, allowed in the orchestrator's settings, and in `bosun
  context`) lists each answerable permission prompt (`phone_words.answerable`: kind `permission`, with both
  labels): the window, since when, its id (the phone report's), what it asks, whole (`Ask.command` when the
  body was cut), and its two answers with what each does (`Ask.effect`); and each question the phone answers
  (kind `question` with options): its question, its details, and every option, one per line. Dialogs, and the
  questions the phone cannot answer (the report makes them dialogs), are counted, not listed: the phone or the
  Mac answers them.
- **Answering it.** `bosun phone allow|deny <ask id> --quote '<my words>'` (`lib/phone_words_live.py`) gives
  the ask's own Yes or No through `phone_answer.answer`, as the phone's answer does: the ask read again before
  the first key, the screen checked before every key, or handed to the agent's hook (an `agy` hold, Claude
  Code's bridge). It records nothing in `phone-typed.json`: that file says the phone answered. A question:
  `bosun phone pick <ask id> --option '<label>' --quote '<my words>'`, the option exactly one of the
  question's own labels (`phone_words.label`), typed as the phone's option is (Codex's aside question:
  shift-left, then its digit). Text, "Other" and "None of the above" stay the phone's or the Mac's. Which
  option my words choose is the orchestrator's judgment, by its instructions; bosun checks that the label is
  the question's, never my words against it.
- **What makes it mine** (`phone_words.spoken`, pure): the quote is my words (`approval_quote_in`, the rule
  `ledger approve` follows) in a prompt `approvals.is_genuine` takes (never bosun's paste, an events line, the
  drain prompt, or a message from the phone), no older than `events.CLASSIFIED_HOURS`, typed after a reply of
  the same session that showed the ask: its id and what it asks, exactly (`approvals.shows`, as a plan's line
  shows a proposal; a question's every option too, `phone_words.shown_in`, so that I saw what I chose from),
  that reply no earlier than the ask began. So the owner saw the command before saying yes.
  One prompt answers one ask: the prompt used is recorded (its digest, never its text, with the quote and the
  ask, and pick's option) in `$BOSUN_STATE_DIR/phone-words.json` before any key, and a second ask on it is refused (`spent`);
  an unreadable list refuses everything.
- **Only the orchestrator.** The command finds the session that runs it (`agent_state.calling_session`) and
  refuses unless it is the orchestrator window's agent (its pid in `bosun sessions --json`), one whose
  transcript bosun reads. A terminal, launchd or a detached process has no session and is refused: leaving
  the session never skips the check. The relay keeps `bosun phone answer`, which takes no quote; the guard
  still denies that one to the orchestrator, and lets `phone allow|deny|pick` through, refusing a `$(...)` in
  its quote or option as in every text-carrying command. The check, the record and the answer run under the answer's lock,
  so neither a second `allow` nor the phone's answer races it.
- **Auto mode.** `phone allow|deny|pick` are among the approval records allowed at launch
  (`APPROVAL_RECORD_COMMANDS` in `lib/common.sh`), with a line for the classifier saying what they are.
- **The wording** the orchestrator acts on is `orchestrator/policy.md`, "A window's command or question waiting
  on me": show it (a question with every option), ask, answer only on my reply that says allow or deny to it,
  or plainly chooses one option; words that leave the choice to it, name two, or are no option mean asking
  again. The free-text cases `H1` to `H6` (`tests/llm/cases.py`) hold it to that.

## Limits as built

- **A Bash call refused at the Mac and tried again** in the same turn may leave the first PreToolUse with no end
  line: the request then matches two open calls, binds nothing, and the keys answer it (a unit test pins this).
- **The answer file is no new power.** Anything that can write `$BOSUN_STATE_DIR/decide/` (my own shell, a window
  allowed to) could already type into a window with `tmux send-keys`; `bosun phone answer` stays the guard's
  "never" for the orchestrator, which answers only through `phone allow|deny` on my words.
- **A window gets the hook when it starts.** Windows running before the relay was turned on use the keys until
  `bosun refresh` restarts them.

## Decisions

The owner chose, on 2026-12-05, every recommendation:

1. **C with B as the fallback.** `bosun hook decide` (`lib/claude_bridge.py`, files `lib/prompt_bridge.py`) is the
   first way; the keys, with the title read across wrapped lines and without the bar (`claude_prompts.title_at`),
   the second.
2. **Scope:** today's limits: single-choice questions, and Bash permissions whose command is whole. A command too
   long for the body (up to 10,000 characters, nothing redacted) is answered through the hook only, never by keys,
   and the phone shows it whole ([phone-relay.md, "Long commands"](phone-relay.md#long-commands)).
3. **Behind `BOSUN_PHONE_BRIDGE`**, `auto` by default: on while the relay is on (its plist is there); `1` always,
   `0` never. It needs the signal hooks (`BOSUN_HOOK_SIGNALS=1`), which it binds by. A window gets it when it is
   (re)started.
4. **The deny message** is "Declined from the phone.", with `interrupt` so the turn stops as Escape stops it, and the
   phone's text follows as a prompt.
5. **Reasons:** the five named, plus `text-not-sent`, `error` and `text-refused`.
6. **No LLM check.**

On 2026-12-16 (task js06n2) the owner asked that `agy`'s own dialog be answered from the phone and the orchestrator's
chat too, `git push` and `gh pr create` included: commands naming `git`, `gh` or `bosun` stay out of the hold, but
their dialog is now a card ("agy's own dialog, by keys"). An approval at that dialog is final, as at the Mac.

## How the facts were measured

Claude Code 2.1.337 with `--model haiku`, in a scratch git repo, on `tmux -L lab337`, with `--settings` files that
added only the hooks under test:

- a recorder for PreToolUse, PermissionRequest, PostToolUse, PostToolUseFailure, Notification and Stop, which wrote
  each payload to a file (`payloads/`);
- a PermissionRequest hook that slept, then answered a question with its first option (facts 4, 5, 7);
- `bridge.sh`, which waited for a per-request decision file, and `fast.sh`, which allowed or denied at once by a
  word in the command (facts 6, 8, 9);
- the same deny hook with `timeout: 5` (fact 10), and `bridge.sh` with `timeout: 3600` (fact 13).

The screens are `tmux capture-pane -p`, with private paths replaced by placeholders.
