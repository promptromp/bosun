# A window resumes only conversations bosun started: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Claude Code windows resume only conversations recorded in bosun's own `claude-sessions.json`, never one
found by its title.

**Architecture:** `lib/claude_state.py` gets a record shaped as Codex's names table (name → id, cwd, window).
`run_new` picks the id (`--session-id`) and records it before Claude starts; a SessionStart hook moves the record
on `/clear`; `resolve` reads only the record and writes nothing. A window an older bosun launched is adopted once:
by `bosun refresh` from the running agent before it stops it (`agent_state keep`), or by `bosun launch` from bosun's
own `signals/<window>.jsonl` (`agent_state adopt`). Codex and agy implement both as no-ops.

**Tech stack:** Python 3.13 (`lib/`), bash 3.2 (`lib/launch/claude.sh`, `libexec/bosun-hook`, `lib/common.sh`),
pytest, the smoke suite, the live Mac VM suite.

**Spec:** `docs/design/own-conversations.md`

## Global constraints

- Shared code never branches on an agent's name (`tests/unit/test_agent_names.py`); everything lives in
  `claude_state.py`, `lib/launch/claude.sh` and Claude's `PROFILE`.
- `resolve(workdir: str, name: str) -> str | None` keeps its signature (the `Agent` protocol, `agent_state.py`).
- A command run for an answer gets `stdin=DEVNULL`; no install is tested on this Mac; facts about Claude Code are
  checked in `tests/sandbox.sh mac live claude` only.
- `lib/agent_profiles.tsv` is written again after a `PROFILE` change (`lib/agent_state.py profiles`).
- Docs change in the same pull request: `docs/day.md`, `docs/commands.md`, `docs/design/harnesses.md`,
  `ROADMAP.md`, `mkdocs.yml` nav for the new design page.

## Review focus

1. A hand-started conversation titled exactly as a window, in the window's folder, with no bosun signal: never
   resolved (Task 1 test `test_resolve_ignores_hand_started_same_title`).
2. A signal file naming a session whose transcript is in another folder, or whose title differs: not adopted
   (Task 2 test `test_adopt_only_same_folder_and_title`).
3. The record file missing, empty or garbled: resolve answers "not found" (exit 3), never crashes the launch
   (Task 1 test `test_resolve_with_garbled_record`).
4. Two launches writing the record at once (orchestrator and a repo window at the morning start): neither loses
   the other's entry (Task 1 test `test_remember_keeps_other_entries_under_lock`).
5. `/resume` inside a bosun window to a hand-started conversation: the record does not move to it (Task 3 test
   `test_follow_ignores_resume_source`); `/clear` does move it (`test_follow_moves_id_on_clear`; live in Task 5).
6. `resolve` called by `bosun doctor` or a dry run writes nothing (Task 1 test `test_resolve_writes_nothing`).

---

### Task 1: The record and a read-only `resolve` in `claude_state.py`

**Files:**

- Modify: `lib/claude_state.py` (`resolve` at ~:207, `PROFILE`, the CLI table at ~:1730)
- Modify: `lib/agent_profiles.tsv` (regenerated)
- Test: `tests/unit/test_claude_state.py`

**Interfaces:**

- Produces:
  - `NAMES_FILE = "claude-sessions.json"`, `NAMES_LOCK = "claude-sessions.lock"`; `names_path() -> Path` (in
    `BOSUN_STATE_DIR`, as `codex_state.names_path`)
  - `known_names() -> dict[str, Any]` (a missing or garbled file reads as `{}`)
  - `remember(name: str, session_id: str, workdir: str, window: str) -> None`: under the lock, read, set
    `{id, cwd: realpath(workdir), window}`, write atomically
  - `resolve(workdir: str, name: str) -> str | None`: the entry for `name` when its `cwd` is `realpath(workdir)` and
    `transcript_path(workdir, id)` exists; never titles, never a write
  - CLI: `claude_state.py remember <name> <id> <dir> <window>`, `claude_state.py new-id` (prints a uuid4)
  - `PROFILE.state_files` gains `NAMES_FILE` and `NAMES_LOCK`

- [ ] **Step 1: Failing tests** (temp `HOME`, `PROJECTS_DIR` and `BOSUN_STATE_DIR`, as the file's other tests):
  `test_resolve_reads_only_the_record` (a transcript titled `bosun`, no record → None; after `remember` → its id);
  `test_resolve_ignores_hand_started_same_title` (a newer `bosun`-titled transcript outside the record → the
  recorded one); `test_resolve_needs_same_folder_and_transcript`; `test_resolve_with_garbled_record` (`"{not
  json"` → None); `test_resolve_writes_nothing` (no record file, a `signals/bosun.jsonl` naming a `bosun`
  transcript → None, and no record file afterwards); `test_remember_keeps_other_entries_under_lock` (two
  processes, two names → both kept).
- [ ] **Step 2:** `uv run pytest tests/unit/test_claude_state.py -k "record or resolve or remember" -q` → FAIL.
- [ ] **Step 3: Implement.** Reuse `agent_files.read_object` / `write_atomically` and the lock Codex's or agy's
  module uses for its table (else `fcntl.flock` on `NAMES_LOCK`). `named_sessions` stays for its other readers.
- [ ] **Step 4:** `uv run python lib/agent_state.py profiles > lib/agent_profiles.tsv`.
- [ ] **Step 5:** `uv run pytest -n auto --impacted -q` → PASS (the state-file table takes the rows from
  `PROFILE`; the smoke suite's title-based setups are Task 4's).
- [ ] **Step 6: Commit** `claude_state: resolve reads only bosun's own record of its conversations`.

### Task 2: Adopting an older bosun's conversation (`keep`, `adopt`)

**Files:**

- Modify: `lib/agent_state.py` (the `Agent` protocol at ~:57 and the CLI table at ~:317), `lib/claude_state.py`,
  `lib/codex_state.py`, `lib/agy_state.py`
- Modify: `libexec/bosun-launch` (before `agent_state resolve`, ~:261), `libexec/bosun-refresh` (`restart_in`,
  ~:203, before `stop_process`), both replaced atomically
- Test: `tests/unit/test_claude_state.py`, `tests/unit/test_agent_state.py`

**Interfaces:**

- Consumes: `remember`, `known_names`, `resolve` (Task 1)
- Produces:
  - protocol `keep(window: str, workdir: str, name: str, session_id: str) -> bool` and `adopt(window: str,
    workdir: str, name: str) -> str | None`; CLI `agent_state.py keep <harness> <window> <dir> <name> <id>` and
    `adopt <harness> <window> <dir> <name>` (exit 0 with the id printed when it adopted, 3 when nothing)
  - Claude: `keep` records only when `name` has no entry and the id's transcript is in `project_dir(workdir)`;
    `adopt`, when `name` has no entry: the newest `SessionStart` line of `signals/<window>.jsonl` (read with
    `lib/signals.py`'s reader) whose transcript is in `project_dir(workdir)` and whose `latest_title` is `name`,
    then `remember`s it. Codex and agy: `keep` returns False, `adopt` None.
  - launch: `agent_state adopt` before `resolve`, logging `adopted <id> from its signals` when it did
  - refresh: in `restart_in`, for an agent bosun launched (the check refresh already makes for `restart_reason`),
    `agent_state keep <harness> <window> <dir> "$(agent_name_of "$pid")" <its session id>` before
    `stop_process`, logging `kept <id> as <name>` when it did

- [ ] **Step 1: Failing tests:** `test_adopt_only_same_folder_and_title` (signals for a session in another folder,
  one titled `other`, one titled `bosun` → the third, and the record holds it with `window == "bosun"`);
  `test_adopt_leaves_an_existing_entry`; `test_keep_only_without_entry`; in `test_agent_state.py`, every agent in
  `AGENTS` has `keep` and `adopt` (the protocol check the file already makes).
- [ ] **Step 2:** `uv run pytest tests/unit/test_claude_state.py tests/unit/test_agent_state.py -q` → FAIL.
- [ ] **Step 3: Implement**, then the two shell call sites.
- [ ] **Step 4:** `uv run pytest -n auto --impacted -q` → PASS; `uv run pre-commit run --all-files` → PASS
  (`test_agent_names.py`: no agent name in shared code).
- [ ] **Step 5: Commit** `keep and adopt: a window an older bosun launched keeps its conversation`.

### Task 3: Following the conversation (the SessionStart hook)

**Files:**

- Modify: `lib/claude_state.py` (`follow` and its CLI entry)
- Modify: `libexec/bosun-hook` (usage line and the `session` dispatch, as `signal`'s), replaced atomically
- Modify: `lib/common.sh` (`session_hook_settings <window> <conversation>` beside `signal_hook_settings`, merged
  in `repo_session_settings` and `orchestrator_extra_settings`, always on), `lib/launch/claude.sh` (passes the
  conversation name)
- Test: `tests/unit/test_claude_state.py`, `tests/smoke.sh` (the section that reads a launched window's settings)

**Interfaces:**

- Consumes: `remember`, `known_names` (Task 1)
- Produces: `follow(conversation: str, window: str, payload: Mapping[str, Any]) -> str`: moves the entry to the
  payload's `session_id` only when `source` is in `FOLLOWED_SOURCES = ("clear",)` (plus `"compact"` if Task 5's
  live check shows compaction changes the id), the entry exists and the payload's `cwd` realpath is its `cwd`;
  returns `"moved"`, `"same"`, `"not followed"`, `"no entry"` or `"other folder"`. CLI `claude_state.py follow
  --window W --conversation N` (payload on stdin, one log line, exit 0 always). Hook: `bosun hook session
  --window <window> --conversation <name>` on `SessionStart`, sync, `timeout: 10`.

- [ ] **Step 1: Failing tests:** `test_follow_moves_id_on_clear`; `test_follow_ignores_resume_source` (source
  `resume`, another id → `"not followed"`, record unchanged); `test_follow_ignores_other_folder`;
  `test_follow_without_entry_records_nothing`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_claude_state.py -k follow -q` → FAIL.
- [ ] **Step 3: Implement**; in the smoke section that reads a window's `--settings`, check that `SessionStart`
  runs `hook session --window <w> --conversation <name>`.
- [ ] **Step 4:** `uv run pytest -n auto --impacted -q`; `tests/smoke.sh --changed origin/main` → PASS.
- [ ] **Step 5: Commit** `hook session: the record follows a window's conversation across /clear`.

### Task 4: A new conversation gets bosun's id; the smoke suite's setups

**Files:**

- Modify: `lib/launch/claude.sh` (`run_new`)
- Modify: `tests/sandbox/claude-stand-in` (`--session-id` sets `SESSION_ID`; the `SessionStart` hook in
  `--settings` runs with `source: startup`), the smoke suite's fake Claudes where they take `--name`
- Modify: `tests/smoke.sh`: `make_session` (six callers) also records the session in `claude-sessions.json`
  through `claude_state.py remember`, except where a check needs a conversation bosun did not start
- Test: `tests/smoke.sh` (the sections that start a new window and resume it)

**Interfaces:**

- Consumes: CLI `new-id` and `remember` (Task 1)
- Produces: `run_new` runs `claude_state.py remember <name> <uuid> "$PWD" <window>` and then Claude with
  `--session-id <uuid>`; a failed `remember` fails the launch (`die`, so `note_error` says why). `--session-id` only
  in `run_new`, never on resume.

- [ ] **Step 1: Smoke checks first:** after a window's first launch the record holds its conversation name with
  the stand-in's id; a transcript written by hand in the same folder, titled as the window and newer, is not
  resumed by the next launch.
- [ ] **Step 2:** `tests/smoke.sh --only <those sections> -x` → FAIL.
- [ ] **Step 3: Implement** `run_new`, the stand-in's flag and `make_session`'s record.
- [ ] **Step 4:** `tests/smoke.sh --changed origin/main` → PASS; `uv run pre-commit run --all-files` → PASS.
- [ ] **Step 5: Commit** `launch: a new Claude conversation starts with an id bosun chose and recorded`.

### Task 5: Live checks, docs and roadmap

**Files:**

- Modify: `tests/sandbox/live.sh` (the windows part): the record holds the window's id; a conversation started by
  hand with `claude --name <window>` in the repo is not taken; `/clear` then a relaunch resumes the conversation
  after the clear; whether compaction changes the id (settles `FOLLOWED_SOURCES`); `--session-id` with `--name`
  and `--remote-control`
- Modify: `docs/day.md` ("How sessions are resumed"), `docs/commands.md` (launch; doctor's line),
  `docs/design/harnesses.md` (flow table; `keep`/`adopt`), `docs/design/own-conversations.md` (facts the live run
  settled), `ROADMAP.md` (install section: the install-feedback list, this item done)
- Run: `tests/sandbox.sh mac live claude --only windows` from this worktree (paid, under $1; within the $20 cap)

- [ ] **Step 1:** add the live checks, run the part, write what it settled into the design note.
- [ ] **Step 2:** the update's summary: confirm in `lib/update_summary.py` that a restarted window says whether it
  resumed its conversation or started a new one; if not, add it with a test in `tests/unit/test_update_summary.py`.
- [ ] **Step 3:** write the docs; `uv run pre-commit run --all-files` (with `mkdocs build --strict` and links).
- [ ] **Step 4: Commit** `docs: resume only bosun's own conversations; live checks`.
