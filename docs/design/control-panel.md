# Design note: the menu bar app as a control panel, and starting at login

bosun.app ([the menu bar app](menu-bar.md)) shows bosun's state and runs a few actions. This turns it into what the
person who runs bosun reaches for whatever the hour: a control panel that is there from login, apart from bosun's
session (the orchestrator, the windows, the check-ins), which keeps to the schedule. It adds starting bosun at
login, a separate Stop and Quit, and a Settings window. Status: approved 2026-11-14, with the person's answers of
the same day; built ([plan](../plans/control-panel.md)), bosun.app 0.1.3, and run in the Mac VM (`tests/sandbox.sh
mac app`); what changed while building is [at the end](#changes-while-building). (Builder's call in the plan: Open
at Login moves from the menu into Settings → General, beside starting at login, so it lives in one place.)

## Why

On the first installs on a fresh Mac (the Mac VM, 2026-11-14):

- **Open at Login opens only the icon.** bosun itself starts from the morning job at the start time
  (`templates/launchd.plist`). A Mac that starts, or a person who logs in, after that time on a working day gets no
  bosun until the next morning, unless they click Start.
- **The panel and the session are one in the menu.** Quit stops bosun and takes the icon away, unless "Keep bosun
  in the menu bar" is ticked; outside the hours the icon says "resting until 08:00" without saying it is the
  schedule, or when the next start is.
- **Settings are in three places**: `bosun.env` (written only by `bosun init`), the wizard, and the menu's Open at
  Login. Nothing in the app shows the schedule, or the update channel, or changes them.
- **What a start outside the hours does is not one rule**: the check-ins ignore `BOSUN_DAYS` and the hours, while
  the Slack watcher, learning and the watchdog's alerts keep to them (the person asked to settle this after
  testing; this note does).

Comparable apps: Docker Desktop's Settings → General has "Start Docker Desktop when you sign in" (off by default);
OrbStack and Tailscale have a start-at-login item; Apple's guidelines put app-level settings behind a "Settings…"
item (⌘,), in a window titled "<App> Settings", with panes only when there are several.

## The person's answers (2026-11-14)

- Starting at login: yes, a setting, and in the setup wizard.
- A Settings window reached from the menu bar.
- The menu bar icon shows from login whatever the schedule, as a panel to reach the console, the logs, the
  actions and the settings; the status says when it is outside the hours. "There's some independence there, and
  there's some value in being able to see the menu bar even when it's off hours."
- With the recommendations taken: automatic starts follow the schedule; the Settings window starts with General
  and Schedule; starting at login is on by default for a new setup.

## Goals

- **Two layers, named apart.** The app is the panel: from login, any hour, until you quit it. The session is the
  worker: it follows the schedule on its own, and you start or stop it from the panel at any time.
- **Start bosun when you log in, during your hours**: on a scheduled day, between `BOSUN_START_TIME` and
  `BOSUN_AWAKE_UNTIL`, unless bosun runs already, you quit it with the morning paused, or you stopped it today.
- **The schedule in the status**: whether it is your hours, and when the next automatic start is.
- **Stop and Quit apart**: Stop ends the session and leaves the panel; Quit closes the panel, and leaves the
  session running unless you choose otherwise.
- **A Settings window** (General, Schedule) that changes settings through bosun's own command, never by writing
  `bosun.env` itself.
- **One rule for a start outside the hours.**

## Non-goals

- Editing the windows (repos), connectors, agents, models or permissions in the Settings window. The wizard does
  that, starting from your config; Settings opens it in Terminal.
- Notifications from the app; a login item through `SMAppService` (bosun's jobs are its own launchd plists, as the
  menu bar note decided).
- Changing the wake schedule without an administrator: `pmset` needs `sudo`, so a Settings change that moves the
  wake says so and opens Terminal for it.

## Anti-goals

- **An automatic start you did not expect.** A start at login never overrides a Quit that paused the morning, a
  Stop earlier the same day, or the hours. A reload of bosun's jobs (an install, `bosun update`) must never start a
  session that you stopped.
- **The app writing configuration.** `bosun init` is the only writer of `bosun.env`; the app asks bosun.
- **A Settings window that disagrees with `bosun.env`** or with the wizard: it shows what bosun reads, and a value
  it cannot show is shown as such, not as a default.

## Decided

### The schedule rule

- **Automatic starts follow the schedule**: the morning job at its time, and a start at login, only on a
  scheduled day within the hours.
- **A start you make always starts**: Start in the menu, opening bosun.app by hand when it is stopped (as today),
  `bosun start`, `bosun morning --now`.
- **The work follows the session** (the person's choice, 2026-11-14, of two): while the session runs, its
  check-ins, events and the Slack watcher (when on) run, whatever the hour: a session you started on a weekend, and
  the everyday evening, since a morning session runs on past `BOSUN_AWAKE_UNTIL` (only the keep-awake ends). The
  clock decides only the automatic starts, the keep-awake's end, the watchdog's holding of alerts, learning's time,
  and the status's "outside your hours". One rule, no marker of how the session started; the check-ins already work
  this way, and the Slack watcher follows (it stopped at `BOSUN_AWAKE_UNTIL`). The other way, the work following the
  clock (a running session quiet outside the hours), was not taken. The clock still sets the watcher's pace
  (2026-11-15, after its first night spent the day's budget): every `BOSUN_SLACK_WATCH_MINUTES` (15) in the hours,
  every `BOSUN_SLACK_WATCH_MINUTES_OUTSIDE_HOURS` (120) outside them, a setting in `bosun.env`.
- The status says it by the clock: "Running outside your hours".

### Start at login

- **Setting**: `BOSUN_START_AT_LOGIN` (`1` or `0`). The wizard's recommendation for a new setup is `1`. For an
  install that predates it the update keeps what it did, `0`, through `CONFIG_ADDED` (`lib/migrations.py`), with a
  note in the update's plan and summary that it is there to turn on.
- **Who starts it**: bosun, not the app, so that it works without bosun.app and launchd is the parent of what it
  starts (the menu bar note's rule). A launchd agent like bosun's others (its own template and label helper, in
  `job_labels`, rendered and reloaded by `lib/common.sh`, in uninstall's tables), which runs at login and does what
  the morning run does for `--now`, behind the checks above.
- **Only at login**: launchd also runs a job at load when an install or `bosun update` reloads it. The job tells a
  login from a reload (by the login session's time, or a marker the reload leaves; the builder chooses) and does
  nothing on a reload. With the "stopped today" and quit checks, a reload during the day never brings back a
  session you stopped.
- **The app at login** (`--at-login`) still only shows the icon, as now: starting is the job's.
- **What it says**: one line in the day's log (`login-<date>.log` or the morning log; the builder chooses): that it
  started, or why not (outside your hours, not a scheduled day, quit with the morning paused, stopped today,
  running already, the setting off).

### The status: the schedule

- `bosun status --json` gains (the contract only grows) the schedule's state: whether now is within the hours, and
  the next automatic start (the morning job's next run, or null when there is none).
- The status line, by situation:

  | Situation | Dot | Line |
  |---|---|---|
  | Your hours, running | green | Running · 3 windows open |
  | Outside your hours, not running | grey | Resting outside your hours until Mon 08:00 |
  | Outside your hours, Start bosun now pressed, the morning run setting up | green | bosun is starting (the morning run), with no Start: `starting` in the status (bosun.app 0.1.4) |
  | Outside your hours, started by you | green | Running outside your hours |
  | Your hours, you quit or stopped it today | grey | Stopped · you quit at 18:40 (as now) |
  | Your hours, not running and nobody stopped it (a missed start, a crash) | red | as now: the watchdog's gate (`session_gate_kind`), so the menu, the console and the watchdog agree |
  | A problem | yellow / red | as now |

- In the menu, Start is "Start bosun" in your hours and "Start bosun now" outside them, with the next automatic
  start in its line.

### Stop and Quit

- **Stop bosun…** (when the session runs): today's quit flow for the session (what to do with busy agents, pausing
  the next automatic start, letting the Mac sleep), and the app stays, with the grey stopped status.
- **Quit bosun.app** (always): closes the panel. When the session runs it asks: Leave bosun running (the default),
  Stop bosun and quit, or Cancel. When it does not run, it quits at once.
- The "Keep bosun in the menu bar" box goes, since Stop is that.
- Reopening the app (Finder, Spotlight): as now (it starts bosun only when bosun is stopped and you opened it by
  hand). The panel's Open at Login is what brings it back at login.

### The Settings window

- **"Settings…" with ⌘,** in the menu, a window titled "bosun Settings", one at a time, with two panes:
  - **General**: Open bosun.app at login (today's toggle, `bosun app login on|off`; from 0.1.4, until `bosun app
    status` has answered it is unknown, never off: "unknown", a line saying bosun could not tell, and Turn On and
    Turn Off, each idempotent, in place of a switch drawn off; `bosun app status`'s `login` stays a bool, and a
    later read that fails keeps what was known); Start bosun when you log in,
    during your hours (`BOSUN_START_AT_LOGIN`); updates from: releases or main (`BOSUN_UPDATE_CHANNEL`); and
    buttons: Change windows and connectors… (opens Terminal with `bosun init`), Open Config Folder, Show Logs.
  - **Schedule**: the days (`BOSUN_DAYS`), the start time (`BOSUN_START_TIME`) and until when the Mac is kept awake
    (`BOSUN_AWAKE_UNTIL`), with a line that says it back ("bosun starts at 08:00 on weekdays, and lets the Mac sleep
    after 20:00"). A change that moves the wake (the days or the start time, while bosun sets a wake) runs `bosun
    settings set` in Terminal, which asks for an administrator first (`pmset` needs `sudo`) and writes nothing if
    that is cancelled or fails: `bosun.env`, the morning job and the wake stay as they were, together. As `bosun
    init` does, it does not replace another app's repeating wake unless told to (`pmset` keeps one), and says so; a
    wake is bosun's only when its type, time and days, as `pmset -g sched` prints them, are exactly the ones bosun
    sets (`init_plan.is_our_wake`; days pmset prints only as "Some days" count by the minute alone). A
    change of `BOSUN_AWAKE_UNTIL` moves a running keep-awake's end too. The rest applies at once (bosun's jobs
    reloaded).
- **Through bosun**: `bosun settings get --json` (each settable key: its value, its default, whether `bosun.env`
  sets it, what it means; a `contract` number, as `status --json` has) and `bosun settings set <KEY>=<value>...`,
  which checks each value as the wizard does and writes `bosun.env` through `bosun init`'s writer (a backup, the
  file's order and comments kept), then does what the key needs (reload the jobs, `bosun app login`). A key it
  does not offer is refused. The app is a view over these two commands; the CLI is usable without it.
- Values the window cannot show (a `bosun.env` that cannot be read, a key set to something it does not know) are
  shown as such, with the wizard as the way to fix them.

### The wake without a password

Decided 2026-12-13 (task:2026-12-13/1xsmb9, the owner's choice: a passwordless wake helper, set up once). The phone
and the app run `bosun settings set` with no terminal, so a change of the days or the start time, which moves the
Mac's repeating wake (`pmset`, root's), was refused there, and the phone could change only the until.

- **The helper**: `templates/bosun-wake`, installed as `/Library/PrivilegedHelperTools/bosun-wake` (root:wheel,
  0755; macOS's folder for root's helpers, never Homebrew's, where `/usr/local` subfolders may be the user's; a new
  Mac has none until an app installs a helper, so `allow-wake` makes it, root's and 0755, as the VM showed). A
  POSIX `sh` script with its own `PATH` and `LC_ALL`, no environment knobs, `pmset` by its full path, that runs only
  `/usr/bin/pmset repeat wakeorpoweron <days> <HH:MM:00>`: the days one to seven of `MTWRFSU`, each once; the time
  24-hour with `:00`, as `wake_args_for` makes it; nothing more on the line (pmset takes a second event after the
  first, which the helper never passes on). No `cancel`: cancelling (uninstall, `BOSUN_WAKE=0`) is done at a
  terminal with the password. `--check` validates and says the command, running nothing; the real form refuses
  anyone but root, so tests never reach `pmset`.
- **The rule**: `/etc/sudoers.d/bosun-wake` (root, 0440): `#<uid> ALL=(root) NOPASSWD: <helper>`, the user by id,
  the helper by its full path with no arguments (sudo then passes any, and the helper checks them). Written by root
  beside its place under a name with a dot (sudoers skips those), from an argument, never a file the user could swap,
  checked with `visudo -cf`, then renamed in. The helper is placed first and removed last, so the rule never names a
  missing file.
- **Set up once**: `bosun settings allow-wake`, in Terminal (refused with no terminal and as root). It checks first
  that every folder up to `/` is root's and not writable by group or others (`lib/wake_helper.py safe`; a link must
  be root's and so must where it leads), asks for the password once (`sudo -v`), installs both with one `sudo /bin/sh
  -c`, checks the two files the same way, forgets the password (`sudo -k`) and checks that `sudo -n` runs the
  helper's `--check`. Already in place and this bosun's: said and left. `--off` removes both. `bosun uninstall`
  removes both (`uninstall_plan`'s `wake-rule` and `wake-helper` steps, `sudo rm -f`).
- **Used by**: `wake_helper_allowed` (`lib/common.sh`): the helper is there and `sudo -n <helper> --check <days>
  <time>` passes, for the values about to be set, run for real since `sudo -n -l` says yes to any allowed command
  once any rule has `NOPASSWD` (sudoers' `listpw`). `settings set` decides before it writes: through the helper; else
  at a terminal the password (`sudo -v`, then `sudo pmset`); else refused, naming `allow-wake`. `set_wake` with no
  mode makes the same choice. `bosun phone report` reports the wake as locked unless the probe passes for the
  configured values; `allow-wake` drops the phone's cached answer.
- **`bosun doctor`**: a line when bosun sets the wake or the files are there: set up; only with the password (no
  helper); half set up; an older bosun's helper (run `allow-wake` again); not safe (a file or folder someone other
  than root could change: fail); sudo still asks (a later rule asks for the password).
- **What it allows**: any process running as the user can move or replace the Mac's one repeating wake, to any days
  and minute, with no password; pmset keeps one repeating wake, so it may replace another app's. Nothing else runs as
  root. Setting it up trusts the bosun install that runs it, as every password-typed bosun `sudo` already does.
  `SECURITY.md` names it.
- **Tests**: `BOSUN_TEST_WAKE_ROOT` (TEST ONLY; `bosun doctor` warns while it is set) puts both files under a test's
  folder, with the user as their expected owner. The unit tests run the helper's `--check` (`test_wake_helper.py`);
  the smoke suite's settings section runs `allow-wake` through a pty with stand-in `sudo` and `visudo`; the Mac VM's
  `run` part `wake-helper` sets it up for real and moves the wake through it, and its uninstall checks both are gone.
- **Left open**: the app's Save still opens Terminal for a change that moves the wake (now with no password once the
  helper is there); letting it run `settings set` itself is a later change of the app. A second macOS user running
  `allow-wake` replaces the rule with one for themselves.

### The wizard

- Two settings (`Answers` gains `start_at_login` beside the menu app's answer), asked as one question with three
  answers when the app can be installed, since they interact:
  1. Show bosun in the menu bar and start it during your hours (recommended): the app, Open at Login, and
     `BOSUN_START_AT_LOGIN=1`
  2. Show bosun in the menu bar only (it starts at the morning time, or when you click Start): the app and Open at
     Login, as today's yes
  3. No menu bar app
- After answer 3, or when no app can be installed (no release), the wizard asks the start alone: start bosun when
  you log in, during your hours (recommended yes), since it works without the app. A re-run of `bosun init`
  recommends what `bosun.env` and the installed app say.

## Where it goes

- **CLI**: `lib/menu_status.py` (the schedule fields and lines), `lib/awake.py` (the next start), a new
  `lib/settings.py` with `libexec/bosun-settings` (get and set; the table of settable keys), the login job (template,
  label helper, `reload_changed_jobs`, uninstall's tables), the morning run's at-login path, `lib/init_plan.py` and
  `lib/init_wizard.py` (the question), `lib/migrations.py` (`CONFIG_ADDED`), `examples/generic/bosun.env`.
- **App**: `BosunMenuCore` (the menu's states and items, the Stop and Quit flows, the Settings model over `settings
  get/set`), `BosunMenu` (the Settings window), a new app version.
- **Docs**: `docs/setup.md` (the wizard, the settings, the menu), `docs/commands.md` (`bosun settings`),
  `docs/design/menu-bar.md` (a pointer here, and the non-goal it lifts), `docs/design/init.md` (the question).

## Testing

- Unit tests: the schedule fields and lines; `settings get/set` (the table, refusals, the writer, the keys' side
  effects, a `bosun.env` that cannot be read); the login job's decision for each case (in hours, outside, not a
  scheduled day, quit paused, stopped today, running, the setting off, a reload); the wizard's question; the app's
  states, Stop and Quit flows and the Settings model.
- Smoke: `bosun settings` round trips in the hermetic HOME; the login job's plist renders and loads with the fakes.
- The Mac VM (`tests/sandbox.sh mac app`): a restart in hours starts bosun, outside the hours (made so by moving
  the hours, without a restart: "Changes while building") it shows "Resting" with the next start, a Stop leaves the panel, Quit leaves bosun running, a Settings change of the start time moves
  the morning job, and a reload of the jobs after a Stop starts nothing.

## Left to the builder

- How the login job tells a login from a reload.
- Where its line is logged.
- The Settings window's layout within Apple's conventions, and whether it is SwiftUI in an AppKit app or AppKit.
- The exact wording of the lines, keeping the table's sense.

## Changes while building

The builder's calls on what the note left open, and the rulings made while building (2026-11-14):

- **The login job tells a login from a reload by a marker**: reloading bosun's jobs (`reload_job` in
  `lib/common.sh`) leaves `login-reload` in the state folder before it loads the login job, and a run that finds
  one younger than two minutes is a reload, and starts nothing; the run removes it, whatever it decides. Its line
  goes in the day's morning log ("starting bosun: you logged in during your hours", or "not starting: <why>"); a
  skip writes no run header, so the watchdog does not count it as a morning run, and a start is the scheduled run
  with `trigger=login`. A login run while the morning or the `.now` job's run is going counts as running already.
- **The grey dot is the app's**: resting keeps the status level `ok` (the contract's levels mean what they meant),
  and the app draws the dot grey when the level is `ok`, the hours say outside, no window is open and the status
  does not say `starting` (a morning run setting bosun up, after Start bosun now, which also offers no Start: from
  0.1.4; 0.1.3 drew it grey with a second Start); a warning or an error keeps its colour. `schedule.next_start` is the next start after now, so in your hours it is tomorrow's.
- **Opening bosun.app by hand does not start a resting bosun** (all well or a warning, outside your hours): the
  schedule decides the automatic starts, and Start bosun now is one click; it still starts a stopped bosun, or a
  red one with no window open, as before.
- **The watchdog's stall check of the Slack watcher follows the session**, as the watcher does: it is no longer
  gated on the awake window (its alerts are still held outside it).
- **`settings get` on a `bosun.env` that cannot be read** gives every value as null and not valid (with its
  default beside it), never the default as the value; the Settings window shows those as values it cannot show.
- **A Save that moves bosun's wake** goes to Terminal (`bosun settings set` there asks for the password, `sudo -v`,
  and writes nothing when that fails); the window says to finish it there, and shows what bosun read before.
  Without a terminal to ask in, `settings set` moves the wake only through the wake helper (below); it refuses
  otherwise, naming `bosun settings allow-wake`. (It asked `sudo -n -l` about the exact `pmset` command before,
  which only a rule for those very arguments passed, and which says yes, sudoers' `listpw`, to a command that still
  needs the password once any of your rules has `NOPASSWD`.) A failed `pmset` or reload puts `bosun.env` back from
  the backup the writer made.
- **A moved keep-awake outlives a Save that timed out.** The new `caffeinate` that `settings set` starts when
  `BOSUN_AWAKE_UNTIL` moves (`hold_keep_awake` in `lib/common.sh`, as the morning's) gets a process group of its
  own, so the app, which kills the whole process group of a command that runs past its timeout, never ends the
  keep-awake with it and leaves its pid file naming a dead process. It is ended by its recorded pid, as before.
- **The Settings window is SwiftUI in the AppKit app** (`app/Sources/BosunMenu/SettingsWindow.swift`), its state
  and its Schedule draft in the core (`Settings.swift`, `SettingsSchedule.swift`), so a refused Save, a hand-off to
  Terminal and a reopen all show what bosun read, never an unsaved draft. The window reads bosun again each time it
  comes to the front (`AppCoordinator.refreshSettings`): after a hand-off, or when the values are not the ones it
  shows, it shows the new reading and the hand-off's line goes; otherwise the reading stays, so an edit in progress
  survives a switch to another app and back.
- **The Stop flow's words speak of stopping** ("bosun cannot say what stopping would end", "Stopping…", Cancel,
  "Stopping bosun did not finish"), and of quitting only where the app quits too (Quit bosun.app's "Stop bosun and
  Quit…", whose failure is "Quit did not finish").
- **The Mac VM run** sets the clone's time zone so that its local time is about noon, since the restart in the
  hours and the watchdog's held alert depend on the hour; for Resting it moves the hours (a Save of
  `BOSUN_AWAKE_UNTIL` an hour back), not the clock, since launchd most likely keeps the zone it started with until
  the restart, and ran the morning job when the clock passed its time in that zone (inferred: the clone was gone
  and there was no morning log to confirm it).
