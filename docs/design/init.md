# Installing: `bosun init`

Installing used to mean cloning, running `install.sh`, hand-editing three files (`bosun.env` alone has
over 130 settings), re-running and pasting a `sudo` line. Now it is one command, `curl ... | sh`, which
ends in a short wizard that starts from what the Mac already shows and shows its plan before it changes
anything.

## How it works

| Part | File | What it does |
|---|---|---|
| Bootstrap | `get.sh` | Plain `sh`, because it runs before anything is known to be there: only gets bosun (the newest release), its versions side by side, and starts `init`; on an install `init` has set up, it hands over to the install's own `bosun update` instead. |
| Preflight | `lib/preflight.sh`, `lib/platforms/`, `lib/harnesses/` | Plain `sh`: what bosun needs, and what to do about anything missing. Changes nothing. |
| Detect | `lib/init_detect.py` | Read-only: the facts. Each agent's files are read through its adapter, by way of `AGENTS` in `lib/agent_state.py`. |
| Plan | `lib/init_plan.py` | Pure: facts to recommended answers, answers to file contents and a plan. |
| Wizard | `lib/init_wizard.py` | Pure over a `Ui`: the questions, from recommended answers to yours. |
| Terminal | `lib/init_terminal.py` | A key at a time, a screen at a time, and the terminal put back. |
| Apply | `lib/init.py` | The CLI. Writes the config with backups, trusts the folders, runs `install.sh`. |

`install.sh` is where installing meets launchd, `pmset` and `bosun doctor`, so `init` only writes
what `install.sh` reads (its jobs are the morning run, the watchdog, learning and the console where wanted, and
the one with no schedule that `bosun morning --now --background` kickstarts, which is always loaded). `lib/uninstall_macos.py` undoes the launchd jobs and the wake
([uninstall.md](uninstall.md)). Answers are JSON (`--print-answers`), and a file only needs what it
changes: the wizard only fills those in, so `--answers` and the wizard cannot disagree.

`install.sh` exits 3 when it made every step and only `bosun doctor` found problems, and 1 when a step stopped
it. On 3, `init` goes on as on 0: it adds the menu bar app and asks to start the windows, then ends by saying
doctor's problems again (each `FAIL` line, with what is listed under it; when doctor stopped without one, the
last lines it printed) and exits 3. On 1 it says what stopped
`install.sh` (its last `ERROR` line), adds no app, asks nothing more and exits 1.

**Nothing changes until you accept the plan.** In a terminal `bosun init` asks its questions and then
shows the plan. Without a terminal, or with `--dry-run`, it only prints the plan; `--recommended` or
`--answers` carry one out without asking.

## The wizard

Taken from what makes oh-my-zsh and Powerlevel10k pleasant, with what they lack added:

- One key per answer, no Return. Return takes the recommended answer, so a new user can lean on it.
- A preview under each choice: the awake window drawn on a day's ruler, what a level of proactivity
  will actually do, the exact `sudo` line.
- `(recommended)` on the answer it would pick, and the reason from your own history above it.
- `r` starts again and `q` leaves with nothing changed, on every screen, as does Ctrl-C.
- It asks only what it cannot find out: the AWS question only appears if there are SSO profiles, and
  which agent to use only if Codex is ready to run.
- Re-runnable, starting from your config, and usable without a terminal (Powerlevel10k has no such
  mode, and it is what lets everything here be tested).

`get.sh` follows oh-my-zsh: one line, an unattended mode, plain `sh`. Behind a pipe its standard input is
the script, so it hands `bosun init` the terminal from `/dev/tty`. All of it is in functions with `main`
last, so a download cut short does nothing.

What it does depends on what is at the install path, `~/.local/share/bosun`, and it refuses anything else
rather than guess (a folder that is not bosun's, a link to anything but a version, a versions folder
without `bosun.git`). A checkout of bosun there, one an older `get.sh` made before versions side by side, is
refused too, saying how to install again (its own `bosun uninstall`, or, if that keeps it or there is none,
its `bosun stop` and moving it aside; then the install line), and nothing in it changes: such an install is
installed again, never converted (decided 2026-11-18).

- **Nothing:** a first install. It clones `bosun.git` bare into `~/.local/share/bosun-versions`, one
  branch and no tags, and marks it the installer's (`bosun.managed`, which [uninstall](uninstall.md) goes by)
  with the branch it follows (`bosun.branch`, `main` unless `BOSUN_BRANCH` says another). It finds the
  newest release with `git ls-remote --tags` and `newest_release`, a small `sh` function that follows the
  rule of `lib/update_check.py` (`get.sh` runs before Python can be relied on, so it cannot ask it; a unit
  test, `tests/unit/test_get_sh.py`, holds the two to the same answer for the same listings), fetches that
  tag into `refs/remotes/origin/release` (a remote ref, like the update's, never `refs/tags`, which
  uninstall would count as your work), adds its folder, links the install path to it
  ([versions side by side](update.md#versions-side-by-side-switched-in-one-step)) and starts `init`. A
  repository with no release yet gets the head of `main`, and `get.sh` says so; one that cannot be reached
  stops the install. With `BOSUN_BRANCH` it takes that branch's head instead, and hands `init`
  `BOSUN_INIT_CHANNEL=main` (a variable of init's own, as `BOSUN_INIT_UNATTENDED` is, so that the windows init
  starts never inherit the config key, which would beat `bosun.env`), which writes `BOSUN_UPDATE_CHANNEL` into
  `bosun.env`: the install follows the branch, with no question asked about it. The line `get.sh` prints for
  after what bosun needs is there keeps `BOSUN_BRANCH` (as it keeps `BOSUN_HARNESS`), so the install that
  stopped there goes on following the branch. When `init` starts the windows (the wizard's last question), it starts
  them without what `get.sh` handed it and without the settings it wrote into `bosun.env` from the answers
  (`curl ... | BOSUN_HARNESS=codex sh`'s among them), which the tmux server would otherwise keep, beating
  `bosun.env`, until it ends.
- **An install `init` has set up** (its `install.sh` linked `~/.local/bin/bosun` to it, as its last step,
  after the launchd jobs and the wake, so an install cut short is not taken for one set up):
  - a link to a version: it fetches nothing, and runs the install's own `bosun update`, with `--yes` when
    unattended, so the install's channel decides what it moves to (the newest release, or on `main` the
    head of its branch) and a re-run never moves an install off its channel.
- **An install `init` never finished** (it stopped at what bosun needs, at a question, or part way
  through carrying out the plan, at the launchd jobs or at `sudo` for the wake): `init` again, from the
  version there, as before; the same answers change nothing it already did. Only `bosun update` switches
  versions. Two `init` runs at once are refused: the second says one is running, and changes nothing.

## The look

One look from the install line to its last word, as Homebrew and bun print theirs (mockup (a), accepted
2026-12-04):

```text
bosun · turn your coding agents into proactive teammates
==> Getting bosun v2026.12.4, the newest release
    into ~/.local/share/bosun-versions, with ~/.local/share/bosun a link to the version in use
==> Checking what bosun needs · on macOS
    ✓ git
    ! Claude Code: first-run screens not done
    ✗ missing: tmux
==> What to do next
    1. brew install tmux
```

Then the questions, each headed `bosun setup · step N of M` with a bar of how far they have come, the plan
(`==> The plan · nothing has changed yet`, its summary's names dimmed in a column), `==> Setting up` (a ✓ line
per file written and per step `install.sh` took), `==> Checking it works · bosun doctor` over doctor's own
lines, which keep their look, `==> Starting bosun` when you said yes, and the last word in bold green: "bosun is
set up and running." (or "bosun is set up.", with `bosun start` first) over a table of the commands to know.

- **One vocabulary, three copies.** `lib/term_look.py` for `bosun init`, `lib/look.sh` for `lib/preflight.sh`
  and `install.sh`, and `get.sh`'s own, since it runs before any of bosun is there. `tests/unit/test_term_look.py`
  holds the three to the same output, in colour and without, UTF-8 or not.
- **Each line keeps what it says.** The check's marks keep a word for what is wrong (`missing:`, `outdated:`),
  and a step of yours (!) is told from one that only says (-) by its mark, as "to do" was from "later".
  `bosun update` reads the check's lines for its blockers (`update_facts.preflight_blockers`), and leaves the
  mark out as it left the label.
- **80 columns, Terminal.app's default.** The wizard's text and the plan break at 78 columns, between words,
  through one helper (`init_plan.wrap`), and a paragraph never ends on a word alone: it breaks a little earlier,
  in as many lines. A command of the plan's stays whole, for copying, with what it does under it when both do not
  fit one line. `get.sh` cannot wrap, so its opening lines are fixed at 78 or fewer
  (`tests/unit/test_init_wizard.py` and `test_get_sh.py` hold both to it).
- **Colour only for a person at a terminal** ([no-color.org](https://no-color.org): `NO_COLOR`, `TERM=dumb`, not
  a terminal). `bosun init` shows `install.sh` and doctor through a pipe, so it passes `BOSUN_COLOR=1` to them
  when its own output is a terminal; `NO_COLOR` still wins. The sh copies decide it once, as they are sourced,
  since inside a `$(...)` their output is a pipe.
- **ASCII marks where the locale is not UTF-8:** ✓ becomes `+`, ✗ `x`, · `-`, the bar `=`; everything else (a
  repo's path, the Mac's name) is shown as it is, and what a stream cannot encode becomes `?`, never an error.
- **What stays as it was:** what the shared functions of `lib/common.sh` say (the wake, the jobs' reload), the
  log file's lines (`install.sh` writes each of its own lines there too), `bosun doctor`'s own look, and the
  refusals (`die`'s `ERROR:` line).

## What it recommends

On a first run your own history beats a generic default. A re-run starts from your config instead: the
windows `sessions.yml` lists, and the connectors `BOSUN_ORCHESTRATOR_CONNECTORS` names (`all` as one line,
ticked, which ticking a server unticks; a name `claude mcp list` no longer shows kept, marked not found, and
a URL pattern, which it never shows, marked as one). A `bosun.env` from before that key (it does not set
it) is an orchestrator that had every connector: the recommendation is `all`, what `bosun update` writes
for it, and the plan says why.

| Answer | From |
|---|---|
| Repos | Ticked: the one you typed the most prompts in over 30 days, in Claude Code and Codex. Worktrees count for their main checkout; scripted runs (`claude -p`) do not count. With no history at all, the newest git repo in the usual folders. Each shows its count as "you typed N prompts here in the last 30 days". The others found are listed, unticked, up to the screen's nine: one window is a guess worth making, more are your choice. |
| Orchestrator's connectors | None: which servers are work tools cannot be told from their names, and a list of names to guess by would be wrong for someone. The question lists what `claude mcp list` shows (with claude.ai's connectors), and is asked only when it shows some or the config names some. A re-run on a `bosun.env` without the key: `all`, as above. |
| Days | Weekdays you worked on at least 60% of since your first prompt. |
| Hours | Half an hour before your median first prompt, to after your median last one, at least 4 hours. Work before 04:00 belongs to the day before. With under 5 active days: 08:00 to 20:00, Monday to Friday. |
| Features | Events, approvals, learning and the ontology in the agents' hands (`knowledge`, `BOSUN_KNOWLEDGE_ENABLED`) on. The Slack watcher only if the Slack plugin is installed. |
| Update channel | Never asked. What your config says (so that a re-run never flips a channel set by hand, also from a window that inherited `BOSUN_INIT_CHANNEL` from the `get.sh` that started it), else what `BOSUN_INIT_CHANNEL` in the environment says (`get.sh` sets it to `main` when `BOSUN_BRANCH` was given), else the releases. A `bosun.env` from before the key follows `main`, as `bosun update` writes it, so a re-run changes nothing unasked. It is the `update_channel` answer, written as `BOSUN_UPDATE_CHANNEL`. |
| Agent | Only asked once Codex is installed and logged in: what `BOSUN_HARNESS` asks for, else your config, else Codex if you typed more prompts there, else Claude Code. |
| Model | The agent's own default, offered first ("Claude Code's default", showing what `/model` and `/effort` last saved in `~/.claude/settings.json`, read through `claude_state.saved_model`), then `opus` and `sonnet`, and a model set by hand stays on offer. The default is the empty answer, written as empty `BOSUN_MODEL`, `BOSUN_ORCHESTRATOR_MODEL`, `BOSUN_EFFORT` and `BOSUN_ORCHESTRATOR_EFFORT`, so the windows start as your own sessions do, and a `/model` or `/effort` in your own sessions moves them too; learning's headless run never follows it and keeps `BOSUN_LEARN_MODEL="opus"`. A named model writes the default effort (`medium`) with it. A re-run recommends what `BOSUN_MODEL` says (empty too), and an install from before the key `opus`, its default, which `lib/common.sh` keeps, so an install from before changes nothing. On Codex this is for the orchestrator, and repo sessions use `BOSUN_CODEX_MODEL`. |
| Advisor | Empty: Claude Code's own `/advisor` choice, or what `BOSUN_ADVISOR_MODEL` says. Sets `BOSUN_ADVISOR_MODEL`. The plan also says where the effort policy is (`orchestrator/effort.md`) and that `~/.config/bosun/effort.md` replaces it. |
| Repo mask | The GitHub owners of the ticked repos, so the recommendation's is its one repo's owner, and unticking a repo narrows it. With none ticked, the owners of the repos you use (20 or more prompts, at most 6; else the 3 with the most; else up to 3 found), so that unticking never makes it empty, which would mean every repo. |
| Orchestrator folder | The folder the same repos share, never your home folder. |
| AWS SSO | The profile, if there is exactly one; with more, the choice is yours. |
| Wake | Yes, unless `pmset` already has a repeating event that bosun did not set: it keeps only one, and it is not ours to replace by default. A re-run recommends what `BOSUN_WAKE` says (an install from before the key: yes). Written as `BOSUN_WAKE`, `1` or `0`: with `0` the wake is not bosun's to set (said no to, or another app's left), so `install.sh` prints no `sudo pmset` line and `bosun doctor` says so in a line instead of failing. A no on a re-run where `pmset` has bosun's own wake for the schedule `bosun.env` has, and no other repeating event, cancels it: a plan step, `sudo pmset repeat cancel`, as `bosun uninstall` runs it when the wake is bosun's alone (`install.sh --cancel-wake "<event>"`, with the event as pmset prints it, judged against the schedule `bosun.env` had when init started, so a no that also moves the start still cancels the old wake: it cancels only while pmset's repeating events are exactly that event, and refuses, saying why, otherwise; without a terminal the plan prints it for you to run). A sudo that is declined is a warning, never a failed init. Doctor and `bosun settings` ask the same question of whose the wake is (`settings.py wake-owner`), and a wake at bosun's time with `BOSUN_WAKE=0` is a leftover, to cancel, never to move. |
| Menu bar app and start at login | One question with three answers ("Add bosun to the menu bar, and start it when you log in?", after the wake question; the `menu_app` and `start_at_login` answers): `y` shows bosun in the menu bar and starts it during your hours (`BOSUN_START_AT_LOGIN=1`), `m` the menu bar only (`BOSUN_START_AT_LOGIN=0`: it starts at the morning time, or on Start), `n` no app, after which the start alone is asked ("Start bosun when you log in?", yes recommended), as it is when no app can be installed, since the start works without the app. A re-run recommends what `BOSUN_MENU_APP` and `BOSUN_START_AT_LOGIN` say (an install from before the key says no). The menu bar part: yes on a first run, but only while `app/publisher.json` has a valid `team_id` (read with `lib/app_release.py`'s own reading and check): with no signed build to install the app is not offered, the question is not asked, `menu_app` is no and the plan says why in a line. Unattended, no, since it opens an app at login and someone should say yes. A re-run goes by `BOSUN_MENU_APP` in the config, so an install without the app stays without. `BOSUN_MENU_APP` is written `1` or `0`; `BOSUN_CONSOLE_ALWAYS` (the app's Open Console needs the console's job) follows it when the answer changes (to `1` or `0`) and stays as it is while the answer does not, so a hand-set value survives re-runs, and turning the app off turns the console job off. After `install.sh`, `bosun app install` (`bosun app update` where the app is already in `~/Applications`, and the plan says which, so a re-run never relaunches an app in use), then `bosun app login on` (which does nothing when the job is there, unchanged and loaded). A refused install (no network, say) is one line, with how to add the app later: `bosun.env` goes back to `BOSUN_MENU_APP="0"` and `BOSUN_CONSOLE_ALWAYS` to the value it had before the run (so a hand-set `1` survives; `0` on a first run), the jobs are reloaded to follow it (a reload that fails is one line saying so; `install.sh`, run again, does it), init is the only writer of `bosun.env` (`bosun app` never writes it), and init still succeeds. Answering No where the app is installed leaves it there: the plan says `bosun app remove` takes it away. |
| This Mac's name on the phone, and its fixed id | The name is asked last ("What should the phone call this Mac?": Return keeps the name shown, `c` types another, and with a name set `n` takes it away, so the phone shows the id; the `mac_name` answer, `BOSUN_MAC_NAME`): the recommendation is the Mac's `ComputerName` (`scutil --get ComputerName`), cut to 40 code points, stripped of white space at both ends, `|` replaced by `-`, and empty if that is still no name; a re-run recommends what `BOSUN_MAC_NAME` says. A name must be at most 40 code points with no `|`, no control character and no white space at either end: neither the wizard nor `bosun settings set` ever cuts a name it accepted. The id (the `deployment` answer, `BOSUN_DEPLOYMENT`) is never asked and is not a setting: it is fixed once, on a new install, as `init_plan.deployment_from(LocalHostName)` (lower-cased, cut to 40 characters so that a long host name keeps an id of its own, `default` when `phone_ids.valid_deployment` refuses it), because the phone files its records under it. A re-run keeps the one `bosun.env` has, and an install from before it stays without one until `bosun phone relay on` writes it with the same function. |

It only reads where and when prompts were typed, never what they say.

## What it never does

- **Overwrite what is yours.** `bosun.env` is merged: the settings it manages change, every other
  line stays, and the old file is kept as `bosun.env.pre-init-<time>` (a first run, which found none, keeps no copy of
  the file it wrote itself, also when a refused app install writes it back). Settings that follow from an
  answer (the orchestrator's model, the efforts, the learning time) only move when that answer does, so one you
  set apart from it stays yours. A `sessions.yml` that lists other windows needs `--force`, also with
  a backup (one that lists none does not: there is nothing to lose; one that cannot be read does).
  `setup.sh` is code: once it exists it is never changed.
- **Grant what nobody chose.** `bosun init --recommended --unattended` on a first run (no `bosun.env`) is
  the recommendation without repo windows (unless a `sessions.yml` already lists some), without
  connectors for the orchestrator and without the menu bar app, which would open an app at login. It keeps
  the start at login (`BOSUN_START_AT_LOGIN=1`), which opens nothing: bosun starting during your hours is
  what an unattended install is for. Its last line says what that set up, from the answers carried out:
  `No repo windows or connectors were set up, since nobody chose them: run bosun init to add them.`, or
  the windows a `sessions.yml` already listed, by name. On a re-run it is `--recommended`. `get.sh
  --unattended` asks for it with `BOSUN_INIT_UNATTENDED=1` and `init --recommended`, the way it hands over
  `BOSUN_RERUN`: an install it never finished may be an older bosun, which ignores the variable and takes
  the recommended setup, where a flag it does not know would stop it. A script that wants windows names
  them with `--answers`.
- **Change your setup on a re-run.** A re-run goes by your config and bosun's defaults, not by your
  history: a switch `bosun.env` leaves out stays off. To change something, answer it.
- **Use `sudo` quietly.** One command, `pmset repeat`, named in the plan with its reason, and only
  when the wake is not already set for this schedule. Without a terminal to ask for a password, it
  prints the line for you to run.
- **Print your config.** `--detect` says which settings exist, not what they say: people paste its
  output into issues, and `bosun.env` can hold a webhook.
- **Replace another repeating wake,** or start anything before the plan has been shown.

On Claude Code it asks how repo sessions handle permissions, and recommends its auto mode: a safety check
reviews each action, and there is no warning to accept before the first start. If auto mode blocks
several actions in a row the session waits at a prompt, and the watchdog says so. The other answer,
`--dangerously-skip-permissions`, has no checks at all, and its warning has to be accepted once by
hand: its cursor starts on "No, exit", so a window nobody is watching stops there.

## What it needs first

`bosun init` does not install anything for you. It used to offer to, and that made it the one piece of
this that had to know every OS's package manager, and it could still not do the parts that need a
person: logging in, and the screens Claude Code shows the first time. So it finds out what is missing,
says all of it at once, with the line to run or the page to go to, and exits. You do those, and run the
same line again.

`lib/preflight.sh` does this in layers, so that another OS or agent is one more file, not a change to
the flow:

1. **The OS picks a platform profile**, `lib/platforms/<os>.sh`: its package manager, the line that
   installs from it, how a tool's package is named, what to say when any of that is missing, and whether
   the login keychain is locked for this session (a session over ssh starts with it locked, which makes
   Claude Code read as logged out).
2. **Each agent in use picks a harness profile**, `lib/harnesses/<harness>.sh`: how to tell it is installed,
   new enough, logged in, and past whatever it asks a person the first time (for Claude Code, its
   first-run screens; Claude in Chrome's screen, which windows started with `--chrome` stopped at on the Claude Code of
   2026-11-14 and the one of 2026-11-15 no longer shows, is only said, never a step). Those are Claude Code for
   the orchestrator, `BOSUN_HARNESS`, and the `harness:` of any window.
3. **The flow** in `lib/preflight.sh` knows neither. It checks everything and prints a list, then
   numbered next steps. Exit status 0 means all there, 1 something to do, 2 no profile for this OS or
   harness.

It is plain `sh` because it runs before Python 3.13 is known to be there, and the harness's checks that
need Python wait until it is. `bosun init` and `bosun doctor` both start with it, so `doctor` cannot say
"all checks passed" over a machine that would stall on its first morning.

**To add an OS:** add `lib/platforms/<os>.sh` with the same functions as `macos.sh`, map its `uname -s`
in `load_profiles`, and let `get.sh`'s `check_os` through. `tests/unit/test_preflight.py` checks that a
profile has them all. That covers this check only. What else assumes macOS: `install.sh` and the
launchd templates, the jobs `bosun update` reloads and unloads (`reload_changed_jobs` and `unload_jobs` in
`lib/common.sh`), `lib/uninstall_macos.py`, `pmset` and the wake,
`caffeinate` in the keep-awake, `osascript` for alerts, `dscl`, `date -j` and `lsof`'s flags.

**To add an agent:** see [Agents](harnesses.md#adding-another). There are two so far, and a profile is
only the first step.

**A window can still stop at a screen nobody knew about.** So the watchdog's `stalled-start` check does
not look at the screen: an agent that has run for five minutes without writing its session record has
not reached a session. It alerts and leaves the answer to you. bosun never answers these screens with a
keypress, since several of them default to exit, and a key sent to a screen it misread can agree to
something nobody saw.

## Testing

`bosun init` changes a real machine, so it is tested where it cannot harm one.

| Layer | What it proves | How |
|---|---|---|
| Unit tests | Recommendations, merging, quoting, refusals | `tests/unit/test_init_plan.py`, `test_init.py` |
| Smoke suite | The real command on macOS: plists through the real `plutil`, config that loads | `tests/smoke.sh`, in CI on macOS |
| Docker sandbox | A new user's first day from nothing, through a real terminal, with no network | `tests/sandbox.sh` |
| Real Mac | The real installer, launchd jobs that really fire, `pmset`, `plutil` | `tests/sandbox.sh mac`, and a GitHub macOS runner in CI |
| Real Mac, the wizard | Every question of `bosun init`, walked one at a time in a real terminal from the piped installer, then what the answers set up | `tests/sandbox.sh mac run --only wizard` (with pictures of Terminal.app), and the runner |
| Real hardware | A real sleep and a real wake | `bosun wake-test` |

Docker on a Mac runs Linux, so `tests/sandbox/macos/` holds stand-ins that record what they are asked
and keep the state `bosun doctor` reads. A macOS guest cannot sleep, so only real hardware proves a wake.
How to choose and set them up: [docs/development.md](../development.md#which-sandbox-for-what).

On Codex the same first day runs in the Docker sandbox on a stand-in (`the_first_day_on_codex`), and for
real with `tests/sandbox.sh mac live codex`.

Taking it all off again has a note of its own: [uninstall.md](uninstall.md).

## What comes next

- Morning scenarios on a real Mac: "Monday 08:00, tmux survived, one window at a prompt, the login
  expired".
- A Homebrew tap, once there are releases to pin it to.
