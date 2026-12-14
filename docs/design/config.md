# Changing the config on your yes

Until December 2026 the orchestrator's policy said "Never ... edit files", so a change you asked for in bosun's own
config (rewording a rule learning had added to your `policy.md`, adding a window to `sessions.yml`, setting a key in
`bosun.env`) had to be pasted by you. `bosun config` makes those changes itself, as a command whose checks are
code, so that the orchestrator can make them on your yes and every other file stays off limits. The guide is
[Changing bosun's config on your yes](../commands.md#changing-bosuns-config-on-your-yes).

## What it changes, and how

| Part | File | The change | Its writer |
|---|---|---|---|
| `policy` | `policy.md`, or `tasks/<name>.md` with `--file` | `replace`, `remove` a rule by its `<!-- <learn-id> (bosun learn) -->` marker (the text up to the next marker) or by `--old` text found exactly once; `add` one at the end | `config_change.policy_*` |
| `sessions` | `sessions.yml` | `add`, `set` (`dir`, `harness`, `model`, `effort`; `key=` takes one out), `remove` a window's entry | `sessions_file.add`, `change`, `remove`: every other line kept, and the file read back must be what it was with that one change |
| `env` | `bosun.env` | `set` a known key | `init_plan.set_settings`: every other line kept, the value double-quoted and escaped, so the shell only reads it |

Each change prints its unified diff; `--dry-run` stops there, so that the orchestrator can show it to you first.
Otherwise the file is backed up beside itself (`<name>.pre-config-<stamp>`, a row in `lib/file_tables.py`), the new
text is checked as bosun will read it (`bash -n` for `bosun.env`, `sessions_file.document` for `sessions.yml`),
written whole through `init.write_file` (a temp file, then a rename), and the change recorded in the state folder's
`config-history.jsonl` (when, the file, the diff, the backup, whose yes, the session). `libexec/bosun-config` holds
`bosun init`'s lock around it, as `settings set`, `adopt` and `window set` do, and refuses while `bosun update`
runs.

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

From a terminal no quote is needed: you ran it.

## What it never does

- **A file outside the config folder.** The file is named by the part (`policy.md`, `tasks/<name>.md`,
  `sessions.yml`, `bosun.env`), never by a path, and refused when it resolves outside the folder (a link out of it,
  or a `BOSUN_SESSIONS_FILE` elsewhere). `setup.sh`, the knowledge base and `forbidden-terms.txt` are not parts.
- **Widen what the agents may do, from an agent's session.** `config_change.TERMINAL_ONLY` lists the keys only you
  set: approvals and standing classes, flags and the orchestrator's settings file, connectors and plugins, the
  programs bosun runs and the files it reads (`*_BIN`, `SETUP_FILE`, `SESSIONS_FILE`), its folders, the repository
  mask and trust, the dry runs, the update's channel and the app's releases, where alerts go, the phone's answers.
  In `sessions.yml`, `connectors` and `plugins` are never written by it at all.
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
