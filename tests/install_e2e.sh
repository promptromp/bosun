#!/bin/bash
# A new machine's install, for real: the piped installer with its real Homebrew, real launchd jobs that
# really fire (the morning job, and the one the menu bar app's Start runs through `bosun morning --now
# --background`, whose tmux server must not be its caller's child: `launchctl procinfo`), the console's job
# (BOSUN_CONSOLE_ALWAYS=1: started by `bosun start`'s marker, stopped by `bosun quit`), `bosun quit` itself with
# what the watchdog and the morning job do after it, `bosun update` from a release to the next one (on the
# default `releases` channel, with an origin that carries release tags) and `--branch` to a branch of that origin
# and back to main, the real pmset and plutil, and a clean uninstall. Claude Code is a stand-in, since these machines
# have no login. It changes the machine it runs on, so it only runs on a GitHub macOS runner
# (.github/workflows/install.yml) or in the throwaway Mac of tests/sandbox.sh mac.
# In parts, the `part` lines at the end (tests/sandbox/e2e_parts.sh): E2E_PARTS names the ones a run runs, which
# tests/sandbox/mac.sh (run --only, --changed) and the install job choose with tools/vm_select.py; empty, all of them.
# Checks pass shell snippets to `bash -c '...' _ args`; their $ must not expand here.
# shellcheck disable=SC2016
set -uo pipefail
# The guard (it refuses to run anywhere else), the checks and the steps tests/work_e2e.sh shares.
source "$(dirname "$0")/sandbox/e2e_lib.sh" || exit 1

backups() { find "$CONFIG" -maxdepth 1 -name '*.pre-init-*' | wc -l | tr -d ' '; }

# A first install, unattended: nobody chose a window or a connector, so there are none, and it says so.
nothing_chosen() {
  check "on a first install, no repo window, since nobody chose one" grep -qx "sessions: \[\]" "$CONFIG/sessions.yml"
  check "... nor connectors for the orchestrator" grep -qx 'BOSUN_ORCHESTRATOR_CONNECTORS=""' "$CONFIG/bosun.env"
  check "... and it says how to add them" grep -q "No repo windows or connectors were set up" "$OUT/install.txt"
}

# The real scutil, which bosun init asks for the Mac's names (lib/init_detect.py): it answers, and the first
# install's bosun.env holds the host name as the fixed id, by init_plan.deployment_from's rule: lower-cased and
# cut to 40 (a runner's host name can be longer; a LocalHostName holds only letters, digits and -, so it is always
# a usable id), and it says both when they differ.
mac_names_are_read() {
  check "scutil answers for the Mac's two names" bash -c 'scutil --get ComputerName >/dev/null && scutil --get LocalHostName >/dev/null'
  check "the first install's fixed id is the host name, lower-cased" bash -c '
    want="$(scutil --get LocalHostName | tr "[:upper:]" "[:lower:]" | cut -c1-40)"
    grep -qx "BOSUN_DEPLOYMENT=\"$want\"" "$1" || { echo "want $want, bosun.env has: $(grep BOSUN_DEPLOYMENT "$1")" >&2; exit 1; }' _ "$CONFIG/bosun.env"
}

run_again() {
  echo "a re-run"
  local before after kept
  before="$(cat "$CONFIG"/bosun.env "$CONFIG"/sessions.yml "$CONFIG"/setup.sh | cksum)"
  kept="$(backups)" # sessions.yml's, from when the windows were named
  # shellcheck disable=SC2002
  cat "$ROOT/get.sh" | sh -s -- --unattended >"$OUT/again.txt" 2>&1
  check "it updates and passes again" test "$?" = 0
  after="$(cat "$CONFIG"/bosun.env "$CONFIG"/sessions.yml "$CONFIG"/setup.sh | cksum)"
  check "the same answers change nothing" test "$before" = "$after"
  check "... and back nothing up" test "$kept" = "$(backups)"
}

# What app/build.sh asks of the tools, for real, on the ad hoc bundle <app> in the folder <work>. app/ is the
# install's (get.sh made it: $DIR is the link to the version in use, the whole tree). The test's own tarball
# (tests/sandbox/mac.sh copy_checkout) holds no app/.
app_build_tools() {
  local work="$1" app="$2"
  check "the install holds the app's source and its pictures" bash -c '[ -x "$1/app/build.sh" ] && [ -f "$1/app/Resources/Info.plist.in" ] && [ -d "$1/app/Resources/AppIcon.iconset" ]' _ "$DIR"
  check "iconutil makes an icns of the app's committed icon set" bash -c 'iconutil -c icns "$1/app/Resources/AppIcon.iconset" -o "$2/AppIcon.icns" && [ "$(head -c 4 "$2/AppIcon.icns")" = icns ]' _ "$DIR" "$work"
  check "plutil -lint accepts the Info.plist app/build.sh makes from its template" bash -c 'sed -e "s/@BUNDLE_ID@/ai.example.bosun/g" -e "s/@VERSION@/0.0.1/g" "$1/app/Resources/Info.plist.in" >"$2/Info.plist" && plutil -lint -s "$2/Info.plist"' _ "$DIR" "$work"
  check "codesign --identifier makes the signing identifier, which the Developer ID requirement names (not the Info.plist's)" bash -c '
    cp -R "$1" "$2/named.app" && codesign --force --sign - --identifier ai.example.named "$2/named.app" &&
      codesign --verify --deep --strict -R "=identifier \"ai.example.named\"" "$2/named.app" &&
      ! codesign --verify --deep --strict -R "=identifier \"ai.example.bosun\"" "$2/named.app" 2>/dev/null' _ "$app" "$work"
  check "ditto --norsrc --noextattr --noqtn writes no ._ file for an attribute of this Mac" bash -c '
    xattr -w com.example.test 1 "$1/Contents/Info.plist" && ditto -c -k --keepParent --norsrc --noextattr --noqtn "$1" "$2/plain.zip" &&
      ! unzip -l "$2/plain.zip" | grep -qF "._"' _ "$app" "$work"
  app_build_for_real "$work"
}

# app/build.sh run for real on a copy of the install's app/ in <work> (the build folder stays out of the install).
app_build_for_real() {
  local work="$1"
  # Run directly, the way `bosun app install --build` runs it. It names the line of a failure it has no message
  # for (its ERR trap), which is in the log printed here.
  #
  # The first run of app/build.sh on this Mac, here, right after the assessments were turned on, exits 1 before any
  # line of the script has run or said anything (`--bogus`, which only prints its usage, did the same), whichever
  # copy of the script that first run is; every run after it, of that copy or another, ran as it should. Measured
  # in a clone, in about ten runs of this suite, in which the order of three copies was changed: a trivial script
  # run first, /bin/bash, python3 and the first run of a script that has other content are not what fails. The
  # script says nothing in that run, not even its ERR trap's line, so the cause is not one of its commands (it
  # is probably Gatekeeper's first look at it: the assessments were just turned on above): one run that is
  # allowed to fail comes first, and the log says how it ended (2, its usage, or 1 when the first run failed).
  bash -c 'cp -R "$1/app" "$2/app-copy" && rm -rf "$2/app-copy/.build" "$2/app-copy/dist" &&
    { "$2/app-copy/build.sh" --bogus >/dev/null 2>&1; echo "  note  the warm-up run of app/build.sh --bogus exited $?"; }' _ "$DIR" "$work"
  check "app/build.sh builds the app for real, ad hoc, for arm64" bash -c '
    "$2/app-copy/build.sh" --identity - --out "$2/built" >"$2/build.log" 2>&1 || {
      echo "app/build.sh exited $?"
      tail -15 "$2/build.log"
      ls -lO@ "$2/app-copy/build.sh"
      exit 1
    }
    [ "$(lipo -archs "$2/built/bosun.app/Contents/MacOS/bosun")" = arm64 ]' _ "$DIR" "$work"
  check "... the bundle verifies, is signed as the bundle id of app/publisher.json and is not notarized" bash -c '
    id="$(jq -r .bundle_id "$1/app/publisher.json")" && codesign --verify --deep --strict -R "=identifier \"$id\"" "$2/built/bosun.app" &&
      plutil -lint -s "$2/built/bosun.app/Contents/Info.plist" &&
      ! spctl --assess --type execute -vv "$2/built/bosun.app" 2>&1 | grep -qx "source=Notarized Developer ID"' _ "$DIR" "$work"
  check "... and its zip unpacks with ditto into one signed bosun.app" bash -c '
    mkdir "$2/from-build" && ditto -x -k "$2"/built/bosun-app-*.zip "$2/from-build" && [ "$(ls "$2/from-build")" = bosun.app ] &&
      codesign --verify --deep --strict "$2/from-build/bosun.app"' _ "$DIR" "$work"
  check "app/build.sh --zip zips it again, with no ._ file, into one signed bosun.app" bash -c '
    xattr -w com.example.test 1 "$2/built/bosun.app/Contents/Info.plist" &&
      "$2/app-copy/build.sh" --zip "$2/built/bosun.app" --out "$2/rezip" >/dev/null &&
      ! unzip -l "$2"/rezip/bosun-app-*.zip | grep -qF "._" &&
      mkdir "$2/from-rezip" && ditto -x -k "$2"/rezip/bosun-app-*.zip "$2/from-rezip" &&
      codesign --verify --deep --strict "$2/from-rezip/bosun.app"' _ "$DIR" "$work"
}

# `bosun phone relay` for real (docs/design/phone-relay.md): a stand-in relay bundle, a shell script as its
# executable that writes the arguments launchd ran it with and stays up, signed ad hoc with the relay's bundle id.
# launchd runs it as the plist says; off unloads it and keeps the bundle; on without --bundle loads it again.
# Uninstall takes the job (jobs_are_gone), the bundle's folder and the state (named_bosun). Also the phone's two
# commands the relay runs, on this Mac's real windows: the report, and an answer to an ask that is not there.
relay_argv() { cat "$HOME/relay-argv" 2>/dev/null; }
relay_ran_as() { # <words>: the stand-in's last run had these arguments, in this order
  case "$(relay_argv | tail -1)" in *"$1"*) return 0 ;; esac
  return 1
}
# launchd while a job stops slowly: what bootout, print and bootstrap answer back to back over the running stand-in
# relay (notes, the facts reload_job rests on), then `bosun phone relay on` over it, which must load it again
relay_reload_while_stopping() { # <bosun> <job> <plist>
  local runs
  check "the stand-in relay runs" wait_for 60 relay_running "$2"
  launchctl bootout "$DOMAIN/$2"
  echo "  note  launchd: bootout of a job stopping slowly exits $?"
  launchctl print "$DOMAIN/$2" >/dev/null 2>&1
  echo "  note  launchd: print right after it exits $? (0: still there)"
  launchctl bootstrap "$DOMAIN" "$3" 2>/dev/null
  echo "  note  launchd: bootstrap right after that exits $? (5: Input/output error)"
  check "on puts it back (exit 0)" "$1" phone relay on
  check "... and the stand-in relay runs again" wait_for 60 relay_running "$2"
  runs="$(grep -c . "$HOME/relay-argv")"
  check "on over the running relay, which takes 5 seconds to stop, loads it again (exit 0)" "$1" phone relay on
  check "... $2 is loaded" launchctl print "$DOMAIN/$2"
  check "... and launchd started the relay again" wait_for 60 bash -c '[ "$(grep -c . "$1")" -gt "$2" ]' _ "$HOME/relay-argv" "$runs"
}
relay_running() { launchctl print "$DOMAIN/$1" 2>/dev/null | grep -q "^[[:space:]]state = running"; } # <job>

relay_for_real() {
  local bosun="$HOME/.local/bin/bosun" job="$LABEL.relay" plist="$HOME/Library/LaunchAgents/$LABEL.relay.plist"
  local build="$HOME/relay-build/BosunRelay.app" placed="$HOME/.local/share/bosun-relay/BosunRelay.app" id out
  echo "the phone relay's launchd job"
  id="$(jq -r .bundle_id "$HOME/.local/share/bosun/app/publisher.json").probe"
  mkdir -p "$build/Contents/MacOS"
  plutil -create xml1 "$build/Contents/Info.plist"
  plutil -insert CFBundleIdentifier -string "$id" "$build/Contents/Info.plist"
  plutil -insert CFBundleExecutable -string BosunRelay "$build/Contents/Info.plist"
  plutil -insert CFBundlePackageType -string APPL "$build/Contents/Info.plist"
  # as the real relay, it finishes its pass on SIGTERM, which here takes 5 seconds: what a reload must wait out
  printf '#!/bin/sh
[ "$1" = run ] || exit 1
echo "$*" >>"%s"
trap "sleep 5; exit 0" TERM
sleep 86400 &
wait $!
' "$HOME/relay-argv" >"$build/Contents/MacOS/BosunRelay"
  chmod +x "$build/Contents/MacOS/BosunRelay"
  check "the stand-in relay signs ad hoc with the relay's bundle id" codesign --force --sign - --identifier "$id" "$build"
  out="$("$bosun" phone relay on --bundle "$build" 2>&1 </dev/null)"
  check "bosun phone relay on loads it (exit 0)" test $? -eq 0
  printf '%s\n' "$out" | sed 's/^/  note  /'
  check "... warning that it is not the publisher's Developer ID" bash -c 'grep -q "not signed with the publisher" <<<"$1"' _ "$out"
  check "... placed it" test -x "$placed/Contents/MacOS/BosunRelay"
  check "$job is loaded" launchctl print "$DOMAIN/$job"
  check "... its plist is valid" plutil -lint -s "$plist"
  check "... and launchd runs the placed relay as the plist says" wait_for 60 relay_ran_as "run --bosun $HOME/.local/share/bosun/bin/bosun --state $HOME/.local/state/bosun/relay --label $job --deployment "
  check "status --json: the job loaded, and the relay that cannot say is null with why, exit 0" bash -c '
    "$1" phone relay status --json </dev/null | jq -e ".job.loaded == true and .relay == null and (.relayError | length) > 0"' _ "$bosun"
  check "off (exit 0)" "$bosun" phone relay off
  check "... unloads $job" bash -c '! launchctl print "$1"' _ "$DOMAIN/$job"
  check "... removes its plist" test ! -e "$plist"
  check "... and keeps the bundle" test -x "$placed/Contents/MacOS/BosunRelay"
  check "on again without --bundle loads the placed one" "$bosun" phone relay on
  check "... $job is loaded" launchctl print "$DOMAIN/$job"
  relay_reload_while_stopping "$bosun" "$job" "$plist"
  check "bosun phone report --json is the Mac's report" bash -c '"$1" phone report --json </dev/null | jq -e ".contract == 1"' _ "$bosun"
  check "bosun phone answer to an ask that is not there exits 3, in JSON" bash -c '
    out="$("$1" phone answer no-such-ask --choice Yes --json </dev/null)"; rc=$?; [ "$rc" = 3 ] && jq -e ".exit == 3" <<<"$out"' _ "$bosun"
  rm -rf "$HOME/relay-build" # its name holds "bosun": uninstall's last check finds anything left that does
}

# bosun settings allow-wake for real (docs/design/control-panel.md, "The wake without a password"): root's wake
# helper and its sudoers rule, through a real terminal. This Mac's sudo runs any command with no password, so what
# shows the rule is sudo -l's list and visudo, not that sudo -n runs it; the settings then move the wake through it.
# sudo -v still asks for the password here (sudoers' verifypw: every rule of mine must be NOPASSWD, and the
# admin group's is not), as it would on your Mac: it is typed, admin.
wake_of() { # <start, HH:MM>: the wake bosun sets for it (a minute later: BOSUN_WAKE_DELAY_MINUTES), as the helper
  # takes it and as pmset -g sched prints it ("07:16:00 7:16AM")
  python3 -c 'import datetime, sys
t = datetime.datetime.strptime(sys.argv[1], "%H:%M") + datetime.timedelta(minutes=1)
hour = t.hour - 12 if t.hour > 12 else t.hour
print(t.strftime("%H:%M:00"), "%d:%02d%s" % (hour, t.minute, "AM" if t.hour < 12 else "PM"))' "$1"
}
wake_helper_ran() { # <bosun> <days> <the start, HH:MM> <log>: bosun settings set, with no terminal, moved the wake
  # through the helper
  if ! "$1" settings set BOSUN_START_TIME="$3" </dev/null >"$4" 2>&1 ||
    ! grep -qF "setting repeating wake: sudo -n /Library/PrivilegedHelperTools/bosun-wake $2 $(wake_of "$3" | cut -d" " -f1)" "$4"; then
    cat "$4"
    pmset -g sched
    return 1
  fi
}
wake_helper_for_real() {
  local bosun="$HOME/.local/bin/bosun" helper=/Library/PrivilegedHelperTools/bosun-wake rule=/etc/sudoers.d/bosun-wake
  local out="$OUT/allow-wake.txt" days start wake label ask=()
  # sudo asks for the password where it needs one: the Tart VM's sudo -v does (sudoers' verifypw), a GitHub
  # runner's never does (NOPASSWD for everything), so the password is typed only where sudo -n -v cannot pass.
  sudo -k
  sudo -n -v 2>/dev/null || ask=("Password:" "admin<enter>")
  days="$("$bosun" settings get --json | jq -r .settings.BOSUN_DAYS.value)"
  start="$("$bosun" settings get --json | jq -r .settings.BOSUN_START_TIME.value)"
  read -r wake label <<<"$(wake_of "$start")"
  echo "the wake helper: bosun settings allow-wake, for real (bosun wakes the Mac at $label, $days)"
  echo "  note  $(sudo -V | head -1)"
  check "allow-wake, in a real terminal, asks for the password once (where sudo asks) and sets it up (exit 0)" python3 \
    "$ROOT/tests/sandbox/drive.py" "$out" ${ask[@]+"${ask[@]}"} "done: bosun moves" "" -- "$bosun" settings allow-wake
  cat "$out"
  check "... the helper root's, 755, this bosun's byte for byte, in a folder of root's (made, on a new Mac)" bash -c '
    [ "$(stat -f "%u %Lp" "$1")" = "0 755" ] && cmp -s "$2" "$1" && [ "$(stat -f %u "${1%/*}")" = 0 ] &&
      [ -z "$(find "${1%/*}" -maxdepth 0 -perm -0022)" ]' _ "$helper" "$HOME/.local/share/bosun/templates/bosun-wake"
  check "... the rule root's, 440, for me and exactly the helper" bash -c '
    [ "$(stat -f "%u %Lp" "$1")" = "0 440" ] && sudo grep -qx "#$(id -u) ALL=(root) NOPASSWD: $2" "$1"' _ "$rule" "$helper"
  check "... which sudo reads: visudo -cf passes it, and sudo -l lists it" bash -c '
    sudo visudo -cf "$2" >/dev/null && sudo -l | grep -qF "NOPASSWD: $1"' _ "$helper" "$rule"
  check "... nothing left beside them" bash -c '[ ! -e "$1/.bosun-wake.new" ] && [ ! -e "$2/.bosun-wake.new" ]' _ "${helper%/*}" "${rule%/*}"
  check "... and doctor says so" bash -c '"$1" doctor 2>&1 | grep -q "without your password"' _ "$bosun"
  check "allow-wake again: already set up, with no password asked" bash -c '
    python3 "$1" "$2" "already set up" "" -- "$3" settings allow-wake && ! grep -q "Password:" "$2"' \
    _ "$ROOT/tests/sandbox/drive.py" "$OUT/allow-again.txt" "$bosun"
  check "the helper as root sets pmset's repeating wake" bash -c '
    sudo -n "$1" MTWRFSU 06:07:00 && pmset -g sched | grep -i -A3 repeating | grep -q "6:07AM every day"' _ "$helper"
  check "... and as root still refuses anything else, leaving the wake" bash -c '
    ! sudo -n "$1" MTWRFSU "06:08:00;id" 2>/dev/null && ! sudo -n "$1" repeat cancel 2>/dev/null &&
      pmset -g sched | grep -i -A3 repeating | grep -q "6:07AM every day"' _ "$helper"
  # What the helper never lets through, recorded: whether pmset itself takes a second event after the first.
  # shellcheck disable=SC2024 # the output is mine to keep, not root's
  if sudo pmset repeat wakeorpoweron MTWRFSU 06:09:00 shutdown MTWRFSU 23:00:00 >"$OUT/pmset-two.txt" 2>&1; then
    echo "  note  pmset repeat takes a second event after the first: $(pmset -g sched | grep -i -A3 repeating | tr '\n' ' ')"
  else
    echo "  note  pmset repeat refuses a second event after the first: $(tr '\n' ' ' <"$OUT/pmset-two.txt")"
  fi
  sudo pmset repeat cancel
  check "the helper puts bosun's wake back: $label, alone" bash -c '
    sudo -n "$1" "$2" "$3" && [ "$(pmset -g sched | grep -i -A3 repeating | grep -ci "at ")" = 1 ] &&
      pmset -g sched | grep -i -A3 repeating | grep -q "wakepoweron at $4 "' _ "$helper" "$days" "$wake" "$label"
  check "bosun settings set, with no terminal, moves bosun's wake through the helper" wake_helper_ran "$bosun" "$days" 05:20 "$OUT/set-wake.txt"
  check "... to 5:21AM" bash -c 'pmset -g sched | grep -i -A3 repeating | grep -q "wakepoweron at 5:21AM "'
  check "... and back to $start ($label)" bash -c '
    "$1" settings set BOSUN_START_TIME="$2" </dev/null >/dev/null 2>&1 && pmset -g sched | grep -i -A3 repeating | grep -q "wakepoweron at $3 "' _ "$bosun" "$start" "$label"
  check "allow-wake --off takes both away" python3 "$ROOT/tests/sandbox/drive.py" "$OUT/allow-off.txt" \
    ${ask[@]+"${ask[@]}"} "taken away" "" -- "$bosun" settings allow-wake --off
  check "... both gone, and sudo -l no longer lists it" bash -c '[ ! -e "$1" ] && [ ! -e "$2" ] && ! sudo -l | grep -qF "$1"' _ "$helper" "$rule"
  check "allow-wake again, for the uninstall to take away" python3 "$ROOT/tests/sandbox/drive.py" "$OUT/allow-wake-last.txt" \
    ${ask[@]+"${ask[@]}"} "done: bosun moves" "" -- "$bosun" settings allow-wake
}

# The tools `bosun app` runs (docs/design/menu-bar.md), for real, on a bundle made here. No Developer ID is on
# this Mac, so it is signed ad hoc: the two things macOS says of such an app (no team, not notarized) are the
# refusals bosun's checks rest on. The notarized case is the real release, which needs the publisher's Team ID.
# xattr, as bosun doctor reads the download mark on Codex's code-mode host (codex_state.install_finding): a stand-in
# Codex beside a host file that is never run, marked as Homebrew marks a cask, then with the mark taken off; and
# codesign, as bosun launch checks a marked program before it takes the mark off (lib/download_marks.py).
code_mode_finding() { # <codex>: with the PATH bosun runs it with (lib/common.sh), whose python3 is Homebrew's
  env PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH" python3 "$HOME/.local/share/bosun/lib/agent_state.py" \
    install-finding codex "$1" </dev/null
}
doctor_reads_marks() {
  local work
  work="$(mktemp -d)"
  mkdir -p "$work/bin"
  printf '#!/bin/sh\nexit 0\n' >"$work/bin/codex"
  : >"$work/bin/codex-code-mode-host"
  chmod +x "$work/bin/codex"
  xattr -w com.apple.quarantine "0181;$(printf '%x' "$(date +%s)");Homebrew Cask;$(uuidgen)" "$work/bin/codex-code-mode-host"
  check "doctor warns of Codex's code-mode host while it carries the download mark" \
    bash -c 'grep -q "^warn.*download mark" <<<"$1"' _ "$(code_mode_finding "$work/bin/codex")"
  xattr -d com.apple.quarantine "$work/bin/codex-code-mode-host"
  check "... and says it is fine once the mark is off" bash -c 'grep -q "^ok.*no download mark" <<<"$1"' _ "$(code_mode_finding "$work/bin/codex")"
  # The launch's step with the real codesign: Apple's own programs are signed with no Developer ID team, so a codex
  # that is one of them gets no mark taken off beside it (a notarized Codex: probe 16, and the live suite).
  # Executable, as Codex's own are (cp keeps the mode of the empty host above, which only its program list skips)
  cp /usr/bin/true "$work/bin/codex"
  cp /usr/bin/true "$work/bin/codex-code-mode-host"
  chmod +x "$work/bin/codex-code-mode-host"
  xattr -w com.apple.quarantine "0181;$(printf '%x' "$(date +%s)");Homebrew Cask;$(uuidgen)" "$work/bin/codex-code-mode-host"
  check "a window's launch leaves the mark on a program codesign does not confirm, and says why" \
    bash -c 'grep -q "^left macOS.s download mark on .*codex-code-mode-host: .* is not signed with a Developer ID" <<<"$1"' _ \
    "$(code_mode_step let-through "$work/bin/codex")"
  check "... and the mark stays" xattr -p com.apple.quarantine "$work/bin/codex-code-mode-host"
}
code_mode_step() { # <let-through|would-let-through> <codex>, as bosun launch runs it
  env PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH" python3 "$HOME/.local/share/bosun/lib/agent_state.py" \
    "$1" codex "$2" </dev/null
}

app_tools() {
  local work app bosun="$HOME/.local/bin/bosun"
  work="$(mktemp -d)"
  app="$work/bosun.app"
  echo "the tools bosun app runs, for real"
  mkdir -p "$app/Contents/MacOS"
  printf '#!/bin/sh\nexit 0\n' >"$app/Contents/MacOS/bosun"
  chmod +x "$app/Contents/MacOS/bosun"
  cat >"$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>bosun</string>
  <key>CFBundleIdentifier</key><string>ai.example.bosun</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.0.1</string>
</dict></plist>
PLIST
  check "codesign signs a bundle ad hoc" codesign --force --sign - "$app"
  check "codesign --verify --deep --strict passes on it" codesign --verify --deep --strict "$app"
  # The Developer ID requirement bosun builds (lib/app_release.py requirement), for a made-up Team ID: text
  # introduced by = (`-R =<text>`; without the =, codesign takes it for a file name).
  local requirement='anchor apple generic and identifier "ai.example.bosun" and certificate 1[field.1.2.840.113635.100.6.2.6] /* exists */ and certificate leaf[field.1.2.840.113635.100.6.1.13] /* exists */ and certificate leaf[subject.OU] = "ABCDE12345"' # pragma: allowlist secret gitleaks:allow
  check "codesign accepts a requirement an ad hoc bundle meets, with -R and the = (exit 0)" codesign --verify --deep --strict -R '=identifier "ai.example.bosun"' "$app"
  check "... and fails one it does not meet with exit 3" bash -c 'codesign --verify --deep --strict -R "=identifier \"other\"" "$1" 2>/dev/null; [ $? = 3 ]' _ "$app"
  check "the Developer ID requirement refuses an ad hoc bundle, with exit 3" bash -c 'codesign --verify --deep --strict -R "=$1" "$2" 2>/dev/null; [ $? = 3 ]' _ "$requirement" "$app"
  check "... and a requirement codesign cannot read fails too, rather than passing" bash -c '! codesign --verify --deep --strict -R "=anchor apple generic and (" "$1" 2>/dev/null' _ "$app"
  # A signer can put a line that looks like a Team ID in the identifier (codesign takes a newline in it) ahead of
  # the real one in what `codesign -dv` prints: the requirement does not read that text.
  mkdir -p "$work/forged"
  cp -R "$app" "$work/forged/bosun.app"
  codesign --force --sign - -i $'foo\nTeamIdentifier=ABCDE12345' "$work/forged/bosun.app" >/dev/null 2>&1
  check "codesign -dv of a bundle with a forged identifier does show TeamIdentifier=ABCDE12345 first" bash -c 'codesign -dv "$1" 2>&1 | grep -qx "TeamIdentifier=ABCDE12345"' _ "$work/forged/bosun.app"
  check "... but the Developer ID requirement still refuses it, with exit 3" bash -c 'codesign --verify --deep --strict -R "=$1" "$2" 2>/dev/null; [ $? = 3 ]' _ "$requirement" "$work/forged/bosun.app"
  # A Tart VM has Gatekeeper's assessments off ("override=security disabled": spctl accepts anything); a runner and a
  # user's Mac have them on, which is what this checks against.
  spctl --status | grep -q "assessments enabled" || { sudo spctl --global-enable && echo "  note  assessments were disabled on this Mac: enabled"; }
  check "spctl --assess --type execute -vv rejects it, as it would an app that is not notarized (no Notarized Developer ID line)" bash -c 'out="$(spctl --assess --type execute -vv "$1" 2>&1)"; [ $? -ne 0 ] && ! grep -qx "source=Notarized Developer ID" <<<"$out"' _ "$app"
  check "ditto -x -k unpacks a zip made with ditto -c -k --keepParent into one bosun.app" bash -c '
    ditto -c -k --keepParent "$1" "$2/release.zip" && mkdir "$2/unpacked" && ditto -x -k "$2/release.zip" "$2/unpacked" &&
      [ "$(ls "$2/unpacked")" = bosun.app ]' _ "$app" "$work"
  check "... and what it unpacks is still a signed bundle" codesign --verify --deep --strict "$work/unpacked/bosun.app"
  app_build_tools "$work" "$app"
  check "osascript does not say an app that is not there is running, asked by its bundle id" bash -c '[ "$(osascript -e "application id \"ai.example.bosun\" is running" 2>/dev/null)" != true ]'
  check "... and says it of one that is: Finder" bash -c '[ "$(osascript -e "application id \"com.apple.finder\" is running")" = true ]'
  check "open is there" command -v open
  check "bosun app status --json answers on this Mac, with no app" bash -c 'jq -e ".contract == 1 and .installed == null and .login == false" <<<"$("$1" app status --json)"' _ "$bosun"
  check "bosun app login on is refused while no app is installed" bash -c '! out="$("$1" app login on 2>&1)" && grep -q "bosun.app is not installed" <<<"$out"' _ "$bosun"
  rm -rf "$work"
}

# ---- the console's job, `bosun quit` and the update to the next release (docs/design/menu-bar.md) ----

# <seconds>: the console's process is gone, and stays so a while (launchd would have restarted it by then)
console_stays_stopped() {
  local deadline=$((SECONDS + $1))
  while console_process; do
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 1
  done
  sleep 8
  ! console_process && [ "$(job_state "$LABEL.console")" != running ]
}

# BOSUN_CONSOLE_ALWAYS=1, which bosun.env says and install.sh acts on: launchd's job for the console, loaded
# with the state folder having no console/ yet, runs nothing; `bosun start` makes its marker and it serves; with
# the marker gone it stays stopped, also when it is loaded again (RunAtLoad is off: ruling 11 of the design).
console_job_for_real() {
  local bosun="$HOME/.local/bin/bosun" job="$LABEL.console" marker="$STATE/console/wanted"
  local plist="$HOME/Library/LaunchAgents/$LABEL.console.plist"
  echo "the console's launchd job, with BOSUN_CONSOLE_ALWAYS=1"
  check "before it, the state folder has no console/ and there is no job" bash -c '[ ! -e "$1" ] && ! launchctl print "$2"' _ "$STATE/console" "$DOMAIN/$job"
  sed -i '' 's/^BOSUN_CONSOLE_ALWAYS=.*/BOSUN_CONSOLE_ALWAYS="1"/' "$CONFIG/bosun.env"
  check "bosun.env says BOSUN_CONSOLE_ALWAYS=1" grep -qx 'BOSUN_CONSOLE_ALWAYS="1"' "$CONFIG/bosun.env"
  check "install.sh loads the job" bash -c '"$1/install.sh" >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$DIR" "$OUT/console-install.txt"
  check "$job is loaded" launchctl print "$DOMAIN/$job"
  check "... its plist is valid" plutil -lint -s "$plist"
  sleep 5
  check "... and runs nothing: not running, no console process, no marker, no console/ folder" bash -c '
    [ "$(launchctl print "$1" | sed -n "s/^[[:space:]]*state = //p" | head -1)" != running ] && ! pgrep -f "lib/console_server\.py" &&
      [ ! -e "$2" ] && [ ! -e "$3" ]' _ "$DOMAIN/$job" "$marker" "$STATE/console"
  check "bosun status --json says the console is not running" status_says '.console.running == false'

  check "bosun start returns, exit 0" "$bosun" start
  check "... its marker is there" test -e "$marker"
  check "... and the console answers within seconds" wait_for 30 console_answers
  check "... as the job's process: $job is running" test "$(job_state "$job")" = running
  check "bosun status --json says it runs, and gives no address" status_says '.console.running == true and .console.url == null'
  check "bosun console --url prints the address, which has a token" bash -c '"$1" console --url | grep -Eq "^http://127\.0\.0\.1:[0-9]+/\?t=[A-Za-z0-9_-]{43,}$"' _ "$bosun"

  rm -f "$marker"
  launchctl kill TERM "$DOMAIN/$job"
  check "with the marker gone and the console stopped, it stays stopped" console_stays_stopped 30
  check "... and the job is still loaded" launchctl print "$DOMAIN/$job"
  launchctl bootout "$DOMAIN/$job"
  check "unloaded, and loaded again (what a reboot or install.sh does) with the marker still gone: no console process" bash -c '
    ! launchctl print "$1" >/dev/null 2>&1 && launchctl bootstrap "$2" "$3" && sleep 8 && launchctl print "$1" >/dev/null &&
      ! pgrep -f "lib/console_server\.py" && [ "$(launchctl print "$1" | sed -n "s/^[[:space:]]*state = //p" | head -1)" != running ]' _ \
    "$DOMAIN/$job" "$DOMAIN" "$plist"
  check "bosun start again makes the marker" bash -c '"$1" start >/dev/null 2>&1 && [ -e "$2" ]' _ "$bosun" "$marker"
  check "... and the console is back" wait_for 30 console_answers
  "$bosun" stop >/dev/null 2>&1
}

# `bosun quit` on a Mac that is up: nothing of bosun is left running, what the watchdog and the morning job do
# about it (nothing), and `bosun morning --now` ending it. Run from here, outside bosun's windows.
quit_for_real() {
  local bosun="$HOME/.local/bin/bosun" paused
  echo "bosun quit --stop-now --pause-morning --sleep, for real"
  check "bosun morning --now --awake-minutes 30 brings it all up, with a keep-awake" "$bosun" morning --now --awake-minutes 30
  check "... the orchestrator's window" wait_for 60 has_window orchestrator
  check "... a caffeinate" pgrep -x caffeinate
  check "... the console" wait_for 30 console_answers
  check "bosun quit --plan --json changes nothing" bash -c '"$1" quit --plan --json | jq -e ".contract == 1" && tmux -L bosun has-session -t "=bosun"' _ "$bosun"
  check "bosun quit --stop-now --pause-morning --sleep ends well, exit 0" "$bosun" quit --stop-now --pause-morning --sleep
  check "... no tmux server" no_tmux_server
  check "... no caffeinate" bash -c '! pgrep -x caffeinate'
  check "... no console process, and its job is not running" bash -c '
    ! pgrep -f "lib/console_server\.py" && [ "$(launchctl print "$1" | sed -n "s/^[[:space:]]*state = //p" | head -1)" != running ]' _ "$DOMAIN/$LABEL.console"
  check "... the console's marker is gone, which keeps its job down" test ! -e "$STATE/console/wanted"
  check "... quit.json says since when, with the morning paused" jq -e '.morning_paused == true and (.since | type == "string")' "$STATE/quit.json"
  check "bosun status --json says stopped, the morning paused, nothing running" \
    status_says '.level == "stopped" and .stopped.morning_paused == true and .console.running == false and (.windows | length == 0) and .keep_awake_until == null'

  : >"$STATE/logs/watchdog.launchd.out"
  launchctl kickstart -k "$DOMAIN/$LABEL.watchdog"
  check "the watchdog's next run, started by launchd, logs that it skipped" wait_for 90 watchdog_skipped
  check "... and started nothing" no_tmux_server
  paused="$(morning_lines "the morning start is paused")"
  launchctl kickstart -k "$DOMAIN/$LABEL"
  check "the morning job, kickstarted, logs that its start is paused" wait_for 90 morning_lines_above "the morning start is paused" "$paused"
  sleep 10
  check "... and starts nothing: no tmux server, no console, no caffeinate" bash -c '
    ! tmux -L bosun info && ! pgrep -f "lib/console_server\.py" && ! pgrep -x caffeinate'
  check "... the quit is still on record" test -e "$STATE/quit.json"

  check "bosun morning --now brings everything back, exit 0" "$bosun" morning --now
  check "... the quit record is gone" test ! -e "$STATE/quit.json"
  check "... the orchestrator's window" wait_for 60 has_window orchestrator
  check "... and the repo's" wait_for 60 has_window acme-api
  check "... the console's marker is made" test -e "$STATE/console/wanted"
  check "... and the console answers" wait_for 30 console_answers
  check "bosun status --json no longer says stopped" status_says '.stopped == null'
  "$bosun" stop >/dev/null 2>&1
}

# The install is on the releases (the default), in the origin tests/sandbox/e2e_lib.sh's a_next_release adds to.
releases_for_real() {
  local bosun="$HOME/.local/bin/bosun" next="v2026.11.02" first="$BOSUN_E2E_RELEASE" first_commit out="$OUT/release-update.txt"
  echo "releases: the install took the newest, and bosun update moves to the next"
  first_commit="$(git --git-dir="$HOME/origin.git" rev-parse "$first^{commit}")"
  check "bosun.env says the install follows the releases" grep -qx 'BOSUN_UPDATE_CHANNEL="releases"' "$CONFIG/bosun.env"
  check "get.sh installed the release $first: the version in use is its commit" test -n "$first_commit" -a "$(version_in_use)" = "$first_commit"
  check "... bosun.git has no tag (a release is fetched into a remote ref)" bash -c '[ -z "$(git --git-dir="$1/bosun.git" tag -l)" ]' _ "$VERSIONS"
  check "bosun update --check --json: releases, $first installed, up to date" bash -c '
    "$1" update --check --json | jq -e --arg v "$2" ".channel == \"releases\" and .installed.version == \$v and .latest.version == \$v and .available == false and .error == null"' _ "$bosun" "$first"
  check "bosun update --check: one line, up to date" bash -c '"$1" update --check | grep -q "up to date"' _ "$bosun"
  "$bosun" ledger spawn --title "Before the update" --ask "Be migrated by it" --via "user: test" >/dev/null
  check "the next release is made: the patch commit, tagged $next, in the origin" a_next_release "$next"
  check "bosun update --check --json sees it, with its notes from the tag's message" bash -c '
    "$1" update --check --json | jq -e --arg v "$2" --arg f "ledger goes to format $3" ".available == true and .latest.version == \$v and (.latest.notes | contains(\$f)) and .skipped == false and .error == null"' _ "$bosun" "$next" "$LN"
  check "... the check changed nothing: still one version folder, and the same version in use" test "$(version_folders)" = 1 -a "$(version_in_use)" = "$first_commit"
  check "bosun update --skip $next: --check says skipped, and still available" bash -c '
    "$1" update --skip "$2" >/dev/null && "$1" update --check --json | jq -e ".skipped == true and .available == true"' _ "$bosun" "$next"
  check "bosun update --yes moves to it anyway" bash -c '"$1" update --yes >"$2" 2>&1 || { tail -25 "$2"; exit 1; }' _ "$bosun" "$out"
  cat "$out"
  check "... the version in use is the next release's commit, in a folder beside the first" test "$(version_in_use)" = "$(git -C "$OUT/next" rev-parse HEAD)" -a "$(version_folders)" = 2
  check "... and the install path is still a link to the one in use" test -L "$DIR" -a "$(readlink "$HOME/.local/bin/bosun")" = "$DIR/bin/bosun"
  check "... the ledger went to format $LN, with the patch's migration" test "$(jq -r '"\(.version) \(.update_patch)"' "$STATE/ledger.json")" = "$LN migrated"
  check "bosun update --check --json: $next installed, up to date" bash -c '
    "$1" update --check --json | jq -e --arg v "$2" ".installed.version == \$v and .available == false and .error == null"' _ "$bosun" "$next"
  check "the jobs name the install path (the link), not the version's folder" bash -c '
    grep -qF "$1/bin/bosun" "$2" && ! grep -qF "$3" "$2"' _ "$DIR" "$HOME/Library/LaunchAgents/$LABEL.plist" "$(cd "$DIR" && pwd -P)"
  check "the console job was restarted by the update, and answers" wait_for 60 console_answers
  check "bosun doctor passes on the new version" bash -c '"$1" doctor >"$2" 2>&1 || { tail -20 "$2"; exit 1; }' _ "$bosun" "$OUT/doctor-after-update.txt"
}

# --branch, on the install the releases left at the next one (docs/updating.md, "Trying a branch"): a branch of the
# local origin, one commit after main's head, followed and updated to; main again; then the releases again.
branch_for_real() {
  local bosun="$HOME/.local/bin/bosun" tree="$OUT/try" main_commit try_commit
  echo "--branch: a branch of the origin followed, then main again, then the releases"
  main_commit="$(git --git-dir="$HOME/origin.git" rev-parse main)"
  rm -rf "$tree"
  git clone -q --branch main "$HOME/origin.git" "$tree" && printf '\nOn try-x.\n' >>"$tree/README.md" &&
    git -C "$tree" -c user.name=sandbox -c user.email=sandbox@example.com commit -qam "on try-x" &&
    git -C "$tree" push -q origin HEAD:refs/heads/try-x
  try_commit="$(git -C "$tree" rev-parse HEAD)"
  check "a branch try-x in the origin, a commit after main's head" test -n "$try_commit" -a "$try_commit" != "$main_commit"
  check "--branch to a branch the origin does not have is refused, and nothing changes" bash -c '
    ! out="$("$1" update --branch nope --yes 2>&1)" && grep -q "has no branch nope: nothing changed" <<<"$out" &&
      [ "$(git --git-dir="$2/bosun.git" config bosun.branch)" = main ] && grep -qx "BOSUN_UPDATE_CHANNEL=\"releases\"" "$3/bosun.env"' \
    _ "$bosun" "$VERSIONS" "$CONFIG"
  check "--branch try-x --yes (exit 0)" bash -c '"$1" update --branch try-x --yes >"$2" 2>&1 || { tail -25 "$2"; exit 1; }' _ "$bosun" "$OUT/branch.txt"
  check "... says the install follows try-x from now on" grep -qx "bosun follows try-x from now on (bosun update --branch main follows main again)" "$OUT/branch.txt"
  check "... bosun.branch is try-x, the channel main in bosun.env" bash -c '
    [ "$(git --git-dir="$1/bosun.git" config bosun.branch)" = try-x ] && grep -qE "^BOSUN_UPDATE_CHANNEL=\"?main\"?$" "$2/bosun.env"' _ "$VERSIONS" "$CONFIG"
  check "... and the head of try-x in use" test "$(version_in_use)" = "$try_commit"
  check "bosun update --check: up to date with the head of try-x" bash -c '"$1" update --check | grep -q "up to date"' _ "$bosun"
  check "--branch main --yes follows main again (exit 0)" bash -c '"$1" update --branch main --yes >"$2" 2>&1 || { tail -25 "$2"; exit 1; }' _ "$bosun" "$OUT/branch-main.txt"
  check "... bosun.branch main, and main's head in use" bash -c '
    [ "$(git --git-dir="$1/bosun.git" config bosun.branch)" = main ] && [ "$2" = "$3" ]' _ "$VERSIONS" "$(version_in_use)" "$main_commit"
  check "the releases again (bosun settings set): --check says the release in use is the newest" bash -c '
    "$1" settings set BOSUN_UPDATE_CHANNEL=releases >/dev/null && "$1" update --check --json | jq -e ".channel == \"releases\" and .available == false and .error == null"' _ "$bosun"
}

# Through a real terminal, with real launchd and pmset.
uninstall() {
  local bosun="$HOME/.local/bin/bosun" state="$HOME/.local/state/bosun" out="$OUT/uninstall.txt"
  local drive=(python3 "$ROOT/tests/sandbox/drive.py" "$out") settings ledger
  echo "uninstall, through a real terminal"
  "$bosun" start >/dev/null 2>&1
  "$bosun" ledger spawn --title "Keep me" --ask "Stay through an uninstall" --via "user: test" >/dev/null
  "$bosun" kg import "$ROOT/tests/fixtures/knowledge/acme-import.jsonl" --apply --auto-confirm >/dev/null 2>&1
  settings="$(settings_sum)"
  ledger="$(cksum <"$state/ledger.json")"

  check "Enter at are-you-sure is a no" "${drive[@]}" "Are you sure" "<enter>" -- "$bosun" uninstall
  cat "$out"
  check "... which says so" grep -q "Nothing was changed" "$out"
  check "... and it is so" launchctl print "$DOMAIN/$LABEL"
  check "... with the wake still set" bash -c 'pmset -g sched | grep -i -A3 "repeating" | grep -iq wake'
  check "... and the windows up" tmux -L bosun has-session -t "=bosun"

  uninstall_keeping_records "$settings" "$ledger"
  install_again "$settings"
  check "... your ledger" bash -c '"$1" ledger list | grep -q "Keep me"' _ "$bosun"
  check "... the jobs" launchctl print "$DOMAIN/$LABEL"
  check "... the wake" bash -c 'pmset -g sched | grep -i -A3 "repeating" | grep -iq wake'

  echo "a file handed over with a task (delegate --attach), which the final uninstall takes away"
  local worktrees="$HOME/Development/acme-api.worktrees"
  printf 'png' >"$HOME/Desktop/shot.png"
  "$bosun" ledger upsert 'slack:C0000000001/1700000001.000001' --kind mention --title 'Look at the totals' >/dev/null
  check "--attach copies it into the window's worktrees folder, beside the repository" bash -c '
    BOSUN_SEND_DRY_RUN=1 "$1" delegate investigate --id "slack:C0000000001/1700000001.000001" --ask "check the totals" \
      --window acme-api --attach "$2" >/dev/null 2>&1 && cmp -s "$2" "$3/.bosun-attachments/slack-C0000000001-1700000001.000001/shot.png"' \
    _ "$bosun" "$HOME/Desktop/shot.png" "$worktrees"
  check "... and never into the repository" test ! -e "$HOME/Development/acme-api/.bosun-attachments"

  echo "a wake that is not bosun's"
  sudo pmset repeat wakeorpoweron MTWRFSU 03:17:00
  check "uninstall leaves it" bash -c '"$1" uninstall --yes --purge >"$2" 2>&1; pmset -g sched | grep -i -A3 "repeating" | grep -q "3:17AM"' _ "$bosun" "$out"
  cat "$out"
  check "... and says so" grep -q "may not be bosun" "$out"
  sudo pmset repeat cancel
  jobs_are_gone
  check "the job that runs --now is unloaded and its plist gone too" bash -c '! launchctl print "$1" && [ ! -e "$2" ]' _ "$DOMAIN/$LABEL.now" "$HOME/Library/LaunchAgents/$LABEL.now.plist"
  check "the copies delegate --attach made are gone, and the worktrees folder with them" test ! -e "$worktrees"
  check "the state folder is gone" test ! -e "$state"
  check "the config folder is gone" test ! -e "$CONFIG"
  check "nothing named bosun is left in this home folder" bash -c '[ -z "$1" ] || { echo "$1"; exit 1; }' _ "$(named_bosun)"
  check "the agent's own config is still there" jq -e '.hasCompletedOnboarding == true' "$HOME/.claude.json"
}

# bosun adopt for real (docs/design/projects.md, "Stage A2"), as a person goes live with it, every step a bosun
# command: a Codex conversation of mine (the Codex stand-in's file, started in an editor) checked by the preflight,
# the repository mask widened with bosun settings set, the window added by adopt --add, and bosun start resuming it
# in its window with the adoption prompt; then each step undone as it says.
adopt_session() { "$HOME/.local/bin/bosun" sessions --json | jq -r '.[] | select(.name == "acme-lantern") | .agent.sessionId // empty'; }
adopt_resumes() { [ "$(adopt_session)" = "$1" ]; }
# adopt_greeted <session file>: a turn in it is the adoption prompt
adopt_greeted() { jq -se 'any(.[]; .payload.role == "user" and (.payload.text | contains("bosun now runs this conversation, in its window acme-lantern")))' "$1" >/dev/null; }
# adopt_turn_ended: the adoption prompt's turn has ended (its record no longer greets)
adopt_turn_ended() { python3 "$HOME/.local/share/bosun/lib/adoption.py" state --state-dir "$HOME/.local/state/bosun" acme-lantern | grep -q '^adopted'; }
adopt_for_real() {
  local bosun="$HOME/.local/bin/bosun" repo="$HOME/Development/acme-lantern" id="01a1bbbb-0000-7000-8000-000000000001"
  local file mask out line widened=0 before
  before="$(mktemp -d)/sessions.yml"
  echo "bosun adopt: a Codex conversation of mine handed to a window, no file edited by hand"
  "$bosun" stop >/dev/null 2>&1
  cp "$ROOT/tests/sandbox/codex-stand-in" "$HOME/.local/bin/codex"
  a_repo_by_hand acme-lantern git@github.com:other-org/lantern.git
  repo="$(cd "$repo" && pwd -P)"
  file="$HOME/.codex/sessions/2026/10/12/rollout-2026-10-12T09-12-33-$id.jsonl"
  mkdir -p "$(dirname "$file")"
  {
    jq -cn --arg id "$id" --arg cwd "$repo" '{timestamp: "2026-10-12T09:12:33.000Z", type: "session_meta", payload: {id: $id, cwd: $cwd, originator: "codex-tui", cli_version: "0.174.0", source: "vscode", thread_source: "user"}}'
    printf '%s\n' '{"timestamp":"2026-10-12T09:13:00.000Z","type":"response_item","payload":{"type":"message","role":"user","text":"an earlier ask of mine"}}'
  } >"$file"
  cp "$CONFIG/sessions.yml" "$before"
  out="$("$bosun" adopt acme-lantern "$id" --harness codex --add --dry-run 2>&1)"
  while IFS= read -r line; do echo "  note  $line"; done <<<"$out"
  check "the preflight finds the conversation, a person's" grep -qF "conversation  $id: a person's Codex conversation" <<<"$out"
  check "... held by no process" grep -qF "held by       no process" <<<"$out"
  check "... in its folder, a repository with an origin" grep -qF "folder        $repo (a git repository; origin other-org/lantern)" <<<"$out"
  check "... Codex installed and logged in" grep -q "agent .*Codex: .*, logged in" <<<"$out"
  check "... and that Codex does not trust the folder yet, with the bosun trust to run" grep -qF "does NOT trust $repo yet, so its window would stall at the trust screen" <<<"$out"
  mask="$("$bosun" settings get --json | jq -r '.settings.BOSUN_REPO_MASK.value // ""')"
  if grep -qF "covers other-org/lantern" <<<"$out"; then
    echo "  note  the mask '$mask' covers other-org/lantern already"
  else
    check "... and says the settings set that widens the mask" grep -qF "bosun settings set 'BOSUN_REPO_MASK=${mask:+$mask }other-org/lantern'" <<<"$out"
    out="$("$bosun" settings set "BOSUN_REPO_MASK=${mask:+$mask }other-org/lantern" 2>&1)"
    check "settings set widens the mask, saying how to undo it" grep -q "^undo: bosun settings set " <<<"$out"
    widened=1
  fi
  check "the preflight then says the mask covers it" bash -c '"$1" adopt acme-lantern "$2" --harness codex --dry-run 2>&1 | grep -qF "covers other-org/lantern"' _ "$bosun" "$id"
  check "the preflight wrote nothing" bash -c 'cmp -s "$1" "$2" && ! jq -e ".\"acme-lantern\"" "$3" >/dev/null 2>&1' _ "$CONFIG/sessions.yml" "$before" "$HOME/.local/state/bosun/codex-sessions.json"
  out="$("$bosun" adopt acme-lantern "$id" --harness codex --add 2>&1)"
  check "adopt --add exits 0, adding the window's entry after a backup" grep -qF "sessions.yml  added acme-lantern's entry at the end of its list (backup: " <<<"$out"
  check "... every line of sessions.yml kept" bash -c '[ "$(head -c "$(wc -c <"$2")" "$1")" = "$(cat "$2")" ]' _ "$CONFIG/sessions.yml" "$before"
  check "bosun trust then trusts the folder for Codex, which sessions.yml now names" bash -c '"$1" trust "$2" >/dev/null 2>&1 && "$1" trust --check "$2" >/dev/null 2>&1' _ "$bosun" "$repo"
  check "bosun start opens the adopted window" bash -c '"$1" start >/dev/null 2>&1' _ "$bosun"
  check "... which resumes my conversation on Codex" wait_for 90 adopt_resumes "$id"
  check "... with the adoption prompt" wait_for 30 adopt_greeted "$file"
  check "... and no new conversation in its folder" bash -c '[ "$(find "$HOME/.codex/sessions" -name "*.jsonl" -exec head -1 {} \; | jq -s --arg cwd "$1" "[.[] | select(.payload.thread_source == \"user\" and .payload.cwd == \$cwd)] | length")" = 1 ]' _ "$repo"
  check "... whose turn then ends" wait_for 60 adopt_turn_ended
  check "doctor says the window's conversation was adopted, its adoption prompt sent" bash -c '"$1" doctor 2>&1 | grep -q "acme-lantern: its conversation $2 was adopted (bosun adopt)$"' _ "$bosun" "$id"
  "$bosun" stop >/dev/null 2>&1
  out="$("$bosun" adopt --forget acme-lantern 2>&1)"
  check "adopt --forget takes it all back: sessions.yml as it was" cmp -s "$CONFIG/sessions.yml" "$before"
  check "... and says how to adopt it again" grep -qF "bosun adopt acme-lantern $id --harness codex --add" <<<"$out"
  [ "$widened" = 0 ] || check "settings set puts the mask back" bash -c '"$1" settings set "BOSUN_REPO_MASK=$2" >/dev/null 2>&1' _ "$bosun" "$mask"
}

# bosun init's questions, one at a time, in a real terminal (a pty on this Mac, tests/sandbox/drive.py), from the piped
# installer as a person on a new Mac starts it (get.sh starts bosun init on /dev/tty): each question by its title at
# its step (drive.py's `?` steps), answered with Enter for the recommendation or a real choice. The walk names every
# question this Mac is asked, so a question added, taken away or moved fails it at once, with the screen: change the
# walk here with the wizard (lib/init_wizard.py). Not asked on this Mac, so not in the walk: the orchestrator's
# connectors (no MCP server here), which agent runs the repo sessions (Claude Code is the only one ready) and the AWS
# SSO profiles (none). The schedule's choices are the recommended one, which is bosun's default with no history of
# prompts here, and (2) Something else. The menu bar app is offered (app/publisher.json has a Team ID) and answered
# No (Yes downloads a release of the app, which this origin has not), which asks the start at login on its own.
WIZARD_WALK=(
  "?Which repos should get a window?" ""
  "[x] (1)  ~/Development/acme-api" "<enter>"
  "?When should bosun run?" "2"
  "Days, from" "MTWRFSU<enter>"
  "Start, HH:MM" "07:15<enter>"
  "Awake until" "18:45<enter>"
  "?How proactive should it be?" "<enter>"
  "?Which model should the sessions use?" "3"
  "?Should a stronger model advise Claude's windows?" "3"
  "?How should repo sessions handle permissions?" "<enter>"
  "?Should the Mac wake by itself?" "<enter>"
  "?Add bosun to the menu bar, and start it when you log in?" "n"
  "?Start bosun when you log in?" "<enter>"
  "?What should the phone call this Mac?" "c"
  "Name [" "Acme test Mac<enter>"
  "nothing has changed yet" "y"
  "Start the windows now?" "<enter>"
  "bosun is set up and running" ""
)
# Where the walk's screens go, as the terminal got them (drive.py --screens: NN.ansi, screens.html): beside the run,
# not in $OUT, which the summary removes, and with no "bosun" in any name, which uninstall's last check looks for.
# CI's install job uploads the folder.
SCREENS="${E2E_SCREENS:-$HOME/e2e-screens}"

# <log> <screens>: the installer's lines and the wizard's screens as a person's terminal shows them, in colour (the
# wizard's titles in bold cyan) and with the UTF-8 marks (the step bar), as lib/term_look.py decides for a terminal.
# Says what is missing. (grep reads the files itself: `cat ... | grep -q` fails under pipefail once grep stops early.)
wizard_look() {
  local missing=""
  grep -q "bosun · turn your coding agents" "$1" || missing="$missing the installer's header with its '·';"
  grep -qF "━" "$1" || missing="$missing the step bar's '━';"
  grep -qF $'\x1b[1;36m' "$2"/*.ansi || missing="$missing the titles in bold cyan;"
  [ -z "$missing" ] || {
    echo "missing:$missing"
    return 1
  }
}

# The walk: in Terminal.app on the clone's desktop when tests/sandbox/mac.sh takes pictures of it from the host
# (E2E_PICTURES: the folder its requests and answers go through, tests/sandbox/drive.py's --pictures), else in a
# terminal of drive.py's own (a pty), as on CI's runner, where no host can take pictures. Its report goes to
# $OUT/wizard-walk.txt; it returns drive.py's status.
walk_the_wizard() { # <log>
  local drive=(python3 "$ROOT/tests/sandbox/drive.py" --screens "$SCREENS/wizard" "$1" "${WIZARD_WALK[@]}" -- sh -c "cat '$GET_SH' | sh")
  if [ -z "${E2E_PICTURES:-}" ]; then
    echo "  note  no pictures of Terminal.app: no host takes them here (E2E_PICTURES), so the walk runs in a terminal of its own"
    env LANG=en_US.UTF-8 "${drive[@]}" >"$OUT/wizard-walk.txt" 2>&1
    return
  fi
  in_terminal_app "${drive[@]:0:1}" "${drive[1]}" --pictures "$E2E_PICTURES" "${drive[@]:2}"
}

# <command...> in a window of Terminal.app on the desktop, with this script's environment and Terminal.app's own TERM
# and locale, until it ends: no permission is needed to open a .command file. The window is 80 columns wide, as a new
# Terminal.app's is, and tall, at the top left, clear of the notices macOS shows at the top right (the jobs bosun
# loads bring one). What it writes to stderr goes to $OUT/wizard-walk.txt; it returns the command's status.
in_terminal_app() {
  local script="$OUT/wizard.command" status="$OUT/wizard.status"
  {
    echo '#!/bin/bash'
    export -p | grep -v -E '^declare -x (TERM|TERM_PROGRAM|LANG|LC_[A-Z]+|PWD|OLDPWD|SHLVL|SSH_[A-Z_]+)='
    # shellcheck disable=SC2016 # expands in Terminal.app
    printf '%s\n' "printf '\\033[3;0;0t\\033[8;45;80t'; clear" 'for _ in 1 2 3 4 5 6 7 8 9 10; do [ "$(stty size)" != "24 80" ] && break; sleep 0.5; done'
    printf 'cd ~ && %s 2>%q; echo $? >%q\n' "$(printf '%q ' "$@")" "$OUT/wizard-walk.txt" "$status"
  } >"$script"
  chmod +x "$script"
  open -a Terminal "$script" || return 1
  wait_for 900 test -s "$status" || {
    echo "the walk in Terminal.app did not end within 15 minutes" >>"$OUT/wizard-walk.txt"
    return 1
  }
  return "$(cat "$status")"
}

# Every picture the walk asked for answered "ok" by the host (tools/vnc_pictures.py, through tests/sandbox/mac.sh).
pictures_taken() {
  local name missing=""
  [ ! -e "$E2E_PICTURES/missed" ] || {
    echo "not answered in time: $(tr '\n' ' ' <"$E2E_PICTURES/missed")"
    return 1
  }
  while read -r name; do
    grep -qx ok "$E2E_PICTURES/$name.done" 2>/dev/null || missing="$missing $name"
  done <"$E2E_PICTURES/want"
  [ -z "$missing" ] || {
    echo "no picture of screen$missing (why: errors.txt beside the pictures on the host)"
    return 1
  }
}

# The walk, on a Mac bosun was taken off, with what a person's terminal has (Terminal.app's UTF-8 locale), then what it
# set up: the files as answered, the jobs, the wake and the windows. It leaves what the install part leaves for the
# parts after it: bosun installed, with the window acme-api.
wizard_for_real() {
  local bosun="$HOME/.local/bin/bosun" out="$OUT/wizard.txt" walked
  echo "bosun init's questions, one at a time, in a real terminal, from the piped installer"
  check "uninstall --yes --purge takes the install off first (exit 0)" bash -c '"$1" uninstall --yes --purge >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$bosun" "$OUT/wizard-uninstall.txt"
  check "nothing of bosun is here" bash -c '[ ! -e "$1" ] && [ ! -e "$2" ] && [ ! -e "$3" ]' _ "$DIR" "$VERSIONS" "$CONFIG"
  # What the walk knows of this Mac, which a part before this one could change: adopt adds a Codex and a repo, so it
  # comes after.
  check "this Mac has one repo in ~/Development, acme-api, as the walk knows" bash -c '[ "$(ls "$1")" = acme-api ] || { ls "$1"; exit 1; }' _ "$HOME/Development"
  check "... and no agent but Claude Code" bash -c '! command -v codex && ! command -v agy'
  walk_the_wizard "$out"
  walked=$?
  check "the piped installer hands over to the wizard, which asks the walk's questions, in its order, and finishes" test "$walked" = 0
  [ "$walked" = 0 ] || {
    sed 's/^/          /' "$OUT/wizard-walk.txt"
    echo "  note  a change to the wizard's questions? The walk is WIZARD_WALK in tests/install_e2e.sh: change it with them"
  }
  echo "  note  the walk's screens: $SCREENS/wizard (screens.html, and NN.ansi to cat in a terminal)"
  [ -z "${E2E_PICTURES:-}" ] || check "... in Terminal.app, a picture of each screen taken from the host" pictures_taken
  check "... the installer and the wizard in colour, with their UTF-8 marks" wizard_look "$out" "$SCREENS/wizard"
  check "... bosun doctor passing at the end of the install" grep -q "all checks passed" "$out"
  check "... versions side by side, the install path a link to the version in use" side_by_side
  check "... following the releases" grep -qx 'BOSUN_UPDATE_CHANNEL="releases"' "$CONFIG/bosun.env"
  check "the window it was given, and no other" bash -c 'grep -q "name: acme-api" "$1" && [ "$(grep -c "^  - name:" "$1")" = 1 ]' _ "$CONFIG/sessions.yml"
  check "... its folder trusted" trusted "$HOME/Development/acme-api"
  check "the schedule typed: every day, 07:15 to 18:45" bash -c 'grep -qx "BOSUN_DAYS=\"MTWRFSU\"" "$1" && grep -qx "BOSUN_START_TIME=\"07:15\"" "$1" && grep -qx "BOSUN_AWAKE_UNTIL=\"18:45\"" "$1"' _ "$CONFIG/bosun.env"
  check "the model chosen, sonnet" grep -qx 'BOSUN_MODEL="sonnet"' "$CONFIG/bosun.env"
  check "the advisor chosen, opus" grep -qx 'BOSUN_ADVISOR_MODEL="opus"' "$CONFIG/bosun.env"
  check "repo sessions in auto mode, as recommended" grep -q -- "--permission-mode auto" "$CONFIG/bosun.env"
  check "no menu bar app, as answered: no app, nor its login job" bash -c 'grep -qx "BOSUN_MENU_APP=\"0\"" "$1" && [ ! -e "$2/Applications/bosun.app" ] && ! launchctl print "$3.app"' _ "$CONFIG/bosun.env" "$HOME" "$DOMAIN/$LABEL"
  check "bosun starts at login, as recommended: its job loaded" bash -c 'grep -qx "BOSUN_START_AT_LOGIN=\"1\"" "$1" && launchctl print "$2.login"' _ "$CONFIG/bosun.env" "$DOMAIN/$LABEL"
  check "the name typed for the phone" grep -qx 'BOSUN_MAC_NAME="Acme test Mac"' "$CONFIG/bosun.env"
  check "the morning job loaded, at the start typed" bash -c 'launchctl print "$1" >/dev/null && grep -q "launchd job $2 loaded (runs at 07:15 on MTWRFSU)" "$3"' _ "$DOMAIN/$LABEL" "$LABEL" "$out"
  check "the Mac wakes by itself, a minute after the start: pmset's repeating wake at 7:16AM" bash -c 'pmset -g sched | grep -i -A3 "repeating" | grep -q "7:16AM"'
  check "the windows started, as answered" bash -c '[ "$1" = "acme-api checkin orchestrator " ] || { echo "windows: $1"; exit 1; }' _ "$(windows)"
}

# ---- the parts (tests/sandbox/e2e_parts.sh): each a group of the steps above ----

part_install() {
  a_new_machine
  follow_what_it_says
  install
  check "... versions side by side, the install path a link to the version in use" side_by_side
  nothing_chosen
  mac_names_are_read
  WINDOWS_ANSWERS_EXTRA='{"menu_app": false}' windows_by_answers acme-api
}
part_console_job() { console_job_for_real; }
part_launchd() { launchd_for_real; }
part_now_job() { now_job_for_real; }
part_tmux_job() {
  tmux_job_for_real
  tmux_job_loss_and_restart
}
part_agent_exit() { agent_exit_for_real; }
part_login_job() { login_job_for_real; }
# quit and releases need console-job: it turns the console's job on (BOSUN_CONSOLE_ALWAYS=1) and leaves its marker,
# and quit stops the console it brings up, releases checks the update restarted it.
part_quit() { quit_for_real; }
# Only with an origin that has a release in it (tests/sandbox/mac.sh and CI's install job make it: BOSUN_E2E_RELEASE).
part_releases() {
  [ -n "${BOSUN_E2E_RELEASE:-}" ] || {
    echo "  note  no release origin (BOSUN_E2E_RELEASE): the releases are not checked"
    return 0
  }
  releases_for_real
}
part_branch() {
  [ -n "${BOSUN_E2E_RELEASE:-}" ] || {
    echo "  note  no release origin (BOSUN_E2E_RELEASE): --branch is not checked"
    return 0
  }
  branch_for_real
}
part_rerun() { run_again; }
part_app_tools() {
  app_tools
  doctor_reads_marks
}
part_relay() { relay_for_real; }
part_wizard() { wizard_for_real; }
part_adopt() { adopt_for_real; }
part_wake_helper() { wake_helper_for_real; }
part_uninstall() { uninstall; }

part install "a new machine: the piped installer says what is missing, then installs unattended" covers 'get.sh,install.sh,bin/bosun,lib/preflight.sh,lib/look.sh,lib/term_look.py,lib/platforms/**,lib/harnesses/claude.sh,lib/init*.py,lib/phone_ids.py,lib/claude_state.py,lib/agent_state.py,lib/agent_files.py,lib/run_locked.py,lib/versions.py,lib/install_paths.py,lib/agent_changes.py,libexec/bosun-init,libexec/bosun-preflight,libexec/bosun-doctor,libexec/bosun-trust,tests/sandbox/claude-stand-in,tests/sandbox/gh-stand-in,lib/common.sh#set_defaults,lib/common.sh#set_*_defaults,lib/common.sh#read_config,lib/common.sh#env_file_stops,lib/common.sh#load_config,lib/common.sh#is_env_override,lib/common.sh#log,lib/common.sh#log_to_file,lib/common.sh#die,lib/common.sh#refuse,lib/common.sh#usage*,lib/common.sh#die_usage,lib/common.sh#lock_here,lib/common.sh#one_at_a_time'
part console-job "the console's launchd job: started by bosun start's marker, stays stopped without it" needs install covers 'templates/launchd-console.plist,libexec/bosun-console,lib/console_server.py,lib/console_token.py,lib/console_data.py,libexec/bosun-start,libexec/bosun-stop,lib/common.sh#console_*,lib/common.sh#render_console_plist'
part launchd "launchd and pmset: the jobs loaded, the wake set, the morning job run by launchd" needs install covers 'templates/launchd.plist,templates/launchd-watchdog.plist,templates/launchd-learn.plist,libexec/bosun-morning,libexec/bosun-setup,lib/setup-helpers.sh,lib/setup_steps.py,lib/log_files.py,lib/login.py,libexec/bosun-launch,lib/launch/claude.sh,lib/agents.sh,lib/agent_profiles.tsv,lib/common.sh#launchd_*,lib/common.sh#*_label,lib/common.sh#watchdog_plist,lib/common.sh#learn_plist,lib/common.sh#settings_lines,lib/common.sh#render_*,lib/common.sh#fill_template,lib/fill_template.py,lib/common.sh#job_*,lib/common.sh#reload_job,lib/common.sh#bootstrap_job,lib/common.sh#stamp_job_loaded,lib/common.sh#shift_time,lib/common.sh#seconds_until*,lib/common.sh#awake_seconds_left,lib/common.sh#morning_log_file,lib/common.sh#run_with_timeout,lib/common.sh#wake_args_for,lib/common.sh#wake_owner,lib/common.sh#repeating_events,lib/common.sh#set_wake,lib/common.sh#tmux_cmd,lib/common.sh#session_exists,lib/common.sh#build_launch_command,lib/common.sh#launch_running,lib/common.sh#login_shell,lib/common.sh#window_specs,lib/common.sh#session_specs,lib/common.sh#read_sessions,lib/common.sh#sessions_ruby,lib/common.sh#inside_bosun_tmux,lib/common.sh#window_dir_missing,lib/common.sh#find_window,lib/common.sh#attach_hint,lib/common.sh#note_error,lib/common.sh#note_reason,lib/common.sh#launch_refused,lib/common.sh#launch_error_file,lib/common.sh#restart_blocked_file,lib/common.sh#claude_login,libexec/bosun-worktrees,lib/worktree_prune.py,lib/worktree_prune_live.py,lib/findings.py,lib/disk_space.py,lib/common.sh#window_repos,lib/common.sh#bosun_folders'
part now-job "the job that runs --now: bosun morning --now --background, whose tmux server is launchd's, not the caller's" needs install covers 'templates/launchd-now.plist,libexec/bosun-morning,lib/common.sh#now_label'
part tmux-job "the tmux server's job: bosun start's server is launchd's, not the terminal's; --new windows back after a loss, not after a stop" needs install covers 'templates/launchd-tmux.plist,libexec/bosun-start,libexec/bosun-stop,libexec/bosun-hook,lib/launch_record.py,lib/common.sh#tmux_*,lib/common.sh#start_tmux_server,lib/common.sh#set_window_hooks,lib/common.sh#windows_to_reopen,lib/common.sh#close_recorded_windows'
part agent-exit "an agent that exits: its time and status recorded, said in its window and the lists, started again by the line it names" needs install covers 'lib/agent_exit.py,lib/launch_record.py,libexec/bosun-hook,libexec/bosun-launch,libexec/bosun-refresh,libexec/bosun-send,libexec/bosun-sessions,lib/common.sh#agent_exit,lib/common.sh#last_status_of,lib/common.sh#build_launch_command,lib/common.sh#relaunch_in_window,lib/common.sh#descendants'
part login-job "the login job: loaded, and it runs morning --at-login" needs install covers 'templates/launchd-login.plist,lib/login_start.py,lib/common.sh#login_label,lib/common.sh#login_reload_marker'
part quit "bosun quit for real, then what the watchdog and the morning job do, and morning --now ending it" needs console-job covers 'libexec/bosun-quit,lib/quit.py,lib/quit_live.py,lib/quit_state.py,lib/stop_marker.py,lib/wait_knobs.py,libexec/bosun-watchdog,lib/watchdog.py,lib/awake.py,libexec/bosun-status,lib/menu_status.py,lib/menu_status_live.py,lib/console_live.py,lib/console_sessions.py,lib/keep_awake.py,lib/orphans.py,libexec/bosun-sessions,lib/common.sh#*keep_awake*,lib/common.sh#quit_*,lib/common.sh#stop_marker,lib/common.sh#start_marker,lib/common.sh#orphans,lib/common.sh#set_wrapper_args,lib/common.sh#reap_*,lib/common.sh#log_reaped'
part releases "the releases: bosun update --check, --skip, and an update to the next release, its migration and jobs" needs console-job covers 'libexec/bosun-update,lib/update.py,lib/update_backups.py,lib/update_check.py,lib/update_facts.py,lib/update_gate.py,lib/update_lookup.py,lib/update_plan.py,lib/update_state.py,lib/update_summary.py,lib/versions.py,lib/migrations.py,lib/install_paths.py,lib/checkout_work.py,lib/file_tables.py,tests/sandbox/update_patch.sh,lib/common.sh#reload_changed_jobs,lib/common.sh#unload_jobs,lib/common.sh#update_hold_active,lib/common.sh#update_windows_pending,lib/common.sh#url_without_credentials'
part branch "--branch: a branch of the origin followed, main again, then the releases" needs releases covers 'lib/update_lookup.py,lib/update_check.py,lib/update_back.py,libexec/bosun-settings,lib/settings.py'
part rerun "get.sh again: the same answers change nothing" needs install covers 'get.sh,lib/init.py,lib/init_plan.py'
part app-tools "the tools bosun app runs, for real: codesign, spctl, ditto, iconutil, and app/build.sh on a fresh Mac; xattr as doctor reads a download mark, codesign as launch checks one" needs install covers 'lib/codex_state.py,lib/download_marks.py,app/build.sh,app/Resources/**,app/Sources/**,app/Package.swift,app/Package.resolved,app/publisher.json,app/VERSION,lib/app_install.py,lib/app_release.py,libexec/bosun-app'
part relay "bosun phone relay: a stand-in relay as a launchd job, on, off, on again; the phone's report and answer" needs install covers 'lib/phone_relay.py,templates/launchd-relay.plist,libexec/bosun-phone,lib/phone_live.py,lib/phone_answer.py,lib/phone_report.py,lib/phone_proposals.py,lib/phone_notes.py,lib/phone_decisions.py,lib/phone_settled.py,lib/phone_compose.py,lib/phone_photos.py,lib/phone_waiting.py,lib/phone_diagnostics.py,lib/common.sh#relay_*,lib/common.sh#render_relay_plist'
part wizard "bosun init's questions, one at a time, in a real terminal from the piped installer: each known, then what they set up" needs install covers 'get.sh,libexec/bosun-init,lib/init*.py,lib/term_look.py,lib/look.sh,lib/preflight.sh,install.sh,tests/sandbox/drive.py,tools/vnc_pictures.py'
part adopt "bosun adopt for real: a Codex conversation of mine checked, the mask widened, the window added and resumed, then undone" needs install covers 'libexec/bosun-adopt,lib/adopt.py,lib/adoption.py,lib/sessions_file.py,libexec/bosun-window,lib/window_set.py,lib/common.sh#hold_the_windows,libexec/bosun-settings,lib/settings.py,lib/codex_state.py,tests/sandbox/codex-stand-in'
part wake-helper "bosun settings allow-wake for real: root's wake helper and its sudoers rule, the wake moved through it, --off" needs launchd covers 'templates/bosun-wake,lib/wake_helper.py,libexec/bosun-settings,libexec/bosun-doctor,lib/common.sh#wake_helper_allowed,lib/common.sh#set_wake'
part uninstall "uninstall through a real terminal: Enter is no, records kept, installed again, a delegate --attach, then --purge" needs install,wake-helper last covers 'libexec/bosun-uninstall,uninstall.sh,lib/uninstall.py,lib/uninstall_detect.py,lib/uninstall_plan.py,lib/uninstall_macos.py,lib/agent_changes.py,lib/file_tables.py,lib/delegate_attach.py,libexec/bosun-delegate,tests/sandbox/drive.py,tests/fixtures/knowledge/acme-import.jsonl,lib/common.sh#cancel_wake'
parts_end
