#!/bin/bash
# Usage: tests/app_e2e.sh before-reboot | after-reboot
#
# bosun.app on a real Mac, driven through every state and choice of its menu (docs/design/menu-bar.md): the
# app is started with `--test-hooks <dir>`, which makes it write its menu to menu.json after each render, take
# the clicks and the answers to its dialogs from actions/<n>.json, and log every command it runs and every address
# it would open to log.jsonl. The checks read those, `bosun status --json`, `ps`, launchctl and the tools of the
# desktop. It needs a logged-in desktop session (the status item), so it runs only in the throwaway Mac of
# `tests/sandbox.sh mac app`, which starts it in two halves with a restart of the Mac between them: the half
# before keeps its counts in ~/.app-e2e-results, the half after adds to them and ends with the summary.
#
# In parts, the `part` lines at the end (tests/sandbox/e2e_parts.sh): E2E_PARTS names the ones a run runs
# (tests/sandbox/mac.sh app --only, --changed); empty, all of them. The restart is the part `reboot`: without it,
# mac.sh restarts nothing and the half before ends with the summary.
#
# BOSUN_E2E_APP_FROM=build (the default): the app is the ad hoc one app/build.sh made, copied in as ~/e2e/app.zip
# and placed in ~/Applications the way `bosun app install` places an app (`bosun init` cannot offer an app that is
# not the publisher's: there is no Team ID), BOSUN_MENU_APP and the console's job set as `bosun init` sets them
# with the app. release: `bosun init` installs the published, notarized app, as a person gets it, and the suite
# checks Gatekeeper accepts it and init turned Open at Login on, then turns it off for the driven steps, through
# the Settings window's switch (that run needs a release and a Team ID in app/publisher.json).
#
# The control panel (docs/design/control-panel.md): Stop bosun… leaves the app with the grey stopped menu, Quit
# bosun.app's Leave bosun Running leaves bosun running, the Settings window's Save moves the morning job, outside
# the hours the menu says Resting with the next start and, after Start bosun now, starting (green, no Start), a
# reload of the jobs after a stop starts nothing, and the restart in the hours starts bosun at login.
#
# Checks pass shell snippets to `bash -c '...' _ args`; their $ must not expand here.
# shellcheck disable=SC2016
set -uo pipefail
# The guard (it refuses to run anywhere else), the checks and the steps tests/install_e2e.sh shares.
source "$(dirname "$0")/sandbox/e2e_lib.sh" || exit 1

PART="${1:-}"
FROM="${BOSUN_E2E_APP_FROM:-build}"
BOSUN="$HOME/.local/bin/bosun"
HOOKS="$HOME/menu-hooks" # no bosun in its name: the last check looks for what bosun left
APP="$HOME/Applications/bosun.app"
APP_EXEC="$APP/Contents/MacOS/bosun"
APP_JOB="$LABEL.app"
APP_PLIST="$HOME/Library/LaunchAgents/$APP_JOB.plist"
LOGIN_JOB="$LABEL.login" # bosun's own login job (BOSUN_START_AT_LOGIN), not the app's
MORNING_PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
RESULTS="$HOME/.app-e2e-results"
STAND_IN="$HOME/.sandbox/claude"
WAIT_POLL=100 # seconds: the app asks for the status every 30, and a check on it may follow a change by that long

# ---- the app: its processes, its menu, its actions and its log -----------------------------------------------

app_pids() { pgrep -f "^$APP_EXEC( |\$)"; }
app_running() { app_pids >/dev/null; }
app_gone() { ! app_running; }
app_count() { app_pids | wc -l | tr -d ' '; }
app_parent_is_launchd() { [ "$(ps -o ppid= -p "$(app_pids | head -1)" | tr -d ' ')" = 1 ]; }
launch_app() { # with the hooks, from a fresh menu.json: `open`, as a person opens it
  mkdir -p "$HOOKS"
  rm -f "$HOOKS/menu.json"
  open "$APP" --args --test-hooks "$HOOKS"
}

menu_says() { jq -e "$1" "$HOOKS/menu.json" >/dev/null 2>&1; } # <jq filter over menu.json>
menu_title() {                                                 # <item id>: its title, whichever section or submenu it is in; empty when the menu has none
  jq -r --arg id "$1" '[.sections[][] | recurse(.children[])] | map(select(.id == $id)) | first | .title // empty' "$HOOKS/menu.json" 2>/dev/null
}
menu_title_is() { [ "$(menu_title "$1")" = "$2" ]; }
menu_title_starts() { [[ "$(menu_title "$1")" == "$2"* ]]; }
menu_green() { menu_says '.level == "ok" and .header.dot == "green"'; }
menu_green_with_windows() { menu_green && menu_says '.header.detail | any(test("[0-9]+ windows? (is|are) open"))'; }
menu_stopped() { menu_says '.level == "stopped" and .header.dot == "grey"'; }
menu_matches_status() { # what the menu says is what `bosun status --json` says
  [ "$("$BOSUN" status --json | jq -c '[.level, .sentence, .detail]')" = "$(jq -c '[.level, .header.sentence, .header.detail]' "$HOOKS/menu.json")" ]
}

act() { # <json>: the next action for the app, written whole and then given its name (it takes <n>.json, in order)
  local n
  mkdir -p "$HOOKS/actions"
  n="$(($(cat "$HOOKS/.n" 2>/dev/null || echo 0) + 1))"
  echo "$n" >"$HOOKS/.n"
  printf '%s\n' "$1" >"$HOOKS/actions/$n.tmp" && mv "$HOOKS/actions/$n.tmp" "$HOOKS/actions/$n.json"
}
click() { act "$(jq -cn --arg item "$1" '{item: $item}')"; } # <item name>
reply() {                                                    # <button> [<the boxes, as JSON>]
  local boxes="${2:-}"
  [ -n "$boxes" ] || boxes='{}'
  act "$(jq -cn --arg b "$1" --argjson boxes "$boxes" '{answer: {button: $b, boxes: $boxes}}')"
}
actions_taken() { [ -z "$(ls "$HOOKS/actions" 2>/dev/null)" ]; }
# The rest of a step skipped, and what it left queued dropped: the app takes an answer only while a dialog is open,
# and holds every action after it until then, so an answer queued for a click the app missed would wait for a
# dialog that never opens and fail every later step of the run, not this one alone.
cut_short() { # <step> <why>
  local left
  left="$(find "$HOOKS/actions" -name '*.json' -exec basename {} \; 2>/dev/null | sort -n | paste -sd ' ' -)"
  echo "  note  $1: the rest of it is skipped ($2)${left:+; dropped the actions the app did not take: $left}"
  rm -f "$HOOKS/actions/"*.json
}

log_count() { wc -l <"$HOOKS/log.jsonl" 2>/dev/null | tr -d ' ' || echo 0; }
log_has() { # <lines to skip> <jq test on one entry>: an entry after the first <lines to skip> is so
  tail -n +"$(($1 + 1))" "$HOOKS/log.jsonl" 2>/dev/null | jq -e -s "any(.[]; $2)" >/dev/null
}
log_has_no_errors() { # <lines to skip>: nothing the app itself could not do (a hook's error) after them
  ! tail -n +"$(($1 + 1))" "$HOOKS/log.jsonl" 2>/dev/null | jq -e -s 'any(.[]; .error? != null)' >/dev/null
}
last_opened() { jq -r 'select(.open? != null) | .open' "$HOOKS/log.jsonl" | tail -1; }
# Whether the last script the app opened in Terminal runs `bosun <args>`: its command line, unquoted by xargs.
last_script_runs() { # <bosun's args, as one string>
  local script
  script="$(last_opened)"
  [[ "$script" == *.command ]] && [[ "$(sed -n 2p "$script" | xargs)" == *"/bosun $1" ]]
}

# The stand-in agent of a window: idle, or busy (a turn that goes on), read again every second.
agent() { mkdir -p "$STAND_IN" && echo "$2" >"$STAND_IN/$1.mode"; } # <window> idle|busy
busy_in_plan() { "$BOSUN" quit --plan --json | jq -e '.busy | index("acme-api")' >/dev/null; }

# ---- setting the Mac up ----------------------------------------------------------------------------------------

set_env() { # <KEY> <value>: in bosun.env, as bosun init writes it (replaced, or added)
  if grep -q "^$1=" "$CONFIG/bosun.env"; then
    sed -i '' "s|^$1=.*|$1=\"$2\"|" "$CONFIG/bosun.env"
  else
    printf '%s="%s"\n' "$1" "$2" >>"$CONFIG/bosun.env"
  fi
}

# The Mac's time zone, chosen so that its local time is about noon whatever the hour the run starts at: the schedule
# below is all day but for the night, and the checks that the hours decide (the watchdog's alert held no longer, the
# restart in the hours that starts bosun at login) must not depend on when the run happens. Etc/GMT-N is N hours
# ahead of UTC (POSIX's sign). launchd most likely goes on with the zone it started with until the restart (inferred,
# not seen), so the run never moves the clock.
about_noon() { [ "$((10#$(date +%H)))" -ge 11 ] && [ "$((10#$(date +%H)))" -le 13 ]; }
pin_the_hour() {
  local offset zone
  offset=$((12 - 10#$(date -u +%H)))
  if [ "$offset" -ge 0 ]; then zone="Etc/GMT-$offset"; else zone="Etc/GMT+${offset#-}"; fi
  # systemsetup may not know the Etc zones (and exits 0 when it refuses): then the link it would make, made here
  sudo systemsetup -settimezone "$zone" </dev/null >/dev/null 2>&1
  about_noon || sudo ln -sf "/var/db/timezone/zoneinfo/$zone" /etc/localtime
  check "the Mac's local time is about noon (time zone $zone): $(date '+%H:%M %Z')" about_noon
}

# bosun init's answers: the one repo window, the schedule open from 02:00 to 23:59 every day (not from 00:00, whose wake
# `bosun doctor` reads as 12:01AM where pmset says 0:01AM) and no learning.
init_with_answers() {
  local menu_app=false answers="$OUT/answers.json"
  [ "$FROM" = release ] && menu_app=true
  jq -n --argjson app "$menu_app" '{repos: [{dir: "~/Development/acme-api"}], days: "MTWRFSU", start: "02:00",
    until: "23:59", learning: false, menu_app: $app}' >"$answers"
  check "bosun init --answers: the window acme-api, the schedule all day (menu_app: $menu_app)" bash -c '
    "$1" init --force --answers "$2" >"$3" 2>&1 || { tail -15 "$3"; exit 1; }' _ "$BOSUN" "$answers" "$OUT/init.txt"
  check "... sessions.yml has the window" grep -q "name: acme-api" "$CONFIG/sessions.yml"
}

# What `bosun init` sets with the app, which an app that is not the publisher's cannot be offered by it: the app's
# key, the console's job (install.sh loads it), and a quit that does not wait for busy agents (a 0-minute wait,
# the busy-agent steps' second dialog).
settings_for_the_app() {
  set_env BOSUN_QUIT_WAIT_MINUTES 0
  [ "$FROM" = release ] || {
    set_env BOSUN_MENU_APP 1
    set_env BOSUN_CONSOLE_ALWAYS 1
    check "install.sh loads the console's job, as bosun init does with the app" bash -c '"$1/install.sh" >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$DIR" "$OUT/install-again.txt"
  }
  check "bosun.env says the app is wanted, the console always on, and a quit that waits 0 minutes" bash -c '
    grep -qx "BOSUN_MENU_APP=\"1\"" "$1" && grep -qx "BOSUN_CONSOLE_ALWAYS=\"1\"" "$1" && grep -qx "BOSUN_QUIT_WAIT_MINUTES=\"0\"" "$1"' _ "$CONFIG/bosun.env"
}

# The app as `bosun app install` leaves it, from the zip app/build.sh made (the test's own tarball holds no app/).
place_built_app() {
  mkdir -p "$HOME/Applications"
  check "the built app unpacks with ditto into ~/Applications" ditto -x -k "$ROOT/app.zip" "$HOME/Applications"
  check "... it is one signed bundle (codesign --verify --deep --strict)" codesign --verify --deep --strict "$APP"
  check "... and it is not notarized (an ad hoc build: spctl does not say Notarized Developer ID)" bash -c '
    ! spctl --assess --type execute -vv "$1" 2>&1 | grep -qx "source=Notarized Developer ID"' _ "$APP"
}

# --from release: bosun init installed the notarized app, and opened it at login at once. What a person gets.
# Then that copy is quit, and step 1 turns Open at Login off through the Settings window's switch, so the driven
# steps go on where they go on with a built app: step 4 checks that an update does not make the login job, and
# step 7 turns it on again from the Settings window.
check_the_release() {
  spctl --status | grep -q "assessments enabled" || { sudo spctl --global-enable && echo "  note  assessments were disabled on this Mac: enabled"; }
  check "Gatekeeper accepts the download: source=Notarized Developer ID" bash -c 'spctl --assess --type execute -vv "$1" 2>&1 | grep -qx "source=Notarized Developer ID"' _ "$APP"
  check "... and the app carries no quarantine mark, so it starts with no prompt" bash -c '! xattr -p com.apple.quarantine "$1" 2>/dev/null' _ "$APP"
  check "bosun init turned Open at Login on" test -f "$APP_PLIST"
  check "... which started the app: it runs" wait_for 60 app_running
  python3 "$DIR/lib/app_install.py" quit >/dev/null 2>&1
  check "the app, without hooks, is quit again, for the one that is driven" wait_for 60 app_gone
}

app_is_installed() {
  check "bosun app status --json: the app is installed, at the version the install wants, in ~/Applications" bash -c '
    "$1" app status --json | jq -e --arg path "$2" ".contract == 1 and .installed != null and .installed == .wanted and .path == \$path"' _ "$BOSUN" "$APP"
}

# ---- 1. install, the app launched, its menu green with the windows -------------------------------------------

install_with_the_app() {
  a_new_machine
  pin_the_hour
  follow_what_it_says
  install
  check "... versions side by side, the install path a link to the version in use" side_by_side
  init_with_answers
  settings_for_the_app
  if [ "$FROM" = release ]; then check_the_release; else place_built_app; fi
  app_is_installed
}

step_1() {
  echo "1. bosun is up, the app is opened: its menu is green, with the windows"
  check "bosun morning --now --awake-minutes 30 brings the windows up, with a keep-awake" "$BOSUN" morning --now --awake-minutes 30
  check "... the orchestrator's window and the repo's" bash -c 'tmux -L bosun list-windows -t "=bosun" -F "#{window_name}" | grep -qx orchestrator && tmux -L bosun list-windows -t "=bosun" -F "#{window_name}" | grep -qx acme-api'
  check "... and the console's job runs" wait_for 30 console_answers
  launch_app
  check "the app runs, started by Launch Services (open): launchd is its parent, not this login" wait_for 30 app_parent_is_launchd
  check "... and writes its menu: the hooks' menu.json" wait_for 60 menu_says '.level != null'
  check "its menu is green, and says the windows are open" wait_for "$WAIT_POLL" menu_green_with_windows
  jq -c '.header' "$HOOKS/menu.json" | sed 's/^/  note  the header: /'
  check "... what bosun status --json says: the level, the sentence and the lines" wait_for 60 menu_matches_status
  check "... Open Console, Stop bosun… and Quit bosun.app are in it, all enabled" menu_says '[.sections[][] | recurse(.children[]) | select(.id == "openConsole" or .id == "stopBosun" or .id == "quitApp")] | map(.enabled) == [true, true, true]'
  check "... and there is no Start (bosun runs) nor What's Wrong (nothing is)" bash -c '! jq -e "[.sections[][] | .id] | any(. == \"startBosun\" or . == \"showProblems\")" "$1"' _ "$HOOKS/menu.json"
  check "the app has not run anything but reading: status, the app's state and the update check" bash -c '
    jq -s -e "[.[] | select(.command != null) | .command[0]] | unique - [\"status\", \"app\", \"update\"] | length == 0" "$1"' _ "$HOOKS/log.jsonl"
  if [ "$FROM" = release ]; then open_at_login_off; fi
}

# Open at Login, which bosun init turned on with the released app, off again through the Settings window's switch
# (the hooks' settings action): the app runs `bosun app login off`, and the window shows what bosun then reads.
open_at_login_off() {
  local mark
  mark="$(log_count)"
  act '{"settings": {"openAtLogin": false}}'
  check "the Settings window's Open at Login switch, turned off: the app ran bosun app login off" wait_for 60 log_has "$mark" '.command == ["app", "login", "off"] and .outcome == "exited 0"'
  check "... the login job's plist is gone, and the job is not loaded" bash -c 'test ! -e "$1" && ! launchctl print "$2/$3" >/dev/null 2>&1' _ "$APP_PLIST" "$DOMAIN" "$APP_JOB"
  check "... bosun app status --json says login false" bash -c '"$1" app status --json | jq -e ".login == false"' _ "$BOSUN"
  check "... and the window shows it off" wait_for 30 menu_says '.settings.open_at_login == false'
}

# ---- 2. a problem: yellow, "Show What's Wrong…" lists it; and back --------------------------------------------

an_error_line() { printf '%s [checkin] ERROR: the app suite made this up\n' "$(date '+%Y-%m-%d %H:%M:%S')"; }
no_start_logged() { ! log_has "$1" '.command == ["morning", "--now", "--background"]'; } # <lines to skip>
# what is wrong is offered, and no Start: bosun runs, whatever its level (the watchdog's job is booted out here)
problems_and_no_start() {
  menu_says '(.level == "warning" or .level == "error") and ([.sections[][] | .id] | (index("showProblems") != null and index("startBosun") == null))'
}

clear_warnings() { # <log>: What's Wrong's Clear hides the ERROR line, and a new one shows
  local mark
  mark="$(log_count)"
  click showProblems
  reply "Clear"
  check "What's Wrong's Clear runs bosun status --clear" wait_for 60 log_has "$mark" '.command == ["status", "--clear", "--json"] and .outcome == "exited 0"'
  check "... and the menu is green, the line still in the log" wait_for "$WAIT_POLL" menu_green_with_windows
  check "... a new ERROR line shows again" bash -c 'printf "%s\n" "$2" >>"$3" && "$1" status --json | jq -e ".level == \"warning\""' _ "$BOSUN" "$(an_error_line)" "$1"
}

a_failed_run() { # <seconds ahead>: a morning run that reported problems, at now plus that, in today's morning log
  local day at
  day="$(date +%F)"
  at="$(date -v+"$1"S '+%Y-%m-%d %H:%M:%S')"
  printf '%s\n' "$at [morning] === morning run (trigger=app-suite, session=main, dry_run=0) ===" \
    "$at [setup] FAIL: the app suite made this up" \
    "$at [morning] morning run finished with problems: the app suite made this up" >>"$STATE/logs/morning-$day.log"
}

menu_red() { menu_says '.level == "error" and .header.dot == "red"'; }

clear_an_error_that_is_over() { # What's Wrong's Clear hides a morning run's failure, which is over; a later one shows
  local mark
  a_failed_run 0
  check "a morning run that reported problems turns the menu red" wait_for "$WAIT_POLL" menu_red
  check "... bosun status --json says it is over, and Clear may hide it" bash -c '"$1" status --json | jq -e "(.problems | any(startswith(\"Over, last at \"))) and .clearable >= 1"' _ "$BOSUN"
  mark="$(log_count)"
  click showProblems
  reply "Clear"
  check "What's Wrong's Clear runs bosun status --clear" wait_for 60 log_has "$mark" '.command == ["status", "--clear", "--json"] and .outcome == "exited 0"'
  check "... and the menu is green, the failed run still in the log" wait_for "$WAIT_POLL" menu_green_with_windows
  a_failed_run 2 # after the clear, which hides only what happened up to it
  check "... a later run that fails the same day turns it red again" wait_for "$WAIT_POLL" menu_red
}

step_2() {
  local log="$STATE/logs/checkin.log" mark plist="$HOME/Library/LaunchAgents/$LABEL.watchdog.plist"
  echo "2. the watchdog's job booted out, and an ERROR line in a log: yellow, Show What's Wrong lists it; put right: green"
  mark="$(log_count)"
  check "the watchdog's job is loaded, and its plist is in LaunchAgents" bash -c 'launchctl print "$1/$2" >/dev/null && test -f "$3"' _ "$DOMAIN" "$LABEL.watchdog" "$plist"
  launchctl bootout "$DOMAIN/$LABEL.watchdog"
  check "booted out, the menu turns yellow, with a warning" wait_for "$WAIT_POLL" menu_says '.level == "warning" and .header.dot == "yellow" and .icon_badge == "warning"'
  check "... bosun status --json says the same, and names the job" bash -c '"$1" status --json | jq -e ".level == \"warning\" and (.problems | any(contains(\"watchdog job is not loaded\")))"' _ "$BOSUN"
  check "... and the menu has Show What's Wrong…" menu_title_is showProblems "Show What's Wrong…"
  click showProblems
  reply OK
  check "choosing it opens the dialog, and OK closes it (both actions taken)" wait_for 30 actions_taken
  check "... with no error of the app's in its log" log_has_no_errors "$mark"

  # bosun runs, with something wrong: the watchdog booted out, and an ERROR line. Whether the line is an error (the
  # watchdog's log-errors finding, which needs the baseline of an earlier run of it) or a warning (status's own scan
  # of the last hour) depends on whether the watchdog has scanned the logs before, which this step does not decide,
  # so it asserts what it is for: bosun runs, the menu offers what is wrong and never Start, and the app opened
  # again on it starts nothing. The level seen is noted
  an_error_line >>"$log"
  check "an ERROR line with the watchdog booted out: bosun status says it runs, with something wrong" wait_for 60 bash -c '"$1" status --json | jq -e "(.level == \"warning\" or .level == \"error\") and .running == true"' _ "$BOSUN"
  echo "  note  bosun status: $("$BOSUN" status --json | jq -c '[.level, .sentence, .running]')"
  check "... the menu offers Show What's Wrong… and no Start bosun (bosun runs)" wait_for "$WAIT_POLL" problems_and_no_start
  kill "$(app_pids | head -1)" # only the app: bosun is not its child, and runs on
  check "the app ended (bosun runs on)" wait_for 30 app_gone
  mark="$(log_count)"
  launch_app
  check "opened again while bosun runs, the app shows its problems and no Start" wait_for 60 problems_and_no_start
  jq -c '[.level, .header.sentence]' "$HOOKS/menu.json" | sed 's/^/  note  the menu it opened with: /'
  sleep 10 # a dwell, on purpose: a start at launch is decided on the first status, which the menu above shows
  check "... and starts nothing: no morning --now --background since it opened" no_start_logged "$mark"
  sed -i '' '/the app suite made this up/d' "$log"
  check "the line removed, the menu is yellow again (the watchdog is still booted out)" wait_for "$WAIT_POLL" menu_says '.level == "warning" and .header.dot == "yellow"'

  launchctl bootstrap "$DOMAIN" "$plist"
  check "the job loaded again, the menu is green again" wait_for "$WAIT_POLL" menu_green_with_windows
  check "... and Show What's Wrong is gone from it" bash -c '! jq -e "[.sections[][] | .id] | any(. == \"showProblems\")" "$1"' _ "$HOOKS/menu.json"

  an_error_line >>"$log"
  check "an ERROR line in a bosun log turns it yellow too" wait_for "$WAIT_POLL" menu_says '.level == "warning" and .header.dot == "yellow"'
  check "... bosun status --json names the line" bash -c '"$1" status --json | jq -e ".problems | any(contains(\"made this up\"))"' _ "$BOSUN"
  check "... a warning Clear can hide" bash -c '"$1" status --json | jq -e ".clearable >= 1"' _ "$BOSUN"
  if [ "$FROM" = release ]; then
    echo "  note  Clear not driven: the released app predates it" # until the next app release
  else
    clear_warnings "$log"
  fi
  sed -i '' '/the app suite made this up/d' "$log"
  check "the line removed, the menu is green again" wait_for "$WAIT_POLL" menu_green_with_windows

  if [ "$FROM" = release ]; then
    echo "  note  Clear of an error that is over not driven: the released app predates it"
  else
    clear_an_error_that_is_over
    sed -E -i '' '/app-suite|the app suite made this up/d' "$STATE/logs/morning-$(date +%F).log"
    check "the failed runs removed, the menu is green again" wait_for "$WAIT_POLL" menu_green_with_windows
  fi
}

# ---- 3. Open Console -------------------------------------------------------------------------------------------

step_3() {
  local mark url port jar="$OUT/console.jar"
  echo "3. Open Console: the address it opens answers with its token"
  mark="$(log_count)"
  click openConsole
  check "the app asks bosun for the address and opens it (logged: the hooks open nothing)" wait_for 60 log_has "$mark" '.command == ["console", "--url"] and .outcome == "exited 0"'
  check "... an http address on this Mac, with a token" wait_for 30 bash -c 'last="$(jq -r "select(.open? != null) | .open" "$1" | tail -1)"; [[ "$last" =~ ^http://127\.0\.0\.1:[0-9]+/\?t=[A-Za-z0-9_-]+$ ]]' _ "$HOOKS/log.jsonl"
  url="$(last_opened)"
  port="$(sed -E 's#^http://127\.0\.0\.1:([0-9]+)/.*#\1#' <<<"$url")"
  check "curl with the token gets the console's page" bash -c 'curl -sfL -c "$2" "$1" | grep -qi "<html"' _ "$url" "$jar"
  check "... and with the cookie it set, its API answers" bash -c 'curl -sf -b "$2" "http://127.0.0.1:$1/api/version" >/dev/null' _ "$port" "$jar"
  check "... without the token it does not" bash -c '[ "$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$1/api/version")" != 200 ]' _ "$port"
  step_3_windows
}

# Open Orchestrator and Attach to Session: each opens Terminal on a script that runs bosun attach (the hooks log the
# open and open nothing).
step_3_windows() {
  local mark
  check "Open Orchestrator and Attach to Session are in the menu, enabled while bosun runs" menu_says '[.sections[][] | select(.id == "openOrchestrator" or .id == "attachSession") | .enabled] == [true, true]'
  check "... bosun status --json names the orchestrator's window" bash -c '"$1" status --json | jq -e ".orchestrator == \"orchestrator\""' _ "$BOSUN"
  mark="$(log_count)"
  click openOrchestrator
  check "Open Orchestrator opens a script that runs bosun attach orchestrator" wait_for 30 last_script_runs "attach orchestrator"
  click attachSession
  check "Attach to Session opens one that runs bosun attach" wait_for 30 last_script_runs "attach"
  check "... with no error of the app's in its log" log_has_no_errors "$mark"
}

# ---- 4. Check for Updates, the offer, the plan, the update and its wait ----------------------------------------

the_menu_has_the_update_title() { menu_title_starts checkForUpdates "$1"; } # <start of the title>
# The event a Check for Updates click brings: since <log mark> the app ran the update check, bosun answered it, and
# the item offers <version> with the menu's update badge. Its dialog is answered only after it (cut_short).
update_offered() { # <log mark> <version>
  log_has "$1" '.command == ["update", "--check", "--json"] and .outcome == "exited 0"' &&
    jq -e --arg v "$2" '(([.sections[][] | select(.id == "checkForUpdates")] | first | .title | startswith("Update Available: " + $v)) and .icon_badge == "update")' "$HOOKS/menu.json" >/dev/null
}
# The offer's flow runs, so its dialog is open or about to be: the item reads Update Available for <version> and is
# greyed, as every item that starts a flow is while one runs (never the case in .available with no flow).
offer_flow_runs() { # <version>
  jq -e --arg v "$1" '[.sections[][] | select(.id == "checkForUpdates")] | first | ((.title | startswith("Update Available: " + $v)) and .enabled == false)' "$HOOKS/menu.json" >/dev/null
}
# The event the Update Now answer waits on, once the offer came (update_offered): the offer's dialog. A click taken
# while the app's own background check runs starts no check of its own (UpdateFlow ignores a check asked during one)
# and ends its flow at once, so that check's offer comes as the badge alone, with no dialog; the item it became is
# then clicked, which opens the offer without another check. <step> names the step in what it says.
offer_dialog_comes() { # <version> <step>
  if ! offer_flow_runs "$1"; then
    echo "  note  $2: the offer came with no dialog (the click met the app's background check): clicking Update Available"
    click checkForUpdates
  fi
  check "... the offer's dialog is open: its flow runs, the item greyed" wait_for 60 offer_flow_runs "$1"
  offer_flow_runs "$1"
}

step_4() {
  local next="v2026.11.02" mark commit
  echo "4. a newer release: Check for Updates offers it, Update Now runs it, the menu shows it waiting"
  check "the next release is made: the patch commit, tagged $next, in the origin" a_next_release "$next"
  commit="$(git -C "$OUT/next" rev-parse HEAD)"
  agent acme-api busy
  check "a busy agent in acme-api (the update waits for it)" wait_for 60 busy_in_plan
  "$BOSUN" update --dry-run 2>&1 | sed 's/^/  note  the plan: /'
  mark="$(log_count)"
  check "the menu's update item is a plain check before" menu_title_is checkForUpdates "Check for Updates…"
  click checkForUpdates
  check "Check for Updates finds $next: the app ran the update check, which bosun answered, the item reads Update Available, and the menu has the update badge" wait_for "$WAIT_POLL" update_offered "$mark" "$next"
  if ! update_offered "$mark" "$next"; then
    agent acme-api idle
    cut_short "step 4" "the click brought no update offer"
    return
  fi
  if ! offer_dialog_comes "$next" "step 4"; then
    agent acme-api idle
    cut_short "step 4" "the offer's dialog did not open"
    return
  fi
  reply "Update Now"
  reply "Update"
  check "the offer is answered Update Now, the plan Update (both taken)" wait_for 90 actions_taken
  if ! actions_taken; then
    agent acme-api idle
    cut_short "step 4" "no dialog took the answers"
    return
  fi
  check "... the app asked bosun for the plan, then started the update, detached" wait_for 30 log_has "$mark" '.command == ["update", "--yes"] and .detached == true and .outcome == "started"'
  check "... the plan was asked first: update --dry-run --json" log_has "$mark" '.command == ["update", "--dry-run", "--json"] and .outcome == "exited 0"'
  check "the menu shows the update waiting for the busy window" wait_for "$WAIT_POLL" menu_title_is checkForUpdates "Updating… waiting for 1 window"
  check "... and bosun status --json says an update is running, waiting for acme-api" bash -c '"$1" status --json | jq -e ".update.waiting_for | index(\"acme-api\")"' _ "$BOSUN"
  check "... the install already points at the next release: the link is switched first, and the busy window is what is waited for" test "$(version_in_use)" = "$commit"
  agent acme-api idle
  check "the agent idle, the update finishes: the version in use is the next release's" wait_for 240 bash -c 'test "$(git -C "$(cd "$1" && pwd -P)" rev-parse HEAD)" = "$2"' _ "$DIR" "$commit"
  check "... bosun update --check --json: $next installed, up to date" wait_for 60 bash -c '
    "$1" update --check --json | jq -e --arg v "$2" ".installed.version == \$v and .available == false and .error == null"' _ "$BOSUN" "$next"
  check "... and the menu is green again, its item a plain check again, no badge" wait_for "$WAIT_POLL" bash -c '
    jq -e "(.level == \"ok\") and .header.dot == \"green\" and .icon_badge == null and
      ([.sections[][] | select(.id == \"checkForUpdates\")] | first | .title == \"Check for Updates…\")" "$1"' _ "$HOOKS/menu.json"
  check "... the app still runs, and one copy of it" test "$(app_count)" = 1
  check "the app's own login job is not made by the update (Open at Login is still off)" test ! -e "$APP_PLIST"
}

# ---- 5. Quit bosun.app, Stop bosun and Quit, no busy agent, all defaults ----------------------------------------

step_5() {
  local paused mark
  echo "5. Quit bosun.app, Stop bosun and Quit, no busy agent, all defaults: nothing of bosun is left, the app is gone"
  mark="$(log_count)"
  click quitApp
  reply "Stop bosun and Quit…"
  reply "Stop bosun"
  check "Quit bosun.app, its Stop bosun and Quit…, and Stop bosun in the dialog (all three taken)" wait_for 90 actions_taken
  check "... the app ran the plan, then the quit, with the defaults" wait_for 120 log_has "$mark" '.command[0:2] == ["quit", "--let-finish=0"] and (.command | index("--pause-morning") != null) and (.command | index("--sleep") != null) and .outcome == "exited 0"'
  check "... and the app is gone" wait_for 60 app_gone
  check "no tmux server" no_tmux_server
  check "... no caffeinate" bash -c '! pgrep -x caffeinate'
  check "... no console process" bash -c '! pgrep -f "lib/console_server\.py"'
  check "... quit.json says since when, with the morning paused" jq -e '.morning_paused == true and (.since | type == "string")' "$STATE/quit.json"
  check "... bosun status --json says stopped, the morning paused" status_says '.level == "stopped" and .stopped.morning_paused == true and (.windows == 0)'
  : >"$STATE/logs/watchdog.launchd.out"
  launchctl kickstart -k "$DOMAIN/$LABEL.watchdog"
  check "the watchdog, kickstarted, logs that it skipped" wait_for 90 watchdog_skipped
  check "... and started nothing" no_tmux_server
  paused="$(morning_lines "the morning start is paused")"
  launchctl kickstart -k "$DOMAIN/$LABEL"
  check "the morning job, kickstarted, logs that its start is paused" wait_for 90 morning_lines_above "the morning start is paused" "$paused"
  sleep 10 # a dwell, on purpose: nothing happening has no event to wait for, and a start would have begun by now
  check "... and starts nothing: no tmux server, no console, no caffeinate" bash -c '! tmux -L bosun info && ! pgrep -f "lib/console_server\.py" && ! pgrep -x caffeinate'
  check "... and the app was not brought back by any of it" app_gone
}

# ---- 6. opened again: it starts bosun; a busy agent; Stop bosun… keeps the app ---------------------------------

step_6() {
  local mark
  echo "6. the app opened again: it starts bosun; Stop bosun and Quit with a busy agent; Stop bosun… keeps the app"
  mark="$(log_count)"
  launch_app
  check "opened with bosun stopped, the app starts it: morning --now --background, logged" wait_for 90 log_has "$mark" '.command == ["morning", "--now", "--background"] and .outcome == "exited 0"'
  check "... the windows come up" wait_for 120 has_window orchestrator
  check "... the quit is over: no quit.json" test ! -e "$STATE/quit.json"
  check "... and the menu is green, with the windows" wait_for "$WAIT_POLL" menu_green_with_windows
  agent acme-api busy
  check "a busy agent in acme-api" wait_for 60 busy_in_plan
  mark="$(log_count)"
  click quitApp
  reply "Stop bosun and Quit…"
  reply "Stop bosun"
  reply "Let Them Finish"
  reply "Stop It Now"
  check "Quit bosun.app, Stop bosun and Quit…, Stop bosun, the busy dialog's Let Them Finish, the still-busy dialog's Stop It Now (all five taken)" wait_for 180 actions_taken
  check "... the quit that let them finish waited 0 minutes, found acme-api busy (exit 3), and the app asked again" wait_for 120 log_has "$mark" '.command[0:2] == ["quit", "--let-finish=0"] and .outcome == "exited 3"'
  check "... then stopped them now" wait_for 120 log_has "$mark" '.command[0:2] == ["quit", "--stop-now"] and (.command | index("--pause-morning") != null) and .outcome == "exited 0"'
  check "... the app is gone" wait_for 60 app_gone
  check "... and bosun is stopped: no tmux server, status says stopped" bash -c '! tmux -L bosun info && "$1" status --json | jq -e ".level == \"stopped\""' _ "$BOSUN"
  agent acme-api idle

  echo "6b. Stop bosun…: the grey stopped menu, the app stays, Start: green"
  mark="$(log_count)"
  launch_app
  check "opened again, it starts bosun and the menu is green" wait_for "$WAIT_POLL" menu_green_with_windows
  click stopBosun
  reply "Stop bosun"
  check "Stop bosun…, and Stop bosun in the dialog (both taken)" wait_for 120 actions_taken
  check "... the menu is the grey stopped menu" wait_for "$WAIT_POLL" menu_stopped
  check "... which says bosun is stopped" menu_says '.header.sentence | startswith("bosun is stopped")'
  check "... bosun is stopped" no_tmux_server
  check "... the app stays: it runs" app_running
  check "... and offers Start bosun, with Open Console greyed" bash -c 'jq -e "([.sections[][] | select(.id == \"startBosun\")] | length == 1) and ([.sections[][] | select(.id == \"openConsole\")] | first | .enabled == false)" "$1"' _ "$HOOKS/menu.json"
  mark="$(log_count)"
  click startBosun
  check "Start bosun runs morning --now --background" wait_for 60 log_has "$mark" '.command == ["morning", "--now", "--background"] and .outcome == "exited 0"'
  check "... and the menu is green again, with the windows" wait_for "$WAIT_POLL" menu_green_with_windows
  check "... bosun's windows are up" has_window orchestrator
  step_6c
}

no_quit_logged() { ! log_has "$1" '.command[0] == "quit"'; } # <lines to skip>

step_6c() {
  local mark
  echo "6c. Quit bosun.app, Leave bosun Running: the app is gone and bosun runs on; opened again, it starts nothing"
  mark="$(log_count)"
  click quitApp
  reply "Leave bosun Running"
  check "Quit bosun.app, and Leave bosun Running in its dialog (both taken)" wait_for 60 actions_taken
  check "... the app is gone" wait_for 60 app_gone
  check "... and it ran no quit: bosun is left as it is" no_quit_logged "$mark"
  check "... bosun runs on: its session is there, and bosun status --json says it runs" bash -c 'tmux -L bosun has-session -t =bosun && "$1" status --json | jq -e ".running == true"' _ "$BOSUN"
  mark="$(log_count)"
  launch_app
  check "opened again, its menu is green, with the windows" wait_for "$WAIT_POLL" menu_green_with_windows
  sleep 10 # a dwell, on purpose: a start at launch is decided on the first status, which the menu above shows
  check "... and it starts nothing: no morning --now --background since it opened" no_start_logged "$mark"
}

# ---- 8. launched again while running: still one process --------------------------------------------------------

step_8() {
  local pid
  echo "8. launched again while it runs: still one app process"
  check "one app process before" test "$(app_count)" = 1
  "$APP_EXEC" --at-login >/dev/null 2>&1 &
  pid=$!
  check "a copy started the way launchd's login job starts it (the executable, --at-login) exits at once" wait_for 20 bash -c '! kill -0 "$1" 2>/dev/null' _ "$pid"
  check "... still one app process" test "$(app_count)" = 1
  open "$APP" # returns once Launch Services has handled it: for a running app it only activates it, nothing starts
  check "open on the running app (LaunchServices) is still one process" test "$(app_count)" = 1
  check "... and its menu still answers: the hooks are the first copy's" menu_says '.level != null'
}

# ---- 7 (before the restart). Open at Login on; the Automation check ----------------------------------------------

an_automation_prompt() { pgrep -x UserNotificationCenter >/dev/null; }
job_runs() { launchctl print "$DOMAIN/$1" | sed -n 's/^[[:space:]]*runs = //p' | head -1; } # <label>: how often launchd ran it
login_job_ran_and_exited() { [ "$(job_runs "$APP_JOB")" -ge 1 ] 2>/dev/null && [ "$(job_state "$APP_JOB")" != running ]; }

# The control for the checks below, which rest on there being no UserNotificationCenter process (the TCC prompt's):
# an Apple Event that macOS does ask about, from the same login, must show one, or the detector shows nothing.
# Finder's is asked here and left unanswered (the call would end with -1712 after two minutes), then the call and
# the prompt are ended, so nothing is left open and no answer is recorded.
the_detector_sees_a_prompt() {
  local pid
  osascript -e 'tell application "Finder" to get name of startup disk' >"$OUT/finder-control.txt" 2>&1 &
  pid=$!
  if wait_for 40 an_automation_prompt; then
    echo "  note  the control: a Finder Apple Event from this login raised a prompt (a UserNotificationCenter process)"
  else
    echo "  note  the control: no prompt came in 40 s; osascript said: $(cat "$OUT/finder-control.txt")"
  fi
  an_automation_prompt
  local seen=$?
  kill "$pid" 2>/dev/null
  pkill -x UserNotificationCenter
  return "$seen"
}

# What macOS says when something asks the app to quit with an Apple Event (osascript, as `bosun app update` and
# `bosun app remove` do): reported, and a check that it went through with no prompt and no -1743.
ask_the_app_to_quit_from_here() {
  local out="$OUT/quit-from-ssh.txt" status started=$SECONDS
  echo "the Automation check, asked from this login (as a person's terminal would):"
  check "control: an Apple Event macOS does ask about (Finder's) raises a prompt this check sees" the_detector_sees_a_prompt
  check "... and ending it leaves no prompt behind" wait_for 30 bash -c '! pgrep -x UserNotificationCenter'
  "$DIR/bin/bosun" app status >/dev/null 2>&1
  python3 "$DIR/lib/app_install.py" quit >"$out" 2>&1
  status=$?
  echo "  note  lib/app_install.py quit (osascript: tell application id \"$(jq -r .bundle_id "$DIR/app/publisher.json")\" to quit) exited $status after $((SECONDS - started)) s; it said: $(tr '\n' ' ' <"$out")"
  echo "  note  a UserNotificationCenter process (the TCC prompt's) after it: $(pgrep -x UserNotificationCenter | tr '\n' ' ')"
  sudo -n log show --predicate 'subsystem == "com.apple.TCC" AND eventMessage CONTAINS "AppleEvents"' --last 2m --style compact 2>&1 | grep -c 'kTCCServiceAppleEvents' | sed 's/^/  note  TCC log lines for kTCCServiceAppleEvents in the last 2 minutes: /'
  check "asking the app to quit from a login with an Apple Event: exit 0, no -1743, and no Automation prompt" bash -c '[ "$1" = 0 ] && ! grep -q "1743" "$2" && ! pgrep -x UserNotificationCenter' _ "$status" "$out"
  check "... and the app quit" wait_for 30 app_gone
}

step_7_login() {
  local mark
  echo "7. Open at Login on, from the Settings window (the restart follows)"
  check "bosun app status says login false before" bash -c '"$1" app status --json | jq -e ".login == false"' _ "$BOSUN"
  mark="$(log_count)"
  act '{"settings": {"openAtLogin": true}}'
  check "the Settings window's Open at Login switch, turned on: the app ran bosun app login on" wait_for 60 log_has "$mark" '.command == ["app", "login", "on"] and .outcome == "exited 0"'
  check "... the window shows it on" wait_for 30 menu_says '.settings.open_at_login == true'
  check "... the login job's plist is in LaunchAgents and loaded" bash -c 'test -f "$1" && launchctl print "$2/$3" >/dev/null' _ "$APP_PLIST" "$DOMAIN" "$APP_JOB"
  check "... and launchd schedules it as an app (ProcessType Interactive), never as a throttled daemon" bash -c 'launchctl print "$1/$2" | grep -q "spawn type = interactive"' _ "$DOMAIN" "$APP_JOB"
  check "... bosun app status --json says login true" bash -c '"$1" app status --json | jq -e ".login == true"' _ "$BOSUN"
  check "loading the job ran the app at once (RunAtLoad): launchd ran it, and that second copy has exited" wait_for 60 login_job_ran_and_exited
  check "... so there is still one app process" test "$(app_count)" = 1
  check "... and it is still the first copy: it has the hooks" bash -c 'ps -o args= -p "$(pgrep -f "^$1( |\$)" | head -1)" | grep -q -- "--test-hooks"' _ "$APP_EXEC"
}

# The update the app starts runs the next version's own code. This one's first line asks the app to quit, as
# `bosun app update` does when it brings another app version (tests/sandbox/update_quit_probe.sh), so what macOS
# says to a quit that comes from a child of the app is seen.
step_automation_from_the_app() {
  local next="v2026.11.03" commit mark out="$HOME/.sandbox/quit-probe.log" seen=""
  echo "the Automation check, asked by the update the app itself started (a child of the app):"
  check "a third release is made, whose update first asks the app to quit: $next" a_next_release "$next" "$ROOT/tests/sandbox/update_quit_probe.sh"
  commit="$(git -C "$OUT/next" rev-parse HEAD)"
  mkdir -p "$HOME/.sandbox"
  : >"$HOME/.sandbox/quit-probe"
  : >"$out"
  mark="$(log_count)"
  click checkForUpdates
  check "Check for Updates finds $next: the app ran the update check, and the item offers it" wait_for "$WAIT_POLL" update_offered "$mark" "$next"
  if ! update_offered "$mark" "$next"; then
    cut_short "the Automation check" "the click brought no update offer"
    rm -f "$HOME/.sandbox/quit-probe"
    return
  fi
  if ! offer_dialog_comes "$next" "the Automation check"; then
    cut_short "the Automation check" "the offer's dialog did not open"
    rm -f "$HOME/.sandbox/quit-probe"
    return
  fi
  reply "Update Now"
  reply "Update"
  check "... Update Now and Update (both taken)" wait_for 90 actions_taken
  if ! actions_taken; then
    cut_short "the Automation check" "no dialog took the answers"
    rm -f "$HOME/.sandbox/quit-probe"
    return
  fi
  check "... the app started the update, detached" log_has "$mark" '.command == ["update", "--yes"] and .detached == true and .outcome == "started"'
  check "the update's first line asked the app to quit, and what it got is on record" wait_for 120 grep -q "probe exit" "$out"
  echo "  note  what the update's call said:"
  sed 's/^/  note    /' "$out"
  an_automation_prompt && seen="a UserNotificationCenter process is running"
  echo "  note  an Automation prompt after it: ${seen:-none (no UserNotificationCenter process)}"
  check "asking the app to quit from the update it started: exit 0, no -1743, and no Automation prompt" bash -c 'grep -q "probe exit 0" "$1" && ! grep -q "1743" "$1" && ! pgrep -x UserNotificationCenter' _ "$out"
  check "... and the app quit" wait_for 60 app_gone
  check "the update went on to the end: the version in use is the third release's" wait_for 240 bash -c 'test "$(git -C "$(cd "$1" && pwd -P)" rev-parse HEAD)" = "$2"' _ "$DIR" "$commit"
  rm -f "$HOME/.sandbox/quit-probe"
}

# ---- 10. the Settings window: start at login, and the start time, which the morning job follows ------------------

# What a person does with the script the app opened: runs it in Terminal and types the password at sudo's prompt.
# Here a terminal (script's pty), whose sudo is asked first with the clone's password (admin/admin), so the
# command's own `sudo -v` finds it given in the same terminal.
in_terminal_with_password() { script -q /dev/null bash -c 'printf "admin\n" | sudo -S -v 2>/dev/null && "$@"' _ "$@"; }
update_over() { "$BOSUN" status --json | jq -e '.update.state == "none"' >/dev/null; }

settings_value_is() { "$BOSUN" settings get --json | jq -e --arg key "$1" --arg value "$2" '.settings[$key].value == $value' >/dev/null; }                      # <KEY> <value>
calendar_is() { [ "$(plutil -extract StartCalendarInterval.Hour raw "$1")" = "$2" ] && [ "$(plutil -extract StartCalendarInterval.Minute raw "$1")" = "$3" ]; } # <plist> <hour> <minute>

step_10() {
  local mark wake
  echo "10. the Settings window: start at login on, and the start time moved to 03:00: the morning job follows"
  # settings set is refused while an update runs, and the one the app started goes on after the app quit
  check "the update the app started is over: bosun status --json says none runs" wait_for 180 update_over
  mark="$(log_count)"
  act '{"settings": {"BOSUN_START_AT_LOGIN": "1"}}'
  check "a Save of BOSUN_START_AT_LOGIN=1: the app ran settings set" wait_for 60 log_has "$mark" '.command == ["settings", "set", "BOSUN_START_AT_LOGIN=1", "--json"] and .outcome == "exited 0"'
  check "... the window shows what bosun read after it: 1" wait_for 30 menu_says '.settings.values.BOSUN_START_AT_LOGIN == "1"'
  check "... and bosun's login job is loaded, its plist in LaunchAgents" bash -c 'test -f "$1/$2.plist" && launchctl print "$3/$2" >/dev/null' _ "$HOME/Library/LaunchAgents" "$LOGIN_JOB" "$DOMAIN"
  wake="$(jq -r '.settings.wake' "$HOOKS/menu.json")"
  echo "  note  whose the Mac's repeating wake is, as the window read it: $wake"
  check "the morning job runs at 02:00 before" calendar_is "$MORNING_PLIST" 2 0
  mark="$(log_count)"
  act '{"settings": {"BOSUN_START_TIME": "03:00"}}'
  if [ "$wake" = ours ]; then
    # bosun's wake moves with the start time, which needs sudo: the app hands the Save to Terminal
    check "bosun's wake is set, so the Save of BOSUN_START_TIME=03:00 is finished in Terminal: the app opened a script" wait_for 60 log_has "$mark" '(.open? // "") | endswith(".command")'
    check "... which runs bosun settings set BOSUN_START_TIME=03:00" bash -c 'grep -q "settings.*set.*BOSUN_START_TIME=03:00" "$(jq -r "select(.open? != null) | .open" "$1" | tail -1)"' _ "$HOOKS/log.jsonl"
    check "... the window says to finish it there" wait_for 30 menu_says '.settings.message | startswith("Finish the change in Terminal")'
    check "... and nothing is written until then" settings_value_is BOSUN_START_TIME 02:00
    check "what the script runs, run in a terminal with the password typed: bosun settings set BOSUN_START_TIME=03:00" in_terminal_with_password "$BOSUN" settings set BOSUN_START_TIME=03:00
    pmset -g sched | sed 's/^/  note  pmset: /'
    check "... and the wake moved with it, to a minute past the new start, still bosun's" bash -c 'pmset -g sched | grep -q "at 3:01AM" && "$1" settings get --json | jq -e ".wake == \"ours\""' _ "$BOSUN"
    # the window brought to the front reads bosun again: what bosun read, never the draft, the hand-off's line gone
    click settings
    check "Settings… after the hand-off: the window shows what bosun read, 03:00, with the line to finish in Terminal gone" wait_for 30 menu_says '.settings.values.BOSUN_START_TIME == "03:00" and .settings.message == null'
  else
    check "no wake of bosun's to move, so the Save of BOSUN_START_TIME=03:00 ran settings set" wait_for 60 log_has "$mark" '.command == ["settings", "set", "BOSUN_START_TIME=03:00", "--json"] and .outcome == "exited 0"'
    check "... and the window shows 03:00" wait_for 30 menu_says '.settings.values.BOSUN_START_TIME == "03:00"'
  fi
  check "bosun settings get --json: BOSUN_START_TIME is 03:00" settings_value_is BOSUN_START_TIME 03:00
  check "the morning job's plist follows: it runs at 03:00" calendar_is "$MORNING_PLIST" 3 0
  check "... and the job is loaded" launchctl print "$DOMAIN/$LABEL"
}

# ---- 11. outside your hours: Resting, the next start, a grey dot ----------------------------------------------------

resting_menu() { jq -e --arg s "$1" '.level == "ok" and .header.dot == "grey" and .header.sentence == $s' "$HOOKS/menu.json" >/dev/null 2>&1; } # <sentence>
# <HH:MM>: a Save of BOSUN_AWAKE_UNTIL from the Settings window, which runs settings set itself (it moves no wake).
save_until() {
  local mark
  mark="$(log_count)"
  act "$(jq -cn --arg until "$1" '{settings: {BOSUN_AWAKE_UNTIL: $until}}')"
  check "a Save of BOSUN_AWAKE_UNTIL=$1: the app ran settings set" wait_for 60 log_has "$mark" ".command == [\"settings\", \"set\", \"BOSUN_AWAKE_UNTIL=$1\", \"--json\"] and .outcome == \"exited 0\""
  check "... and the window shows $1" wait_for 30 menu_says ".settings.values.BOSUN_AWAKE_UNTIL == \"$1\""
}

# Outside the hours by moving the hours, not the clock: launchd most likely keeps the time zone it started with until
# the restart (pin_the_hour changed it under it; inferred, not seen), so a clock moved past a job's time in either
# zone would run that job.
step_11() {
  local until expected
  until="$(date -v-1H +%H:%M)"
  echo "11. outside your hours: bosun stopped, the hours made to end at $until (an hour ago): Resting, with the next start at 03:00"
  "$BOSUN" stop >/dev/null 2>&1
  check "bosun stop: no tmux server" no_tmux_server
  check "... in the hours, the menu says it is stopped" wait_for "$WAIT_POLL" menu_says '.level == "stopped"'
  save_until "$until"
  expected="Resting outside your hours until $(date -v+1d +%a) 03:00"
  check "bosun status --json: not your hours, the next start tomorrow at 03:00, and \"$expected\"" bash -c '"$1" status --json | jq -e --arg s "$2" --arg next "$3" ".level == \"ok\" and .schedule.in_hours == false and (.schedule.next_start | startswith(\$next)) and .sentence == \$s"' _ "$BOSUN" "$expected" "$(date -v+1d +%FT)03:00"
  check "... the menu says the same, with the grey dot" wait_for "$WAIT_POLL" resting_menu "$expected"
  check "... and its Start reads Start bosun now" menu_title_is startBosun "Start bosun now"
  what_the_app_shows
  step_11b "$expected"
  save_until 23:59
  check "back in the hours, the menu says stopped again, and its Start reads Start bosun" wait_for "$WAIT_POLL" bash -c 'jq -e ".level == \"stopped\"" "$1" >/dev/null && [ "$(jq -r "[.sections[][] | select(.id == \"startBosun\")] | first | .title" "$1")" = "Start bosun" ]' _ "$HOOKS/menu.json"
  what_the_app_shows
}

# ---- 11b. outside your hours, Start bosun now: starting, not resting ------------------------------------------------

SETUP_KEPT="$HOME/e2e-setup-kept.sh" # no bosun in these names: the last check looks for what bosun left
SETUP_GO="$HOME/e2e-setup-go"
# The morning run held in its setup until SETUP_GO is there (at most 5 minutes), so that its start can be looked at:
# setup.sh's own steps, after a wait, as bosun setup sources it.
hold_the_morning_setup() {
  cp "$CONFIG/setup.sh" "$SETUP_KEPT"
  cat >>"$CONFIG/setup.sh" <<EOF

# tests/app_e2e.sh, step 11b: the morning run waits here until the suite lets it go
eval "\$(declare -f setup_steps | sed '1s/^setup_steps/app_e2e_setup_steps/')"
setup_steps() {
  local waited=0
  while [ ! -e "$SETUP_GO" ] && [ "\$waited" -lt 300 ]; do sleep 1; waited=\$((waited + 1)); done
  app_e2e_setup_steps
}
EOF
}
put_the_setup_back() { mv "$SETUP_KEPT" "$CONFIG/setup.sh" && rm -f "$SETUP_GO"; }
status_says_starting() { "$BOSUN" status --json | jq -e '.starting == true and .running == false and .schedule.in_hours == false and .sentence == "bosun is starting (the morning run)"' >/dev/null; }
starting_menu() { menu_says '.level == "ok" and .header.dot == "green" and .header.sentence == "bosun is starting (the morning run)" and ([.sections[][] | .id] | index("startBosun") == null)'; }
starts_since() { tail -n +"$(($1 + 1))" "$HOOKS/log.jsonl" 2>/dev/null | jq -c 'select(.command == ["morning", "--now", "--background"])' | wc -l | tr -d ' '; } # <lines to skip>

# <the resting sentence>: Start bosun now while resting; the run held in its setup is starting (green, no Start), then
# runs outside the hours; a bosun stop rests it again.
step_11b() {
  local mark
  echo "11b. outside your hours, Start bosun now: while the morning run sets up, the menu says starting, green, with no Start"
  hold_the_morning_setup
  mark="$(log_count)"
  click startBosun
  check "Start bosun now runs morning --now --background" wait_for 60 log_has "$mark" '.command == ["morning", "--now", "--background"] and .outcome == "exited 0"'
  check "... bosun status --json: starting, outside your hours, no window open (the run waits in its setup)" wait_for 60 status_says_starting
  check "... the menu says the same, green, with no Start" wait_for "$WAIT_POLL" starting_menu
  what_the_app_shows
  check "... and the app started one run, not a second" test "$(starts_since "$mark")" = 1
  touch "$SETUP_GO"
  check "let go, the run opens the windows: bosun is running outside your hours" wait_for 180 menu_says '.header.sentence == "bosun is running outside your hours"'
  put_the_setup_back
  "$BOSUN" stop >/dev/null 2>&1
  check "bosun stop: no tmux server" no_tmux_server
  check "... and the menu rests again, grey" wait_for "$WAIT_POLL" resting_menu "$1"
}

# ---- 12. a reload of bosun's jobs after a stop starts nothing --------------------------------------------------------

step_12() {
  local said="not starting: a reload of bosun's jobs, not a login" before
  echo "12. bosun stopped, a reload of its jobs (what bosun update and install.sh run): the login job runs, and starts nothing"
  before="$(morning_lines "$said")"
  echo "  note  tmux's windows before the reload, if any: $(windows)"
  launchctl bootout "$DOMAIN/$LOGIN_JOB" # so the reload loads it, as an update does a job whose plist changed
  check "reload_changed_jobs loads the login job again" bash -c 'source "$1/lib/common.sh" && load_config && reload_changed_jobs | grep -qx "$2"' _ "$DIR" "$LOGIN_JOB"
  check "... launchd ran it at load, and it logged that this is a reload, not a login" wait_for 60 morning_lines_above "$said" "$before"
  sleep 10 # a dwell, on purpose: a start would have begun by now
  check "... it started nothing: no tmux server" no_tmux_server
  check "... and the reload's marker is read and gone" test ! -e "$STATE/login-reload"
  echo "  note  the morning log's last lines:"
  tail -6 "$STATE/logs/morning-$(date +%F).log" 2>/dev/null | sed 's/^/  note    /'
  echo "  note  tmux's windows, if any: $(windows)"
}

# What the app shows and did, for a step whose checks read its menu: its processes, the menu's level, dot and
# sentence, and the last lines of its log.
what_the_app_shows() {
  echo "  note  app processes: $(app_count); the menu: $(jq -c '[.level, .header.dot, .header.sentence]' "$HOOKS/menu.json" 2>&1)"
  tail -4 "$HOOKS/log.jsonl" | sed 's/^/  note    /'
}

# Before the restart: bosun runs, started with `bosun start` (which clears the stop of step 11), so the restart ends
# it with no stop of the day on record, as a Mac's restart does; the app is quit with Leave bosun Running.
before_the_restart() {
  echo "the restart: bosun runs, with no stop today, and the app is quit leaving it running"
  check "bosun start brings the windows up" "$BOSUN" start
  check "... and leaves no stop of today on record" test ! -e "$STATE/stopped-bosun"
  check "the menu shows bosun running: it has Stop bosun… (so Quit bosun.app asks)" wait_for "$WAIT_POLL" menu_says '[.sections[][] | .id] | index("stopBosun") != null'
  click quitApp
  reply "Leave bosun Running"
  check "Quit bosun.app, Leave bosun Running (both taken): the app is gone" wait_for 60 app_gone
  check "... bosun runs" bash -c 'tmux -L bosun has-session -t =bosun'
  check "... Open at Login is still on, and bosun's login job loaded" bash -c 'test -f "$1" && launchctl print "$2/$3" >/dev/null' _ "$APP_PLIST" "$DOMAIN" "$LOGIN_JOB"
}

# ---- after the restart: 7, and 9 -----------------------------------------------------------------------------------

app_args() { ps -o args= -p "$(app_pids | head -1)"; }

step_7_after() {
  local log
  log="$STATE/logs/morning-$(date +%F).log"
  echo "7. after the restart and the login, in the hours: the app runs with --at-login, and bosun's login job starts bosun"
  check "launchd's login job started the app: it runs" wait_for 180 app_running
  check "... as the login job runs it, with --at-login and no hooks" bash -c 'args="$(ps -o args= -p "$(pgrep -f "^$1( |\$)" | head -1)")"; echo "$args"; [[ "$args" == *--at-login* && "$args" != *--test-hooks* ]]' _ "$APP_EXEC"
  check "... one app process" test "$(app_count)" = 1
  check "... scheduled as an app by launchd (spawn type interactive), not as a throttled daemon" bash -c 'launchctl print "$1/$2" | grep -q "spawn type = interactive"' _ "$DOMAIN" "$APP_JOB"
  check "... and the login job is loaded, its plist still in LaunchAgents" bash -c 'test -f "$1" && launchctl print "$2/$3" >/dev/null' _ "$APP_PLIST" "$DOMAIN" "$APP_JOB"
  check "bosun's login job started bosun: its windows come up" wait_for 180 has_window orchestrator
  check "... the morning log says why: starting bosun: you logged in during your hours" grep -q "starting bosun: you logged in during your hours" "$log"
  check "... and its run is the login's (trigger=login)" grep -q "=== morning run (trigger=login, " "$log"
  check "... the login job runs as launchd's Interactive class, so the windows it starts are not throttled as a daemon's" bash -c 'launchctl print "$1/$2.login" | grep -q "spawn type = interactive"' _ "$DOMAIN" "$LABEL"
  check "... bosun status --json says it runs" wait_for 60 status_says '.running == true'
  check "the other jobs came back with the login: the morning, watchdog, console and login jobs are loaded" bash -c 'for job in "$2" "$2.watchdog" "$2.console" "$2.login"; do launchctl print "$1/$job" >/dev/null || exit 1; done' _ "$DOMAIN" "$LABEL"
}

# ---- 9. the app moved to the Trash; uninstall ----------------------------------------------------------------------

step_9() {
  local trash="$HOME/.Trash"
  echo "9. the app moved to the Trash: the watchdog says so; bosun uninstall leaves nothing"
  check "with the app in ~/Applications the watchdog's app-missing check finds nothing" bash -c '"$1" watchdog --status 2>&1 | grep -i "app-missing" | grep -qi "is in ~/Applications"' _ "$BOSUN"
  mv "$APP" "$trash/bosun.app"
  check "moved to the Trash, the watchdog's app-missing check finds it gone (its alert, held no longer: now is inside the hours, 03:00 to 23:59)" bash -c '"$1" watchdog --dry-run 2>&1 | tee "$2" | grep -q "bosun.app is not in ~/Applications"' _ "$BOSUN" "$OUT/watchdog-dry.txt"
  sed 's/^/  note  /' "$OUT/watchdog-dry.txt"
  check "bosun watchdog --once records and sends it: app-missing is alerted" bash -c '"$1" watchdog --once >"$2" 2>&1; grep -q "app-missing" "$3/watchdog.json"' _ "$BOSUN" "$OUT/watchdog-once.txt" "$STATE"
  sed 's/^/  note  /' "$OUT/watchdog-once.txt"
  check "bosun still runs: the Trash took the app only (the install and its jobs are there)" bash -c '"$1" status --json | jq -e ".contract == 1" && launchctl print "$2/$3" >/dev/null' _ "$BOSUN" "$DOMAIN" "$LABEL"
  mv "$trash/bosun.app" "$APP"
  check "the app put back, bosun app status sees it again" bash -c '"$1" app status --json | jq -e ".installed != null"' _ "$BOSUN"
  check "bosun uninstall --yes --purge ends well, asking the running app to quit (the login job's copy)" bash -c '"$1" uninstall --yes --purge >"$2" 2>&1 || { tail -20 "$2"; exit 1; }' _ "$BOSUN" "$OUT/uninstall.txt"
  cat "$OUT/uninstall.txt"
  check "the app is gone: no process" app_gone
  check "... not in ~/Applications" test ! -e "$APP"
  check "... the Open at Login job is unloaded and its plist gone" bash -c '! launchctl print "$1/$2" >/dev/null 2>&1 && [ ! -e "$3" ]' _ "$DOMAIN" "$APP_JOB" "$APP_PLIST"
  jobs_are_gone
  check "nothing named bosun is left in this home folder" bash -c '[ -z "$1" ] || { echo "$1"; exit 1; }' _ "$(named_bosun)"
}

# The second half of the part `reboot`, run as `tests/app_e2e.sh after-reboot` once the clone is back: the counts
# the first half kept, step 7 after the login and step 9, then the summary.
after_reboot() {
  [ -f "$RESULTS" ] && read -r passed failed <"$RESULTS"
  step_7_after
  step_9
  rm -f "$RESULTS"
  parts_end
}

# ---- the parts (tests/sandbox/e2e_parts.sh): each a group of the steps above ----------------------------------------
# Every part but install needs status, which brings bosun up and opens the app with its hooks, green: the state each
# part after it starts from, as it is at the end of the part before it in a whole run.

part_install() { install_with_the_app; }
# The keep-awake items: each runs `bosun awake`, and the Mac's power assertions say what it holds (pmset is the
# real one here: the caffeinate it names is the keep-awake's).
keep_awake_end() { "$BOSUN" status --json | jq -r '.keep_awake.until // empty'; }
caffeinate_asserts() { # <pid>: pmset lists that caffeinate holding the Mac up
  pmset -g assertions | grep -E "pid $1\(caffeinate\)" | grep -q "PreventUserIdleSystemSleep"
}
minutes_left() { # <ISO time>: whole minutes from now to it
  python3 -I -c 'import datetime, sys; print(round((datetime.datetime.fromisoformat(sys.argv[1]) - datetime.datetime.now().astimezone()).total_seconds() / 60))' "$1"
}
minutes_between() { # <ISO time> <ISO time>: whole minutes from the first to the second
  python3 -I -c 'import datetime, sys; a, b = (datetime.datetime.fromisoformat(t) for t in sys.argv[1:]); print(round((b - a).total_seconds() / 60))' "$1" "$2"
}
about() { [ "$2" -ge $(($1 - 1)) ] && [ "$2" -le $(($1 + 1)) ]; } # <minutes> <minutes>: the same, give or take the minute the ends are cut to
step_awake() {
  local mark before after pid
  echo "awake. Keep Awake Longer and Let the Mac Sleep Now, from the menu: bosun awake moves the keep-awake, and ends it"
  mark="$(log_count)"
  check "the menu has the keep-awake items" wait_for "$WAIT_POLL" menu_says '[.sections[][] | .id] | index("awakeMenu") and index("changeHours")'
  before="$(keep_awake_end)"
  echo "  note  the keep-awake before: ${before:-none}; the item says: $(menu_title awakeMenu)"
  click keepAwake.60
  check "1 hour more: bosun status says a keep-awake, with a new end" wait_for 60 bash -c 'end="$("$1" status --json | jq -r ".keep_awake.until // empty")"; [ -n "$end" ] && [ "$end" != "$2" ]' _ "$BOSUN" "$before"
  after="$(keep_awake_end)"
  if [ -n "$before" ]; then
    check "... its end an hour later than it was" about 60 "$(minutes_between "$before" "$after")"
  else
    check "... ending in an hour" test "$(minutes_left "$after")" -ge 58
  fi
  pid="$(cat "$STATE"/keep-awake-*.pid 2>/dev/null | head -1)"
  check "... the Mac's assertion is held by its caffeinate (pmset)" caffeinate_asserts "$pid"
  check "the menu says it as a sentence, and offers more hours and sleep" wait_for "$WAIT_POLL" menu_says '(.header.detail | any(test("^Keeping your Mac awake: .* left, until [0-9]{2}:[0-9]{2}$"))) and ([.sections[][] | .id] | index("letSleep"))'
  check "... the item reads Keep Awake Longer" menu_title_is awakeMenu "Keep Awake Longer"
  check "... with 2 More Hours in it" menu_title_is keepAwake.120 "2 More Hours"
  echo "  note  the keep-awake after 1 More Hour: $after"
  before="$after"
  click keepAwake.120
  check "2 more hours: the end moves two hours later" wait_for 60 bash -c 'end="$("$1" status --json | jq -r ".keep_awake.until // empty")"; [ -n "$end" ] && [ "$end" != "$2" ]' _ "$BOSUN" "$before"
  check "... by 120 minutes" about 120 "$(minutes_between "$before" "$(keep_awake_end)")"
  click letSleep
  check "Let the Mac Sleep Now: bosun status says none" wait_for 60 bash -c '[ -z "$("$1" status --json | jq -r ".keep_awake.until // empty")" ]' _ "$BOSUN"
  check "... no caffeinate holds the Mac up (pmset)" wait_for 30 bash -c '! pmset -g assertions | grep -q "(caffeinate)"'
  check "... and the menu offers Keep Mac Awake, and no sleep" wait_for "$WAIT_POLL" menu_says '([.sections[][] | .id] | index("letSleep") | not) and ([.sections[][] | .id] | index("awakeMenu"))'
  check "... with no error of the app's in its log" log_has_no_errors "$mark"
}

part_status() {
  step_1
  step_2
  step_3
}
part_awake() { step_awake; }
part_update() { step_4; }
part_quit() {
  step_5
  step_6
  step_8
}
part_login_automation() {
  step_7_login
  ask_the_app_to_quit_from_here
  launch_app
  check "the app, opened again with the hooks, shows its menu" wait_for 60 menu_says '.level != null'
  step_automation_from_the_app
  launch_app
  check "the app, opened again with the hooks after the update, shows its menu" wait_for 60 menu_says '.level != null'
}
part_settings() {
  step_10
  step_11
  step_12
}
# The restart's first half: bosun running, the app quit leaving it so, and the counts kept for the second half
# (after_reboot), which tests/sandbox/mac.sh runs once the clone is back from its restart.
part_reboot() {
  before_the_restart
  parts_names_known # (the last part line: every one is behind it)
  echo "$passed $failed" >"$RESULTS"
  echo
  echo "the restart follows (tests/sandbox/mac.sh), then tests/app_e2e.sh after-reboot"
  exit 0
}

case "$PART" in
  before-reboot) ;;
  after-reboot)
    after_reboot
    exit
    ;;
  *)
    echo "Usage: tests/app_e2e.sh before-reboot | after-reboot" >&2
    exit 2
    ;;
esac
part install "bosun installed by its piped installer, the app placed (or, from the release, installed by bosun init)" covers 'get.sh,bin/bosun,install.sh,lib/init.py,lib/init_plan.py,lib/app_install.py,lib/app_release.py,libexec/bosun-app,app/build.sh,app/Resources/**,app/Package.swift,app/publisher.json,app/VERSION,tests/sandbox/claude-stand-in,tests/sandbox/gh-stand-in'
part status "the menu: green with the windows, yellow with a problem and back, Open Console, Open Orchestrator, Attach to Session" needs install covers 'app/Sources/**,lib/menu_status.py,lib/menu_status_live.py,lib/setup_waits.py,lib/console_live.py,lib/console_sessions.py,lib/keep_awake.py,libexec/bosun-status,lib/watchdog.py,libexec/bosun-watchdog,libexec/bosun-console,lib/console_server.py,lib/console_token.py,console/index.html,libexec/bosun-morning,templates/launchd-console.plist'
part awake "Keep Awake Longer and Let the Mac Sleep Now: the keep-awake moved, the Mac's assertion held and let go" needs status covers 'app/Sources/**,libexec/bosun-awake,lib/keep_awake.py,lib/menu_status.py,lib/common.sh#hold_keep_awake,lib/common.sh#release_keep_awake,lib/common.sh#keep_awake_*'
part update "Check for Updates, Update Now, and the menu while the update waits for a busy window" needs status covers 'app/Sources/**,libexec/bosun-update,lib/update.py,lib/update_check.py,lib/update_lookup.py,lib/update_plan.py,lib/update_agents.py,lib/update_windows.py,lib/update_state.py,lib/update_facts.py,lib/update_summary.py,lib/menu_status.py,tests/sandbox/update_patch.sh,lib/common.sh#reload_changed_jobs,lib/common.sh#unload_jobs'
part quit "Quit bosun.app with its choices, the app opened again starting bosun, Stop bosun, one copy at a time" needs status covers 'app/Sources/**,libexec/bosun-quit,lib/quit.py,lib/quit_live.py,lib/quit_state.py,lib/stop_marker.py,lib/common.sh#quit_*'
part login-automation "Open at Login on, and what macOS says to a quit by Apple Event, from a login and from an update the app started" needs status covers 'app/Sources/**,templates/launchd-app.plist,libexec/bosun-app,lib/app_install.py,tests/sandbox/update_quit_probe.sh,lib/common.sh#app_*,lib/common.sh#render_app_plist'
part settings "the Settings window: start at login and the start time, outside the hours, a reload of the jobs after a stop" needs status covers 'app/Sources/**,libexec/bosun-settings,lib/settings.py,libexec/bosun-morning,lib/login_start.py,lib/awake.py,lib/common.sh#reload_changed_jobs,lib/common.sh#render_*,lib/common.sh#job_calendar,lib/common.sh#set_wake,lib/common.sh#cancel_wake,lib/common.sh#wake_*,lib/common.sh#record_keep_awake'
part reboot "a restart: the app and bosun started at login, then the app in the Trash and an uninstall" needs login-automation last covers 'templates/launchd-app.plist,templates/launchd-login.plist,lib/login_start.py,lib/stop_marker.py,lib/watchdog.py,libexec/bosun-morning,libexec/bosun-app,libexec/bosun-uninstall,lib/uninstall.py,lib/uninstall_plan.py,app/Sources/BosunMenuCore/Launch.swift,app/Sources/BosunMenu/AppDelegate.swift'
parts_end
