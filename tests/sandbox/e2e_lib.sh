# shellcheck shell=bash
# What the scenarios on a real Mac share (tests/install_e2e.sh, tests/work_e2e.sh, tests/app_e2e.sh): the checks,
# their parts (tests/sandbox/e2e_parts.sh), a new machine, the piped installer, launchd for real, and an uninstall
# that keeps your records. Sourced first thing: it changes the machine it runs on, so it refuses to go on
# anywhere but a GitHub macOS runner or the throwaway Mac of tests/sandbox.sh mac.
# Checks pass shell snippets to `bash -c '...' _ args`; their $ must not expand here.
# shellcheck disable=SC2016
{ [ "${GITHUB_ACTIONS:-}" = "true" ] || [ -e /etc/bosun-sandbox ]; } && [ "$(uname -s)" = "Darwin" ] || {
  echo "$0 only runs on a GitHub macOS runner or in tests/sandbox.sh mac: it would change this machine" >&2
  exit 1
}
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
# No BOSUN_UPDATE_CHANNEL here: what an install follows is what bosun.env says, as for a user (the releases by
# default, `main` for an install that asked for a branch or that an update kept on it), docs/design/menu-bar.md.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UID_NOW="$(id -u)"
DOMAIN="gui/$UID_NOW"
LABEL="com.bosun.morning"
DIR="$HOME/.local/share/bosun" # the install path: a link to the version in use
VERSIONS="$DIR-versions"       # each version's folder, beside bosun.git
CONFIG="$HOME/.config/bosun"
OUT="$(mktemp -d)"
# The installer a first install pipes: this checkout's.
GET_SH="$ROOT/get.sh"
# The ledger's format in this checkout (what a first install starts in), and the next version's: update_patch.sh
# makes the format after whatever its copy has, so no check names a number. (tests/sandbox/mac.sh sends lib/ledger.py
# with the suites for it.)
LF="$(sed -n 's/^LEDGER_FORMAT = \([0-9][0-9]*\)$/\1/p' "$ROOT/lib/ledger.py")"
[ -n "$LF" ] || {
  echo "e2e_lib.sh: no LEDGER_FORMAT in $ROOT/lib/ledger.py" >&2
  exit 1
}
LN=$((LF + 1))
passed=0
failed=0
# part, part_chosen, parts_end: the suite's main body is its parts (each suite's `part` lines, tools/vm_select.py).
source "$(dirname "${BASH_SOURCE[0]}")/e2e_parts.sh" || exit 1

check() { # <description> <command...>: on failure, show the end of its output
  local description="$1" output
  shift
  if output="$("$@" 2>&1)"; then
    passed=$((passed + 1))
    echo "  pass  $description"
  else
    failed=$((failed + 1))
    echo "  FAIL  $description"
    [ -n "$output" ] && tail -20 <<<"$output" | sed 's/^/          /'
  fi
}
wait_for() { # <seconds> <command...>
  local deadline=$((SECONDS + $1))
  shift
  until "$@" >/dev/null 2>&1; do
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 2
  done
}
windows() { tmux -L bosun list-windows -t "=bosun" -F '#{window_name}' 2>/dev/null | sort | tr '\n' ' '; }
has_window() { windows | grep -q "$1 "; }
# <window>: the nice value of the agent in the window's pane (the pane's shell's child: bosun launch, exec'd into it)
agent_nice() {
  local pane child
  pane="$(tmux -L bosun list-panes -t "=bosun:=$1" -F '#{pane_pid}' 2>/dev/null | head -1)"
  child="$(pgrep -P "$pane" 2>/dev/null | head -1)"
  [ -n "$child" ] && ps -o nice= -p "$child" | tr -d ' '
}
agent_nice_is() { [ "$(agent_nice "$1")" = "$2" ]; } # <window> <nice>
morning_ran() { grep -q "morning run complete\|morning run finished" "$HOME"/.local/state/bosun/logs/morning-*.log; }

a_repo_by_hand() { # <name> <origin url>: on a new Mac there is no git until the installer has run
  local repo="$HOME/Development/$1/.git"
  mkdir -p "$repo/objects" "$repo/refs"
  echo "ref: refs/heads/main" >"$repo/HEAD"
  printf '[core]\n\trepositoryformatversion = 0\n[remote "origin"]\n\turl = %s\n' "$2" >"$repo/config"
}

a_new_machine() {
  echo "a new machine"
  mkdir -p "$HOME/.local/bin"
  cp "$ROOT/tests/sandbox/claude-stand-in" "$HOME/.local/bin/claude"
  # A person went through its first-run screens, and accepted the folder trust for the repos' folder.
  jq -n --arg dir "$HOME/Development" '{hasCompletedOnboarding: true, hasCompletedClaudeInChromeOnboarding: true, projects: {($dir): {hasTrustDialogAccepted: true}}}' >"$HOME/.claude.json"
  # With GH_TOKEN the real gh counts as logged in; without one, it needs its stand-in too.
  [ -n "${GH_TOKEN:-}" ] || cp "$ROOT/tests/sandbox/gh-stand-in" "$HOME/.local/bin/gh"
  a_repo_by_hand acme-api https://github.com/acme/api.git
  if [ -z "${BOSUN_REPO:-}" ]; then # on a runner: this checkout, under a name it can clone
    git -C "$ROOT" checkout -q -B install-test
    export BOSUN_REPO="$ROOT" BOSUN_BRANCH="install-test"
  fi
  check "nothing of bosun is here" bash -c '[ ! -e "$1" ] && [ ! -e "$2" ] && [ ! -e "$3" ]' _ "$DIR" "$VERSIONS" "$CONFIG"
  command -v tmux >/dev/null && echo "  note  tmux is already on this runner"
}

# What someone on a new Mac is told, followed to the letter. get.sh installs nothing itself.
follow_what_it_says() {
  echo "what bosun needs: it says what to do, and stops"
  check "a dry run changes nothing" bash -c 'sh "$1" --dry-run; [ ! -e "$2" ]' _ "$GET_SH" "$DIR"
  if ! command -v brew >/dev/null; then
    # shellcheck disable=SC2002 # the pipe is the point: this is how people run it
    cat "$GET_SH" | sh >"$OUT/first.txt" 2>&1
    check "on a new Mac it stops and points at Homebrew" grep -q "https://brew.sh" "$OUT/first.txt"
    NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" </dev/null >/dev/null
  fi
  # shellcheck disable=SC2002
  cat "$GET_SH" | sh >"$OUT/second.txt" 2>&1
  cat "$OUT/second.txt"
  local line
  line="$(grep -oE "brew install [a-z0-9 ]+" "$OUT/second.txt" | head -1)"
  check "it says what to install" test -n "$line"
  # shellcheck disable=SC2086 # the words of the line it printed
  check "that line works" $line
}

install() {
  echo "the piped installer, unattended"
  # shellcheck disable=SC2002
  cat "$GET_SH" | sh -s -- --unattended >"$OUT/install.txt" 2>&1
  local installed=$?
  cat "$OUT/install.txt"
  check "it finishes with bosun doctor passing" test "$installed" = 0
  check "Homebrew's tmux is here" command -v tmux
  check "python3 is new enough" python3 -c 'import sys; sys.exit(sys.version_info < (3, 13))'
  check "repo sessions are in auto mode" grep -q -- "--permission-mode auto" "$CONFIG/bosun.env"
  check "bosun is linked" test -L "$HOME/.local/bin/bosun"
  disk_checks_off
}

# The VM's disk has about 16 GB free, under the watchdog's 20 GB warning, so its disk checks would be a standing
# finding: the menu yellow, an alert. Off here (init keeps a line it does not set, and an uninstall that keeps the
# settings keeps them); launchd_for_real turns the warning on for one look.
disk_checks_off() {
  printf '\n# The VM suites: its disk is small (e2e_lib.sh)\nBOSUN_DISK_WARN_GB="0"\nBOSUN_DISK_CRITICAL_GB="0"\n' \
    >>"$CONFIG/bosun.env"
  echo "  note  the VM's free space: $(df -g "$HOME" | awk 'NR == 2 { print $4 }') GB; its disk checks are off"
}

# The windows a script wants, as it names them: `get.sh --unattended` sets up none on a first install,
# since nobody chose them (--force: sessions.yml may be rewritten, with a backup). <WINDOWS_ANSWERS_EXTRA>, a JSON
# object, adds more answers: install_e2e.sh and work_e2e.sh set {"menu_app": false}, since with the publisher's
# Team ID the answers that do not say take the recommendation, a download of a release that may not exist yet
# (tests/app_e2e.sh tests the app).
windows_by_answers() { # <repo folder name in ~/Development>...
  local answers="$OUT/windows.json" name extra="${WINDOWS_ANSWERS_EXTRA:-}"
  [ -n "$extra" ] || extra='{}'
  jq -n --argjson extra "$extra" '{repos: [$ARGS.positional[] | {dir: ("~/Development/" + .)}]} + $extra' --args "$@" >"$answers"
  check "the windows named with bosun init --answers: $*" bash -c '"$1" init --force --answers "$2" >"$3" 2>&1 || { tail -15 "$3"; exit 1; }' \
    _ "$HOME/.local/bin/bosun" "$answers" "$OUT/windows.txt"
  for name in "$@"; do
    check "... $name in sessions.yml" grep -q "name: $name" "$CONFIG/sessions.yml"
  done
}

# <folder> is a version: a folder of bosun-versions, a worktree of its bosun.git at the commit it is
# named for.
a_version() {
  [ "$(dirname "$1")" = "$(cd "$VERSIONS" && pwd -P)" ] && [ -f "$1/.git" ] &&
    [[ "$(git -C "$1" rev-parse HEAD)" == "$(basename "$1")"* ]]
}
# What a first install of this checkout's get.sh makes: the versions side by side, the install path a
# link to the one in use, and ~/.local/bin/bosun through it.
side_by_side() {
  local version
  version="$(cd "$DIR" 2>/dev/null && pwd -P)" || return 1
  [ -L "$DIR" ] && [ -d "$VERSIONS/bosun.git" ] && a_version "$version" &&
    [ "$(readlink "$HOME/.local/bin/bosun")" = "$DIR/bin/bosun" ] || {
    ls -la "$DIR" "$VERSIONS" "$HOME/.local/bin/bosun" 2>&1
    return 1
  }
}

morning_runs() { cat "$HOME"/.local/state/bosun/logs/morning-*.log 2>/dev/null | grep -c "morning run complete"; }

# This shell's pid and each of its parents': whatever started the check, which macOS must not name as the
# responsible process of what bosun starts.
caller_pids() {
  local pid=$$
  while [ "${pid:-0}" -gt 1 ]; do
    echo "$pid"
    pid="$(ps -o ppid= -p "$pid" | tr -d ' ')"
  done
}

# <pid>'s responsible process, from `launchctl procinfo` (sudo as a second try: it may refuse another
# process). It fails, saying what it got, when that has no "responsible pid = <number>" line, so that a
# macOS that prints it otherwise is a failure here and not a pass.
responsible_pid() {
  local info pid
  info="$(launchctl procinfo "$1" 2>&1)" || info="$(sudo -n launchctl procinfo "$1" 2>&1)" || {
    echo "launchctl procinfo $1 failed: $info"
    return 1
  }
  pid="$(sed -n 's/^[[:space:]]*responsible pid = \([0-9][0-9]*\).*/\1/p' <<<"$info" | head -1)"
  [ -n "$pid" ] || {
    echo "no 'responsible pid = <number>' line in launchctl procinfo $1: its format is not the one this check reads; it said:"
    echo "$info"
    return 1
  }
  echo "$pid"
}

# The tmux server's responsible process is not one of the caller's (it is launchd's job's), which is what
# `bosun morning --now --background` is for: a process the app starts keeps the app as its responsible
# process, and with it macOS's privacy prompts.
server_not_the_callers_child() {
  local server responsible
  server="$(tmux -L bosun display-message -p '#{pid}')" || return 1
  responsible="$(responsible_pid "$server")" || {
    echo "$responsible"
    return 1
  }
  if caller_pids | grep -qx "$responsible"; then
    echo "tmux server $server has responsible pid $responsible, which is this check or one of its parents: $(caller_pids | tr '\n' ' ')"
    return 1
  fi
  echo "tmux server $server, responsible pid $responsible (not one of: $(caller_pids | tr '\n' ' '))"
}

morning_runs_above() { [ "$(morning_runs)" -gt "$1" ]; } # <count>

# A process this shell starts has this shell, or one of its parents, as its responsible process: the control
# that makes the check on the tmux server mean something, as it shows that `launchctl procinfo` tells the
# two cases apart on this Mac.
a_child_has_the_callers_responsible_pid() {
  local child responsible
  sleep 120 &
  child=$!
  responsible="$(responsible_pid "$child")" || {
    echo "$responsible"
    kill "$child" 2>/dev/null
    return 1
  }
  kill "$child" 2>/dev/null
  if caller_pids | grep -qx "$responsible"; then
    echo "a sleep started here has responsible pid $responsible, one of: $(caller_pids | tr '\n' ' ')"
    return 0
  fi
  echo "a sleep started here has responsible pid $responsible, which is not this shell or one of its parents ($(caller_pids | tr '\n' ' ')): procinfo does not tell the two cases apart here, and the check on the tmux server proves nothing"
  return 1
}

now_runs() { cat "$HOME"/.local/state/bosun/logs/morning-*.log 2>/dev/null | grep -c "=== morning run (trigger=now, "; }
now_runs_settle_at() { # <count>: and stay there a while, as a second run would have started by then
  sleep 5
  [ "$(now_runs)" = "$1" ]
}

# The login job: loaded by the install (BOSUN_START_AT_LOGIN is on by default), valid, and what it runs is
# `morning --at-login`.
login_job_for_real() {
  local job="$LABEL.login" plist="$HOME/Library/LaunchAgents/$LABEL.login.plist"
  echo "the login job"
  check "$job is loaded" launchctl print "$DOMAIN/$job"
  check "$job's plist is valid and runs morning --at-login" bash -c 'plutil -lint -s "$1" && grep -q "morning --at-login" "$1"' _ "$plist"
}

# `bosun morning --now --background`, from a stopped bosun: launchd's job runs the morning run now (install_e2e.sh,
# work_e2e.sh).
now_job_for_real() {
  local bosun="$HOME/.local/bin/bosun" done_before now_before job="$LABEL.now"
  echo "the job that runs --now, and bosun morning --now --background"
  check "$job is loaded" launchctl print "$DOMAIN/$job"
  check "$job's plist is valid" plutil -lint -s "$HOME/Library/LaunchAgents/$job.plist"
  "$bosun" stop >/dev/null 2>&1
  check "bosun is stopped before the kickstart: no session, so a server the scheduled run left cannot satisfy the check below" bash -c '! tmux -L bosun list-sessions'
  check "control: a process started here has this shell or a parent of it as its responsible pid (launchctl procinfo)" a_child_has_the_callers_responsible_pid
  a_child_has_the_callers_responsible_pid | sed 's/^/  note  /'
  done_before="$(morning_runs)"
  now_before="$(now_runs)"
  check "bosun morning --now --background returns, exit 0" "$bosun" morning --now --background
  check "... and a second one straight after, while the run is going, is no error" "$bosun" morning --now --background
  check "... launchd runs the job: its morning run ends well" wait_for 180 morning_runs_above "$done_before"
  check "... once, whatever the second one asked: launchd does not start a run that is going (no -k)" now_runs_settle_at "$((now_before + 1))"
  check "... which brings up the orchestrator's window" wait_for 60 has_window orchestrator
  check "... and the tmux server it started is not a child of the caller" server_not_the_callers_child
  server_not_the_callers_child | sed 's/^/  note  /'
  "$bosun" stop >/dev/null 2>&1
}

# The tmux server's pid, asked without starting one.
tmux_server_pid() { tmux -L bosun -N list-sessions -F '#{pid}' 2>/dev/null | head -1; }
# <pid>'s jetsam coalition, from `launchctl print pid/<pid>` (no root needed): <field> is ID or name.
jetsam_coalition() { # <pid> <field>
  launchctl print "pid/$1" 2>/dev/null | awk -v field="$2" '/jetsam coalition = \{/ { j = 1 } j && $1 == field { sub(/^[^=]*= /, ""); print; exit }'
}
# A process started here shares this shell's coalition: the control that makes the check on the tmux server mean
# something, as it shows `launchctl print` tells the two cases apart on this Mac.
a_child_shares_the_callers_coalition() {
  local child mine its
  sleep 120 &
  child=$!
  mine="$(jetsam_coalition $$ ID)" its="$(jetsam_coalition "$child" ID)"
  kill "$child" 2>/dev/null
  [ -n "$mine" ] && [ "$mine" = "$its" ] || {
    echo "a sleep started here is in coalition '${its:-none}', this shell in '${mine:-none}': launchctl print does not tell them apart here"
    return 1
  }
  echo "a sleep started here shares this shell's coalition $mine ($(jetsam_coalition $$ name))"
}
# The tmux server is in a coalition of its own, not this shell's: what a force-quit of the terminal app ends.
server_not_in_the_callers_coalition() {
  local server mine its
  server="$(tmux_server_pid)"
  [ -n "$server" ] || {
    echo "no tmux server"
    return 1
  }
  mine="$(jetsam_coalition $$ ID)" its="$(jetsam_coalition "$server" ID)"
  [ -n "$its" ] && [ "$its" != "$mine" ] || {
    echo "tmux server $server is in coalition '${its:-none}', this shell's is '${mine:-none}'"
    return 1
  }
  echo "tmux server $server in coalition $its ($(jetsam_coalition "$server" name)); this shell in $mine"
}
server_gone() { [ -z "$(tmux_server_pid)" ]; }
# The tmux server lost as a force-quit ends it: SIGTERM to its pid, every window with it, no `bosun stop`.
lose_the_server() {
  local server
  server="$(tmux_server_pid)"
  [ -n "$server" ] && kill -TERM "$server" && wait_for 30 server_gone
}

# The tmux server started by launchd's job for it (<label>.tmux), never by the shell that ran `bosun start`; the
# windows `send --new` opened back after the server was lost, and not after one was closed by hand, nor after a
# stop (install_e2e.sh).
tmux_job_for_real() {
  local bosun="$HOME/.local/bin/bosun" job="$LABEL.tmux" repo="$HOME/Development/acme-api" server
  echo "the tmux server's job, and the windows opened with --new after the server was lost"
  check "$job is loaded" launchctl print "$DOMAIN/$job"
  check "$job's plist is valid and runs start --server" bash -c 'plutil -lint -s "$1" && grep -q "start --server" "$1"' _ "$HOME/Library/LaunchAgents/$job.plist"
  "$bosun" stop >/dev/null 2>&1
  check "no tmux server once bosun is stopped" wait_for 30 server_gone
  check "control: a process started here shares this shell's coalition" a_child_shares_the_callers_coalition
  a_child_shares_the_callers_coalition | sed 's/^/  note  /'
  check "bosun start from this shell starts the windows" bash -c '"$1" start >/dev/null 2>&1' _ "$bosun"
  check "... the orchestrator's among them" wait_for 60 has_window orchestrator
  check "... on a tmux server that is not in this shell's coalition, so ending this shell's app leaves it" server_not_in_the_callers_coalition
  server_not_in_the_callers_coalition | sed 's/^/  note  /'
  check "... nor has this shell as its responsible process" server_not_the_callers_child
  check "a window opened with send --new" "$bosun" send --new scratch "$repo" "Reply with one word."
  check "... is open" wait_for 30 has_window scratch
  lose_the_server
  check "the server lost (SIGTERM, as a force-quit), bosun start brings the windows back" bash -c '"$1" start >/dev/null 2>&1' _ "$bosun"
  check "... the one opened with --new too" wait_for 60 has_window scratch
  check "... in its folder" bash -c '[ "$(tmux -L bosun display-message -p -t "=bosun:=scratch" "#{pane_start_path}")" = "$1" ]' _ "$repo"
  tmux -L bosun kill-window -t "=bosun:=scratch"
  check "a window closed by hand is marked closed (tmux's hook)" wait_for 30 bash -c 'jq -e ".open == false" "$1"' _ "$HOME/.local/state/bosun/launches/bosun/scratch.json"
  lose_the_server
  "$bosun" start >/dev/null 2>&1
  check "... and stays closed after a loss" bash -c '! tmux -L bosun list-windows -t "=bosun" -F "#{window_name}" | grep -qx scratch'
  "$bosun" send --new scratch "$repo" "Reply with one word." >/dev/null 2>&1
  "$bosun" stop >/dev/null 2>&1
  "$bosun" start >/dev/null 2>&1
  check "a window open at a bosun stop does not come back at the next start" bash -c '! tmux -L bosun list-windows -t "=bosun" -F "#{window_name}" | grep -qx scratch'
  server="$(tmux_server_pid)"
  launchctl bootout "$DOMAIN/$job"
  check "the job unloads (an update's reload, an older version gone back to)" wait_for 30 bash -c '! launchctl print "$1"' _ "$DOMAIN/$job"
  check "... and the server and its windows go on" bash -c 'kill -0 "$1" && tmux -L bosun has-session -t "=bosun"' _ "$server"
  launchctl bootstrap "$DOMAIN" "$HOME/Library/LaunchAgents/$job.plist"
  check "... loaded again, the server still the same" bash -c 'launchctl print "$2" >/dev/null && kill -0 "$1" && [ "$(tmux -L bosun -N list-sessions -F "#{pid}" | head -1)" = "$1" ]' _ "$server" "$DOMAIN/$job"
  "$bosun" stop >/dev/null 2>&1
}

# A whole app's processes ended at once (a logout): a window's agent goes a moment before the server, so its window
# closes while the session is still there; and start --restart, whose new server is the job's again.
# The window-closed hooks of bosun's server all ended (read only: never a pattern to kill by).
window_hooks_done() { ! pgrep -f "hook window-closed --socket [^ ]*/bosun --session" >/dev/null; }

tmux_job_loss_and_restart() {
  local bosun="$HOME/.local/bin/bosun" repo="$HOME/Development/acme-api" record="$HOME/.local/state/bosun/launches/bosun/scratch.json" old
  "$bosun" start >/dev/null 2>&1
  "$bosun" send --new scratch "$repo" "Reply with one word." >/dev/null 2>&1
  check "a window opened with send --new, again" wait_for 30 has_window scratch
  old="$(tmux_server_pid)"
  kill -KILL "$(tmux -L bosun display-message -p -t "=bosun:=scratch" "#{pane_pid}")"
  check "the window's agent killed, its window closes (its hook running)" wait_for 30 bash -c '! tmux -L bosun list-windows -t "=bosun" -F "#{window_name}" | grep -qx scratch'
  check "... then its server killed" kill -TERM "$old"
  check "... the server goes" wait_for 30 server_gone
  wait_for 30 window_hooks_done
  check "... and once its hook is done, the window is open on record (the hook looked again and found no server)" jq -e ".open == true" "$record"
  "$bosun" start >/dev/null 2>&1
  check "... so bosun start opens it again" wait_for 60 has_window scratch
  old="$(tmux_server_pid)"
  check "bosun start --restart from this shell" bash -c '"$1" start --restart >/dev/null 2>&1' _ "$bosun"
  check "... brings the --new window back" wait_for 60 has_window scratch
  check "... on a new server" bash -c '[ -n "$(tmux -L bosun -N list-sessions -F "#{pid}" | head -1)" ] && [ "$(tmux -L bosun -N list-sessions -F "#{pid}" | head -1)" != "$1" ]' _ "$old"
  check "... the job's, not in this shell's coalition" server_not_in_the_callers_coalition
  wait_for 30 window_hooks_done
  check "... and the window stays open on record" jq -e ".open == true" "$record"
  "$bosun" stop >/dev/null 2>&1
}

# A window's agent ends in a real pane, under the Mac's own login shell: `bosun launch`'s mark and `bosun hook
# agent-exit` record when and with which status, the pane says how to start it again, the lists show it, nothing
# starts it by itself, and the line the pane names does (install_e2e.sh; docs/design/harnesses.md, "An agent that
# exits").
exit_record() { echo "$HOME/.local/state/bosun/launches/bosun/$1.exit"; } # <window>
window_agent() { "$HOME/.local/bin/bosun" sessions --json | jq -er --arg w "$1" '.[] | select(.name == $w) | .agent.pid // empty'; }
window_says() { tmux -L bosun capture-pane -p -J -S - -t "=bosun:=$1" | grep -qF -- "$2"; } # <window> <text>
agent_exit_for_real() {
  local bosun="$HOME/.local/bin/bosun" repo="$HOME/Development/acme-api" was
  echo "an agent that exits: recorded, said in its window and in the lists, started again only by the line it names"
  "$bosun" start >/dev/null 2>&1
  "$bosun" send --new leaving "$repo" "Reply with one word." >/dev/null 2>&1
  check "a window's agent runs" wait_for 60 window_agent leaving
  was="$(window_agent leaving)"
  check "... its mark names it, the agent itself (launch execs it)" jq -e --argjson pid "${was:-0}" '.pid == $pid and (has("at") | not)' "$(exit_record leaving)"
  kill -TERM "$was"
  check "ended by a signal, its exit is recorded with the time and the status" wait_for 60 jq -e 'has("at") and .status == 143' "$(exit_record leaving)"
  sed 's/^/  note  /' "$(exit_record leaving)"
  check "... the window says so, and how to start it again" wait_for 30 window_says leaving "(status 143, SIGTERM). To start it again under bosun: bosun refresh leaving"
  check "... and is a shell again" wait_for 30 bash -c 'case "$(tmux -L bosun display-message -p -t "=bosun:=leaving" "#{pane_current_command}")" in *zsh | *bash) ;; *) exit 1 ;; esac'
  check "... bosun sessions shows it" bash -c '"$1" sessions | grep "^leaving " | grep -q "agent exited .*status 143, SIGTERM"' _ "$bosun"
  check "... bosun send refuses it, saying so" bash -c '! "$1" send --no-item leaving hello >"$2" 2>&1 && grep -q "status 143, SIGTERM" "$2"' _ "$bosun" "$OUT/send-exited.txt"
  check "... and nothing started it again" bash -c '! "$1" sessions --json | jq -e ".[] | select(.name == \"leaving\") | .agent.pid" >/dev/null' _ "$bosun"
  tmux -L bosun send-keys -t "=bosun:=leaving" "$bosun refresh leaving" Enter
  check "the line it names, typed in that window, starts its agent again" wait_for 90 window_agent leaving
  check "... with no exit on record any more" jq -e 'has("at") | not' "$(exit_record leaving)"
  "$bosun" stop >/dev/null 2>&1
}

launchd_for_real() {
  echo "launchd and pmset, for real"
  for job in "$LABEL" "$LABEL.watchdog" "$LABEL.learn"; do
    check "$job is loaded" launchctl print "$DOMAIN/$job"
    check "$job's plist is valid" plutil -lint -s "$HOME/Library/LaunchAgents/$job.plist"
  done
  check "the repeating wake is set" bash -c 'pmset -g sched | grep -i -A3 "repeating" | grep -iq wake'
  launchctl kickstart -k "$DOMAIN/$LABEL"
  check "launchd really runs the morning job" wait_for 180 morning_ran
  check "... which brings up the repo's window" wait_for 60 has_window acme-api
  check "... and the orchestrator's" wait_for 60 has_window orchestrator
  check "... and ended well" grep -q "morning run complete" "$HOME"/.local/state/bosun/logs/morning-*.log
  check "... and, in the background, looked for worktrees that are done (bosun worktrees offer)" wait_for 180 bash -c \
    'grep -q . "$HOME"/.local/state/bosun/logs/worktrees-*.log'
  sed 's/^/  note  /' "$HOME"/.local/state/bosun/logs/worktrees-*.log
  check "the watchdog's disk checks are off here, as disk_checks_off set them" bash -c \
    '"$1" watchdog --status --only disk-low 2>&1 | grep -q "off (BOSUN_DISK_WARN_GB is 0)"' _ "$HOME/.local/bin/bosun"
  # An awake window of every day and hour (an end at the start runs into the next day): outside the window the
  # watchdog holds the alert, so the check would fail in the evenings and at the weekend.
  check "... and with a warning above this Mac's free space, it would alert, naming bosun's biggest folders" bash -c \
    'BOSUN_DISK_WARN_GB=100000 BOSUN_DAYS=MTWRFSU BOSUN_START_TIME=00:00 BOSUN_AWAKE_UNTIL=00:00 \
      "$1" watchdog --dry-run --only disk-low >"$2" 2>&1; grep -q "disk-low: alerts now: Only" "$2"' \
    _ "$HOME/.local/bin/bosun" "$OUT/disk-low.txt"
  sed 's/^/  note  /' "$OUT/disk-low.txt"
  check "the morning job runs as launchd's Interactive class, never throttled as a daemon (its tmux server keeps the class)" bash -c 'launchctl print "$1" | grep -q "spawn type = interactive"' _ "$DOMAIN/$LABEL"
  check "the repo window's agent runs at the lower priority, BOSUN_WINDOW_NICE (10)" wait_for 30 agent_nice_is acme-api 10
  check "... and the orchestrator's at normal priority" wait_for 30 agent_nice_is orchestrator 0
  for window in acme-api orchestrator; do echo "  note  $window: agent's nice $(agent_nice "$window")"; done
  tail -15 "$HOME"/.local/state/bosun/logs/morning-*.log
  launchctl print "$DOMAIN/$LABEL" | grep -E '^\s+(state|last exit code|runs) ' || true
  "$HOME/.local/bin/bosun" stop >/dev/null 2>&1
}

jobs_are_gone() {
  for job in "$LABEL" "$LABEL.watchdog" "$LABEL.learn" "$LABEL.console" "$LABEL.login" "$LABEL.relay" "$LABEL.tmux"; do
    check "$job is unloaded" bash -c '! launchctl print "$1"' _ "$DOMAIN/$job"
    check "... launchd cannot run it" bash -c '! launchctl kickstart "$1"' _ "$DOMAIN/$job"
    check "... and its plist is gone" test ! -e "$HOME/Library/LaunchAgents/$job.plist"
  done
}
settings_sum() { cat "$CONFIG"/bosun.env "$CONFIG"/sessions.yml "$CONFIG"/setup.sh | cksum; }
# <settings_sum before>: your settings as they were, or with only the keys a newer `bosun init` adds to
# bosun.env (an install from an older release has none of them: an update never writes a new key, its
# default applies), the file as it was kept beside it as a .pre-init-* copy: lines only added, each a
# BOSUN_* key, a comment or blank. Else what changed.
settings_as() {
  local copy kept="" stray
  [ "$1" = "$(settings_sum)" ] && return 0
  for copy in "$CONFIG"/bosun.env.pre-init-*; do [ -e "$copy" ] && kept="$copy"; done
  if [ -n "$kept" ] && [ "$1" = "$(cat "$kept" "$CONFIG"/sessions.yml "$CONFIG"/setup.sh | cksum)" ]; then
    # The lines that differ and are not an added key, comment or blank, collected first: under pipefail,
    # a test of the pipeline's status would be diff's (1 whenever the files differ).
    stray="$(diff "$kept" "$CONFIG/bosun.env" | grep '^[<>]' | grep -vE '^>( (BOSUN_[A-Z0-9_]+=.*|#.*))?[[:space:]]*$')"
    if [ -z "$stray" ]; then
      diff "$kept" "$CONFIG/bosun.env" | sed -n 's/^> \(BOSUN_[A-Z_]*=.*\)/  note  added by the newer init: \1/p' >&2
      return 0
    fi
  fi
  [ -n "$kept" ] && diff "$kept" "$CONFIG/bosun.env"
  return 1
}
trusted() { jq -e --arg dir "$1" '.projects[$dir].hasTrustDialogAccepted == true' "$HOME/.claude.json"; }
# Anything of bosun's anywhere in this home folder, by name. Not the agents' own folders, nor this test's.
named_bosun() {
  find "$HOME" \( -path "$ROOT" -o -path "$HOME/.claude" -o -path "$HOME/Library/Caches" -o -path "$HOME/repo.bundle" \
    -o -path "$HOME/work" -o -path "$HOME/runners" -o -path "$HOME/hostedtoolcache" \) -prune -o -iname '*bosun*' -print 2>/dev/null
}

# Through a real terminal, with real launchd and pmset: yes, then Enter at each question, so your records
# stay. <settings> and <ledger> are what settings_sum and cksum said of them before.
uninstall_keeping_records() { # <settings> <ledger>
  local bosun="$HOME/.local/bin/bosun" state="$HOME/.local/state/bosun" out="$OUT/uninstall.txt"
  check "yes, then Enter to keep your records" python3 "$ROOT/tests/sandbox/drive.py" "$out" \
    "Are you sure" "y<enter>" \
    "Keep your ledger" "<enter>" \
    "Keep your ontology" "<enter>" \
    "bosun is uninstalled" "" \
    -- "$bosun" uninstall
  cat "$out"
  jobs_are_gone
  check "the wake is gone" bash -c '! pmset -g sched | grep -i -A3 "repeating" | grep -iq wake'
  check "the wake helper and its sudoers rule are gone, and sudo -l lists no rule for it" bash -c '
    [ ! -e "$1" ] && [ ! -e "$2" ] && ! sudo -l | grep -qF "$1"' _ /Library/PrivilegedHelperTools/bosun-wake /etc/sudoers.d/bosun-wake
  check "the windows have stopped" bash -c '! tmux -L bosun has-session -t "=bosun"'
  check "what get.sh installed is gone: the link, and bosun-versions with every version" \
    bash -c '[ ! -e "$1" ] && [ ! -L "$1" ] && [ ! -e "$2" ]' _ "$DIR" "$VERSIONS"
  check "the link is gone" test ! -e "$bosun"
  check "your settings are as you left them" test "$1" = "$(settings_sum)"
  check "your ledger is as you left it" test "$2" = "$(cksum <"$state/ledger.json")"
  check "your ontology is there" test -s "$CONFIG/knowledge/facts.jsonl"
  check "the trust it gave a repo is gone" bash -c '! jq -e --arg dir "$1" ".projects[\$dir].hasTrustDialogAccepted" "$HOME/.claude.json"' _ "$HOME/Development/acme-api"
  check "the trust you gave stays" trusted "$HOME/Development"
}

install_again() { # <settings>: the piped installer once more, on what uninstall kept
  # shellcheck disable=SC2002 # the pipe is the point: this is how people run it
  cat "$ROOT/get.sh" | sh -s -- --unattended >"$OUT/back.txt" 2>&1
  check "installing again passes" test "$?" = 0
  check "... versions side by side, the install path a link" side_by_side
  check "... with your settings" settings_as "$1"
}

# ---- what tests/install_e2e.sh and tests/app_e2e.sh share: bosun's state, its console and the releases ----

STATE="$HOME/.local/state/bosun"
# The job's own state: the first `state =` line of launchctl print (the nested ones are its endpoints').
job_state() { launchctl print "$DOMAIN/$1" | sed -n 's/^[[:space:]]*state = //p' | head -1; }
console_process() { pgrep -f 'lib/console_server\.py' >/dev/null; }
# The running console answers its API, with the cookie its address's token becomes (`bosun console --url`).
console_answers() {
  local url port
  url="$("$HOME/.local/bin/bosun" console --url 2>/dev/null)" || return 1
  port="$(sed -E 's#^http://127\.0\.0\.1:([0-9]+)/.*#\1#' <<<"$url")"
  curl -sf -H "Cookie: bosun_console_$port=${url##*t=}" "http://127.0.0.1:$port/api/version" >/dev/null
}
status_says() { "$HOME/.local/bin/bosun" status --json | jq -e "$1" >/dev/null; } # <jq filter>
no_tmux_server() { ! tmux -L bosun info; }

morning_lines() { cat "$STATE"/logs/morning-*.log 2>/dev/null | grep -c "$1"; } # <text>: how many lines of the morning logs have it
morning_lines_above() { [ "$(morning_lines "$1")" -gt "$2" ]; }                 # <text> <count>
watchdog_skipped() { grep -q "bosun is stopped (bosun quit at .*): skipping this run" "$STATE/logs/watchdog.launchd.out"; }

# The install is on the releases (the default): tests/sandbox/mac.sh made the origin, ~/origin.git, a bare repository
# with a first release in it (named by BOSUN_E2E_RELEASE), which get.sh took. `bosun update --check --json` sees a
# next one through git ls-remote, and `bosun update --yes` moves to it. A repository and not a bundle, since `git
# ls-remote` of a bundle lists an annotated tag's own object and no peeled line, as GitHub does.
# <tag> [<script>]: the origin's main patched by update_patch.sh, tagged as a release, in the origin. With a <script>
# (given the tree) instead of that patch, for a release after one the patch made: the patch does not apply twice.
a_next_release() {
  local tree="$OUT/next" git=(git -c user.name=sandbox -c user.email=sandbox@example.com) patch
  patch="${2:-$OUT/next/tests/sandbox/update_patch.sh}"
  # git 2.54 starts `git maintenance` (and a bare repository a `gc` on receive) in the background after a commit or a push, and a
  # local clone that hardlinks objects can then fail with "hardlink different from source": this machine has none of it.
  git config --global maintenance.auto false && git config --global gc.auto 0 && git config --global receive.autogc false
  rm -rf "$tree"
  git clone -q --branch main "$HOME/origin.git" "$tree" &&
    "$patch" "$tree" &&
    "${git[@]}" -C "$tree" commit -qam "the next version" &&
    "${git[@]}" -C "$tree" tag -a "$1" -m "The next release

- the ledger goes to format $LN (the sandbox's patch)" &&
    git -C "$tree" push -q origin main "$1"
}
version_in_use() { git -C "$(cd "$DIR" && pwd -P)" rev-parse HEAD; }
version_folders() { find -E "$VERSIONS" -mindepth 1 -maxdepth 1 -type d -regex '.*/[0-9a-f]{12}' | wc -l | tr -d ' '; }
