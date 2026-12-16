# Claude Code's own signals (hooks)

`BOSUN_HOOK_SIGNALS=1` (default) adds async hooks to every Claude Code window bosun launches (repo
sessions through `repo_session_settings`, the orchestrator through `orchestrator_extra_settings`).
Each runs `bosun hook signal --window <window>`, which appends one compact line to
`$BOSUN_STATE_DIR/signals/<window>.jsonl` (`lib/signals.py`). The hooks are `async`, so they
never delay the session; the recorder always exits 0 and reports problems to the hook log, as stamped
`ERROR` lines that the watchdog's `log-errors` check alerts. Each file keeps its newest half once it passes
`BOSUN_SIGNALS_MAX_KB` (256), and the newest SessionStart line of the half it lets go when the half kept has
none, since `claude_state.adopt` finds a window's conversation by it. The hooks may run at once (a PermissionRequest, then its Notification), so an
append and a trim hold the window's lock (`<window>.lock` beside its file), and neither loses the other's line.

## What is recorded

| Event | kind | detail | extra |
|---|---|---|---|
| PermissionRequest | tool name | what it runs or touches (`command`, `file_path`, `url`, ...) | `tool_use_id` when the payload has one (none on 2.1.332) |
| PreToolUse | tool name | as for PermissionRequest | `tool_use_id`; `at` to the millisecond; `input_sha`, a digest of the whole input (never the input), by which the phone's decision bridge ties a PermissionRequest to its call ([prompt-answers.md](prompt-answers.md)) |
| PostToolUse, PostToolUseFailure | tool name | | `tool_use_id`; `at` to the millisecond |
| Notification | `notification_type` | the message | |
| Stop | | | `running`: the background tasks still running (type, and `what`: the command or description cut to 80 characters); a shell's whole command too (`command`, redacted), when it is at most 2,000 characters |
| StopFailure | the error type (`rate_limit`, `billing_error`, `authentication_failed`, ...) | the error text | |
| SessionStart | `source` (`startup`, `resume`, `compact`, ...) | | |
| SessionEnd | `reason` | | |

The tool events are recorded only for the tools a permission can ask for (`SIGNAL_CALL_TOOLS` in
`lib/common.sh`: Bash, the file edits, Read, Glob and Grep, WebFetch, WebSearch, AskUserQuestion, ExitPlanMode, MCP tools). They say
which call a waiting window's prompt is about while its transcript still lags the prompt (it did for 4 of 9
prompts on Claude Code 2.1.332): `lib/claude_prompts.py` takes the newest call with a PreToolUse and no
PostToolUse, nor a result in the transcript, as the candidate, with its tool and input a check.

Every line has `at` (UTC), `event` and `session` (Claude's session id); subagent events carry
`agent`. Details are redacted (`lib/redact.py`) and cut to 200 characters. Readers only use lines
of the window's current session (the `sessionId` of its `~/.claude/sessions/<pid>.json` record),
so an earlier Claude's signals never count.

## Who reads them, and what stays primary

Detection stays where it was reliable: the session record's `status` (`waiting`, `shell`, ...) and
the transcript's structured error fields. The signals add what those cannot say:

- `waiting` (watchdog) and the events' waiting line: what the window was asked. The
  PermissionRequest (tool and command) is preferred over the `permission_prompt` notification that
  follows it about 6 s later, whose text is only "Claude needs your permission". The record's own
  `waitingFor` comes first: `dialog open` is a dialog of Claude Code's own (auto mode's setup, `/config`,
  the usage-credits pause), which no hook tells of, so the line names it as such and carries no signal's
  question (`agent_files.at_own_dialog`).
- `long-shell`: which background work keeps the window in `shell` (the last Stop's `running`).
- Waits carried into today's conversation (below): whether the orchestrator's background work is only
  `bosun pr-wait` runs, and their whole commands (the last Stop's `running`).
- `spend-limit`: a StopFailure whose error type is `rate_limit` or `billing_error` and whose text
  names a spend or usage limit counts as a stop when the transcript shows none, until a later Stop
  (a turn finished). The transcript's `apiError: usage_limit_reached` stays the primary signal: a
  StopFailure only has the error type and the text, and `rate_limit` also covers short throttling.
  In a transcript, `billing_error` alone is no credit, not a usage limit (`lib/claude_state.py`'s
  credit category, the watchdog's `no-credit`): a spend limit has been measured as `rate_limit`/429
  with `apiError: usage_limit_reached`, which wins when both are there, and an API key without
  credit as `billing_error`/400 with the text "Credit balance is too low". So the StopFailure
  fallback keeps `billing_error` among its error types but counts it as a stop only when the text
  names a spend or usage limit, which a credit error's does not.

## Waits carried into today's conversation

The orchestrator starts a conversation of its own each day. One still on yesterday's in `shell` (a background
command runs) used to stay there: a restart ends the command, so refresh restarted only an idle Claude, and a
`bosun pr-wait` the orchestrator ran before midnight held the day's start back for hours (learn:2026-12-14/408ekd).
A pr-wait only reads GitHub, and running it again starts the same wait, so `lib/carried_waits.py` lets that one
kind through:

- **Which.** The last Stop of the running conversation (its record's `sessionId`, and no older than its
  `statusUpdatedAt`, less a minute) lists every background task, and each is a shell whose whole `command` is one
  `bosun pr-wait` (any path to `bosun`) with arguments `pr-wait` takes, nothing around it: no `;`, `&`, `|`,
  redirection, `$`, backquote or wrapper. Anything else holds the start back as before: another command, a
  subagent, a command cut short, a list as long as a Stop keeps (5), no Stop line (`BOSUN_HOOK_SIGNALS=0`, an
  agent without these hooks).
- **The start.** The check-in loop's start of today's conversation (`start_todays_conversation`) then calls `bosun
  refresh` in `shell` too, and refresh restarts the orchestrator as for an idle one (`carries_waits`, its
  typing check and `BOSUN_RESTART_MIN_IDLE_SECONDS` included). Before it stops yesterday's conversation, any
  restart from yesterday's into today's (a new day's, or an update's) saves the waits for today's conversation in
  `carried-waits/<window>.json`, or clears what an earlier one saved.
- **The hand-over.** Each tick of the check-in loop (`carried_waits_once`), once the orchestrator runs today's
  conversation, its turn has been over 5 minutes (the morning chores done) and nobody typed in its window lately, sends
  it one prompt that names each wait whole and asks it to start again in the background, as the policy says
  for waiting on PRs, each that still needs doing and is not already running. The file goes once the send went through; one saved for another conversation is dropped. The
  orchestrator decides what to do with each wait's last line, as before.

The other way the proposal named, a pr-wait that ends at the day's boundary, would still leave yesterday's
conversation in `shell` until the wait's `time limit` turn, which the policy answers by running it again.

## What was measured before choosing (2.1.312, a lab session on its own tmux socket)

- A permission prompt sets the record's `status` to `waiting` at the moment the PermissionRequest
  hook fires; the Notification (`permission_prompt`) follows about 6 s later. Answering it sets
  `idle` again.
- Claude Code's own dialogs (2.1.337, a throwaway session on its own tmux socket, 2026-12-06): `/config`
  set the record to `waiting` with `waitingFor` `dialog open`, and closing it set `idle` with no
  `waitingFor`. Its dialog table gives `dialog open` to its setup, consent and settings screens (auto
  mode's other notices among them) and `permission prompt` to a tool's prompt by default. Auto mode's
  setup ("Teach auto mode about your environment?") reads in the binary as a local command, as
  `/config` is, which writes `dialog open`; it is behind a server flag, so that one was not seen live.
  `input needed` (a dialog a plugin opened, an elicitation) stays a prompt to bosun. Its folder trust screen came before any record: no `<pid>.json` until it is accepted.
- A turn that ends with a background subagent and a shell still running: the record says `shell`,
  `claude agents --json` says `busy`, and the Stop hook lists both tasks (`background_tasks`). Each
  wake from the subagent is one more Stop with a new `prompt_id`; `idle_prompt` arrives about a
  minute after a turn ends, also while background work runs.
- A subagent going idle on its own background work fires SubagentStop, not a Notification;
  `agent_needs_input` / `agent_completed` are for background sessions (`claude agents`).
- StopFailure carries `error` (its type) and `last_assistant_message` (the text); a forced
  `max_output_tokens` failure produced it in a headless run. A spend limit arrives as
  `rate_limit` (HTTP 429), so the text is what tells it from throttling.
- `claude agents --json` (1.2 s a call) lists name, pid, sessionId, cwd and status, but no
  `statusUpdatedAt`, and reports a window in `shell` as `busy`. The session records it reads give
  more, so bosun keeps reading them (through `lib/claude_state.py`).

## What still reads the screen

- `bosun send`: whether the input line is empty and whether the pasted prompt was
  rejected (`lib/pane_input.py`); a paste is a screen action, so its checks stay on the screen.
- The check-in loop's login check falls back to the pane's last lines only when the window has no
  transcript to read (`login_ok`, `claude_state.pane_auth_error`).
- A launch that fails shows its last lines in the error (`bosun send`).
