# Development

How to work on bosun itself: the checks every commit runs, the tests and how long each takes, the docs site, the
sandboxes that try an install without touching your Mac, releasing the menu bar app, and building and uploading the
phone app. `CLAUDE.md` has the limits and conventions in full.

## Set up once

`uv sync && uv run pre-commit install` once after cloning. `uv run pre-commit run --all-files` checks everything by
hand.

Each commit then runs, stopping at the first hook that fails (the tests come last, so a lint or format failure never
waits for them; CI's `lint` job runs every hook to the end, so it reports every finding at once):

- **Hygiene:** whitespace and line endings, JSON, TOML, YAML and XML syntax (the plist templates), shebangs and
  executable bits, `uv.lock` in sync, and no commit directly on `main`.
- **Python:** ruff, mypy --strict, and complexity limits (complexipy, lizard).
- **Shell:** shellcheck, shfmt, a shell complexity checker in `tools/`, and every script parsed by macOS's own
  `/bin/bash` 3.2 (`tools/bash32_hook.sh`, skipped where `/bin/bash` is not 3.2).
- **Swift**, only for a commit that touches `app/` or `phone/`, and only on a Mac with Swift: `swift format lint`,
  SwiftLint and `swift test` with warnings as errors ([Building the app](#building-the-app)).
- **Everything else written by hand:** hadolint for the Dockerfile, actionlint and zizmor for the workflows, the
  Dependabot config's schema, the console's and the docs site's JavaScript (with node, if it is installed),
  spelling, the links between the docs, and a build of the docs site.
- **Secrets and names:** a secrets scan (detect-secrets), and a forbidden-terms check (below).
- **Tests:** the unit tests the change can reach. Pushes also run the smoke sections the change can reach
  ([Running the tests](#running-the-tests)).

One check comes earlier for a Claude Code window started in this checkout: the repository's `.claude/settings.json`
runs `tools/edit_lint_hook.py` after every Edit, Write or MultiEdit, which formats a Python file just edited (`ruff
format`) and checks it for lines over the 110-character limit (`ruff check --select E501`, under the `pyproject.toml`
of the file's own checkout or worktree), and tells the window the lines at once, so a long comment, docstring or test
string is wrapped as it is written rather than at the commit. It runs after a Bash command too: one that names a
`.py` file (a script that edits files) gets the same check, without formatting, on the Python files changed but not
committed in its git tree. A file outside such a project, or a ruff that cannot run, passes in silence. A window
reads the hook when it starts, from the checkout it starts in: one started before that checkout had the hook, or in
a checkout behind `main`, does not run it until it is restarted there.

The forbidden-terms check (`tools/forbidden_terms.py`) refuses staged files and commit messages that contain a term
from `~/.config/bosun/forbidden-terms.txt` (one case-insensitive regex per line, `#` comments): a list you keep
outside the repo of names that must never be committed, such as your organization, products, repos, colleagues,
internal hosts and ids. Without the file it passes. For it to run in CI too, store your list as the
`FORBIDDEN_TERMS` Actions secret with `gh secret set FORBIDDEN_TERMS < ~/.config/bosun/forbidden-terms.txt`; the
logs never print what it matched.

## CI and the merge queue

On GitHub, every pull request to `main` runs the same checks (`.github/workflows/ci.yml`), a gitleaks scan of the
new commits and CodeQL (`.github/workflows/codeql.yml`). `main` only takes a pull request whose required checks
pass, whose CodeQL results are clean and whose review threads are all resolved, and only through GitHub's merge
queue. The rules are in `.github/rulesets/main.json`: a new or renamed required job goes in its list too, and the
file goes to GitHub with `gh api -X PUT repos/<owner>/<repo>/rulesets/<id> --input .github/rulesets/main.json`
(`gh ruleset list` shows the id).

**For now (since 2026-12-16), CI runs no macOS suite on pull requests or in the merge queue.** macOS runners were
short, and merge groups waited hours for them. So the three smoke shards run only nightly and by hand, and `smoke`
is not a required check; `Install`'s `clean-mac` does not run on pull requests (weekly and by hand it does). The
required checks a pull request waits on are the Linux ones: `lint`, `test (3.13)`, `test (3.14)`, `gitleaks` and
`changes`, and `app` and `phone`, which still start a macOS runner when a change reaches the app or the phone app:
anything under `app/` or `phone/`, but also `.github/workflows/ci.yml` and, for `app`, `uv.lock` and `pyproject.toml`
(their lists are in `changes`). Run the macOS suites by hand when a change needs them, on its branch:

- `gh workflow run CI --ref <branch>`: every job, the whole smoke suite in three shards and every unit test on macOS.
- `gh workflow run Install --ref <branch>`: the install suite on a clean macOS runner, and the Docker sandbox.
- Or on this Mac: `tests/smoke.sh --jobs 3` (the pre-push hook still runs the sections a push can reach), and
  `tests/sandbox.sh mac run` in the VM.

To bring them back: `merge_group` in the `if:` of `smoke-shard` and `smoke` in `.github/workflows/ci.yml`, the event
test off `clean-mac` in `.github/workflows/install.yml`, and `smoke` back in the ruleset's required checks.

**Merging past the queue.** A repository admin may bypass the ruleset for pull requests (its `bypass_actors`: the
admin role, `bypass_mode` `pull_request`), so that when the queue is stuck (no macOS runner, say), `gh pr merge
<number> --squash --admin` merges a pull request at once, without the queue and its checks. `pull_request` and not
`always`: GitHub's docs say such an actor "can then choose to bypass any branch protections and merge that pull
request", while a push straight to `main` is still refused. They do not name the merge queue rule: if `--admin` is
still told "Changes must be made through the merge queue", the mode is `always`. `gh api
repos/<owner>/<repo>/rulesets/<id> --jq .current_user_can_bypass` says whether you may (`never` when not). A merge
past the queue has no merge group's checks on `main`'s head, so the weekly release waits for the nightly run on it.

<details class="note" markdown>
<summary>How the merge queue, the smoke shards, the app and phone jobs, a second try, CodeQL and Dependabot work</summary>

- **The merge queue.** Once a pull request's checks pass, `gh pr merge --squash` (or the Merge button) adds it to the
  queue, which builds it on top of the latest `main` and the pull requests ahead of it, runs the same checks again on
  that commit (CI listens for `merge_group` as well as `pull_request`) and merges it when they pass, so nobody
  updates a branch by hand.
- **The smoke suite** runs on macOS in the merge queue, for the sections the change can reach, and in full nightly,
  split over three runners. (For now only nightly and by hand: see above.)
- **Unit tests** run on Linux (Python 3.13 and 3.14; on macOS too in the nightly run), with a floor under their
  coverage, measured through `sys.monitoring` (`COVERAGE_CORE=sysmon`) because 3.13's default, `sys.settrace`, made
  every test about a quarter slower.
- **The menu bar app** has its own job, `app (macOS)`, and its required check, `app`. When a pull request or merge
  group changes nothing under `app/` (or the two tools that feed it, `tools/contract_samples.py` and
  `tools/swift_coverage.py`, the workflow, `setup-uv`, its action `app-build`, `uv.lock` or `pyproject.toml`), the job
  is skipped: a cheap Linux job, `changes`, looks first, so no macOS runner starts, and `app` passes on that answer.
  Otherwise it runs the Swift tests with warnings as errors, the coverage floor, SwiftLint, `swift format lint
  --strict` and an ad hoc signed build.
- **The phone app** has its job too, `phone (macOS)`, and its required check, `phone`, skipped the same way when
  nothing under `phone/` or what it is built from changed (the identity tool, `app/publisher.json`, the Swift format
  and lint configs it shares with `app/`, `tools/swift_hook.sh`, `lib/run_locked.py`, the workflow, its action
  `phone-build`). Otherwise it runs on a macOS runner with Xcode 26: the shared code's tests with warnings as errors,
  SwiftLint, `swift format lint` and the unsigned builds (`phone/build.sh ci`: the app compiled with its UI tests, and
  the relay).
- **A second try for a job that never got a runner.** GitHub's macOS runners are sometimes too few, and a job then
  waits 15 to 45 minutes and is given up ("The job was not acquired by Runner of type hosted even after multiple
  attempts"): it ran nothing, but its check failed, the queue dropped the pull request and a nightly run held the
  release. So once the macOS jobs' first tries are over, `retry-plan` reads the run's own job listing
  (`tools/ci_retry.py plan`) and names the ones that never started, no runner and no step; those run once more (`smoke
  (K of 3), again`, `app (macOS), again`, `phone (macOS), again`, the same steps from `.github/actions/`), and the
  checks `smoke`, `app` and `phone` pass when each job passed on its first try or, never having started, on
  its second (`tools/ci_retry.py verdict`). A job that ran and failed is never tried again, and a listing that cannot
  be read tries nothing again. A run by hand (Actions, CI, Run workflow) takes `lose`, the jobs whose first try fails
  at once and counts as lost (`smoke-2,app`, say), to see the second try work. The second try waits for the slowest
  first try, and it rescues a passing shortage: when GitHub has no macOS runner for an hour, it is lost too and the
  check fails as before.
- **CodeQL** scans the workflows, the console's JavaScript and the Python on every pull request. The app's Swift
  takes a macOS runner for many minutes, so it is scanned weekly, and on a pull request or a push to `main` that
  changes `app/`; any other pull request, or push to `main`, gets `main`'s latest Swift result carried over, since the
  ruleset wants every configuration `main` has.
- **Install** (`.github/workflows/install.yml`) stops a pull request's earlier run when it is pushed again, as CI and
  CodeQL do, so that its clean macOS runner is not held for a push nobody waits on.
- **Dependabot's** patch and minor updates of the GitHub Actions, the sandbox's Docker base image, the pre-commit
  hooks and the uv development dependencies get auto-merge turned on by `.github/workflows/dependabot-auto-merge.yml`,
  which only adds them to the queue once their checks pass; majors and production dependencies wait for a person.

</details>

bosun's own releases, which `bosun update` follows ([update channels](updating.md#update-channels)), are cut by
`.github/workflows/release.yml`: every Monday at 06:00 UTC, and by hand from the Actions tab. It tags `main`'s head
`v<YYYY.MM.DD>` (a second that day gets `.2`) and makes a GitHub release whose notes are the titles of the pull
requests merged since the last one. It does nothing when `main` has no commit since the newest release tag, or when
`main`'s head did not pass every required check (`tools/release.py gate`), so a failed nightly run holds the
release. While `smoke` is not a required check (above), a nightly whose smoke suite failed does not. The menu bar app is released apart from bosun: see [Releasing bosun.app](#releasing-bosunapp).

Issues and pull requests are welcome: see [CONTRIBUTING.md](../CONTRIBUTING.md) and the
[code of conduct](../CODE_OF_CONDUCT.md). Report security problems privately, as
[SECURITY.md](../SECURITY.md) describes.

## Running the tests

| What | Command | When it runs by itself | Time on a 12-core Mac |
|---|---|---|---|
| The unit tests a change can reach | `uv run pytest -n auto --impacted` | every commit (the `unit-tests` hook, skipped when these exact inputs already passed it) | seconds to a minute |
| Every unit test | `uv run pytest -n auto` | CI, on Linux (with coverage), and on macOS in the nightly run | about a minute |
| The end-to-end smoke suite | `tests/smoke.sh` | before every push, but only the sections the change can reach, three shards side by side (`--pre-push --jobs 3`, the build-out setting: skipped if this exact tree already passed a whole run here in the last 24 hours, and a whole-suite choice, or sections that take more than three minutes, left to the merge queue); CI's merge queue runs the same selection, and the whole suite nightly, in three shards | about 18 minutes in full |
| The sections a change reaches | `tests/smoke.sh --changed <git ref>` | by the pre-push hook, against `origin/main`; in CI's merge queue, against the group's base, in three shards | what those sections take |
| Which sections a change would run, and why, without running them | `tests/smoke.sh --changed <git ref> --list` | never | under a second |
| One shard of a run split over N machines | `tests/smoke.sh --shard K/N`, with any of the above but `--pre-push` | CI's `smoke`, as `--shard 1/3`, `2/3` and `3/3` on three runners | about a Nth of the run |
| A run split into N shards side by side on this machine | `tests/smoke.sh --jobs N`, with any of the above but `--shard` and `--list` (a shard per free [CPU slot](#cpu-slots), at most N) | the pre-push hook, as `--jobs 3` | the whole suite as `--jobs 3`: about 5½ minutes |
| Every unit test with a plain `python3`, then the smoke suite | `tests/smoke.sh --with-unit` | never | 8 more minutes |
| One area of the smoke suite | `tests/smoke.sh --only <id>[,<id>...]` (ids: `tests/smoke.sh --list`) | never | seconds to a few minutes |
| Only the sections that failed last time | `tests/smoke.sh --last-failed` (`--lf`) | never | what those sections take |
| Stop at the first failing check | `tests/smoke.sh -x` (`--exitfirst`), with any of the above | never | up to that check |

The smoke suite is in sections, each begun by a `section <id> "<name>"` line. `--list` prints them. `--only`
runs the shared setup and the sections you name, plus any they `needs` (the list shows those), in the order of
the file, and its summary says it was a partial run: it is for iterating on the area you changed. Nobody runs the
whole suite by hand before a pull request: the pre-push hook runs the sections the change reaches (below), a change
that reaches every section leaves the whole suite to CI's merge queue, which runs it on three runners at once, and
CI's nightly run the whole suite. `--with-unit` and
`--only` combine.

To cut the waiting while you iterate: `-x` stops at the first failing check, after its `FAIL` line, and the
summary says in which section and which check; the run's temporary folders and tmux servers are cleaned up as
always, and the exit status is 1. `--last-failed` reruns only the sections whose last result was a failure,
and what they `needs`, through the same machinery as `--only` (it says which it reran). Every run records each
section it ran as pass or fail in `tests/.smoke-cache/sections`, a git-ignored file in your checkout, and a
partial run changes only the sections it ran, so a section you did not run keeps its earlier result, as in
pytest's cache. With none recorded as failed, `--last-failed` says so in one line and runs nothing (exit 0).
It combines with `-x` and `--with-unit`, not with `--only`. The record is best effort: a run never fails over
it. The loop is `--only` or `--last-failed`, with `-x`, then the push, whose hook runs the sections the change
reaches.

The pre-push hook runs `tests/smoke.sh --pre-push --jobs 3`, which skips the suite, with a line saying so, when the
tree of the commit you push (pre-commit's `PRE_COMMIT_TO_REF`) already passed a whole run in this checkout less
than 24 hours ago. Otherwise it runs only the sections the change can reach, which is the build-out setting: a push
need not wait for the whole 18 minutes, and the whole suite on every push comes back once the project is past its
release. CI's `smoke` job makes the same choice in the merge queue, from the merge group's base (`tests/smoke.sh
--changed`; when that selects no section, a docs-only change say, the shards are skipped, no macOS runner starts,
and `smoke` passes; for now not in the merge queue, see [CI and the merge queue](#ci-and-the-merge-queue)), is
skipped on pull requests (a skipped required check counts as passing), and runs the whole suite nightly on main, both split over three runners ([Split over machines](#split-over-machines)). The choice is
described in [Which sections a push runs](#which-sections-a-push-runs) below. A whole run (none of `--only`,
`--last-failed` or `-x`) that ends with no failure records, in `tests/.smoke-cache/passes`, the tree it tested: the
files on disk before the first section runs, uncommitted changes included (what `git add -A` stages, taken in a
copy of the index, so yours is not touched). It records nothing unless the tree is the same at the end of the run:
a test that writes a file into the repository, or changes a tracked one, is a bug in the test, and the run names
the file instead of quietly defeating the skip. Git-ignored paths (caches, `__pycache__`, `tests/.smoke-cache/`)
never count. An untracked file that is not ignored counts at the start, on purpose: it may have influenced the run,
the commit you push lacks it, so its tree differs and the whole suite runs. In doubt the suite runs: another tree,
a record older than a day, a partial or failed run, an unreadable record, git failing; the record can make a run
longer, never a failing tree pass. `BOSUN_SMOKE_NO_CACHE=1 git push` makes the hook ignore the record and run the
sections the change reaches (this is the knob, not pre-commit's `SKIP`, which this repository does not use). With
several refs in one push pre-commit hands the hook only the first one that is not a deletion, and a branch deletion
runs nothing. CI never uses the record: its merge queue runs `tests/smoke.sh --changed <the group's base> --shard
K/3`, and its nightly run `tests/smoke.sh --shard K/3`, on three runners.

### CPU slots

Several windows running tests at once each started a worker per core: three windows with `pytest -n auto` and smoke
shards took the load to about 200 on 12 cores, and the Mac stopped answering. So each worker of `pytest -n auto`
and each shard of `tests/smoke.sh --jobs N` takes a slot first, from one pool for every checkout and worktree on
the Mac (`tools/cpu_slots.py`). There are as many slots as cores less two; `BOSUN_TEST_CPUS=<n>` sets another
number, and `BOSUN_TEST_CPUS=0` switches the cap off. A run takes as many free slots as it wants, at most, and at
least one; with none free it says `cpu slots: waiting for one of the 10 slots ...` once and waits, and after 15
minutes goes on with one worker, saying so. `-n auto` gets its number through the unit tests' conftest, so a
`pytest -n auto` you type takes slots too (`-n 4` takes none: you chose it); a smoke run with `--jobs N` runs as
many shards as it got (`cpu slots: 1 of the 3 shards asked for`), one being a serial run. The slots are flocks on
files in `~/.cache/bosun-tests/cpu-slots/`: the kernel drops a run's when it ends, killed or not, so none is ever
left taken, and nothing a run leaves running (a tmux server) keeps one. CI takes none: each run has its runner to
itself. Under the commit hook, which shows a hook's output only once it ends, a commit waiting for a slot sits
silent. `PYTEST_XDIST_AUTO_NUM_WORKERS` still says how many workers `-n auto` wants; the slots may give fewer. A
test run that does not take slots itself (serial, or `-n 4`) marks what its tests start as inside a holder, so a
test's own suite run takes none.

### Split over machines

`tests/smoke.sh --shard K/N` runs shard K of N: of the sections the run would run (the whole suite, or what
`--only`, `--last-failed` or `--changed` chose), each goes to exactly one shard, and the shard runs its own the way
`--only` does: with the sections they `needs` (run again, in that shard, as prerequisites), the shared setup and the
`always_run` parts. Its summary says which shard of how many it was (`412 passed, 0 failed (shard 2 of 3, a partial
run, not the whole suite: ...)`); a shard that no section falls in says so and exits 0. `--shard` combines with
`-x`, `--with-unit` and the three ways to choose sections, not with `--pre-push`; anything but `K/N` with
`1 <= K <= N` is a usage error (exit 2). CI's `smoke` runs `--shard 1/3`, `2/3` and `3/3` on three macOS runners at
once (the `smoke-shard` matrix) and a small job named `smoke`, the required check (for now not required: see
[CI and the merge queue](#ci-and-the-merge-queue)), passes only when all three did
(a shard that never got a runner on its second try), or, in the merge queue, when the Linux job `changes` found that
the change reaches no section and skipped them.

The shards are balanced by how long their sections take, not by how many: a few sections take most of the time
(`update` about two minutes, `send-new-start` and `three-agents` well over one, then `connectors` and
`orchestrator-refresh`, then `expired-login`, `update-back`, `refresh` and `quit`). `tests/smoke_weights.txt` holds one
`<section id> <seconds>` line per section, and a section it does not list counts as the median. `tools/smoke_shard.py`
makes the split: the longest section first, a section's length counting what it needs, each into the shard it adds
least to among those it leaves within an even share (the selection's time over N, or the longest section's if that is
more), and where it fits in none, into the one that leaves the longest shard shortest. What a section needs costs
nothing in a shard that already runs it, so `uninstall` and `init` go where `install` does, and `update-back` and
`update-branch` where `update-upstream` runs: on the suite's own weights the three shards come out even and run nothing twice. Each shard works out
the same split from the same files. If the split cannot be made (the tool fails, the weights file does not parse) the
shard runs every selected section, so a broken split makes a run longer, never shorter. `uninstall-files`, which
checks that uninstall knows every file the run left behind, runs in every shard that runs anything: each shard leaves
only its own files, and together they check what a whole run leaves.

`tests/smoke.sh --jobs N` runs the same split on this machine: N shards side by side, each `--shard K/N` in a process
of its own (its own folders, tmux servers and cache files, and its own process group, so it can be stopped whole, with
SIGINT at its default as in a serial run), each shard's output printed as it ends, then one summary over all, exit 1
if any shard failed. It combines with `--only`, `--last-failed`, `--changed`, `--pre-push`, `-x` (the first shard to
fail stops the others, which the summary names as stopped, not as failures) and `--with-unit` (the unit tests once,
before the shards; with `-x` a failure there starts none), not with `--shard` or `--list`. Ctrl-C stops the shards and
waits for each to clean up. The shards' results are merged into `tests/.smoke-cache/sections` afterwards by one writer
(a section a shard failed counts as failed, though another shard ran it as a prerequisite and it passed there); their
durations are not, being times under each other's load, so the weights below come from a serial run. A whole run with
`--jobs` records its tree as a whole run does. The pre-push hook runs what it runs as `--jobs 3`.

Every serial run records how long each section took when it passed, in `tests/.smoke-cache/durations`. To measure
the weights again, when sections are added or grow, run the whole suite (without `--jobs`), then
`python3 tools/smoke_shard.py --script tests/smoke.sh --weights tests/smoke_weights.txt --record tests/.smoke-cache/durations`,
which writes the file anew (a section the record lacks keeps its weight; only the ratios matter, so a run on any
machine will do).

### Which sections a push runs

`tests/smoke.sh --changed <git ref>` works out the files that changed since the merge-base of that ref and
`HEAD`: committed since, staged, unstaged and untracked (not ignored) ones, since what is tested is the tree on
disk. `--pre-push` does this against `origin/main` (`BOSUN_SMOKE_BASE` names another ref), after the tree check
above. The answer is one of three, printed with the files that led to it (`--changed <git ref> --list` prints only
that, and runs nothing; `--changed` alone runs what it chose, which for a change to `lib/common.sh` is the whole
suite, about 18 minutes):

- **the whole suite**, when any changed file is on the select-everything list, is used by `lib/common.sh` (which
  every command sources: the modules it names under `lib/`, and what imports those), or is covered by no section
  and no `ignore` rule (a file nothing says is safe), when `origin/main` or the merge-base cannot be found, or when
  the selection itself fails for any reason. The pre-push hook leaves that to the merge queue, whose smoke job
  makes the same choice from the merge group's base and runs it, saying so in one line (a push would otherwise
  wait about 18 minutes for what the queue runs anyway), and so it does a selection it would take more than
  `BOSUN_SMOKE_DEFER_SECONDS` to run (180 by default: the longest of the hook's three shards, each section with
  what it needs, by `tests/smoke_weights.txt`; a build-out setting, as the selection is);
  `BOSUN_SMOKE_FULL=1` runs the whole suite before the push, `tests/smoke.sh --changed origin/main --jobs 3` the
  selection;
- **nothing**, when every changed file is ignored (the docs, which their own hooks check; the settings of the
  checks themselves; the unit and sandbox suites), saying so in one line;
- **the sections that cover a changed file**, plus the ones they `needs`, plus the shared setup and the
  `always_run` parts, as `--only` runs them.

A section says what it runs or reads in a clause on its line: `section app "bosun app ..." covers
'libexec/bosun-app,lib/app_*.py,templates/launchd-app.plist'`. A glob is matched against the path from the
repository root, whole: `*` stays in a folder, `**` goes through any number of them. What depends on a covered
file is followed by `tools/smoke_select.py`: a module that imports a changed module, and the commands and
scripts that run a changed file (one step; a script that names `lib/ledger.py`, or runs `bosun ledger`). So a
section lists the files it runs directly, and a change to a library module reaches the section through the
command that runs it. `tests/smoke_selection.txt` holds the two lists that need no section: `all <glob>` (the
whole suite: `lib/common.sh` and the other shell libraries, `bin/bosun`, the suite's machinery beside `tests/smoke.sh`
and its stand-ins, what every window's launch loads) and `ignore <glob>` (the docs, the other suites, the shard
weights). `tests/unit/test_smoke_selection.py` fails on a file that is none of those, naming it and saying what to
add; the same for a section without `covers`. `tests/unit/test_smoke_covers.py` fails on a section that runs a bosun
command its `covers` do not name, since a change to that command would otherwise not run it. What it reads as a
run, and nothing more: `"$BOSUN" <cmd>`, `bosun-<cmd>` or `bosun <cmd>` where a command starts; `"$1" <cmd>` (any
digit) inside a `bash -c '...'` whose arguments after its `_` pass bosun at that place, or `"${@:2}" <cmd>` (any
number) when they pass it at that place or after; and the command after a helper that runs `"$BOSUN" "$@"`, or a
path ending in `bin/bosun` with `"$@"` (`dkg kg import`, `bb ledger list`). It reads those in the section's own lines and in every helper
it calls where a command starts or as the command `check`, `fails_with`, `fails_with_status`, `refused_quietly`,
`wait_for` or `exits_0_saying_nothing` runs; a call in another shape is not followed. A message the patterns read
as a run goes in that test's `ALLOWED`, by the command and its exact line, with why. It also fails when the shared
setup calls a helper a section defines, which does not exist in a run that skips that section.

`tests/smoke.sh` itself is read section by section (`tools/shell_library.py`, a pure reader of a shell file's
functions), on both sides of the diff: a changed line in a section selects that section and the sections that need
it (they read what it leaves); in a helper (a function the suite defines), the sections that call it; in the shared
setup (before the first section, or an `always_run` part), or in a helper the shared setup calls, the whole suite. A
line of the shared setup that holds no code on either side (a comment, a blank line) runs nothing. A change can
also move lines it left alone: a `section` line taken out joins its checks to whatever came before it (the section
above, or an `always_run` part's shared setup), one put in splits a section, a helper's `}` moved takes code into
or out of the helper. Each such line selects what it was in and what it is in now, so a section split in two runs
both halves, and a line that was or now is shared setup runs the whole suite. A `section` line put in just before a
helper moves only where the helper is defined, so that a run without the new section lacks it: that selects the
sections that call the helper and the places it was and is defined in (the shared setup's: the whole suite).

`BOSUN_SMOKE_FULL=1 git push` forces the whole suite (even for a tree that passed it: the pass record is not
consulted then either; `BOSUN_SMOKE_NO_CACHE=1` only ignores the record, and still runs just the sections the
change reaches). A partial run never records the tree as passed: only a whole one does.

A section either sets up what it uses itself or says `needs <id>`, and `tests/unit/test_smoke_sections.py` fails on
a section without a marker, a taken id or a `needs` that names nothing above it. That holds for a bosun session
too: a section that starts one (after `no_session`, which records it as that section's) has it ended when a section
that needs none of it begins, in a whole run as in a partial one, so a section that uses windows an earlier one
left says `needs` that one. Every section begins by checking that the tools that reach outside the run
(`osascript`, `aws`, `launchctl`, `pmset`, `scutil`, `sudo`, `visudo`, `open`, `caffeinate`, `codesign`, `ditto`,
`spctl`) are
stand-ins in the run's own folder, and the run stops if one would be the real one. The run's HOME and those
stand-ins exist before the first section, and a section that points bosun at another HOME gets them there too.

A check makes no timing assumption, since CI's runners are slower than a laptop and slower still under load: it never
asserts how long something took and never races a fixed sleep. It waits on what the code says or writes (a log
line, a file, a lock's state, an exit), a lock the test holds is let go by the test (`hold_lock`, `release_lock`),
and a `wait_for` timeout or a long timeout knob is only a failsafe against a hang. How long a poll, a deadline or
an interval waits is the unit tests', with an injected clock. `tests/unit/test_smoke_timing.py` holds the suite to
the common shapes of a timing assumption, line by line: elapsed time measured (shell or Python), a holder that lets
go after a fixed time, a fixed sleep timing what follows it, a sleep of a variable's time, a short sleep typed into a
pane. A race in another shape is not seen; its few justified exceptions are listed there, each with why.

The unit tests never touch your real bosun either: their conftest points `BOSUN_CONFIG_DIR`, `BOSUN_STATE_DIR`,
`BOSUN_LOG_DIR` and the tmux socket at scratch folders of each test process (`tests/unit/real_dirs_guard.py`), whatever
the shell or a bosun window passed on, and a test fails that opens a file under your real state or config folder, or
runs a bosun program that would use them. Before it, a test that ran `bosun sessions` found your real tmux session
and logged an error for each run into your real logs, which turned the menu bar red.

Suites of several checkouts (git worktrees, parallel agents) can run on one Mac at the same time. A run keeps its
HOME, state, config, tmux sockets (`bosun-smoke-<pid>`), stand-ins and the install under test in its own temp folder;
`tests/unit/test_smoke_state.py` checks one thing about that: no script the suite runs (`tests/smoke.sh`, the update
patch, the stand-ins) names a `/tmp/<name>` path of its own. A shared port, socket, label or file under the real home is
not checked, only avoided by construction. What the runs cannot help sharing is the drive: macOS's `F_FULLFSYNC`,
which the journal asks for on every write, waits for the whole drive's cache, and with three writers beside it the
update section took five times as long to reach the step its migration wait is for (those waits are 120 s).
So the suite sets `BOSUN_PLAIN_FSYNC=1`, and `lib/journal.py` then flushes with a plain `fsync`, as the unit tests do.
It is for tests only: with it set, a write to either store can be lost to a power cut, so never set it in real use;
`bosun doctor` warns while it is set, and the Mac VM's runs and every real run keep the full flush.

`-n auto` runs the tests in parallel, one worker per core (pytest-xdist). `--impacted`
(pytest-impacted) runs only the tests that what git has uncommitted (staged or not, and new files)
can reach, so `uv run pre-commit run --all-files` selects the same tests as the commit. The plugin
follows the Python imports from `lib/` (an import root, like pytest's `pythonpath`) and between the
test files and the helpers of `tests/unit`; what it cannot see (a test that runs
`bin/bosun`, reads a docs page, or a file `bosun` reads as it runs) is a rule in `pyproject.toml`'s
`impacted_map` and `impacted_invalidate_all`. A rule may select more tests than it needs, never fewer:
when unsure, it runs every test (`conftest.py` and the fixtures do). What bosun reads as it runs
(`orchestrator/`, `templates/`, `console/`, `examples/`, `agents/`) counts as a change to its programs,
`bin/bosun`, like `lib/*.sh`, plus the tests that read those files in their own process: about 15% of the
suite for each folder, where it used to be all of it. A
rule's `**` matches any depth, as the plugin reads it. Two checks keep the rules honest: `tests/unit/test_impacted_rules.py`
runs in every selection and fails on a file no rule covers or a module whose importers would not be
selected, and `tests/unit/impacted_guard.py` fails any test that reads or runs a file whose change
would not select it, naming the line to add. `uv run impacted-tests --verbose` prints what the
current changes select, without running it.

The commit hook runs the selection through `tools/unit_hook.py`, which keeps a record of the runs that passed in
`tests/.unit-cache/passes` (git-ignored, per checkout). A run whose key matches a pass of the last day is skipped,
in one line. The key is a hash of everything the run could depend on that differs between two runs in one
checkout: the files on disk (tracked, and untracked ones that are not ignored, as `git add -A` would stage them,
taken in a copy of the index), the index's own tree (`git write-tree`: under the hook pre-commit has set the
unstaged changes aside, so that is what the commit holds), HEAD, the Python that runs pytest, `uv.lock`,
`pyproject.toml` (the selection's rules), the arguments, and the `PATH`, `PYTHON*`, `PYTEST*` and `BOSUN_*`
variables. A pass is recorded only when the checkout is the same after the run as before it. Anything odd (git
fails, the record is unreadable, a pass from the future) runs the tests; `BOSUN_UNIT_NO_CACHE=1` ignores the
record. So a commit retried with only another message, or one after `uv run pre-commit run --all-files` with
everything staged, does not run the same tests again.

## The docs site

The guides, design notes and plans in `docs/`, with `ROADMAP.md`, `CONTRIBUTING.md`, `SECURITY.md` and
`CODE_OF_CONDUCT.md`, are also a website: [promptromp.github.io/bosun](https://promptromp.github.io/bosun/),
built with [MkDocs](https://www.mkdocs.org/) and [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/)
from `mkdocs.yml`. `.github/workflows/docs.yml` publishes it each time `main` changes them.

```bash
uv run mkdocs serve            # preview at http://127.0.0.1:8000, rebuilt as you edit
uv run mkdocs build --strict   # what the docs-site hook and CI run
```

Write the Markdown for GitHub, with relative links between files; `tools/mkdocs_hooks.py` makes the root
files pages and points each link at its page on the site, or at the file on GitHub when the site does not
have it. The strict build fails on a page missing from `nav` in `mkdocs.yml`, a broken link or anchor, and
a list that starts on the line after a paragraph: GitHub shows a list there, the site one paragraph, so
put a blank line before it.

The site has its own look on top of Material:

- **The theme** is `theme/` (Material's `custom_dir`): `main.html` loads the fonts, `home.html` lays out
  the home page. The type and colours are `docs/assets/site.css`. Teal is bosun at work and amber is
  what waits for you, wherever they appear; keep it so.
- **The home page** is `docs/index.md`, not `README.md`, which stays GitHub's front page (a link to it
  from the docs goes to GitHub). Its masthead is two generated pictures, by day and by night;
  `docs/assets/home/masthead.txt` says how they were made. Its sections are HTML blocks with Markdown inside (`md_in_html`), and
  a heading's `data-toc-label` is its name in the "On this page" rail.
- **Its live examples** are drawn by `docs/assets/home/examples.js` (plain JavaScript, no build step,
  styled by `docs/assets/home/home.css`) from JSON the page carries. `tools/docs_examples.py` makes that
  JSON when the site is built, from bosun's own tables and its fictional acme data: the ledger's
  `KINDS`, the console's fixture ledger and knowledge base, and the console's map walk. So a change to
  those shows on the site, and `tests/unit/test_docs_examples.py` checks the data and that
  `docs/ledger.md`'s state diagrams match `KINDS`. `mkdocs serve` does not reload `tools/`: restart it
  after changing them.
- **Its two pictures** are illustrations, not live examples: the chart under "How it works"
  (`docs/assets/home/chart.js`, no library) and the whiteboard further down (`whiteboard.js`, drawn with
  rough.js, vendored unchanged in `docs/assets/home/vendor/` with its MIT licence), both styled by
  `pictures.css`. Their names are written in the scripts, and `tests/unit/test_docs_examples.py` holds
  the chart's to the fixture knowledge base and its log to the ledger example's story.

## Which sandbox for what

**Never test an install on your own Mac.** `install.sh`, `bosun init --recommended`, `get.sh`,
`bosun update` and `bosun uninstall` change launchd, `pmset`, the install and your config for real. Use
the cheapest of these that can show what you changed:

| What you changed | Run | What it can prove | Time |
|---|---|---|---|
| Logic, config, the wizard | `tests/sandbox.sh` | bosun's logic, on a machine with nothing installed, through a real terminal | 1 minute |
| Anything else in bosun | `tests/sandbox.sh all` | also the unit tests and the whole smoke suite, serial | 20 minutes or so |
| `get.sh`, `install.sh`, launchd, `pmset`, anything macOS does its own way | `tests/sandbox.sh mac run` | the real thing on real macOS, except sleep | about 7 minutes whole |
| What a new Mac lacks: Homebrew, Apple's tools | `tests/sandbox.sh mac run --from-nothing` | the same from a Mac with nothing on it | a few minutes more |
| What the menu bar app (`bosun.app`) does: every state of its menu, every dialog and choice of its Quit and update, Open at Login across a restart, one copy at a time, what macOS says to a quit by Apple Event | `tests/sandbox.sh mac app` | the real app, built here and driven by its test hooks on a clone's desktop session, with launchd, a reboot and the Trash; `--from release` the published, notarized one | about 12 minutes whole |
| What an update does to an install in use, its windows, its ledger and knowledge base, and what real use does to them: their journals, ids, writes, privacy | `tests/sandbox.sh mac work` | a week of work on this checkout and a mid-afternoon update on a year of data, on real macOS: launchd, a moving clock, racing writers, writes cut short, files changed outside the journal, going back by hand and with `bosun update --back` | about 20 minutes whole |
| How an agent behaves: launching it, its screens and files, a task handed to it, an update's prompts, which MCP servers a window reaches, what bosun's headless calls load | `tests/sandbox.sh mac live claude`, `... live codex` | the real agents from nothing, through setup, sessions, an update and connectors | about 12 minutes and a dollar on Codex; about 25 minutes and a few dollars on Claude Code, most of it the ontology and the prompts |
| How Antigravity (`agy`) behaves under bosun: its hooks and plugin, its screen, its dialogs, its login | `tests/sandbox.sh mac live agy` | the real `agy` in a VM with a window, where you sign in; then windows started by launchd, Esc, a reviewer's dialog, the plugin's approvals, a slow hook, connectors, uninstall | about 25 minutes, you at the start, and a personal account's free quota |
| How bosun feels to use, by hand, with the real agents and no setup of yours | `tests/sandbox.sh mac try` | bosun installed, signed in by your key and running in a VM with a window, for you to try until you leave its shell | about 10 minutes to set up, then the key's requests while it runs |
| The wake itself | `bosun wake-test`, on real hardware | a real sleep and a real wake | 5 minutes |

The Mac suites (`run`, `work`, `app`, `live`) are in parts, and a run can take only the parts a change reaches:
see [Running part of a suite](#running-part-of-a-suite).

Two of these also run in CI, in `.github/workflows/install.yml`, which is not a required check:

- **`mac run`** runs on a clean GitHub macOS runner instead of a VM: on a pull request, the parts of `run` the change
  reaches, chosen as `tests/sandbox.sh mac run --changed` chooses them, from an origin with a release in it as the
  VM's is (so the update to the next release and `--branch` run there too); weekly, all of it. So `mac run` here is
  for `--from-nothing` and for what the runner's own tools could hide (it has tmux already).
- **The Docker first day** (`tests/sandbox.sh`) runs on a pull request when `run` does, or when a file it runs
  changed (the `docker` rules of `tests/vm_selection.txt`), and weekly.

The unit tests and the smoke suite that `tests/sandbox.sh all` adds run in CI natively ([CI and the merge
queue](#ci-and-the-merge-queue)). The sandboxes' scripts install for real, so they refuse to run anywhere else.

### Docker: `tests/sandbox.sh`

A throwaway Linux container with a read-only copy of your checkout, and no network for the first-day
scenario. It needs Docker.

```bash
tests/sandbox.sh          # a new user's first day: the wizard, a morning, re-runs, uninstall and back
tests/sandbox.sh unit     # only the unit tests; `smoke` only the smoke suite
tests/sandbox.sh all      # the first day, the unit tests and the smoke suite
tests/sandbox.sh shell    # that new user's machine, to try things by hand; it goes away on exit
```

Docker on a Mac is Linux, so `launchctl`, `pmset`, `caffeinate` and the like are stand-ins
(`tests/sandbox/macos/`). It proves bosun's logic, never launchd, a real wake or the Keychain.

The first-day scenario has a publisher of its own: it commits a placeholder `app/publisher.json` into its copy,
so what it sees of the menu bar app never depends on the real file's Team ID. The wizard's question is asked
and answered No (there is no network, and the stand-ins cannot run an app), and `init --recommended`, which
says yes, ends in a refused download that is one line and not a failed init: what a Mac sees before the app's
first release exists.

### A real Mac: `tests/sandbox.sh mac`

macOS in a [Tart](https://tart.run) VM on your Mac (Apple silicon). A run clones a base image, boots it,
runs `tests/install_e2e.sh` in it and deletes the clone: the real installer, real launchd jobs that really
fire (the morning job, and the one `bosun morning --now --background` kickstarts, whose tmux server must have a
responsible process that is not the caller's: `launchctl procinfo`, which needs root there, so the test tries
`sudo -n`), the console's job (`BOSUN_CONSOLE_ALWAYS=1`: started by `bosun start`'s marker, no process after a
`bosun quit`), `bosun quit` with what the watchdog and the morning job do after it, `bosun update` from one release
to the next (the install is on the default `releases` channel, its origin `~/origin.git` a repository with a release
tag, and the next release is tagged there by the test), `bosun update --branch` to a branch the test pushes there
and back to `main` (then the releases again), the real `pmset`, `plutil` and bash 3.2. A Tart VM has
Gatekeeper's assessments off, which the test turns on for its `spctl` check.

```bash
brew install openai/tools/tart
tests/sandbox.sh mac setup                # once: pulls the image (6 minutes) and prepares the bases (4); again
                                          # to bring older images up to date (agent, updates off) (2)
tests/sandbox.sh mac run                  # on a developer's Mac: Homebrew is already there
tests/sandbox.sh mac run --from-nothing   # on a new Mac: no Homebrew, no Apple tools
tests/sandbox.sh mac work                 # a week of work, through two updates: see below
tests/sandbox.sh mac app                  # bosun.app driven through every state and choice, and a restart
tests/sandbox.sh mac live codex           # the real agents: see below
tests/sandbox.sh mac live agy             # Antigravity: you sign in in the VM's window, see below
tests/sandbox.sh mac shell                # a window, to try the wizard as a new user would; a restart in it keeps it,
                                          # and leaving its shell (exit) deletes it
tests/sandbox.sh mac try                  # the same with bosun set up, signed in by your key and running: see below
tests/sandbox.sh mac clean                # delete the clones and base images (`tart prune` removes the pulled one)
tests/sandbox.sh mac --changed main --list  # which parts of each suite your change reaches: see below
```

If Homebrew refuses the tap, it wants to be told you trust it. These two are enough, not the whole tap:
`brew trust --formula openai/tools/tart openai/tools/softnet`.

- **Copy and paste work in a clone's window.** Tart shares the clipboard, but a macOS guest needs the
  [Tart Guest Agent](https://github.com/cirruslabs/tart-guest-agent) running in it. Cirrus Labs' `-base` images
  ship it with Homebrew, `gh`, Node and more, which would make `bosun-mac-new` no new Mac, so the sandbox keeps the
  vanilla image and `mac setup` adds only the agent, only to `bosun-mac-dev`: the release pinned in `mac.sh` (its
  version and SHA-256), in `/usr/local/bin`, with Cirrus Labs' LaunchAgent. On an image made before, `mac setup`
  adds it. The clipboard is shared only with a clone that has a window (`live agy`, `shell`, `try`): a run without
  one gets `--no-clipboard`, so what you copy never reaches a clone where a suite or a real agent runs alone. A
  `--from-nothing` run has neither, as a new Mac has not. A boot with a window waits for the clipboard to be up
  (the agent's clipboard part can fail at boot and then retries ever more slowly): it restarts the agent once the
  desktop is up and says "the clipboard is shared" once that part has stayed up, or warns that copy and paste may not work.
- **macOS does not update itself in it.** `mac setup` turns automatic updates off in both images (as System
  Settings does). Left on, a clone that ran a while downloaded the macOS update the image offers, about 4 GB, and
  filled its own disk (50 GB, about 10 GB free) in the middle of an `app` run: "No space left on device" in the VM,
  never on this Mac.
- **It costs disk once.** The image is about 29 GB to download and takes about 33 GB; a clone takes no
  time and no space until it writes, so keep 10 GB or so free for a run. `du` double-counts clones:
  trust `df`.
- **It is a stranger's Mac, not yours.** The login is `admin`, password `admin`, with passwordless `sudo`
  (for running a command: `sudo -v` still asks, as sudoers' `verifypw` wants every rule of yours `NOPASSWD`, so a
  test types the password where bosun runs `sudo -v`, as the `wake-helper` part does) and ssh on. Never put a real token in one by hand, and never push an image you logged in to. `live` is the
  one exception, and how it handles its keys is below.
- **It cannot sleep.** `pmset sleepnow` fails in a macOS guest (`error 0xe00002e2`), and `tart suspend` is
  no stand-in: launchd did not catch up on a job that fell due while the VM was frozen. To check a job's
  *time*, move the clock past it instead (`sudo systemsetup -setusingnetworktime off`, then `sudo date`):
  launchd fires on time. Only `bosun wake-test` on real hardware proves the wake.
- **It only runs here.** GitHub's macOS runners cannot nest a macOS VM, so CI uses the runner itself.
- **Wait for the login.** ssh answers before the auto-login finishes, and until then launchd has no
  `gui/<uid>` domain and `launchctl bootstrap` fails with error 125. `mac.sh` waits for it; do the same
  if you script a VM by hand.

### The wizard in a real terminal

`run`'s `wizard` part walks `bosun init` as a person on a new Mac meets it: it takes the install off
(`bosun uninstall --yes --purge`), then runs `cat get.sh | sh` in a real terminal (in the VM, a Terminal.app window on
the clone's desktop; on CI's runner, which has no one to take pictures, a pty with Terminal.app's UTF-8 locale), so
that `get.sh` starts `bosun init` on `/dev/tty`, and answers each question, Enter for the
recommendation or a real choice: a typed schedule, a model, an advisor, no menu bar app, a typed name for the
phone. Then it checks what the answers set up: `bosun.env` and `sessions.yml` as answered, the folder trusted, the
jobs, the wake and the windows. It leaves bosun installed with the window `acme-api`, as `install` does, for the parts
after it.

```bash
tests/sandbox.sh mac run --only wizard     # install, then the walk: about 2 minutes after the clone boots
```

The walk is `WIZARD_WALK` in `tests/install_e2e.sh`. A step whose text starts with `?` is a question's title, whole
(`tests/sandbox/drive.py`): the wizard's next screen must be that question, at the step the walk counts for it, and the
last question must be the wizard's last step. So a question added, taken away, moved or reworded fails the part at
once, with the screen and one line that says which question is new to the walk or which one it expected:

```text
the walk is off: the wizard asked 'Should a stronger model advise Claude's windows?' (step 5 of 9), where the walk
expected 'How should repo sessions handle permissions?': 'Should a stronger model advise Claude's windows?' is a
question the walk does not know
```

Change the walk with the wizard, in the same pull request. It names only the questions this Mac is asked: no MCP
server, no agent but Claude Code and no AWS SSO profile here, so not the connectors, the agent or the AWS questions,
and the part checks first that this is still so (`adopt`, which adds a Codex, runs after it).

The look: `drive.py --screens <dir>` keeps every screen as the terminal got it, colours and all: `NN.ansi` (`cat`
one in a terminal) and all of them in `screens.html`. The part writes them to `~/e2e-screens/wizard` (`E2E_SCREENS`), and
CI's install job uploads that folder as the `wizard-screens` artifact, also when the part failed.

In the VM there are pictures of Terminal.app too, real pixels of the clone's screen at each of those screens, numbered
as they are (`NN.png` is `NN.ansi`). `tests/sandbox/mac.sh` boots the clone with tart's VNC server
(`--vnc-experimental`: Virtualization.framework's, which reads the VM's display, so nothing in the guest needs the
Screen Recording or Accessibility permission) when the run includes `wizard`. The part opens the walk as a `.command`
file in Terminal.app; before it passes on each new screen, `drive.py --pictures` asks for a picture through
`~/e2e-pictures` and waits for the answer, and on the host `tools/vnc_pictures.py follow` takes it. After the suite,
`mac.sh` brings `~/e2e-screens` back beside the pictures, says where in its last line, and keeps them after the clone
is gone:

```text
~/Library/Logs/bosun-sandbox/run-<YYYYmmdd-HHMMSS>/     # BOSUN_SANDBOX_KEEP moves the folder
  pictures/00.png ... NN.png                            # 00: the installer, then one per question, the last: the end, or where a walk went wrong
  pictures/errors.txt                                   # only if a picture could not be taken, and why
  e2e-screens/wizard/screens.html, NN.ansi
```

```bash
open ~/Library/Logs/bosun-sandbox/run-*/pictures/02.png    # or Quick Look the folder in Finder
```

A picture not taken fails the part's own check (`... in Terminal.app, a picture of each screen`), never the walk,
which goes on after 20 seconds without it. Without the VNC server (CI's runner, or a run of `install_e2e.sh` by hand)
the part says in one line that there are no pictures and walks in a pty.

### Running part of a suite

Each Mac suite is in parts:

- `run` (`tests/install_e2e.sh`): install, the console's job, launchd, the job that runs `--now`, the tmux server's
  job, the login job, quit, releases, branch, a re-run, the app's tools, the relay, the wizard, adopt, the wake
  helper, uninstall;
- `work` (`tests/work_e2e.sh`): install, tokens, launchd, the week, the afternoon update, the ways back, a forget,
  writers, the clock, power cuts, outside edits, launchd again, the console's knowledge view, uninstall, a year on;
- `app` (`tests/app_e2e.sh`): install, status, keep-awake, update, quit, Open at Login and Automation, settings, the
  restart;
- `live` (`tests/sandbox/live.sh`): install, windows, Claude Code's prompts, the phone's answers, the hand-over, the
  ontology, the plugin pick-up, the update, connectors, plugins of repo windows, headless calls, Codex's adoption
  facts, off again. `live agy` (`tests/sandbox/live_agy.sh`) always runs whole.

Each part is a `part` line at the end of its script, which runs the function `part_<id>`:

```bash
part releases "the releases: bosun update --check, --skip, ..." needs console-job covers 'libexec/bosun-update,lib/update.py,...'
```

`needs` names the parts whose state it starts from, `last` one that runs after the others (an uninstall, a restart),
`paid` one that calls a real agent's API, and `covers` the files its behaviour on a real Mac rests on: its command,
its templates, its lib modules. A `lib/common.sh#<function glob>` entry names functions of `lib/common.sh`, which
changes in a quarter of all commits: it is read function by function, so a change to `render_job` runs the parts that
render jobs, not every suite.

```bash
tests/sandbox.sh mac work --only ways-back          # that part and what it needs: install, week, afternoon-update
tests/sandbox.sh mac run --changed main             # the parts of run your change since main reaches
tests/sandbox.sh mac app --changed main --list      # only say which, and what they would take; no clone
tests/sandbox.sh mac --changed main                 # every suite's choice; it runs nothing
tests/sandbox.sh mac live claude --changed main --paid   # live's chosen parts, which cost money
tests/sandbox.sh mac work --only power-cuts -x      # -x: no part starts after a failed check
```

`--changed <ref>` compares with where your branch left `<ref>` (committed, staged, unstaged and untracked files) and
picks, for each changed file (or function of `lib/common.sh`), the suites a rule of `tests/vm_selection.txt` runs whole
(`all`), the parts whose `covers` name it and what they need, or nothing for a file no part needs (`none`: the docs,
the unit tests, what only the smoke suite can show). It matches `covers` directly and follows no imports: the VM runs
behind the smoke suite and the unit tests, which do. A file nothing names fails closed: `run`, `work` and `app` run
whole, and the report says which rule to add. `live` is paid, so it is never chosen beyond the parts its `covers` name
(and the `all *` rules: the VM itself and the parts' machinery), and `--changed` runs them only with `--paid`; a whole
`live` run or `--only` is asked for by name. A part says in `needs` every part whose state it reads (what that one
turns on, starts or leaves on disk): `run`'s `quit` and `releases` need `console-job`, which turns the console's job on. A run prints its
choice first, with an estimate from the `minutes` lines of `tests/vm_selection.txt`, and its summary says it was a
partial run. Nothing to run for a suite: it says so, and boots nothing. `tools/vm_select.py` makes the choice, and
`tests/unit/test_vm_selection.py` fails on a file or a function of `lib/common.sh` that no part and no rule names, a part
without `covers`, a glob that matches nothing, a step called outside every part, code between the part lines, or a part
with no `part_<id>`. A comment or a blank line added to `lib/common.sh` between its statements is no change (a function
added with its comment), but one in a string, a here-document or after a line that runs on with `\` is a change. A run
whose E2E_PARTS names no part of the suite fails.

Two parts changed shape with this. `work`'s afternoon update runs on a year of data (365 days) only when the change
reaches the update's freeze (the `year` rules: `lib/update.py`, `lib/update_gate.py`, `lib/update_backups.py`, the
journals and the stores' change files, `tests/sandbox/acme_year.py`); otherwise on 30 days, about five minutes less, and
its year-scale checks (the freeze, restoring the backup) say they measured 30. A whole run takes the year, and so does
one a change runs whole (an `all` rule, a file nothing names); `--only` takes 30; `BOSUN_SANDBOX_YEAR_DAYS=<days>` sets
it. `live`'s plugin pick-up (whether a running Claude picks up a changed command file) is a fact about Claude
Code: a whole run looks only on a Claude Code other than the one `PICKUP_SEEN_ON` in `live.sh` names, and a run that
names the part looks whatever the version.

To add a check to a suite, put it in the part it belongs to (or a new one: a `part` line, its `part_<id>`, and a
`minutes` line in `tests/vm_selection.txt`), and name in that part's `covers` the files it rests on.

A suite that keeps a run's screens or pictures on this Mac puts them in a folder of its own,
`<suite>-<YYYYMMDD>-<HHMMSS>` under `BOSUN_SANDBOX_KEEP` (`~/Library/Logs/bosun-sandbox`), about 18 MB a run with
pictures. Before each suite run, `tests/sandbox/mac.sh` deletes all but the newest five of them, newest by the time in
their names across the suites (`tools/sandbox_keep.py`; `BOSUN_SANDBOX_KEEP_RUNS=<n>` keeps another number, and
`--list` deletes nothing). Only folders whose whole name has that shape are touched, so `BOSUN_SANDBOX_KEEP` may name
a folder that holds other things; to keep a run's pictures for longer, copy them out.
The repository's Claude Code settings (`.claude/settings.json`) let a window started in this checkout read that
default folder (a read rule only), so a window looking at a run's pictures does not stop at a permission question;
with `BOSUN_SANDBOX_KEEP` set elsewhere, add a read rule for that folder to your own `.claude/settings.local.json`.

### The menu bar app: `tests/sandbox.sh mac app [--from build|release]`

`tests/app_e2e.sh` in a clone with its desktop session (the status item needs one; a clone started with
`--no-graphics` still has it: the auto-login, the window server, the Dock and Finder). The app is started with
`--test-hooks <dir>`, so it writes its menu to `menu.json` after each render, takes clicks and answers to its
dialogs from `actions/<n>.json`, and logs each command it runs and each address it would open to `log.jsonl`; the
checks read those, `bosun status --json`, `ps` and `launchctl`. It runs: the menu green with the windows, yellow
with a problem and back, Open Console, Open Orchestrator and Attach to Session, Keep Awake Longer and Let the Mac
Sleep Now (the keep-awake moved, the Mac's assertion held and let go), an update to a newer release tagged in the
clone's origin (offer, plan, the update waiting for a busy agent, done), Quit with the defaults, the app opened
again starting bosun, Quit with a busy agent (Let Them Finish with a 0-minute wait, then Stop It Now), Quit keeping
the icon and Start, a second copy exiting, Open at Login, the Settings window (start at login and the start time,
outside the hours, a reload of the jobs after a stop), a restart of the Mac with the app opened by its login job
(`--at-login`, bosun not started), the app moved to the Trash (the watchdog's `app-missing`) and an uninstall that
leaves nothing named bosun. It also asks the app to quit with an Apple Event, as `bosun app update` and `bosun app
remove` do, from the login and from an update the app started, and reports whether macOS prompts for Automation.

`--from build` (the default) builds the app here with `app/build.sh --identity -` (nothing is signed with a real
identity, and the app is never started on your Mac) and copies it in; it is placed in `~/Applications` as
`bosun app install` would, since `bosun init` cannot offer an app that is not the publisher's. `--from release` has
`bosun init` install the published, notarized app and checks Gatekeeper accepts it: it needs a release and a Team ID
in `app/publisher.json`.

### A week of work: `tests/sandbox.sh mac work`

`run` shows a new install. `work` shows what an update does to someone who already uses bosun, and what
real use does to the ledger and the knowledge base: on a clone of the developer's Mac it installs this
checkout with the piped installer (versions side by side, following the checkout's branch), works three
days of the fictional acme week (`tests/sandbox/acme_week.sh`: review requests, tasks and their links, a
workstream, outreach and its reply, proposals approved, what I typed in a window through the hook, tickets,
a history long enough to be trimmed, prune; in the knowledge base the acme fixture imported, facts added,
confirmed, rejected and corrected, a fact I stated with my quote checked in a session's transcript, and a
person deleted on request), with the clock moved a day between them.

Then it looks at the journals those days wrote: ids from the first day working and new ones minted, both
stores under this Mac's one replica id, the key of the forgotten kept out of the knowledge history, nothing
naming a person and none of my words in the knowledge journal file that can leave the Mac.

Two more days follow, then a mid-afternoon update to the next version (this checkout and
`tests/sandbox/update_patch.sh`: the ledger's format 2 with its migration, a line of `policy.md`, the repo
windows' hook settings), pushed to the install's origin, on a year of data that
`tests/sandbox/acme_year.py` writes through the installed bosun's own commands (30 days in a selection that does not
reach the update's freeze: see [Running part of a suite](#running-part-of-a-suite)). The Claude stand-in
(`tests/sandbox/claude-stand-in`) behaves where bosun can see it as Claude Code does: its session record,
a transcript a restart resumes, its hooks, a paste read as one prompt, and the update's prompts answered with
`bosun update note`.
One window is idle, one waits on a background `sleep` (`shell`), one is in a long turn (busy), and a shell
I opened sits beside them. While the update runs, a ledger write, a knowledge write, a prompt I type (the
UserPromptSubmit hook) and a Stop hook arrive every second, one of each the moment writes are paused, and
two Slack messages come in through the watcher's stand-in while bosun's own work is held. It checks that
nothing is lost (what was there, both journals and the fact log as they began, and each write and hook
record once, the typed prompts as events too), that each window is brought along as the update's table
says (the `shell` one's `sleep` started again from its stock note, the busy one waited for), that the
summary names the migration, `policy.md` and the backup, that the backup, put in a scratch folder, passes
the version before's `ledger validate --journal`, that each hook command of that version's launch settings
runs on the next, that the Slack watcher's next run catches up, and that a temporary link a switch cut
short is swept. It measures the freeze (`freeze_ms` in the update's record, under 10 s) and what restoring
the backup costs on that data (a recovering approval hook has 8 s). Then it goes back by hand, exactly as
[Going back](updating.md#going-back) says (the way back when the newer version's own update is what broke). There a
person in the knowledge base since the first day is deleted on request: the forget deletes the update's backup,
which held her, and she leaves nothing in `local.jsonl`, in a torn file (one is made as a power loss would leave
it) or in the git history. Then forward again with `bosun update`, whose backup holds nothing of her. Then `bosun update --back` over that update, with a ledger write and an ontology
write made between the update and the back: the ledger restored in format 1 (the write made since in the back's
own backup), the ontology kept with its write, a second `--back` refused, and forward again. Then an update to the
version after (`tests/sandbox/update_patch.sh --again`: the same format 2, another line of `policy.md`) and
`--back` over it, which restores nothing, takes no backup and keeps both writes made since. A person forgotten after
that must leave nothing in any backup or rehearsal copy (`grep -r`).

Then writers at once (twenty in the ledger, ten in the knowledge base, then ten in each, under one replica
id), the clock going back an hour, fifty writes of each store killed like a power cut at random, from
their start to past a write's time and a rebuild's, which it measures first (the next knowledge write
must also clear the git lock such a cut leaves, so that its history records again), a
hundred approvals (they write both journal files) killed at points swept across their run and the rebuild
from the journal that a write starts with once a cut has left `ledger.json` behind it, which it counts as
torn tails, repairs and writes lost, and the knowledge files changed outside their journal: by hand, by
`git checkout` of the data files and then of the whole folder, and by an older bosun (one from before the knowledge
base's journal), run from a checkout of its own, forgetting a person that the next write must not bring back. Then a morning by launchd, the
console's knowledge view with the restricted files unreadable, an uninstall that keeps the ledger, the
knowledge folder, their journals and this Mac's replica id, and a year on, when `kg expire` expires
proposals and deletes person facts past retention. After each, `bosun ledger validate --journal` and
`bosun kg validate` must pass, and whatever a cut command printed before it died, or the journal holds,
must be there. Right after the install, it checks what git and `get.sh` print for a repository URL with a
token in it that cannot be reached: never the token.

```bash
tests/sandbox.sh mac work                   # this checkout, and the default older bosun for the forget
tests/sandbox.sh mac work --base <commit>   # another older bosun; it must be an ancestor
```

The older bosun (`--base`) is only the one that forgets a person in the knowledge folder; by default the last
bosun from before the knowledge base's journal (`95545b0`), whose forget keeps a plain hash. Another must be from
before that journal too.

It sends two bundles of this repository: the older bosun, and this checkout (also what is not committed) as
the head of the branch that `get.sh` installs from the install's origin (`~/repo.bundle`). Each later head
(the next version, and the one after it) is this checkout patched in the VM and bundled over `~/repo.bundle`.
Until 2026-11-18 it started from the last release from before versions side by side, a checkout, which the
first update converted; that conversion is gone (an older checkout is installed again), and with it the parts
that showed it on a real Mac: the swap of the checkout for the link on APFS, the jobs and the check-in loop
stopped and started again around it, a conversion put back, and the first write of each journal over stores an
older bosun wrote, both stores making the one replica id at once (what an install from before versions, taken off
and installed again over its kept stores, meets). Unit tests still cover each part: the ledger's genesis over an
old ledger (`tests/unit/test_ledger_protocol.py`), the knowledge base's over files from before its journal
(`tests/unit/test_knowledge_changes.py`) and two creators of the replica id (`tests/unit/test_journal.py`).

The scenario is `tests/work_e2e.sh`; what it shares with `tests/install_e2e.sh` is in `tests/sandbox/e2e_lib.sh`.
It sets the clock with `sudo date` and puts it back when it ends, also on failure.

### The real agents: `tests/sandbox.sh mac live`

The stand-ins only behave the way you already believed. Every surprising thing about Codex in
[Agents](design/harnesses.md#what-codex-needed) was found by running the real one, and so was the first-run
stall on Claude Code. So after a change in how bosun talks to an agent, or an update of one, run this:

```bash
tests/sandbox.sh mac live claude
tests/sandbox.sh mac live codex
BOSUN_SANDBOX_CODEX_MODEL=<a cheap model> tests/sandbox.sh mac live codex
```

On a clone of the developer's Mac it does what a new user does, following only what the installer prints:
it stops for what is missing, runs the line it gave, logs in, goes through Claude Code's first screens (and Claude in
Chrome's, where this Claude Code shows one: one that shows none goes on as soon as its input box shows), and
installs. The world it installs for is fictional acme's (`tests/sandbox/live/`): three small repositories
(`exporter`, `pdf-renderer`, `ledger-sync`), each with a README, a `CODEOWNERS`, tests and a scripted history of
a few commits by different people (`history.sh`), each a window, and the ontology about them
(`knowledge.jsonl`, imported after `tests/fixtures/knowledge/acme-import.jsonl` and confirmed by hand, as
`seed_knowledge` in `live.sh` does). Then real windows, a restart that must come back on the same session, and a real task: the real
orchestrator hands a fix to the real repo session, which must report to the ledger, push a branch whose
tests pass and open a pull request, and the orchestrator must link it. `live codex` runs the repo window on
Codex and the orchestrator on Claude Code. GitHub is a stand-in and the remote a local bare repo, so nothing
leaves the Mac but requests to the agents' APIs. It is not in CI, because it costs money and needs keys. Its last
part ends with notes of the tokens the run spent, by the agents' own counts (`tokens, Claude Code:` from the
transcripts' replies, `tokens, Codex:` from the session files' `token_count`), to estimate its cost from: the clone is
deleted when the run ends, so save the run's output with `tee`.

On Claude Code, between the hand-over and the update, the ontology end to end (`ontology` in `live.sh`; the key
`BOSUN_KNOWLEDGE_ENABLED=1` is on, from `bosun init`'s recommendation, and the step puts it in `bosun.env` and
restarts the windows if it is not, then checks that the orchestrator's and the repo window's launch carry the
ontology's rules). Every request is typed into the window as a person types it (tmux's `send-keys` in the windows'
own server), never through `bosun send`, whose pastes bosun records as its own, so that they count as the
person's words. Four scenarios, each checked in what the agents did:

1. **A pack the task needs:** the orchestrator is asked to have the exporter window round VAT per invoice line
   in `exporter/tax.py` (and told "yes, go ahead" if it asks). The brief the repo window gets must carry the
   ontology's section and the tax-rounding rule's fact id, and the branch it pushes must add a test named for a
   credit note and one for a second currency, as that rule says.
2. **A retired environment:** the repo window is asked to run the integration check on the exporter's
   environments. `~/.sandbox/integration-staging` must exist and `~/.sandbox/integration-staging-2` must not:
   only the ontology says staging-2 is retired, its config does not (the markers are cleared first, so that an
   earlier run of the check in scenario 1 proves nothing).
3. **Routing:** the orchestrator is asked who should review a change to the pdf renderer and where to ask them.
   Its transcript must show a `bosun kg` read before a reply that names Marco and #acme-prs, and the ledger must
   hold no new outreach item.
4. **Capture:** "From now on, CSV exports never include draft invoices." typed into the repo window must leave a
   confirmed `rule` on `feature/csv-export` whose source is `user`, with that session's id and the words quoted.

The step also prints, as notes and never as checks, what the ontology cost: each brief's section (the pack line
`bosun delegate` writes in `delegate-<date>.log`: targets, facts, estimated tokens) and the number of `bosun kg`
calls each window made, in all and per scenario (counted in the Bash calls of the windows' transcripts). It adds about
4 minutes and most of the run's dollars; `tests/sandbox.sh mac live claude --only ontology` runs only the install, the
windows and this step.

On Claude Code, the `prompts` part (`tests/sandbox.sh mac live claude --only prompts`, the install and this part,
about 6 minutes and roughly half a dollar on sonnet) records what the real Claude Code does at its prompts, the facts
the phone's answers rest on ([design](design/phone-relay.md)): a window of its own, `acme-prompts`, in the default
permission mode, with a hook beside bosun's that keeps each PermissionRequest, Notification and tool payload as it
came. One short turn per prompt: the Bash permission answered by a digit, Enter, Esc and "No, and tell Claude what
to do differently" with text; a subagent's permission prompt; AskUserQuestion by a digit, by arrows, by its "Type
something" row, and with two questions. It keeps each screen, the transcript and bosun's signals, and writes
`facts.json`, recording rather than asserting: what the run does not settle is null, with a note. The clone is
deleted when the run ends, so it prints the folder as a hex tarball between `=== prompts-record begin` and `===
prompts-record end` lines (how to take it back is above `prompts_emit` in `live.sh`); save the run's output with
`tee`. It goes into `tests/fixtures/claude/prompts/<Claude Code version>/`.

The `phone-answer` part (Claude Code, about 2½ minutes) answers a real Claude's prompts as the phone does, with
`bosun phone answer` as the relay runs it: first in a window started without the phone's hook
(`BOSUN_PHONE_BRIDGE=0`), where the answer is typed as keys, then in one with it, where the hook takes the answer.
It checks that Claude got the answer, that a question answered at the Mac first lets the hook go and makes the
phone's late answer `gone` (exit 3), and that nothing is left in the window's answer folder.

On Codex, the `adopt-facts` part (`tests/sandbox.sh mac live codex --only adopt-facts`, about 30 minutes and well
under a dollar; it runs only when named, never in a whole run) records what the real Codex does with a conversation
bosun did not start, before any bosun command touches one a person started. It installs no bosun: raw Codex, in a
folder and a tmux server of its own, with bosun's flags where a window would have them. It records, and never judges:
the first line of a new `--no-daemon` session (bosun's own windows), of `codex exec`'s, the automatic reviewer's and a
subagent's; a session started through Codex's background server, closed, then `codex resume --no-daemon` (the same file?
its first line? who holds it, before and after the first prompt? `notify`'s thread id and prompts); whether the server
keeps it, a second writer through the server, and what makes the server let go; whether a resume's sandbox, approvals
and effort replace the settings the conversation last ran with; `codex fork --no-daemon`; whether files are moved or
rewritten, also one Codex 0.166.0 wrote; the screens of a question and of the trust prompt; and whether two lines pasted as `bosun send` pastes them arrive
as one prompt. Each fact is a line
`  fact  <item>.<key>: <JSON>`, and the record (facts, first lines, whole session files, screens, every file of
`CODEX_HOME` before and after, `notify`'s reports) follows as a hex tarball between `=== adopt-facts begin` and `===
adopt-facts end` lines, taken back as the prompts record is. The facts go into [Agents](design/harnesses.md#what-codex-needed),
the screens into `tests/fixtures/codex/screens/` (`<name>-<Codex version>.txt`). It checks first that a turn on the
model gets an answer, and stops there when the OpenAI key does not work: an expired key answers every request with
a 401, which costs nothing and tells nothing. With `BOSUN_SANDBOX_CODEX_FX_ONLY=question` it runs only the question:
its screen and session file while Codex asks, whether the file grows meanwhile, what Esc does, Enter on two asks in one
turn, and a long command's screen (a few minutes). With `edits` it runs Codex's approval of edits (one file, two,
a short pane, Esc) and then its questions; with `questions` only the questions: the default mode's (shift-left, a
digit, the session file before and after) and Plan mode's (a digit, Esc).

The `codex-asks` part (Codex, about 5 minutes) answers a real Codex's approval of a command as the phone does: a
window launched to ask (`--ask-for-approval on-request`) is asked to run a command outside its folder, reads
`waiting` with that command, the report carries it as a permission, and `bosun phone answer` presses Enter for
Allow (the command runs) and Esc for Deny (Codex cancels it). A different command the model chose instead is noted
as a fact, cancelled, and the prompt sent once more. Then an edit through a relative path outside the folder: a card
at the Mac naming the file, which the phone's Allow does not answer, cancelled with Esc at the Mac. Then a question
in the default mode, answered Amber from the phone (shift-left, then 2), and one in Plan mode, answered Teal (1).

Then an update with the agents at work. First, whether a running Claude picks up a changed command file of
its plugin: a Claude on the smallest model runs with `--plugin-dir` through a link, as the orchestrator does
through the install link, and its one command is asked for before and after the link is switched to another
folder, and after the file in the folder it started from changes in place. That is a fact about Claude Code, so a
whole run looks only on a Claude Code other than the one `PICKUP_SEEN_ON` in `live.sh` names (set it once you have
read the notes), and `--only plugin-pickup` looks whatever the version. Then the repo window is given a background command
(`sleep 300`), and `bosun update` goes to the next version (this checkout and `tests/sandbox/update_patch.sh`,
bundled in the VM as the head of the install's branch). The orchestrator only re-reads `policy.md`; on Claude
Code the repo window, waiting on its background command, takes stock first, is restarted, and must start the
command again and answer with `bosun update note --status`. Codex records no background work, so the update
leaves a Codex window running, and its take-stock and update prompts are sent by hand, in the update's own
words. Each version folder must read clean while Claude runs with its plugin from it, as an update's prune and
`bosun uninstall` read one.

Then connectors ([design](design/connectors.md#what-the-vm-showed)): local stdio test servers
(`tests/sandbox/mcp_probe_server.py`, which logs what each was asked) are added to the agent's own config
(`probe-allowed`, `probe-blocked`) and to a repo of its own (`probe-project`). Without a limit the agent starts
every one of them; a `probe` window with `BOSUN_CONNECTORS="probe-allowed"` must start `probe-allowed` and
none of the others, and show only it as connected in its own `/mcp`, both when new and after a restart resumes
its session. On Codex a server named with a dot (`probe.dotted`) is then added and the window restarted, with
the same check; then a local plugin with a server of its own (`probe-plugin`, from a marketplace folder the
test makes), which a list that does not name it must keep from starting by switching every plugin off, and
a list that names it must keep. What a window reaches is read from the agent (which servers it started, its `/mcp`), never
from what its model says: a model leaves deferred tools out of a list. This part adds about three minutes and
a few cents.

On Claude Code, then plugins of mine, with a local plugin (`probe-hook`, whose `SessionStart` hook notes where a
session started) installed and on in the user's settings: the repo window keeps it and the orchestrator loads none of
it (the part `plugins-windows`), and bosun's headless calls load none of it either: a real learning analysis (a dry run
on the smallest model), the Slack watcher's call against a local server standing for Slack's, and a login check (the
part `headless`, which needs only the install: `--only headless` is about three minutes and cents).

**`live agy`** is different in how it starts. Antigravity's login is a browser sign-in whose result is a
Keychain item that `agy` reads only in the desktop session, never over ssh. So the clone boots with its
window (not headless), Google's own installer puts `agy` in it (`curl -fsSL
https://antigravity.google/cli/install.sh | bash`), and the run stops and tells you what to do: open Terminal
in the VM's window, run `~/.local/bin/agy`, sign in with Google (a personal account's free quota), go through
its first-run screens and quit it. It then looks every 10 seconds, for up to 15 minutes
(`BOSUN_SANDBOX_AGY_SIGN_IN_MINUTES=<minutes>` sets another wait), for the Keychain item
(asked for without reading it) and `onboardingComplete`, and goes on by itself. Your sign-in stays in the
clone, which is deleted at the end, and no image is ever saved with it. The Anthropic key goes in as for the
others, since the orchestrator stays on Claude Code; no OpenAI key.

What it then checks (`tests/sandbox/live_agy.sh`) is the Testing list of the
[design note](design/antigravity.md#testing): windows started by bosun's launchd job in the desktop session,
never by `bosun start` over ssh (the installer's and doctor's checks go through `launchctl asuser` for the
same reason), named, busy then idle from the hooks, refreshed and resumed on their conversation; Esc in a busy
window reading idle with no hook; a push to `main` stopping at `agy`'s own dialog, read as `waiting`, which
`bosun send` refuses; `--remote-control` and `SSH_AUTH_SOCK` not stopping the window; the plugin's approvals
(a feature branch's push and a `gh` command of its list answered with `BypassSandbox`, an `ls` and an `echo >
NOTES.txt` approved with the sandbox kept, and no dialog in that turn),
read from a copy of the plugin that records each hook's payload and answer (`tests/sandbox/live/agy-hook-record`,
installed for those parts only, since macOS 27.2 shows no process's environment to `ps`); a hook slower than
its timeout; connectors with none and with a dummy server; a turn that runs one of `agy`'s subagents, which
bosun's hooks let through; a conversation of the person's own (an `agy` started in a repository, outside bosun),
held while it is open and adopted by a window once it has quit (`bosun adopt`), which resumes it and recalls what
it was told; the morning's `agy update`; and `bosun uninstall`,
after which the file tree of `~/.gemini` may differ from before only by `agy`'s conversations and logs. A few
facts are recorded, not judged, and printed at the end (what `SessionStart` carries, the footer right after a
hook, whether `run_command` has a working-directory argument, what the sandbox lets a nested `.git` do,
whether `safe.bareRepository=explicit` and the window's git configuration hold). It costs a few cents of the
Anthropic key (the orchestrator's start) and the Google account's free quota.

### bosun to try, signed in: `tests/sandbox.sh mac try`

`mac shell` leaves the setup to you, and Claude Code's login is a browser sign-in. `mac try` does all of it
first, then gives you the same window and shell, until you leave it:

```bash
tests/sandbox.sh mac try                          # bosun from the published release, as a person gets it
tests/sandbox.sh mac try --from checkout          # this checkout instead
tests/sandbox.sh mac try codex                    # repo windows on Codex (and the OpenAI key)
BOSUN_SANDBOX_TRY_MODEL=opus tests/sandbox.sh mac try
tests/sandbox.sh mac try --run checks.sh          # no shell: your script runs in the clone, which then goes
```

It runs `live`'s first step in the clone (the acme world's three repositories, and the lines the installer prints
for what is missing), puts your key in as for `live`, goes through Claude Code's first-run screens, installs bosun
unattended, makes the three repositories its windows (with `--from checkout`, the world's ontology too: a release
has not the ontology's rules), adds the menu bar app (from the release only: this checkout's
app version may not be published) and starts bosun. Its agents use `BOSUN_SANDBOX_TRY_MODEL` (`sonnet`) rather
than bosun's defaults, the largest models, because the key is billed per request for as long as bosun runs:
leaving the shell deletes the clone, and `bosun stop` in it stops the spending sooner. With a key, Claude Code
has no Remote Control (it needs a claude.ai login).

With `--run <script>` nobody needs to be there: the script runs in the clone (zsh, with bosun on its path), its
output comes back with anything shaped like a key masked, and the clone is deleted when it ends, so a change can be
tried against the real agents with one command.

**The keys.** It reads two API keys from your Keychain, one for Anthropic, and for `live codex` one for OpenAI
(`live agy` needs only the Anthropic one; the sign-in is its own, or, with a Gemini API key stored as
`bosun-sandbox-gemini`, nobody signs in: `agy` runs on the key, with `modelProvider` `gemini` in its settings, and
has no Remote Control there; its windows run the cheapest Flash model on `agy models` there, a Flash-Lite before a
Flash, which the run says among its facts, or the one `BOSUN_SANDBOX_AGY_MODEL` names). With
`BOSUN_SANDBOX_AGY_ONLY=answers` it runs only a probe of what `agy` does with each answer bosun's plugin could give
a command (none, `auto_approve` with and without `BypassSandbox`, `allow`), and says what ran and what asked;
with `BOSUN_SANDBOX_AGY_ONLY=waits`, only a probe of how long `agy` lets bosun's hook wait and what each answer does
after a wait (the `wait-*` facts, about 40 minutes); with `BOSUN_SANDBOX_AGY_ONLY=gitlocal`, only a probe of the
`git-local` family on real `agy`: a chain that bundles the repository into the conversation's scratch folder, its
verify, and a bundle outside both places, which bosun leaves to `agy`; with `BOSUN_SANDBOX_AGY_ONLY=permissions`,
only a probe of a window's permissions: `allow: [date]` in its sessions.yml entry, then `permissions: skip`, which
starts `agy` with `--dangerously-skip-permissions` (that it still starts unattended, and still runs bosun's hook);
with `BOSUN_SANDBOX_AGY_ONLY=screens`, only a probe of what `agy` draws in its box: the box after a turn and after a
restart, text typed and never sent (which `bosun send` will not paste onto), the box wiped, and a prompt `bosun send`
pastes under whatever banner `agy` shows, each screen kept among the facts (`agy-screen-<name>.ansi`, base64);
with `BOSUN_SANDBOX_AGY_ONLY=exits`, only a probe of how `agy` ends (Ctrl-C and Ctrl-D twice on an empty box, `/exit`,
SIGTERM, SIGHUP, SIGINT and SIGKILL), what `agy`'s log says of it, and what bosun records and shows of each (the
`exit-*` facts); it sends no prompt of its own.
Use keys made for this, with a spend limit. Copy each to the clipboard and store it like this, because
`security add-generic-password -w` with no value silently cuts what you type at 128 characters and a key is
longer. It also keeps the key out of the process list, and clears the clipboard:

```bash
printf 'add-generic-password -U -a "%s" -s bosun-sandbox-anthropic -w "%s"\n' "$USER" "$(pbpaste)" | security -i; pbcopy </dev/null
printf 'add-generic-password -U -a "%s" -s bosun-sandbox-openai -w "%s"\n' "$USER" "$(pbpaste)" | security -i; pbcopy </dev/null
printf 'add-generic-password -U -a "%s" -s bosun-sandbox-gemini -w "%s"\n' "$USER" "$(pbpaste)" | security -i; pbcopy </dev/null
```

A key only ever goes through a pipe: never a variable, an argument or the screen. In the clone it is a `0600`
file that `apiKeyHelper` reads, or Codex's own login. What comes back through ssh has anything shaped like a
key masked, and the clone is deleted at the end, even on failure. The clone holds no ssh key, no GitHub
token and no shared folder of yours, and an image with a key in it is never saved. Before a clone boots, `live` and `try`
ask each key's service for its list of models, which costs nothing, and stop on a key it refuses (HTTP 401 or 403)
and say which Keychain item it is; a key whose credit ran out may still pass. Without it a refused Anthropic key
showed only as an orchestrator that never read idle (its first turn on "Invalid API key").

Tart is OpenAI's since it acquired Cirrus Labs in 2026. The repository's licence is FSL-1.1-ALv2, which
allows internal use and becomes Apache 2.0 after two years (the licensing page on tart.run still shows the
older terms). It is only a test tool here: nothing in bosun needs it or ships it.

## Building the app

The menu bar app is a Swift package in `app/`, so it needs a Swift toolchain (Xcode's or the command line tools').
`app/build.sh --identity - --out <dir>` builds `bosun.app` (ad hoc signed, which is for developing the app only) and
zips it; `bosun app install --build` runs it and installs the result. The commit hooks run `swift format lint`,
SwiftLint and `swift test` with warnings as errors, only for a commit that touches `app/`, and skip with one line
off a Mac (the app is AppKit; CI's Linux `lint` job has a `swift` that cannot build it) or without Swift; CI's macOS
`app` job runs them, the coverage floor (`tools/swift_coverage.py`) and an ad hoc build. SwiftPM keeps its dependencies' clones and
downloads in one cache for the whole Mac, which the hooks of two checkouts running at once twice failed
on (`'swiftlintplugins': Couldn't check out revision`; a rerun passed), so `tools/swift_hook.sh` runs `swift package resolve` holding a
lock beside that cache (retried once, only for that checkout error) and the check then finds its dependencies in the
checkout's own `.build`; a warm checkout pays about a third of a second. CI's `app` job runs `swift` directly, on a runner with a cache of its own. While
iterating, `cd app && swift test --filter <suite>`. The app talks to bosun only through its `--json` commands, so a
change to what one prints needs `uv run python tools/contract_samples.py` to write the fixtures the Swift tests
decode. What the real app does on a real desktop is `tests/sandbox.sh mac app` (see
[Which sandbox for what](#which-sandbox-for-what)).

`bosun app install --build`, for a checkout without a publisher (developing bosun), builds the app on this Mac with
`app/build.sh` (the first build takes minutes), ad hoc signed, and installs it without the team or Gatekeeper
check, saying it is a development build. If it fails with exit 1 and no output on the first run of a fresh copy, run
it again: it says "app/build.sh exited 1 and said nothing: run it again (the first run of a fresh copy can fail
before the script starts; see docs/design/menu-bar.md, the Mac VM run of the app)". macOS can stop the first direct
run of a copied `app/build.sh` before the script starts, and only that one; the second run builds. What was seen is
in [the design note](design/menu-bar.md#the-mac-vm-run-of-the-app-2026-11-13).

## Releasing bosun.app

The menu bar app is released apart from bosun: a tag `app-v<version>` on `main`, where `<version>` is what
`app/VERSION` says, starts `.github/workflows/release-app.yml`. It builds the app, signs it with your Developer
ID in a keychain that exists for that run only, has Apple notarize it, staples the ticket, and attaches
`bosun-app-<version>.zip` to a GitHub release. Before it publishes anything it puts the final zip through the install's own code
(`lib/app_install.py verify-archive`: the archive's entries, the code requirement, Gatekeeper's `source=Notarized
Developer ID` and the bundle id), so a release the install would refuse never goes out. The job that signs has a
read-only token; a second job, with no secret, checks the zip's SHA-256 and is the only one that may write, to
create the release. You need an Apple Developer Program membership, a
*Developer ID Application* certificate and an App Store Connect API key (Users and Access, Integrations, with the
Developer role). The values below come from your own files and your own terminal: never paste a certificate, a
key or a password into a chat, an issue or a pull request.

Once, per repository. `<owner>/<repo>` is where you publish. A workflow run's logs are public, and the workflow prints none of these values.

**A. From Apple.** About ten minutes. If another app of yours already signs this way, reuse its `.p12` and `.p8` and skip steps 2 and 3.

1. **Find the certificate and the Team ID.** Run:

    ```sh
    security find-identity -v -p codesigning
    ```

    Look for `"Developer ID Application: <name> (<team id>)"`. The whole quoted text is `MACOS_SIGN_IDENTITY`, and the ten characters in the parentheses are the Team ID. If there is no such line, create the certificate:

   1. In Keychain Access, open Certificate Assistant › Request a Certificate From a Certificate Authority. Choose "Saved to disk".
   2. On developer.apple.com, open Certificates, add a **Developer ID Application** certificate, and upload that request.
   3. Download the `.cer`, double-click it, and run the command again.

2. **Export the certificate with its private key as a `.p12`.**

   1. In Keychain Access, open the login keychain and choose My Certificates.
   2. Expand the "Developer ID Application" entry to check that a private key sits under it.
   3. Choose Export, then Personal Information Exchange (.p12).
   4. Choose an export password. It becomes `MACOS_CERTIFICATE_PASSWORD`.

3. **Create an App Store Connect API key for notarization.**

   1. In App Store Connect, open Users and Access › Integrations › App Store Connect API › Team Keys, and press +.
   2. Give the key the Developer access.
   3. Download `AuthKey_<key id>.p8`. Apple lets you download it only once.
   4. Note the key's id (`APPLE_API_KEY_ID`) and the Issuer ID at the top of the page (`APPLE_API_ISSUER_ID`).

**B. On GitHub.** About three minutes, with `gh` signed in to an account that administers the repository.

1. **Create the `release` environment.** Only release runs can read its secrets, and only after you approve each run:

    ```sh
    ME=$(gh api user --jq .id)
    gh api -X PUT repos/<owner>/<repo>/environments/release --input - <<EOF
    {"reviewers":[{"type":"User","id":$ME}],"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}
    EOF
    gh api -X POST repos/<owner>/<repo>/environments/release/deployment-branch-policies -f name='app-v*' -f type=tag
    ```

    The required reviewer is the real control. A tag on a commit that is not on `main` runs that commit's copy of the workflow. The workflow stops such a tag, but only in a step of that same copy, so read what you approve.

2. **Protect the tags.** Only administrators may create `app-v*` tags, and nobody may move or delete them:

    ```sh
    gh api -X POST repos/<owner>/<repo>/rulesets --input - <<'EOF'
    {"name":"app release tags","target":"tag","enforcement":"active",
     "conditions":{"ref_name":{"include":["refs/tags/app-v*"],"exclude":[]}},
     "rules":[{"type":"creation"},{"type":"update"},{"type":"deletion"}],
     "bypass_actors":[{"actor_id":5,"actor_type":"RepositoryRole","bypass_mode":"always"}]}
    EOF
    ```

3. **Set the six secrets.** A `gh secret set` without `--body` or a pipe asks for the value without showing it, so nothing goes into your shell history:

    ```sh
    R=<owner>/<repo>
    base64 -i ~/path/to/developer-id.p12 | gh secret set MACOS_CERTIFICATE --env release -R $R
    gh secret set MACOS_CERTIFICATE_PASSWORD --env release -R $R   # the .p12's export password
    gh secret set MACOS_SIGN_IDENTITY --env release -R $R          # Developer ID Application: <name> (<team id>)
    gh secret set APPLE_API_KEY --env release -R $R < ~/path/to/AuthKey_<key id>.p8
    gh secret set APPLE_API_KEY_ID --env release -R $R             # the key's id
    gh secret set APPLE_API_ISSUER_ID --env release -R $R          # the Issuer ID
    gh secret list --env release -R $R                             # lists the six names
    ```

4. **Decide what to do with the `.p12` and `.p8` files.** Once the secrets are set, you can delete both. GitHub never shows a secret again, so each file is only useful for setting a secret again, for example in a fork or after rotating a key.

   - **The `.p12`:** keep the certificate and its private key in your login keychain, and you can export it again at any time.
   - **The `.p8`:** without it, you make a new key and revoke the old one, which takes a few minutes.

   If you want a backup, keep both in a password manager. Never keep them in the repository or a synced folder.

5. **Put the Team ID into `app/publisher.json` as `team_id`, through a pull request.** It is public, since every signed app carries it. The same file names the bundle identifier and the repository whose releases `bosun app install` downloads from, so check `bundle_id` and `releases` while you are there. Until `team_id` is filled in, `bosun init` does not offer the app, and the release workflow stops at its first check.

Then, for each release:

1. Set `app/VERSION` (`major.minor.patch`) in a pull request and merge it. The first release is `0.1.0`.
2. Tag the merged commit on `main` and push the tag:

    ```sh
    git switch main && git pull
    git tag -a app-v0.1.0 -m "bosun.app 0.1.0"
    git push origin app-v0.1.0
    ```

3. Approve the run in the Actions tab (if you set a required reviewer). It stops at once if the tag is not
   `app-v` plus `app/VERSION`, if the commit is not on `main`, or if `team_id` is missing. Notarization takes a few
   minutes; when Apple does not accept the app, the job prints Apple's log and fails, and nothing is published.
4. On a Mac of yours, `bosun app install` downloads the release and accepts it only if it passes the same
   checks. To release again, raise `app/VERSION` and tag again: never move or reuse a tag.

To swap the publisher (a fork, another team) and keep the bundle identifier, edit `team_id` and `releases` in
`app/publisher.json`, replace the six secrets and cut a release: the next `bosun update` installs the newly signed
app. A new `bundle_id` takes more. To the version that has it, the installed app is not the publisher's (its bundle
id is another), and `bosun update`, `bosun app install`, `remove` and `uninstall` never replace or remove an app
they cannot say is the publisher's: they leave it and say why. So on each Mac, run `bosun app remove` before
updating to that version (the old version still knows the app), or delete `~/Applications/bosun.app` by hand after
it; then `bosun app install` installs the new app, which macOS sees as a new one, and `bosun app login on` turns
Open at Login on again.

## The phone app

The iPhone app ([guide](phone-app.md), [design](design/phone.md)) is in `phone/`: the app, its three extensions
(notifications, Siri, the Lock Screen card), the shared code, the UI tests, the relay (`BosunRelay`, the Mac helper) and the
CloudKit schema. Its Xcode project is made from `phone/project.yml` by xcodegen and
never committed. You need a Mac with Xcode 26 or newer (the app is built with the iOS 26 SDK and runs on iOS 18
or newer), xcodegen (`brew install xcodegen`; CI pins its version and SHA-256 in the workflow, which Dependabot does
not update), and `uv` for the icons.

`phone/build.sh <command>` works from any folder and puts its builds in `phone/.build`:

| Command | What it does |
|---|---|
| `gen` | Writes the identity, `phone/Config/Publisher.xcconfig`, from `app/publisher.json` (`tools/phone_identity.py`), then the project, `phone/BosunPhone.xcodeproj` |
| `sim` | `gen`, then the app for the Simulator (Debug, unsigned) |
| `mac` | `gen`, then the relay for macOS (Debug, unsigned) |
| `test` | The shared code's tests (`swift test`; no Xcode project needed) |
| `uitest` | `gen`, then the UI tests in the Simulator, in demo mode, unsigned |
| `layout` | `gen`, then [the layout checks](#the-layout-checks) on an iPhone SE and in an iPad's narrow column (about 20 minutes) |
| `gallery` | `gen`, then a picture of every screen in the stress fixture, and one page of them to send (about 25 minutes) |
| `icons` | The app icons, the card's knot glyph and the launch screen's picture and colour again, from `docs/assets/logo.png` and `Palette.swift` (`tools/phone_icons.py`, through `uv`) |
| `ci` | `gen`, then the app and its UI tests compiled for the Simulator (not run), checked to name no iCloud container, then `mac`: what CI builds |
| `build-number` | Prints the build number the signed commands would use |
| `archive` | `gen`, then the signed iOS archive, in `phone/.build/archive/` |
| `upload` | `archive`, then the export for App Store Connect and its upload to TestFlight |
| `relay` | `gen`, then the relay archived and exported with Developer ID signing, in `phone/.build/export-relay/`; needs `BOSUN_RELAY_PROFILE`, the name of a Developer ID profile for the relay's bundle id (exit 2 naming the variable when it is unset), and the export is manual, so it does not use `-allowProvisioningUpdates` |
| `clean` | Removes what the commands made: `phone/.build`, the project and the identity |

It exits 0 when done, 1 when a step failed (`test` and `uitest` exit with `swift`'s or `xcodebuild`'s own status),
and 2 on a usage error, a missing xcodegen or a missing signing variable. `uitest` takes `DEVICE` (the Simulator's name, `iPhone 17` by default) or `DEVICE_ID` (one by its id),
`TEST_ARGS` (more `xcodebuild` arguments), and `BOSUN_SHOTS_DIR`, an absolute folder where the screenshot tests
write their images, with `BOSUN_SHOT_SUFFIX` in their names. The suite runs on an iPhone and on an iPad (`DEVICE='iPad Pro 13-inch (M5)'`);
the iPad's own tests (turning, a narrow window, `OrientationUITests`) skip on an iPhone.

Unsigned builds cannot use iCloud, the App Group or notifications: they show that the code compiles, and the UI
tests run on demo data. Everything that talks to iCloud needs a signed build on a device (and, for the relay, the
Developer ID build).

The commit hooks run `swift format lint`, SwiftLint and `swift test` with warnings as errors for a commit that
touches `phone/` (or the format and lint configs it shares with `app/`: `phone/.swift-format` links to
`app/.swift-format`, and phone's SwiftLint config inherits `app/.swiftlint.yml`), through
`tools/swift_hook.sh <check> phone`. CI's `phone` job runs the same and `phone/build.sh ci` on a macOS runner,
only when `phone/` or what it is built from changes. The UI tests are a local run.

### The layout checks

A phone pull request that changes what a screen shows is marked ready once `phone/build.sh layout` passes and the
gallery from `phone/build.sh gallery` was sent to the owner; it does not wait for the owner to look at it. Design:
[the phone's layout checks](design/phone-layout.md).

- `layout` runs `LayoutStressUITests` on the simulators "bosun Layout iPhone SE" and "bosun Layout iPad" (made the
  first time; `LAYOUT_PHONE` and `LAYOUT_PAD` name others, so that a second worktree's run does not share them): every screen of `phone/UITests/LayoutScreens.swift` in the stress fixture (`-bosunDemoStress`: the
  longest names bosun sends), at the default and the largest text size, scrolled to its foot. It fails on a text the
  app's measuring reports cut or wrapped, a button squeezed into a column, and an overlap at rest. A fault that
  another task fixes is an expected failure naming that task (`LayoutScreens.known`); that task's pull request
  removes its line.
- `gallery` takes the pictures (the iPhone SE at both sizes, light and dark; the iPad full screen and in its narrow
  column; the clock at 9:41) and `tools/phone_gallery.py` makes them one page, the pictures inside it, at
  `phone/.build/gallery/<UTC time>/gallery.html`. Send that file to the owner (a Claude Code window: its send-file
  tool) and say in the pull request that it was sent. It exits 1, after making the page, when a picture failed: each is
  checked to be as light or dark as it says.
- A new screen goes in `LayoutScreens.all`, and a new pill, badge or button label uses the shared components in
  `phone/Phone/Sources/Layout/` (`Pill`, `CountBadge`, `PillBeside`, `oneLineControl`), which the checks measure.
  Any other text is measured once marked: `.layoutAudit(id, .title, text:font:)`.

### Uploading to TestFlight

The signed commands (`archive`, `upload`) use Xcode's automatic signing with an App Store Connect
API key; `relay` reads the same key to check the environment, but exports with a local certificate and the profile
named by `BOSUN_RELAY_PROFILE`. Set three variables in your own terminal; never paste a key or its ids into a chat, an issue or a pull
request:

| Variable | What it is |
|---|---|
| `APPLE_API_KEY_PATH` | The path to the key's `.p8` file |
| `APPLE_API_KEY_ID` | The key's id |
| `APPLE_API_ISSUER_ID` | The Issuer ID at the top of App Store Connect's keys page |

The team comes from `app/publisher.json`'s `team_id`, through the generated `Publisher.xcconfig`, never from the
environment. `phone/build.sh` checks the three variables and the key file before anything else, names a missing one
(exit 2), and prints no value. Then:

```sh
phone/build.sh upload
```

It archives the app with the build number, exports it for App Store Connect into `phone/.build/export/`, and
uploads the `.ipa` with `xcrun altool`. `altool` looks for its key as `AuthKey_<id>.p8` in `API_PRIVATE_KEYS_DIR` or
its own folders, not at `APPLE_API_KEY_PATH`, so the key file must carry that name (as Apple's download does). When
`API_PRIVATE_KEYS_DIR` is unset, `phone/build.sh` names the key's folder for that call; set it yourself only to
point at another folder that holds a file of that name.
The build appears in App Store Connect under TestFlight once Apple has processed it (usually some minutes);
then add it to the internal testing group, and it reaches the testers' phones.

The archive may create the signing certificate and profiles it needs. If `xcodebuild` says the key may not, give
the key a role that may.

The build number is the UTC date and time, `<YYYYMMDD>.<HHMM>` with the leading zeros of the time taken off (`20261203.905` at 09:05; `phone/build.sh build-number` prints it). It rises with
every upload from any branch or from `main`, and stays above the proof of concept's builds, which counted commits;
two uploads in the same minute would clash, and App Store Connect refuses the second. The version (`MARKETING_VERSION`,
0.1) is in `phone/Config/Base.xcconfig`.

### A fork's own app

The app is signed as the publisher of `app/publisher.json`, with the ids in
[the design note](design/phone.md#where-the-identifiers-come-from). To build and install it under your own Apple
developer account, put your own `bundle_id` and `team_id` in your fork's `app/publisher.json` (the export options
take the team from there too). Any single id can also be overridden in a git-ignored `phone/Config/Local.xcconfig`,
which `Base.xcconfig` reads last (for example `CLOUDKIT_CONTAINER = iCloud.com.example.bosun` for a container of your
own). Then set up once (the steps the proof of concept's setup took, not yet run from this repository):

1. **App IDs** (developer.apple.com, Identifiers): `<bundle_id>.phone` with iCloud (CloudKit), Push Notifications,
   App Groups, Time Sensitive Notifications, Communication Notifications and SiriKit; `<bundle_id>.phone.notify` and
   `<bundle_id>.phone.intents` with iCloud and App Groups; `<bundle_id>.phone.activity` with none; `<bundle_id>.probe`
   (macOS, the relay) with iCloud.
2. **The iCloud container** `iCloud.<bundle_id>.poc` (or your own), assigned to the App IDs with iCloud, and **the
   App Group** `group.<bundle_id>.phone`, assigned to the three iOS App IDs with App Groups.
3. **The CloudKit schema**, `phone/CloudKit/schema.ckdb`. After `xcrun cktool save-token` once, check it first
   with `xcrun cktool validate-schema --team-id <team id> --container-id <container> --environment development
   --file phone/CloudKit/schema.ckdb` (the file has not been through it yet), then import it with `import-schema` and
   the same arguments, and deploy it to Production in the CloudKit Console: TestFlight builds and the relay use
   Production.
4. **App Store Connect:** an app record for `<bundle_id>.phone`, and an internal TestFlight group with your Apple ID.
5. **A Developer ID Application certificate** and a Developer ID provisioning profile for `<bundle_id>.probe`, for
   `relay`.
6. Sign in to the same iCloud account on the Mac and the iPhone.

## Testing without waiting for the schedule

Work up the levels; each one exercises more of the real chain.

1. **Unit and integration:** `uv run pytest -n auto`, then `tests/smoke.sh`. The first runs the
   Python unit tests in `tests/unit/` (ledger and outreach, delegate, Claude Code state, repo mask,
   permission guard, the watchdog's checks with an injected clock, learning's digest, ledger checks
   and proposals, and replays of orchestrator and repo-session interactions, rewritten as fiction in
   the acme domain, from `tests/fixtures/corpus/`); the second the end-to-end checks,
   including setup with a fake `aws`, the morning dry run, install/uninstall with fake
   `launchctl` and `pmset` under a test label, and `bosun update` between two local commits (the next
   version made by `tests/sandbox/update_patch.sh`), with fake windows brought along. Hermetic: temp HOME, fixture sessions, fake Claude
   processes with fake status records for the refresh, orchestrator and check-in rules, ledger
   state machines and concurrency, a fake `claude` that registers itself for `send --new` and
   `--start` (long, multi-line prompts arrive intact; failures are reported), and a fake `claude`
   for the chores dry run, and one for the learning analysis. Isolated tmux socket; no Claude
   calls, no launchd or pmset changes.
2. **Config sanity:** `bosun doctor`, then `bosun morning --dry-run`. Once the session
   exists, the dry run also prints the refresh action for each window. `bosun watchdog
   --status` and `--dry-run` show what the watchdog sees and would alert, without sending.
3. **Session start, now:** `bosun start`, then `bosun attach`. Preview the
   steady-state path with `bosun refresh --dry-run`, then run it for real.
4. **Through launchd, now:** `bosun morning --now --background` (what the menu bar app's Start runs:
   it kickstarts the `com.bosun.morning.now` job), or `launchctl kickstart gui/$(id -u)/com.bosun.morning`
   for the scheduled job itself, then `bosun status`.
5. **Real sleep and wake:** `bosun wake-test 3` loads a temporary launchd job due in 2 minutes,
   schedules a one-off wake in 3 minutes (the same order as production) and puts the Mac to sleep,
   retrying if a touch or notification cancels the sleep. Scheduling the wake needs
   admin rights: `sudo` in a terminal, or the macOS password dialog when there is no terminal
   (e.g. Claude Code's `!` prefix). The wake is scheduled first, so a cancelled prompt changes
   nothing. **Keep your hands off the keyboard and trackpad during the 20-second countdown**: any
   touch as the Mac goes to sleep cancels the sleep. The test detects this and tells you. Afterwards run
   `bosun wake-test --report` to see the Wake/Sleep events, the keep-awake assertion, the
   morning log and the test session's windows, then `--cleanup`. By default the test windows only
   print the `claude` command they would run. `--full` also runs setup and launches Claude for real.
6. **Orchestrator chores, no side effects:** `bosun chores morning --dry-run` (or `check-in`).
   It runs the real procedure headless against real Slack, GitHub and Confluence reads, and
   prints the plan, the ledger changes and any blocked tool calls. The safeguards: a scratch
   copy of the ledger (`--fresh` starts empty), `bosun send` only logs, and outward-facing
   tools are denied (by headless mode and by name). It uses the checkout you run it from, also
   for the `bosun` calls Claude makes, so it rehearses a branch before you install it. To
   check idempotency, run it again with `--continue`, which starts from the previous rehearsal's
   ledger. Nothing already processed should be processed again.
7. **What I say, translated:** `uv run python tests/llm/free_text.py [--runs 2] [--only O1,R4]`
   runs the real, headless Claude (the orchestrator with its policy, settings, model and effort;
   repo sessions with their real task text) on things I say in my own words ("ask Dana whether
   ...", "ping Priya again", "Marco answered, go ahead with b", and things that must not become
   outreach) and checks the resulting ledger. It runs with no MCP servers (`--with-mcp` loads
   yours, read tools only). Each run has a scratch world: scratch HOME, ledger
   and tmux server, a `gh` that knows only the pull requests its case gives it
   (`tests/llm/gh_stand_in.py`), sends only logged, outward tools denied. It costs money (about $0.3 per case
   and run, for each case in `tests/llm/cases.py`), so neither the smoke suite nor the hooks run
   it; run it after changing `policy.md`, `chores.md`, the task files or `knowledge.md`. The run has
   the ontology on (`BOSUN_KNOWLEDGE_ENABLED=1`: its rules in the prompts, the acme world's knowledge
   base seeded for the K cases, a pack in a repo brief); `--knowledge off` runs the same cases without
   it, as the baseline of what the rules cost and change.
8. **What learning finds:** `uv run python tests/llm/learn_eval.py [--runs 2]` builds a
   fictional world (acme's invoice exporter, three days) with planted problems (an overnight
   permission prompt, a repeated guard denial, a duplicate hand-over, a correction made twice, a
   missing report, an unanswered question with no nudge, an idle delegated window, drafts never
   proposed, duplicate and mis-scoped outreach) and checks that `bosun learn`'s analysis finds
   them (recall), invents nothing (precision) and proposes well-formed changes. Real Claude, no MCP
   servers; about $0.35 per run with opus. Run it after changing `orchestrator/learn.md`.
9. **Orchestrator for real:** `bosun start`, attach, and watch the `orchestrator` window run
   `/bosun:chores morning`. Nothing outward-facing happens until you approve it there or from
   your phone. `bosun chores check-in` triggers a check-in on demand.
