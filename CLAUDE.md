# Maintaining bosun

Notes for changing this repo. They point to where things live; the files themselves are the source
of truth, so don't copy rules into this file.

**Line limit: 110 characters** in Python (ruff's E501, `line-length` in `pyproject.toml`), comments,
docstrings and the strings of tests included. `ruff format` does not wrap those, so a long one fails the
commit hook after the formatter has run. Before running tests, check the Python files you changed with
`uv run ruff check --select E501 <files>` and wrap what it names (a Claude Code window gets it after each edit, and
after a Bash command that names a `.py` file: `tools/edit_lint_hook.py`, from `.claude/settings.json`).

## Where things live

- `bin/bosun` dispatches `bosun <cmd>` to `libexec/bosun-<cmd>`. Each command's
  `# Usage:` header is its `--help`, which `bin/bosun` prints itself (`usage_of`, `lib/common.sh`) without
  running the command, so it needs no config.
- Two paths (`lib/install_paths.py`, design: `docs/design/update.md`): a process runs the code of its own
  folder (`BOSUN_ROOT`, `BOSUN`), and whatever outlives it (hook commands in launch settings, the launch
  command, plists, the `~/.local/bin/bosun` link, `--plugin-dir`, Codex's notify, the orchestrator
  settings default) names the install link (`BOSUN_INSTALL`, `BOSUN_CMD`), which an update points at a
  newer version. In a checkout they are the same. A new place that writes a path out uses the second.
- Updating (design: `docs/design/update.md`): `lib/versions.py` (version folders, the link switched in
  one rename, pruning), `lib/update_state.py` (the update's record and lock, the hold, and who holds the lock: the
  lock-holder markers `update/run` and `update/turn`, with the lock files `run.lock` and `turn.lock` beside them),
  `lib/update_backups.py` (backups, restore, pruning, deleted by a forget), `lib/update_gate.py` (the
  write gate and `guarded`), `lib/migrations.py` (the one registry of the stores' format
  migrations, and the config's renamed keys), `lib/launch_record.py` (what each window was
  launched with, per session: the fingerprint an update compares after the switch, and the agent,
  directory and overrides its restart keeps, through `recorded_restart` in `lib/common.sh`; `bosun
  launch` writes it, `launch --fingerprint` and `refresh --update-restart` use it), beside it
  `lib/agent_exit.py` (when and how each window's agent exited: marked by `launch`, recorded by `bosun hook agent-exit`,
  the step after it in the window's command; design: `docs/design/harnesses.md`, "An agent that exits") and
  `lib/update_plan.py` (pure: the plan, what each window gets, its text). `libexec/bosun-update` (the
  wrapper: fetch the newest release, or on `BOSUN_UPDATE_CHANNEL=main` the branch, into its own version folder,
  hand over to that version; `--check` and `--skip`), `lib/update_check.py` (pure: the release tag rule, which
  `tools/release.py` uses too, and the check's answer) with `lib/update_lookup.py` (its git side: read-only, no
  version folder, no lock), `lib/update_run.py` (the last run, when it started and how it ended, `update-run.json`:
  the wrapper starts it, whoever ends the run closes it) with `lib/installed_version.py` (`bosun context`'s section
  on it) and
  `lib/update_facts.py` (the facts the plan is made from, and what stops it there) and `lib/update.py`
  (the command: the rehearsal, the hold, the freeze and its put-back, the release, an update cut
  short carried on; `update note` and `update advance`), `lib/update_back.py` (`bosun update --back`: back to
  the version the last update came from, an update in reverse run by the version installed through `lib/update.py`'s
  own steps and record, `kind` back; and `target-check`, which the wrapper runs before it hands over to any version)
  with `lib/update_back_plan.py` (pure: which update it goes back over, what each store and bosun.env need, what
  restoring loses, its texts, and whether a version would read the data older than it is) and
  `migrations.revert_config` (an update's changes to bosun.env taken back), `lib/update_agents.py` (the decisions, its
  only file the update's record: what each window gets turn by turn, the take-stock and update prompts,
  what came of each, and the takeover of the windows the last update still waits for: `taken_or_left`,
  `take_over`, the record's `carried` and `taken_over`), `lib/update_windows.py` (carrying them out: bosun's commands, the update's wait
  and its Ctrl-C, which the check-in loop carries on; its poll's test knob, as quit's, is read by `lib/wait_knobs.py`), `lib/update_notes.py` (the windows' note
  files) and `lib/update_summary.py` (pure: the summary it ends with, from what each step kept in the
  record, its text and `--json`, and what the last update left me, which `bosun doctor` lists through
  `lib/update.py after-update`); a launch's last error goes to its window's error file (`note_error`,
  `launch_error_file` and `launch_refused` in `lib/common.sh`), which `refresh --update-restart` reads to say why
  a restart did not start (exit 5); `reload_changed_jobs` in `lib/common.sh`
  (also install.sh's); its smoke section's next version is `tests/sandbox/update_patch.sh`.
- `lib/common.sh`: config defaults (`load_config`) and shared helpers: the window list
  (`window_specs`: orchestrator, sessions.yml entries, checkin; every reader of sessions.yml goes through
  `read_sessions`, or `sessions_file.read_yaml` in Python, which try `/usr/bin/ruby` when the first does not run), tmux, the one
  launch path (`build_launch_command`, used by `start`, `refresh` and `send`), and the launchd
  labels and plist rendering (`fill_template`, over `lib/fill_template.py`, from `templates/launchd.plist`, `launchd-watchdog.plist`,
  `launchd-learn.plist`, `launchd-console.plist`, `launchd-now.plist`, `launchd-login.plist`, `launchd-tmux.plist` and `launchd-app.plist`
  (`ProcessType` `Interactive` on the app's and on the three that start bosun, the morning, `.now` and `.login` jobs,
  so the tmux server and its windows are never throttled as a daemon's; a repo window's own priority is
  `BOSUN_WINDOW_NICE`, set by `lower_window_priority` in `libexec/bosun-launch`):
  one label helper each, such as `now_label`, listed once in `job_labels`; the login job (`login_label`, rendered only
  with `BOSUN_START_AT_LOGIN=1`) runs `bosun morning --at-login`, whose decision is `lib/login_start.py`, and a reload
  leaves it `login_reload_marker` so that the run knows it is no login; the tmux job (`tmux_label`) runs `bosun start
  --server <socket>`, which `start_tmux_server` kickstarts so that the server is launchd's and never a terminal app's,
  design `docs/design/tmux-server.md`, and the launch records' `open`, which tmux's `window-unlinked` hook
  (`set_window_hooks`, `bosun hook window-closed`) and `bosun stop` clear, say which `--new` windows `bosun start`
  reopens after a loss), and `lock_here` (`lib/run_locked.py`: a lock
  the shell itself holds on fd 9 until it exits, which what it starts inherits, so a nested command finds it held;
  `settings set` uses it, whose refusal under `--json` is an object) with `one_at_a_time` on top of it (the same, saying
  why and exiting 75 while another holds it; `start`, `refresh` and `init` use it). `lib/stop_marker.py` reads what
  `bosun stop` leaves (`stop_marker`), for the login start and the watchdog. `lib/setup-helpers.sh`: the helpers a site's `setup.sh` calls
  (`run_step`, `ensure_aws_sso`, `ensure_claude_login`). `lib/ledger.py`: item kinds, id formats, Slack classes, state
  machines and the states that end a hand-over to a repo session (`work_done`), plus delegations
  and reports, outreach (what we wait on from other people: its channels table, reply
  matching, the parent guard), tasks, and the commands for links and tickets. `lib/lineage.py`:
  typed links between items (`RELATIONS`, validation, inverse, tree), pure over the items;
  `lib/tickets.py`: external tickets (`BACKENDS`, ids, status mapping, mismatch hints); design:
  `docs/design/lineage.md`. `lib/workstreams.py` (pure): which workstream an item belongs to
  (resolution order, inheritance through lineage, ticket epics, the site's rules in
  `$BOSUN_CONFIG_DIR/workstreams.json`), lint and `assign`'s plan; `lib/ws_summary.py` (pure):
  the stand-up summary; design: `docs/design/workstreams.md`. `lib/similar.py` (pure): loose
  word-overlap similarity for near-duplicate hints (`ledger spawn`, learning's outreach overlap,
  which held item a prompt is about). `lib/decisions.py` (pure): the `decision` kind, a choice only I can make
  (its options, my answer's evidence, the reply handed to the window; design: `docs/design/phone-relay.md`).
  `lib/connectors.py`: what a window may reach (its list of MCP servers and connectors), and what every
  agent's module shares (reading a list, the report's helpers and texts); each agent turns it into what that
  agent takes at launch in its own module, which its `Profile.connectors` names: `lib/connectors_claude.py`
  (Claude Code's `allowedMcpServers`, and the URLs and command lines kept from the last lookup in
  `connectors.json`) and `lib/connectors_codex.py` (Codex's launch arguments), each with `main` and
  `doctor_line`; the agents' listings are read through `lib/claude_state.py` (`claude
  mcp list`, plugins' servers, the settings scopes' allow lists a launch refuses to be widened by) and
  `lib/codex_state.py`; design: `docs/design/connectors.md`. The shell side is
  `window_connectors` and `set_connector_settings` (`lib/common.sh`), which `build_agent_args` calls once
  per launch; `bosun doctor`'s line per window is `connectors.py doctor`, which asks the window's agent
  module (`check_connectors`). Which of my own plugins a window loads, the same way: `lib/plugins.py` (the list,
  the plan of which plugin ids go off and why, doctor's words, `plugins.py doctor`), turned into the launch by
  the module its `Profile.plugins` names (`lib/plugins_claude.py`: the `enabledPlugins` launch settings, and
  `headless_settings`, every headless call bosun makes, which loads none; Codex's
  and agy's in their connectors modules); the shell side is `window_list` (both lists' reader), `window_plugins`,
  `set_plugin_settings` and `require_plugin_limit` (`lib/common.sh`).
  `lib/delegate.py`: task rendering; `lib/delegate_attach.py`: `--attach`'s copies into the window's worktrees folder. `lib/guard.py`: the orchestrator's PreToolUse permission hook
  (which `guard_hook_settings` in `lib/common.sh` adds to the orchestrator's launch and to `chores
  --dry-run`), and with `BOSUN_APPROVALS_ENABLED` its approval hooks (`--approvals`, `--permission-request`,
  `--post-tool-use`, and `--stop`, the plan check over `lib/plan_check.py` (pure: the outward entries under Needs
  your approval and what each lacks in the ledger); the gated outward calls are one table there, `GATED_*`). `lib/approvals.py` (pure): action specs
  and exact matching, whose prompts count for an approval's quote and since when (`yes_since`: a proposal recorded
  just after the plan that showed it), the standing classes (`STANDING_CLASSES`), matching a call's result to the
  approval it used and where a proposal stands for me (`proposal_status`), and pre-approvals (`Grant`: my yes
  ahead of time for merges or ready of named PRs, `ledger pre-approve`, a `pre-approved` history entry; `pre_approved`
  in the guard, `covered`/`needs_you_now` in the lists; `Offer`, a grant offered on the phone, whose card and answer
  are `lib/phone_proposals.py`'s); `lib/approval_words.py` (pure): whether a quote is
  my words (`approval_quote_in`, `QUOTE_RULE`; whether they say yes is the orchestrator's judgment by `policy.md`,
  measured by the cases in `evals/approvals/`), which
  `ledger approve`, the guard and `kg`'s quotes (`words_in`) use; `ledger propose --send|--run|--tool` and `ledger approve` store
  them and `ledger approvals` lists them; `orchestrator_extra_settings` (`lib/common.sh`) adds the hooks
  at launch. Design:
  `docs/design/approvals.md`. `lib/pr_threads.py`: a PR's review threads and rounds, read-only
  (`bosun pr-threads`; which threads await the author), also used by the guard's re-review
  check (`check_bump`, `BOSUN_APPROVALS_CHECK_REVIEW_THREADS`) and by `lib/review_watch.py`
  (`bosun review-watch`: new reviews on my PRs after their last hand-over, recorded as
  `review-arrived` and queued as `review` events; design: `docs/design/events.md`), and
  `lib/queue_watch.py` (`bosun queue-watch`: my PRs whose approved merge was run but that left the merge
  queue, read with `gh pr view` and `gh run list` only, recorded as `queue-dropped` and queued as
  `merge-queue` events; the check-in loop runs it after review-watch).
  `lib/pr_wait.py` (`bosun pr-wait`: waits for PRs to merge or turn ready over `queue_watch`'s reads and
  verdict, read-only, ending at the first that needs action; the orchestrator's waits, allowed in its settings).
  `lib/no_ci.py` (pure): whether a PR gets no checks at all (none listed, mergeable, 5 minutes on), for pr-wait's rule
  and for the guard, when a pre-approval meets a report of `--ci none`.
  `lib/carried_waits.py`: the pr-waits yesterday's orchestrator conversation left in the background, carried into
  today's (`only_pr_waits` in `lib/common.sh`; refresh saves them, the check-in loop hands them over; design:
  `docs/design/signals.md`).
  `lib/agy_asks.py` (an `agy` window's command asked of the phone by its PreToolUse hook first, over the same
  files; `agy`'s `Profile.asks`) and `lib/claude_bridge.py` (`bosun hook decide`, the PermissionRequest hook that takes the phone's answer to a question
  or Bash command with no keys; `bridge_hook_settings` in `lib/common.sh` adds it with `BOSUN_PHONE_BRIDGE`) over
  `lib/prompt_bridge.py` (pure files: the hook's request, the answer handed once, withdrawn or taken; the agent-neutral
  `Decider` an agent's `AskReader.decide` names); design: `docs/design/prompt-answers.md`.
  `lib/claude_state.py`: everything read or written in Claude Code's own files (transcripts,
  running-session records, folder trust, error replies, `claude auth status`, the login check
  request); bash reaches them only through it, but for `bosun doctor` showing your saved default. `lib/signals.py`: Claude Code's own signals,
  recorded by async hooks (`bosun hook signal`: what a waiting window was asked, what a turn
  left running, StopFailure); design: `docs/design/signals.md`. `lib/login.py`: whether the login
  works and a window gets real replies (signals combined, the check-in gate, `login.json`). `lib/orphans.py`:
  the helpers a pane's shell leaves behind (`bosun orphans`). `lib/repo_mask.py`:
  the one repo-mask implementation. `lib/window_checkout.py`: a repo window's checkout brought up to its default branch at
  launch (`update_checkout` in `libexec/bosun-launch`, `BOSUN_FAST_FORWARD_CHECKOUTS`, a window's own `fast_forward` in `sessions.yml`) and doctor's line for one behind
  (`check_window_checkouts`); design `docs/design/window-checkouts.md`. `lib/watchdog.py`: the watchdog's table of checks (`CHECKS`),
  awake window, de-dup state and alert sinks; `libexec/bosun-watchdog` only collects the live
  facts (tmux windows, the Claude in each, the check-in loop, launchd) for it; `lib/log_errors.py` (pure) is its
  `log-errors` check's side (an error's lines followed from its first to its stop); `lib/dialog_waits.py` is its `waiting`
  check's side for a permission dialog (read from the screen by each agent's `Screen.permission`, timed there for an agent
  with no record); `lib/disk_space.py` is its disk
  checks' side (the free space, bosun's biggest folders, `du` only for an alert about to go out).
  `bosun worktrees` (`libexec/bosun-worktrees`): `lib/worktree_prune.py` (pure: which worktrees may go and
  why, the offer's decision and what each answer does) and `lib/worktree_prune_live.py` (git, gh, lsof, the
  ledger and `worktree-prune.json`; `offer`, which the morning run starts, and `apply`, which the check-in loop runs).
- Quit (design: `docs/design/menu-bar.md`): `lib/quit.py` (pure: the plan over the windows, its texts, and the run over
  `Ports`: the wait, the second look under the lock, the order of the steps) and `lib/quit_live.py` (the world the
  ports touch: `bosun sessions --json`, the `windows` lock, launchctl and the console job, `bosun stop`; the
  command), which `libexec/bosun-quit` (the command line and settings) runs;
  `lib/quit_state.py` is what it leaves (`quit.json`: since when, whether the morning start is paused), which the
  watchdog and learning's scheduled run skip on, and the morning run when paused (`quit_stopped`, `quit_paused`,
  `quit_clear` in `lib/common.sh`); `bosun start` clears it, `start --unless-quit` (the morning's) never does.
- Sync (design: `docs/design/sync.md`): every ledger write goes through `locked_ledger` into a
  journal that `ledger.json` is the rebuild of, and every knowledge write through
  `knowledge.opened` into one in `knowledge/journal/`. `lib/change_log.py` (pure: the envelope, ids,
  the hybrid clock, the order, and what both stores do alike at their write boundary: the refusal,
  the one-time conversion, the stamp their files record, a deletion's placeholder), `lib/journal.py`
  (a store's journal files, the replica id, transactions, an unfinished transaction set aside, a
  deletion in `local.jsonl`, and the durable writes both stores' files use: every byte, flushed, a
  replace or a new file with its folder flushed), `lib/ledger_changes.py` (pure: the field table, `diff`, `rebuild`),
  `lib/knowledge_changes.py` (pure: a knowledge write's edits, genesis, each file's digest,
  `rebuild`, what an outside edit adopts, never a person deleted on request) and
  `lib/validation.py` (pure: what both stores' `validate` finds: the finding, its severity and
  line, the journal against the files, where a rebuild and a file differ; `bosun doctor` prints
  each line). A change to the knowledge rebuild's rules (`_APPLIERS`, the table its dispatch uses,
  `SKIPPED` or `CHECKED`) trips the rules-digest test in `tests/unit/test_knowledge_changes.py`:
  bump `KG_RULES_VERSION` (`lib/knowledge.py`) and record the new digest under it.
- Setup (design: `docs/design/init.md`): `get.sh` (what `curl | sh` runs: plain POSIX sh, everything in
  functions with `main` last, because people pipe it straight from `main`; a first install's versions side
  by side, taking the newest release (`newest_release`, an sh twin of `lib/update_check.py`'s tag rule, held to
  it by `tests/unit/test_get_sh.py`; `BOSUN_BRANCH` takes a branch's head and `init` follows `main`), and on an
  install `init` set up the hand-over to the install's own `bosun update`; a checkout an older get.sh made, from
  before versions side by side, refused with how to install again, never converted: `look`; `lib/checkout_work.py`
  is what deleting a checkout or a version would lose, which uninstall and the update's prune go by), `lib/preflight.sh` (what
  bosun needs and what to do about what is missing; plain sh, changes nothing, and `init` and `doctor`
  start with it) with its profiles `lib/platforms/<os>.sh` and `lib/harnesses/<harness>.sh`, the installer's look
(`lib/term_look.py` for init, `lib/look.sh` for preflight.sh and install.sh, and get.sh's own copy, held to one output
by `tests/unit/test_term_look.py`; design: `docs/design/init.md`, "The look"), `lib/init_detect.py`
  (read-only: what the Mac shows, Claude Code's files through `lib/claude_state.py`), `lib/init_plan.py`
  (pure: recommended answers, the config files' text, the plan), `lib/init_wizard.py` (pure over a `Ui`:
  the questions), `lib/init_terminal.py` (the keys and screens) and `lib/init.py` (the CLI: writes the
  config with backups, trusts the folders, then runs `install.sh`, which runs `set_wake` (`lib/common.sh`), the one place that sets `pmset` (with `sudo pmset`, or through the wake helper); the
  launchd jobs are rendered and loaded by `lib/common.sh`, which `install.sh` and `bosun update` share).
  `lib/uninstall_detect.py` (read-only: what of bosun is here), `lib/uninstall_plan.py` (pure: what
  goes, what stays, how it reads, by the tables of what bosun's files are in `lib/file_tables.py`), `lib/uninstall_macos.py` (launchd
  and `pmset`) and `lib/uninstall.py` (the CLI) take it off again; `lib/agent_changes.py` records what bosun
  changed in the agents' own files and the worktrees folders it made beside repo windows (`worktrees_folder` in
  `lib/common.sh`, made by `bosun launch`), so that only that is undone. Design: `docs/design/uninstall.md`.
- Events (design: `docs/design/events.md`, behind `BOSUN_EVENTS_ENABLED`): `lib/activity.py`
  (pure: what I said in a window and its attribution, a window's active item, `working`, which
  prompts are mine), `lib/hook.py` + `libexec/bosun-hook` (the repo sessions'
  UserPromptSubmit hook, installed by `bosun launch` through `repo_session_settings`),
  `lib/events.py` + `libexec/bosun-events` (the queue and the dispatcher the check-in loop
  runs), `lib/failed_turns.py` (a repo window whose last turn ended on an API error with work unfinished: its event,
  queued before the dispatcher, and its line in Stuck), `lib/unlock_watch.py` (an approved step that needs the Mac
  unlocked: the lock read with `ioreg` while one waits, its event at the unlock (`AT_ONCE` in `lib/event_model.py`),
  its lines in `bosun context` and on the phone), `lib/redact.py` (shared with learning). The Slack watcher (behind
  `BOSUN_SLACK_WATCH_ENABLED`): `lib/slack_watch.py` + `libexec/bosun-slack-watch` (the
  read-only headless call, checking its JSON, the `slack` events), its prompt
  `orchestrator/slack-watch.md`; `lib/awake.py` is the awake window it shares with the watchdog.
- Learning (`bosun learn`, design: `docs/design/learning.md`; `lib/learn*.py`):
  `lib/learn_digest.py` builds the digest (sessions through a harness adapter, ledger, logs),
  `lib/learn_checks.py` the deterministic ledger hints, `lib/learn.py` the analysis call,
  grounding, de-dup state, `learn:` proposals and `apply`; its prompt is `orchestrator/learn.md`,
  its eval `tests/llm/learn_eval.py` over the fictional world in `tests/llm/learn_world.py`. Its
  launchd agent comes from `templates/launchd-learn.plist`. `bosun sessions --json` lists
  windows.
- Knowledge (`bosun kg`, design: `docs/design/knowledge.md`; data only in
  `$BOSUN_CONFIG_DIR/knowledge/`, never here): `lib/knowledge_schema.py` (pure: entity types,
  `PREDICATE_LIST` with what each connects, single-valued and risk, the People whitelist, source
  kinds and their trust, a site's `schema.json`), `lib/knowledge_model.py` (pure over a `KB`: the
  fact log folded, resolution, the write operations and the auto-confirm rules),
  `lib/knowledge_review.py` (pure: batch groups and decisions, lint), `lib/knowledge_query.py`
  (pure: lookup, search, neighbours, context packs), `lib/knowledge_changes.py` (pure: a write's
  changes for the journal, local where they name a person or hold my words, and the rebuild the
  files are), `lib/knowledge_store.py` (files, lock, git), `lib/knowledge.py` + `libexec/bosun-kg`
  (the CLI and import, and the write boundary: the journal first, then the files and `view.json`;
  reads caught up with the journal, `knowledge.load` being the one reader, which the console calls with the identifiers, forgotten records and key left out; `kg validate`). Quotes of my words are checked
  with `lib/approvals.py`'s genuine-prompt test, in the session that ran `kg` (`calling_session` in `lib/agent_state.py`, through the `AGENTS` table). With `BOSUN_KNOWLEDGE_ENABLED=1`, `bosun delegate` adds the pack, and the orchestrator's and Claude windows' prompts end with `orchestrator/knowledge.md` (`knowledge_rules`, `window_knowledge_prompt` in `lib/common.sh`; `Profile.verifies_quotes` says which agents). `tools/survey_to_kg.py` converts a survey into an
  import file; the fixture knowledge base is `tests/fixtures/knowledge/acme-import.jsonl`.
- Agents (design: `docs/design/harnesses.md`): an adapter per agent, `lib/claude_state.py`,
  `lib/codex_state.py` and `lib/agy_state.py`, each a module with the functions of `Agent` in `lib/agent_state.py`, whose `AGENTS`
  table is the one place that lists them (each module's `PROFILE`, a `Profile` in `lib/agent_files.py`, says
  what it is and can do; `lib/agent_state.py profiles` prints them for the shell, checked in as `lib/agent_profiles.tsv`, which
  `lib/agents.sh` reads without starting Python: written again after a change to a profile or to `AGENTS`) and whose `record` the
  watchdog, ledger and events use. They share `lib/agent_files.py`, and neither imports the other.
  `lib/agents.sh` is the shell side: `agent_state`, `window_harness`, `harnesses_in_use`, `agent_*`.
  `libexec/bosun-launch` holds the flow, and `lib/launch/<harness>.sh` what differs in it
  (`build_agent_args`, `first_prompt`, `run_new`, `run_resumed`). `window_specs` says which agent each window
  runs. `bosun hook turn-end --harness <agent>` (`lib/hook.py`) is what an agent runs when a turn ends, by
  its profile's `turn_end` (`codex-turn-end` is its alias for Codex windows started before, whose launch
  command outlives the bosun that wrote it); each agent's profile has a `Screen` (its readers for its input
  box, questions and rejected pastes, with `lib/screen_text.py`'s helpers; Codex's panes side by side and which
  has the keys are `lib/codex_panes.py`'s, which its screen and its asks' reader share), which `lib/pane_input.py` asks.
  An agent with hooks of its own (`agy`) names them in its profile: `bosun hook agent --harness <agent> --event
  <event>` runs them, and always exits 0, since the agent takes another exit as a refusal of its tool; an
  agent that needs a one-time step (`agy`'s plugin, from `agents/agy-plugin/`) has `Profile.setup`, made by
  `bosun launch` and recorded in `lib/agent_changes.py`, and `Profile.update_args`, its update, run by `bosun
  morning`. `lib/connectors_agy.py` refuses a window instead of limiting it. `lib/relaxed.py` (pure): the families of relaxed commands I name for a window (`relaxed:`, `BOSUN_RELAXED`), which agy's launch exports to its hook (`set_agy_relaxed` in `lib/launch/agy.sh`) and `lib/agy_state.py`'s PreToolUse approves; never git, gh or bosun.
- Console (`bosun console`, design: `docs/design/console.md`): `lib/console_server.py` (the
  HTTP server and its request checks: bind address, Host, token cookie, static allowlist,
  headers), `lib/console_data.py` (ledger snapshots, `/api/version`, what the views share),
  `lib/console_ledger.py` (pure: the Ledger list, item page and "needs you"),
  `lib/console_live.py` (the only I/O for Sessions and health: `sessions --json`, `watchdog
  --facts`, the watchdog's `status_data`, state files; cached) and `lib/console_sessions.py`
  (pure: window cards, waiting windows, health), `lib/console_stats.py` (pure: the Stats metrics,
  defined in the design note) over what `lib/console_state.py` reads of the events, Slack watcher
  and learning state, `lib/console_learn.py` (pure: the Learning view), `lib/console_library.py`
  (pure: Library entries, config masking, front matter, effective task types from
  `delegate.task_files`) and `lib/console_files.py` (the Library's file list from fixed roots,
  addressed by opaque keys, and the learning reports'), `lib/console_knowledge.py` (pure: the
  Knowledge view's cards, search, entity pages, process flows, review batch and decisions),
  `lib/console_kg_graph.py` (pure: the neighbourhood graph's walk and layout),
  `lib/console_kg_views.py` (pure: the Ontology page's Briefing and Constellation; the
  approved prototype of its treatments is `docs/design/prototypes/knowledge-treatments/`) and
  `lib/console_kb.py` (its only I/O: reads the knowledge base, never identifiers; saves a review
  decision, the console's one write, `POST /api/knowledge/review`, guarded in `console_server.py`'s
  `write_refusal`), `lib/console_kg_sources.py` (readable fact sources: a memory note's title and
  Library link, a session's name; cached), the page in `console/` (`index.html`, `app.js`,
  `app.css`; no build step; its design tokens are the custom properties at the top of `app.css`).
  `tests/js_check.sh` checks `app.js` with node if it is installed (a fake DOM in
  `tests/js/app_check.js`, rendering views from `tests/js/api_models.py`; no npm packages).
  Its fixture ledger is `tests/fixtures/console/acme-ledger.json`, rebuilt with the real ledger
  commands by `make-acme-ledger.sh` there (its build day, its replica and one write per second
  are pinned, so the ids stay).
- Status for the menu bar app (`bosun status --json`, design: `docs/design/menu-bar.md`): `lib/menu_status.py`
  (pure: the level, sentence and lines from the watchdog's checks and its gate on a missing session
  (`watchdog.session_gate_kind`), `console_sessions.waiting_in` and the quit record, `snapshot`; its `CONTRACT` only grows) and `lib/menu_status_live.py` (its only I/O, through
  `console_live`'s readers; the command, which always prints the object). The keep-awake end is
  `keep-awake-<session>.json`, written by `record_keep_awake` in `lib/common.sh` (by `bosun morning`, and by
  `bosun settings set` when a new until moves a running keep-awake's end) and removed by `bosun stop`, read by
  `lib/keep_awake.py` (status and quit). A sign-in setup still waits for you on after the morning started the windows
  is `setup-waits-<session>.txt`, kept by `bosun morning` and `lib/setup-helpers.sh`, read by `lib/setup_waits.py`. The app's Start is `bosun morning --now --background`, which only
  kickstarts the `.now` job (`now_label`, `templates/launchd-now.plist`, which runs `morning --now`) so that launchd
  and not the app is the parent of what the run starts; the morning logic stays in the `--now` path. `bosun update`
  stays a detached child of the app (a job could boot itself out reloading plists).
- Settings (`bosun settings get|set|allow-wake`, design: `docs/design/control-panel.md`): `lib/settings.py` (the table
  of the keys it offers, their checks as `bosun init`'s, the view `get` prints, whose the Mac's wake is, and the write
  through `init_plan.set_settings` and `init.write_with_backup`) and `libexec/bosun-settings` (the command: what a change
  needs done, the reload, the wake moved through the wake helper or `sudo pmset`, the keep-awake, and the put-back when a
  step fails; `allow-wake`, which installs the helper and its sudoers rule as root). The app's Settings window is a view
  over these two commands. The wake helper (design: `docs/design/control-panel.md`, "The wake without a password"):
  `templates/bosun-wake` (root's, runs only `pmset repeat wakeorpoweron` with checked days and time), `lib/wake_helper.py`
  (its paths, the sudoers rule's text, the root-ownership check, doctor's line) and `wake_helper_allowed` in
  `lib/common.sh` (`sudo -n` running its `--check`); `BOSUN_TEST_WAKE_ROOT` (TEST ONLY: the unit tests' scratch
  environment and the smoke suite set it, and doctor warns) puts both files under a test's folder.
- Config changes on my yes (`bosun config policy|sessions|env`, design: `docs/design/config.md`): `lib/config_change.py`
  (pure: each change, its refusals, `TERMINAL_ONLY`, the diff) and `lib/config_edit.py` (the files, the quote from my
  last prompt, the backup, the write, `config-history.jsonl`), run by `libexec/bosun-config` under init's lock; the
  orchestrator's only way to change a file, allowed by `APPROVAL_RECORD_COMMANDS` in `lib/common.sh`.
- The phone relay, bosun's side (`bosun phone report|answer|relay`, design: `docs/design/phone-relay.md`, plan:
  `docs/plans/phone-relay-mac.md`, guide: `docs/phone-app.md`): `libexec/bosun-phone` (the command), `lib/phone_report.py`
  (pure: the report the phone decodes; its sample `phone/Tests/CodecTests/Fixtures/phone-report.json`, written by
  `tools/contract_samples.py`), `lib/phone_ids.py` (pure: the deployment id, iCloud record names and ask ids, held to
  the phone's test vectors), `lib/claude_prompts.py` (pure: what a waiting Claude Code window asks, from its transcript
  and the signals, and the keys that answer it, recorded in `tests/fixtures/claude/prompts/<version>/`; read through
  `Profile.asks`, an `AskReader` with `AnswerKeys` in `lib/agent_files.py`), `lib/phone_answer.py` (pure over `Ports`:
  the answer typed only while the window still waits at that ask, the screen checked before every key),
  `lib/phone_live.py` (the live facts and ports, the slow cache `phone-slow.json`, the asks it sent `phone-sent.json`, the window prompts the phone answered `phone-typed.json`, the answer lock),
  `lib/phone_settled.py` (pure: what settled each proposal and decision ask that left the report, the status's `settled`),
  `lib/phone_proposals.py` (the orchestrator's proposals the report sends, and the phone's Approve or Reject of one,
  written in process under the ledger's lock; what the phone may answer is `approvals.phone_scope_problem`, which the
  guard asks too), `lib/misplaced_approval.py` (an approval I typed in a window that waits for none: the prompt hook keeps it, the
  report says it once, and it approves nothing; what the window had said before is read by its agent's `Profile.prompts`, a
  `PromptReader`: `lib/agy_said.py` for `agy`), `lib/phone_decisions.py` (the open decisions the report sends as choices, and my answer to one,
  an option or my words, recorded as decided; it approves nothing) and
  `lib/phone_relay.py` (the relay's bundle checked and placed, the deployment id written once, `status` and
  `doctor`); the launchd job is `templates/launchd-relay.plist` (`relay_label`, `render_relay_plist` in
  `lib/common.sh`). A phone message is `bosun send` under `BOSUN_VIA_RELAY=1` (the relay's plist; `bin/bosun` keeps it
  only for `send` and `phone`), noted as mine in `lib/activity.py` and never genuine in `lib/approvals.py`. Quit, `app
  remove` and `bosun doctor` name the relay; `bosun uninstall` removes it.
- The menu bar app's lifecycle (`bosun app`, design: `docs/design/menu-bar.md`): `libexec/bosun-app` (the commands, and
  `login on|off`, which render and load `templates/launchd-app.plist` through `render_app_plist`, `app_label` and
  `reload_job` in `lib/common.sh`; the login job is there while its plist is, which `reload_changed_jobs` keeps current
  and never makes), `lib/app_release.py` (pure: the publisher, the release address, the code requirement the signature
  must meet, which archives are refused, `status`) and `lib/app_install.py` (the live side, every external tool through
  one `Runner`: `verify`, the download, the placing, the sweep of what a killed install left, quit and delete). The
  Team ID is checked with `codesign -R` against the certificates, never read from `codesign`'s text. The publisher is
  `app/publisher.json`, the version `app/VERSION`.
- The menu bar app itself (`app/`, a Swift package; design: `docs/design/menu-bar.md`, plan:
  `docs/plans/menu-bar-app.md`): `BosunMenuCore` is pure (no I/O, no AppKit) and carries the most tests (`Contract.swift`: the JSON of part 1's
  commands, each with `"contract": 1`; `MenuModel.swift`: the menu each state becomes, `FlowState` (one flow at a
  time) and `shouldExitAsSecondCopy`; `UpdateFlow.swift` and `QuitFlow.swift`: the flows as state machines, with the
  `bosun` commands each step runs; `BosunCLI.swift`: the one protocol the app runs bosun through, the commands and
  their timeouts as values, and `FakeBosunCLI`). The tests decode `app/Tests/BosunMenuCoreTests/Fixtures/*.json`,
  which `tools/contract_samples.py` writes from part 1's own pure functions (quit's results from its run over fake
  ports): a change to what `bosun status --json`, `update --check|--dry-run --json`, `quit --json` or `app status
  --json` print fails `tests/unit/test_contract_samples.py` until `uv run python tools/contract_samples.py` writes the
  fixtures again, and the Swift side follows. The app reads nothing of bosun's but what those commands print (the
  contract rule: `bosun ... --json` is its only input, and `menu_status.CONTRACT` only grows: a field is added, never
  renamed or removed, so an older app still reads a newer bosun). `app/` holds `Package.swift`, `Sources/`, `Tests/`,
  `Resources/` (`Info.plist.in`, the icons), `build.sh`, `publisher.json` and `VERSION`; Swift's lint is under Tooling.
  What the AppKit shell needs is split by whether it touches the system. Pure, in the core (so tested, and counted by the
  floor): `AppCoordinator.swift`, `AppCoordinator+Update.swift`, `AppCoordinator+Settings.swift` and `AppCoordinator+Windows.swift` (what is chosen, as
  flows over `AppUI` and `ScriptWriting`: the shell's whole surface), `Settings.swift`, `SettingsSchedule.swift` and
  `ContractSettings.swift` (the Settings window's state, its Schedule draft, and `settings get|set --json`),
  `DialogSpecs.swift` (every dialog's words, buttons and boxes, and what
  each answer means to a flow), `Poller.swift` (the timing, on a clock it is given), `Launch.swift` (the arguments, the
  one-copy rule over a start-time reader it is given) and `TestHooks.swift` (the VM suite's hook formats, the menu as
  JSON). `Sources/BosunMenuSystem` (Foundation only, depends on the core) is what touches the system: `ProcessBosunCLI`
  (bosun run for real, with timeouts that stop a command's whole process group), `ProcessStartTime` (sysctl),
  `HookFiles` (the hooks' folder and `LoggingBosunCLI`) and `CommandScriptWriter` (the `.command` files); its tests are
  `BosunMenuSystemTests`. `Sources/BosunMenu` is only AppKit: `MenuRenderer` (a `MenuModel` as an `NSMenu`, updated in
  place), `Dialogs` (a `DialogSpec` as an `NSAlert`), `SettingsWindow` (the Settings window, SwiftUI over the core's
  `SettingsState`), `StatusItemController`, `AppShell` (the `AppUI`), `AppDelegate`, `main.swift`. Start is `bosun morning --now --background`, a short command, never a child the app leaves running
  (the Mac's privacy prompts would name the app); only `update --yes` is started detached.
- bosun.app's build (design: `docs/design/menu-bar.md`, "The bundle and its pictures"): `app/build.sh` (the bundle
  from `swift build`, `app/Resources/Info.plist.in`, signed with the bundle id from `app/publisher.json` as its
  identifier, zipped; what `bosun app install --build` runs, ad hoc) and the pictures `tools/app_icons.py` made once
  from `docs/assets/logo.png` (`app/Resources/`; `tests/unit/test_app_icons.py` checks them).
- The iPhone app (`phone/`; guide `docs/phone-app.md`, design `docs/design/phone.md`, plan `docs/plans/phone-app.md`):
  an xcodegen project (`phone/project.yml`, the project itself never committed; targets: the app, its notification
  service, Intents and Live Activity extensions, the UI tests, and `BosunRelay`, the relay that carries requests,
  answers and commands between iCloud and bosun) and a Swift package of the shared codec (`phone/Package.swift`,
  over `phone/Shared/Codec`, the pure core and its tests; the relay's AppKit, CloudKit and launchd side is
  `phone/Relay/`, and its pure engine `phone/Shared/Codec/Relay*.swift`, tested in `phone/Tests/CodecTests`). `phone/build.sh` (its `# Usage:` header: gen, sim, mac,
  test, uitest, layout, gallery, icons, ci, build-number, archive, upload, relay, clean) replaces a Makefile, as
  `app/build.sh` does. The layout checks (design `docs/design/phone-layout.md`): the codec's pure rules and stress
  fixture (`LayoutRules.swift`, `DemoData+Stress.swift`), the app's DEBUG measuring and the shared one-line
  components (`phone/Phone/Sources/Layout/`), the UI tests over one screen list (`phone/UITests/LayoutScreens.swift`,
  `LayoutStressUITests`, `GalleryUITests`) and the gallery page (`tools/phone_gallery.py`). Every id derives from `$(BUNDLE_PREFIX)` in `phone/Config/Base.xcconfig`, which `tools/phone_identity.py
  xcconfig` writes with the team into the git-ignored `phone/Config/Publisher.xcconfig` from `app/publisher.json` (and
  `export-options` the export plists); a git-ignored `phone/Config/Local.xcconfig` overrides them for a fork;
  `tests/unit/test_publisher_values.py` fails on the publisher's values in any other tracked file. Signing reads the
  App Store Connect key from `APPLE_API_KEY_PATH`, `APPLE_API_KEY_ID` and `APPLE_API_ISSUER_ID` and prints no value;
  the build number is the UTC time. `tools/phone_icons.py` makes the icons, the card's knot glyph and the launch screen from
  `docs/assets/logo.png` (`phone/build.sh icons`). Its hooks and CI job are under Tooling. The iCloud container keeps
  the proof of concept's `.poc` name, so the installed TestFlight app keeps its data.
- `orchestrator/repo-window.md` (a Claude Code repo window's own rules, its system prompt from launch: `repo_window_rules`
  in `lib/common.sh`), `orchestrator/policy.md` (appended to the orchestrator's system prompt),
  `orchestrator/plugin/commands/chores.md` (the chores procedure), `orchestrator/settings.json`
  (the orchestrator's own permissions, generic; a site replaces it with
  `BOSUN_ORCHESTRATOR_SETTINGS`; repo sessions use `BOSUN_CLAUDE_FLAGS` or `BOSUN_CODEX_FLAGS`).
- `orchestrator/tasks/<type>.md`: one file per delegated task type (front matter: what the repo
  session may and never does, what the orchestrator does afterwards; body: the rules sent to the
  session). `_common.md`: rules every task gets. Sites can add or replace task types and add shared
  rules in `$BOSUN_CONFIG_DIR/tasks/`, and append to the policy with
  `$BOSUN_CONFIG_DIR/policy.md`; keep team- or person-specific procedure there, not here.
- Docs: `README.md` is the front page (what bosun is, a quick start, the guide list), kept short;
  the user guides are `docs/*.md`, one per part; design notes are in `docs/design/`, plans in
  `docs/plans/`. A user-facing change goes in its part's guide. They are also the docs site
  (`mkdocs.yml`: its `nav` lists every page; `tools/mkdocs_hooks.py` adds the root pages and points
  links at the site; published by `.github/workflows/docs.yml`; guide: `docs/development.md`, "The
  docs site"). The site's home page is `docs/index.md` with `theme/home.html`, its look `theme/` and
  `docs/assets/site.css`, and its live examples `docs/assets/home/examples.js`, fed by
  `tools/docs_examples.py` from bosun's own tables and fixtures, and its two pictures (`chart.js`, `whiteboard.js`
  with the vendored rough.js; `docs/development.md`, "The docs site"). A new page goes in `nav` and the
  guide table of `README.md`.

## Common changes

- **A task rule** ("open normal PRs, not drafts", "reply in the Slack thread after a review"):
  edit `orchestrator/tasks/<type>.md`, both the body and the front-matter summary. If it adds or
  changes a ledger step, check the state exists (`bosun ledger kinds`). If the orchestrator's
  part changes (what it proposes afterwards, when it may delegate), also update `followup:`, and
  `policy.md` or `chores.md` only where they name that step. Paste the new
  `bosun delegate --list --markdown` rows into the task table in `docs/orchestrator.md`.
- **A new task type:** add `orchestrator/tasks/<type>.md`; mention it where `policy.md` lists the
  types and where `chores.md` should use it.
- **Wording the orchestrator or repo sessions act on** (`policy.md`, `chores.md`, task files):
  run the real-Claude free-text tests for the cases it touches (`tests/llm/free_text.py --only
  ...`, see Tooling) and add a case for a new phrasing. For `orchestrator/learn.md`: bump its
  `version`, then run `tests/llm/learn_eval.py`. For `orchestrator/slack-watch.md`: bump its
  `version`, then check a real `bosun slack-watch --dry-run` (read-only; it prints the searches
  it ran and the counts per kind).
- **An outreach channel:** a row in `CHANNELS` (`lib/ledger.py`) and in the send/reply table of
  `chores.md` step 5.
- **An outreach purpose:** `PURPOSES` (`lib/ledger.py`) and the `reach-out` help there, the
  purpose lists in `policy.md` (with what each means) and `orchestrator/tasks/_common.md`, and the
  outreach table in `docs/orchestrator.md`.
- **A launchd job:** its template in `templates/` (the hook checks it is XML), a label helper listed in `job_labels`,
  `render_job` and `reload_changed_jobs` (`lib/common.sh`), and in the Mac VM (`tests/sandbox/e2e_lib.sh`,
  `tests/install_e2e.sh`) a check that it loads and does what its plist says, and that uninstall removes it
  (`jobs_are_gone`).
- **A watchdog check:** a row in `CHECKS` (`lib/watchdog.py`), a line in
  `libexec/bosun-watchdog`'s usage (`tests/unit/test_watchdog_usage.py` checks they match), and the table in `docs/watchdog.md`.
- **A ledger kind:** an entry in `KINDS` (`lib/ledger.py`) and the list of item ids in `docs/orchestrator.md`.
  A change to `KINDS`' transitions trips the rules-digest test (`TestRules` in
  `tests/unit/test_ledger_changes.py`): bump `RULES_VERSION` (`lib/ledger.py`) and record the new
  digest under it. One that removes a move or renames a state first needs the rebuild decision of
  2026-11-04 in `docs/design/sync.md` built (the rebuild re-checking only a change that lands on
  ones its writer had not seen), and a migration for earlier changes.
- **A data format change** (what a store holds on disk: the ledger's field table or maps, the
  knowledge base's files or journal ops, the change envelope): `tests/unit/test_store_formats.py`
  fails on the digest. Bump `ledger.LEDGER_FORMAT` or `knowledge_store.KNOWLEDGE_FORMAT`, add a
  migration in `lib/migrations.py` with a fixture in the old format under
  `tests/fixtures/migrations/`, and record the new digest under the new version. The knowledge
  base's version is in `knowledge/format.json`, the ledger's in `ledger.json`'s `version`.
- **A link relation:** a row in `RELATIONS` (`lib/lineage.py`, with its inverse and the family in
  which cycles are refused), the lineage section of `docs/orchestrator.md` and the relation list in `policy.md`.
  It trips the same rules-digest test: bump `RULES_VERSION` and record the new digest.
- **A workstream rule criterion** (beyond repo, title, channel, kind): `RULE_KEYS`, a test in
  `RULE_TESTS` (`lib/workstreams.py`), the rules section of `docs/design/workstreams.md`, and
  `examples/generic/workstreams.json` if it helps. Sites' rules stay in their config dir.
- **A ticket backend** (another tracker): a row in `BACKENDS` (`lib/tickets.py`: key format, how
  to read it, how an approved change is made, its status categories and names), the tickets
  section of `docs/orchestrator.md`, and a test in `tests/unit/test_tickets.py`. Site status names belong in
  `BOSUN_TICKET_STATUS_MAP`, not in the table.
- **A connector a window should reach** (Slack for the orchestrator, a tracker for a repo window): a
  config value, never code: `BOSUN_ORCHESTRATOR_CONNECTORS`, `BOSUN_CONNECTORS` or `connectors:` in a
  `sessions.yml` entry, in the site's config dir (`bosun init` asks for the orchestrator's). No server's
  name goes in the repo. A new way to name a server, or an agent update that changes how one is switched
  off: that agent's module, `lib/connectors_claude.py` or `lib/connectors_codex.py` (on Codex, `codex_args`
  and its shape check `codex_connector_args_valid` in `lib/launch/codex.sh` change together),
  `docs/design/connectors.md`, and a run of `tests/sandbox.sh mac live` (its connectors part).
- **An outward tool to gate** (approvals): a row in `GATED_MCP` / `GATED_COMMANDS` (`lib/guard.py`)
  and its `ask` rule in `orchestrator/settings.json`; a standing class: `STANDING_CLASSES` and its
  check in `lib/approvals.py`, its config keys, the design note and `docs/permissions.md`.
- **A knowledge predicate or entity type:** an entry in `PREDICATE_LIST` or `ENTITY_TYPES`
  (`lib/knowledge_schema.py`), the table and the single-valued and high-risk lists in
  `docs/design/knowledge.md`, and a test in `tests/unit/test_knowledge_schema.py`. A predicate
  about a person widens the People whitelist: only factual, work-operational ones, and say why in
  the commit. Site-specific predicates belong in `$BOSUN_CONFIG_DIR/knowledge/schema.json`.
- **A config key:** default in `lib/common.sh` and the same value in
  `examples/generic/bosun.env` (tests check they match); any other example only lists
  overrides. The guide in `docs/` if users should know. Renamed or removed: a row in `CONFIG_RENAMES`
  (`lib/migrations.py`), which `bosun update` applies to `bosun.env`. A new key whose default would
  change what an older install did, or that needs a word in the update's plan and summary: an entry
  in `CONFIG_ADDED` there (its kept value, written to `bosun.env`, its note, and for a kept value the
  unset note that the plan, the summary and `bosun doctor` say while `bosun.env` does not set it). A change to one of my own files
  (`sessions.yml`, `policy.md`, `tasks/`) is never made for me: a row in `USER_FILE_CHANGES` there.
- **Any substantial change** (an agent or OS, install steps, what runs where, a default, a command): every doc
  it affects changes in the same pull request, not later. Grep for what it touches ("Claude Code", "macOS
  only", old flags, install lines) across the README, `docs/`, `ROADMAP.md`, `SECURITY.md`, `CONTRIBUTING.md`,
  `examples/` and `.github/` templates, and say in the pull request which changed.
- **An OS to support:** a profile in `lib/platforms/` with the same functions as the others
  (`tests/unit/test_preflight.py` checks); what else still assumes macOS is in `docs/design/init.md`.
- **An agent to support:** `docs/design/harnesses.md#adding-another`. Shared code asks the `AGENTS` table, the
  agent's `Profile` or a module per agent; an `if` on an agent's name in shared code means something belongs in
  its module or profile, and `tests/unit/test_agent_names.py` fails on it.
- **A Codex fact changes** (after a Codex update): `lib/codex_state.py`, the note at its top,
  `tests/sandbox/codex-stand-in` so the stand-in does it too, and `docs/design/harnesses.md`.
- **An agy fact changes** (after an `agy` update or a live run): `lib/agy_state.py`, its docstring,
  `tests/sandbox/agy-stand-in` so the stand-in does it too, `tests/fixtures/agy/` (the recorded hook payloads,
  screens and listings) and `docs/design/antigravity.md`.
- **A file bosun writes in its state or config folder, or anything it leaves elsewhere:** a row in `STATE_FILES`
  or `CONFIG_FILES` (`lib/file_tables.py`, which uninstall and the update's backups both go by), or a step in
  `lib/uninstall_plan.py`, or uninstall leaves it behind. The smoke suite
  fails on a file in the state folder that the table does not list. A change in an agent's own files, or a folder
  bosun makes outside its own, goes on record in `lib/agent_changes.py`.
- **An answer `bosun init` offers:** a field of `Answers` (`lib/init_plan.py`) with its check, what
  it recommends, the key in `env_groups` if it sets one, the table in `docs/design/init.md` and a
  test in `tests/unit/test_init_plan.py`.
- **A macOS tool bosun starts to use:** a stand-in in `tests/sandbox/macos/`, so `tests/sandbox.sh` still
  passes without it, and a check in `tests/install_e2e.sh` for the real one.
- **A check in a Mac VM suite** (`tests/install_e2e.sh`, `tests/work_e2e.sh`, `tests/app_e2e.sh`,
  `tests/sandbox/live.sh`): in the part it belongs to (its `part_<id>`), and the files it rests on in that part's
  `covers`; a new part is a `part` line among the others, its `part_<id>` and a `minutes` line in
  `tests/vm_selection.txt`. A new file, or a new function of `lib/common.sh`: a part's `covers` or a rule there, or
  `tests/unit/test_vm_selection.py` fails and says which.
- **A new kind of file written by hand:** its linter in `.pre-commit-config.yaml` and `pyproject.toml`'s
  dev group, here under Tooling. If it is glue code in Python, add it to mypy's `files` and to the
  complexity hooks, which do not cover `tests/`. A file in a new place needs a rule for the commit
  hook's test selection (`impacted_map` or `impacted_invalidate_all` in `pyproject.toml`), or
  `tests/unit/test_impacted_rules.py` fails.
- **A unit test that runs bosun's programs, or reads the docs or another repository file:** its line
  in `impacted_map` (`bin/bosun=<test>`, `mkdocs.yml=<test>`, ...); `tests/unit/impacted_guard.py`
  fails the test until it is there and says which. A test importing a helper or another test file of
  `tests/unit` needs nothing: the plugin follows it.
- **A phone screen change** (what a screen of the iPhone app shows): pills, badges and button labels from the shared
  components in `phone/Phone/Sources/Layout/`, a new screen in `phone/UITests/LayoutScreens.swift`, and the pull
  request is marked ready once `phone/build.sh layout` passes and the gallery from `phone/build.sh gallery` was sent
  to the owner (it does not wait for the owner to look at it); say in the pull request that it was sent. A fix of a
  fault in `LayoutScreens.known` removes its line there. Design: `docs/design/phone-layout.md`.
- **A menu item** (bosun.app): the item and its state in `MenuModel.swift` (and its dialog in `DialogSpecs.swift`, if it
  opens one), the `bosun` command it runs in `BosunCLI.swift` (a new command is a command first: `libexec/`, its
  `# Usage:` header, `docs/commands.md`, and a `--json` output if the app reads it, with its `CONTRACT` grown, never
  changed), the contract fixture (`uv run python tools/contract_samples.py`, which `tests/unit/test_contract_samples.py`
  checks), the VM suite's step (`tests/app_e2e.sh`, run with `tests/sandbox.sh mac app`) and the guide
  (`docs/menu-bar-app.md`).
- **A command:** `libexec/bosun-<cmd>` with a `# Usage:` header that holds all of its help
  (`bin/bosun` prints it for `--help`, with no flag handling of the command's own for exactly that;
  `die_usage` reports usage errors with exit 2), a line in `bin/bosun`'s usage, the
  table in `docs/commands.md`, and smoke tests.
- **A command or background job that writes a store** (the ledger, the knowledge base): it runs
  under `update_gate.guarded` (`lib/update_gate.py`), or catches `WriteRefused` and fails its run in
  one line.

## Tooling and checks

One-time setup: `uv sync && uv run pre-commit install` (commit, commit-msg and pre-push hooks).
All tools come from the uv-locked dev group in `pyproject.toml`, so `uv run <tool>`, the hooks
and CI agree on versions. On commit (`.pre-commit-config.yaml`; run all with `uv run pre-commit run --all-files`),
in this order, stopping at the first hook that fails (`fail_fast`), so a lint or format failure never pays for the
tests, which come last (CI's `lint` job runs a copy with `fail_fast: false`, so it reports every finding in one run):

- Python: ruff (lint incl. McCabe complexity <= 10, isort, bugbear, security; format), mypy
  --strict, complexipy (cognitive complexity <= 15), lizard (cyclomatic <= 10, <= 60 lines).
- Shell: shellcheck (`-S style`, follows `source` via `.shellcheckrc`), shfmt (2-space indent,
  indented `case`, from `.editorconfig`), and `tools/shell_complexity.py` (functions: branch
  count <= 15 and <= 60 lines; script bodies <= 25 and <= 120 lines), since the Python tools do
  not read shell; and `tools/bash32_hook.sh`, every script parsed by macOS's own `/bin/bash` 3.2
  (`bash -n`), which caught what shellcheck and bash 5 missed, skipping in one line where
  `/bin/bash` is not 3.2 (CI's Linux `lint`).
- Swift (the menu bar app in `app/`; three hooks on `files: ^app/`, so a Python-only commit pays nothing, each
  run only on a Mac and skipping with one line elsewhere or when `swift` is absent, through `tools/swift_hook.sh`:
  CI's Linux `lint` job has a `swift` that cannot build AppKit, and the macOS `app` job runs them; and the same three
  for the iPhone app, `tools/swift_hook.sh <check> phone`, on `phone/` and on the configs it shares,
  `app/.swift-format` (which `phone/.swift-format` links to), `app/.swiftlint.yml` (which phone's SwiftLint config
  inherits, linting only phone's folders) and `app/Tests/.swiftlint.yml`, run in CI by the macOS `phone` job): `swift format lint --strict` (the
  toolchain's swift-format, `app/.swift-format`), SwiftLint (the SwiftLintPlugins package's command plugin, its version
  pinned in `app/Package.resolved`; `app/.swiftlint.yml` has the repo's limits: cyclomatic 10, function body 60, type
  body 300, file 400; `force_unwrapping`, `force_try` and `force_cast` errors in Sources, allowed in Tests; no `print`
  in Sources) and `swift test -Xswiftc -warnings-as-errors`. The lint and test hooks first run `swift package resolve`
  holding a lock beside SwiftPM's Mac-wide cache (`tools/swift_hook.sh`), since two parallel worktrees failed
  resolving into it at once. Swift 6 language mode, so strict concurrency. The floor is 95% of the lines of each of
  `Sources/BosunMenuCore` and `Sources/BosunMenuSystem`: `cd app && swift test --enable-code-coverage -Xswiftc
  -warnings-as-errors`, then `uv run python tools/swift_coverage.py` (it reads `llvm-cov export -summary-only` and
  names the files under the floor). While iterating run `swift test --filter <suite>`, not the lot. When a limit
  trips, split the function, as for Python.
- Everything else written by hand: hadolint (Dockerfiles), actionlint and zizmor (workflows; actions are
  pinned by commit, with the tag in a comment that Dependabot keeps up to date), the Dependabot config's
  schema, valid XML in the plist templates (Apple's `plutil` is more lenient than XML), `typos`
  (`_typos.toml` lists words it should leave alone), `tools/check_links.py` (relative links and
  anchors between the docs, as GitHub resolves them) and `mkdocs build --strict` (the docs site: every
  page in `nav`, links and anchors on the site, and no list glued to the paragraph above it, which the
  site would show as one paragraph).
- Hygiene: whitespace, line endings, JSON/TOML/YAML syntax, shebangs vs executable bits, symlinks,
  credentials and private keys, `uv.lock` in sync, and no commit directly on `main`.
- Publishing: detect-secrets against the audited `.secrets.baseline` (after a reviewed false
  positive: `uv run detect-secrets scan --baseline .secrets.baseline`, then `uv run
  detect-secrets audit .secrets.baseline`), and `tools/forbidden_terms.py` on staged files and
  commit messages (see Publishing below).
- The unit tests the change can reach, in parallel (`pytest -n auto --impacted`, pytest-impacted
  and pytest-xdist; `--dist=worksteal` is in `pyproject.toml`'s `addopts`, so an idle worker takes
  queued tests from a busy one): the change is what git has uncommitted, so `pre-commit run --all-files`
  selects the same. The hook runs them through `tools/unit_hook.py`, which skips the run in one line when
  exactly these inputs passed it in the last day: its key is the files on disk (tracked and untracked, as
  `git add -A` sees them), the index's tree, HEAD, the Python, `uv.lock`, `pyproject.toml`, the arguments
  and the `PATH`, `PYTHON*`, `PYTEST*` and `BOSUN_*` variables, recorded in the git-ignored
  `tests/.unit-cache/` (`BOSUN_UNIT_NO_CACHE=1` ignores it). A change to a module that many others import (`ledger.py`, but also small ones such
  as `similar.py` or `screen_text.py`) reaches most of the suite through the import graph, so such a
  commit pays nearly the full run (about a minute); that is the selection being right, not loose, and a
  docs edit pays about ten seconds. Before a push, the smoke sections the change can reach, three shards side by side (end to end
  only; the build-out setting: see below; skipped if this exact tree passed a whole run here in the last 24 hours,
  left to the merge queue when the hook would take more than three minutes on them); in CI, every
  unit test, and the smoke sections the change reaches in the merge queue (the whole suite nightly), split over
  three macOS runners.

Which tests a change reaches: the plugin follows Python imports from `lib/` (an import root, as
pytest's `pythonpath` entry; `impacted_module = "lib"`) and between the test files and the helpers of
`tests/unit`, which has no `__init__.py`; everything else is a rule in `pyproject.toml` (`impacted_map`, `impacted_invalidate_all`), read by
`tests/unit/impacted_rules.py`. A rule may select more than it needs, never less: when unsure, a glob
in `impacted_invalidate_all`. A change to bosun's programs (`lib/*.sh`, `libexec/`, the installers)
or to any `lib/*.py` counts as one to `bin/bosun`, which selects the tests that run or read the
programs; so does what bosun reads as it runs (`orchestrator/`, `templates/`, `console/`, `examples/`,
`agents/`), plus the tests that read those files in their own process (a line per folder and test,
`console/*=<test>`; about 15% of the suite each, where they ran all of it); a docs page counts as one to
`mkdocs.yml`, which selects the tests that read the docs; the fixtures, `app/VERSION`,
`app/publisher.json` and `conftest.py` run every test (the plugin leaves a conftest's imports out of its analysis, so
`lib/journal.py` and `lib/change_log.py`, which it imports, select their importers, not every test). A
glob's `**` matches any depth (`docs/**`, `tests/fixtures/**`), `*` one level, both from the right, as
the plugin matches (`pytest_impacted.strategies.matches_any_glob`, which `impacted_rules.matches` calls). `tests/unit/test_impacted_rules.py` runs on every
commit and fails on a file no rule covers, and on a test the plugin would not select for a module
it imports (through another test too: that is a map line); `tests/unit/impacted_guard.py` fails a
test that reads or runs a file whose change would not select it, and says which line to add. The
unit tests flush the journal with fsync, not F_FULLFSYNC (`conftest.py`): in parallel, F_FULLFSYNC
queued every worker behind the drive. The unit tests run bosun on scratch folders of their own
(`BOSUN_CONFIG_DIR`, `BOSUN_STATE_DIR`, `BOSUN_LOG_DIR` and a tmux socket, set by `tests/unit/real_dirs_guard.py` from
`conftest.py`), never on the config a bosun window or the commit hook passes on, and a test that opens a file of my
real state or config, or runs bosun on them, fails. The smoke suite does the same for the commands it runs
(`BOSUN_PLAIN_FSYNC=1`, `lib/journal.py`): TEST ONLY, never set it in real use, it weakens the durability of both
stores, and `bosun doctor` warns while it is set. The suite also keeps its files in its own temp folder, and
`tests/unit/test_smoke_state.py` fails on a `/tmp/<name>` path in the suite's scripts, so that suites of several
worktrees can run side by side.

**TEMPORARY (since 2026-12-16, the owner's choice while macOS runners are short): no macOS suite runs on pull
requests or in the merge queue.** The smoke shards run only nightly and by hand, `smoke` is not a required check, and
`Install`'s `clean-mac` skips pull requests; run them by hand when a change needs them (`gh workflow run CI --ref
<branch>`, `gh workflow run Install --ref <branch>`, or `tests/smoke.sh --jobs 3` and `tests/sandbox.sh mac run`
here). A repository admin may merge a pull request past the queue (`gh pr merge --squash --admin`: the ruleset's
`bypass_actors`, `pull_request` mode). How to bring the suites back: `docs/development.md`, "CI and the merge
queue". What follows describes CI with them.

CI (`.github/workflows/ci.yml`) runs the same on every pull request to `main` and on every merge group
of the merge queue (`merge_group`: without it the queue waits forever for checks that never report): all the hooks
(`lint`; the forbidden-terms list comes from the `FORBIDDEN_TERMS` Actions secret, and the pull
request's title, description and commit messages are checked too; for a merge group only the commit
messages between its `base_sha` and `head_sha`), every unit test in parallel on
Python 3.13 and 3.14 (the floor is `requires-python`; 3.15 comes back once it is released and the suite
is fast) with a floor under coverage, measured through `sys.monitoring` (`COVERAGE_CORE=sysmon`: coverage's
default on 3.13 is `sys.settrace`, which made every test about a quarter slower; the same lines are reported)
(`test (<version>)`, never `--impacted`), the end-to-end smoke suite on macOS, split over three runners at once
(the `smoke-shard` matrix, `tests/smoke.sh --shard K/3` on each, so a change that reaches every section waits about
a third of the 15-25 minutes one runner took) and gathered in the required check `smoke`, a small Linux job that
`needs` the shards and passes only when every shard did, or when `changes` answered that there was nothing for them
to run (`if: always()`: without it a failed or cancelled shard would skip it, and a skipped required check counts as
passing; the ruleset names only `smoke`, the shards' checks carry their number). Both are skipped on pull requests,
which counts as passing: in the merge queue the shards split the sections the queued change can reach from the merge
group's base, `tests/smoke.sh --changed`, failing closed to the whole suite, and when `changes` runs the same selection
(`tools/smoke_select.py`) and it reaches no section, the shards are skipped, no macOS runner starts and `smoke`
passes; nightly on main (`schedule`, every job) and by hand the first shard runs every unit test on macOS and the
three the whole suite, and since the weekly release's gate reads main's head checks, a failed nightly holds the
release), the menu bar app (`app (macOS)`, `.github/actions/app-build`: `swift test`
with warnings as errors, the coverage floor, SwiftLint, `swift format lint --strict`, and an ad hoc build whose
bundle must verify; a cheap Linux job, `changes`, compares the pull request or merge group with its base, and `app
(macOS)` `needs` it and is skipped (no macOS runner starts) when nothing under `app/`,
`tools/contract_samples.py`, `tools/swift_coverage.py`, the workflow, `.github/actions/setup-uv/` or `app-build/`, `uv.lock` or
`pyproject.toml` changed, and the required check `app`, a small Linux job, passes on that answer, so it can be
required on every pull request, as `changes` is, so that a failed `changes` cannot skip `app` past the ruleset), the
iPhone app (`phone (macOS)`, `.github/actions/phone-build`, on `macos-26`, gathered in the required check `phone` the
same way, which `changes` decides from its own list: `phone/`, `tools/phone_identity.py`, `tools/swift_hook.sh`, `app/publisher.json`,
`app/.swift-format`, `app/.swiftlint.yml`, `app/Tests/.swiftlint.yml`, `lib/run_locked.py`, the workflow and its action:
a check of Xcode 26 or newer, xcodegen installed from its release zip at a version and SHA-256 the workflow pins,
which Dependabot does not bump (change both together), `swift test` with warnings as errors in `phone/`, SwiftLint,
`swift format lint` and `phone/build.sh ci`, the unsigned builds of the app (compiled together with its UI tests) and the
relay; running the UI tests and TestFlight uploads stay local), a second try for those macOS jobs when GitHub gave
one up without a runner ("The job was not acquired by Runner of type hosted even after multiple attempts", after
15-45 minutes: `retry-plan` reads the run's own job listing with `tools/ci_retry.py plan` and names the jobs with no
runner and no step, which run once more as `..., again` from the same actions; `smoke`, `app` and `phone` pass by
`tools/ci_retry.py verdict` when each passed on its first try or, never started, on its second; a job that ran and
failed is never tried again; a run by hand takes `lose`, the jobs to count as lost; it rescues a passing
shortage, not an hour without macOS runners), and
gitleaks over the pull request's or merge group's commits (`gitleaks`; a made-up value in a test carries a
`gitleaks:allow` comment). `.github/workflows/install.yml` runs the install for real on a clean macOS
runner (`tests/install_e2e.sh`, the VM's `run` suite, from an origin with a release in it,
`tests/sandbox/release_origin.sh`) and the Docker sandbox: on a pull request when its `install-select` job finds
that the change reaches a part of `run` (`tools/vm_select.py --suite run --changed`, and only those parts run; the
Docker sandbox also when a file its first day runs changed: `docker` rules in `tests/vm_selection.txt`, held to at
least the job's old `paths:` by `tests/unit/test_vm_selection.py`), and weekly whole (the job is not named `changes`, which is ci.yml's
required check; a pull request pushed again stops its earlier run, as CI and CodeQL do); those are not required
checks, because a required check that did not run blocks a merge. `.github/workflows/release-app.yml`, on a tag
`app-v<app/VERSION>`, signs, notarizes and publishes bosun.app (steps for the person: `docs/development.md`,
"Releasing bosun.app"); it checks the signed bundle with `lib/app_release.py requirement` and its final zip
with `lib/app_install.py verify-archive`, which is the install's own code, never a copy of it. `.github/workflows/docs.yml`
publishes the docs site to GitHub Pages from `main` (the repository's Pages source is GitHub Actions). The
logs are public, so neither check prints what it matched. `main` takes changes only through a pull
request with those checks green, CodeQL's results clean (`.github/workflows/codeql.yml`: the workflows, the
console's JavaScript and the Python on every pull request, the app's Swift weekly and on a pull request or a push to
`main` that changes `app/`, since a macOS scan took 11-17 minutes and macOS runners are scarce, and a pull request
or push that does not gets main's latest Swift result carried over, since the ruleset needs every configuration main has
("1 configuration not found" blocks the merge); no error alerts, no
high or critical security alerts) and every review thread resolved (the ruleset also asks for a
Copilot review on each push, which takes effect once Copilot code review is enabled for the
organization), and then through the merge queue: `gh pr merge --squash` adds the pull request to the
queue once its checks pass, and the queue builds it on top of the latest `main` and the pull requests
ahead of it, runs the required checks on that merge group's commit and squash-merges it when they
pass (the ruleset's `merge_queue` rule; so `strict_required_status_checks_policy` is off, the queue
being what "up to date with `main`" was for, and nobody updates a branch by hand; CodeQL does not run on merge groups, and GitHub's
docs say the ruleset's code scanning protection does not apply to them, so CodeQL gates the pull
request only; a merge group's checks may take 90 minutes, `check_response_timeout_minutes`, above the `app` job's
30 and the wait for a macOS runner). The release gate
(`tools/release.py gate`) therefore reads the required checks on main's head commit itself, the merge
group's, and falls back to the pull request's for commits merged before the queue. The rules are
in `.github/rulesets/main.json`. A new or renamed job goes in its list too, applied with `gh api -X PUT
repos/{owner}/{repo}/rulesets/<id> --input .github/rulesets/main.json` (`phone` is in the file's list, applied once
the pull request that brings it is merged, so that its absence never blocks a merge before). Dependabot
(`.github/dependabot.yml`) opens monthly grouped updates of the actions, `uv.lock` and the hook
revisions, and security updates as advisories come out. `.github/workflows/dependabot-auto-merge.yml`
enables auto-merge (squash) on a Dependabot pull request that is a patch or minor update of a GitHub
Action, the sandbox's Docker base image, a pre-commit hook revision or a uv development dependency; a
major update, a production dependency or anything not opened by Dependabot waits for a person. Auto-merge
adds the pull request to the merge queue once its required checks pass (the repository setting "Allow
auto-merge" must be on). A new ecosystem in `dependabot.yml` goes in that workflow's condition too.

Test runs side by side share a machine-wide cap (`tools/cpu_slots.py`, docs/development.md "CPU slots"): each
worker of `pytest -n auto` (the unit tests' conftest, `pytest_xdist_auto_num_workers`) and each shard of `tests/smoke.sh
--jobs N` (which runs itself again under `cpu_slots.py run`) takes a slot, a flock in `~/.cache/bosun-tests/`; cores
less two by default, `BOSUN_TEST_CPUS` (0: off); none in CI.

When a limit trips, split the function rather than raising the limit. Suppress a finding only
with an inline comment that says why (as for the jq and GraphQL strings). The formatters rewrite
files in place; that is fine for this repo's only long-running script (`checkin --loop`, whose
loop bash has already parsed), but for hand edits to `libexec/` keep to atomic replacement.

Add a unit test in `tests/unit/` for any change to `lib/*.py` or `bosun-resolve`; the commit hook
runs the ones the change reaches, and `uv run pytest -n auto` runs them all (about a minute). The
end-to-end checks are `tests/smoke.sh` (hermetic: temp HOME, own tmux socket, fake Claude); that task files use
only valid ledger transitions, and that the task table in `docs/orchestrator.md` matches them, are unit tests
(`tests/unit/test_delegate.py`, `tests/unit/test_task_table.py`). `--with-unit` runs every unit test first too, with a plain
`python3 -m unittest`. Then `bosun doctor`. While iterating, run only the area you changed: `tests/smoke.sh --list`
prints the sections' ids, `tests/smoke.sh --only <id>[,<id>...]` runs the shared setup and those (and what they
`needs`) in seconds (a few minutes for a section with prerequisites), and says in its summary that it was a
partial run. While iterating use `--only`, `--last-failed` (`--lf`: only the sections whose last recorded
result, in the git-ignored `tests/.smoke-cache/`, was a failure) and `-x` (stop at the first failing check);
then push. No whole run by hand before a pull request: the pre-push hook runs the sections the change reaches, and
a change that reaches every section leaves the whole suite to the merge queue, which runs it on three runners
(`BOSUN_SMOKE_FULL=1 git push` runs it here first). CI's smoke job runs the sections the change reaches
in the merge queue, and all of it nightly, in three shards. `--shard K/N` runs shard K of N of what the run would run
(the whole suite, or what `--only`, `--last-failed` or `--changed` chose), each section in exactly one shard, with what
it `needs` run again as for `--only`, and the summary names the shard. The shards are balanced by
`tests/smoke_weights.txt`, seconds per section (`tools/smoke_shard.py` has the split; a section it does not list
counts as the median). Every run but a `--jobs` one records how long each section took when it passed, in
`tests/.smoke-cache/durations`; after a whole serial run, `python3 tools/smoke_shard.py --script tests/smoke.sh --weights
tests/smoke_weights.txt --record tests/.smoke-cache/durations` writes the weights anew: do it when sections are added
or grow, so the shards stay even. `uninstall-files`, which checks what the run left behind, runs in every shard
(`EVERY_SHARD` there), so the shards together check what a whole run leaves. `--jobs N` runs the N shards side by
side on this machine (each `--shard K/N` in its own process and process group, with SIGINT at its default as in a
serial run; their results merged into the cache after, not their durations, which are times under each other's load;
with `-x` the first to fail stops the others, which are said, not counted; `--with-unit` runs the unit tests once,
first; on Ctrl-C the shards are stopped and waited for), with any way to choose sections but not with `--shard` or
`--list`; a whole run with it records its tree as a whole run does.
The pre-push hook (`tests/smoke.sh --pre-push --jobs 3`) does less, for the build-out phase only: it skips the suite
when that exact tree (uncommitted and untracked files included) passed a whole run in this checkout in the last
24 hours (`BOSUN_SMOKE_NO_CACHE=1` ignores that record, `BOSUN_SMOKE_FULL=1` forces the whole suite; what the record is and why it can only make a run longer:
`docs/development.md`), and otherwise runs the sections the change since `origin/main` can reach
(`tests/smoke.sh --changed <ref> --list` shows the choice for any ref without running it: which file selected which
section, or why it chose everything; `--changed <ref>` alone runs what it chose), failing closed to the whole suite: a changed file that matches the select-everything list, that
no section covers and no `ignore` rule lists, an `origin/main` that does not resolve. The hook leaves the whole
suite to the merge queue, whose smoke job makes the same choice and runs it there (so a push does not wait about 15
minutes for what the queue does anyway), and so it does a selection the hook would take more than
`BOSUN_SMOKE_DEFER_SECONDS` to run (180 by default; the longest of the hook's three shards by
`tests/smoke_weights.txt`; a build-out setting too); `BOSUN_SMOKE_FULL=1` runs the whole suite before the push. This goes back to the whole suite on every push once the project is past its release
(`--pre-push` without the selection); CI's merge queue makes the same selection, and its nightly run the whole
suite. The choice is `tools/smoke_select.py`; the two places that feed it are `covers` on each
`section` line and `tests/smoke_selection.txt` (`all <glob>`: the whole suite; `ignore <glob>`: no section reaches it).
`tests/smoke.sh` itself is read section by section (`tools/shell_library.py`, a pure reader of a shell file's
functions): a changed line, on either side of the diff, in a section selects it and the sections that need it; in a
helper, the sections that call it; in the shared setup (before the first section, or an `always_run` part) or a
helper it calls, the whole suite; a line the diff left alone that a change moved into another of those (a `section`
line taken out or put in, a helper's `}` moved) selects both, and a helper now defined in another section (or no
longer in the shared setup) selects its callers and both places. The shell libraries are on the `all` list, and what
`lib/common.sh` names counts as every section's. `tests/unit/test_smoke_selection.py` fails on a tracked file that is
none of covered, `all` or `ignore`, and on a section without `covers`, and says what to add;
`tests/unit/test_smoke_covers.py` fails on a section that runs a bosun command its `covers` do not name, as it
reads a run: `"$BOSUN" <cmd>`, `bosun-<cmd>` or `bosun <cmd>` where a command starts, `"$1" <cmd>` in a `bash -c`
whose arguments pass bosun as `$1` (`"${@:N}" <cmd>`: as `$N` or after), and the command after a helper that runs
`"$BOSUN" "$@"` or a path ending in `bin/bosun` with `"$@"`; in the section's lines
or in a helper it calls where a command starts or as check's (and the other runners') command (a message read as a
run goes in its `ALLOWED`, by the exact line, with why); and on the shared setup calling a helper a section defines. A test must not write into
the repository: the run then records no pass and names the file. In `tests/smoke.sh`, a new section begins with
`section <id> "<name>" [needs <id>,...] covers '<glob>,...'` (unique kebab-case id, and the files it runs or reads:
its command, the lib modules it exercises, a template or a fixture; what imports or runs those is followed by the
tool; `tests/unit/test_smoke_sections.py` and `test_smoke_selection.py` fail
otherwise): set up what it uses itself, or say `needs` the section whose state it relies on; a helper or a
constant that more than one section uses goes in the helpers by the fixture HOME, and an export every later
section sees goes after an `always_run` line; a section's own export ends with it (`unset`, or its saved value put
back), since a run of some sections skips the next one's (`test_smoke_sections.py` checks). Every section starts by checking that `osascript`, `aws`,
`launchctl` and the other tools that reach outside the run resolve to stand-ins in the run's folder, and the run
stops if not (`fakes_first`): a stand-in with a behaviour replaces the plain one in its section and puts it
back, and a section that points bosun at another HOME puts the plain ones there too (`stand_ins_in <home>`, then
`fakes_first <home>`). The temp HOME and the stand-ins exist before the first section, so nothing runs on the real
one. Use `fails_with "<expected error>" cmd` for refusals (a crash must not count as a pass) and
`wait_for <seconds> cmd` instead of fixed sleeps; external tools (aws, gh, launchctl, pmset,
osascript) are faked in the temp HOME's `~/.local/bin`, and the install test uses its own launchd
label and refuses to run unless the fakes come first on PATH. A check makes no timing assumption: it never asserts a
duration or races a fixed sleep, but waits on what the code says or writes (a log line, a file, a lock's state, an
exit; `hold_lock`/`release_lock` for a lock the test holds), a `wait_for` timeout being only a failsafe against a
hang; how long a poll, a deadline or an interval waits is the unit tests', with an injected clock
(`tests/unit/test_smoke_timing.py` holds the suite to the common shapes of it).

The Mac VM suites are in parts the same way, chosen by what a change touches (`docs/development.md`, "Running part of
a suite"). Each suite's main body is its `part <id> "<name>" [needs <id>,...] [last] [paid] covers '<glob>,...'`
lines, then `parts_end` (`tests/sandbox/e2e_parts.sh`: each runs `part_<id>`; E2E_PARTS, which `tests/sandbox/mac.sh`
resolves on the host with what the parts need, names the ones a run runs; empty, all). `tests/sandbox.sh mac <suite>
--only <part>` runs that part and what it needs, `--changed <ref>` the parts the change reaches, `--list` only says
which (and `tests/sandbox.sh mac --changed <ref>` for every suite), `-x` stops at the first failed part. The choice is
`tools/vm_select.py` (it shares the markers, globs, git's changed files and the `needs` closure with
`tools/smoke_select.py` through `tools/selection.py`), fed by the parts' `covers` and `tests/vm_selection.txt`
(`all <suites> <glob>`, `none <glob>`, `year <glob>`, `minutes`, and `docker <glob>` for CI's Docker sandbox job): unlike the smoke selection it matches `covers`
directly and follows no imports (the VM runs behind the smoke suite and the unit tests, which do), and it reads
`lib/common.sh` by function (`lib/common.sh#<fn-glob>` entries, through `tools/shell_library.py`'s `changed_functions`
with `prose_is_no_change`: a comment or blank line outside the functions, where a statement could begin, is no change;
code there, or prose in a string, a here-document or after a `\` line, fails closed). A file nothing names fails
closed to run, work and app whole, never to live: `live`'s paid parts run from their `covers` (and from the `all *`
rules: the VM and the parts' own machinery), and with `--changed` only with `--paid`. Work's afternoon update gets a
year of data when work runs whole or the change reaches the update's freeze (`year`), else 30 days, and its year-scale
checks (the freeze, restoring the backup) then say so. A part needs (`needs`) every part whose state it reads: what it
turns on, starts, leaves on disk or in a variable. `tests/unit/test_vm_selection.py` fails on a tracked file or a
`lib/common.sh` function no part and no rule names, a part without `covers`, a glob that matches nothing, a step
called outside every part (above the parts too, after an assignment, in a string's command, and in the files the
suites source), code between the part lines, a missing `part_<id>`, a `needs` that
is not above or names a `last` part, and a part without its `minutes`; a run whose E2E_PARTS names no part of the
suite fails.

**Never test an install on the machine you are running on: `install.sh`, `bosun init --recommended`,
`get.sh`, `bosun update` and `bosun uninstall` change launchd, `pmset`, the install and the config for
real.** Use the cheapest sandbox that can show what
you changed (the table and how to set them up: `docs/development.md`, "Which sandbox for what"):

- `tests/sandbox.sh [init|unit|smoke|all|shell]`: a throwaway Linux container with a read-only copy of the
  checkout. `init` walks a new user's first day with no network (`tests/sandbox/fresh_user.sh`, in the
  fictional world of `world.sh`), through a real terminal (`drive.py`). Docker on a Mac is Linux, so
  `tests/sandbox/macos/` holds stand-ins: it proves bosun's logic, never launchd or the Keychain.
- `tests/sandbox.sh mac [setup|run [--from-nothing]|live [claude|codex]|shell|clean]`: a real throwaway Mac in a Tart VM (`live`: the real agents, about a dollar a run; a run of `run`, `work`, `app` or `live` takes `--only <part>[,...]`, `--changed <ref> [--list]` and `-x`: below)
  (`tests/sandbox/mac.sh`), running `tests/install_e2e.sh`, the same script as the GitHub macOS runner.
  Use it for `get.sh`, `install.sh`, launchd, `pmset` and whatever macOS does its own way. A clone costs
  no time or disk, so make one rather than be careful with one. It has already shown what Docker could
  not: a new Mac has no Apple tools, and launchd has no `gui/<uid>` domain until the auto-login is done.
- `tests/sandbox.sh mac work [--base <ref>]`: in the same VM, a week of acme work in the ledger and the knowledge base (`tests/work_e2e.sh`, its days in `tests/sandbox/acme_week.sh`, what it shares with `install_e2e.sh` in `tests/sandbox/e2e_lib.sh`) on this checkout, installed by its `get.sh` with versions side by side, a mid-afternoon `bosun update` to the next version (`tests/sandbox/update_patch.sh`) on a year of data (`tests/sandbox/acme_year.py`), going back and forward again, then the clock moved, writers racing, writes cut short, the knowledge files changed outside their journal, a person forgotten.
- `tests/sandbox.sh mac app [--from build|release]`: in the same VM with its desktop session, bosun.app (built on this Mac with `app/build.sh --identity -`, never started here) driven through every state and choice of its menu by its test hooks, a restart of the Mac between the two parts, the app moved to the Trash and an uninstall (`tests/app_e2e.sh`, which shares the update's origin and the console and status helpers in `tests/sandbox/e2e_lib.sh`; the update's third release asks the app to quit, `tests/sandbox/update_quit_probe.sh`, to see what macOS says to a quit that an update the app started makes). `--from release` has `bosun init` install the notarized app.
- `tests/sandbox.sh mac try [--from release|checkout] [codex]`: `mac shell` with bosun already set up, signed in by the Anthropic key from the Keychain (as for `live`, through `apiKeyHelper`) and running, for a person to try (`live.sh ready`); the key is billed while it runs, so its agents use `BOSUN_SANDBOX_TRY_MODEL` (`sonnet`).
- `bosun wake-test` on real hardware: the only proof of a real wake, because a macOS guest cannot sleep and
  `tart suspend` does not make launchd catch up. Check a job's time in the VM by moving its clock.

Those scripts install for real, so they refuse to run outside their machines. A test never reaches a real
tool either: `tests/unit/test_init.py` fails on any command but git and ruby, after one reached a real
`gh auth login`.

`tests/llm/` holds tests with the real, headless Claude: what I say in my own words, and the
ledger state it must lead to (`cases.py`), each run in a scratch world (`world.py`: scratch HOME,
state and tmux server, an `bosun` wrapper that pins them and send dry-run, outward tools
denied, no MCP servers unless `--with-mcp`). They cost money, so no hook runs them: `uv run python tests/llm/free_text.py [--runs 2]
[--only <case ids>]` after changing wording Claude acts on. `tests/llm/learn_eval.py [--runs 2]`
scores learning's real analysis on a fictional world with planted problems (`learn_world.py`);
run it after changing `orchestrator/learn.md` or what the digest shows. Fictional data only, as
for the corpus.

`tests/fixtures/corpus/` holds two days of orchestrator commands with the guard's decision, and
replay scenarios run by `tests/unit/test_corpus.py`, all in the fictional acme invoice-exporter
domain. When a change alters a guard decision or a ledger step, update the fixture and say why in
the commit. A fixture modelled on real use is rewritten as fiction, not anonymized by swapping
words: a new story with the same command shapes, placeholders only (no names, Slack/GitHub ids or
emails), and nothing of the real product, its repos, code or processes.

## Publishing: keeping the repo generic

The repo is meant to be shareable, so nothing in it may identify an organization or a person.

- Site-specific content lives only in the user's config dir (`$BOSUN_CONFIG_DIR`, default
  `~/.config/bosun/`): `bosun.env`, `sessions.yml`, `setup.sh`, `policy.md`,
  `tasks/`, an orchestrator settings file with the site's MCP servers
  (`BOSUN_ORCHESTRATOR_SETTINGS`), and the forbidden-terms list. `examples/` holds generic
  examples only.
- Never commit real names (people, organizations, products, repos, channels, hosts), ids (Slack,
  GitHub, Jira, AWS accounts or profiles), emails or tokens, also not in tests, fixtures, docs or
  commit messages. Use placeholders (`acme`, `my-org`, `example.com`, `/Users/me`, zero-filled
  Slack ids) and clearly fictional names.
- One exception: the publisher's Team ID and the app's bundle id (the publisher's reverse-DNS id) in
  `app/publisher.json` are public identifying values the repo may hold, there and nowhere else (`bosun app
  install` checks the downloaded app against them, and they are public in every signed app). Anything else that
  needs one reads it from that file. The file's `releases` names this project's own repository, as get.sh and the
  README do. It does not loosen the forbidden-terms check for anything else.
- The `forbidden-terms` hook enforces this locally from `$BOSUN_CONFIG_DIR/forbidden-terms.txt`
  (one case-insensitive regex per line, `#` comments), so the list itself never enters the repo;
  without the file it passes. Add a term there whenever something site-specific nearly slipped in.
  To check the whole tree: `git ls-files | xargs uv run python tools/forbidden_terms.py`.

## Rolling a change out to running sessions

On an install `get.sh` made, `bosun update` does all of this itself (the re-reads, the restarts, and
the handed tasks it lists for `bosun delegate --update`; `docs/design/update.md`). The steps below are
for a checkout of your own, or a change made by hand:

- The orchestrator reads `policy.md` once per conversation, and starts a new one each morning. For
  a same-day change: `bosun send orchestrator "re-read <file>: <what changed>"`.
- Tasks already handed to repo sessions keep their old text; send them a short update
  (`bosun delegate --update <id>`, or `bosun send --id <id> <window>` if the ledger has no
  delegation recorded for the item).
- **Replace `libexec/` scripts atomically** (write a temp file, then `mv` over the original); never
  edit them in place while the session runs. Bash reads a script as it executes, so a long-running
  script edited in place resumes at its old byte offset in the new text. Once this made two windows
  start blank sessions under their real names. `launch` now `exec`s Claude, so no launcher
  stays behind, but the rule still holds for `checkin --loop` and any future long-running script.

## Gotchas

- `/bin/bash` on macOS is 3.2: no `mapfile`, `${x@Q}`, associative arrays or `wait -n`; empty arrays
  break `"${a[@]}"` under `set -u`; an assignment with escaped quotes inside `"$(...)"` (`"$(X="{\"a\":
  1}" f)"`) is misparsed, so assign first. The smoke suite's `bash -c` checks run whichever `bash`
  comes first on PATH: Homebrew's 5.x on many Macs, 3.2 in CI.
- CI's `lint` runs mypy on Linux, whose type stubs lack macOS-only names (`fcntl.F_FULLFSYNC`): reach
  one through a module constant (`journal.FULL_FSYNC`, `None` elsewhere), and check with `uv run mypy
  --platform linux`.
- Never type long commands into a pane with `send-keys`: the terminal's line limit (1024 bytes on
  macOS) drops the rest and the Enter. Run commands as the pane's own command (`new-window` /
  `respawn-pane -- argv`, see `build_launch_command`); tmux refuses commands over about 16 KB, so
  pass large text in a file. To prompt a running Claude, use `load-buffer` + `paste-buffer -p`.
- Target tmux windows by id (`@N`): `display-message -t <unknown name>` silently falls back to the
  current window.
- `load_config` does not export the config, on purpose: exported values were inherited by Claude
  sessions and the tmux server and then masked later edits to `bosun.env`. Pass a setting to a
  child process explicitly (as `bosun-ledger` does for `ledger.py`); only real environment
  overrides are exported.
- Model and effort, on Claude Code: launch passes `--model` and the effort as `--settings '{"effortLevel":...}'`
  (before the orchestrator's long `--append-system-prompt`, so `claude_state.launch_settings` can read
  them back from `ps`). Not `--effort` or `CLAUDE_CODE_EFFORT_LEVEL`: those beat `/effort`, so you
  could not change effort inside the session. Never paste `/model` or `/effort` into a session:
  both save the choice to `~/.claude/settings.json` for every future session. Per-task effort for a
  running session goes through a subagent (the Agent tool takes `model` and `effort`).
- Only paste into a Claude whose status `agent_takes_input` accepts. `waiting` means a permission
  prompt or question is open, and the Enter that `send` presses would answer it.
- tmux windows inherit the environment of whatever started the tmux server, hence the dedicated
  server (`BOSUN_TMUX_SOCKET`). Static `AWS_*` credentials leaked that way override SSO
  profiles.
- A pane's launch shell (`<shell> -lic '... launch <window> ; exec <shell> -l'`) is interactive but
  never shows a prompt, so helpers the user's startup files fork off (a prompt theme's git-status
  daemon) outlive it, adopted by launchd. `lib/orphans.py` finds them by exact command line and
  terminal; `launch`, `checkin --loop`, `relaunch_in_window` and `stop` stop them. Never kill
  processes by a pattern match: the tmux server's own command line contains the launch string.
- Codex's report at the end of a turn fires for its hidden helpers too, and lists earlier turns' prompts
  again, less those a compaction dropped; Enter on its trust screen says yes. Facts like these only come from running the real thing:
  `tests/sandbox.sh mac live codex`. The rest are in `docs/design/harnesses.md`.
- Claude Code internals this relies on (not public APIs) are all in `lib/claude_state.py`: session
  records in `~/.claude/sessions/<pid>.json`, transcript `custom-title` entries, error replies
  (`isApiErrorMessage`, `error`, `apiErrorStatus`), `claude auth status --json`, and
  `projects[<dir>].hasTrustDialogAccepted` in `~/.claude.json` (trust is per git repo since 2.1.232;
  no flag skips the prompt). After a Claude Code update, check with `bosun doctor` and
  `bosun refresh --dry-run`.
- A command bosun runs for an answer (`claude auth status`, `--version`, a listing) gets no terminal as its input:
  `stdin=subprocess.DEVNULL`, or `</dev/null` in sh. `get.sh` starts `bosun init` on `/dev/tty`, and Claude Code
  (on Bun) dies on that before it answers. `tests/unit/test_agent_input.py` checks the agent modules and
  `lib/init_detect.py`; `docs/design/harnesses.md` has the rest.
- When testing outward-facing features, never post to shared Slack channels; DM yourself.
