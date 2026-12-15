# Design note: bosun.app, a menu bar app

bosun runs as scripts, launchd jobs and a tmux server, and you reach it through a terminal. This adds what a Mac
app has: an icon in the menu bar that says at a glance whether bosun is well, its updates, its console, a Quit
that stops it cleanly, and a bosun.app in Applications that starts it again. Status: approved 2026-11-12, with the person's answers of the same day; part 1 (the commands) built and run on a real Mac in the Tart VM (`tests/sandbox.sh mac run` and `work`; see
the end of this note); part 2 (the app itself, `app/`) is built ([plan](../plans/menu-bar-app.md)) and run in the Mac VM (`tests/sandbox.sh mac app`, the end of this note); its signing and release wait for the publisher's Team ID and Actions secrets (`docs/development.md`, "Releasing bosun.app").
Research: the session report "Shipping bosun as a macOS app" (install channels, the native architecture, how
Ollama, Rogue Amoeba, Docker, OrbStack, Tailscale, Rancher Desktop and Postgres.app behave, and how tools that
ship a CLI and an app keep them in step).

## Why

- **bosun should feel like an app.** Today nothing on screen says bosun is running; you find out it stopped when
  a window goes quiet. Starting it again, updating it and opening its console are commands to remember.
- **Quitting is not supported cleanly.** `bosun stop` ends the windows but leaves the launchd jobs, a keep-awake
  that holds the Mac up until evening, and a morning start that brings everything back tomorrow.
- **It is the step towards distribution.** A signed, notarized app is what a DMG or a Homebrew cask needs later.

## Goals

1. **A menu bar icon** with bosun's knot as a template image, and a menu whose first line is bosun's state: a
   coloured dot and one sentence, with lines under it, each a sentence too, drawn in views of their own at an item's
   colour and size (a disabled item's grey was too faint to read, and an enabled one highlights under the pointer).
   - green "bosun is running" (windows open, how many wait for you, keep-awake until when);
   - yellow "bosun is running, with a warning" (the watchdog is not running: its job is booted out, or its last run is older than three of
     its intervals awake; errors in the last hour, a window that could not start), with a "Show What's Wrong…" item;
   - red "bosun is not running" (it should be: inside its awake hours and not stopped), with "Start bosun" first;
     red "bosun is running, with an error" (windows open, an error-level finding), with "Show What's Wrong…" and no
     Start;
   - grey "bosun is stopped" (you quit it), with "Start bosun" first.
   The icon shows a small dot for a warning, an error or an update ready. Under the actions, the keep-awake for
   today: "Keep Awake Longer" (1, 2 or 4 more hours) or, with none held, "Keep Mac Awake" (for 1, 2 or 4 hours);
   "Let the Mac Sleep Now" while one holds; and "Change Your Hours…", which opens Settings. They run `bosun awake
   longer <minutes>` and `bosun awake sleep`, which never touch the schedule: `longer` holds the keep-awake for what
   is left of it plus the minutes (lib/keep_awake.py), and `bosun morning` leaves a keep-awake that already runs
   longer than its own would, so a Start later that day never cuts it short. The app shows them only when the status
   has `keep_awake` (`{"until": <ISO time>}`, the end as a full time, which `keep_awake_until`'s `HH:MM` cannot say
   past midnight), the field that came with `bosun awake`, and not while bosun is stopped. What the keep-awake is now
   stays bosun's own line ("Keeping your Mac awake: 7 h 35 min left, until 18:00"), never the app's. A choice
   of a time ("Until…") would need a dialog with a text field, which `DialogSpec` does not have: left for later
   (bosun.app 0.1.6).
2. **Updates the way Mac apps do them.** "Check for Updates…" runs bosun's own update check. Its states:
   "Checking for Updates…" (greyed), "Update Available: <version>…" with a badge, "Updating… waiting for N
   windows" (greyed, while `bosun update` waits for a quiet moment), back to "Check for Updates…". An available
   update shows the standard dialog: what is new, Skip This Version, Remind Me Later, Update Now. `bosun update`
   stays the one updater, of bosun and of the app.
3. **Open Console** (⌘O) opens the web console in the default browser, signed in. The console runs all the time,
   as a launchd job like the watchdog, while bosun runs. (Built since beside it: **Open Orchestrator** and **Attach to
   Session**, Terminal on `bosun attach <orchestrator>` and on `bosun attach`, greyed while the orchestrator's window,
   or any window, is not open; closing the Terminal only detaches.)
4. **Quit bosun…** (⌘Q) stops bosun cleanly (below), after a short dialog. (Built since as two items, by [the
   control panel](control-panel.md#stop-and-quit): "Stop bosun…", this quit's flow with the app staying, and "Quit
   bosun.app", which leaves bosun running unless you choose otherwise.)
5. **A bosun.app** in `~/Applications`: Spotlight and Launchpad find it; opening it starts bosun if it is stopped
   and brings the icon back. "Open at Login" in the menu. (Since the control panel, Open at Login is in the Settings
   window's General pane, beside starting bosun at login: [the Settings window](control-panel.md#the-settings-window).)
6. **Installing asks.** `bosun init` asks whether to add bosun to the menu bar and Applications (recommended
   yes); `bosun update` keeps the app current. **Uninstalling** is "Uninstall bosun…" in the Help submenu, which
   runs `bosun uninstall` after a confirmation.

## Non-goals

- The Mac App Store, the App Sandbox, Sparkle. bosun drives tmux, git and launchd, which a sandboxed app cannot,
  and its updates are its own.
- A DMG download and a Homebrew cask: the next step, once this ships; the notarized app built here is what they
  will carry.
- A Settings window, notifications from the app, and anything the console already does: the menu is a status
  light and four actions. (The Settings window, starting at login and a separate Stop and Quit came since, with
  [the control panel](control-panel.md), 2026-11-14.)
- Linux and Intel Macs (macOS 27 is Apple silicon only; bosun's minimum macOS stays what it is).

## Anti-goals

- **Never a second source of truth.** The app knows nothing bosun's CLI does not tell it: it asks `bosun … --json`
  and acts through `bosun` commands, and never reads or writes bosun's state or config files.
- **Never stop an agent's work without your say.** Quit asks when an agent is mid-task.
- **Nothing left running after Quit** that you did not choose to keep: no tmux server, no console, no keep-awake,
  no orphaned helper, and no launchd job that brings bosun back before you start it again.
- **No privacy permissions.** The app asks for none (no notifications, no accessibility, no automation), so a
  new build never resets anything you granted.
- **Nothing destroyed.** Quit and Start never touch the ledger, the knowledge base or the config.

## Decided

The person's, 2026-11-12:

- The status light, updates, Open Console, Quit and the app in Applications, as above.
- Quit lets you choose what happens to an agent in the middle of a task; a checkbox, on by default, pauses the
  morning start until you open bosun again.
- bosun.app is signed with the person's Apple Developer ID and notarized, built in CI the way the person's other
  Mac app is (a throwaway keychain, `notarytool` with an App Store Connect API key, stapled); the person puts the
  certificate and key into the repository's Actions secrets.
- `bosun init` offers the app; a person can say no.
- **Signed as the person** with their current Developer ID, team and bundle identifier (those in
  `app/publisher.json`), for now: the person may move to an organization account later, so the publisher must be easy to swap.
- **The publisher lives in one file and the secrets.** `app/publisher.json` holds the bundle identifier, the Team
  ID (so downloads are checked strictly; a written exception to the repo's rule against ids, in CLAUDE.md's
  Publishing section) and the repository whose releases carry the app; the signing identity, certificate and App
  Store Connect key are the repository's Actions secrets. The build reads the bundle identifier from that file (it
  generates `Info.plist`), the release workflow reads the secrets, and `bosun app install` reads the Team ID and the
  release repository from it. Nothing else names them. Swapping the publisher (its team, the repository of its
  releases) is editing that file, replacing the secrets and cutting one app release; the next `bosun update` installs
  the newly signed app. A new bundle identifier is more: the installed app is then not the publisher's, which
  install, update, remove and uninstall never replace or remove (below), so each Mac removes the old app (`bosun app
  remove` before the update, or by hand) and installs the new one, which macOS sees as a new app.
- **bosun gets tagged releases**, which the menu calls versions (below).

Calls made from the research and the builder check, to check while reading:

- **Keep-awake is a real choice at Quit:** "Let this Mac sleep now" (on by default) ends it; unchecked, the keep-awake
  runs to its end and Quit leaves it alone.
- **An agent still busy after the wait** (10 minutes): the app asks again — Keep Waiting (default), Stop It Now,
  Cancel Quit. A window waiting for you (a question or permission prompt on its screen) is not waited on: the dialog
  lists it by name, and Quit stops it.
- **The app times a quit by the plan.** `quit --plan --json` says how long a `--let-finish` may wait
  (`wait_minutes`), how long its steps wait for the windows lock (`lock_wait_seconds`) and the most its other
  steps take (`steps_seconds`: its looks at the windows and the phone relay's job, the console job's stop and
  `bosun stop`, from `lib/quit_live.py`'s timeouts). The app runs `bosun quit --let-finish=<wait_minutes>` and gives that command the
  wait, the lock wait, the steps and a margin of a minute, and a `--stop-now` the lock wait, the steps and the margin
  (one place, `QuitWait.timeout(for:)`), so the app never cuts a quit short while bosun waits for a start that holds the lock;
  "Keep Waiting" runs the same quit again with the same minutes. A plan object without `steps_seconds` (part 1's)
  gets what those steps took then, and one without the other two (part 1 always prints them), or a plan that
  never answered, leaves bosun's default wait and an hour as the longest the app holds a quit.
- **After Quit the launchd jobs stay loaded and do nothing** until Start: the watchdog and learning skip their runs
  while bosun is stopped, the morning job skips while paused. So a Quit never reloads a job. The console job is the one that would restart a process, so its KeepAlive
  depends on a marker file Start creates and Quit removes (launchd's `KeepAlive` → `PathState`).
- **"Start bosun" does what the morning run does** — the setup refresh, the agents' update, a keep-awake until the
  awake hours end when it is inside them, then start or refresh — on any day, at any hour. It runs `bosun morning
  --now`: that run ends a quit (paused or not) instead of stopping for it, takes "inside the awake hours" from
  `lib/awake.py`'s window (the one rule the watchdog and the status use), holds no keep-awake outside it, and still
  passes `--unless-quit` to its start, so a Quit made while Start is setting up is kept. Opening the app in the red
  state with no window open (on a current status) starts bosun too (never a bosun that runs, even with an error: the morning run would
  run its setup again and may restart the session; `bosun status --json`'s `running` says which red it is). The app runs **`bosun morning --now --background`**, not `--now` itself: a process the app
  starts keeps bosun.app as its "responsible process" for macOS's privacy (TCC) prompts, even when detached, and
  everything the morning run starts (the tmux server, the agents) would inherit that, so the prompts would name the
  app and the grants would follow its signature. `--background` only has launchd start the run, through bosun's own
  job (below), so launchd is the parent and the prompts name bosun's own processes. **`bosun update --yes` stays a
  detached child of the app**, since an update run as a launchd job could boot itself out when it reloads changed
  plists (`reload_changed_jobs`), and what an update starts is not what the privacy prompts are about.
- **The console always running is a setting**, `BOSUN_CONSOLE_ALWAYS`, on for installs with the app and off for
  others (a `CONFIG_ADDED` entry keeps an older install's 0 and writes it to `bosun.env` once, with the note on
  what the setting does). A `bosun console` by hand while the
  job runs prints (and with `--open` opens) the running one instead of starting a second.
- **"Uninstall bosun…" opens Terminal running `bosun uninstall`**: one implementation with its questions, and the
  administrator password the scheduled wake needs is asked where `sudo` can ask for it.
- **Where the app comes from:** the GitHub releases of the repository `BOSUN_APP_RELEASES` names (a fork or
  mirror), else the one `app/publisher.json` names, else the repository bosun was installed from (its origin). No
  release for `app/VERSION` there: no app, and one line saying so.
  Developers build it on their own Mac with `bosun app install --build` (ad-hoc signed, for developing the app only).
- **Quit is option B of the mockups:** a short dialog, and a second one only when agents are busy (as Ollama asks
  only when work would end).
- **Built in CI, downloaded by bosun.** Building on each Mac would make every rebuild a new app to macOS
  (permissions reset, login items pile up, launch-constraint kills on macOS 27); no shipped product does it.
- **The app versions on its own**, behind a small versioned JSON contract with the CLI, so most bosun updates do
  not touch it.
- **AppKit, not SwiftUI's `MenuBarExtra`:** `NSStatusItem`, `NSMenu` and `NSAlert` give the coloured status line,
  a menu that updates while open, and a dialog with checkboxes; `MenuBarExtra` gives none of those reliably.
- **Trashing the app does not uninstall bosun.** Even Apple's `SMAppService` leaves registered jobs running after
  the app is trashed (cleaned "overnight"); "Uninstall bosun…" is the clean way, as Docker and SoundSource do it.

## The app

- **What it is.** A Swift package in `app/`: a library `BosunMenuCore` (pure: the status model, the menu it
  becomes, the update states, the Quit choices and the command each makes; tested with `swift test`) and an
  executable `BosunMenu` (AppKit only: `NSStatusItem`, `NSMenu`, `NSAlert` with an accessory view, `NSWorkspace`
  to open URLs, `Process` to run `bosun`). `LSUIElement` (no Dock icon), not sandboxed, hardened runtime.
  Bundle `bosun.app`, its icon an `.icns` made from `docs/assets/logo.png` with `iconutil`, the menu bar icon a
  template outline of the knot (black on clear, 18 pt, drawn once as a PDF or PNG pair).
- **How it talks to bosun.** Only through the install link `~/.local/bin/bosun` (which `bosun update` points at the
  current version), with JSON commands defined in the CLI:
  - `bosun status --json`: the menu's whole state, with a `contract` version (below);
  - `bosun update --check --json`, `bosun update` (started detached, so its output does not go to the app; its progress is in the status);
  - `bosun console --url`: the running console's address with its token;
  - `bosun quit --plan --json` (what quitting would stop, which agents are mid-task) and `bosun quit <choices>`;
  - `bosun morning --now --background` (Start: bosun's own launchd job runs it, so the app is not the parent of what it
    starts; never `bosun start`, which would make the tmux server the app's child);
  - `bosun app login on|off`.
  It refreshes the status when the menu opens and every 30 seconds otherwise; a menu open shows the last state at
  once and updates in place. While an update is under way (one the app started that the status does not show yet,
  or a current status saying one runs) it looks every 2 seconds instead, so the end of an update that took seconds
  is drawn seconds after it and not at the next 30-second look; back to every 30 once the update is over, or when
  the status cannot be read. The app does not watch the update's process for its end: `bosun update --yes` is left
  running detached, and the update can outlive it (an interrupted wait for the windows is carried on by the check-in
  loop), so the status stays what says the update is over.
  An update that takes seconds can be over before any look sees it running, so the status also carries the record
  the last update left (`update.last`: `id`, `started_at`, `step`; it stays after the update ends). The app notes
  when it started `update --yes`; a status with no update running and a record that began at or after that time (up
  to 2 seconds earlier: the record is to the second) ends "Updating…" at once: at `done`, or `agents` (past its
  release, its windows left to the check-in loop), with a fresh check, as after an update seen running; at `failed`
  or `restored` (bosun as it was) with "The update did not finish" and how to see why. Any other step ends nothing.
  An update refused before it wrote a record (a quit in progress, say) leaves no such record: the 90-second grace
  stays the fallback, and a record from an earlier update, which began before the start, is not taken for it.
- **Version skew.** `bosun status --json` carries a `contract` number. An app that does not know the number says
  "bosun.app needs an update" in its status line and offers "Update bosun…" (which runs `bosun update`); a CLI that
  sees an older app than its checkout expects updates it (below).
- **Opening it.** Opened by you (Finder, Spotlight, Launchpad): if bosun is not running and no window is open (stopped or quit, or red with `running` false), it runs `bosun morning --now --background` (as Start does), then shows
  the menu bar icon. Opened at login (its launchd job passes `--at-login`): it only shows the icon; bosun's own
  jobs start bosun: the morning job at its time, and with `BOSUN_START_AT_LOGIN=1` the login job at login, inside
  your hours (docs/design/control-panel.md, "Start at login"). Opened while running: macOS brings up the running copy, which does nothing
  new.
- **Open at Login.** A LaunchAgent bosun renders like its others (`templates/launchd-app.plist`, RunAtLoad, not
  KeepAlive, `AbandonProcessGroup` true so that quitting the app never takes with it what it started, an update),
  loaded or unloaded by `bosun app login on|off`; the menu item shows its state (since the control panel, the
  Settings window's switch: [the Settings window](control-panel.md#the-settings-window)). A plain plist, as for
  bosun's other jobs: one place that manages launchd, and uninstall already knows how to take them back.
- **Scheduled as an app.** The plist says `ProcessType` `Interactive`. Without it launchd ran the job as a daemon
  (`launchctl print` said `spawn type = daemon (3)`): its CPU and I/O throttled, as `man launchd.plist` says of a job
  that names no type. Under load the menu then opened late, though the app never waits on bosun when its menu opens:
  the menu shows what the last look drew at once, the look the open asks for runs its `bosun status --json` off the
  main thread and is drawn in place, opens that come during a look add one look after it, and the update check
  runs outside the look, at most once a minute. Measured on 2026-12-05 on a 12-core Mac with the load at about 98
  (36 busy processes): the same probe under a job with no type and one with `Interactive` woke from a 10 ms sleep a
  median 99 ms late (95th percentile 180, worst 316) against 3 ms (5, 9), and did a fixed piece of work in 9.1 s
  against 0.18 s. A 35-second sample of the app's main thread under that load found it idle in its event loop, a
  whole menu drawn in about 13 ms, and the commands started on a utility-QoS worker thread. An app opened by you
  (Finder, Spotlight) was always an app; a copy that the login job started runs as one from the job's next load (an
  update reloads a changed plist, and its RunAtLoad starts the app again). That reload stops the app, which may
  have started the update itself: shown with a throwaway job like the app's (`AbandonProcessGroup`), whose compiled
  Swift parent started a script through `Process` (as the app starts `bosun update --yes`): the script, in a
  process group of its own, booted out its parent's job, outlived it, and loaded the job again, whose new copy came
  up. The load itself came from test runs
  side by side; the repository's own suites now take machine-wide CPU slots (docs/development.md, "CPU slots"):
  three `pytest -n auto` runs started together took turns with the ten slots of that Mac (done after 97, 193 and
  289 s), and its load stayed between 29 and 67, other work included, where it had reached about 200.

## The CLI side

- **`bosun status --json`** (new, or the existing `bosun status` with `--json`): the level (`ok`, `warning`,
  `error`, `stopped`), the sentence and detail lines, the windows and how many wait for you, whether the windows
  are open (`running`: false when none is, null when they could not be read), the keep-awake end, the update state (none, checking, available with version and notes, running with what it waits for, and `last`: the
  record the last update left, its `id`, `started_at` and `step`, or null; a field added under contract 1, which only
  grows), whether
  bosun is stopped by a Quit and whether the morning start is paused, and the console's state. It also lists the
  windows that need you (`attention`, added under contract 1 too: a `{"window", "problem"}` for each watchdog finding
  about one window, which the finding names itself (`Finding.window`, set by the checks that go over the windows one
  by one: `stalled-start`, `waiting`, `long-shell`, `spend-limit`, `context-size`, `no-credit`; never parsed from its key), in the
  order of `problems`, then each window waiting at a prompt that the `waiting` check has not named yet, which no level
  counts), so the app can offer to open one (`bosun attach <window>`), and `clearable` (added under contract 1 with
  bosun.app 0.1.5): how many of `problems` `bosun status --clear` would hide now (the warnings, and the errors that
  are over: a finding with a `happened` time in the watchdog's status, hidden only while it happened before the
  clear), 0 meaning the app offers no Clear, and `orchestrator` (added under contract 1 too, with bosun.app 0.1.5): the orchestrator's window name while
  that window is open, else null, for Open Orchestrator. `setup_waits` (added under contract 1 too, 2026-12-14) is a
  sign-in the morning's setup still waits for you on in the browser once it started the windows (`{"what",
  "until"}`, or null), read from `setup-waits-<session>.txt` (`lib/setup_waits.py`): the morning makes it empty
  before setup and removes it after, a step that waits (`setup_waits_on_you` in `lib/setup-helpers.sh`) adds
  `<epoch it gives up at>\t<what>` and empties it once it ends, and a line past its time is nothing. A detail line
  says it too, so the app shows it with no change of its own; like a window waiting at a prompt it sets no level.
  Its level comes
  from what the console's health view and the watchdog already compute (`lib/console_sessions.py`,
  `lib/watchdog.py`), in one pure function, so the menu, the console and the watchdog never disagree.
  Built as `lib/menu_status.py` (the pure function, `snapshot`) and `lib/menu_status_live.py` (its facts, read-only,
  and the command). The keep-awake end comes from `keep-awake-<session>.json` (`{"until", "pid"}`), which the morning
  writes beside the pid file and `bosun stop` removes; a hold whose process is gone is not shown. A missing session is judged by the watchdog's own gate
  (`watchdog.session_gate_kind`), never by a rule of status's own: an error only when it should be running; a plain
  `bosun stop` today is `stopped` with the morning not paused; outside the awake hours it is resting (until the next
  scheduled start), and when the awake window has begun and the morning run is going or not yet due it is starting,
  as it is outside the hours while a morning run is going (Start bosun now) (never, at the error level: a crashed or
  hung morning run is named as failed). `starting` (true or false; added with bosun.app 0.1.4) says the same as a
  fact, true exactly when the sentence says "bosun is starting", so the app draws a run outside the hours as it does
  inside them, with no grey dot and no Start, and never reads its sentence for it; an older bosun sends none, which
  the app takes as false. The yellow level also lists the ERROR
  lines of the last hour, which the status reads itself whatever the hour (the watchdog's `log-errors` finding is
  never counted: outside the awake hours the watchdog holds its log offsets, so the finding would stay until its
  next run inside them, and one line kept the menu red a whole weekend), and the watchdog itself not running (`watchdog --facts` says its launchd job is loaded or
  not and whether its plist is installed; a job that is installed and not loaded, or loaded with no run for three of its
  five-minute intervals of the Mac being awake (counted from the latest of its last run, the Mac's last wake, `sysctl -n
  kern.waketime`, and its boot, `kern.boottime`, so neither the morning's wake nor the minutes after a restart, before
  the job's first run, are yellow; a time later than now, after the clock moved back, is left out rather than taken
  as now, and the rule goes on with the others; with no readable wake or boot, from the last run alone), is a warning
  (`bosun doctor` has the plain rule); no plist is a checkout and no problem, a new job that never ran is
  new, an update's hold excuses it, and a quit is stopped whatever the watchdog does). A quit record that cannot be read shows as stopped, with the problem saying so and that `bosun start` clears it. A quit record while windows are still open is "bosun quit did not finish", an error (its `bosun stop` failed or
  was cut short, while the watchdog skips its runs), with the problem saying how to finish: `bosun quit --stop-now` again,
  or `bosun start`. Seconds of it during a normal quit, between `quit.json` and the session going, are accepted: the app
  does not poll during its own quit.
- **The console as a job.** `templates/launchd-console.plist` runs `bosun console` (persisted token, its port),
  rendered and loaded by `reload_changed_jobs` only with `BOSUN_CONSOLE_ALWAYS=1`. Its `KeepAlive` is `PathState` on
  `$BOSUN_STATE_DIR/console/wanted` alone and `RunAtLoad` is false: launchd starts a job whose KeepAlive condition holds
  (`man launchd.plist`), so the marker alone starts and keeps it, where a server started at load would run all session
  after a quit and a reboot with the marker gone. `bosun start` makes the marker; quit removes it and stops the process
  (`launchctl kill TERM`). `bosun console --url` prints its address with the token: the port the console recorded in its
  running lock and the stored token. The job (`--job`) never exits for a console run by hand that holds the port and
  `console/running.lock`: it waits, blocked on that lock, says so once, and serves the moment the hand run ends, instead of an exit that launchd would answer with a restart loop. `bosun doctor` has a line for the job with
  `BOSUN_CONSOLE_ALWAYS=1`: loaded, and serving while `console/wanted` is there.
- **The job that runs `--now`.** `templates/launchd-now.plist` (`<BOSUN_LAUNCHD_LABEL>.now`, `now_label`) runs
  `bosun morning --now` through a login shell like bosun's other jobs, with `RunAtLoad` false and no schedule or
  `KeepAlive`: only a kickstart starts it. It is always rendered, loaded and listed (`job_labels`, `render_job`,
  `reload_changed_jobs`: install.sh and `bosun update` keep it current) and removed by uninstall with the others.
  `AbandonProcessGroup` is true, since the tmux server and the keep-awake it starts outlive it. `bosun morning --now
  --background` is `launchctl kickstart gui/<uid>/<label>.now` and a return at once: it adds no morning logic (the quit
  record, the keep-awake, the update hold stay in the one `--now` path the job runs, whose log is the day's morning
  log with `trigger=now`). A morning run that launchd started, by either job (the scheduled one or this), is not started
  again: `--background` reads both jobs' state (`job_running`, the first top-level `state` line, as the watchdog
  does) before it kickstarts, since the morning script takes no lock and a second run would run the setup steps and
  the agents' update twice at once. A `bosun morning --now` typed in a terminal is no job and is not seen. The check and the kickstart are two steps: a scheduled morning run that starts in the seconds between them overlaps the one `--background` starts (a window of seconds, accepted). Exit 0 when launchd took the kickstart or
  the run is going; exit 1, in one line, when the job is not loaded (run `install.sh` again, or `bosun init`) or
  launchd would not start it; exit 2 for `--background` without `--now` or with `--dry-run`, `--skip-setup` or
  `--awake-minutes`, which the job's run cannot be given. The VM run (`tests/install_e2e.sh`) checks with `launchctl
  procinfo` that the tmux server it starts has a responsible process that is not the caller's.
- **`bosun quit`.** The one command Quit runs (the app collects the choices; the CLI does the work, so a terminal
  can quit bosun the same way). `bosun quit --plan [--json]` changes nothing and says what a quit would meet: the
  open windows, which are busy and which wait for you, when the keep-awake ends, and why a quit is refused (an
  update runs). `bosun quit (--let-finish[=<minutes>] | --stop-now) [--pause-morning] [--sleep] [--json]` does it,
  in this order (built as `lib/quit.py`, the plan and the run over its ports, and `lib/quit_live.py`, the world
  they touch):
  1. **The wait, with `--let-finish`**: until no window is busy, polling every 5 seconds for up to the minutes
     (`BOSUN_QUIT_WAIT_MINUTES`, default 10; 0 checks once). A window waiting for you does not hold it, and one at
     `shell` (only background work) counts as done. It holds no lock and changes nothing; if the minutes run out
     it names the windows still busy and exits 3, so the app can ask again. `--stop-now` has no wait. Quit never
     sends a key to a window, and `--let-finish` inside one of bosun's own windows is refused (it would wait on
     itself).
  2. **The `windows` lock**, the one `bosun start` and `bosun refresh` hold, waiting up to
     `BOSUN_WINDOWS_LOCK_WAIT_SECONDS` for a start that is setting up the windows; if it does not come free (or
     cannot be opened), quit fails with nothing changed. Everything after holds it, and so does what it starts.
  3. **A second look under the lock**, for both modes: the windows and whether an update runs are read again. An
     update that began refuses the quit (exit 1); with `--let-finish`, a window busy again lets the lock go and
     goes back to the wait, within the same deadline (exit 3 when it passes); all with nothing written. The
     windows the quit reports as stopped are those of this look.
  4. **`quit.json`** is written (since when, and whether the morning start is paused), so the watchdog and the
     scheduled learning skip their runs and never restart or alert about what is stopping.
  5. **The console**: the `console/wanted` marker is removed first (so launchd does not start the job again),
     then the job is told to stop; a console still running afterwards (the job's slow to exit, or one started by
     hand, which is not hunted for) is reported as `still running` with its `console_port`.
  6. **`bosun stop`**, with `--keep-awake` unless `--sleep` (the Mac may sleep now: a plain `bosun stop`, which
     ends bosun's keep-awake). `--pause-morning` is the `morning_paused` field of `quit.json`; the scheduled wake
     stays (it needs an administrator to change), so the Mac may wake at its time and sleep again.
  Exit codes: 0 done; 1 refused (an update runs, or began) or failed; 2 usage; 3 the wait ran out. With `--json`
  each result is one object with `contract` 1 and the plan's keys, plus `result` (`stopped`, `busy`, `refused`,
  `failed`) and `error`; when it stopped bosun also `morning_paused`, `keep_awake`, `console` (a fixed set:
  `stopped`, `not running`, `still running`) and `console_port`. If a step after step 4 fails, `quit.json` stays
  (bosun is meant to be stopped) and the quit says so, with the two ways out: run `bosun quit --stop-now` again,
  or `bosun start`. The app then quits itself, unless "Keep bosun in the menu bar" was checked. (That box is gone
  since the control panel: "Stop bosun…" leaves the app, "Quit bosun.app" closes it; [Stop and
  Quit](control-panel.md#stop-and-quit).)
- **`bosun start`** clears the stopped mark, loads the console job, and starts the session as today. `bosun start
  --unless-quit` instead logs that bosun was quit and exits 0, starting nothing and clearing nothing, checked under
  the same lock before the clear. The morning run passes it: it clears an unpaused quit when it begins, then runs
  its setup for minutes, and a quit made in between (even one that paused the morning) must not be undone by its
  start; a start you type is the way to end a quit, so it never skips. A morning skipped this way logs "bosun quit
  during the morning run; not starting" and sends no "Sessions ready" notification.
- **`bosun app install|update|remove|login on|off`**: the app's own lifecycle, which `bosun init`, `bosun update` and
  `bosun uninstall` call.

## Building, releasing, installing

- **CI.** The `app` job is required on every pull request and merge group. A cheap Linux job, `changes` (required
  too), compares the change with its base first; when nothing under `app/`, `tools/contract_samples.py`,
  `tools/swift_coverage.py`, the workflow, `.github/actions/setup-uv`, `uv.lock` or `pyproject.toml` changed, `app` is
  skipped (a skipped job counts as passing for a required check), so no macOS runner starts; anything that cannot be
  diffed builds. Otherwise `app` runs `swift test` with warnings as errors, the coverage floor, SwiftLint, `swift
  format lint --strict` and an ad-hoc signed build that must verify. The merge queue waits up to 60 minutes for a
  group's checks (`check_response_timeout_minutes`), above the `app` job's 30 and a wait for a macOS runner. The
  commit hooks run the Swift checks only on a Mac: GitHub's Linux images have a `swift`, which cannot build AppKit. A release workflow, on a tag `app-v<version>` that names `app/VERSION`, builds it, signs it with the
  Developer ID (throwaway keychain), notarizes it (the status read from `notarytool info`, never inferred) and
  staples it, makes the zip again after stapling (with `app/build.sh --zip`, `ditto`), checks that zip with the
  install's own code (`lib/app_install.py verify-archive`: the archive's entries, `ditto`, one `bosun.app`, the
  requirement `bosun app install` checks, Gatekeeper's `source=Notarized Developer ID`, the bundle id), and only then attaches `bosun-app-<version>.zip` to a GitHub release, from a second job that
  holds no secret and is the only one whose token may write (it checks the zip against the SHA-256 the first job
  verified). The six secrets: the
  certificate (.p12) and its password, the signing identity, and the App Store Connect API key (the key, its id
  and its issuer); the team id is not a secret, it is `app/publisher.json`'s.
- **What a checkout expects.** `app/VERSION` names the app version this checkout works with. `bosun app install`
  and `update` download that release with `curl`, and accept it only if `codesign --verify --deep --strict` passes,
  its Team ID is the one in `app/publisher.json`, and `spctl --assess` accepts it; then they move it into
  `~/Applications/bosun.app` in one rename, keeping the old one until the new one starts.
- **`bosun init`** asks "Add bosun to the menu bar and Applications?" (an `Answers` field, default yes; skipped when
  no one is at the terminal), but only while `app/publisher.json` has a valid Team ID: until a signed build exists
  there is nothing to install, so it does not offer the app, writes `BOSUN_MENU_APP=0` and says why in its plan.
  With a yes it sets `BOSUN_MENU_APP=1` and `BOSUN_CONSOLE_ALWAYS=1` (the app's Open Console needs the console's
  job), installs the app and turns on Open at Login; an install that is refused (no network, say) puts
  `BOSUN_MENU_APP` back to 0 and `BOSUN_CONSOLE_ALWAYS` to the value it had before the run (0 on a first run), and
  init goes on; the jobs are reloaded to follow it, and a reload that fails is one line saying so. The commands of `bosun app` never write `bosun.env`: init is its only writer. A re-run does
  not relaunch an app in use (`bosun app update` where it is there, `login on` doing nothing when the job is in
  place), and answering No where it is installed leaves it, saying `bosun app remove` takes it away.
- **`bosun update`** always runs `bosun app update` of the new version: it goes by the app being there, not by
  `BOSUN_MENU_APP`, which is the person's wish (init's question and the watchdog's alert), as a present Open at
  Login job is kept current and never made. It installs the app version the new checkout expects when the installed
  one differs, and relaunches it if it was running; with no app it does nothing, before any Team ID check. A
  refusal or failure is a line in the summary, never a failed update. It also restarts the console's launchd job
  when it is loaded and wanted, so the console serves the new version. An install from before this change gets
  `BOSUN_MENU_APP=0` (a `CONFIG_ADDED` entry) and a line in the update's summary saying how to add the app
  (`bosun app install`); `bosun app install` ends with a line saying how to have the watchdog watch it
  (`BOSUN_MENU_APP=1`). The update is started detached by the app, so its own output does not go to the app: the
  app reads its progress in `bosun status --json`, and an update whose reader went away still finishes.
- **Uninstall.** `bosun uninstall` removes `~/Applications/bosun.app` and its login job (rows in
  `lib/uninstall_plan.py`). "Uninstall bosun…" runs it after a confirmation that lists what goes and what stays (its
  plan's own text).
- **The app moved to the Trash.** bosun keeps running. The watchdog notices the app gone while `BOSUN_MENU_APP=1`
  and alerts once: bosun still runs; `bosun uninstall` removes it, `bosun app install` brings the app back.

## Releases

bosun has had no versions: `bosun update` follows a branch, so any commit is "an update". The menu needs versions
people can skip, read about and recognise.

- **A release is a tag `v<YYYY.MM.DD>`** (a second one that day gets `.2`) on `main`, made by a workflow: a weekly train
  that tags `main` when it has new commits and its checks are green, and a manual run at any time. Its notes are the
  titles of the pull requests merged since the last release, kept as the GitHub release's text and in the tag's
  message; the first release, with no earlier tag to count from, says "First release" instead of the whole history.
- **`bosun update` follows releases by default** (`BOSUN_UPDATE_CHANNEL=releases`); `main` stays a channel for
  developers. An existing install keeps following `main` (a `CONFIG_ADDED` entry with the kept value `main`) and the
  update's summary says how to switch. A first install (`get.sh`) takes the newest release too, found by a small `sh`
  function that follows the same tag rule (it cannot ask Python, which has not been checked yet; a unit test holds
  the two to the same answers); a repository with no release yet gets the head of `main`, and `get.sh` says so. With
  `BOSUN_BRANCH` it installs that branch's head and the install follows the branch (`BOSUN_UPDATE_CHANNEL=main`).
  Running the install line again hands over to the install's own `bosun update`, so its channel decides.
- **`bosun update --check --json`** looks up the newest release with `git ls-remote`, fetches only that tag's objects (no branch, no
  version folder) and reads its notes from the tag's message: what the app's "Update Available" and its dialog show. The app checks every 6
  hours and when the menu opens, at most once a minute.
- **"Update Now" shows the plan first:** the app runs the update's rehearsal (`bosun update --dry-run --json`), shows
  what it will do (the windows that restart, anything that needs you, a reason it cannot run), and only then runs
  `bosun update --yes`. "Skip This Version" records the release it skips (in bosun's state, through
  `bosun update --skip <version>`), so the next release is offered again.
- **The app's own releases** are tags `app-v<semver>`, separate from bosun's: `app/VERSION` in a checkout names the one
  it works with.

## Testing

- `swift test` for `BosunMenuCore`: each status level to its menu, each update state to its item, each set of Quit
  choices to its `bosun quit` command line, the contract check.
- Unit tests for `bosun status --json` (each level from recorded facts) and `bosun quit` (the plan, each choice),
  smoke checks for quit and start in the hermetic suite (no tmux server, no console job, no keep-awake after a quit;
  everything back after a start; the morning job skipping while paused).
- The Tart VM: `bosun init` with the app, a real download of the notarized release, the app launched, Quit with each
  choice and the processes and jobs left after each, Start, an update that changes the app, uninstall, and the app
  moved to the Trash.

## What stops it shipping

The notarized app launches on a clean macOS 27 VM from a `curl` download with no Gatekeeper prompt; Quit leaves no
bosun process running and no job that does anything until Start (the watchdog, learning and, when paused, the
morning job skip; the console stays down); Start brings back what was running; the app never reads bosun's files.

## Left to the builder

- The exact wording of every line and dialog (the person may refine the copy).
- The menu bar icon's drawing (done: see the build, below).

## Changes while building (2026-11-13)

Where what is built differs from what this note said before, or says more:

- Quit's order was "mark stopped first, then wait, then stop". It is now the wait first (so a quit that gives up
  changes nothing and leaves the watchdog running), then the `windows` lock and a second look, then the mark, the
  console and `bosun stop`: the mark is still written before anything is stopped, but after the person's say.
- The stopped mark does not mean the session is gone: a quit record with windows open is an error in status, since
  `bosun stop` can fail after the record is written.
- `bosun start --unless-quit` is new, for the morning run, so that a start in flight cannot undo a quit.
- Quit takes the `windows` lock, which the note did not mention; a start that holds it makes the quit wait.
- The helpers a pane left (`lib/orphans.py`) are stopped by `bosun stop` itself, not by quit.
- `bosun app` (built): where the app comes from is looked up in this order, `BOSUN_APP_RELEASES`, then
  `app/publisher.json`'s `releases` (which ships naming this repository), then the install's origin when that is a GitHub
  address, read as `bosun update` reads it, with no credentials ever in the address. The first two are `owner/repo` (a
  GitHub address is taken for its slug), so the origin is only read when nothing else names the releases.
- While `app/publisher.json` has no `team_id`, `install` and `update` refuse with "app/publisher.json has no team_id yet"
  before they look anything up; `--build` is not held up by it. The Team ID is checked to be ten capital letters and
  digits, so a value such as "not set" (what `codesign` prints for an ad hoc signature) can never match.
- The download and the unpacking happen in a hidden folder inside `~/Applications` itself
  (`.bosun-app-<pid>-…`), so the rename into place never crosses a volume; the old app is renamed into that
  folder (`previous/bosun.app`) and goes with it. What the install does when it ends: the folder is removed when
  it works, when it is refused, when any step fails, and when SIGTERM or SIGHUP end it (both raise, and the old
  handlers come back); and a `~/Applications` it made is removed too, unless the app was placed. The two
  exceptions: if the rename in fails and putting the old app back fails too, the folder is kept and the message
  says where the old app is; and a SIGKILL, a crash or a power cut cannot run anything, so the next `install` or
  `remove` sweeps the `.bosun-app-*` folders whose install (the pid in the name) is gone, first giving the old app
  back when none is at `~/Applications/bosun.app` (killed between the renames). `bosun uninstall` lists and
  removes leftovers too. A running app is asked to quit, and waited for, only after the new app is verified, so
  a refusal never disturbs it. Once it has been asked to quit, any end but placing the new app (the rename in
  failing, SIGTERM or SIGHUP, Ctrl-C) opens it again by its bundle id (`open -b`), after the clean-up has put the old
  app back where it was (or with the new one in place, when that was placed). The clean-up itself, and the
  removal of a `~/Applications` the install made, run with SIGTERM, SIGHUP and Ctrl-C held, which arrive after, so
  one is never cut in half.
- The Team ID is not read from what `codesign` prints (ruling 29): `codesign -dv` shows `Identifier=` before
  `TeamIdentifier=`, and a signer may put a newline and a line `TeamIdentifier=<anything>` in the identifier, so
  the first such line is forgeable (reproduced with an ad hoc bundle; only `spctl` refused it). The check is `codesign
  --verify --deep --strict -R =<requirement>`, the requirement being Apple's Developer ID chain and the bundle id
  and `certificate leaf[subject.OU] = "<team>"`, which is met by the certificates in the signature or not at all
  (exit 3). The argument is `-R` then `=<text>` (without the `=`, codesign takes the text for a file name), and a
  requirement it cannot read fails. `team_id` must be ten capital letters and digits before it goes in, and notarization
  is `spctl --assess --type execute -vv` exiting 0 with the exact line `source=Notarized Developer ID`.
- The download is `curl -q` (no `~/.curlrc`), https only also after a redirect, and the archive's entries are read
  before anything is unpacked: an absolute path, a `..` or a symbolic link is refused. Every entry is also read back
  (Python compares each local header's name with the central directory's, which `ditto` need not go by), and a name
  twice is refused; after `ditto`, the unpacked folder is checked again: exactly one `bosun.app`, and no symbolic
  link anywhere in it (the entries listed none), before `codesign` or anything else looks at it.
- A `~/Applications/bosun.app` whose bundle id is not the publisher's, or that cannot be read, is neither replaced
  nor removed (by `install`, `update`, `remove` nor `uninstall`): the rule of uninstall is to leave what it cannot
  say is bosun's.
- Open at Login is whether the job's plist (`<label>.app`) is in `~/Library/LaunchAgents`. `reload_changed_jobs` keeps a
  present plist current and never makes one; `bosun app login on|off` is the only switch, and `on` is refused while no app is
  installed. Loading the job runs the app at once (RunAtLoad), so the app must be safe to start twice.
- Uninstall's step for the app asks it to quit first, so a running app is not left running from a folder that is gone.
- The AppKit app (built): what it decides is in `BosunMenuCore` (`AppCoordinator`, over an `AppUI` the shell
  implements), so the shell is only the status item, the menu renderer, the alerts and the workspace. A dialog
  is a `DialogSpec` (its words, buttons, boxes), shown with the app briefly a regular app. The sleep box of Quit
  is only on the dialog while the Mac is kept awake. A check the person asked for that finds nothing says "bosun
  is up to date"; the six-hourly and menu-open checks (at most once a minute) only show the badge.
  `Show Logs` opens the folder `status --json` names; Run Doctor and Uninstall bosun… open a `.command` file in
  the app's temporary folder, which runs the command and waits for Return. When the status names windows that need
  you (`attention`), Show What's Wrong… (its list with a Copy button under it, and Clear last when
  `clearable` is above 0, running `bosun status --clear --json`, 2026-12-05) offers "Open <window>" for the first (its second button: OK stays the default, so Return and Escape only close it),
  names the others in its text with `bosun attach <window>`, and lists a window's own line (a wait at a prompt, no
  problem of any level) after the problems; Open runs `bosun attach <window>` the same way (2026-11-14, after a
  window sat at Claude Code's once-only Claude in Chrome screen and another at oh-my-zsh's update question, and the
  menu could only say "bosun attach"). A bosun that does not send the field is read as naming none.
- One copy at a time reads each running copy's start with sysctl (`kp_proc.p_starttime`): `launchDate` is nil for an
  app launchd starts directly. A copy whose start cannot be read is left out, and one that cannot read its own stays.
- The test hooks (`--test-hooks <dir>`, for the VM suite, and only then): `<dir>/menu.json` after each render (the
  menu, its icon badge and the status level); `<dir>/actions/<n>.json`, taken in the order of `n` once a second and
  removed when taken: `{"item": "quitApp"}` (an item's name: `startBosun`, `showProblems`, `openConsole`,
  `checkForUpdates`, `settings`, `updateBosun`, `help.guide|doctor|logs|uninstall`, `stopBosun`, `quitApp`; since
  bosun.app 0.1.3, [control-panel.md](control-panel.md)), done as if clicked when the menu has it enabled, or
  `{"answer": {"button": "<title>", "boxes": {"pauseMorning": true, "sleep": false}}}` for the open dialog (it
  waits for one); `<dir>/log.jsonl`, one object per line for each
  command run (`{"command": [...], "detached": false, "outcome": "exited 0"}`) and each address or file it would
  open (`{"open": "..."}`; with the hooks the app opens nothing).
- Start is `bosun morning --now --background`, run as a short command (the status timeout) and not started as a
  child: a process the app starts has the app as its parent, so the tmux server and the agents it starts would
  have bosun.app as their responsible process for the Mac's privacy prompts, and the grants would follow the app's
  signature. `--background` kickstarts a one-shot launchd job that does the morning run and returns at once; a
  non-zero exit shows its line. `bosun update --yes` stays a detached child (the panes' processes are the tmux
  server's children, and an update run as a launchd job could boot itself out when it reloads changed plists).
- The app's Swift is in three targets: `BosunMenuCore` is pure (no I/O: the contract, the menu, the flows, the
  coordinator that acts only through the protocols it is given, the dialogs' words, the poller's timing),
  `BosunMenuSystem` is what touches the system (running bosun, reading a process's start time, the files of the
  test hooks and of the `.command` scripts), and `BosunMenu` is AppKit. A fourth, `BosunMenuTestSupport` (the fake
  bosun the tests share), is a dependency of the test targets only, so the app never ships it. The coverage floor is 95% of each of the
  first two. Background work (the update checks, a failure being told, the start at launch) runs outside the
  status look, so a command that hangs never holds the next look, and a look that lands while the app's own quit
  runs is dropped.
- **The bundle and its pictures** (`app/build.sh`, `app/Resources/`, `tools/app_icons.py`). `app/build.sh
  [--identity <name>|-] [--out <dir>]` runs `swift build -c release --arch arm64`, assembles `bosun.app` in `<dir>`
  (default `app/dist`, ignored by git), signs the whole bundle, verifies it (`codesign --verify --deep --strict`) and
  writes `bosun-app-<version>.zip`. The bundle identifier is only `app/publisher.json`'s and the version only
  `app/VERSION`'s: the build fills them into `app/Resources/Info.plist.in` (`LSUIElement`, `LSMinimumSystemVersion`
  14.0, the icon) and lints the result with `plutil`. The signing identifier is the bundle identifier, passed with
  `codesign --identifier`, because `bosun app install` accepts a build only when it satisfies the Developer ID
  requirement for that identifier; a real identity also gets `--options runtime --timestamp` (the hardened runtime and
  a secure timestamp, which notarization needs), `-` is ad hoc. The zip is made with `ditto -c -k --keepParent` and
  without this Mac's extended attributes (`--norsrc --noextattr --noqtn`): without them a build made on a developer's
  Mac carries a `._` file beside every file of the bundle, which the provenance attribute causes.
  The build is made beside its output and moved in only when the bundle is signed and verified, after any bundle and
  zip of that version were removed: a failed build leaves no unsigned bundle and no stale one. `app/build.sh --zip
  <bosun.app> --out <dir>` is the one zip function on its own, for the release workflow to zip again after it staples
  the notarization ticket with the same flags.
- **`bosun app install --build`** runs `app/build.sh --identity - --out <a temporary folder>` and installs that app with
  no team check (the explicit development path, never inferred from an empty `team_id`), saying it is a development
  build; the folder is removed on every path. It says when the build starts (a cold build takes minutes) and, when it
  fails, shows the last 20 lines of the build's output. It builds the source of the bosun it runs from, so from an install
  that is the installed version's, and SwiftPM's `app/.build` stays in that version's folder: `.build` is one of
  `lib/checkout_work.py`'s `CACHES`, so the update's prune and uninstall do not count it as the person's work. `swift`, `iconutil`, `codesign` and `ditto` are tools of that run, so each
  has a stand-in in `tests/sandbox/macos/` and a real check in `tests/install_e2e.sh`.
- **The pictures** are made once, from the logo, by `tools/app_icons.py` (Pillow, in the dev group; by hand on any
  machine) and committed: the ten sizes of `AppIcon.iconset` (the logo on a white rounded tile, with the margin macOS
  leaves round its icons), and the menu bar template `MenuBarIcon.png` (18x18) and `MenuBarIcon@2x.png` (36x36). The
  template is black on clear with an alpha: the knot's two ribbons in black, the logo's dark outline and the light fill
  of its loops left clear, so the crossings stay readable at 18 points. The app loads both files as two
  representations of one 18-point template image; with no bundle (run from `swift run`) it shows a system symbol.

- **After the final review of part 2** (2026-11-13):
  - Start is for a bosun that is not running: stopped, or red with `running` false (no window open: never started
    today, the morning run failed), or a quit that did not finish (the CLI's own way out is `bosun start`, and a
    click is the person's choice). It is greyed on a status that is not current (kept after a look that timed out).
    The start at launch is narrower: only with `running` false, on a current status, so opening the app never runs
    the morning while windows are open, the unfinished quit included. A red bosun with its windows open (an
    error-level finding) or with its windows unread offers its problems
    and no Start. `running` is new in `bosun status --json`; the app reads its absence as not known.
  - A `level` the app does not know is shown as a warning (yellow, Show What's Wrong…, no Start), not as "cannot be
    reached". A link that cannot be run is "bosun cannot be run"; "cannot be reached" (a status that could not be
    had) offers Run bosun doctor, which is what finds out why.
  - Quit: only a plan's `failed` object offers Stop Now; a refusal on a non-zero exit only says why. A plan that did
    not answer in time, or failed with no object, is the "cannot say what quitting would stop" dialog too, which now
    also has "Quit bosun.app" (only the app goes). While `bosun quit` runs, a line under the status says what it
    waits for.
  - "Update bosun…" (bosun speaks a newer contract) is greyed while an update is under way, says that `bosun app
    update` brings the app when bosun is already current, and an update it started that cannot be watched (no
    readable status) is let go quietly when its grace runs out. An update's grace is cancelled when the update
    leaves `starting`, so an earlier grace never fires for a later start. A check the person asked for that found an
    update is never "up to date". Open at Login is greyed while it is switched, and a reading of it begun before the
    switch is dropped. A second copy started at the same moment as the first looks again three seconds on, and the
    younger one exits.
  - The update's rehearsal (`update --dry-run`) is given 120 seconds, not 30: it fetches as an update does.

## The Mac VM runs of part 1 (2026-11-13)

`tests/sandbox.sh mac run` (`tests/install_e2e.sh`) and `work` (`tests/work_e2e.sh`) check the commands on a real
macOS, where the unit and smoke suites cannot:

- **The console job** with `BOSUN_CONSOLE_ALWAYS=1`: loaded from a state folder with no `console/`, it runs nothing;
  `bosun start`'s marker starts it within seconds and the console answers its API; with the marker removed the job
  stays stopped after `launchctl kill TERM` and after being booted out and loaded again (no `RunAtLoad`); another
  `bosun start` brings it back.
- **`bosun quit --stop-now --pause-morning --sleep`** leaves no tmux server, no caffeinate and no console process; the
  watchdog's next run, kickstarted by launchd, logs that it skipped, and so does the kickstarted morning job (its
  start is paused); `bosun status --json` says stopped, with the morning paused; `bosun morning --now` brings the
  windows and the console back and ends the quit.
- **Releases:** the fresh install runs on the default `releases` channel, from an origin that has a release tag, which
  `get.sh` installs; `bosun update --check --json` reads the next one (tagged on the patch commit) and its notes from the
  tag's message; `--skip` marks it skipped and still available; `bosun update --yes` moves to it, the jobs keep naming
  the install path, and the console job is restarted. The work run has no channel exported: it installs from a
  branch (`BOSUN_BRANCH`), so `init` writes `BOSUN_UPDATE_CHANNEL="main"`, which the updates after it go by.
- **`launchctl procinfo`** needs root (`This subcommand requires root privileges: procinfo`, so the check retries with
  `sudo -n`) and prints `responsible pid = <pid>` at the start of a line. A process started over ssh has the
  `sshd-session` of the login as its responsible process, one of its caller's parents; the tmux server of
  `bosun morning --now --background` is its own responsible process (launchd's job started it), so none of the caller's.
- **`spctl`:** a Tart VM has assessments off (`override=security disabled`: it accepts any app), so the test turns them on
  (`spctl --global-enable`) before it checks that an ad hoc app is rejected.
- **`git ls-remote` of a bundle** lists an annotated tag's own object and no peeled `^{}` line, unlike GitHub. The
  release check and the update peel it themselves, locally, after fetching the tag (`refs/remotes/origin/release^{commit}`),
  so a bundle, or a mirror made from one, is read as rightly as GitHub: `tests/unit/test_update_lookup.py` runs both
  against a real bundle. The VM's origin is a bare repository, as GitHub's is, which is the closer stand-in.

## The Mac VM run of the app (2026-11-13)

`tests/sandbox.sh mac app` (`tests/app_e2e.sh`) drives the real bosun.app on a clone of the developer's Mac through its
test hooks (`menu.json`, `actions/`, `log.jsonl`), `bosun status --json`, `ps` and `launchctl`, in two parts with a restart
of the Mac between them. What it showed that the unit and smoke suites could not:

- **The desktop session.** A clone started with `--no-graphics` still has the auto-login session (loginwindow, the
  window server, the Dock and Finder), so the status item has somewhere to be; `open <app> --args --test-hooks <dir>`
  from the ssh login starts the app with launchd as its parent. The restart brings the session back by itself, and
  launchd's login job starts the app (`--at-login`, no hooks) at it.
- **Automation.** Asking the app to quit with `osascript -e 'tell application id "<bundle id>" to quit'`, which
  `bosun app update`, `bosun app remove` and uninstall do, raised **no Automation prompt and no -1743**, from the ssh
  login, from the update the app itself started (a child of the app: `tests/sandbox/update_quit_probe.sh` makes the next
  version's update ask first) and from `bosun uninstall`: exit 0 in a second, the app handled "Quit AppleEvent", no
  `UserNotificationCenter` process, no `kTCCServiceAppleEvents` request in the TCC log. The control, `tell application
  "Finder" to get name of startup disk` from the same login, hung for the two minutes of the Apple Event timeout
  (-1712) behind a prompt nobody answered, so the clone does enforce Automation for other events: the quit event itself
  is not prompted for.
- **The menu's own checks** are what the design says: yellow for the watchdog's job booted out (which no check of the
  watchdog can say: `bosun status` reads its launchd job through `watchdog --facts` and its last run, the later of
  its last full run and its output file's time, since a run that skips in a quit or an update's hold writes a line
  there; a quit stays grey) and for a log's ERROR line, the update item reading "Update Available: <version>…" while the offer is open and
  "Updating… waiting for 1 window" while a busy window is waited for (the install link is already switched by then), the
  quit's second dialog with a 0-minute wait finding the agent still busy and its third dialog ending in the stop.
- **A checkout's history is not a release origin.** `git fetch` of a checkout into the VM's origin follows the tags of
  the history it brings, and this checkout's history holds the project's real releases: the newest of them, not the
  test's, was installed. The origin is fetched with `--no-tags`.
- **`bosun stop` leaves the console's marker**, so the console's job runs again at login; only a quit removes it.
- **A schedule that starts at 00:00** makes `bosun doctor` fail its wake check (`pmset` prints 0:01AM where it expects
  12:01AM), so the run's schedule starts at 02:00.
- **The first direct run of a copied `app/build.sh`** (in `tests/install_e2e.sh`, after the test turned the Mac's
  assessments on) exits 1 and says nothing, not even its own failure line (`set -E` and an ERR trap make every failure
  name its line), and not even for `--bogus`, which only prints its usage; the first run of it, whichever copy, and no
  other: a trivial script run first, `/bin/bash`, python3 and every later run of any copy were all fine. The cause is
  outside the script (probably Gatekeeper's first look at it), so the test makes one run that may fail first. A user's
  `bosun app install --build` runs the script directly too; it has not been tried in a clone.
