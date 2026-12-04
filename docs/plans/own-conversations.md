# A window resumes only conversations bosun started: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Claude Code windows resume only conversations recorded in bosun's own `claude-sessions.json`, never one
found by its title.

**Architecture:** `lib/claude_state.py` gets a record shaped as Codex's names table (name → id, cwd, window).
`run_new` picks the id (`--session-id`) and records it before Claude starts; a SessionStart hook moves the record
when the id changes (`/clear`); `resolve` reads only the record, and adopts once, from bosun's own
`signals/*.jsonl`, a conversation an older bosun started (so the update needs no step of its own).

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
   (Task 1 test `test_adopt_only_same_folder_and_title`).
3. The record file missing, empty or garbled: resolve answers "not found" (exit 3), never crashes the launch
   (Task 1 test `test_resolve_with_garbled_record`).
4. Two launches writing the record at once (orchestrator and a repo window at the morning start): neither loses
   the other's entry (Task 1 test `test_remember_keeps_other_entries_under_lock`).
5. `/clear` in a bosun window: the next launch resumes the conversation that followed, not the cleared one
   (Task 2 test `test_follow_moves_id_on_new_session`; live check in Task 4).

---

### Task 1: The record, resolve and adoption in `claude_state.py`

**Files:**

- Modify: `lib/claude_state.py` (`resolve` at ~:207, `PROFILE`, the CLI table at ~:1730)
- Modify: `lib/agent_profiles.tsv` (regenerated)
- Test: `tests/unit/test_claude_state.py`

**Interfaces:**

- Produces:
  - `NAMES_FILE = "claude-sessions.json"`; `names_path() -> Path` (in `BOSUN_STATE_DIR`, as `codex_state.names_path`)
  - `known_names() -> dict[str, Any]`
  - `remember(name: str, session_id: str, workdir: str, window: str) -> None`: under a lock file beside the record
    (`claude-sessions.lock`, listed in `state_files` too), read, set `{id, cwd: realpath, window}`, write atomically
  - `adopted(workdir: str, name: str) -> str | None`: newest `SessionStart` line in `signals/*.jsonl` whose
    `session`'s transcript exists in `project_dir(workdir)` and whose `latest_title` equals `name`; when found,
    `remember`s it (window: the signal file's stem) and returns the id
  - `resolve(workdir: str, name: str) -> str | None`: the record's entry for `name` if its `cwd` is
    `realpath(workdir)` and `transcript_path(workdir, id)` exists; else `adopted(workdir, name)`. `named_sessions`
    is no longer used by it.
  - CLI: `claude_state.py remember <name> <id> <dir> <window>` and `claude_state.py new-id` (prints a uuid4)
  - `PROFILE.state_files` gains `"claude-sessions.json", "claude-sessions.lock"`

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_claude_state.py`, with a temp `HOME`/`PROJECTS_DIR`
  and `BOSUN_STATE_DIR` as the file's other tests set them:
  - `test_resolve_reads_only_the_record`: a transcript titled `bosun` in the folder, no record → `resolve` is None;
    after `remember("bosun", sid, folder, "bosun")` → `sid`.
  - `test_resolve_ignores_hand_started_same_title`: two transcripts titled `bosun`, the newer one not in the
    record and in no signal file → `resolve` returns the recorded (older) one.
  - `test_resolve_needs_same_folder_and_transcript`: entry with another `cwd` → None; entry whose transcript was
    deleted → None.
  - `test_adopt_only_same_folder_and_title`: `signals/bosun.jsonl` with SessionStart lines for (a) a session in
    another folder, (b) one in the folder titled `other`, (c) one in the folder titled `bosun` → `resolve` returns
    (c) and the record now holds it with `window == "bosun"`.
  - `test_resolve_with_garbled_record`: record file `"{not json"` → None, no exception.
  - `test_remember_keeps_other_entries_under_lock`: two `remember` calls from two processes
    (`multiprocessing`) for different names → both entries present.
- [ ] **Step 2: Run them, expect failures:** `uv run pytest tests/unit/test_claude_state.py -k "record or
  resolve or adopt or remember" -q` → FAIL (no `remember`, `resolve` still by title).
- [ ] **Step 3: Implement** the interfaces above. Reuse `agent_files.read_object` / `write_atomically` and the
  lock helper Codex's or agy's module uses (`lib/run_locked.py` if they do, else `fcntl.flock` on the lock file).
  Signal lines are read through `lib/signals.py`'s reader of a window file (no second parser).
- [ ] **Step 4: Regenerate profiles:** `uv run python lib/agent_state.py profiles > lib/agent_profiles.tsv`.
- [ ] **Step 5: Run** `uv run pytest -n auto tests/unit/test_claude_state.py tests/unit/test_file_tables.py
  tests/unit/test_agent_state.py -q` → PASS (the state-file table picks the rows up from `PROFILE`).
- [ ] **Step 6: Commit** `claude_state: resume only conversations in bosun's own record`.

### Task 2: Following the conversation (the SessionStart hook)

**Files:**

- Modify: `lib/claude_state.py` (a `follow` function and CLI entry)
- Modify: `libexec/bosun-hook` (usage line and dispatch for `session`), atomically replaced
- Modify: `lib/common.sh` (a `session_hook_settings <window> <conversation>` beside `signal_hook_settings`, merged in
  `repo_session_settings` and `orchestrator_extra_settings`; always on)
- Modify: `lib/launch/claude.sh` (pass the conversation name to the settings builder)
- Test: `tests/unit/test_claude_state.py`, `tests/smoke.sh` (the launch section that checks the window's settings)

**Interfaces:**

- Consumes: `remember`, `known_names` (Task 1)
- Produces: `follow(conversation: str, window: str, payload: Mapping[str, Any]) -> str`: when the entry for
  `conversation` exists, the payload's `cwd` realpath equals its `cwd` and `session_id` differs, `remember`s the
  new id and returns `"moved"`; returns `"same"`, `"no entry"` or `"other folder"` otherwise. CLI
  `claude_state.py follow --window W --conversation N` reads the payload on stdin, logs one line, exits 0 always.
  Hook command: `bosun hook session --window <window> --conversation <name>`, on `SessionStart`, sync,
  `timeout: 10`.

- [ ] **Step 1: Failing tests:** `test_follow_moves_id_on_new_session` (entry sid1; payload `{session_id: sid2,
  cwd: folder, source: "clear"}` → `"moved"`, record holds sid2); `test_follow_ignores_other_folder`;
  `test_follow_without_entry_records_nothing` (a hook in a conversation with no entry adds none).
- [ ] **Step 2:** `uv run pytest tests/unit/test_claude_state.py -k follow -q` → FAIL.
- [ ] **Step 3: Implement** `follow`, the hook dispatch (as `signal`'s: errors to the hook log, exit 0), and
  `session_hook_settings`; in the smoke section that reads a launched window's `--settings`, check that
  `SessionStart` runs `hook session --window <w> --conversation <name>`.
- [ ] **Step 4:** `uv run pytest -n auto --impacted -q` and `tests/smoke.sh --changed origin/main` → PASS.
- [ ] **Step 5: Commit** `hook session: the record follows a window's conversation across /clear`.

### Task 3: A new conversation gets bosun's id

**Files:**

- Modify: `lib/launch/claude.sh` (`run_new`)
- Modify: `tests/sandbox/claude-stand-in` (`--session-id` sets `SESSION_ID`; a SessionStart hook in `--settings`
  runs with `source: startup`)
- Test: `tests/smoke.sh` (the section that starts a new window and the one that resumes it)

**Interfaces:**

- Consumes: CLI `new-id`, `remember` (Task 1)
- Produces: `run_new` starts Claude with `--session-id <uuid>` after `claude_state.py remember <name> <uuid>
  "$PWD" <window>` succeeded; a failed `remember` fails the launch (`die`, so `note_error` records why).

- [ ] **Step 1: Smoke checks first** (in the existing new-window section): after the first launch, the record has
  the window's conversation name with the stand-in's session id; a transcript the test writes by hand in the same
  folder, titled as the window and newer, is not resumed by the next launch (the window resumes the recorded id).
- [ ] **Step 2:** `tests/smoke.sh --only <that section> -x` → FAIL.
- [ ] **Step 3: Implement** `run_new` and the stand-in's flag. `agent_args` already holds `--name`; add
  `--session-id` only in `run_new`, never on resume.
- [ ] **Step 4:** `tests/smoke.sh --changed origin/main` → PASS; `uv run pre-commit run --all-files` → PASS.
- [ ] **Step 5: Commit** `launch: a new Claude conversation starts with an id bosun chose and recorded`.

### Task 4: Live checks, docs and roadmap

**Files:**

- Modify: `tests/sandbox/live.sh` (the windows part: record holds the window's id; a hand-started `claude --name
  <window>` conversation in the repo is not taken; `/clear` then relaunch resumes the conversation after the clear;
  record `--session-id` with `--name` and `--remote-control` works), its part's `covers` if a file is new
- Modify: `docs/day.md` ("How sessions are resumed"), `docs/commands.md` (launch; doctor's line), `docs/design/
  harnesses.md` (flow table), `docs/design/own-conversations.md` (status, facts the live run settled),
  `ROADMAP.md` (install section: the install-feedback list, this item done), `mkdocs.yml` (nav: the design page)
- Run: `tests/sandbox.sh mac live claude --only windows` (paid, about $0.30; within the $20 cap)

- [ ] **Step 1:** add the live checks; run the live part; record what it settled in the design note's "Left to
  the builder" (move each to a fact).
- [ ] **Step 2:** write the docs; `uv run pre-commit run --all-files` (includes `mkdocs build --strict`, links).
- [ ] **Step 3: Commit** `docs: resume only bosun's own conversations; live checks`.
- [ ] **Step 4:** the update summary: run `tests/sandbox.sh mac work --only <the update part>` or read
  `lib/update_summary.py`'s per-window line to confirm a restarted window says whether it resumed or started a new
  conversation; if it does not, add that line (and its test in `tests/unit/test_update_summary.py`).
