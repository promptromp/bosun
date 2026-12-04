# The phone relay, bosun's side: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** bosun gets the Mac side of the relay. It reads Claude Code's prompts, reports them to the relay as asks,
types the phone's answers, takes a phone message as mine (marked as the phone's), and installs, starts and removes the
relay as a launchd job. Each Mac gets a fixed id and a name I choose.

**Architecture:**

- **One command, `bosun phone`** (`libexec/bosun-phone`), with three subcommands: `report`, `answer` and `relay`. Each
  is a thin layer over pure modules, the same split as quit (`lib/quit.py` / `lib/quit_live.py`):
  - `lib/phone_ids.py` (pure): the deployment id, record names and ask ids, held to the phone's own test vectors;
  - `lib/claude_prompts.py` (pure): what a waiting Claude window asks, from its transcript and signals; the screens
    and the keys that answer it, from facts recorded live;
  - `lib/phone_report.py` (pure): the report from `PhoneFacts`;
  - `lib/phone_live.py`: the facts (`bosun sessions --json`, settings, the idle time, a slow cache) and the command;
  - `lib/phone_answer.py`: the answer as a plan, run over `Ports`;
  - `lib/phone_relay.py`: the bundle, the job and its status.
- **Agent-specific reading goes through the agent's module.** A new `Profile.asks` field (an `AskReader`: read,
  keys, watch) is set only by `lib/claude_state.py`. A window whose agent has none reports a waiting window as a
  `dialog`, and its answers are refused (exit 4). Shared code never branches on an agent's name.
- **Trust.** A phone message is mine and marked as the phone's. It is never genuine, so it is never a quote. The
  phone list sits beside bosun's paste list (`events.note_phone`, `phone.jsonl`), and `activity.who_said` decides
  between them.
- **The relay itself** is the phone session's Swift (`phone/Relay`, plan
  [`phone-relay.md`](phone-relay.md)). This plan installs its signed bundle and runs it from launchd. It changes none
  of its code.

**Tech Stack:** Python 3.13 (mypy --strict), bash 3.2, launchd, tmux, Swift 6 (only Task 6's edits to the phone's tests),
the Tart VM's live suite.

**Spec:** [`docs/design/phone-relay.md`](../design/phone-relay.md): "bosun's side: `bosun phone`", "Trust", "Who
builds what" (the `bosun` window's list) and "Testing". Also "Left for later" item 4, and [`ROADMAP.md`](../../ROADMAP.md),
"The iPhone app", item 1 (a name per Mac).

## Global Constraints

- **Limits** (CLAUDE.md, "Tooling and checks"):
  - Python: McCabe 10, cognitive 15, lizard 60 lines;
  - shell: branches 15, 60 lines per function, script bodies 25 and 120;
  - bash 3.2.

  When a limit trips, split the function. Never raise a limit.

- **Commits:** the hooks run (never `--no-verify`, never `SKIP=`). Each commit ends with the committing model's
  `Co-Authored-By:` line. Fictional data only (acme), and no real names, ids, Team IDs or bundle ids outside
  `app/publisher.json`.
- **What workers never do** (CLAUDE.md, "Never test an install..."):
  - run `install.sh`, `get.sh`, `bosun init`, `bosun update`, `bosun uninstall` or `bosun phone relay on|off` on this
    Mac;
  - load a launchd job;
  - kill a process by pattern;
  - post to Slack.

  The VM parts and `tests/sandbox.sh mac live` are the controller's, within the live budget.

- **The contract** (spec, "What the relay runs"): `bosun phone report --json` prints `"contract": 1` and exits 0
  whenever it could read anything, even with bosun stopped or quit. Fields are only ever added.
  - `mac`: `id`, `name`, and `status` (the phone's `MacStatus`, `version` 1);
  - `asks`: one per waiting window, longest wait first;
  - `watch`: folders.

  Dates are ISO 8601. bosun writes them in UTC with `Z`, as the sample does.

- **An ask's fields:**
  - `id`, `window`, `kind` (`permission` | `question` | `dialog`), `title`, `body`, `options`;
  - `yes` and `no`, for a permission only;
  - `recommended` (1-based), `takesText`, `effect` (at most 300 characters), `category`;
  - `variant` (`timeSensitive` on every kind: a waiting window has stopped its work), `since`, `held`.

  Categories: `ASK_DECIDE`, `ASK_DECIDE_AUTH`, `ASK_CHOICE`, `ASK_CHOICE_NOREC`, `ASK_AT_MAC`. A question has 2 to 6
  options, never an empty one ("Left for later" 4: the phone's `Choice.clean` drops a label that is empty after it is
  trimmed and `|` becomes `/`, which shifts the positions).

- **Ids** (the phone's `RecordName.valid`): non-empty, printable ASCII `0x21`-`0x7e`, at most 255 bytes, and no
  leading `_`. Every ask id the report emits passes it; the relay drops any id that doesn't.
- **The deployment id** passes `Deployment.clean` unchanged:
  - `|` becomes `/`;
  - white space is trimmed;
  - empty becomes `default`;
  - it is cut to 40 characters.

  `mac-<id>` must also be a valid record name.

- **Hold** (spec, "When an ask is sent"): an ask is held while the Mac's last input is under 60 s old and the window
  has waited under 120 s.
- **`bosun phone answer` exits:**
  - 0: typed;
  - 1: typed nothing, so a later answer may try;
  - 3: the ask is gone or changed (also a check that fails after the first key);
  - 4: refused (a dialog, a label that is not the report's own, text where none is taken, an agent with no answer
    keys);
  - 2: usage.

  `--json` prints one object on each path.

- **`--choice` carries the report's own option label:** for a question one of `options`, for a permission the ask's
  `yes` or `no` label (`Yes`, `No` in the sample). There are no lowercase aliases.
- **A message from the phone:**
  - it comes to `bosun send --no-item <window> -` (the relay's fixed argv), with the text on stdin;
  - it is at most 2,000 characters, counted in Python as code points, and not empty;
  - it may not start with `/` after leading white space;
  - a waiting window refuses it, and `send` waits up to `BOSUN_SEND_WAIT_SECONDS` (90).
- **The launchd job** (spec, "The relay's launchd job"):
  - Program: the bundle's executable with `run --bosun <install link> --state <dir> --label <label> --deployment
    <id>` (the relay's engine takes the report's `mac.id` once it has one; `--deployment` is its first pass's);
  - `RunAtLoad`, an unconditional `KeepAlive`, `ThrottleInterval` 10;
  - `LimitLoadToSessionType` `Aqua`, `AbandonProcessGroup`, `AssociatedBundleIdentifiers` (the relay's bundle id);
  - the template's environment, stdin `/dev/null`, one log, `Umask` 63 (077), and no `ProcessType`.
- **Tests make no timing assumptions.** Clocks are injected, and the smoke suite waits on files, logs and exits
  (`wait_for` only as a failsafe).
- **How long things take:**
  - `uv run pytest -n auto --impacted`: seconds to a minute;
  - `tests/smoke.sh --only <id>`: seconds to a few minutes;
  - `(cd phone && swift test --filter <Suite>)`: seconds;
  - `tests/sandbox.sh mac live claude --only prompts`: about 10 minutes and under a dollar.

  Check at about twice that before waiting longer.

## Review Focus

1. **Several unresolved tool calls, or a subagent's prompt.** If the newest permission request names an `agent`, or
   the newest unresolved call's tool and input do not match the request's, the ask is a `dialog`. The newest
   unresolved call is the selector, its tool and input only a check: matching by input took an earlier, answered call
   with the same input in Task 1. Two prompts in a row would otherwise share an id, and the second answer would land
   on the wrong prompt. Test: Task 4, `test_subagent_prompt_is_a_dialog`,
   `test_newest_unresolved_call_checked_by_tool_and_input` and `test_earlier_call_with_same_input_is_not_taken`.
2. **bosun stopped, quit, or with no tmux server.** `bosun phone report --json` still exits 0, with `mac` (`running`
   false) and no asks, because the phone's Start depends on the Mac record. Test: Task 7, smoke section
   `phone-report`, check `report while stopped`; Task 5, `test_no_windows_is_a_mac_and_no_asks`.
3. **The screen changes between keys.** The answer checks the screen again before every key. A change after the
   first key exits 3, never 1, because the relay retries a 1 on another answer. Test: Task 11,
   `test_changed_screen_after_first_key_is_gone_not_retry`.
4. **A phone message is mine, but never a quote.** `is_mine` takes it, while `is_genuine` and the knowledge base's
   quote check refuse it. An answer's `--text` is bosun's paste, so it is not mine either. Test: Task 8,
   `test_phone_message_is_mine_but_not_genuine` and `test_answer_text_is_bosuns_paste`.
5. **Signals off, a window bosun did not launch, or an agent with no answer keys.** No signal means no permission
   kind, so the ask is a `dialog` with `ASK_AT_MAC`, and answering it exits 4. Nothing is guessed. Test: Task 4,
   `test_no_signals_is_a_dialog`; Task 11, `test_agent_without_keys_refuses`.

## What depends on the live facts

Task 1 records what Claude Code really does. Tasks 4 and 10 build on that record: the permission kind and the answer
keys. Until they are built, every ask is a `dialog` and every answer exits 4.

**Recorded on Claude Code 2.1.332** (Task 1's run, 17 passed; `tests/fixtures/claude/prompts/2.1.332/`: `facts.json`,
the raw `observations.jsonl`, the screens with their escapes, the hooks' payloads and transcript snapshots; message,
tool-use and agent ids replaced by placeholders of the same length, the same in every file):

- **The call in the transcript when the prompt shows: not always** (`call_in_transcript_when_shown` and
  `call_in_transcript_at_hook` are both false, each experiment's answer in `observations`). For 4 of the 9 prompts
  (perm-enter, q-digit, q-arrows, q-multi), the snapshot of the transcript taken as soon as the prompt was seen had no
  tool_use of its name and input yet; the subagent's call is in its own transcript, never the main one. In perm-digit
  the call was already there at show (its `call_seen_after_ms`, 112, is only the watch's first poll). The
  recorder's check at PermissionRequest time found the prompt's own call only in perm-digit. The transcript lags the
  prompt, so **Task 4b is needed**.
- **Matching by equal input picks the wrong call.** The recorder at first took the first tool_use whose input equalled
  the payload's: for q-arrows and q-other it returned `toolu_010000000000000000000018`, the call of q-digit, earlier
  and answered, with the identical question. So **a PermissionRequest matches the newest PreToolUse with no
  PostToolUse after it, its tool name and input a check, never the selector** (Task 4b), and Task 4's transcript
  fallback likewise takes the newest unresolved call. The recorder now does the same.
- **`permission_payload_has_tool_use_id`: false**, for the subagent's PermissionRequest too. The payload holds
  `cwd`, `effort`, `hook_event_name`, `permission_mode`, `permission_suggestions` (absent for AskUserQuestion),
  `prompt_id`, `session_id`, `tool_input`, `tool_name` and `transcript_path`.
  - Once the transcript holds the call, its tool name and `tool_input` equal the payload's (in perm-digit), which is
    a check on the newest unresolved call, never a way to find it (the bullet above).
  - The PreToolUse payload 35 to 55 ms earlier carries `tool_use_id`, with the same `tool_name` and `tool_input`. That
    is where Task 4b takes the id from while the transcript lags.
- **`pre_tool_use_is_call`: true** (recorded by the second live run, 2026-12-05). For every window prompt, the newest
  PreToolUse line of its tool in bosun's signals named the call the transcript ends with. That run asked only Bash
  permissions and AskUserQuestion; Read, Glob and Grep, which the signal's matcher also covers, were not run live.
- **`status_updated_at_stable`: true.** `statusUpdatedAt` in `~/.claude/sessions/<pid>.json` did not change over
  20 s of waiting, so the `dialog` key `wait-<ms>` can use it.
- **`subagent_unresolved_is_agent_call`: null (not settled): a background agent, with an empty list of unresolved
  calls. A foreground subagent was not seen, so that case stays `dialog`.**
  - The Agent call was backgrounded ("Backgrounded agent"). The main turn ended with "done", and when the
    subagent's Bash prompt showed, the main transcript had no unresolved call (`unresolved_at_show: []`).
  - The screen's header was "Bash command · from the general-purpose agent".
  - The subagent's PreToolUse and PermissionRequest carry `agent_id` and `agent_type`, so a subagent's prompt stays a
    `dialog`. Task 4b's hook keeps `agent_id`, so that a subagent's call is never taken for the window's own.
  - Claude Code also fires SubagentStop for its own helper after a turn (`agent_type` empty, a suggested next
    prompt in `last_assistant_message`). That is no subagent of the user's.
- **The Bash permission's screen.**
  - It says "Do you want to proceed?", then four rows:
    1. "Yes"
    2. "Yes, and always allow access to <dir>", with "from this project" wrapped onto the next line
    3. "Yes, and switch to auto mode · auto mode handles these prompts for you"
    4. "No"
  - Under the rows: "Esc to cancel · Tab to amend · ctrl+x ctrl+k twice to stop background agents".
  - This version has no "No, and tell Claude what to do differently" row, so a row's digit is read from the screen.
- **The keys of the Bash permission** (`permission.keys`):
  - `1` selects and also submits: yes.
  - Enter on the default is yes as well.
  - Esc rejects. The screen shows "Interrupted · What should Claude do instead?", and the window is idle again.
  - `4` (No) rejects the same way at once and opens no text field. Text typed after it lands in the input box as a
    new prompt, and Enter sends it as a plain user message, not in the tool_result.
  - So "no, with text" is `4`, then the text sent as an ordinary prompt (`takes_text`).
- **The signals of the Bash permission.**
  - The PermissionRequest signal comes at once (bosun's signals: kind `Bash`, detail the command).
  - The `permission_prompt` Notification came only about 6 s later, and never for a prompt answered sooner.
  - So the permission kind rests on the PermissionRequest signal, not the Notification.
- **AskUserQuestion's signals** (`question.signal`: `none`): no Notification fires, so no `elicitation_dialog`.
  Instead it fires a PermissionRequest for the tool `AskUserQuestion` (bosun's signals: kind `AskUserQuestion`).
- **AskUserQuestion's screen.**
  - The question, then the options numbered, each with its description under it. "(Recommended)" stays in the label
    on screen.
  - Then "N. Type something.", a rule, and "N+1. Chat about this".
  - Under them: "Enter to select · Tab/Arrow keys to navigate · Esc to cancel".
- **AskUserQuestion's keys.**
  - `question.pick`: `digit`. For one question, a digit picks and submits: `2` returned `Banana (Recommended)`, the
    label with its suffix.
  - Down, Down, Enter picked Cherry.
  - `question.other_row` is `4. Type something.` Its digit keeps the menu up with a text field, and the typed text
    is sent by Enter ("Durian"). The tool_result then reads "The user answered: …".
  - `question.multi_tabs`: true. Two questions show the tabs `← ☐ Fruit ☐ Color ✔ Submit →`. A digit answers the
    current tab and moves to the next, and Enter on Submit sends.

**Order:** the tasks run one after another, in plan order (1, 2, 3, 4, 4b if needed, 5 to 13, 15). They share
`pyproject.toml`, `lib/file_tables.py`, `lib/common.sh` and `bin/bosun`, and some depend on others: 3 on 2, 9 on 7
and 8, 12 on 3 and 7, 13 on 12. Only Task 1's VM run may overlap with later tasks.

**Not built here:** the name field in bosun.app's Settings window. It waits for install-feedback item 4; until then
the name is set by `bosun init` and `bosun settings set`.

---

### Task 1: The live facts: Claude Code's prompts in the VM

**Files:**

- Modify: `tests/sandbox/live.sh`, adding a new part:

  ```
  part prompts "Claude Code's prompts recorded: screens, keys, transcript timing" needs install paid covers 'lib/claude_state.py,lib/signals.py,lib/pane_input.py,lib/screen_text.py'
  ```

  It goes after `windows` and needs only `install`. `part_prompts` launches its own window, `acme-prompts`, in the
  default permission mode (the world's repo windows run `--permission-mode auto` and never prompt). It drives the
  window with `bosun send --no-item` and records:

  - **the Bash permission:** the screen (`capture-pane -e -p`), the transcript's tail at the moment the prompt shows,
    the raw PermissionRequest and permission_prompt Notification payloads (a recording hook beside bosun's: does
    the payload carry `tool_use_id`, `agent_id`?), and whether `statusUpdatedAt` in `~/.claude/sessions/<pid>.json`
    stays the same while it waits;
  - **the keys, one prompt each:** a digit (does it select, does it also submit?), Enter on the default, Esc, and the
    "No, and tell Claude what to do differently" path with text typed after it. The screen and the transcript after
    each key;
  - **AskUserQuestion:** one question with three options, one with a description and "(Recommended)" on a label. The
    screen, which signal fires (elicitation_dialog or none), the keys (digit, arrows plus Enter, the "Type something"
    or "Other" row and its text), and a multi-question call (its tabs);
  - **a subagent's permission prompt:** whether the main transcript's unresolved call is then the Agent call.
- Create: `tests/fixtures/claude/prompts/<claude version>/` (written by the part, copied back by the controller):
  `facts.json`, `screens/*.txt` and `payloads/*.json`. The fixtures are named by version, the way
  `tests/fixtures/agy/` is. `facts.json` holds:

  ```
  {"claude": "<version>", "call_in_transcript_when_shown": bool, "permission_payload_has_tool_use_id": bool,
   "status_updated_at_stable": bool, "subagent_unresolved_is_agent_call": bool,
   "permission": {"keys": {"yes": [...], "no": [...], "text": {"pick": [...], "submit": [...]}}, "markers": [...]},
   "question": {"signal": "...", "pick": "digit|arrows", "other_row": "...", "multi_tabs": bool, "markers": [...]}}
  ```

- Modify: `tests/vm_selection.txt`, adding `minutes live/prompts 6.0`.
- Later entries, added by the step that makes their file (a glob that matches nothing fails
  `test_vm_selection.py`): Step 2 adds `tests/fixtures/claude/prompts/**` to the part's `covers`, and Task 4 adds
  `lib/claude_prompts.py`.

- [x] **Step 1:** Write `part_prompts` and its `covers`. `uv run pytest tests/unit/test_vm_selection.py -q` passes,
  and `tests/sandbox.sh mac live claude --list --only prompts` names `install,prompts`.
- [x] **Step 2:** The controller runs `tests/sandbox.sh mac live claude --only prompts` and copies the recorded
  folder into `tests/fixtures/claude/prompts/<version>/`. Add that glob to the part's `covers`, add
  `ignore tests/fixtures/claude/**` to `tests/smoke_selection.txt` (the unit tests read the fixtures; no smoke
  section does), and run `uv run pytest tests/unit/test_vm_selection.py tests/unit/test_impacted_rules.py
  tests/unit/test_smoke_selection.py -q`.
- [x] **Step 3:** Read `facts.json`. Write each answer into "What depends on the live facts" above, as a line under
  that heading. If `call_in_transcript_when_shown` is false, or the transcript's call cannot be told from the
  payload's, add Task 4b below. Whatever the run did not settle stays "dialog / exit 4".
- [x] **Step 4:** Commit `live: Claude Code's prompts recorded in the VM, the facts the phone's answers rest on`.

### Task 2: Ids: the deployment, record names and ask ids

**Files:**

- Create: `lib/phone_ids.py` (pure):
  - `clean_deployment(text: str) -> str` follows the phone's rule. Python counts code points, the phone counts
    graphemes. The two agree on every vector, and `valid_deployment` refuses an id where they could differ;
  - `valid_record_name(name: str) -> bool`;
  - `valid_deployment(id: str) -> bool`: a valid record name, `mac-<id>` valid, `clean_deployment(id) == id`, and
    ASCII only;
  - `ask_id(key: str, pid: int, session: str) -> str` is `<key>:<pid>:<session>`. A part outside `[A-Za-z0-9_-]+` is
    replaced by its sha256 hex, cut to 32 characters, and so is a part that starts with `_` or a key longer than 100
    bytes. The result always passes `valid_record_name`, and stays under 255 bytes.
- Test: `tests/unit/test_phone_ids.py`. It reads the phone's vector files in place:
  `phone/Tests/CodecTests/Fixtures/deployment-clean.json` and `record-name.json`.
- Modify: `pyproject.toml`'s `impacted_map`, adding `phone/Tests/CodecTests/Fixtures/*=tests/unit/test_phone_ids.py`.

- [ ] **Step 1:** The failing tests:
  - `test_deployment_clean_vectors`: every case of `deployment-clean.json`;
  - `test_record_name_vectors`: every case of `record-name.json`, `valid` and `validMac`;
  - `test_ask_id_is_always_a_record_name`: for keys `toolu_01A`, `wait-1796376300000`, `"a b|c"`, `_x`, 300
    characters of `é` and 300 of `a`, the result passes `valid_record_name`;
  - `test_ask_id_keeps_a_clean_key`: `ask_id("toolu-0001", 4242, "session-a") == "toolu-0001:4242:session-a"`;
  - `test_valid_deployment_refuses_what_clean_changes`: `" acme "`, `"a|b"`, 41 characters and `"café"` are refused.
- [ ] **Step 2:** `uv run pytest tests/unit/test_phone_ids.py -q` fails.
- [ ] **Step 3:** Implement the four signatures.
- [ ] **Step 4:** The tests pass. `uv run pytest tests/unit/test_impacted_rules.py -q` passes.
- [ ] **Step 5:** Commit `phone ids: the deployment and ask ids, held to the phone's own vectors`.

### Task 3: A name and a fixed id per Mac: `BOSUN_MAC_NAME`, `BOSUN_DEPLOYMENT`

**Files:**

- Modify: `lib/common.sh` (`load_config`) and `examples/generic/bosun.env`: `BOSUN_MAC_NAME=""` and
  `BOSUN_DEPLOYMENT=""`, with a comment each. The defaults are equal in both files, and `""` means unset (the
  config test checks this).
- Modify: `lib/settings.py`, adding `Setting("BOSUN_MAC_NAME", "This Mac's name on the phone", _mac_name,
  frozenset())`. `_mac_name` refuses more than 40 code points, `|` and control characters, and refuses white space
  at either end. Neither side ever cuts a name it accepted. `BOSUN_DEPLOYMENT` is not offered: it is fixed.
- Modify: `lib/init_plan.py`. `Answers` gains `mac_name: str` (recommended: the Mac's `ComputerName`, cut and checked
  as above) and `deployment: str`. `env_groups` writes both. `deployment` is written only on a new install, by
  `init_plan.deployment_from(local_host_name) -> str`: lower-cased, checked by `phone_ids.valid_deployment`, and
  `default` if that fails. Task 12's `relay on` uses the same function. `lib/init_detect.py` reads both names
  with `scutil --get ComputerName` and `scutil --get LocalHostName` (`stdin=DEVNULL`). `lib/init_wizard.py` asks for
  the name, with the recommendation already filled in, and `ALWAYS_ASKED` grows by one.
- Modify: `tests/sandbox/fresh_user.sh`, so the Docker first-day walk answers the new question.
- Create: `tests/sandbox/macos/scutil`, a stand-in that answers `--get ComputerName` with `Acme laptop` and
  `--get LocalHostName` with `acme-laptop`, and exits 1 otherwise. Add a check of the real one to
  `tests/install_e2e.sh` in the part that runs `init` (CLAUDE.md, "A macOS tool bosun starts to use").
- Modify: `docs/design/init.md`'s answers table.
- Test: `tests/unit/test_settings.py`, `tests/unit/test_init_plan.py`, `tests/unit/test_init_detect.py`.

- [ ] **Step 1:** The failing tests:
  - `test_mac_name_is_offered_and_checked`: `"Acme laptop"` passes; `"a|b"`, `" x"`, 41 characters and `"a\tb"` are
    refused;
  - `test_deployment_is_not_a_setting`;
  - `test_init_recommends_the_computer_name`;
  - `test_init_writes_a_deployment_only_when_new`: an existing `bosun.env` without `BOSUN_DEPLOYMENT` keeps it unset;
  - `test_deployment_from_local_host_name_is_checked`: `"Acme's MacBook"` becomes a valid id or `default`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement. Run `uv run python tools/contract_samples.py`: `settings get --json` lists the new key,
  so the app's fixture changes.
- [ ] **Step 4:** The unit tests pass, and so do `tests/smoke.sh --only settings,example-configs,config-loading`,
  `tests/sandbox.sh init` (Docker) and `(cd app && swift test -Xswiftc -warnings-as-errors)`
  over the regenerated fixture.
- [ ] **Step 5:** Commit `A name per Mac for the phone, and a fixed id set once at setup`.

(plan's call) An existing install has no `BOSUN_DEPLOYMENT`. `bosun phone relay on` writes it once, with
`init_plan.deployment_from`, before it renders the job. It writes `bosun.env` through `init_plan.set_settings` and
`init.write_with_backup` under the settings lock, as `settings set` does. Until then the report says `default`. No `CONFIG_ADDED` entry is
needed, because nothing changes for an install that never turns the relay on.

### Task 4: What a waiting Claude window asks

**Files:**

- Modify: `lib/agent_files.py`, adding the shared types, so that the report and the answer never import an agent's
  module:
  - `@dataclass(frozen=True) class Ask`: `key`, `kind`, `tool`, `title`, `body`, `options: tuple[str, ...]`,
    `yes: str | None`, `no: str | None` (a permission's option labels, as the recorded screen shows them, from
    `facts.json`), `recommended: int | None`, `takes_text`, `effect`, `started: datetime`;
  - `@dataclass(frozen=True) class PendingCall`: `id`, `tool`, `input`, `at` (named so, because
    `claude_state.ToolCall` already exists);
  - `@dataclass(frozen=True) class AnswerKeys`: `yes`, `no`, `text_pick`, `text_submit` (key tuples) and
    `question: Callable[[int], tuple[str, ...]]`.
- Create: `lib/claude_prompts.py` (pure):
  - `read_ask(window, unresolved: Sequence[PendingCall], signals: Signals, waiting_since: datetime | None, now) -> Ask | None`;
  - `unresolved_calls(entries) -> list[PendingCall]` (a `tool_use` with no `tool_result` after it, main transcript only).
- Modify: `lib/agent_files.py`, also adding `AskReader` and `Profile.asks: AskReader | None = None`. Its fields:
  - `read: Callable[[Mapping[str, Any], Path, str], Ask | None]` (the window's `sessions --json` agent entry, the
    state folder, the window's name);
  - `watch: Callable[[Path], tuple[Path, ...]]`;
  - `keys: AnswerKeys | None = None` and `shows: Callable[[Ask, str], bool] | None = None`. Both stay `None` until
    Task 10, so every answer exits 4 until then.
- Modify: `lib/claude_state.py`. `PROFILE.asks` reads the transcript tail (through `TranscriptReader`) and the
  window's `Signals`. `watch` gives the signals folder and `~/.claude/sessions`.
- Modify: `lib/signals.py`. A PermissionRequest line keeps `tool_use_id` when the payload has one (Task 1). This is
  an added field: old lines read as before.
- Regenerate: `lib/agent_profiles.tsv`, with `uv run python lib/agent_state.py profiles > lib/agent_profiles.tsv`, if
  the profile printer lists the new field.
- Modify: `tests/sandbox/live.sh`, adding `lib/claude_prompts.py` to part `prompts`' `covers`; and `pyproject.toml`'s
  `impacted_map`, adding `tests/fixtures/claude/**=tests/unit/test_claude_prompts.py` (the fixtures already run every
  test, so the line only documents it).
- Test: `tests/unit/test_claude_prompts.py`, over transcripts and signals built from Task 1's `payloads/`.

The rules (spec, "What counts as which kind", with the plan's numbers):

- **`permission`:** all of these hold:
  - the newest asking signal, in a window from `waiting_since - 30 s` (bounded below by the last Stop, StopFailure
    or SessionStart), is a PermissionRequest;
  - it has no `agent`;
  - its tool equals the call's tool;
  - the call is the one whose id the signal names, or else the newest unresolved call, whose tool and input must
    match the request's: they are a check, never the selector, since an earlier answered call can have the same input
    (Task 1, 2.1.332). With no match it is a `dialog`.

  Its title and effect come from a table keyed by tool:

  | Tool | Title | Effect |
  |---|---|---|
  | `Bash` | `Run a command in <window>` | `Runs this command in <window>'s folder, once.` |
  | `Edit`, `Write` | `Change a file in <window>` | `Changes <path>, once.` |
  | `WebFetch` | `Fetch a page in <window>` | `Fetches <url>, once.` |
  | `mcp__<server>__<tool>` | `Use <server> in <window>` | `Calls <tool> on <server>, once.` |
  | anything else | `<tool> in <window>` | `""` |

  The body is the tool input's `ASK_FIELDS` value, redacted and cut at 600 characters. `takes_text` comes from
  `facts.json`.

- **`question`:** an unresolved `AskUserQuestion` call with exactly one question, 2 to 6 options, no `multiSelect`,
  and no label that `Choice.clean` would empty. Its title is the question, and its body is the options'
  descriptions, one per line. `recommended` is the 1-based position of the one label that ends in `(Recommended)`,
  and is absent if none or several do. The effect is `Answers <window>'s question.` (plan's call).
- **`dialog`:** anything else that waits. Its key is the one unresolved call's id, or
  `wait-<ms>` with no call: `statusUpdatedAt` if Task 1 found it stable through a wait, else the time of the first
  asking signal since the wait began. Either way one wait keeps one key across reports. Its title is `<window> needs you at the Mac`, and its body is the
  newest asking notification's detail.
- **None:** with no unresolved call and under 5 s of waiting, the window is left out of this report. The signal may
  still be on its way.

- [ ] **Step 1:** The failing tests:
  - `test_bash_permission_from_recorded_payload`: the key is the call's id; the title is `Run a command in acme-api`;
  - `test_permission_needs_the_newest_signal_to_be_the_request`;
  - `test_no_signals_is_a_dialog`;
  - `test_subagent_prompt_is_a_dialog`;
  - `test_newest_unresolved_call_checked_by_tool_and_input`: two unresolved calls, the newest taken when its tool and
    input match the request's, a `dialog` when they do not;
  - `test_earlier_call_with_same_input_is_not_taken`: q-digit's answered call and q-arrows' with the same question
    (Task 1's payloads) give q-arrows' id;
  - `test_question_three_options_recommended`: `recommended == 2` for `["CSV", "JSON (Recommended)", "Parquet"]`,
    and the label sent is `JSON`, with the suffix stripped;
  - `test_question_blank_option_is_a_dialog`, `test_question_seven_options_is_a_dialog`,
    `test_multiselect_is_a_dialog`;
  - `test_dialog_key_without_call_is_wait_ms`;
  - `test_one_prompt_keeps_its_id`: the same transcript and signals read at three times give one key (spec,
    "Testing");
  - `test_two_prompts_in_a_row_get_different_ids`: two Bash prompts, the first answered, give two keys;
  - `test_fresh_wait_without_call_is_left_out`;
  - `test_effect_is_at_most_300` (299 characters and `…`).
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement. `uv run pytest tests/unit/test_agent_names.py tests/unit/test_agent_input.py -q` passes.
- [ ] **Step 4:** All of the above pass.
- [ ] **Step 5:** Commit `claude: what a waiting window asks, read from its transcript and signals`.

### Task 4b (needed: Task 1 found the call missing from the transcript when the prompt shows): the call id from a hook

**Files:**

- Modify: `lib/signals.py` and `lib/common.sh` (`signal_hook_settings`). An async `PreToolUse` hook records
  `{"event":"PreToolUse","kind":<tool>,"tool_use_id":...}`, only for the tools a permission can ask for, with
  `agent_id` when the payload has one (a subagent's call, which is never the window's own: Task 1, 2.1.332).
- Modify: `lib/claude_prompts.py`. A PermissionRequest matches the newest PreToolUse with no PostToolUse after it
  (and no `agent_id`), with tool name and input as a check, never as the selector: an earlier call with the identical
  input, already answered, matched by input in Task 1 (q-arrows and q-other took q-digit's call). With no PreToolUse
  line, Task 4's transcript fallback likewise takes the newest unresolved call.
- Test: `test_call_from_pre_tool_use_when_transcript_lags` and `test_newest_pre_tool_use_not_an_earlier_equal_one`.
  `tests/sandbox/live.sh` `part_prompts` checks it again.

- [ ] **Step 1:** The failing test `test_call_from_pre_tool_use_when_transcript_lags`, and
  `test_pre_tool_use_line_keeps_the_id` in `tests/unit/test_signals.py`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_claude_prompts.py tests/unit/test_signals.py -q` fails.
- [ ] **Step 3:** Implement. The hook is async, so it never slows a tool.
- [ ] **Step 4:** They pass, and the controller runs `tests/sandbox.sh mac live claude --only prompts` again.
- [ ] **Step 5:** Commit `signals: the tool call's id from an async PreToolUse hook`.

### Task 5: The report, pure

**Files:**

- Create: `lib/phone_report.py`:
  - `@dataclass(frozen=True) class PhoneFacts`: `deployment`, `mac_name`, `bosun_version`, `running: bool`,
    `since`, `schedule`, `wake_needs_password: bool | None`, `update_available: bool | None`,
    `idle_seconds: float | None`, `now`, `windows: tuple[WindowFacts, ...]`, `watch`;
  - `WindowFacts`: `name`, `agent`, `version`, `pid`, `session`, `status`, `status_since`, `item_title`,
    `ask: Ask | None` (the ask's id is `phone_ids.ask_id(ask.key, pid, session)`);
  - `report(facts) -> dict[str, Any]`;
  - `CONTRACT = 1`.
- Test: `tests/unit/test_phone_report.py`.

The pieces:

- **`mac`:** `id` and `name` are the deployment, or `default` when it is unset (the phone's `mac.name` is the record's
  key; the sample has `acme-laptop` in both).
- **`status`:**
  - `name` is `BOSUN_MAC_NAME`, left out when blank;
  - `activity`: a window that is busy or in shell is `working`, a waiting one is `waiting`, and the rest are `idle`.
    `doing` is the ask's title for a waiting window, else the active item's title, cut to 60 characters;
  - each entry of `agents` gives `outdated`, the number of its windows below the newest version that agent runs;
  - `closed` is left out: the relay owns it;
  - `updateAvailable` and `wakeNeedsPassword` are left out while unknown.
- **`asks`:** longest wait first. The category is `ASK_DECIDE_AUTH` for a permission, `ASK_CHOICE` or
  `ASK_CHOICE_NOREC` for a question, and `ASK_AT_MAC` for a dialog. `variant` is `timeSensitive` on every kind. `held` follows the hold rule (an unknown idle
  time means not held). `since` is `status_since`, else the call's start, else `now`.

- [ ] **Step 1:** The failing tests:
  - `test_no_windows_is_a_mac_and_no_asks`;
  - `test_asks_longest_wait_first`;
  - `test_held_under_60_idle_and_120_waited`, with three cases at 59/119, 60/0 and 0/120 s;
  - `test_unknown_idle_is_not_held`;
  - `test_every_ask_id_is_a_record_name`, over a property-style list of odd keys and sessions;
  - `test_unset_deployment_is_default`;
  - `test_blank_name_is_left_out`;
  - `test_outdated_counts_older_windows`;
  - `test_question_category_follows_recommended`;
  - `test_variant_is_time_sensitive_on_every_kind`;
  - `test_unknowns_are_left_out_not_false`;
  - `test_kinds_are_strings_and_names_never_empty` (the spec's smaller items: a `kind` that is not a string, an
    empty `mac.name`; bosun never sends either).
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** They pass.
- [ ] **Step 5:** Commit `phone report: the asks and the Mac's status for the relay, pure`.

### Task 6: The contract sample: `phone-report.json` from bosun's own builder

**Files:**

- Modify: `tools/contract_samples.py`:
  - `phone_samples() -> dict[str, Any]` returns `{"phone-report.json": phone_report.report(SAMPLE_FACTS)}`;
  - `write_phone(folder=PHONE_FIXTURES)` writes only that file into `phone/Tests/CodecTests/Fixtures/` and deletes
    nothing there (the folder holds the hand-written vectors);
  - `write()` for the app's folder is unchanged, and never gets the phone's sample;
  - the CLI writes both.
- `SAMPLE_FACTS` keeps the sample's values, which the phone's tests pin:
  - the ids `toolu-0001:4242:session-a` and `toolu-0002:4243:session-b`;
  - mac `acme-laptop`, name `Acme laptop`, bosunVersion `2026.12.1`;
  - schedule MTWRF 09:00-18:00 with start at login;
  - permission `Yes`/`No` with `takesText` true;
  - question `[CSV, JSON, Parquet]` with recommended 2;
  - the dialog held;
  - `watch: ["/Users/me/.local/state/bosun/signals"]`.

  It changes three things the old hand-written sample got wrong:

  - the dialog's window becomes `acme-docs` and its id `wait-1796376300000:4244:session-c` (2026-12-04T09:25:00Z, its `since`), so there is one ask per
    window and the id is one bosun makes;
  - `acme-web` joins `windows` as the `working` window, with "Running the invoice-exporter tests";
  - the titles and effects become the builder's.
- Modify: the phone's tests that pin what changed, and no others (the owner's ruling; the PR description lists
  them):
  - `phone/Tests/CodecTests/RelayReportTests.swift`'s windows and activity;
  - the old dialog id `notif-0003:4244:session-c` in `RelayEngineRefusalTests.swift`, `RelayEngineTests.swift` and
    `RelayEngineStoreFailedTests.swift`;
  - any test that `grep -rn` in `phone/Tests` finds pinning the old titles or effects.
- Modify: `tests/unit/test_contract_samples.py` and `pyproject.toml`
  (`phone/Tests/CodecTests/Fixtures/phone-report.json=tests/unit/test_contract_samples.py`).

- [ ] **Step 1:** The failing tests:
  - `test_phone_report_sample_is_current`: the file equals `phone_samples()`;
  - `test_write_phone_keeps_the_vectors`: with a temporary folder holding `deployment-clean.json`, both files stay;
  - `test_app_samples_have_no_phone_report`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement, run `uv run python tools/contract_samples.py`, and make the Swift edits.
- [ ] **Step 4:** The unit tests pass, and `(cd phone && swift test -Xswiftc -warnings-as-errors)` passes.
- [ ] **Step 5:** Commit `contract: the phone report's sample written from bosun's builder`.

### Task 7: `bosun phone report`, live

**Files:**

- Create: `libexec/bosun-phone` with only `report [--json]`, which runs `lib/phone_live.py`. Its `# Usage:` header
  lists only what is built; Tasks 11 and 12 add `answer` and `relay` to the header and the dispatch.
- Create: `lib/phone_live.py`:
  - `facts(env, now) -> PhoneFacts`, from `bosun sessions --json`, `settings.view`, the active item per window
    (`activity`) and the tmux session's creation time. `bosun_version` is
    `update_check.version_at(versions.commit_of(BOSUN_ROOT), <the install repo's local tags>)` (no network), else the
    commit's short id;
  - `idle_seconds()`, from `HIDIdleTime` in `ioreg -c IOHIDSystem -d 4` (`stdin=DEVNULL`), in nanoseconds;
  - the slow cache, `$BOSUN_STATE_DIR/phone-slow.json`. A detached child refreshes `updateAvailable` (every 6 h,
    through `update_lookup`) and `wakeNeedsPassword` (every 10 min). The wake check runs the same `sudo -n -l pmset
    <wake args>` as `libexec/bosun-settings` (line 131), moved into one function both call, never copied.
    The report never waits for it, so the first report leaves both out (plan's call).
- Modify: `tests/sandbox/macos/ioreg`. It also answers `-c IOHIDSystem` with a `HIDIdleTime`, from
  `$BOSUN_TEST_IDLE_NS` (default 0).
- Modify: `lib/file_tables.py`, adding `("phone-slow.json", WORKING)` and its `.phone-slow.json.*` row.
- Modify: `bin/bosun`'s usage line, `docs/commands.md`'s table, and `tests/smoke.sh`, adding section `phone-report`:

  ```
  section phone-report "bosun phone report: the Mac and its asks, also while stopped" covers 'libexec/bosun-phone,lib/phone_live.py,lib/phone_report.py,lib/claude_prompts.py,lib/phone_ids.py'
  ```

- Test: `tests/unit/test_phone_live.py` (the ioreg parse, the cache's ages), and the smoke section's checks.

- [ ] **Step 1:** The failing checks:
  - unit: `test_idle_from_ioreg_text`, `test_idle_unreadable_is_none`, `test_slow_cache_stale_starts_refresh`;
  - smoke:
    - `report while stopped` exits 0 with `asks == []` and `running == false`;
    - `report with a waiting fake window` has one `dialog` (the fake Claude's transcript has no call);
    - `report ids are record names`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `tests/smoke.sh --only phone-report` passes, and so do the unit tests and
  `tests/unit/test_smoke_covers.py`.
- [ ] **Step 5:** Commit `bosun phone report: what the relay sends the phone`.

### Task 8: A phone message is mine, marked as the phone's

**Files:**

- Modify: `lib/events.py`. `note_phone(state_dir, window, text, now)` writes `phone.jsonl` beside `pasted.jsonl`,
  with the same hours and keep (30 h, 500). `phone_hashes(...)`, and a CLI subcommand `phone`. `speaker(...)` fills
  `Speaker.phone`.
- Modify: `lib/activity.py`. `who_said(text, pasted=(), phone=(), drain_prompt="") -> Literal["you", "phone"] |
  None`: a hash on the paste list wins, so it is `None`. `is_mine` is `who_said(...) is not None`, and takes a new
  `phone` parameter.
- Modify: `lib/approvals.py`. `Speaker` gains `phone: frozenset[str] = frozenset()`, and `is_genuine` requires
  `"you"`. Reword the docstrings that say "sent from my phone" / "(Remote Control)": Remote Control prompts stay
  mine; a relay message is the phone's and is not genuine. Do the same in `lib/knowledge.py`'s `quote_verified`
  docstring, `lib/activity.py` (line 79), `lib/hook.py` (line 21) and `docs/design/approvals.md` (lines 120 and
  339).
- Modify: `lib/hook.py`. `record_prompt` reads both lists. A phone message is recorded with `via: "phone"` on the
  user-said entry. Run `tests/unit/test_store_formats.py`; if the digest moves, this is a format change (CLAUDE.md, "A
  data format change") and the tag moves to the entry's text prefix `"(from the phone) "` instead (plan's call).
- `phone.jsonl` lives in `events/`, beside `pasted.jsonl`, which `("events", WORKING)` in `lib/file_tables.py`
  already covers: no new row.
- Test: `tests/unit/test_activity.py`, `test_approvals.py`, `test_events.py`, `test_hook.py`, `test_knowledge.py`.

- [ ] **Step 1:** The failing tests:
  - `test_phone_message_is_mine_but_not_genuine`;
  - `test_answer_text_is_bosuns_paste` (on both lists, the paste wins);
  - `test_phone_quote_is_refused_by_knowledge`;
  - `test_hook_tags_phone_said`;
  - `test_phone_list_keeps_as_long_as_pasted`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** They pass, and so does `tests/smoke.sh --only events`.
- [ ] **Step 5:** Commit `trust: a phone message is mine, marked as the phone's, never a quote`.

### Task 9: `bosun send` from the relay: the phone's note, `/` and 2,000

**Files:**

- Modify: `bin/bosun`. The relay's plist sets `BOSUN_VIA_RELAY=1` (Task 12). `bin/bosun` keeps it for `send` and
  `phone` and unsets it before it runs any other command, so that `bosun start` from the phone never starts the
  tmux server, and with it every window, carrying it (plan's call, below).
- Modify: `libexec/bosun-send`. With `BOSUN_VIA_RELAY=1`, `--no-item`, and the message from `-`:
  - the text is checked by `activity.phone_message_problem(text) -> str | None`: empty, over 2,000 code points, or
    starting with `/` after white space;
  - it is noted with `events.py phone` instead of `pasted`.

  Every other send is unchanged: delegate, check-in and `live.sh`'s `/clear` still send `/` commands.

- Modify: `lib/guard.py`. The orchestrator is denied `bosun phone answer`, `bosun phone relay on|off`, and any
  command that sets `BOSUN_VIA_RELAY`.
- Modify: `tests/fixtures/corpus/`, if a guard decision moves; say why in the commit.
- Test: `tests/unit/test_activity.py` (`test_phone_message_problem_*`), `tests/unit/test_guard.py`, and smoke checks
  in section `phone-report` or a new `phone-send` section that `covers 'libexec/bosun-send,bin/bosun'`.

- [ ] **Step 1:** The failing tests:
  - unit:
    - `test_phone_message_problem_refuses_slash_after_space`;
    - `test_phone_message_problem_counts_code_points` (2,000 `é` pass, 2,001 fail);
    - `test_guard_denies_phone_answer_and_via_relay`;
  - smoke:
    - `via relay notes the phone`, where `phone.jsonl` gains the hash and `pasted.jsonl` doesn't;
    - `via relay refuses /model`;
    - `via relay is not inherited by start`, where the fake window's environment has no `BOSUN_VIA_RELAY`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement. `tools/bash32_hook.sh` passes.
- [ ] **Step 4:** They pass.
- [ ] **Step 5:** Commit `send: a message from the relay is the phone's, at most 2,000 characters and never a /command`.

### Task 10: The keys that answer a Claude prompt

**Files:**

- Modify: `lib/claude_prompts.py`. These are constants and readers, all taken from Task 1's `facts.json` and never
  guessed:
  - `PERMISSION_YES`, `PERMISSION_NO` and `PERMISSION_TEXT` (`4`, the "No" row; the text then goes as a new prompt of
    its own, `AnswerKeys.text_as_prompt`, since 2.1.332's dialog has no "No, and tell Claude" row);
  - `question_keys(position) -> tuple[str, ...]`;
  - `screen_shows(ask, screen_text) -> bool`, which recognises the recorded screen by its markers, not by Claude
    Code's version number.
- Modify: `lib/claude_state.py`. `PROFILE.asks` gets `keys=AnswerKeys(...)` built from these constants, and
  `shows=screen_shows`.
- Test: `tests/unit/test_claude_prompts.py`, over `tests/fixtures/claude/prompts/<version>/screens/*.txt`.

- [ ] **Step 1:** The failing tests:
  - `test_keys_match_recorded_facts`: each constant equals `facts.json`'s;
  - `test_screen_shows_recorded_permission`, and the same for the question;
  - `test_screen_shows_refuses_after_answer` (the screen recorded after the key);
  - `test_unknown_screen_is_not_shown`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement. A fact Task 1 left open has no constant, and its kind answers exit 4.
- [ ] **Step 4:** They pass.
- [ ] **Step 5:** Commit `claude: the keys that answer its prompts, from what the VM recorded`.

### Task 11: `bosun phone answer`

**Files:**

- Create: `lib/phone_answer.py`:
  - `find(wanted_id, asks: Mapping[str, tuple[str, Ask]]) -> tuple[str, Ask] | None`: the window and ask whose id,
    rebuilt as the report does (`ask_id(ask.key, pid, session)`), equals `wanted_id`;
  - `plan(found: tuple[str, Ask] | None, choice: str | None, text: str | None, keys: AnswerKeys | None) -> Plan |
    Refusal`;
  - `run(plan, ports: Ports) -> Outcome`.

  `Ports` holds: `lock(timeout) -> bool`, `asks() -> Mapping[str, tuple[str, Ask]]` (every waiting window's ask by
  rebuilt id, from `sessions --json` and `Profile.asks`), `read_ask(window) -> Ask | None`, `screen(window) -> str`,
  `press(window, key)`, `paste(window, text)` (through `pane_input`, noted as bosun's paste first), and `now()`.

- Modify: `lib/phone_live.py`, which provides the live `Ports`: a Mac-wide lock (`$BOSUN_STATE_DIR/phone-answer.lock`,
  through `run_locked`), and the ask read again through the window's agent's `Profile.asks`. A row for each in
  `lib/file_tables.py`.
- Modify: `libexec/bosun-phone`, adding `answer` to the `# Usage:` header and the dispatch; `docs/commands.md`.
- Modify: `tests/smoke.sh`, adding `lib/phone_answer.py` to section `phone-report`'s `covers`.
- Test: `tests/unit/test_phone_answer.py`, and smoke checks in `phone-report` with a fake window.

The rules:

- **Exit 1:** the lock is not had within 10 s.
- **Exit 3:** no waiting window's rebuilt id equals the one asked for, or the ask read again differs in kind or
  options.
- **Exit 4:**
  - a dialog;
  - `--choice` that is not exactly one of the report's own labels: `options` for a question, the ask's `yes` or `no`
    for a permission;
  - `--text` where `takesText` is false;
  - no keys for the agent.
- **`--text` on a permission** takes the recorded path: `4` (No), then, once the window takes input again, the text
  pasted and sent as its own prompt (`text_as_prompt`). The spec's "No, and tell Claude" row does not exist on 2.1.332.
- **The screen check** (`screen_shows`) runs before every key. A failure before the first key exits 3; a failure
  after it also exits 3, with `partial: true` in the JSON.
- **After the last key**, the answer waits (injected clock, at most 5 s) for the window to stop waiting. If it never
  does, that is still 0, with `confirmed: false` (plan's call: the keys were typed).

- [ ] **Step 1:** The failing tests:
  - `test_choice_yes_presses_the_recorded_key` (`--choice Yes`, the ask's own label);
  - `test_lowercase_yes_is_4` (`--choice yes` when the label is `Yes`);
  - `test_text_on_permission_takes_the_tell_claude_path`;
  - `test_gone_is_3`, `test_changed_options_is_3`;
  - `test_dialog_is_4`, `test_unknown_label_is_4`, `test_text_not_taken_is_4`;
  - `test_agent_without_keys_refuses`;
  - `test_lock_busy_is_1`;
  - `test_changed_screen_after_first_key_is_gone_not_retry`;
  - `test_text_is_noted_before_first_key`;
  - `test_json_on_every_exit`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The unit tests pass, and so does `tests/smoke.sh --only phone-report` (answer refuses a dialog with
  4, and refuses a gone id with 3).
- [ ] **Step 5:** Commit `bosun phone answer: the phone's answer typed into the window, checked before every key`.

### Task 12: `bosun phone relay on|off|status` and its launchd job

**Files:**

- Create: `templates/launchd-relay.plist`, with the values in Global Constraints. Its environment is rendered by
  `launchd_env_xml BOSUN_VIA_RELAY=1` (`lib/common.sh`), as the other jobs' is (the spec: "the template environment
  of bosun's other jobs"); the relay's `--state` names its folder. The log is
  `$BOSUN_LOG_DIR/relay.launchd.out`, so `lib/log_files.py` cuts it as it cuts the other launchd logs.
- Modify: `lib/common.sh`:
  - `relay_label`, `relay_plist` and `relay_bundle` (`~/.local/share/bosun-relay/BosunRelay.app`; plan's call: not in
    a version folder, and outside the install, so an update or a prune never moves it);
  - `render_relay_plist`;
  - `job_labels` gains the label, and `job_kinds` prints `relay` for it;
  - `render_job` gains a case for the label;
  - `reload_changed_jobs`' own list of labels (line 1882) gains it, re-rendered only while its plist exists, the way
    the app's login job works.
- Modify: `lib/update_facts.py`. `dropped_jobs` already drops only `bosun` jobs; add a test that `relay` is never
  dropped. `update --back` to a version without the job leaves it loaded, and the relay then reports `bosunTooOld`
  (spec).
- Create: `lib/phone_relay.py`:
  - `on(bundle: Path | None)` checks the bundle's structure, `CFBundleIdentifier ==
    <publisher bundle_id>.probe`, and `codesign --verify --strict`. It warns, and doesn't refuse, when the signature
    is not Developer ID with the publisher's team (`codesign -R`, as `lib/app_install.py` does). It copies the bundle
    to the fixed path, writes `BOSUN_DEPLOYMENT` if unset (Task 3), renders, loads, and checks `launchctl print`;
  - `on` without `--bundle` uses the bundle already placed, and with none there exits 1, naming `--bundle`;
  - `off` boots the job out and removes the plist, and keeps the bundle and the state;
  - `status` reports the job's state, and passes through the relay's `status --json`: `health`, `lastGoodPoll`,
    `lastError`, `pausedUntil` and `build` (the spec's account, last good poll, last error and throttled until). The
    Login Items switch is `unknown` until the relay reports `loginItem` (a follow-up proposed to the phone side).
- Modify: `lib/file_tables.py`, adding `("relay", WORKING)` for `$BOSUN_STATE_DIR/relay/`, the relay's `--state`.
- Modify: `lib/uninstall_detect.py` (whether the job, the bundle folder and the state are here) and
  `lib/uninstall_plan.py` (steps for each, in `lib/uninstall_macos.py`'s style).
- Modify: `libexec/bosun-phone`, adding `relay` to the `# Usage:` header and the dispatch; `docs/commands.md`.
- Modify: `tests/smoke.sh`, adding:

  ```
  section phone-relay "bosun phone relay: on, status, off, and what doctor and app remove say" covers 'libexec/bosun-phone,lib/phone_relay.py,templates/launchd-relay.plist'
  ```

- Modify: `tests/sandbox/macos/codesign` and `launchctl`, if the stand-ins lack what `on` asks.
- Modify: `tests/install_e2e.sh`, adding part `relay` (`covers 'lib/phone_relay.py,templates/launchd-relay.plist,
  libexec/bosun-phone,lib/common.sh#relay_*,lib/common.sh#render_relay_plist'`). It turns the relay on with an ad
  hoc–signed stand-in bundle (a shell executable that writes its argv and stays up), checks that the job loads and
  runs what its plist says, then `off`, then `on` again and uninstall. `jobs_are_gone` covers the label. Add a
  `minutes run/relay` line.
- Test: `tests/unit/test_phone_relay.py`, `tests/unit/test_update_facts.py`, `tests/unit/test_uninstall_plan.py`;
  smoke section `phone-relay` (fake launchctl and codesign).

- [ ] **Step 1:** The failing tests:
  - `test_plist_has_the_spec_keys` (parse the rendered XML: `KeepAlive` true, `ThrottleInterval` 10, `Umask` 63,
    `LimitLoadToSessionType` `Aqua`, `AbandonProcessGroup` true, no `ProcessType`, and `ProgramArguments[1:] ==
    ["run", "--bosun", <link>, "--state", <dir>, "--label", <label>, "--deployment", <id>]`);
  - `test_on_refuses_a_wrong_bundle_id`, `test_on_warns_on_ad_hoc`;
  - `test_on_writes_deployment_once`;
  - `test_on_without_bundle_uses_the_placed_one_or_refuses`;
  - `test_off_keeps_bundle_and_state`;
  - `test_relay_job_is_never_dropped`;
  - `test_uninstall_removes_relay`;
  - smoke `phone-relay`: on, status, off, with the fake `launchctl` log showing bootstrap and bootout.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The unit tests pass, and so do `tests/smoke.sh --only phone-relay,uninstall-files` and
  `tests/unit/test_vm_selection.py`. The controller runs `tests/sandbox.sh mac run --only relay`.
- [ ] **Step 5:** Commit `bosun phone relay: the relay as a launchd job, on, off and status`.

### Task 13: Quit, app remove and doctor say what the relay does

**Files:**

- Modify: `lib/quit.py`'s texts. When the relay job is loaded, a line: `The phone relay keeps running (bosun phone
  relay off stops it).` The plan's facts gain `relay_loaded`, read in `lib/quit_live.py`. Run `uv run python
  tools/contract_samples.py`, since quit's JSON grows an added field.
- Modify: `libexec/bosun-app` (`remove`). It prints the same line.
- Modify: `libexec/bosun-doctor`. One line, from `phone_relay.status` (or "not installed"); a relay that is loaded but
  not running is a warning.
- Modify: `docs/menu-bar-app.md`; doctor's line goes in `docs/commands.md` (its `bosun doctor` details) and
  `docs/phone-app.md`.
- Modify: `tests/smoke.sh`, adding `libexec/bosun-app,libexec/bosun-doctor` to section `phone-relay`'s `covers`.
- Test: `tests/unit/test_quit.py` (`test_quit_says_relay_stays`); in section `phone-relay`, the checks for doctor's
  line and for `app remove`.

- [ ] **Step 1:** The failing tests: `test_quit_says_relay_stays`, `test_quit_json_has_relay_loaded`; smoke checks
  `doctor names the relay` and `app remove says the relay stays`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement, and run `uv run python tools/contract_samples.py`.
- [ ] **Step 4:** They pass, and so do `tests/unit/test_contract_samples.py` and
  `(cd app && swift test -Xswiftc -warnings-as-errors)`.
- [ ] **Step 5:** Commit `quit, app remove and doctor name the phone relay`.

(Spec contradiction, settled) `bosun uninstall` removes the relay (Task 12), and its text says so. "The relay stays"
applies to Quit and `app remove` only.

### Task 14: not built here

The name field in bosun.app's Settings window waits for install-feedback item 4 (the owner's ruling).

### Task 15: The docs

**Files:**

- Modify: `docs/phone-app.md`, adding the Mac side: `bosun phone relay on`, the name and id, what a phone message
  is, and what can't be answered from the phone.
- Modify: `docs/design/phone-relay.md`: a status line for bosun's side, and the "(plan's call)" values from here
  that the spec left open.
- Modify: `docs/commands.md`, checking that the rows from Tasks 7, 11 and 12 are there.
- Modify: `ROADMAP.md`. The relay's Mac side is built. "The iPhone app" item 1 stays open: the name is set by `bosun
  init` and `bosun settings set`, and the Settings window's field waits for install-feedback item 4.
- Modify: `CLAUDE.md`'s "Where things live", adding a `bosun phone` bullet with the modules of this plan.
- Modify: `README.md`'s guide table, only if a new page was added.

- [ ] **Step 1:** Make the edits. `git grep -n "Remote Control"` should name the phone only where it means
  Remote Control.
- [ ] **Step 2:** `uv run pre-commit run --files <changed docs>` passes, `mkdocs build --strict` included.
- [ ] **Step 3:** Commit `docs: bosun's side of the phone relay`.

---

## The plan's calls on what the spec leaves open

- **Ask ids:** `<call id>:<pid>:<session>`, and `wait-<ms>:<pid>:<session>` for a dialog with no call. Any part that
  is not clean is hashed. Task 2.
- **"No slack back into the earlier turn":** the 30 s slack is kept for timing only (the hook can land before the
  session record says waiting). It never reaches back past the last Stop, StopFailure or SessionStart. Task 4.
- **The idle time** is read with `ioreg`'s `HIDIdleTime`. If it can't be read, the ask is not held. Task 7.
- **`updateAvailable` and `wakeNeedsPassword`** come from a cache that refreshes in the background, and are left out
  until it has an answer. Task 7.
- **A partial answer** exits 3, with `partial: true`. Task 11.
- **The bundle** goes to `~/.local/share/bosun-relay/BosunRelay.app`, and the state to `$BOSUN_STATE_DIR/relay/`.
  Task 12.
- **A phone message is told apart** by `BOSUN_VIA_RELAY=1` in the relay's plist. `bin/bosun` keeps it only for `send`
  and `phone`. `/` and 2,000 apply only on that path. Task 9.
- **An existing install's deployment id** is written once, by `relay on`. Task 3.

## Self-review against the spec

- **"bosun's side: `bosun phone`":** report (Tasks 4, 5, 7), answer (Tasks 10, 11), relay (Task 12), messages (Tasks
  8, 9).
- **"Trust":** Task 8. **"The relay's launchd job":** Task 12. **Quit and uninstall:** Task 13.
- **"Testing":** never genuine (Task 8); one prompt keeps its id, two get two (Task 4); the screens from the VM (Tasks
  1, 10).
- **"Left for later" 4** (no empty option): Task 4. **The smaller items** that touch bosun (a `kind` that is not a
  string, an empty `mac.name`): Task 5. The rest are the phone side's.
- **ROADMAP item 1:** the key, `init` and `settings` in Task 3; the Settings window's field is not built here (it
  waits for install-feedback item 4).

## Decided

The owner's rulings on what this plan left open (2026-12-04):

1. **How a phone message is told apart:** `BOSUN_VIA_RELAY=1` in the plist, with no change on the phone's side now.
   A `send --from-phone` flag stays a later option, which would touch Task 9 and the plist.
2. **The Login Items state:** `relay status` says `unknown` until the relay reports `loginItem`, a follow-up proposed
   to the phone side.
3. **The bundle:** `~/.local/share/bosun-relay/`. `relay off` keeps it, and `bosun uninstall` removes it.
4. **The name field in bosun.app's Settings window** is not built here. It is install-feedback item 4. This branch
   keeps `BOSUN_MAC_NAME` as a key, in `settings get|set` and in `init` (Task 3), since the contract needs it.
5. **The deployment id** comes from `LocalHostName`, cleaned and written once. It goes only to the owner's own private
   iCloud database.
6. **The sample:** Task 6 may change it, and the fewest phone tests that read it, in this pull request. The pull
   request's description lists them.
7. **The plan's calls** above are accepted as written.
8. **Order:** the tasks run in plan order, as "What depends on the live facts" says.

## Contradictions found in the spec

- **The message tag:** "tagged from the phone", but the relay's argv (`send --no-item <window> -`) has no way to say
  it. Settled by the environment variable in Task 9.
- **`/`:** listed among `send`'s existing checks, but `send` has no `/` refusal today. It is added on the relay's
  path only.
- **Uninstall:** "Quit and uninstall say the relay stays", but uninstall has a step that removes the bundle.
  Settled: Quit and `app remove` say it stays, and uninstall removes it.
- **One ask per window:** the hand-written sample has two asks for `acme-api` and shows it `working`. Fixed in Task 6.
- **The plist:** it omits `--label`, which the relay uses to know it is launchd's copy. Kept in Task 12.
- **No exit code for an answer cut off between keys.** It is 3 (Task 11).
- **The 2,000 limit:** the phone counts graphemes, and bosun counts code points. A text the phone accepts can be
  longer to bosun only through combining marks; bosun refuses it with a clear message.
