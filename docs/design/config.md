# Changing the config on your yes

Until December 2026 the orchestrator's policy said "Never ... edit files", so a change you asked for in bosun's own
config (rewording a rule learning had added to your `policy.md`, adding a window to `sessions.yml`, setting a key in
`bosun.env`) had to be pasted by you. `bosun config` makes those changes itself, as a command whose checks are
code, so that the orchestrator can make them on your yes and every other file stays off limits. The guide is
[Changing bosun's config on your yes](../commands.md#changing-bosuns-config-on-your-yes).

## What it changes, and how

| Part | File | The change | Its writer |
|---|---|---|---|
| `policy` | `policy.md`, or `tasks/<name>.md` with `--file` | `replace`, `remove` a rule by its `<!-- <learn-id> (bosun learn) -->` marker (the paragraph under it, up to the first blank line, as `learn.append_rule` writes it; new text for it is one paragraph) or by `--old` text found exactly once; `add` one at the end; a task file only when it is there, since a new one would add or replace a task type | `config_change.policy_*` |
| `sessions` | `sessions.yml` | `add`, `set` (`dir`, `harness`, `model`, `effort`; `key=` takes one out), `remove` a window's entry | `sessions_file.add`, `change`, `remove`: every other line kept, and the file read back must be what it was with that one change |
| `env` | `bosun.env` | `set` a known key, never a secret | `init_plan.set_settings`: every other line kept, the value double-quoted and escaped, so the shell only reads it |

Each change prints its unified diff, masked as the console masks config (`console_library.mask_config`), and for
`bosun.env` only the changed lines, so that no other setting reaches a transcript or the history; `--dry-run` stops there, so that the orchestrator can show it to you first.
Otherwise the file is backed up beside itself (`<name>.pre-config-<stamp>`, a row in `lib/file_tables.py`), the new
text is checked as bosun will read it (`bash -n` for `bosun.env`, `sessions_file.document` for `sessions.yml`),
written whole through `init.write_file` (a temp file, then a rename), and the change recorded in the state folder's
`config-history.jsonl` (when, the file, the diff, the backup, whose yes, the session). `libexec/bosun-config` holds
the windows lock (`hold_the_windows`, as `window set` does, so nothing changes while `start` or `refresh` set up the
windows) and `bosun init`'s lock around it, as `settings set`, `adopt` and `window set` do, and refuses while `bosun
update` runs.

The code is `lib/config_change.py` (pure: the changes, their refusals, the diff) and `lib/config_edit.py` (the
files, the quote, the backup, the write, the history).

## Your yes

From an agent's session (`agent_state.calling_session`) a change takes `--quote '<your words>'`. The quote must be
your words (`approvals.quote_verified`, the check `ledger approve` uses: whole words, at least 8 characters of them
unless your message is shorter) in your **last** genuine prompt of that session (`approvals.mine_before`, within
`LATE_RECORD`): never words bosun pasted, an injected prompt, or a message from the phone. Anchoring it to the last
prompt means a yes is spent on the turn that answers it, as `grant_anchor` does for a pre-approval: an old yes in
the transcript cannot be quoted again for another change. An agent whose prompts bosun cannot read is refused, as
`ledger approve` refuses it (`ledger.approving_session`). Whether your words say yes to this change is the
orchestrator's judgment, by `policy.md`, measured by the real-Claude cases A19 and A20 (`tests/llm/cases.py`), not
string matching.

From a terminal no quote is needed: you ran it. "A terminal" means no agent's session among the command's
ancestors (`calling_session` finds none), which is best effort, as it is for `ledger approve`: a command an agent
started detached from its own process tree would pass as yours, skipping the quote and the keys only you set. The
guard and the orchestrator's settings, not this check, are what keep the orchestrator from doing that.

The yes is anchored to the last prompt, not to a proposal you approve later (`ledger propose`, then `ledger
approve`): a config change is asked for and answered in the same conversation, and the dry run's diff is what you
say yes to, so a record of its own would add a step and no check.

## What it never does

- **A file outside the config folder.** The file is named by the part (`policy.md`, `tasks/<name>.md`,
  `sessions.yml`, `bosun.env`), never by a path, and refused when it resolves outside the folder (a link out of it,
  or a `BOSUN_SESSIONS_FILE` elsewhere). `setup.sh`, the knowledge base and `forbidden-terms.txt` are not parts.
- **A secret.** A key named like one (`..._TOKEN`, `_KEY`, `_PASSWORD`, `SECRET`, `PRIVATE`, `CREDENTIALS`) is
  refused from anywhere.
- **Widen what the agents may do, from an agent's session.** An agent's session sets only the keys
  `config_change.AGENT_SETTABLE` lists (models and efforts, check-ins, events, the watchers', learning's and the
  ontology's settings, limits and timeouts); a key added later is yours until it is listed, and a unit test holds every
  key of `examples/generic/bosun.env` to that list, `TERMINAL_ONLY` or `settings set`'s. `TERMINAL_ONLY` names the
  ones that are yours on purpose: approvals and standing classes, flags and the orchestrator's settings file, connectors and plugins, the
  programs bosun runs and the files it reads (`*_BIN`, `SETUP_FILE`, `SESSIONS_FILE`), its folders, the repository
  mask and trust, the dry runs, the update's channel and the app's releases, where alerts go, the phone's answers, budgets, the wake and the agent each window runs.
  In `sessions.yml`, `connectors`, `plugins`, `relaxed`, `permissions` and `allow` are never written by it at all;
  `fast_forward` is, as it only says whether a restart may move that window's checkout.
- **The schedule and the wake.** The keys `bosun settings set` offers go through it, since a change of them also
  reloads the jobs and moves the Mac's wake.
- **A key bosun does not know** (not in `examples/generic/bosun.env`), or a value of another kind than its default's
  (a number for a number).
- **An adopted window's entry.** An entry `bosun adopt --add` wrote has a copy in `adopted.json`; `bosun window set`
  keeps it in step and `bosun adopt --forget` takes it out, so `bosun config sessions set|remove` refers you there.

## In the orchestrator

`bosun config` is on the orchestrator's allow list (`orchestrator/settings.json`) and among the commands its launch
always allows (`APPROVAL_RECORD_COMMANDS` in `lib/common.sh`, with a line in auto mode's environment), since it
changes nothing without your words. The guard treats it as a command carrying text (`TEXT_COMMANDS`): a `$(...)` or
backticks anywhere in the call is refused. `Edit`, `Write` and `NotebookEdit` stay denied. The policy's "bosun's own
config" section says when to use it: on a change you asked for, with a dry run and the diff first unless your
message gave the exact change, then the write with your quote.
