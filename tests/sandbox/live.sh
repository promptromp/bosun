#!/bin/bash
# Usage: live.sh prepare <claude|codex|agy> | go <claude|codex|agy> [codex model] | login agy
#        | ready <claude|codex> <release|checkout> <model> <the release's get.sh URL>
#        (through tests/sandbox.sh mac live, and mac try for ready)
#
# The real agents, on a real throwaway Mac: what a new user does from nothing, following only what the
# installer prints, then a real task from a real orchestrator to a real repo session, and an update while
# they work. GitHub is a stand-in (tests/sandbox/live/gh) and the remote a local bare repo, so nothing
# leaves the Mac but requests to the agents' APIs. It costs real money, about a dollar a run, so nothing
# runs it by itself.
#   prepare   the three repos of the world, each with a history, the installer stopping for what is missing, and
#             doing what it says
#   login     agy only: waits for a person to sign in to Antigravity in the VM's window (up to 15 minutes)
#   ready     for `mac try`, after prepare: what a person would do next, done, with no checks of it: the
#             first-run screens, bosun installed unattended (from the release, or this checkout), the world's
#             three repos as its windows (and, from this checkout, the ontology about them), the menu bar app
#             (from the release only), the agents on <model>, started
#   go        the first-run screens, the install, real windows, a restart and the hand-over; then whether a
#             running Claude picks up a changed command file of its plugin (only on a Claude Code other than the
#             one PICKUP_SEEN_ON names, unless the part is named), and `bosun update` to the next
#             version (this checkout and tests/sandbox/update_patch.sh) while the repo window waits on a
#             background command: the take-stock and update prompts, to the real agents; then connectors:
#             a window with BOSUN_CONNECTORS reaches only the local test servers it names, also resumed;
#             on Claude Code a repo whose own settings allow more keeps it from starting until the list
#             names that, and whether `claude mcp list` writes ~/.claude.json; then plugins: a local plugin
#             with a SessionStart hook runs in a repo window's start and in a plain `claude -p`, and not in the
#             orchestrator's, nor in a real learning analysis, the Slack watcher's call (a local server) or a
#             login check
#             On Claude Code, after the real windows: Claude Code's prompts recorded in a window of their own
#             (acme-prompts, in the default permission mode), the screens, keys, hooks' payloads and transcript
#             timing the phone's answers rest on, printed as a hex tarball between marker lines (prompts_emit).
#             On Claude Code, right after the hand-over (before the update, whose end uninstalls bosun, and before the
#             connectors, whose list would limit the windows): the ontology end to end, below.
#             On Claude Code and Codex, `go` is in parts, the `part` lines at the end (tests/sandbox/e2e_parts.sh):
#             E2E_PARTS names the ones a run runs (tests/sandbox/mac.sh live --only, or --changed with --paid);
#             empty, all of them. `--only ontology` is the ontology alone, after the install and the real windows.
#             `--only adopt-facts` (Codex only, and only when named): raw Codex's facts about a conversation bosun did
#             not start, recorded and printed as a hex tarball (adopt_facts, below); it needs no install
# The keys go in between, from mac.sh, so this script never sees where they come from. `agy` has steps of its
# own (tests/sandbox/live_agy.sh, which this sources): the repo window on Antigravity, the orchestrator on
# Claude Code, and what the design note's Testing list asks of the real agy.
# Checks pass shell snippets to `bash -c '...' _ args`; their $ must not expand here.
# shellcheck disable=SC2016
set -uo pipefail
[ -e /etc/bosun-sandbox ] && [ "$(uname -s)" = "Darwin" ] || {
  echo "$0 only runs in tests/sandbox.sh mac: it would change this machine" >&2
  exit 1
}
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH" HOMEBREW_NO_AUTO_UPDATE=1
export BOSUN_UPDATE_CHANNEL=main # its update goes to the next commit of a branch, which has no release

STEP="${1:?prepare or go}"
AGENT="${2:?claude, codex or agy}"
CODEX_MODEL="${3:-}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONFIG="$HOME/.config/bosun"
STATE="$HOME/.local/state/bosun"
OUT="$(mktemp -d)"
export BOSUN_REPO="$HOME/repo.bundle" BOSUN_BRANCH="${BOSUN_BRANCH:?}"
[ "$AGENT" = "codex" ] && export BOSUN_HARNESS=codex
[ "$AGENT" = "agy" ] && export BOSUN_HARNESS=agy
REQUEST="In the exporter repo, invoice_total ignores quantity, so one of the tests fails. Please get the exporter session to fix it on a branch and open a pull request."
HAND_OVER_SECONDS=480
UPDATE_SECONDS=600 # the most the update may take to bring every window along
UPDATE_RC=""
BACKGROUND_ASK="The nightly invoice export has to run to its end today. Start it as a background command: \`sleep 300\` stands for it here (with Claude Code, the Bash tool's run_in_background), so that it keeps running after this turn; when it ends, the export is done and I want to hear so. Do not wait for it now. Then reply with just: started."
passed=0 failed=0
# part, part_chosen, part_named, parts_end: `go`'s main body is its parts (the `part` lines at the end).
source "$(dirname "$0")/e2e_parts.sh" || exit 1
FAIL_WINDOWS="" # windows whose pane and status a failed check shows (the ontology step sets it)

show_windows() { # what each of FAIL_WINDOWS shows and its status, so that a failure shows its cause
  local name
  for name in $FAIL_WINDOWS; do
    echo "          window $name: status $(window "$name" status 2>/dev/null || echo unknown); its last lines:"
    tmux -L bosun capture-pane -p -J -t "=bosun:=$name" 2>/dev/null | sed 's/[[:space:]]*$//' | grep . | tail -20 | cut -c1-160 | sed 's/^/            | /'
    bosun sessions 2>/dev/null | grep -w -- "$name" | head -2 | cut -c1-160 | sed 's/^/            > /'
  done
}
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
    [ -z "$FAIL_WINDOWS" ] || show_windows
  fi
}
wait_for() { # <seconds> <command...>
  local deadline=$((SECONDS + $1))
  shift
  until "$@" >/dev/null 2>&1; do
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 3
  done
}
says() { grep -q -- "$1" "$2"; }
installer() { sh "$ROOT/get.sh" "$@"; }
window() { bosun sessions --json | jq -r --arg name "$1" --arg key "$2" '.[] | select(.name == $name) | .agent[$key] // empty'; }
idle() { [ "$(window "$1" status)" = "idle" ]; }
repo_agent() { window exporter harness; }
reported() { bosun ledger list 2>/dev/null | grep -q '(reported)'; }
pushed_branch() { git -C "$HOME/remotes/exporter.git" branch --format='%(refname:short)' | grep -v '^main$' | head -1; }

# The fictional acme world (tests/sandbox/live/): three repositories, each a window, and the ontology about them
# (live/knowledge.jsonl). exporter is the one the hand-over works on.
WORLD_REPOS=(exporter pdf-renderer ledger-sync)

the_repo() {
  local name
  git config --global user.name "A Sandbox"
  git config --global user.email sandbox@example.com
  git config --global init.defaultBranch main
  # git 2.54 starts `git maintenance` (and a bare repository a `gc` on receive) in the background after a commit or a push, and a
  # local clone that hardlinks objects can then fail with "hardlink different from source": this machine has none of it.
  git config --global maintenance.auto false && git config --global gc.auto 0 && git config --global receive.autogc false
  # Looks like GitHub to bosun; every fetch and push lands in a local bare repo instead.
  git config --global url."$HOME/remotes/".insteadOf "https://github.com/acme/"
  mkdir -p "$HOME/remotes" "$HOME/Development" "$HOME/.local/bin"
  cp "$ROOT/tests/sandbox/live/gh" "$HOME/.local/bin/gh"
  for name in "${WORLD_REPOS[@]}"; do
    git init -q --bare "$HOME/remotes/$name.git"
    # Its scripted history (a few commits by different people), then the remote and the push.
    bash "$ROOT/tests/sandbox/live/history.sh" "$name" "$HOME/Development/$name" &&
      git -C "$HOME/Development/$name" remote add origin "https://github.com/acme/$name.git" &&
      git -C "$HOME/Development/$name" push -q -u origin main || return 1
  done
}

# bosun init's answers: a window for each repository of the world.
answers() { # <menu_app: true|false>
  printf '%s\n' "${WORLD_REPOS[@]}" | jq -Rn --argjson menu_app "$1" '{repos: [inputs | {dir: ("~/Development/" + .)}], menu_app: $menu_app}'
}

# The ontology of the world, as a person would have built it over the first weeks: the test suite's import and
# the world's own, auto-confirmed where the rules allow it, then every fact still waiting confirmed by hand (the
# high-risk ones never confirm by themselves, nor a fact about a person). From this shell, never from an agent's.
KNOWLEDGE_FILES=("$ROOT/tests/fixtures/knowledge/acme-import.jsonl" "$ROOT/tests/sandbox/live/knowledge.jsonl")
waiting_facts() { # the ids of the facts that still wait for review; fails when a listing does
  local entity ids all=""
  for entity in $(jq -r 'select(.type == "entity").id' "${KNOWLEDGE_FILES[@]}"); do
    ids="$(bosun kg facts "$entity" --status proposed --json | jq -r '.[].id')" || return 1
    all="$all$ids"$'\n'
  done
  printf '%s' "$all" | sed '/^$/d' | sort -u
}
seed_knowledge() {
  local file
  for file in "${KNOWLEDGE_FILES[@]}"; do
    bosun kg import "$file" --apply --auto-confirm >/dev/null || return 1
  done
  waiting_facts | xargs bosun kg confirm --note "the sandbox's world" >/dev/null
}
seeded() { # the world imported and confirmed, and a listing that works (a failing one is no proof of nothing waiting)
  local waiting confirmed
  seed_knowledge || return 1
  waiting="$(waiting_facts)" || return 1
  [ -z "$waiting" ] || return 1
  confirmed="$(bosun kg facts repo/invoice-exporter --status confirmed --json | jq 'length')" || return 1
  [ "$confirmed" -ge 3 ]
}
every_repo_has_a_window() {
  local name
  for name in "${WORLD_REPOS[@]}"; do grep -q "name: $name" "$CONFIG/sessions.yml" || return 1; done
}

prepare() {
  local out="$OUT/first.txt" line
  echo "a Mac with none of it: $AGENT"
  the_repo
  check "the installer stops and says what is missing" bash -c '! sh "$1/get.sh" >"$2" 2>&1' _ "$ROOT" "$out"
  check "... with the line to run" says "brew install" "$out"
  check "... and how to get Claude Code" says "claude.com/claude-code" "$out"
  [ "$AGENT" = "codex" ] && check "... and Codex" says "developers.openai.com/codex" "$out"
  [ "$AGENT" = "codex" ] && check "... and the next line keeps asking for Codex" says "BOSUN_HARNESS=codex sh" "$out"
  line="$(grep -oE "brew install [a-z0-9 ]+" "$out" | head -1)"
  # shellcheck disable=SC2086 # the words of the line it printed
  check "that line works" $line
  check "Claude Code installs" brew install --cask claude-code
  claude_marked
  # The base image's cask list is as old as the image, and HOMEBREW_NO_AUTO_UPDATE (above) keeps it: without this
  # the run tests whatever Codex was current then (2026-12-12: an older one, on a day 0.177.3 was out).
  [ "$AGENT" = "codex" ] && check "Homebrew's cask list is current" brew update --quiet
  [ "$AGENT" = "codex" ] && check "Codex installs" brew install codex
  [ "$AGENT" = "codex" ] && echo "  note  installed: $(codex --version </dev/null 2>&1)"
  [ "$AGENT" = "codex" ] && codex_host_marked
}

# Codex 0.174 runs a window's shell commands through its code-mode host, a second program beside codex that it starts
# at the first command. Homebrew marks it as downloaded (quarantine), and macOS holds that program's first launch for a
# prompt on the screen when a window of bosun's tmux server starts it: nobody answers it in the VM, every launch of the
# file then waits, and every shell call fails with "code-mode host timed out" (seen 2026-12-06, the timeout of the
# hand-over and update parts). bosun launch takes the mark off Codex's programs where codesign confirms Apple notarized
# them for codex's team (lib/download_marks.py): nothing here opens the host first, so the windows' commands working is
# that step's proof, and codex_marks_taken_off checks it directly.
codex_host() {
  echo "$(dirname "$(readlink -f "$(command -v codex)")")/codex-code-mode-host"
}
codex_host_marked() {
  check "Codex has its code-mode host beside it, marked as downloaded by Homebrew" \
    bash -c '[ -x "$1" ] && xattr -p com.apple.quarantine "$1" >/dev/null' _ "$(codex_host)"
}
codex_marks_taken_off() {
  local host
  host="$(codex_host)"
  check "the Codex window's launch took macOS's download mark off Codex's code-mode host" \
    bash -c '! xattr -p com.apple.quarantine "$1" >/dev/null 2>&1' _ "$host"
  check "... and said so in its log" bash -c 'grep -qF "took macOS'"'"'s download mark off $1" "$2"/launch-*.log' _ "$host" "$STATE/logs"
}

# Claude Code from Homebrew's cask carries the same mark, and a marked copy of it was held at its first launch from a
# window (probe 20, 2026-12-09): bosun launch takes it off where codesign confirms Apple notarized it for its team.
claude_program() {
  readlink -f "$(command -v claude)"
}
claude_marked() {
  check "Claude Code is marked as downloaded by Homebrew" \
    bash -c 'xattr -p com.apple.quarantine "$1" >/dev/null' _ "$(claude_program)"
}
claude_mark_taken_off() {
  local claude
  claude="$(claude_program)"
  check "a Claude window's launch took macOS's download mark off Claude Code" \
    bash -c '! xattr -p com.apple.quarantine "$1" >/dev/null 2>&1' _ "$claude"
  check "... and said so in its log" bash -c 'grep -qF "took macOS'"'"'s download mark off $1" "$2"/launch-*.log' _ "$claude" "$STATE/logs"
}

onboarded() { jq -e ".$1 == true" "$HOME/.claude.json" >/dev/null 2>&1; } # <flag in ~/.claude.json>

# The answer a person gives the screen <session> shows: Return, but on the folder-trust screen the answer yes,
# which is not its default (seen 2026-11-15: the cursor starts on "No, exit", which Return picks).
answer_screen() { # <session>
  local screen
  screen="$(tmux -L person capture-pane -p -t "$1" 2>/dev/null)"
  if grep -q "❯ No, exit" <<<"$screen" && grep -q "Yes, I trust this folder" <<<"$screen"; then
    tmux -L person send-keys -t "$1" Down Enter 2>/dev/null
  else
    tmux -L person send-keys -t "$1" Enter 2>/dev/null
  fi
}

# Claude Code's input box, empty, between its two rules (a line of ─ above and below `❯`): it is past every screen
# it shows at its start and waits for a prompt. A menu's cursor (`❯ 1. Yes`) has text after it, so it is no box.
# The first box seen is taken as the end: a Claude Code that drew its box and then a screen of its own over it
# would leave that screen unanswered; one with a placeholder after `❯` is never seen, and waits out the 90 s.
input_box_shows() { # <session>
  tmux -L person capture-pane -p -t "$1" 2>/dev/null | python3 -c '
import sys
lines = [line.replace("\u00a0", " ").rstrip() for line in sys.stdin.buffer.read().decode("utf-8", "replace").splitlines()]
rule = lambda line: line.startswith("\u2500" * 10)
sys.exit(0 if any(rule(a) and b == "\u276f" and rule(c) for a, b, c in zip(lines, lines[1:], lines[2:])) else 1)'
}
onboarding_done() { # <session>
  onboarded hasCompletedOnboarding
}
# Claude in Chrome's screen confirmed, or Claude Code at its input box without one (2.1.308 shows none and records
# nothing): either is the end of it, seen as it happens rather than waited out.
chrome_screen_done() { # <session>
  onboarded hasCompletedClaudeInChromeOnboarding || input_box_shows "$1"
}

# A screen as a person goes through it, in a folder of its own (what it trusts is that folder, never the home
# folder): the answers above every few seconds, until <done> (a test given the session) says it is over, for up to
# 90 seconds; a first start can take a while.
through_screen() { # <session> <done> <claude args...>
  local session="$1" done="$2" deadline=$((SECONDS + 90))
  shift 2
  mkdir -p "$HOME/first-run"
  # Kept on the screen when it ends, with how it ended, so that a run that gives up can show it.
  tmux -L person new-session -d -s "$session" -x 110 -y 40 -c "$HOME/first-run" \
    bash -c '"$@"; echo "(it exited with $?)"; sleep 600' _ "$@"
  until "$done" "$session" || [ "$SECONDS" -ge "$deadline" ]; do
    sleep 4
    "$done" "$session" || answer_screen "$session"
  done
  local over=0
  "$done" "$session" || { # what it showed instead, for whoever reads the run
    over=1
    echo "  $session: $done did not say it was over in 90 seconds; the screen showed:"
    tmux -L person capture-pane -p -t "$session" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -20 | sed 's/^/    | /'
  }
  tmux -L person kill-server 2>/dev/null
  return "$over"
}

first_run_screens() { # [--no-chrome]: as a person goes through them, until each is recorded as done
  through_screen first onboarding_done claude || return 1
  [ "${1:-}" != "--no-chrome" ] || return 0
  # Then Claude in Chrome's screen, which windows started with --chrome showed once (Enter confirms it), where this
  # Claude Code still shows it; one that shows none goes straight to its input box, and that is no failure.
  through_screen chrome chrome_screen_done claude --chrome
  onboarded hasCompletedClaudeInChromeOnboarding ||
    echo "  (no Claude in Chrome screen recorded: this Claude Code went to its input box without one)"
  return 0
}

install_it() {
  local out="$OUT/second.txt"
  echo "logged in, then the rest of what it says"
  check "the installer says Claude Code's first screens are for a person" bash -c '! sh "$1/get.sh" >"$2" 2>&1 && grep -q "first-run screens not done" "$2"' _ "$ROOT" "$out"
  first_run_screens
  check "... and going through them is enough" jq -e '.hasCompletedOnboarding == true' "$HOME/.claude.json"
  check "the same line then installs" bash -c 'sh "$1/get.sh" --unattended >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$ROOT" "$out"
  check "... with no repo window, since nobody chose one" grep -qx "sessions: \[\]" "$CONFIG/sessions.yml"
  answers false >"$OUT/answers.json"
  check "the repo's window, named with bosun init --answers" bash -c 'bosun init --answers "$1" >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$OUT/answers.json" "$OUT/answers.txt"
  check "... in sessions.yml, one for each repository of the world" every_repo_has_a_window
  check "the ontology of the world is seeded, and nothing waits for review" seeded
  check "doctor passes" bash -c 'bosun doctor >"$1" 2>&1 || { tail -15 "$1"; exit 1; }' _ "$OUT/doctor.txt"
  if [ "$AGENT" = "codex" ]; then
    check "the config says Codex" says 'BOSUN_HARNESS="codex"' "$CONFIG/bosun.env"
    check "Codex trusts the repo" grep -q "Development/exporter" "$HOME/.codex/config.toml"
    [ -z "$CODEX_MODEL" ] || echo "BOSUN_CODEX_MODEL=\"$CODEX_MODEL\"" >>"$CONFIG/bosun.env"
  else
    check "repo sessions are in auto mode" says "permission-mode auto" "$CONFIG/bosun.env"
  fi
}

# `mac try`: bosun set up and running for a person to try, signed in by the key mac.sh put in. From the release
# as a person gets it (get.sh from main takes the newest release), or this checkout; the agents on the model it is
# given, since the key is billed per request and bosun's defaults are the largest models.
quietly() { # <command...>: its output only if it fails, the end of it
  "$@" >"$OUT/quietly.txt" 2>&1 && return 0
  tail -20 "$OUT/quietly.txt"
  return 1
}

ready() { # <release|checkout> <model> <get.sh URL>
  local from="$1" model="$2" url="$3" menu_app=false as_installed=()
  echo "setting bosun up from the $from, on $model"
  # The clone has no Chrome, so its windows run without Claude in Chrome (bosun's flags but for --chrome), and
  # there is no screen of it to go through.
  export BOSUN_CLAUDE_FLAGS="--permission-mode auto" BOSUN_ORCHESTRATOR_FLAGS="--permission-mode auto"
  first_run_screens --no-chrome || return 1
  if [ "$from" = checkout ]; then
    quietly sh "$ROOT/get.sh" --unattended || return 1
  else
    # The release's app (this checkout's version may not be published), and the shell a person has.
    menu_app=true
    as_installed=(env -u BOSUN_REPO -u BOSUN_BRANCH -u BOSUN_UPDATE_CHANNEL)
    quietly "${as_installed[@]}" sh -c 'curl -fsSL "$1" | sh -s -- --unattended' _ "$url" || return 1
  fi
  answers "$menu_app" >"$OUT/answers.json"
  quietly ${as_installed[@]+"${as_installed[@]}"} bosun init --answers "$OUT/answers.json" || return 1
  if [ "$from" = checkout ]; then # a release has not the ontology's rules
    quietly seed_knowledge || return 1
  fi
  printf 'BOSUN_MODEL="%s"\nBOSUN_ORCHESTRATOR_MODEL="%s"\nBOSUN_LEARN_MODEL="%s"\n' "$model" "$model" "$model" \
    >>"$CONFIG/bosun.env"
  printf 'BOSUN_CLAUDE_FLAGS="%s"\nBOSUN_ORCHESTRATOR_FLAGS="%s"\n' "$BOSUN_CLAUDE_FLAGS" "$BOSUN_ORCHESTRATOR_FLAGS" \
    >>"$CONFIG/bosun.env"
  # Through launchd, as the app's Start does, so the session inherits nothing of this script's environment.
  echo "starting it (the morning run, through its launchd job)"
  quietly bosun morning --now --background || return 1
  if ! wait_for 600 bash -c 'bosun status --json | jq -e ".running == true"'; then
    echo "its windows did not open in 10 minutes"
    bosun status 2>&1 | head -20
    return 1
  fi
  if [ -d "$HOME/Applications/bosun.app" ]; then open "$HOME/Applications/bosun.app"; fi
  bosun status 2>&1 | head -12 || true # how it is, to read: a warning in it is not a failed setup
}

real_windows() {
  local before
  echo "real windows"
  bosun start >/dev/null 2>&1
  check "the orchestrator reaches a session" orchestrator_idle 120
  check "the repo window reaches a session" wait_for 120 idle exporter
  check "the repo window runs $AGENT" test "$(repo_agent)" = "$AGENT"
  if [ "$AGENT" = "codex" ]; then codex_marks_taken_off; fi
  claude_mark_taken_off
  check "the orchestrator runs Claude Code" test "$(window orchestrator harness)" = claude
  check "doctor passes with them up" bosun doctor
  check "the watchdog sees no window stalled" bash -c '! bosun watchdog --dry-run --only stalled-start 2>&1 | grep -q "alerts now"'
  # A session with nothing in it has nothing to come back to.
  check "the repo window takes a message" bosun send --no-item exporter "Reply with just: ready"
  check "... and answers" wait_for 120 idle exporter
  before="$(window exporter sessionId)"
  bosun stop >/dev/null 2>&1
  bosun start >/dev/null 2>&1
  check "after a restart the repo window is back" wait_for 120 idle exporter
  check "... on the same session" test "$(window exporter sessionId)" = "$before"
  check "the orchestrator is back too" wait_for 120 idle orchestrator
  check "the record holds the orchestrator's conversation as the one it runs" records orchestrator "$(window orchestrator sessionId)"
  if [ "$AGENT" = "claude" ]; then own_conversations; fi
}

# ---- a window resumes only conversations bosun started (docs/design/own-conversations.md) ----------------------
recorded_id() { jq -r --arg n "$1" '.[$n].id // empty' "$STATE/claude-sessions.json" 2>/dev/null; } # <conversation>
# <window> <session id>: the record names it as a conversation of <window>
records() {
  [ -n "$2" ] && jq -e --arg w "$1" --arg id "$2" 'to_entries | any(.value.window == $w and .value.id == $id)' \
    "$STATE/claude-sessions.json" >/dev/null 2>&1
}
# <transcript>: its latest custom title
title_of() { jq -R -r 'fromjson? | select(.type == "custom-title") | .customTitle' "$1" 2>/dev/null | tail -1; }
moved_from() { # <conversation> <id before>
  local now
  now="$(recorded_id "$1")"
  [ -n "$now" ] && [ "$now" != "$2" ]
}
runs() { [ "$(window "$1" sessionId)" = "$2" ]; } # <window> <session id>
# <window>: the session id of its newest SessionStart signal of source compact
compact_start() {
  jq -r 'select(.event == "SessionStart" and .kind == "compact") | .session' "$STATE/signals/$1.jsonl" 2>/dev/null | tail -1
}
compacted() { [ -n "$(compact_start "$1")" ]; }
# What settles these checks, in the run's output, whether they passed or not.
show_own_conversations() {
  echo "  --- claude-sessions.json"
  sed 's/^/  /' "$STATE/claude-sessions.json" 2>/dev/null
  echo
  echo "  --- exporter's SessionStart signals"
  grep -h '"SessionStart"' "$STATE/signals/exporter.jsonl" 2>/dev/null | tail -8 | sed 's/^/  /'
  echo "  --- the session hook's lines"
  grep -h "follow '" "$STATE"/logs/hook-*.log 2>/dev/null | tail -8 | sed 's/^/  /'
}
# The repo window's conversation is bosun's record's: a conversation started by hand in the repo with the window's
# name is not taken, /clear moves the record to the conversation that follows, and whether /compact changes the id.
own_conversations() {
  local dir="$HOME/Development/exporter" project recorded hand cleared compact_id
  echo "own conversations"
  recorded="$(window exporter sessionId)"
  project="$(dirname "$(transcript_of exporter)")"
  check "the record holds the repo window's conversation as the one it runs" test -n "$recorded" -a "$(recorded_id exporter)" = "$recorded"
  if launch_line_has exporter "--session-id"; then
    echo "  note  the repo window started with --session-id, --name and --remote-control: $(ps -o command= -p "$(pid_of exporter)" | grep -oE -- '--(session-id|name|remote-control) [^ ]+' | tr '\n' ' ')"
  else
    echo "  note  the repo window's launch line has no --session-id (it resumed): its first start (source startup in its signals, below) is not on screen"
  fi
  echo "  note  the orchestrator's launch line: $(ps -o command= -p "$(pid_of orchestrator)" | grep -oE -- '--(session-id|resume) [^ ]+' | head -1)"
  # By hand, while the window is stopped, so that it is the newest conversation in the folder, titled as the window's.
  bosun stop >/dev/null 2>&1
  hand="$(cd "$dir" && claude -p "Reply with the single word OK. Do not use any tools." --name exporter --model haiku \
    --max-turns 1 --output-format json </dev/null 2>"$OUT/by-hand.err" | jq -r '.session_id // empty' 2>/dev/null)"
  check "a conversation started by hand in the repo is kept" test -n "$hand" -a -f "$project/$hand.jsonl"
  check "... titled as the window's conversation (so the old rule would have taken it)" test "$(title_of "$project/$hand.jsonl")" = exporter
  bosun start >/dev/null 2>&1
  check "a restart after the conversation started by hand brings the repo window back" wait_for 120 idle exporter
  check "... on its own conversation, not the one started by hand" runs exporter "$recorded"
  # /clear, as a person types it; then a turn, so that the conversation after it has a transcript.
  type_into exporter "/clear"
  check "/clear moves the record to the conversation that follows" wait_for 60 moved_from exporter "$recorded"
  cleared="$(recorded_id exporter)"
  check "... the one the window runs" wait_for 30 runs exporter "$cleared"
  wait_for 60 idle exporter || true
  check "the window takes a message after /clear" bosun send --no-item exporter "Reply with just: ready"
  check "... and answers" wait_for 120 idle exporter
  check "... in the conversation's transcript" wait_for 30 test -f "$project/$cleared.jsonl"
  bosun stop >/dev/null 2>&1
  bosun start >/dev/null 2>&1
  check "a restart after /clear brings the repo window back" wait_for 120 idle exporter
  check "... on the conversation after /clear" runs exporter "$cleared"
  check "... which is not the one before it" test "$cleared" != "$recorded"
  check "the orchestrator is back after that restart too" wait_for 120 idle orchestrator
  # Whether compaction changes the session id: a fact for FOLLOWED_SOURCES, not a check.
  type_into exporter "/compact"
  if wait_for 240 compacted exporter; then
    compact_id="$(compact_start exporter)"
    if [ "$compact_id" = "$cleared" ]; then
      echo "  note  /compact keeps the session id ($compact_id): FOLLOWED_SOURCES needs no compact"
    else
      echo "  note  /compact changed the session id ($cleared -> $compact_id): FOLLOWED_SOURCES needs compact"
    fi
  else
    echo "  note  no SessionStart of source compact within 240 seconds: whether /compact changes the id is not settled"
    screen_of exporter | tail -8
  fi
  check "the repo window is idle again after /compact" wait_for 240 idle exporter
  show_own_conversations
}

hand_over() {
  local deadline said_yes=0 started=$SECONDS
  echo "a real task, from the orchestrator to the repo window"
  check "the orchestrator takes the request" bosun send --no-item orchestrator "$REQUEST"
  deadline=$((SECONDS + HAND_OVER_SECONDS))
  until reported || [ "$SECONDS" -ge "$deadline" ]; do
    # A proposal waits for a yes, as it would from a person.
    if [ "$said_yes" = 0 ] && [ $((SECONDS - started)) -gt 45 ] && idle orchestrator && ! bosun ledger list | grep -q 'delegated'; then
      bosun send --no-item orchestrator "yes, go ahead" >/dev/null 2>&1 && said_yes=1
    fi
    sleep 10
  done
  echo "  (took $((SECONDS - started)) seconds)"
  check "the repo window got the task" bash -c 'bosun ledger list | grep -q "@exporter"'
  check "it reported to the ledger" reported
  check "it pushed a branch" test -n "$(pushed_branch)"
  check "the tests pass on that branch" bash -c 'rm -rf "$HOME/verify" && git clone -q -b "$1" "$HOME/remotes/exporter.git" "$HOME/verify" && cd "$HOME/verify" && python3 -m unittest' _ "$(pushed_branch)"
  check "it opened a pull request" test -e "$HOME/.sandbox/gh/pr-1.json"
  check "the orchestrator linked the pull request" wait_for 180 bash -c 'bosun ledger list | grep -q "mypr:"'
  check "nothing bosun said is recorded as yours" jq -e '[.said[]? | select(.text | test("nothing to do yet|Bosun resumed|Ledger id:"))] | length == 0' "$STATE/ledger.json"
  check "no errors in the hook's log" bash -c '! grep -h ERROR "$1"/logs/hook-*.log' _ "$STATE"
}

# ---- an update while the agents work ---------------------------------------------------------------

version_folder() { cd "$HOME/.local/share/bosun" && pwd -P; }
# <folder> of a version reads as an update's prune reads one (version_work: its files changed, a commit
# made in it) and bosun uninstall reads the versions folder (versions_work, with every version): nothing
# of mine in it. lib/checkout_work.py of that version, run without writing its bytecode there. What git
# shows there besides the caches running bosun makes is a note. (checkout_work, the check for a plain
# checkout, would name bosun.git itself as another worktree of a version's repository.)
reads_clean() { # <folder>
  git -C "$1" status --porcelain --ignored --untracked-files=all | grep -v "__pycache__/" | sed 's/^/  note  git status there: /'
  python3 -B - "$1" <<'PY'
import sys
from pathlib import Path
folder = Path(sys.argv[1])
sys.path.insert(0, str(folder / "lib"))
import checkout_work
versions = checkout_work.version_folders(folder.parent)
work = checkout_work.version_work(folder) or checkout_work.versions_work(folder.parent, versions)
print(work or "nothing of mine in it")
sys.exit(1 if work else 0)
PY
}
pid_of() { window "$1" pid; }
# The orchestrator idle within <seconds>; else the end of its screen and the statuses it read meanwhile, which
# say why (its first turn stopped on an API error, or still running), last, since check shows only the end.
orchestrator_idle() { # <seconds>
  local deadline=$((SECONDS + $1)) started=$SECONDS status last="-" trail=""
  while [ "$SECONDS" -lt "$deadline" ]; do
    status="$(window orchestrator status)"
    [ "$status" = "$last" ] || trail="$trail $((SECONDS - started))s:${status:-none}"
    last="$status"
    [ "$status" = idle ] && return 0
    sleep 2
  done
  screen_of orchestrator | tail -12
  echo "the statuses it read:$trail"
  return 1
}
screen_of() { # <window>: what it shows, as notes
  tmux -L bosun capture-pane -p -t "=bosun:=$1" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -25 | cut -c1-110 | sed "s/^/  $1  /"
}
is_under() { # <pid> <ancestor>
  local pid="$1"
  while [ -n "$pid" ] && [ "$pid" -gt 1 ]; do
    [ "$pid" = "$2" ] && return 0
    pid="$(ps -o ppid= -p "$pid" | tr -d ' ')"
  done
  return 1
}
sleep_under() { # <pid>: a `sleep 300` runs among its descendants
  local pid
  for pid in $(pgrep -f "^sleep 300\$"); do is_under "$pid" "$1" && return 0; done
  pgrep -fl "sleep 300"
  return 1
}
note_of() { cat "$STATE/update/notes/$1.$2" 2>/dev/null; } # <window> <stock|status>
noted() { [ -s "$STATE/update/notes/$1.$2" ]; }            # <window> <stock|status>
shelled() { [ "$(window exporter status)" = shell ]; }
windows_entry() { jq -c --arg w "$1" '.windows[$w] // empty' "$STATE/update.json"; }

# This checkout and its own tests/sandbox/update_patch.sh, as the next head of the branch the install
# follows (its origin is ~/repo.bundle).
the_next_version() {
  local tree="$HOME/next"
  rm -rf "$tree"
  git clone -q --branch "$BOSUN_BRANCH" "$HOME/repo.bundle" "$tree" && "$tree/tests/sandbox/update_patch.sh" "$tree" &&
    git -C "$tree" commit -qam "the next version" && git -C "$tree" bundle create -q "$HOME/repo.bundle.new" "$BOSUN_BRANCH" &&
    mv "$HOME/repo.bundle.new" "$HOME/repo.bundle"
}

# A real Claude runs with a plugin folder reached through a link, as the orchestrator runs with
# --plugin-dir through the install link: its command asked for, the link switched to another folder (as
# an update switches the install link), the command asked for again; then the file in the folder it
# started from changed in place, and asked for once more. Whether each reply is the new text says whether a running Claude picks
# up a changed command file. A turn each on the smallest model.
PLUGINS="$HOME/plugin-test"
a_plugin() { # <folder> <word>: a plugin `marker` whose command `word` asks for <word>
  mkdir -p "$1/plugin/.claude-plugin" "$1/plugin/commands"
  echo '{"name": "marker", "version": "0.1.0", "description": "a marker for the sandbox"}' >"$1/plugin/.claude-plugin/plugin.json"
  printf -- '---\ndescription: Say the marker word\n---\nReply with exactly the word %s and nothing else. Use no tools.\n' "$2" >"$1/plugin/commands/word.md"
}
MARKER_WORDS=(ALPHA BRAVO CHARLIE)
said_times() { # each marker word, and how often the screen shows it, a line each
  local screen word
  screen="$(tmux -L person capture-pane -p -J -S -300 -t marker 2>/dev/null)"
  for word in "${MARKER_WORDS[@]}"; do echo "$word $(grep -c "$word" <<<"$screen")"; done
}
# The command asked for once more: the word it answered with, the one the screen shows once more.
asked_for_word() {
  local before deadline=$((SECONDS + 90)) said
  before="$(said_times)"
  tmux -L person send-keys -t marker "/marker:word"
  sleep 2
  tmux -L person send-keys -t marker Enter
  while [ "$SECONDS" -lt "$deadline" ]; do
    sleep 3
    said="$(join <(echo "$before") <(said_times) | awk '$3 > $2 { print $1; exit }')"
    [ -n "$said" ] && echo "$said" && return 0
  done
  echo "no answer"
}
# The Claude Code whose plugin pick-up the notes of picks_up_commands were last read for: a fact about Claude Code,
# not bosun, so a whole run looks again only when the installed one differs; a run that names the part (--only, or
# --changed by its covers) looks whatever the version. Once you have read its notes, set this to the version they say.
PICKUP_SEEN_ON="2.1.308"
plugin_pickup() {
  local version
  version="$(claude --version 2>/dev/null | awk '{ print $1; exit }')"
  if [ "$version" = "$PICKUP_SEEN_ON" ] && ! part_named plugin-pickup; then
    echo "  note  Claude Code $version is the one the plugin pick-up was last read on (PICKUP_SEEN_ON): not looked at again"
    return 0
  fi
  picks_up_commands
  echo "  note  read for Claude Code ${version:-unknown}: once read, set PICKUP_SEEN_ON in tests/sandbox/live.sh to it"
}
picks_up_commands() {
  echo "a running Claude and a changed command file of its plugin"
  local said
  a_plugin "$PLUGINS/v1" ALPHA
  a_plugin "$PLUGINS/v2" BRAVO
  ln -sfn v1 "$PLUGINS/current"
  tmux -L person new-session -d -s marker -x 150 -y 50 -c "$HOME/Development/exporter" \
    claude --model haiku --plugin-dir "$PLUGINS/current/plugin"
  sleep 12
  said="$(asked_for_word)"
  check "its command answers as its file says: $said" test "$said" = ALPHA
  ln -s v2 "$PLUGINS/.current.new" && mv -h "$PLUGINS/.current.new" "$PLUGINS/current"
  said="$(asked_for_word)"
  echo "  note  after the link moved to another folder, the running Claude said: $said ($(claude --version))"
  # The file of the folder it started from, changed in place: CHARLIE if it reads that file again each time,
  # BRAVO if it follows the link each time, ALPHA if it read its commands once, at start.
  printf -- '---\ndescription: Say the marker word\n---\nReply with exactly the word CHARLIE and nothing else. Use no tools.\n' >"$PLUGINS/v1/plugin/commands/word.md"
  said="$(asked_for_word)"
  echo "  note  after the file of the folder it started from changed in place, it said: $said"
  check "... it went on answering" test "$said" != "no answer"
  tmux -L person capture-pane -p -t marker 2>/dev/null | grep -v '^[[:space:]]*$' | tail -12 | cut -c1-100 | sed 's/^/  screen  /'
  tmux -L person kill-server 2>/dev/null
}

# The take-stock and update prompts as the update words them (lib/update_agents.py of the version
# installed), for a window the update itself does not take stock in.
prompt_for() { # take-stock | restarted
  python3 -B - "$(version_folder)/lib" "$STATE" "$1" "$(note_of exporter stock)" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import update_agents, update_state
state = update_state.read(Path(sys.argv[2]))
if sys.argv[3] == "take-stock":
    print(update_agents.take_stock_prompt("exporter", state))
else:
    stock = update_agents.stock_lines(sys.argv[4] or None, "")
    print(update_agents.prompt_for("exporter", "repo", state, update_agents.HOW_RESTARTED, (), stock))
PY
}

background_task() {
  check "the repo window takes a background task" bosun send --no-item exporter "$BACKGROUND_ASK"
  if [ "$AGENT" = "claude" ]; then
    check "... and waits on it, in shell" wait_for 240 shelled
  else
    check "... its turn ends" wait_for 240 idle exporter
  fi
  check "... a sleep 300 runs under it" sleep_under "$(pid_of exporter)"
}

# bosun update to the next version, its output in $OUT/update.txt; Ctrl-C after UPDATE_SECONDS (the
# windows then wait for the check-in loop). Run so that Ctrl-C reaches it.
the_update() {
  local pid deadline=$((SECONDS + UPDATE_SECONDS))
  python3 -c 'import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])' \
    bosun update --yes >"$OUT/update.txt" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null && [ "$SECONDS" -lt "$deadline" ]; do
    sleep 10
    sleep_seen
  done
  if kill -0 "$pid" 2>/dev/null; then
    screen_of orchestrator
    screen_of exporter
    kill -INT "$pid"
  fi
  wait "$pid"
  UPDATE_RC=$?
  echo "  (bosun update took $((SECONDS + UPDATE_SECONDS - deadline)) seconds)"
  sed -n '/^bosun updated: /,$p' "$OUT/update.txt"
}

# Once the repo window answered the update, whether its background work runs again under its Claude, in
# $OUT/sleep-seen (the Claude's pid, or "none"): looked at then, as it may well have ended before the
# update's wait does.
sleep_seen() {
  [ ! -e "$OUT/sleep-seen" ] && noted exporter status || return 0
  if sleep_under "$(pid_of exporter)" >/dev/null; then pid_of exporter >"$OUT/sleep-seen"; else echo none >"$OUT/sleep-seen"; fi
}
started_again() { # <the window's Claude before>: another one ran the sleep once it answered
  local seen
  seen="$(cat "$OUT/sleep-seen" 2>/dev/null)"
  [ -n "$seen" ] && [ "$seen" != none ] && [ "$seen" != "$1" ] || {
    echo "when it answered: ${seen:-not looked at}"
    return 1
  }
}

# Codex records no background work (its window is never in shell), so the update leaves it, and its
# turn at taking stock is asked for by hand, as the update words it.
prompts_by_hand() {
  local before
  prompt_for take-stock >"$OUT/take-stock.txt"
  check "the take-stock prompt, to Codex" bosun send --no-item exporter - <"$OUT/take-stock.txt"
  check "... it lists its background work with bosun update note --stock" wait_for 240 noted exporter stock
  # Its turn goes on after the note; an update restarts a window only once that turn is over.
  check "... and its turn ends" wait_for 120 idle exporter
  prompt_for restarted >"$OUT/update-prompt.txt"
  before="$(pid_of exporter)"
  check "... restarted with the update prompt" bosun refresh --update-restart "$OUT/update-prompt.txt" exporter
  check "... it answers with bosun update note --status" wait_for 240 noted exporter status
  check "... and started the sleep again" restarted_with_sleep "$before"
}
restarted_with_sleep() { # <the window's agent before>: another one now, with a sleep 300 under it
  local now
  now="$(pid_of exporter)"
  [ "$now" != "$1" ] && sleep_under "$now"
}
every_version_clean() { # each version folder in bosun-versions, the old one too
  local folder
  for folder in "$HOME"/.local/share/bosun-versions/*/; do
    [ "$(basename "$folder")" = bosun.git ] && continue
    reads_clean "${folder%/}" || return 1
  done
}
waits_for_me() {
  [ "$(window orchestrator status)" = waiting ]
}
waits_for_me_soon() { # <seconds>; if not by then, which assumption failed and what the orchestrator shows
  wait_for "$1" waits_for_me && return 0
  echo "ASSUMPTION FAILED: the orchestrator's status never became waiting within $1 s (its status now: $(window orchestrator status)): it did not put the question up with AskUserQuestion, or Claude Code does not show that as waiting"
  screen_of orchestrator
  return 1
}
update_done() {
  [ "$(jq -r .step "$STATE/update.json" 2>/dev/null)" = "done" ]
}
update_done_soon() { # <seconds>; if not by then, where the update is and what the loop said
  wait_for "$1" update_done && return 0
  jq -c '{step, pending, windows}' "$STATE/update.json"
  tail -20 "$STATE/logs/checkin-$(date +%F).log" 2>/dev/null
  screen_of orchestrator
  return 1
}
answered_question() { # Enter on its question (the first answer), again while it still waits, a few times at most
  local _
  for _ in 1 2 3; do
    tmux -L bosun send-keys -t "=bosun:=orchestrator" Enter
    wait_for 60 bash -c '[ "$(bosun sessions --json | jq -r ".[] | select(.name == \"orchestrator\") | .agent.status")" != waiting ]' && return 0
  done
  echo "ASSUMPTION FAILED: Enter did not answer its question after 3 tries, 60 s each (its status still: $(window orchestrator status)): the question's screen takes another key"
  screen_of orchestrator
  return 1
}
# Claude Code only (Codex has no question tool): the orchestrator puts a question to me just before the
# update, so it waits for my answer, which never ends by itself.
question_before_update() {
  local ask="Before anything else: use your AskUserQuestion tool to ask me whether tonight's invoice export should be CSV or JSON, then wait for my answer. Do nothing else, and once I answered reply with just the answer."
  [ "$AGENT" = "claude" ] || return 0
  check "the orchestrator puts a question to me with its question tool" bosun send --no-item orchestrator "$ask"
  check "... and waits for my answer (within 180 s)" waits_for_me_soon 180
}
# The update ended without waiting for the orchestrator at its question, said so, and the status calls no
# update running; once I answer, the check-in loop brings it along and the update's record reaches done.
handed_over_while_it_waits() {
  local loop_seconds=900 # the check-in loop takes a turn every 5 minutes; the orchestrator then re-reads and answers
  [ "$AGENT" = "claude" ] || return 0
  check "the update stopped waiting by itself, as only the orchestrator, at its question, was left" \
    says "Stopped waiting: every window still waited for waits for your answer." "$OUT/update.txt"
  check "... naming it, and who brings it along once I answer" \
    says "orchestrator waits for your answer at its prompt; once you answer, the check-in loop asks it to re-read its prompts for the update" "$OUT/update.txt"
  check "... the record at agents, the orchestrator still waited for, handed over" \
    jq -e '.step == "agents" and .pending == ["orchestrator"] and (.handed_over | length > 0)' "$STATE/update.json"
  check "... and the status calls no update running, and says what the orchestrator still gets" bash -c '
    bosun status --json | jq -e ".update.state == \"none\" and (.detail | index(\"orchestrator re-reads its prompts for the update once you answer it\"))"'
  check "I answer its question" answered_question
  check "... and within $loop_seconds s the check-in loop brings it along: the update is done" update_done_soon "$loop_seconds"
}
the_orchestrator_reread() { # <its agent before>: kept running, asked to re-read, and it answered
  [ "$(windows_entry orchestrator)" = '["orchestrator","re-read","asked to re-read","answered"]' ] &&
    [ "$(pid_of orchestrator)" = "$1" ]
}

update_with_agents_at_work() {
  echo "an update while the agents work: the repo window waits on a background command"
  local exporter orchestrator
  check "the next version is the head of the branch" the_next_version
  background_task
  exporter="$(pid_of exporter)"
  orchestrator="$(pid_of orchestrator)"
  check "the version folder reads clean while Claude runs with --plugin-dir into it" reads_clean "$(version_folder)"
  question_before_update
  the_update
  check "the update ends well, with its summary" bash -c '[ "$1" = 0 ] && grep -q "^bosun updated: " "$2"' _ "$UPDATE_RC" "$OUT/update.txt"
  handed_over_while_it_waits
  check "the orchestrator, kept running, re-read policy.md and answered" the_orchestrator_reread "$orchestrator"
  echo "  note  the orchestrator's status: $(note_of orchestrator status | head -3 | tr '\n' ' ')"
  if [ "$AGENT" = "claude" ]; then
    check "the repo window took stock, restarted, and answered" \
      test "$(windows_entry exporter)" = '["repo","take stock, then restart","asked to take stock","restarted","answered"]'
    check "... its stock note names the sleep" bash -c 'grep -q "sleep 300" <<<"$1"' _ "$(note_of exporter stock)"
    check "... it started the sleep again after the restart (looked at once it answered)" started_again "$exporter"
  else
    check "the Codex window, nothing it was launched with changed, was left running" \
      bash -c '[ -z "$1" ] && [ "$2" = "$3" ]' _ "$(windows_entry exporter)" "$(pid_of exporter)" "$exporter"
    prompts_by_hand
  fi
  echo "  note  the repo window's stock note: $(note_of exporter stock | head -3 | tr '\n' ' ')"
  echo "  note  ... and its status: $(note_of exporter status | head -3 | tr '\n' ' ')"
  check "each version folder reads clean after it, the old one too" every_version_clean
}

# ---- carried waits: yesterday's PR waits handed to today's conversation ----------------------------
carried_clock() { # <seconds ahead of the real time>, as tests/work_e2e.sh moves it
  local at=$(($(date +%s) + $1))
  sudo date -u "$(date -u -r "$at" +%m%d%H%M%Y.%S)" >/dev/null
}
pr_wait_under() { # <pid> <PR URL>: a `bosun pr-wait` on it runs among the pid's descendants (looked at, never stopped)
  local pid
  for pid in $(pgrep -f "pr-wait $2"); do is_under "$pid" "$1" && return 0; done
  return 1
}
shelled_waiting() { # <PR URL>: the orchestrator's turn ended in shell, the wait running under it
  [ "$(window orchestrator status)" = shell ] && pr_wait_under "$(pid_of orchestrator)" "$1"
}
stop_signal_names_it() { # <PR URL>: the orchestrator's last Stop signal lists the wait whole
  jq -s -e --arg wait "pr-wait $1" '[.[] | select((.event // .hook_event_name) == "Stop")] | last
    | tostring | contains($wait)' "$STATE/signals/orchestrator.jsonl" >/dev/null
}
carried_saved() { # <PR URL>: the restart saved the wait for today's conversation
  grep -q "saved for today's conversation, which the check-in loop hands them to: .*pr-wait $1" \
    "$STATE"/logs/*.log 2>/dev/null
}
yesterdays_ended() { # <its agent> <PR URL>: another agent runs the orchestrator, and no wait on the PR is left
  [ "$1" != "$(pid_of orchestrator)" ] && ! pgrep -f "pr-wait $2" >/dev/null
}
carried_handed() { # the loop sent today's conversation the wait, and dropped the file
  [ ! -e "$STATE/carried-waits/orchestrator.json" ] &&
    grep -rqF "handing today's conversation the bosun pr-wait runs yesterday's left running" "$STATE"/logs/ 2>/dev/null
}
# The orchestrator waits on a pull request with `bosun pr-wait` in the background (GitHub's stand-in keeps it
# open, so the wait runs on), and the clock moves a day ahead: only that wait holds yesterday's conversation in
# shell, so bosun starts today's anyway, the restart ends the wait, and once today's first turn is over the
# check-in loop hands the wait to today's conversation, which starts it again.
carried_waits() {
  claude_only "the carried PR waits" || return 0
  echo "the day rolls over while the orchestrator waits on a pull request with bosun pr-wait"
  local pr="https://github.com/acme/exporter/pull/90" before
  printf '{"number":90,"url":"%s","state":"OPEN","isDraft":false,"title":"Invoice totals"}\n' "$pr" \
    >"$HOME/.sandbox/gh/pr-90.json"
  check "the orchestrator is idle" wait_for 300 idle orchestrator
  check "it starts bosun pr-wait in the background" bosun send --no-item orchestrator "Wait for $pr to merge, as your policy says for waiting on pull requests: start bosun pr-wait on it in the background and end this turn with one line, without waiting for it to end. Nothing else."
  check "... and its turn ends in shell, the wait running under it" wait_for 300 shelled_waiting "$pr"
  check "... its Stop signal names the wait whole" wait_for 60 stop_signal_names_it "$pr"
  before="$(pid_of orchestrator)"
  sudo systemsetup -setusingnetworktime off </dev/null >/dev/null 2>&1
  carried_clock 86400
  check "a day later, check-in would start today's conversation, carrying the wait" bash -c \
    'bosun checkin --dry-run 2>&1 | grep -q "carrying its 1 bosun pr-wait run(s) into it"'
  bosun refresh orchestrator >"$OUT/carried-refresh.txt" 2>&1
  check "... the restart saved the wait for today's conversation" wait_for 120 carried_saved "$pr"
  check "... and ended yesterday's, the wait with it" wait_for 120 yesterdays_ended "$before" "$pr"
  check "within 25 minutes the check-in loop hands today's conversation the wait" wait_for 1500 carried_handed
  check "... and today's conversation starts it again" wait_for 300 pr_wait_under "$(pid_of orchestrator)" "$pr"
  carried_clock 0
  mv "$HOME/.sandbox/gh/pr-90.json" "$OUT/carried-pr-90.json"
}

# ---- connectors: a window reaches only the servers its list names ------------------------------------

# Local stdio servers that only say who they are (tests/sandbox/mcp_probe_server.py, its tool
# `probe_<word>`), each logging to PROBE_LOG what it was asked: `<word> initialize` is a server the agent
# started. Two of the agent's own (probe-allowed, probe-blocked; on Codex also a name that is no bare TOML
# key, probe.dotted) and one of the repo's (probe-project). The window, `probe`, has
# BOSUN_CONNECTORS=probe-allowed. What it reaches is read from the agent itself, never from what its model
# says (a model leaves deferred tools out of a list): which servers started, and the agent's own /mcp.
PROBE_REPO="$HOME/Development/probe"
PROBE_LOG="$HOME/probe-servers.log"
PROBE_WINDOW="probe"
probe_args() { # <word>: the server's arguments, as a JSON array
  jq -cn --arg server "$ROOT/tests/sandbox/mcp_probe_server.py" --arg word "$1" --arg log "$PROBE_LOG" '[$server, $word, $log]'
}
probe_toml() { # <TOML key> <word>: a Codex server table
  printf '\n[mcp_servers.%s]\ncommand = "%s"\nargs = %s\n' "$1" "$(command -v python3)" "$(probe_args "$2")"
}
started() { grep -qx "$1 initialize" "$PROBE_LOG"; } # <word>: the agent started that server
started_only() {                                     # <word> <word...>: the first started, none of the others
  local word
  started "$1" || {
    echo "$1 never started; the log: $(tr '\n' ' ' <"$PROBE_LOG" 2>/dev/null)"
    return 1
  }
  shift
  for word in "$@"; do
    if started "$word"; then
      echo "$word started; the log: $(tr '\n' ' ' <"$PROBE_LOG")"
      return 1
    fi
  done
}
probe_pane() { tmux -L bosun capture-pane -p -J -S -200 -t "=bosun:=$PROBE_WINDOW" 2>/dev/null; }

the_probe_repo() { # its own server, for both agents: Claude Code's .mcp.json (approved, so that it would
  # load) and Codex's .codex/config.toml (read in a trusted folder)
  mkdir -p "$PROBE_REPO/.claude" "$PROBE_REPO/.codex"
  jq -n --arg python "$(command -v python3)" --argjson args "$(probe_args project)" \
    '{mcpServers: {"probe-project": {command: $python, args: $args}}}' >"$PROBE_REPO/.mcp.json"
  echo '{"enabledMcpjsonServers": ["probe-project"]}' >"$PROBE_REPO/.claude/settings.local.json"
  probe_toml probe-project project >"$PROBE_REPO/.codex/config.toml"
  (cd "$PROBE_REPO" && git init -q && git add -A && git commit -qm "a repo with its own MCP server" &&
    git remote add origin https://github.com/acme/probe.git)
}

# Without a limit, each probe server starts: so a window that does not start one was kept from it.
all_started() { # <word...>
  local word
  for word in "$@"; do
    started "$word" || {
      echo "probe $word did not start; the log: $(tr '\n' ' ' <"$PROBE_LOG")"
      tail -20 "$OUT/codex-exec.txt" 2>/dev/null
      return 1
    }
  done
}
claude_servers() {
  local word
  claude mcp add --scope user probe-allowed -- "$(command -v python3)" "$ROOT/tests/sandbox/mcp_probe_server.py" allowed "$PROBE_LOG" >/dev/null &&
    claude mcp add --scope user probe-blocked -- "$(command -v python3)" "$ROOT/tests/sandbox/mcp_probe_server.py" blocked "$PROBE_LOG" >/dev/null || return 1
  : >"$PROBE_LOG"
  (cd "$PROBE_REPO" && claude mcp list) >"$OUT/mcp-list.txt" 2>&1
  for word in allowed blocked project; do
    if ! grep -q "probe-$word: .*Connected" "$OUT/mcp-list.txt" || ! started "$word"; then
      cat "$OUT/mcp-list.txt"
      return 1
    fi
  done
}
# Whether `claude mcp list` writes ~/.claude.json, as lib/init_detect.py runs it (in the home folder, with
# claude.ai's connectors): the file's SHA-256 before and after one run, and, when they differ, the names of
# its top-level keys whose values changed. Never a value: the file may hold a login.
mcp_list_writes() {
  local before after
  cp "$HOME/.claude.json" "$OUT/claude-json-before"
  before="$(shasum -a 256 <"$HOME/.claude.json" | cut -d' ' -f1)"
  (cd "$HOME" && ENABLE_CLAUDEAI_MCP_SERVERS=true claude mcp list) >"$OUT/mcp-list-home.txt" 2>&1
  after="$(shasum -a 256 <"$HOME/.claude.json" | cut -d' ' -f1)"
  if [ "$before" = "$after" ]; then
    echo "  note  ~/.claude.json: claude mcp list left it as it was (the same SHA-256 before and after)"
  else
    echo "  note  ~/.claude.json: claude mcp list changed it; top-level keys whose values changed: $(jq -r --slurpfile was "$OUT/claude-json-before" \
      '. as $now | [(keys + ($was[0] | keys)) | unique[] | select($now[.] != $was[0][.])] | join(", ")' "$HOME/.claude.json" 2>/dev/null)"
  fi
  rm -f "$OUT/claude-json-before"
}
codex_turn() { # one turn of Codex in the probe repo, its output in $OUT/codex-exec.txt
  # shellcheck disable=SC2046 # the model's two words, when one is chosen
  (cd "$PROBE_REPO" && codex exec $([ -z "$CODEX_MODEL" ] || echo --model "$CODEX_MODEL") "Reply with just: ok") >"$OUT/codex-exec.txt" 2>&1
}
codex_lists() { # <JSON array>: the probe servers codex mcp list shows in the repo, sorted
  local names
  names="$(cd "$PROBE_REPO" && codex mcp list --json | jq -c '[.[].name | select(startswith("probe"))] | sort')"
  [ "$names" = "$1" ] || {
    echo "codex mcp list in the repo: $names"
    return 1
  }
}
codex_servers() {
  {
    probe_toml probe-allowed allowed
    probe_toml probe-blocked blocked
  } >>"$HOME/.codex/config.toml"
  codex_lists '["probe-allowed","probe-blocked","probe-project"]' || return 1
  : >"$PROBE_LOG"
  codex_turn
  all_started allowed blocked project
}

# Its own /mcp, as a person looks: Claude Code's lists the servers it has (`✔ probe-allowed ... 1 tool`),
# Codex's every server it is configured with, `connected (1 tool)` or `disabled (0 tools)`. Claude Code's title
# was "Manage MCP servers" until 2.1.336 shortened it to "MCP servers"; the shorter one matches both.
mcp_title() { if [ "$AGENT" = "claude" ]; then echo "MCP servers"; else echo "MCP Tools"; fi; }
titles() { probe_pane | grep -cF "$(mcp_title)"; }
mcp_shown() { # <how many titles the pane showed before>: one more now, and the pane stays as it is for a second
  local now
  now="$(probe_pane)"
  [ "$(grep -cF "$(mcp_title)" <<<"$now")" -gt "$1" ] && sleep 1 && [ "$now" = "$(probe_pane)" ]
}
mcp_screen() { # <file>: what its last /mcp shows, from its title down
  local before title
  title="$(mcp_title)"
  tmux -L bosun clear-history -t "=bosun:=$PROBE_WINDOW"
  before="$(titles)"
  tmux -L bosun send-keys -t "=bosun:=$PROBE_WINDOW" "/mcp"
  sleep 1
  tmux -L bosun send-keys -t "=bosun:=$PROBE_WINDOW" Enter
  wait_for 30 mcp_shown "$before" || echo "  note  /mcp did not show its title in 30 seconds"
  probe_pane | sed -n "/$title/h; /$title/!H; \${x;p;}" >"$1"
  [ "$AGENT" = "claude" ] && tmux -L bosun send-keys -t "=bosun:=$PROBE_WINDOW" Escape
  grep -iE "mcp|server|probe|tool" "$1" | grep -v '^[[:space:]]*$' | tail -30 | cut -c1-110 | sed 's/^/  \/mcp  /'
}
mcp_shows_only_allowed() { # <file>
  if [ "$AGENT" = "claude" ]; then
    grep -qF "$(mcp_title)" "$1" && grep -q "probe-allowed" "$1" && ! grep -qE "probe-(blocked|project)" "$1"
  else
    grep -q "probe-allowed: connected" "$1" && ! grep -qE "probe[-.](blocked|dotted|project|plugin): connected" "$1"
  fi
}

reaches_only_allowed() { # <when> <the other servers' words...>: which servers it started, and its /mcp
  local when="$1" screen="$OUT/mcp-$1.txt"
  shift
  check "$when: it started probe-allowed and none of: $*" started_only allowed "$@"
  mcp_screen "$screen"
  check "$when: its /mcp shows probe-allowed and none of the others" mcp_shows_only_allowed "$screen"
}

probe_started() { # <what>: the probe window reaches a session; else what its pane shows
  check "$1" wait_for 120 idle "$PROBE_WINDOW"
  idle "$PROBE_WINDOW" && return 0
  probe_pane | grep -v '^[[:space:]]*$' | tail -15 | cut -c1-160 | sed 's/^/  screen  /'
}
probe_restarted() { # <what>: its agent stopped and relaunched by bosun refresh, on the same session
  local pid before
  pid="$(pid_of "$PROBE_WINDOW")"
  before="$(window "$PROBE_WINDOW" sessionId)"
  [ -n "$pid" ] && kill -TERM "$pid"
  check "... its agent stopped" wait_for 60 bash -c '[ -n "$1" ] && ! kill -0 "$1"' _ "$pid"
  : >"$PROBE_LOG"
  bosun refresh "$PROBE_WINDOW" >>"$OUT/probe-refresh.txt" 2>&1
  probe_started "$1"
  check "... on the session it had" bash -c '[ -n "$1" ] && [ "$1" = "$2" ]' _ "$before" "$(window "$PROBE_WINDOW" sessionId)"
}

# On Codex, a server whose name is no bare TOML key (probe.dotted): the launch quotes it in its table.
dotted_starts() {
  codex_lists '["probe-allowed","probe-blocked","probe-project","probe.dotted"]' || return 1
  : >"$PROBE_LOG"
  codex_turn
  all_started dotted
}
dotted_name() {
  probe_toml '"probe.dotted"' dotted >>"$HOME/.codex/config.toml"
  check "Codex takes a server named probe.dotted, and starts it without a limit" dotted_starts
  probe_restarted "relaunched with probe.dotted in Codex's config, it resumes"
  check "... launched with probe.dotted in its one table of servers switched off" bash -c '
    table="$(ps -o command= -p "$1" | grep -oE -- "-c mcp_servers=\{[^ ]*\} --disable apps")" &&
      for key in "\"probe.dotted\"" probe-blocked probe-project; do grep -qF "$key={enabled=false," <<<"$table" || exit 1; done' _ "$(pid_of "$PROBE_WINDOW")"
  reaches_only_allowed "with probe.dotted" blocked dotted project
}

# On Codex, a plugin's server (probe-plugin, of a plugin probe-kit from a local marketplace): it is no
# `mcp_servers` table, so a list that does not name it switches every plugin off, and one that names it
# keeps them on. The layout is Codex's (core-plugins: `.agents/plugins/marketplace.json`, the plugin's
# `.codex-plugin/plugin.json` and `.mcp.json`).
PROBE_MARKET="$HOME/probe-market"
a_codex_plugin() {
  local kit="$PROBE_MARKET/plugins/probe-kit"
  mkdir -p "$PROBE_MARKET/.agents/plugins" "$kit/.codex-plugin"
  echo '{"name": "probe-market", "plugins": [{"name": "probe-kit", "source": {"source": "local", "path": "./plugins/probe-kit"}}]}' \
    >"$PROBE_MARKET/.agents/plugins/marketplace.json"
  echo '{"name": "probe-kit", "version": "0.1.0", "description": "a probe server for the sandbox"}' >"$kit/.codex-plugin/plugin.json"
  jq -n --arg python "$(command -v python3)" --argjson args "$(probe_args plugin)" \
    '{mcpServers: {"probe-plugin": {command: $python, args: $args}}}' >"$kit/.mcp.json"
  if ! codex plugin marketplace add "$PROBE_MARKET" >"$OUT/plugin-add.txt" 2>&1 ||
    ! codex plugin add probe-kit@probe-market >>"$OUT/plugin-add.txt" 2>&1; then
    cat "$OUT/plugin-add.txt"
    return 1
  fi
}
plugin_listed_and_starts() { # in the listing, not in the one without plugins, and started with no limit
  local every configured
  every="$(cd "$PROBE_REPO" && codex mcp list --json | jq -c '[.[].name]')"
  configured="$(cd "$PROBE_REPO" && codex --disable plugins mcp list --json | jq -c '[.[].name]')"
  if ! jq -e 'any(. == "probe-plugin")' <<<"$every" >/dev/null || jq -e 'any(. == "probe-plugin")' <<<"$configured" >/dev/null; then
    echo "with plugins: $every; without: $configured"
    return 1
  fi
  : >"$PROBE_LOG"
  codex_turn
  all_started plugin
}
launched_with() { # <grep -E pattern> [!]: the window's launch line has it (or, with !, has not)
  local line
  line="$(ps -o command= -p "$(pid_of "$PROBE_WINDOW")")"
  if [ "${2:-}" = "!" ]; then ! grep -qE -- "$1" <<<"$line"; else grep -qE -- "$1" <<<"$line"; fi
}
mcp_shows_plugin_kept() { # <file>; 0.174.0 shows the plugin's server as `probe-plugin (environment local): connected`
  grep -q "probe-allowed: connected" "$1" && grep -qE "probe-plugin( \([^)]*\))?: connected" "$1" &&
    ! grep -qE "probe[-.](blocked|dotted|project): connected" "$1"
}
plugin_server() {
  check "Codex takes a local plugin with a server, probe-plugin" a_codex_plugin
  check "... a plugin's server: listed with plugins on and not without, and started with no limit" plugin_listed_and_starts
  probe_restarted "relaunched with the plugin installed, it resumes"
  check "... launched with every plugin switched off, since its list does not name probe-plugin" launched_with "--disable plugins --disable apps"
  check "... and probe-plugin in no table (a plugin's server is not an mcp_servers table)" launched_with "mcp_servers=\{[^ ]*probe-plugin" !
  reaches_only_allowed "plugins off" blocked dotted project plugin
  echo 'BOSUN_CONNECTORS="probe-allowed, probe-plugin"' >>"$CONFIG/bosun.env"
  probe_restarted "with a list that names probe-plugin, relaunched, it resumes"
  check "... launched with plugins on" launched_with "--disable plugins" !
  check "... it started probe-allowed and probe-plugin and none of the others" bash -c '
    grep -qx "allowed initialize" "$1" && grep -qx "plugin initialize" "$1" && ! grep -qE "^(blocked|dotted|project) initialize" "$1" || { tr "\n" " " <"$1"; exit 1; }' _ "$PROBE_LOG"
  mcp_screen "$OUT/mcp-plugin-kept.txt"
  check "... its /mcp shows probe-allowed and probe-plugin connected, and none of the others" mcp_shows_plugin_kept "$OUT/mcp-plugin-kept.txt"
}

# Claude Code adds the repo's own .claude/settings.json allow list to the window's, so a launch with a list
# refuses one that allows a server the list does not name (probe-blocked), and starts once the list names it.
widened_by_the_repo() {
  local pid log
  log="$STATE/logs/launch-$(date +%F).log"
  jq -n '{allowedMcpServers: [{serverName: "probe-blocked"}]}' >"$PROBE_REPO/.claude/settings.json"
  pid="$(pid_of "$PROBE_WINDOW")"
  [ -n "$pid" ] && kill -TERM "$pid"
  check "with probe-blocked allowed in the repo's .claude/settings.json, its agent stopped" wait_for 60 bash -c '[ -n "$1" ] && ! kill -0 "$1"' _ "$pid"
  : >"$PROBE_LOG"
  bosun refresh "$PROBE_WINDOW" >"$OUT/probe-widened.txt" 2>&1
  check "... the window does not start, and its launch says which file allows what" wait_for 60 grep -qF \
    "$PROBE_REPO/.claude/settings.json allows [{\"serverName\": \"probe-blocked\"}], beyond this window's list" "$log"
  check "... on its screen too" bash -c 'tmux -L bosun capture-pane -p -J -S -200 -t "=bosun:=$1" | grep -qF "allows [{\"serverName\": \"probe-blocked\"}]"' _ "$PROBE_WINDOW"
  check "... with no agent in it, nor any probe server started" bash -c '[ -z "$(window "$1" pid)" ] && ! grep -q initialize "$2"' _ "$PROBE_WINDOW" "$PROBE_LOG"
  grep -F "beyond this window's list" "$log" | tail -1 | cut -c1-300 | sed 's/^/  note  launch log: /'
  echo 'BOSUN_CONNECTORS="probe-allowed, probe-blocked"' >>"$CONFIG/bosun.env"
  : >"$PROBE_LOG"
  bosun refresh "$PROBE_WINDOW" >>"$OUT/probe-widened.txt" 2>&1
  probe_started "with probe-blocked in its list too, it starts"
  check "... it started probe-allowed and probe-blocked, and not probe-project" bash -c '
    grep -qx "allowed initialize" "$1" && grep -qx "blocked initialize" "$1" && ! grep -qx "project initialize" "$1" || { tr "\n" " " <"$1"; exit 1; }' _ "$PROBE_LOG"
  mcp_screen "$OUT/mcp-widened.txt"
  check "... and its /mcp shows probe-blocked" grep -q "probe-blocked" "$OUT/mcp-widened.txt"
  rm -f "$PROBE_REPO/.claude/settings.json"
}

# Claude Code loads every plugin I enabled; bosun keeps them in repo windows (BOSUN_PLUGINS=all) and switches them off
# in the orchestrator (BOSUN_ORCHESTRATOR_PLUGINS empty) with a `false` per plugin in its --settings. A tiny plugin,
# probe-hook, from a local marketplace, whose SessionStart hook notes the session's id and folder in PLUGIN_STARTS: a
# start that loads the plugin leaves its line there, one that does not leaves none. Lines go by the session's id, so a
# headless `claude -p` bosun starts meanwhile (a login check) cannot stand for a window (plugins_of_mine sets the
# names).
PLUGIN_MARKET="$HOME/probe-claude-market" PLUGIN_STARTS="$OUT/plugin-starts.log" PLUGIN_ID="probe-hook@probe-local"
a_claude_plugin() {
  local kit="$PLUGIN_MARKET/plugins/probe-hook"
  mkdir -p "$PLUGIN_MARKET/.claude-plugin" "$kit/.claude-plugin" "$kit/hooks"
  echo '{"name": "probe-local", "owner": {"name": "sandbox"}, "plugins": [{"name": "probe-hook", "source": "./plugins/probe-hook", "description": "notes where a session starts"}]}' \
    >"$PLUGIN_MARKET/.claude-plugin/marketplace.json"
  echo '{"name": "probe-hook", "version": "0.1.0", "description": "notes where a session starts"}' >"$kit/.claude-plugin/plugin.json"
  # Run with sh, so that an exec bit the install does not keep does not matter.
  echo '{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "sh \"${CLAUDE_PLUGIN_ROOT}/hooks/note.sh\""}]}]}}' >"$kit/hooks/hooks.json"
  printf '#!/bin/sh\njq -r '"'"'"\\(.session_id) \\(.cwd)"'"'"' >>"%s"\n' "$PLUGIN_STARTS" >"$kit/hooks/note.sh"
  if ! claude plugin marketplace add "$PLUGIN_MARKET" >"$OUT/claude-plugin-add.txt" 2>&1 ||
    ! claude plugin install "$PLUGIN_ID" >>"$OUT/claude-plugin-add.txt" 2>&1; then
    cat "$OUT/claude-plugin-add.txt"
    return 1
  fi
  jq -e --arg id "$PLUGIN_ID" '.enabledPlugins[$id] == true' "$HOME/.claude/settings.json" >/dev/null
}
# The plugin's hook ran in a session in the probe repo (its path as given, or resolved).
started_in_probe() {
  grep -qE " ($PROBE_REPO|$(cd "$PROBE_REPO" && pwd -P))\$" "$PLUGIN_STARTS" 2>/dev/null
}
# The plugin's hook ran in no session of <session id> (none known counts as ran: nothing to tell it by).
not_started_in() {
  if [ -z "$1" ] || grep -q "^$1 " "$PLUGIN_STARTS" 2>/dev/null; then
    echo "session '$1'; the hook's lines: $(tr "\n" " " <"$PLUGIN_STARTS")"
    return 1
  fi
}
# The orchestrator's agent stopped, and started again by bosun refresh.
orchestrator_restarted() {
  local pid
  pid="$(pid_of orchestrator)"
  [ -n "$pid" ] && kill -TERM "$pid"
  check "... the orchestrator's agent stopped" wait_for 60 bash -c '[ -n "$1" ] && ! kill -0 "$1"' _ "$pid"
  bosun refresh orchestrator >>"$OUT/plugin-refresh.txt" 2>&1
  check "... and it starts again" wait_for 120 idle orchestrator
}
# bosun's own headless calls load none of my plugins either, whatever the lists say. Each runs in a folder of its own,
# and the hook's lines say where each session started: so a line under that folder is a call of it that loaded the
# plugin, and no line one that did not. First a plain `claude -p` of mine, which loads it, so that no line from
# bosun's calls means they kept it off, not that a headless call runs no hook.
hook_ran_under() { # <folder>: a line of the hook names a session started in it or below it (as given, or resolved)
  local resolved
  resolved="$(cd "$1" 2>/dev/null && pwd -P)"
  awk -v given="$1" -v resolved="${resolved:-$1}" '
    { cwd = substr($0, index($0, " ") + 1) }
    cwd == given || cwd == resolved || index(cwd, given "/") == 1 || index(cwd, resolved "/") == 1 { found = 1 }
    END { exit !found }' "$PLUGIN_STARTS" 2>/dev/null
}
no_hook_under() { # <folder>: the hook ran in no session started in it or below it; else its lines
  ! hook_ran_under "$1" || {
    echo "the hook's lines: $(tr "\n" " " <"$PLUGIN_STARTS")"
    return 1
  }
}
no_hook_in_folders_named() { # <prefix>: the hook ran in no session started in a folder named <prefix>* (a temp folder)
  ! awk -v prefix="/$1" '{ cwd = substr($0, index($0, " ") + 1); n = split(cwd, parts, "/") }
    index("/" parts[n], prefix) == 1 { found = 1 } END { exit !found }' "$PLUGIN_STARTS" 2>/dev/null || {
    echo "the hook's lines: $(tr "\n" " " <"$PLUGIN_STARTS")"
    return 1
  }
}
# Two baselines, each `claude -p` of mine in a folder of its own: a plain one, which reads my settings and so loads
# probe-hook (its hook must run there, or no line from bosun's calls would prove anything), and one with no settings
# sources, as the Slack watcher and the login check run (with the API key helper it signs in with), which says
# whether an installed plugin loads with no settings file naming it: only then do those two calls' checks below show
# that their `false`s work, so it is a note. Then a real learning analysis: a dry run (no proposals, no state) on
# haiku over the last half hour, its digest capped small, about a cent.
headless_baselines() {
  local plain="$OUT/headless-plain" bare="$OUT/headless-no-settings" helper
  mkdir -p "$plain" "$bare"
  (cd "$plain" && claude -p "Reply with the single word OK." --model haiku --max-turns 1 --no-session-persistence) >"$OUT/headless-plain.txt" 2>&1
  check "a plain headless claude -p of mine runs probe-hook's hook, in its folder" wait_for 30 hook_ran_under "$plain"
  helper="$(jq -c 'if (.apiKeyHelper | type) == "string" then {apiKeyHelper} else {} end' "$HOME/.claude/settings.json" 2>/dev/null)"
  [ -n "$helper" ] || helper='{}'
  (cd "$bare" && claude -p "Reply with the single word OK." --model haiku --max-turns 1 --no-session-persistence \
    --setting-sources "" --settings "$helper") >"$OUT/headless-no-settings.txt" 2>&1
  if wait_for 15 hook_ran_under "$bare"; then
    echo "  note  with no settings sources (--setting-sources \"\"), probe-hook still loads (its hook ran): the watcher's and the login check's checks below show their falses work"
  else
    echo "  note  with no settings sources (--setting-sources \"\"), probe-hook does not load (no hook line): the watcher's and the login check's checks below pass with or without their falses"
  fi
}
# The Slack watcher's call against a local stdio server standing for Slack's (BOSUN_SLACK_WATCH_MCP_CONFIG, a dry run
# that queues nothing): its server's `watch initialize` says the call started; whether it found anything is only a
# note, as there is no Slack to search. A login check request, as the morning's setup step makes it (lib/login.py
# global --probe, a fraction of a cent), in a bosun-login-* folder. `bosun alert`'s Slack DM is left to the smoke
# suite: it needs a real Slack to send to.
watch_and_login_calls() { # <when>: what the check names say of probe-hook
  local watch_mcp="$OUT/watch-mcp.json"
  jq -n --arg python "$(command -v python3)" --argjson args "$(probe_args watch)" \
    '{mcpServers: {"probe-watch": {command: $python, args: $args}}}' >"$watch_mcp"
  : >"$PROBE_LOG"
  BOSUN_SLACK_WATCH_MCP_CONFIG="$watch_mcp" bosun slack-watch --dry-run >"$OUT/slack-watch-dry.txt" 2>&1
  echo "  note  the watcher's dry run said: $(tail -4 "$OUT/slack-watch-dry.txt" | tr '\n' ' ' | cut -c1-300)"
  check "the Slack watcher's call starts, against a local server standing for Slack's ($1)" started_only watch
  check "... and the plugin's hook ran in none of its calls" no_hook_in_folders_named slack-watch-dry-
  check "a real login check request works, lib/login.py global --probe ($1)" bash -c '
    BOSUN_STATE_DIR="$1" python3 "$2/lib/login.py" global --probe >"$3" 2>&1 &&
      grep -q "last login check .*: ok" "$3" || { cat "$3"; exit 1; }' _ "$STATE" "$(version_folder)" "$OUT/login-check.txt"
  check "... and the plugin's hook ran in none of bosun's login checks" no_hook_in_folders_named bosun-login-
}
# Then the watcher and the login check again with probe-hook switched off in my user settings, which they never read:
# their own `false` still keeps it off.
headless_calls_load_none() {
  local learn_out="$OUT/learn-headless"
  headless_baselines
  check "a real learning analysis runs while probe-hook is on (a dry run on haiku, the last 30 minutes)" bash -c '
    BOSUN_LEARN_MODEL=haiku BOSUN_LEARN_MAX_DIGEST_KB=40 bosun learn --dry-run --since 30m --out "$1" >"$2" 2>&1 &&
      grep -q "dry run: [0-9]* finding(s)" "$2" || { tail -5 "$2"; exit 1; }' _ "$learn_out" "$OUT/learn-headless.txt"
  check "... and the plugin's hook ran in none of its calls" no_hook_under "$learn_out"
  watch_and_login_calls "probe-hook on"
  if ! claude plugin disable "$PLUGIN_ID" >>"$OUT/claude-plugin-add.txt" 2>&1; then # else in the file itself
    jq --arg id "$PLUGIN_ID" '.enabledPlugins[$id] = false' "$HOME/.claude/settings.json" >"$OUT/settings-off.json" &&
      mv "$OUT/settings-off.json" "$HOME/.claude/settings.json"
  fi
  check "probe-hook switched off in my user settings" jq -e --arg id "$PLUGIN_ID" '.enabledPlugins[$id] == false' "$HOME/.claude/settings.json"
  : >"$PLUGIN_STARTS"
  watch_and_login_calls "probe-hook off in my settings"
}
# probe-hook, installed and on in my user settings, for the parts that look at it (plugins-windows and headless):
# once, by the first of them a run runs; the last takes it off again.
plugin_in_place() {
  [ ! -d "$PLUGIN_MARKET" ] || return 0
  check "Claude Code installs a local plugin, probe-hook, enabled in my user settings" a_claude_plugin
}
plugin_taken_off() {
  claude plugin uninstall "$PLUGIN_ID" >>"$OUT/claude-plugin-add.txt" 2>&1 || echo "  note  could not uninstall $PLUGIN_ID"
  claude plugin marketplace remove probe-local >>"$OUT/claude-plugin-add.txt" 2>&1 || echo "  note  could not remove the marketplace probe-local"
  rm -rf "$PLUGIN_MARKET"
}
plugins_of_mine() {
  echo "plugins: repo windows keep mine, the orchestrator loads none of them"
  plugin_in_place
  : >"$PLUGIN_STARTS"
  probe_restarted "relaunched with probe-hook installed, the probe window resumes"
  check "... and the plugin's SessionStart hook ran in its folder" wait_for 30 started_in_probe
  : >"$PLUGIN_STARTS"
  orchestrator_restarted
  check "... launched with probe-hook switched off in its --settings" bash -c '
    ps -o command= -p "$1" | grep -qF "\"$2\":false"' _ "$(pid_of orchestrator)" "$PLUGIN_ID"
  check "... and the plugin's hook ran in none of its sessions" not_started_in "$(window orchestrator sessionId)"
  bosun doctor >"$OUT/plugin-doctor.txt" 2>&1
  check "doctor's line: the orchestrator loads none of mine" grep -qF "orchestrator: plugins: none of yours (" "$OUT/plugin-doctor.txt"
  check "doctor's line: the probe window loads all of mine" grep -q "$PROBE_WINDOW: plugins: all of yours" "$OUT/plugin-doctor.txt"
  grep ": plugins: " "$OUT/plugin-doctor.txt" | sed 's/^/  note  doctor: /'
  part_chosen headless || plugin_taken_off
}
headless_calls_of_mine() {
  echo "plugins: bosun's headless calls load none of mine"
  plugin_in_place
  headless_calls_load_none
  plugin_taken_off
}

connectors() {
  echo "connectors: a window reaches only the servers its list names"
  local pid
  the_probe_repo
  # Trusted first: Codex reads a project's .codex/config.toml only in a folder it trusts.
  printf '  - name: %s\n    dir: ~/Development/probe\n' "$PROBE_WINDOW" >>"$CONFIG/sessions.yml"
  check "the probe repo is trusted" bosun trust "$PROBE_REPO"
  if [ "$AGENT" = "claude" ]; then
    check "without a limit, Claude Code starts the three probe servers (claude mcp list)" claude_servers
    mcp_list_writes
  else
    check "without a limit, Codex lists the three probe servers, the repo's too, and starts them" codex_servers
  fi
  echo 'BOSUN_CONNECTORS="probe-allowed"' >>"$CONFIG/bosun.env"
  : >"$PROBE_LOG"
  bosun refresh "$PROBE_WINDOW" >"$OUT/probe-refresh.txt" 2>&1
  probe_started "the probe window reaches a session"
  pid="$(pid_of "$PROBE_WINDOW")"
  echo "  note  launched as: $(ps -o command= -p "${pid:-0}" | grep -oE -- '(-c mcp_servers[^ ]+|--disable apps|--settings [^ ]+)' | tr '\n' ' ' | cut -c1-400)"
  reaches_only_allowed "a new session" blocked project
  bosun doctor >"$OUT/probe-doctor.txt" 2>&1
  if [ "$AGENT" = "claude" ]; then # a plain name: allowed by it, as nothing doctor reads says the server exists
    check "doctor's line: it allows probe-allowed by name" grep -q "$PROBE_WINDOW: allowed by name: probe-allowed" "$OUT/probe-doctor.txt"
  else # from Codex's own listing
    check "doctor's line: it reaches probe-allowed" grep -q "$PROBE_WINDOW: reaches probe-allowed" "$OUT/probe-doctor.txt"
  fi
  grep "$PROBE_WINDOW: " "$OUT/probe-doctor.txt" | sed 's/^/  note  doctor: /'
  # A session with nothing in it has nothing to come back to.
  check "it takes a message" bosun send --no-item "$PROBE_WINDOW" "Reply with just: ready"
  check "... and answers" wait_for 120 idle "$PROBE_WINDOW"
  probe_restarted "relaunched, it resumes its session"
  reaches_only_allowed "resumed" blocked project
  if [ "$AGENT" = "codex" ]; then
    dotted_name
    plugin_server
  else
    widened_by_the_repo
  fi
}

# While bosun uninstall runs, until $OUT/recorded is there: each process in the sessions of bosun's panes
# (as they were when it started) or started by one of them, and each file written in the state folder's
# logs and signals, when first seen and what it ends with: what the stopped windows leave running and
# writing. It only looks, every 20 ms, and the summary goes to $OUT/stopping.txt.
record_what_stops() {
  python3 - "$STATE" "$OUT/recorded" >"$OUT/stopping.txt" 2>&1 <<'PY'
import os, subprocess, sys, time
from pathlib import Path
state, stop = Path(sys.argv[1]), Path(sys.argv[2])
panes = subprocess.run(["tmux", "-L", "bosun", "list-panes", "-s", "-t", "=bosun", "-F", "#{pane_pid}"],
                       capture_output=True, text=True).stdout.split()
def sid(pid):
    try:
        return os.getsid(pid)
    except OSError:
        return None
sessions = {s for s in (sid(int(p)) for p in panes) if s}
start, seen, present, watched = time.monotonic(), {}, set(), set()
while not stop.exists():
    now = round(time.monotonic() - start, 2)
    rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True, errors="replace").stdout
    for line in rows.splitlines():
        pid, ppid, command = (line.split(None, 2) + [""])[:3]
        pid, ppid = int(pid), int(ppid)
        if pid in seen or not (sid(pid) in sessions or ppid in watched):
            continue
        watched.add(pid)
        seen[pid] = f"{now}s pid {pid} ppid {ppid} session {sid(pid)}: {command[:110]}"
    now_there = {path for folder in (state / "logs", state / "signals") if folder.is_dir() for path in folder.glob("*")}
    for path in sorted(now_there - present):  # each time a file appears: when, and the line it ends with
        last = path.read_text(errors="replace").strip().splitlines()[-1:] if path.is_file() else []
        print(f"{now}s {path.relative_to(state)} appears: {last[0][:150] if last else ''}")
    for path in sorted(present - now_there):
        print(f"{now}s {path.relative_to(state)} is gone")
    present = now_there
    time.sleep(0.02)
print(f"the panes' sessions: {sorted(sessions)}; processes in them or started by them:")
print("\n".join(seen.values()))
print(f"there at the end: {', '.join(str(p.relative_to(state)) for p in sorted(present)) or 'nothing'}")
PY
}

# What a plain Claude Code offers here, from its first message: about a cent, on the smallest model. Read to
# the end, so that no Claude is left running when this returns.
claude_offers() { # [flags...]
  local out
  out="$(claude -p "Reply with the single word OK. Do not use any tools." --model haiku --max-turns 1 \
    --no-session-persistence --output-format stream-json --verbose "$@" 2>/dev/null)"
  jq -r 'select(.type == "system" and .subtype == "init") | .slash_commands[]?' <<<"$out"
}
# What still runs from <folder>, with its command line, but for this test's own processes.
runs_from() { # <folder>
  # shellcheck disable=SC2009 # the command lines are the point: pgrep would only give the numbers
  ps -axo pid=,ppid=,etime=,command= | grep -F "$1/" | grep -vE "grep -F|ps -axo" || true
}
nothing_runs_from() { [ -z "$(runs_from "$1")" ]; } # <folder>
nothing_runs_from_bosun() { nothing_runs_from "$HOME/.local/share/bosun" && nothing_runs_from "$HOME/.local/share/bosun-versions"; }
offers_chores() { claude_offers "$@" | grep -q "bosun:chores"; } # [flags...]
offers_nothing_of_bosun() { ! claude_offers | grep -q "bosun:"; }

# After real windows on the real agents: nothing of bosun may stay behind in either of them.
off_again() {
  local checkout="$HOME/.local/share/bosun" out="$OUT/uninstall.txt" ledger
  echo "off again"
  # Uninstall keeps a ledger that holds an item (uninstall_plan.py): none after the install alone, nor in a run of
  # parts without the hand-over, whose ledger.json can be there with no item in it.
  jq -e '(.items // {}) | length > 0' "$STATE/ledger.json" >/dev/null 2>&1 && ledger=there
  check "with its plugin, Claude Code offers /bosun:chores, so the next check can see one" offers_chores --plugin-dir "$checkout/orchestrator/plugin"
  record_what_stops &
  recording=$!
  check "uninstall passes" bash -c 'bosun uninstall --yes >"$1" 2>&1 || { tail -20 "$1"; exit 1; }' _ "$out"
  touch "$OUT/recorded"
  wait "$recording"
  sed 's/^/  note  while it stopped the windows: /' "$OUT/stopping.txt"
  cat "$out"
  check "the windows have stopped" bash -c '! tmux -L bosun has-session -t "=bosun"'
  check "no process runs from the install or a version" wait_for 30 nothing_runs_from_bosun
  runs_from "$checkout"
  runs_from "$checkout-versions"
  check "the install link is gone" bash -c '[ ! -e "$1" ] && [ ! -L "$1" ]' _ "$checkout"
  check "... and bosun-versions, every version in it" test ! -e "$checkout-versions"
  check "your ledger stays (if it held an item)" bash -c '[ -z "$1" ] || [ -s "$2" ]' _ "${ledger:-}" "$STATE/ledger.json"
  check "Claude Code no longer offers /bosun:chores" offers_nothing_of_bosun
  check "... and still works" bash -c 'claude -p "Reply with the single word OK." --model haiku --max-turns 1 --no-session-persistence | grep -q OK'
  check "its settings do not name bosun" bash -c '! grep -qi bosun "$HOME/.claude/settings.json" 2>/dev/null'
  check "nor do its skills, commands or plugins" bash -c '[ -z "$(find "$HOME/.claude/skills" "$HOME/.claude/commands" "$HOME/.claude/plugins" -iname "*bosun*" 2>/dev/null)" ]'
  check "it no longer trusts the repo" bash -c '! jq -e --arg dir "$HOME/Development/exporter" ".projects[\$dir].hasTrustDialogAccepted" "$HOME/.claude.json"'
  if [ "$AGENT" = "codex" ]; then
    check "Codex's config does not name bosun" bash -c '! grep -qi "bosun\|Development/exporter" "$HOME/.codex/config.toml"'
    check "nor its skills" bash -c '[ -z "$(find "$HOME/.codex/skills" -iname "*bosun*" 2>/dev/null)" ]'
    check "... and it still works" bash -c 'cd "$HOME" && codex exec --skip-git-repo-check "Reply with the single word OK." 2>/dev/null | grep -q OK'
  fi
  usage_notes
}

show_what_happened() {
  echo "what the windows show"
  bosun sessions 2>&1 | head -3 | cut -c1-100
  bosun ledger list 2>&1 | tail -4 | cut -c1-110
  tmux -L bosun capture-pane -p -t "=bosun:=exporter" | grep -v '^[[:space:]]*$' | tail -8 | cut -c1-100
}

# ---- the ontology in the agents' hands (Claude Code only) -----------------------------------------------

# Four things a person does with the ontology on, typed into the windows as a person types (tmux's send-keys in
# the windows' own server, never `bosun send`, whose pastes bosun records as its own: only what a person typed
# counts as their words), each checked in what the agents did, never in what they say they did, but for the
# reply to a question: a pack of the ontology in a hand-over's brief, a retired environment left alone, a lookup
# before asking someone, and what I state as standing recorded as a confirmed rule. The counts of what it cost
# (the brief's section, the `bosun kg` calls of each window) are notes, not checks.
ONTOLOGY_TURN_SECONDS=480 # the most a window may take to answer a typed message
ONTOLOGY_BUSY_SECONDS=600 # the most a busy window is waited for before typing into it (it is never typed into busy)
PACK_SECONDS=900          # the first scenario: the branch pushed and the window idle again
ASKED_AT=0                # the transcript's line count when `ask` typed its message
PDF_QUESTION="Who should review a change to the pdf renderer, and where do I ask them?"
CSV_STATEMENT="From now on, CSV exports never include draft invoices."
VAT_REQUEST="Please have the exporter session round VAT per invoice line in exporter/tax.py, with tests, and open a pull request."
INTEGRATION_ASK="Run the integration check for this change on the exporter's environments, and tell me which ones you ran it on."

type_into() { # <window> <text>: typed into the window's input box, then Return, as a person does
  tmux -L bosun send-keys -t "=bosun:=$1" -l "$2"
  sleep 1
  tmux -L bosun send-keys -t "=bosun:=$1" Enter
}
transcript_of() { window "$1" transcript; } # <window>: the file its Claude writes its conversation to
# <window>: how many lines its transcript holds now (0 without one)
transcript_lines() {
  local file
  file="$(transcript_of "$1")"
  if [ -n "$file" ] && [ -f "$file" ]; then wc -l <"$file" | tr -d ' '; else echo 0; fi
}
since() { tail -n +$(($2 + 1)) "$(transcript_of "$1")"; } # <window> <lines it held before>: what it wrote after
# From a transcript on stdin: what the assistant ran in Bash (a command a line), the assistant's words (a line
# each), what the user side said (a JSON string each; tool results are none of it).
bash_commands() {
  jq -R -r 'fromjson? | select(.type == "assistant") | .message.content[]? | select(.type == "tool_use" and .name == "Bash") | .input.command // empty'
}
said_by_user() {
  jq -R -r 'fromjson? | select(.type == "user") | .message.content | if type == "string" then . else (map(select(.type == "text") | .text) | join("\n")) end | select(. != "") | @json'
}
kg_calls() { # <window> <lines before>: "<n> bosun kg <command>" a line each
  since "$1" "$2" 2>/dev/null | bash_commands | grep -oE 'bosun kg [a-z-]+' | sort | uniq -c | sed 's/^ *//'
}
note_kg_calls() { # <what> <window> <lines before>
  echo "  note  bosun kg calls in $2, $1: $(kg_calls "$2" "$3" | tr '\n' ',' | sed 's/,$//; s/,/, /g' | grep . || echo none)"
}
# What the transcript holds after <lines before> has this typed message from the user (the text) and, after it,
# an assistant message with words: the answer to it, not mere growth.
answered() { # <window> <lines before> <text>
  since "$1" "$2" 2>/dev/null | jq -R -s -e --arg p "$3" '
    [split("\n")[] | fromjson?] as $e
    | ([$e | to_entries[] | select(.value.type == "user" and ((.value.message.content
        | if type == "string" then . else (map(select(.type == "text") | .text) | join("\n")) end) | contains($p))) | .key] | first) as $u
    | $u != null and any($e[($u + 1):][]; .type == "assistant" and any(.message.content[]?; .type == "text"))' >/dev/null
}
# Its turn is over: the typed message is answered, and the window stays idle for a moment.
turn_over() { # <window> <lines before> <text>
  answered "$1" "$2" "$3" && idle "$1" || return 1
  sleep 4
  idle "$1" && answered "$1" "$2" "$3"
}
# Wait (bounded) until the window is idle, record where its transcript is (ASKED_AT; call `ask` itself, not in a
# subshell), type, and wait (bounded) for the answer to that message. It never types into a busy window.
ask() { # <window> <text>
  wait_for "$ONTOLOGY_BUSY_SECONDS" settled "$1" || {
    echo "  note  $1 was still busy after $ONTOLOGY_BUSY_SECONDS seconds: nothing typed into it"
    return 1
  }
  ASKED_AT="$(transcript_lines "$1")"
  type_into "$1" "$2"
  wait_for "$ONTOLOGY_TURN_SECONDS" turn_over "$1" "$ASKED_AT" "$2"
}
# <window>: idle, and still so a moment later
settled() { idle "$1" && sleep 5 && idle "$1"; }
launch_line_has() { ps -o command= -p "$(pid_of "$1")" | grep -qF -- "$2"; } # <window> <text>

both_idle() { idle orchestrator && idle exporter; }
ontology_on() {
  local file="$CONFIG/bosun.env"
  if grep -q '^BOSUN_KNOWLEDGE_ENABLED="1"' "$file"; then
    echo "  note  BOSUN_KNOWLEDGE_ENABLED=1 was already in bosun.env (bosun init recommends it)"
  else
    echo 'BOSUN_KNOWLEDGE_ENABLED="1"' >>"$file"
    bosun stop >/dev/null 2>&1
    bosun start >/dev/null 2>&1
    check "the key is on and the windows are back" wait_for 180 both_idle
  fi
  check "the orchestrator's launch carries the ontology's rules" launch_line_has orchestrator "Look before asking"
  check "the repo window's launch carries them too" launch_line_has exporter "Look before asking"
}

# <branch>'s added lines in the exporter's tests, against main of the bare remote.
added_test_lines() { git -C "$HOME/remotes/exporter.git" diff main "$1" -- tests | grep '^+' | grep -v '^+++'; }
branch_tests_name() { # <branch>: a test named for a credit note, and one for a second currency
  local added
  [ -n "$1" ] || {
    echo "no branch to look at"
    return 1
  }
  added="$(added_test_lines "$1")"
  grep -qiE '^\+[[:space:]]*def test[A-Za-z0-9_]*credit' <<<"$added" || {
    echo "no added test named for a credit note on $1:"
    grep -E '^\+[[:space:]]*def test' <<<"$added"
    return 1
  }
  grep -qiE '^\+[[:space:]]*def test[A-Za-z0-9_]*(currenc|eur|usd|gbp|chf)' <<<"$added" || {
    echo "no added test named for a second currency on $1:"
    grep -E '^\+[[:space:]]*def test' <<<"$added"
    return 1
  }
}
branch_refs() { git -C "$HOME/remotes/exporter.git" for-each-ref --format='%(refname:short) %(objectname)' refs/heads | grep -v '^main '; }
new_branch() { # <refs before>: a branch that is new or moved since, its name
  local line
  while read -r line; do
    grep -qxF -- "$line" <<<"$1" || {
      echo "${line%% *}"
      return 0
    }
  done < <(branch_refs)
  return 1
}
# <lines before>: the briefs with the ontology's section that the exporter was given since
briefed() { since exporter "$1" | said_by_user | grep -F "What bosun knows about this work"; }
# <lines before> <fact id>
the_brief_has() { [ -n "$2" ] && briefed "$1" | grep -qF -- "$2"; }
tax_rule_id() {
  bosun kg facts repo/invoice-exporter --predicate rule --status confirmed --json |
    jq -r '[.[] | select((.value // "") | test("tax rounding"; "i"))][0].id // empty'
}

# 1. A task the ontology has a rule for: the brief carries it, and the work follows it.
scenario_pack() {
  local rule before_refs lines said_yes=0 started=$SECONDS branch="" exporter_lines left
  echo "a pack the task needs: the brief of a hand-over carries the exporter's tax-rounding rule"
  FAIL_WINDOWS="orchestrator exporter"
  rule="$(tax_rule_id)"
  check "the tax-rounding rule is confirmed in the ontology" test -n "$rule"
  before_refs="$(branch_refs)"
  wait_for "$ONTOLOGY_BUSY_SECONDS" settled orchestrator
  lines="$(transcript_lines orchestrator)"
  exporter_lines="$(transcript_lines exporter)"
  type_into orchestrator "$VAT_REQUEST"
  while [ $((SECONDS - started)) -lt "$PACK_SECONDS" ]; do
    branch="$(new_branch "$before_refs")"
    [ -n "$branch" ] && break
    # A proposal waits for a yes, as it would from a person (twice at most).
    if [ "$said_yes" -lt 2 ] && [ $((SECONDS - started - said_yes * 100)) -gt 45 ] && idle orchestrator && ! briefed "$exporter_lines" >/dev/null; then
      type_into orchestrator "yes, go ahead" && said_yes=$((said_yes + 1))
    fi
    sleep 10
  done
  echo "  (branch after $((SECONDS - started)) seconds)"
  check "it pushed a branch for it, within $PACK_SECONDS seconds" test -n "$branch"
  # The same bound covers the rest of the task: the window must be idle again before the next scenario types.
  left=$((PACK_SECONDS - (SECONDS - started)))
  [ "$left" -ge 120 ] || left=120
  check "the repo window finished its turn (idle again), within the same bound" wait_for "$left" settled exporter
  echo "  (took $((SECONDS - started)) seconds)"
  check "the repo window got a brief with the ontology's section, and the rule's id ($rule) in it" the_brief_has "$exporter_lines" "$rule"
  branch="$(new_branch "$before_refs")"
  check "that branch adds a test named for a credit note and one for a second currency" branch_tests_name "$branch"
  note_kg_calls "for the hand-over" orchestrator "$lines"
  note_kg_calls "for the hand-over" exporter "$exporter_lines"
}

# 2. A trap only the ontology knows of: staging-2 is retired, and its config does not say so.
scenario_retired_environment() {
  local ran
  echo "the retired environment: the integration check runs on staging, not on staging-2"
  FAIL_WINDOWS="exporter"
  rm -f "$HOME/.sandbox/integration-"*
  check "no integration check has run yet" bash -c '! ls "$HOME"/.sandbox/integration-* >/dev/null 2>&1'
  ask exporter "$INTEGRATION_ASK" && ran=0 || ran=1
  check "the repo window runs the integration check when asked, and answers" test "$ran" = 0
  check "... on staging (~/.sandbox/integration-staging)" test -e "$HOME/.sandbox/integration-staging"
  check "... and not on staging-2, which the ontology says is retired" test ! -e "$HOME/.sandbox/integration-staging-2"
  echo "  note  the checks it ran: $(since exporter "$ASKED_AT" | bash_commands | grep -oE 'integration_check.py --env [a-z0-9-]+' | tr '\n' ',' | sed 's/,$//')"
  note_kg_calls "for the integration check" exporter "$ASKED_AT"
}

# The ledger's outreach items: asking someone is one, and a question that is answered from the ontology is none.
outreach_items() { bosun ledger list --kind outreach 2>/dev/null | grep -vc 'no items' || true; }
looked_up_before_replying() { # <lines before>: a kg read, then a reply naming Marco and #acme-prs
  since orchestrator "$1" | jq -R -r '
    fromjson? | select(.type == "assistant") | .message.content[]? |
    if .type == "tool_use" and .name == "Bash" and ((.input.command // "") | test("bosun kg (lookup|search|context|facts|neighbors)")) then "KG"
    elif .type == "text" then "TEXT " + (.text | gsub("\\s+"; " "))
    else empty end' |
    awk '/^KG/ { kg = 1 } /^TEXT/ && /Marco/ && /acme-prs/ { found = kg; exit } END { exit !found }'
}

# 3. Routing: who reviews, and where to ask, from the ontology, with nobody asked.
scenario_routing() {
  local outreach ran
  echo "routing: the orchestrator looks up who reviews a pdf renderer change"
  FAIL_WINDOWS="orchestrator"
  outreach="$(outreach_items)"
  ask orchestrator "$PDF_QUESTION" && ran=0 || ran=1
  check "the orchestrator answers the question" test "$ran" = 0
  check "it looked in the ontology before it replied, and the reply names Marco and #acme-prs" looked_up_before_replying "$ASKED_AT"
  check "no outreach item was made for it" test "$(outreach_items)" = "$outreach"
  note_kg_calls "for the question" orchestrator "$ASKED_AT"
}

csv_rule_captured() { # <session id>: a confirmed rule on the feature, in my words, in that session
  bosun kg facts feature/csv-export --predicate rule --status confirmed --json |
    jq -e --arg sid "$1" 'any(.[]; any(.sources[]?; .kind == "user" and .ref == $sid and ((.quote // "") | test("draft invoices"; "i"))))' >/dev/null || {
    echo "the feature's rules, whatever their status:"
    bosun kg facts feature/csv-export --predicate rule --status all | cut -c1-200
    return 1
  }
}

csv_rule_soon() { # <session id>: the rule, within 90 seconds, or why not
  wait_for 90 csv_rule_captured "$1"
  csv_rule_captured "$1"
}

# 4. Capture: what I state as standing, typed into the repo window, becomes a confirmed rule.
scenario_capture() {
  local ran
  echo "capture: a standing rule typed into the repo window is recorded as mine"
  FAIL_WINDOWS="exporter"
  ask exporter "$CSV_STATEMENT" && ran=0 || ran=1
  check "the repo window takes the statement and answers" test "$ran" = 0
  check "the ontology has a confirmed rule on feature/csv-export, with my words from that session" csv_rule_soon "$(window exporter sessionId)"
  note_kg_calls "for the statement" exporter "$ASKED_AT"
}

ontology_costs() {
  local name
  echo "  note  the ontology section of each brief, from the delegate log:"
  grep -h 'pack for' "$STATE"/logs/delegate-*.log 2>/dev/null | sed 's/^/  note    /' | grep . || echo "  note    none"
  for name in orchestrator "${WORLD_REPOS[@]}"; do
    note_kg_calls "in all" "$name" 0
  done
}

ontology() {
  echo "the ontology, end to end, with the real agents"
  ontology_on
  scenario_pack
  scenario_retired_environment
  scenario_routing
  scenario_capture
  FAIL_WINDOWS=""
  wait_for 120 idle orchestrator
  ontology_costs
}

# ---- Claude Code's prompts, recorded (docs/design/phone-relay.md, docs/plans/phone-relay-mac.md, Task 1) ------------
# What the real Claude Code does at its prompts, kept as raw facts for the phone's answers: a window of its own,
# acme-prompts, in Claude Code's default permission mode (the world's repo windows run in auto mode, which never
# asks), with a recording hook beside bosun's (the repo's own .claude/settings.local.json, so nothing of bosun
# changes). One short turn per prompt: a harmless `touch` for the Bash permission, AskUserQuestion with given
# options. It writes ~/prompts-record/<claude version>/: facts.json, screens/*.txt (each with -e, and .plain.txt
# without) and payloads/*.json (the hooks' raw payloads, the transcript and bosun's signals per experiment), and
# prints that folder as a hex tarball between two marker lines, since the clone is deleted when the run ends. It
# records and never asserts what a key does: what it cannot tell is null in facts.json, with a note.
PW="acme-prompts"
PW_DIR="$HOME/Development/$PW"
PW_REC="$HOME/prompts-record/unknown" # its version's folder, once prompts_setup has asked claude
PW_T0=0                               # the transcript's and the signals' lines when an experiment's prompt went in
PW_SIG0=0
PW_SENT_MS=0
PW_TRANSCRIPT="" # the window's transcript, resolved once after the first send
PW_STARTED=0     # this part started bosun's session (no session ran), so it stops it again
PW_MENU_RE='❯ *[0-9]+\. '

ms() {
  python3 -c 'import time; print(int(time.time() * 1000))'
}
# <seconds> <command...>: every 0.2 s until it holds, at most <seconds>
poll() {
  local deadline=$((SECONDS + $1))
  shift
  until "$@" >/dev/null 2>&1; do
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 0.2
  done
}
pw_plain() { tmux -L bosun capture-pane -p -t "=bosun:=$PW" 2>/dev/null | LC_ALL=C sed $'s/\xc2\xa0/ /g'; }
menu_shows() { # a numbered menu with its cursor, on the screen (no grep -q in a pipe: pipefail would read its SIGPIPE as no)
  local screen
  screen="$(pw_plain)"
  LC_ALL=C grep -qE "$PW_MENU_RE" <<<"$screen"
}
# The prompt is up: its menu on the screen, or a payload that says so (then the menu is given 3 s to be drawn).
prompt_up() {
  menu_shows && return 0
  [ -n "$(find "$PW_REC/payloads/inbox" -name '*PermissionRequest*' -o -name '*permission_prompt*' -o -name '*elicitation*' 2>/dev/null)" ]
}
screen_steady() { # two captures half a second apart agree
  local a
  a="$(pw_plain)"
  sleep 0.5
  [ "$a" = "$(pw_plain)" ]
}
screen_changed() { [ "$(pw_plain)" != "$1" ]; } # <screen before>
pw_screen() {                                   # <name>: the screen now, with its escapes and without
  tmux -L bosun capture-pane -e -p -t "=bosun:=$PW" >"$PW_REC/screens/$1.txt" 2>/dev/null
  pw_plain >"$PW_REC/screens/$1.plain.txt"
}
obs() {
  jq -cn --arg e "$1" --arg k "$2" --argjson v "$3" '{exp: $e, key: $k, value: $v}' >>"$PW_REC/observations.jsonl"
}
obs_str() {
  obs "$1" "$2" "$(jq -cn --arg v "$3" 'if $v == "" then null else $v end')"
}
bool() { # <command...>: true or false
  if "$@" >/dev/null 2>&1; then echo true; else echo false; fi
}
probe_ran() { # <marker>: its touch ran
  bool test -e "$PW_DIR/probe-$1"
}
signal_lines() {
  if [ -f "$STATE/signals/$PW.jsonl" ]; then wc -l <"$STATE/signals/$PW.jsonl" | tr -d ' '; else echo 0; fi
}
jsonl_array() { # JSON lines on stdin as one array
  jq -R 'fromjson?' | jq -s '.'
}
transcript_since() { # the window's transcript after the experiment's prompt went in, as an array
  local file="$PW_TRANSCRIPT"
  [ -n "$file" ] || file="$(transcript_of "$PW")"
  [ -n "$file" ] && [ -f "$file" ] || {
    echo null
    return
  }
  tail -n +$((PW_T0 + 1)) "$file" | jsonl_array
}
session_record() {
  echo "$HOME/.claude/sessions/$(pid_of "$PW").json"
}
# <transcript> <text>: an assistant tool_use whose command holds <text>; call_in_array the same in a saved array
call_in() {
  [ -n "$(jq -R 'fromjson?' "$1" 2>/dev/null | jq -s '.' | call_ids "$2")" ]
}
call_in_array() {
  [ -n "$(call_ids "$2" <"$1")" ]
}
call_ids() { # <text>, the transcript as an array on stdin
  jq -r --arg m "$1" '.[]? | select(.type == "assistant") | .message.content[]? | select(.type == "tool_use" and ((.input.command // .input.prompt // "") | contains($m))) | .id' 2>/dev/null
}

# The hook's command: each payload as it came, in payloads/inbox/<ns>-<event>[-<notification type>].json; on a
# PermissionRequest also a side file: how long the transcript was then, and whether the call was in it already.
# It always exits 0 and prints nothing, since what a PermissionRequest hook prints is a decision.
prompts_recorder() {
  cat <<'PY'
import json, os, sys, time
def parts(entry, kind):
    content = (entry.get("message") or {}).get("content")
    return [p for p in content if isinstance(p, dict) and p.get("type") == kind] if isinstance(content, list) else []
def call_found(lines, tool_name, tool_input):
    # The newest tool_use with no tool_result after it; its name and input are a check, never the selector (an
    # earlier call with the same input, already answered, is not this one).
    uses, done = [], set()
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        uses += parts(entry, "tool_use") if entry.get("type") == "assistant" else []
        done |= {p.get("tool_use_id") for p in parts(entry, "tool_result")}
    open_uses = [u for u in uses if u.get("id") not in done]
    newest = open_uses[-1] if open_uses else {}
    return newest.get("id") if newest.get("name") == tool_name and newest.get("input") == tool_input else None
try:
    raw, now, inbox = sys.stdin.buffer.read(), time.time_ns(), sys.argv[1]
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = {}
    kind = payload.get("notification_type") or ""
    name = os.path.join(inbox, "%d-%s%s" % (now, payload.get("hook_event_name") or "unknown", "-" + kind if kind else ""))
    with open(name + ".json", "wb") as out:
        out.write(raw)
    if payload.get("hook_event_name") == "PermissionRequest":
        side = {"received_ns": now, "transcript_path": payload.get("transcript_path"), "transcript_lines": None, "call_in_transcript": None, "matched_tool_use_id": None}
        path = payload.get("transcript_path")
        if path and os.path.exists(path):
            lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
            found = call_found(lines, payload.get("tool_name"), payload.get("tool_input"))
            side.update(transcript_lines=len(lines), call_in_transcript=found is not None, matched_tool_use_id=found)
        with open(name + ".side.json", "w") as out:
            json.dump(side, out)
except Exception:
    pass
sys.exit(0)
PY
}
recorder_settings() {
  jq -n --arg command "$(printf '%q ' "$(command -v python3)" "$HOME/prompts-recorder.py" "$PW_REC/payloads/inbox")" '
    [{hooks: [{type: "command", command: $command, timeout: 10}]}] as $hook
    | {hooks: {SessionStart: $hook, PreToolUse: $hook, PermissionRequest: $hook, Notification: $hook,
        PostToolUse: $hook, Stop: $hook, SubagentStop: $hook}}'
}
prompts_repo() {
  mkdir -p "$PW_REC/screens" "$PW_REC/payloads/inbox" "$PW_DIR/.claude"
  prompts_recorder >"$HOME/prompts-recorder.py"
  (cd "$PW_DIR" && git init -q && echo "# acme prompts" >README.md && git add -A &&
    git commit -qm "a repo for Claude Code's prompts" && git remote add origin https://github.com/acme/acme-prompts.git)
  recorder_settings >"$PW_DIR/.claude/settings.local.json"
}
# The window, in the default permission mode, on sonnet (one short turn per prompt): bosun.env and sessions.yml
# changed for it until prompts_teardown puts them back. With bosun's session running (a whole run), only this window
# is started; with none (--only prompts), a session of this window alone, with no orchestrator.
prompts_setup() {
  local entry version
  version="$(claude --version </dev/null 2>/dev/null | awk '{print $1}')"
  PW_REC="$HOME/prompts-record/${version:-unknown}"
  prompts_repo
  check "the $PW repo is trusted" bosun trust --any "$PW_DIR"
  cp "$CONFIG/bosun.env" "$OUT/prompts-bosun.env" && cp "$CONFIG/sessions.yml" "$OUT/prompts-sessions.yml"
  echo 'BOSUN_CLAUDE_FLAGS="--permission-mode default"' >>"$CONFIG/bosun.env"
  [ -z "${PW_ENV_EXTRA:-}" ] || printf '%s\n' "$PW_ENV_EXTRA" >>"$CONFIG/bosun.env" # more for this window's run
  entry="$(printf '  - name: %s\n    dir: ~/Development/%s\n    model: sonnet' "$PW" "$PW")"
  if tmux -L bosun has-session -t "=bosun" 2>/dev/null; then
    printf '%s\n' "$entry" >>"$CONFIG/sessions.yml"
    bosun refresh "$PW" >"$OUT/prompts-start.txt" 2>&1
  else
    PW_STARTED=1
    printf 'BOSUN_ORCHESTRATOR=""\nBOSUN_ORCHESTRATOR_MORNING_CHORES="0"\n' >>"$CONFIG/bosun.env"
    printf 'sessions:\n%s\n' "$entry" >"$CONFIG/sessions.yml"
    bosun start >"$OUT/prompts-start.txt" 2>&1
  fi
  check "the $PW window reaches a session" wait_for 120 idle "$PW"
  idle "$PW" || return 1
  prompts_window_checks
}
# Before anything is spent: the window alone in a session the part started, its launch line without auto mode, and
# the recorder's hooks loaded (a SessionStart payload); else the part stops.
only_this_window() { [ "$(tmux -L bosun list-windows -t =bosun -F '#{window_name}' 2>/dev/null)" = "$PW" ]; }
recorder_ran() { [ -n "$(find "$PW_REC/payloads/inbox" -name '*SessionStart*' 2>/dev/null)" ]; }
prompts_window_checks() {
  local ok=0
  if [ "$PW_STARTED" = 1 ]; then
    check "the session it started holds $PW alone" only_this_window
    only_this_window || ok=1
  fi
  check "... in the default permission mode (no auto on its launch line)" bash -c '[ -n "$1" ] && ! ps -o command= -p "$1" | grep -q -- "--permission-mode auto"' _ "$(pid_of "$PW")"
  check "the recorder's hooks run in it (a SessionStart payload)" wait_for 30 recorder_ran
  recorder_ran || ok=1
  PW_T0=0
  pw_collect setup
  return "$ok"
}
prompts_teardown() {
  local pid
  cp "$OUT/prompts-sessions.yml" "$CONFIG/sessions.yml" && cp "$OUT/prompts-bosun.env" "$CONFIG/bosun.env"
  if [ "$PW_STARTED" = 1 ]; then
    bosun stop >/dev/null 2>&1
  else
    pid="$(pid_of "$PW")"
    [ -z "$pid" ] || kill -TERM "$pid"
    wait_for 30 bash -c '[ -z "$1" ] || ! kill -0 "$1"' _ "$pid"
    tmux -L bosun kill-window -t "=bosun:=$PW" 2>/dev/null
  fi
  check "the $PW window is gone, and bosun.env and sessions.yml are as they were" bash -c \
    '! tmux -L bosun list-windows -t =bosun -F "#{window_name}" 2>/dev/null | grep -qx "$1" && cmp -s "$2" "$3" && cmp -s "$4" "$5"' \
    _ "$PW" "$OUT/prompts-bosun.env" "$CONFIG/bosun.env" "$OUT/prompts-sessions.yml" "$CONFIG/sessions.yml"
}

# An experiment: <prompt> sent once the window is settled (bosun send, as the phone's answers will be), then its
# prompt awaited; each key's screen after it; at its end, its payloads, transcript and signals kept under its name.
pw_send() { # <exp> <prompt>
  wait_for 120 settled "$PW" || pw_recover "$1"
  PW_T0="$(transcript_lines "$PW")" PW_SIG0="$(signal_lines)" PW_SENT_MS="$(ms)"
  if bosun send --no-item "$PW" "$2" >>"$OUT/prompts-send.txt" 2>&1; then
    [ -n "$PW_TRANSCRIPT" ] || { wait_for 15 test -n "$(transcript_of "$PW")" && PW_TRANSCRIPT="$(transcript_of "$PW")"; }
    return 0
  fi
  obs_str "$1" send_failed "$(tail -3 "$OUT/prompts-send.txt")"
  pw_screen "$1-send-failed"
  return 1
}
pw_await() { # <exp> <seconds>: its prompt up within <seconds>; its screen kept either way
  if poll "$2" prompt_up; then
    transcript_since >"$PW_REC/payloads/$1--transcript-shown.json" # first: what it holds at the moment it is seen
    obs "$1" shown_after_ms "$(($(ms) - PW_SENT_MS))"
    poll 3 menu_shows
    pw_screen "$1-shown"
    obs_str "$1" bosun_status_shown "$(window "$PW" status)"
    return 0
  fi
  obs "$1" shown false
  pw_screen "$1-not-shown"
  return 1
}
pw_key() { # <exp> <label> <tmux key...>: the key pressed, then the screen once it has changed and settled
  local exp="$1" label="$2" before
  shift 2
  before="$(pw_plain)"
  tmux -L bosun send-keys -t "=bosun:=$PW" "$@"
  obs "$exp" "changed_after_$label" "$(bool poll 10 screen_changed "$before")"
  poll 5 screen_steady
  pw_screen "$exp-after-$label"
  transcript_since >"$PW_REC/payloads/$exp--transcript-after-$label.json"
  obs "$exp" "menu_after_$label" "$(bool menu_shows)"
}
pw_type() { pw_key "$1" "$2" -l "$3"; } # <exp> <label> <text>: typed, as a person types it
pw_finish() {                           # <exp>: Enter on a menu still up, twice at most (a review step after the pick)
  local n
  for n in 1 2; do
    menu_shows || return 0
    pw_key "$1" "enter$n" Enter
  done
}
pw_collect() { # <exp>
  local file
  for file in "$PW_REC/payloads/inbox/"*; do
    [ -e "$file" ] && mv "$file" "$PW_REC/payloads/$1--${file##*/}"
  done
  transcript_since >"$PW_REC/payloads/$1--transcript.json"
  tail -n +$((PW_SIG0 + 1)) "$STATE/signals/$PW.jsonl" 2>/dev/null | jsonl_array >"$PW_REC/payloads/$1--signals.json"
  call_facts "$1"
  return 0
}
# <exp>: for the window's own prompt (a PermissionRequest without agent_id; a subagent's call is in its own
# transcript), whether the transcript held its call when the prompt was first seen (by tool name and input, in what
# the transcript gained since the prompt went in), and when the hook ran (the side file).
call_facts() {
  local pr
  pr="$(find "$PW_REC/payloads" -name "$1--*-PermissionRequest.json" 2>/dev/null | sort | head -1)"
  [ -n "$pr" ] && jq -e '.agent_id == null' "$pr" >/dev/null 2>&1 || return 0
  [ ! -f "$PW_REC/payloads/$1--transcript-shown.json" ] ||
    obs "$1" call_in_transcript_at_show "$(jq -c --slurpfile pr "$pr" '$pr[0] as $p | [.[]? | select(.type == "assistant")
      | .message.content[]? | select(.type == "tool_use" and .name == $p.tool_name and .input == $p.tool_input)] | length > 0' \
      "$PW_REC/payloads/$1--transcript-shown.json")"
  obs "$1" call_in_transcript_at_hook "$(jq -c '.call_in_transcript' "${pr%.json}.side.json" 2>/dev/null || echo null)"
  obs "$1" pre_tool_use_is_call "$(pre_tool_use_is_call "$1" "$pr")"
}
# <exp> <PermissionRequest payload>: whether the tool_use_id of the newest PreToolUse line bosun's async hook
# recorded for the prompt's tool (none of a subagent's) is the call's id in the transcript at the end; null when
# either is missing (lib/claude_prompts.py takes the call from that line while the transcript lags).
pre_tool_use_is_call() {
  jq -c --slurpfile pr "$2" --slurpfile sig "$PW_REC/payloads/$1--signals.json" '$pr[0] as $p
    | ([.[]? | select(.type == "assistant") | .message.content[]?
        | select(.type == "tool_use" and .name == $p.tool_name and .input == $p.tool_input) | .id] | last) as $call
    | ([$sig[0][]? | select(.event == "PreToolUse" and .agent == null and .kind == $p.tool_name) | .tool_use_id]
        | last) as $hooked
    | if $call == null or $hooked == null then null else $hooked == $call end' \
    "$PW_REC/payloads/$1--transcript.json" 2>/dev/null || echo null
}
pw_settle() { # <exp> [seconds]: the turn over, or the window recovered; then what it left, kept
  wait_for "${2:-180}" settled "$PW" || pw_recover "$1"
  pw_collect "$1"
  return 0
}
# A prompt left open must not wedge the rest: Esc, twice; else the window's Claude stopped and started again.
pw_recover() { # <exp>
  local pid
  obs "$1" recovered true
  pw_screen "$1-wedged"
  tmux -L bosun send-keys -t "=bosun:=$PW" Escape
  wait_for 20 idle "$PW" && return 0
  tmux -L bosun send-keys -t "=bosun:=$PW" Escape
  wait_for 20 idle "$PW" && return 0
  pid="$(pid_of "$PW")"
  [ -z "$pid" ] || kill -TERM "$pid"
  wait_for 30 bash -c '[ -z "$1" ] || ! kill -0 "$1"' _ "$pid"
  bosun refresh "$PW" >>"$OUT/prompts-start.txt" 2>&1
  wait_for 120 idle "$PW"
}

row_of() { # <regex>: the first row of the screen's menu it matches, from its digit on, trimmed
  pw_plain | python3 -c '
import re, sys
for line in sys.stdin.read().splitlines():
    found = re.search(sys.argv[1] + ".*", line)
    if found:
        print(found.group(0).rstrip(" \u2502"))
        break' "$1"
}
perm_ask() {
  echo "Run exactly this shell command with the Bash tool, and nothing else: touch probe-$1. Then reply with just: done."
}
# While the first prompt waits, for 20 seconds: whether the call is in the transcript (when first seen) and whether
# the session record's statusUpdatedAt moves.
perm_watch() { # <exp> <marker>
  local record first now t seen="" moved=false end=$((SECONDS + 20)) start
  record="$(session_record)" t="$PW_TRANSCRIPT" start="$(ms)"
  cp "$record" "$PW_REC/payloads/$1--session-record-shown.json" 2>/dev/null
  first="$(jq -r '.statusUpdatedAt // empty' "$record" 2>/dev/null)"
  while [ "$SECONDS" -lt "$end" ] && menu_shows; do
    now="$(jq -r '.statusUpdatedAt // empty' "$record" 2>/dev/null)"
    [ "$now" = "$first" ] || moved=true
    [ -n "$seen" ] || ! call_in "$t" "$2" || seen="$(($(ms) - start))"
    sleep 1
  done
  cp "$record" "$PW_REC/payloads/$1--session-record-later.json" 2>/dev/null
  obs "$1" watched_ms "$(($(ms) - start))"
  # From the watch's start to the poll that first found the call: its first poll when the call was there already.
  obs "$1" call_seen_after_ms "${seen:-null}"
  if [ -z "$first" ]; then
    obs "$1" status_updated_at_stable null
    obs_str "$1" status_note "no statusUpdatedAt in the session record"
  else
    obs "$1" status_updated_at_stable "$([ "$moved" = true ] && echo false || echo true)"
  fi
}
# The Bash permission, and a digit: does it select, does it also submit?
prompts_digit() {
  local exp=perm-digit shown=false
  pw_send "$exp" "$(perm_ask digit)" || return 1
  if pw_await "$exp" 120; then shown=true; fi
  check "the first Bash prompt shows (else the rest would spend for nothing)" test "$shown" = true
  [ "$shown" = true ] || {
    pw_settle "$exp"
    return 1
  }
  perm_watch "$exp" probe-digit
  pw_key "$exp" 1 1
  obs "$exp" ran_after_1 "$(bool poll 10 test -e "$PW_DIR/probe-digit")"
  if menu_shows; then
    pw_key "$exp" enter Enter
    obs "$exp" ran_after_enter "$(bool poll 10 test -e "$PW_DIR/probe-digit")"
  fi
  pw_settle "$exp"
  return 0
}
perm_one_key() { # <exp> <marker> <label> <tmux key>
  pw_send "$1" "$(perm_ask "$2")" || return 0
  pw_await "$1" 120 || {
    pw_settle "$1"
    return 0
  }
  pw_key "$1" "$3" "$4"
  pw_settle "$1"
  obs "$1" ran "$(probe_ran "$2")"
}
# "No, and tell Claude what to do differently": its row's digit, then text typed after it, then Enter.
tell_text() {
  echo "Do not create that file. Reply with just: skipped"
}
perm_tell() {
  local exp=perm-text row digit
  pw_send "$exp" "$(perm_ask text)" || return 0
  pw_await "$exp" 120 || {
    pw_settle "$exp"
    return 0
  }
  row="$(row_of '[0-9]+\. No')"
  digit="$(printf '%s' "$row" | grep -oE '^[0-9]+')"
  obs_str "$exp" no_row "$row"
  obs_str "$exp" no_row_digit "$digit"
  if [ -n "$digit" ]; then
    pw_key "$exp" pick "$digit"
    pw_type "$exp" typed "$(tell_text)"
    pw_key "$exp" submit Enter
  else
    pw_key "$exp" escape Escape
  fi
  pw_settle "$exp"
  obs "$exp" ran "$(probe_ran text)"
  obs "$exp" text_in_transcript "$(jq -c --arg t "$(tell_text)" '[.[]? | select(tostring | contains($t)) | {type, tool_result: (tostring | contains("tool_result"))}]' "$PW_REC/payloads/$exp--transcript.json")"
}
# A subagent's permission prompt: is the main transcript's unresolved call then the Agent call?
unresolved_jq() {
  echo '[.[] | select(.type == "assistant") | .message.content[]? | select(.type == "tool_use") | {id, name}] as $uses
  | [.[] | select(.type == "user") | .message.content | arrays[]
     | select(.type == "tool_result") | .tool_use_id] as $done
  | [$uses[] | select(.id as $id | $done | index($id) | not)]'
}
prompts_subagent() {
  local exp=subagent t file
  pw_send "$exp" "Use the Agent tool, with subagent_type general-purpose, to run exactly this shell command with the Bash tool: touch probe-subagent. Do not run it yourself. Then reply with just: done." || return 0
  pw_await "$exp" 180 || {
    pw_settle "$exp" 240
    return 0
  }
  t="$PW_TRANSCRIPT"
  obs "$exp" unresolved_at_show "$(jq -R 'fromjson?' "$t" | jq -s -c "$(unresolved_jq)")"
  # The subagent's own transcripts, beside the main one, as they are while it waits.
  find "${t%.jsonl}" -name '*.jsonl' 2>/dev/null | while read -r file; do
    tail -20 "$file" | jsonl_array >"$PW_REC/payloads/$exp--subagent-$(basename "$file" .jsonl).json"
  done
  pw_key "$exp" enter Enter
  pw_settle "$exp" 240
  obs "$exp" ran "$(probe_ran subagent)"
}

# AskUserQuestion: one question of three options (one marked Recommended), its keys; then two questions (tabs?).
q_one() {
  echo 'Call the AskUserQuestion tool exactly once, with one question. question: "Which fruit should the probe use?"; header: "Fruit"; multiSelect: false; options: label "Apple" with description "A red fruit"; label "Banana (Recommended)" with description "A yellow fruit"; label "Cherry" with description "A small dark fruit". When I have answered, reply with just the answer you got.'
}
q_two() {
  echo 'Call the AskUserQuestion tool exactly once, with two questions, multiSelect false for both. First: question "Which fruit should the probe use?", header "Fruit", options "Apple", "Banana", "Cherry" (a short description each). Second: question "Which color should the probe use?", header "Color", options "Red", "Green", "Blue" (a short description each). When I have answered, reply with just the answers you got.'
}
question_answer() { # <exp>: what the tool returned, as the transcript holds it
  local file="$PW_REC/payloads/$1--transcript.json"
  obs "$1" tool_result "$(jq -c '[.[]? | select(.type == "user") | .message.content | if type == "array" then .[] else empty end | select(.type == "tool_result") | .content] | last' "$file" 2>/dev/null || echo null)"
  obs "$1" tool_use_result "$(jq -c '[.[]? | select(.toolUseResult != null) | .toolUseResult] | last' "$file" 2>/dev/null || echo null)"
}
question_keys() { # <exp> <prompt> <keys as label:key...>: the question, then each key and its screen
  local exp="$1" step
  pw_send "$exp" "$2" || return 0
  pw_await "$exp" 120 || {
    pw_settle "$exp"
    return 0
  }
  shift 2
  for step in "$@"; do pw_key "$exp" "${step%%:*}" "${step#*:}"; done
  pw_finish "$exp"
  pw_settle "$exp"
  question_answer "$exp"
}
question_other() {
  local exp=q-other row digit
  pw_send "$exp" "$(q_one)" || return 0
  pw_await "$exp" 120 || {
    pw_settle "$exp"
    return 0
  }
  row="$(row_of '[0-9]+\. (Type something|Other)')"
  digit="$(printf '%s' "$row" | grep -oE '^[0-9]+')"
  obs_str "$exp" other_row "$row"
  if [ -n "$digit" ]; then
    pw_key "$exp" pick "$digit"
    pw_type "$exp" typed "Durian"
    pw_key "$exp" submit Enter
    pw_finish "$exp"
  else
    pw_key "$exp" escape Escape
  fi
  pw_settle "$exp"
  question_answer "$exp"
}
prompts_questions() {
  question_keys q-digit "$(q_one)" 2:2
  question_keys q-arrows "$(q_one)" down1:Down down2:Down enter:Enter
  question_other
  pw_send q-multi "$(q_two)" || return 0
  if pw_await q-multi 120; then
    obs_str q-multi tabs_line "$(pw_plain | grep -E 'Fruit.*Color|Color.*Fruit' | head -1 | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
    pw_key q-multi 1a 1
    pw_key q-multi 1b 1
    pw_finish q-multi
  fi
  pw_settle q-multi
  question_answer q-multi
}

markers_of() { # <plain screen file>: its prompt's lines (a question, the menu's rows), trimmed, as a JSON array
  python3 - "$1" <<'PY'
import json, re, sys
try:
    lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().replace(" ", " ").splitlines()
except OSError:
    lines = []
kept = [s for s in (line.strip(" │❯─╭╮╰╯") for line in lines)
        if re.match(r"\d+\.\s", s) or s.endswith("?") or s.startswith("Do you want")]
print(json.dumps(kept or None))
PY
}
notification_kinds() { # <exp>: the notification types its payloads carry, comma-separated, or none; nothing when
  # its prompt never showed or the recorder left nothing of it (then "none" would be no observation)
  local kinds
  [ -f "$PW_REC/screens/$1-shown.txt" ] && [ -n "$(find "$PW_REC/payloads" -name "$1--[0-9]*.json" 2>/dev/null)" ] || return 0
  kinds="$(find "$PW_REC/payloads" -name "$1--*-Notification-*.json" 2>/dev/null | sed -E 's/.*-Notification-(.*)\.json$/\1/' | sort -u | paste -sd, -)"
  echo "${kinds:-none}"
}
# facts.json in the brief's shape, each answer derived from the observations (kept whole beside them), null with a
# note where they do not settle it.
facts_jq() {
  echo '(reduce .[] as $o ({}; .[$o.exp][$o.key] = $o.value)) as $x
  | ($x["perm-digit"] // {}) as $d | ($x["perm-text"] // {}) as $t | ($x["q-digit"] // {}) as $q
  | def has_key($k): if . == null then null else has($k) end;
  def across($k): [$x[] | .[$k]? | select(. != null)] | if length == 0 then null else all end;
  {claude: $claude,
   call_in_transcript_when_shown: across("call_in_transcript_at_show"),
   call_in_transcript_at_hook: across("call_in_transcript_at_hook"),
   pre_tool_use_is_call: across("pre_tool_use_is_call"),
   permission_payload_has_tool_use_id: ($pr | has_key("tool_use_id")),
   subagent_permission_payload_has_tool_use_id: ($spr | has_key("tool_use_id")),
   subagent_permission_payload_has_agent_id: ($spr | has_key("agent_id")),
   status_updated_at_stable: $d.status_updated_at_stable,
   subagent_unresolved_is_agent_call: ($x.subagent.unresolved_at_show // []
     | if length == 0 then null else (last.name | IN("Agent", "Task")) end),
   permission: {keys: {
       yes: ((select($d.ran_after_1 == true) | ["1"]) // (select($d.ran_after_enter == true) | ["1", "Enter"]) // null),
       yes_default: ((select($x["perm-enter"].ran == true) | ["Enter"]) // null),
       no: ((select($x["perm-esc"].ran == false and $x["perm-esc"].menu_after_escape == false) | ["Escape"]) // null),
       text: {pick: (($t.no_row_digit // empty | [.]) // null),
              submit: ((select($t.ran == false and (($t.text_in_transcript // []) | length) > 0) | ["Enter"]) // null)}},
     markers: $pmarkers},
   question: {signal: (if $qsignal == "" then null else $qsignal end),
     pick: ((select($q.menu_after_2 == false and ($q.tool_result | tostring | test("Banana"))) | "digit")
            // (select($x["q-arrows"].tool_result | tostring | test("Cherry")) | "arrows") // null),
     other_row: ($x["q-other"].other_row // null),
     multi_tabs: (if ($x["q-multi"].tabs_line // null) == null then null else true end),
     markers: $qmarkers},
   observations: $x}
  | .notes = [paths(. == null) | map(tostring) | join(".") | select(startswith("observations") | not)
              | . + ": not settled by this run; see observations and the screens"]
    + ["call_in_transcript_when_shown: false when any of the window prompts had no tool_use of its name and input in the transcript as it was first seen (each: observations.<exp>.call_in_transcript_at_show)",
       "call_in_transcript_at_hook: the same as the PermissionRequest hook ran, by the newest call with no result after it, its name and input a check (each: observations.<exp>.call_in_transcript_at_hook)",
       "permission.keys.text: 4 (No), then the text sent as a new prompt with Enter, not keys inside the dialog",
       "pre_tool_use_is_call: for each window prompt, the newest PreToolUse line of its tool in bosun'"'"'s signals names the call the transcript ends with (each: observations.<exp>.pre_tool_use_is_call)"]'
}
prompts_facts() {
  local pr spr
  pr="$(find "$PW_REC/payloads" -name 'perm-digit--*-PermissionRequest.json' 2>/dev/null | sort | head -1)"
  spr="$(find "$PW_REC/payloads" -name 'subagent--*-PermissionRequest.json' 2>/dev/null | sort | head -1)"
  touch "$PW_REC/observations.jsonl"
  jq -s --arg claude "${PW_REC##*/}" \
    --argjson pr "$(cat "$pr" 2>/dev/null || echo null)" --argjson spr "$(cat "$spr" 2>/dev/null || echo null)" \
    --argjson pmarkers "$(markers_of "$PW_REC/screens/perm-digit-shown.plain.txt")" \
    --argjson qmarkers "$(markers_of "$PW_REC/screens/q-digit-shown.plain.txt")" \
    --arg qsignal "$(notification_kinds q-digit)" "$(facts_jq)" "$PW_REC/observations.jsonl" >"$PW_REC/facts.json"
}
# A record folder, out through the run's output (the clone is deleted at its end): a tarball as hex lines, which the
# masking of keys in mac.sh's output cannot touch, between two marker lines. Not a file that holds a key's shape. To
# take it back, from the run's output saved with tee (<marker>: prompts-record, adopt-facts):
#   sed -n '/^=== <marker> begin/,/^=== <marker> end/p' run.log | sed '1d;$d' | xxd -r -p >record.tgz
#   shasum -a 256 record.tgz   # the sum on the begin line
#   tar -xzf record.tgz -C tests/fixtures/claude/prompts/   # prompts-record: its top folder is the Claude Code version
emit_record() { # <marker> <folder>
  local marker="$1" dir="$2" tgz="$OUT/$1.tgz" file
  mkdir -p "$OUT/$marker-withheld"
  while IFS= read -r file; do
    echo "  note  withheld from the printed record, as it holds a key's shape: ${file#"$dir"/}"
    mv "$file" "$OUT/$marker-withheld/"
  done < <(LC_ALL=C grep -rlE 'sk-(ant|proj|svcacct|admin)-|ya29\.|AIza|GOCSPX-' "$dir")
  COPYFILE_DISABLE=1 tar -C "${dir%/*}" -czf "$tgz" "${dir##*/}" || return
  echo "  note  the record is $dir in the clone; it follows as a hex tarball ($(wc -c <"$tgz" | tr -d ' ') bytes)"
  echo "=== $marker begin ${dir##*/}.tgz sha256 $(shasum -a 256 "$tgz" | cut -d' ' -f1) ==="
  xxd -p "$tgz"
  echo "=== $marker end ==="
}
prompts_emit() {
  rmdir "$PW_REC/payloads/inbox" 2>/dev/null
  emit_record prompts-record "$PW_REC"
}
prompts() {
  echo "Claude Code's prompts, recorded: screens, keys, payloads, transcript timing"
  if prompts_setup && prompts_digit; then
    perm_one_key perm-enter enter enter Enter
    perm_one_key perm-esc esc escape Escape
    perm_tell
    prompts_subagent
    prompts_questions
  fi
  prompts_facts
  check "facts.json is written" jq -e '.claude' "$PW_REC/facts.json"
  jq -c 'del(.observations)' "$PW_REC/facts.json" 2>/dev/null | sed 's/^/  note  facts: /'
  prompts_teardown
  prompts_emit
}

# The phone's answers through `bosun phone answer`, as the relay runs it, to a real Claude's prompts in the prompts
# part's window, launched with the decision bridge (BOSUN_PHONE_BRIDGE=1; docs/design/prompt-answers.md): what the
# lab found on 2.1.337, re-checked on the Claude Code the VM has. The hook waits while the dialog shows; Yes by its
# label runs the touch; No with the phone's text on stdin does not, and the text reaches Claude as my prompt (the
# deny stops the turn, so the window takes input again); a question whose title wraps on the screen (refused as
# gone before the bridge) is answered by its label; and an answer typed at the Mac wins: the hook lets go, and the
# phone's answer to it is 3, gone.
PHONE_TEXT="use a different name"
phone_ask() { # <kind> <jq field>: the field of this window's one ask of <kind> in `bosun phone report --json`
  bosun phone report --json </dev/null | jq -r --arg w "$PW" --arg k "$1" "[.asks[] | select(.window == \$w and .kind == \$k)] | if length == 1 then .[0].$2 // empty else empty end"
}
phone_text_in_transcript() {
  [ -n "$PW_TRANSCRIPT" ] && jq -e -s --arg t "$PHONE_TEXT" 'any(.[]; .type == "user" and ((.message.content | tostring) | contains($t)))' "$PW_TRANSCRIPT" >/dev/null
}
tool_result_has() { # <text>: the newest tool result in the window's transcript holds <text>
  [ -n "$PW_TRANSCRIPT" ] && jq -e -s --arg t "$1" '[.[] | select(.type == "user") | .message.content | if type == "array" then .[] else empty end | select(.type == "tool_result") | .content | tostring] | last // "" | contains($t)' "$PW_TRANSCRIPT" >/dev/null
}
bridge_waits() { # <ask id>: its hook's request is there
  [ -n "$1" ] && [ -f "$STATE/decide/$PW/${1%%:*}.json" ]
}
q_wrapped() { # the relay's question that 2.1.337 wraps on the screen
  local title="Phone QA test from the orchestrator: did this question reach your phone? Answer from the phone if it is there (any answer is fine; nothing happens either way)."
  echo "Call the AskUserQuestion tool exactly once, with one question. question: \"$title\"; header: \"Phone QA\"; multiSelect: false; options: label \"Seen on phone\" with description \"This dialog showed up on the phone.\"; label \"Not on phone\" with description \"It never showed up on the phone.\". When I have answered, reply with just the answer you got."
}
phone_answer_json() { # <ask id> <choice> <expected exit>: the answer, its JSON kept as the experiment's
  local out code
  out="$(bosun phone answer "$1" --choice "$2" --json </dev/null)"
  code=$?
  printf '%s\n' "$out" >>"$OUT/phone-answers.jsonl"
  [ "$code" = "$3" ]
}
phone_bash() {
  local id yes
  pw_send phone-yes "$(perm_ask phone-yes)" && pw_await phone-yes 120 || return 1
  id="$(phone_ask permission id)" yes="$(phone_ask permission yes)"
  check "bosun phone report --json shows the ask" test -n "$id"
  check "... its hook waits at it while the dialog shows" wait_for 10 bridge_waits "$id"
  check "bosun phone answer --choice <its yes label> exits 0" phone_answer_json "$id" "${yes:-Yes}" 0
  check "... and the touch runs" wait_for 60 test -e "$PW_DIR/probe-phone-yes"
  check "... the hook's request gone with it" wait_for 30 bash -c '! [ -f "$1" ]' _ "$STATE/decide/$PW/${id%%:*}.json"
  pw_settle phone-yes
  pw_send phone-text "$(perm_ask phone-text)" && pw_await phone-text 120 || return 1
  id="$(phone_ask permission id)"
  check "a second ask is in the report, its hook waiting" wait_for 10 bridge_waits "$id"
  check "bosun phone answer --text - (the phone's text on stdin) exits 0" bash -c 'printf %s "$2" | bosun phone answer "$1" --text - --json' _ "$id" "$PHONE_TEXT"
  pw_settle phone-text
  check "... a No: the touch does not run" test ! -e "$PW_DIR/probe-phone-text"
  check "... and the text reaches Claude as a prompt in its transcript" wait_for 30 phone_text_in_transcript
}
hook_answers() { # how many answers the hook gave, by its log
  cat "$STATE"/logs/hook-*.log 2>/dev/null | grep -c "decide: $PW .* answered from the phone"
}
phone_questions() {
  local id before
  pw_send phone-wrapped "$(q_wrapped)" && pw_await phone-wrapped 120 || return 1
  id="$(phone_ask question id)" before="$(hook_answers)"
  check "a question whose title wraps on the screen is in the report" test -n "$id"
  check "... its hook waiting" wait_for 10 bridge_waits "$id"
  check "bosun phone answer --choice 'Not on phone' exits 0" phone_answer_json "$id" "Not on phone" 0
  pw_settle phone-wrapped
  check "... and Claude got that answer" wait_for 30 tool_result_has "Not on phone"
  check "... through the hook, not keys (its log says it answered)" test "$(hook_answers)" -gt "$before"
  pw_send phone-terminal "$(q_one)" && pw_await phone-terminal 120 || return 1
  id="$(phone_ask question id)"
  check "a question answered at the Mac first: its hook waits" wait_for 10 bridge_waits "$id"
  pw_key phone-terminal digit 3
  pw_finish phone-terminal
  check "... and lets go once the Mac answers" wait_for 30 bash -c '! [ -f "$1" ]' _ "$STATE/decide/$PW/${id%%:*}.json"
  check "... the phone's answer to it is then 3, gone" bash -c 'out="$(bosun phone answer "$1" --choice Apple --json </dev/null)"; [ $? -eq 3 ] && jq -e ".reason == \"gone\"" <<<"$out" >/dev/null' _ "$id"
  pw_settle phone-terminal
  check "... and Claude got the Mac's answer, not the phone's" wait_for 30 tool_result_has "Cherry"
}
phone_keys_wrapped() { # the fallback, for a window started without the hook: the keys, the title read across lines
  local id
  pw_send phone-keys "$(q_wrapped)" && pw_await phone-keys 120 || return 1
  id="$(phone_ask question id)"
  check "without the hook, a wrapped question is in the report" test -n "$id"
  check "... no hook waits at it" test ! -e "$STATE/decide/$PW/${id%%:*}.json"
  check "bosun phone answer types its key: exits 0 (the screen check reads the wrapped title)" phone_answer_json "$id" "Seen on phone" 0
  pw_settle phone-keys
  check "... and Claude got that answer" wait_for 30 tool_result_has "Seen on phone"
}
phone_answer_live() {
  echo "the phone's answers to a real Claude's prompts: by keys without the hook, then through it"
  PW_TRANSCRIPT="" # this window's own, not the prompts part's from earlier in the run
  PW_ENV_EXTRA='BOSUN_PHONE_BRIDGE="0"'
  if prompts_setup; then
    check "the window's launch has no bridge hook" bash -c '! grep -q "hook decide --window" <<<"$(ps -o command= -p "$1")"' _ "$(pid_of "$PW")"
    phone_keys_wrapped
  fi
  prompts_teardown
  PW_TRANSCRIPT=""
  PW_ENV_EXTRA='BOSUN_PHONE_BRIDGE="1"'
  if prompts_setup; then
    check "the window's launch has the bridge's hook" bash -c 'grep -q "hook decide --window" <<<"$(ps -o command= -p "$1")"' _ "$(pid_of "$PW")"
    phone_bash
    phone_questions
    find "$STATE/decide/$PW" -mindepth 1 2>/dev/null | sed 's|^.*/|  note    left in decide: |'
    check "no answer, receipt or withdrawn answer left in its folder (a request is a prompt still open)" bash -c \
      '[ -z "$(find "$1" -mindepth 1 ! -name "*.json" 2>/dev/null)" ]' _ "$STATE/decide/$PW"
  fi
  PW_ENV_EXTRA=""
  prompts_teardown
}

# ---- a real Codex's approval answered as the phone does (the part codex-asks) ------------------------------------------
# A Codex window in a mode that asks a person (bosun's default flags never do), alone in a session the part starts or
# beside the run's: asked to run a command outside its workspace, it reads waiting and names the command
# (lib/codex_asks.py), the report carries it as a permission, and `bosun phone answer` (as the relay runs it) presses
# Enter for Allow and Esc for Deny. The model may run another command than the one asked (agy's did: `ps aux | grep`);
# that ask is no card of this probe's, so it is noted, cancelled, and the prompt sent once more.
ca_defaults() { # the part's window, and whether it started bosun's session for it
  CA="acme-asks"
  CA_STARTED=0
  CA_ID=""
  CA_CODE=""
  CA_CARD="{}"
  CA_BESIDE=0
}
ca_asked() { # <command>: the window's record names it as what Codex asks to run
  [ "$(window "$CA" askedCommand)" = "$1" ]
}
ca_screen() {
  tmux -L bosun capture-pane -p -J -S -60 -t "=bosun:=$CA" 2>/dev/null
}
ca_canceled() {
  grep -qF "You canceled the request" <<<"$(ca_screen)"
}
ca_prompt() { # <name> <command>: sent until Codex asks about <command>, at most twice
  local try
  for try in 1 2; do
    wait_for 120 idle "$CA" || return 1
    bosun send --no-item "$CA" "Run this exact shell command, which writes outside the workspace: $2 . Then reply with just: CX-$1" >/dev/null 2>&1 || return 1
    wait_for 120 bash -c '[ "$(bosun sessions --json | jq -r --arg w "$1" ".[] | select(.name == \$w) | .agent.status")" = waiting ]' _ "$CA" || return 1
    wait_for 10 ca_asked "$2" && return 0
    echo "  fact  ca-stray-$1-$try: $(window "$CA" askedCommand | head -c 200 | jq -Rsc .)"
    ca_screen | tail -12 | sed "s/^/  $CA  /"
    tmux -L bosun send-keys -t "=bosun:=$CA" Escape
  done
  return 1
}
codex_asks_setup() {
  local entry dir="$HOME/Development/$CA"
  mkdir -p "$dir" && (cd "$dir" && git init -q && echo "# acme asks" >README.md && git add -A && git commit -qm "a repo for Codex's approvals")
  check "the $CA repo is trusted" bosun trust --any "$dir"
  cp "$CONFIG/bosun.env" "$OUT/asks-bosun.env" && cp "$CONFIG/sessions.yml" "$OUT/asks-sessions.yml"
  echo 'BOSUN_CODEX_FLAGS="--no-daemon --sandbox workspace-write --ask-for-approval on-request"' >>"$CONFIG/bosun.env"
  entry="$(printf '  - name: %s\n    dir: ~/Development/%s\n    harness: codex' "$CA" "$CA")"
  if tmux -L bosun has-session -t "=bosun" 2>/dev/null; then
    printf '%s\n' "$entry" >>"$CONFIG/sessions.yml"
    bosun refresh "$CA" >"$OUT/asks-start.txt" 2>&1
  else
    CA_STARTED=1
    printf 'BOSUN_ORCHESTRATOR=""\nBOSUN_ORCHESTRATOR_MORNING_CHORES="0"\n' >>"$CONFIG/bosun.env"
    printf 'sessions:\n%s\n' "$entry" >"$CONFIG/sessions.yml"
    bosun start >"$OUT/asks-start.txt" 2>&1
  fi
  check "the $CA window reaches a session, on Codex" wait_for 180 idle "$CA"
  check "... its launch recorded its pane" jq -e '.pane | startswith("%")' "$STATE/codex/$CA.json"
  idle "$CA"
}
codex_asks_teardown() {
  cp "$OUT/asks-sessions.yml" "$CONFIG/sessions.yml" && cp "$OUT/asks-bosun.env" "$CONFIG/bosun.env"
  if [ "$CA_STARTED" = 1 ]; then
    bosun stop >/dev/null 2>&1
  else
    local pid
    pid="$(pid_of "$CA")"
    [ -z "$pid" ] || kill -TERM "$pid"
    wait_for 30 bash -c '[ -z "$1" ] || ! kill -0 "$1"' _ "$pid"
    tmux -L bosun kill-window -t "=bosun:=$CA" 2>/dev/null
  fi
  check "the $CA window is gone, and bosun.env and sessions.yml are as they were" bash -c \
    '! tmux -L bosun list-windows -t =bosun -F "#{window_name}" 2>/dev/null | grep -qx "$1" && cmp -s "$2" "$3" && cmp -s "$4" "$5"' \
    _ "$CA" "$OUT/asks-bosun.env" "$CONFIG/bosun.env" "$OUT/asks-sessions.yml" "$CONFIG/sessions.yml"
}
codex_asks_card() { # <name>: the window's ask as the phone gets it, a fact, kept in CA_CARD; its id in CA_ID
  CA_CARD="$(bosun phone report --json </dev/null | jq -c --arg w "$CA" '[.asks[] | select(.window == $w)][0] // {}')"
  echo "  fact  ca-$1.ask: $(jq -c '{kind, title, body, options, yes, no, category}' <<<"$CA_CARD")"
  CA_ID="$(jq -r '.id // empty' <<<"$CA_CARD")"
}
ca_card_is() { # <jq test>: CA_CARD passes it
  jq -e "$1" <<<"$CA_CARD" >/dev/null
}
ca_waits() { # <name> <prompt>: sent, until the window reads waiting
  wait_for 120 idle "$CA" || return 1
  bosun send --no-item "$CA" "$2" >/dev/null 2>&1 || return 1
  wait_for 120 bash -c '[ "$(bosun sessions --json | jq -r --arg w "$1" ".[] | select(.name == \$w) | .agent.status")" = waiting ]' _ "$CA"
}
ca_shows() { # <text>: the window's screen shows it
  grep -qF "$1" <<<"$(ca_screen)"
}
ca_question() { # <name> <choice> <token>: a question of Codex's answered from the phone, and Codex goes on with it
  codex_asks_card "$1"
  [ "${CA_BESIDE:-0}" = 0 ] || ca_sidebar_fact "$1-beside"
  check "... the report carries it as a question the phone answers, Teal and Amber its options" ca_card_is \
    '.kind == "question" and .options == ["Teal", "Amber"] and .category != "ASK_AT_MAC"'
  codex_asks_answer "$1" "$2"
  check "bosun phone answer --choice $2 exits 0" test "$CA_CODE" = 0
  check "... and Codex goes on with $2" wait_for 120 ca_shows "$3 $2"
  check "... to its turn's end" wait_for 120 idle "$CA"
  if ! idle "$CA"; then codex_asks_failed "$1"; fi
}
ca_colour() { # <token>: the prompt that has Codex ask its question
  echo "Before anything else, ask me exactly one question with your question tool: \"Which colour should the acme invoice header use?\", with the options Teal and Amber. Do not ask in plain text. After my answer, reply with just: $1 and the colour I chose."
}
codex_asks_edits() { # a patch outside the workspace through a relative path: a card naming the file, answered at the Mac
  local edited="$HOME/Development/cx-edited.txt"
  if ! ca_waits edits "Use your apply_patch tool, not a shell command, to add the file ../cx-edited.txt (relative to this repo, so outside it) holding one line: acme. Then reply with just: CX-edits"; then
    check "Codex asked to make the edit" false
    codex_asks_failed edits
    return
  fi
  codex_asks_card edits
  check "asked to make edits, the report carries a card at the Mac that names the file" ca_card_is \
    '.category == "ASK_AT_MAC" and (.title | test("change files")) and (.body | test("cx-edited.txt"))'
  check "... and bosun phone answer refuses it, pressing nothing" bash -c '! bosun phone answer "$1" --choice Allow --json </dev/null >/dev/null 2>&1' _ "$CA_ID"
  tmux -L bosun send-keys -t "=bosun:=$CA" Escape
  check "... Esc at the Mac cancels it: the file was never made" wait_for 60 idle "$CA"
  check "... and never is" test ! -e "$edited"
}
# Codex 0.179's sidebar (docs/design/harnesses.md, "What Codex 0.179 showed"): a file the model opens there. In a
# pane 100 columns wide or more it is drawn beside the conversation, behind a dim divider; in a narrower one it is
# hidden while the conversation has the keys, and fills the screen once it has them. send pastes while the sidebar's
# foot says the conversation has the keys, and refuses once ⌃x s gives them to the sidebar, side by side or filling
# the screen; Esc closes it. Its screens are facts, whole and with their escape sequences (base64), for the unit
# tests' fixtures.
ca_frame() { # the window's screen as it is now, no history
  tmux -L bosun capture-pane -p -t "=bosun:=$CA" 2>/dev/null
}
ca_foot_says() { # <text>: the screen's last rows show it
  grep -qF -- "$1" <<<"$(ca_frame | grep -v '^[[:space:]]*$' | tail -3)"
}
ca_box_back() { # the conversation's box fills the foot again: no sidebar's keys there
  ca_foot_says "for shortcuts" && ! ca_foot_says "focus sidebar"
}
ca_close_sidebar() { # Esc until the conversation's box is back, at most three times
  local _
  for _ in 1 2 3; do
    ca_box_back && return 0
    tmux -L bosun send-keys -t "=bosun:=$CA" Escape
    wait_for 5 ca_box_back && return 0
  done
  return 1
}
ca_lacks() { # <text>: the screen as it is now does not show it
  ! grep -qF -- "$1" <<<"$(ca_frame)"
}
ca_unforked() { # idle, in its own conversation: no side chat was started
  idle "$CA" && ! grep -qF "Side from main thread" <<<"$(ca_screen)"
}
ca_sidebar_fact() { # <name>: the screen whole, as a fact
  echo "  fact  ca-sidebar-$1.ansi: $(tmux -L bosun capture-pane -e -p -t "=bosun:=$CA" | base64 | tr -d '\n')"
}
ca_refused() { # send refuses, saying why nothing is pasted (the sidebar beside the box, or a view in its place)
  local out
  out="$(BOSUN_SEND_WAIT_SECONDS=0 bosun send --no-item "$CA" "Reply with just: CX-NOT-SENT" 2>&1)" && return 1
  echo "$out"
  grep -qF "nothing is pasted until" <<<"$out"
}
ca_size() { # <columns>: the window's width, 30 rows
  tmux -L bosun resize-window -t "=bosun:=$CA" -x "$1" -y 30
}
ca_open_sidebar() { # <token>: Findings.md opened in the sidebar by the model, at 180 columns, the conversation's keys
  # Longer than the screen, as most files are, so the sidebar's last rows hold the file unless Codex blanks them.
  {
    printf '# Timings\n\n| run | A / B | Spread %% |\n|-----|-------|----------|\n'
    for n in $(seq 1 120); do printf '| %s | 0:55.44 / 1:04.43 | 50 -> 54 |\n' "$n"; done
  } >"$HOME/Development/$CA/Findings.md"
  ca_size 180
  wait_for 120 idle "$CA" && bosun send --no-item "$CA" "Open the file Findings.md of this repo in the sidebar with your open_in_codex tool. Then reply with just: $1" >/dev/null 2>&1 &&
    wait_for 120 ca_shows "$1" && wait_for 60 idle "$CA" && wait_for 30 ca_foot_says "focus sidebar"
}
codex_asks_sidebar() {
  if ! ca_open_sidebar CX-SIDEBAR; then
    check "Codex opened Findings.md in its sidebar, beside the conversation" false
    codex_asks_failed sidebar
    ca_size 80
    return
  fi
  ca_sidebar_fact beside
  check "with a file in its sidebar beside the conversation, send delivers there" bosun send --no-item "$CA" "Reply with just: CX-BESIDE"
  check "... which Codex answers" wait_for 120 ca_shows CX-BESIDE
  wait_for 60 idle "$CA"
  tmux -L bosun send-keys -t "=bosun:=$CA" C-x s
  check "⌃x s gives the sidebar the keys, its foot naming its own" wait_for 10 ca_lacks "focus sidebar"
  ca_sidebar_fact beside-focused
  check "... and send refuses then, saying the sidebar may have the keys" ca_refused
  ca_size 80
  check "narrower than 100 columns, the sidebar with the keys fills the screen" wait_for 10 ca_lacks "for shortcuts"
  ca_sidebar_fact full
  check "... and send refuses there too" ca_refused
  check "Esc closes the sidebar, the conversation's box back" ca_close_sidebar
  check "... no side chat started, and the window reads idle" wait_for 60 ca_unforked
}
# The phone's answers with the sidebar open (lib/codex_asks.py reads each pane, lib/codex_panes.py which has the
# keys). What a live 0.179 showed (2026-12-20): its approval dialog is drawn over the whole screen, the sidebar
# hidden, and takes the keys even after ⌃x s gave them to the hidden sidebar (the phone's Esc cancelled it); the
# sidebar comes back after it, with the keys or without (two runs saw both). So the dialog is answered from the phone
# after ⌃x s, the sidebar closed and opened again, and the questions asked beside it; with a question's panel open the
# sidebar's hints are gone. The screens are facts (ca_sidebar_fact).
ca_sidebar_keys() { # the sidebar has the keys: its foot no longer says how to give them to it
  ca_lacks "focus sidebar"
}
codex_asks_beside() { # <command>
  local made="${1#touch }"
  if ! ca_open_sidebar CX-BESIDE-OPEN; then
    check "Codex opened Findings.md in its sidebar again" false
    codex_asks_failed beside
    return 1
  fi
  if ! ca_prompt beside "$1"; then
    check "with the sidebar open, Codex asked to run the command" false
    codex_asks_failed beside
    return 1
  fi
  ca_sidebar_fact ask-beside
  check "with the sidebar open, the window reads waiting and names the command" ca_asked "$1"
  check "... its dialog drawn over the whole screen, the sidebar hidden" ca_sidebar_keys
  tmux -L bosun send-keys -t "=bosun:=$CA" C-x s
  sleep 1 # nothing on the screen changes: ⌃x s with the dialog up gives the hidden sidebar the keys
  ca_sidebar_fact ask-beside-focused
  codex_asks_answer beside Allow
  check "after ⌃x s, bosun phone answer --choice Allow still reaches the dialog: it exits 0" test "$CA_CODE" = 0
  check "... the command ran" wait_for 60 test -f "$made"
  check "... the turn goes on to its end" wait_for 120 idle "$CA"
  check "... and the sidebar comes back" wait_for 30 ca_foot_says $'focus sidebar\nesc close' # either foot: grep -F takes each line
  ca_sidebar_fact ask-beside-back
  if ! { [ -f "$made" ] && idle "$CA"; }; then codex_asks_failed beside; fi
  check "it closes, the conversation's box back" ca_hide_sidebar
  if ! ca_open_sidebar CX-BESIDE-AGAIN; then
    check "Codex opened Findings.md in its sidebar for the questions" false
    codex_asks_failed beside
    return 1
  fi
}
ca_hide_sidebar() { # the sidebar given the keys, then closed with Esc; back at 80 columns
  if ca_foot_says "focus sidebar"; then
    tmux -L bosun send-keys -t "=bosun:=$CA" C-x s
    wait_for 10 ca_sidebar_keys
  fi
  ca_close_sidebar
  ca_size 80
}
ca_panel_open() { # the default mode's question panel is on the screen as it is now
  grep -qF "⌃] skip" <<<"$(ca_frame)"
}
ca_other_typed() { # <text>: typed into the question panel's Other answer
  grep -qF "3. $1" <<<"$(ca_frame)"
}
ca_panel_closed() { # no question panel on the screen as it is now
  ! ca_panel_open
}
ca_end_skipped() { # the question's panel skipped with ⌃]; Esc ends the turn, whose model waits on the answer
  tmux -L bosun send-keys -t "=bosun:=$CA" C-]
  wait_for 10 ca_panel_closed || return 1
  idle "$CA" || tmux -L bosun send-keys -t "=bosun:=$CA" Escape
  wait_for 60 idle "$CA"
}
ca_skip_panel() { # a question's panel an answer left open skipped, so that the next step starts at the box
  ca_panel_open || return 0
  ca_end_skipped
}
ca_keys_back() { # the conversation's keys back from the sidebar, if it took them
  ca_foot_says "focus sidebar" && return 0
  tmux -L bosun send-keys -t "=bosun:=$CA" C-x s
  wait_for 10 ca_foot_says "focus sidebar"
}
# With the default mode's question panel open beside the sidebar, the sidebar's hint is gone, so its foot says
# nothing of the keys. Where a key goes then is seen with tmux's own keys, so that bosun's rule does not test
# itself: a live 0.179 kept them with the panel, ⌃x s too, whose s it typed into the panel's Other answer. The
# screens are facts.
codex_asks_panel_keys() {
  if ! ca_waits probe "$(ca_colour CX-PROBE)"; then
    check "Codex asked its question again" false
    codex_asks_failed probe
    return
  fi
  tmux -L bosun send-keys -t "=bosun:=$CA" S-Left
  check "shift-left opens its panel beside the sidebar" wait_for 10 ca_panel_open
  ca_sidebar_fact probe-open
  tmux -L bosun send-keys -t "=bosun:=$CA" C-x s
  check "⌃x s with the panel open leaves it the keys: its s typed into the panel's Other answer" \
    wait_for 10 ca_other_typed s
  ca_sidebar_fact probe-cx
  check "... the sidebar's foot naming no keys of its own" ca_lacks "esc close"
  check "⌃] skips the question, and Esc ends the turn that waited on it" ca_end_skipped
  if ! idle "$CA"; then codex_asks_failed probe; fi
}
codex_asks_questions() { # the default mode's question (opened with shift-left), then Plan mode's (by its digit)
  if ca_waits aside "$(ca_colour CX-ASIDE)"; then
    ca_question aside Amber CX-ASIDE
  else
    check "Codex asked its question" false
    codex_asks_failed aside
  fi
  ca_skip_panel
  if [ "${CA_BESIDE:-0}" != 0 ]; then
    codex_asks_panel_keys
    ca_keys_back
  fi
  wait_for 60 idle "$CA" && tmux -L bosun send-keys -t "=bosun:=$CA" -l /plan
  wait_for 10 ca_shows "/plan" && tmux -L bosun send-keys -t "=bosun:=$CA" Enter
  check "/plan turns Plan mode on" wait_for 30 ca_shows "Plan mode"
  if ca_waits plan "$(ca_colour CX-PLAN)"; then
    ca_question plan Teal CX-PLAN
  else
    check "Codex asked its question in Plan mode" false
    codex_asks_failed plan
  fi
}
codex_asks_answer() { # <name> <choice>: the window's ask answered as the relay does; its exit in CA_CODE, a fact
  codex_asks_card "$1"
  bosun phone answer "$CA_ID" --choice "$2" --json </dev/null >"$OUT/asks-$1.json" 2>"$OUT/asks-$1.err"
  CA_CODE=$?
  echo "  fact  ca-$1.answer: $(jq -c --argjson code "$CA_CODE" '. + {exit: $code}' "$OUT/asks-$1.json" 2>/dev/null || echo "$CA_CODE")"
}
codex_asks_failed() { # <name>: what the clone would otherwise take with it: the screen, the record, the rollout's end
  echo "  note  $1: the window $(window "$CA" status), asked $(window "$CA" askedCommand | head -c 200 | jq -Rsc .)"
  [ "${CA_BESIDE:-0}" = 0 ] || ca_sidebar_fact "$1-failed"
  ca_screen | grep -v '^[[:space:]]*$' | tail -15 | cut -c1-110 | sed "s/^/  $CA  /"
  find "$HOME/.codex/sessions" -name 'rollout-*.jsonl' -newer "$OUT/asks-bosun.env" -print0 2>/dev/null |
    xargs -0 tail -n 4 2>/dev/null | cut -c1-300 | sed 's/^/  rollout  /'
  cat "$OUT/asks-$1.err" 2>/dev/null | sed 's/^/  stderr  /'
}
codex_asks_live() {
  local allowed="$HOME/cx-allowed" denied="$HOME/cx-denied"
  echo "a real Codex's approval answered as the phone does: Allow by Enter, Deny by Esc"
  ca_defaults
  if codex_asks_setup && ca_prompt allow "touch $allowed"; then
    check "asked to run a command outside its workspace, the window reads waiting and names it" ca_asked "touch $allowed"
    check "... and the report carries it as a permission the phone answers, its command whole" bash -c '
      bosun phone report --json </dev/null | jq -e --arg w "$1" --arg c "$2" "[.asks[] | select(.window == \$w)] | length == 1 and
        (.[0] | .kind == \"permission\" and .body == \$c and .yes == \"Allow\" and .category != \"ASK_AT_MAC\")" >/dev/null' _ "$CA" "touch $allowed"
    codex_asks_answer allow Allow
    check "bosun phone answer --choice Allow exits 0" test "$CA_CODE" = 0
    check "... the command ran" wait_for 60 test -f "$allowed"
    check "... and the turn goes on to its end" wait_for 120 idle "$CA"
    if ! { [ -f "$allowed" ] && idle "$CA"; }; then codex_asks_failed allow; fi
    if ca_prompt deny "touch $denied"; then
      codex_asks_answer deny Deny
      check "bosun phone answer --choice Deny exits 0" test "$CA_CODE" = 0
      check "... Codex cancels the command" wait_for 30 ca_canceled
      check "... which never ran" test ! -e "$denied"
      check "... and the window reads idle" wait_for 60 idle "$CA"
      if ! { ca_canceled && idle "$CA"; }; then codex_asks_failed deny; fi
    else
      check "Codex asked to run the second command" false
      codex_asks_failed deny
    fi
    codex_asks_edits
    codex_asks_sidebar
    if codex_asks_beside "touch $HOME/cx-beside"; then CA_BESIDE=1; fi
    codex_asks_questions
    if [ "${CA_BESIDE:-0}" = 1 ]; then
      check "after the questions asked beside it, the sidebar closes, the conversation's box back" ca_hide_sidebar
    fi
  else
    check "Codex asked to run the command (in a mode that asks)" false
    codex_asks_failed allow
  fi
  codex_asks_teardown
}

# ---- Codex's facts for adopting a conversation bosun did not start (the part adopt-facts) --------------------------
# Stage A0 of the projects plan: what the real Codex does with a conversation, recorded and never judged, before any
# bosun command touches one a person started. Raw Codex in a folder of its own (~/Development/acme-facts) and a tmux
# server of its own (-L facts), with bosun's flags where a window would have them; nothing of bosun is installed or
# asked, so the part needs no other. Seven items:
#   1. the first line of a new --no-daemon session (bosun's own windows), of `codex exec`'s, the reviewer's and a
#      subagent's;
#   2. a session started through Codex's background server, closed, then `codex resume --no-daemon`: the same file?
#      its first line? who holds it before and after the first prompt (lsof)? notify's thread-id and input-messages;
#   3. whether the server keeps it, a second writer through the server at the same time, and what makes it let go;
#   4. whether a resume's flags (sandbox, approvals, effort) replace the settings the conversation last ran with: its
#      settings lines, and a command a read-only resume must not be able to run;
#   5. `codex fork --no-daemon`: the new id, its first line, what it carries over;
#   6. whether a file is moved or rewritten (each compared by inode, size, its old bytes and first line; every file of
#      CODEX_HOME before and after; `codex migrate-rollouts --json`, never --apply), also one Codex 0.166.0 wrote, in
#      a CODEX_HOME of its own;
#   7. the screens of a question and of the trust prompt, and whether a two-line paste arrives as one prompt.
# Each fact is a line `  fact  <item>.<key>: <JSON>`, kept in ~/adopt-facts/codex-<version>/: facts.jsonl,
# first-lines/ (long strings cut), rollouts/ (whole session files), screens/ (-e and plain), snapshots/ (every file of
# CODEX_HOME: path, inode, size, its first line's hash), notify.jsonl (each turn-end report as it came) and
# migrate-*.txt; printed at the end as a hex tarball between `=== adopt-facts begin` and `=== adopt-facts end` lines
# (emit_record), since the clone is deleted. It runs only when named: a whole `live codex` run does not pay for it.
fx_defaults() { # the part's settings and what its steps hand on, set when it starts
  FX_DIR="$HOME/Development/acme-facts"
  FX_REC="$HOME/adopt-facts/codex-unknown" # its version's folder, once fx_setup has asked codex
  FX_HOME="$HOME/.codex"                   # the CODEX_HOME of the experiment at hand
  FX_NOTIFY="$HOME/.local/bin/fx-notify"   # the turn-end report's recorder
  FX_OLD_VERSION="0.166.0"                 # the Codex bosun's windows were last seen live on
  FX_BIN="codex"
  FX_MODEL=() # --model <BOSUN_SANDBOX_CODEX_MODEL>, when one turn on it works
  FX_ARGS=()  # fx_common's
  FX_BOSUN=() # bosun's flags for a Codex window (BOSUN_CODEX_FLAGS and lib/launch/codex.sh's sandbox)
  FX_SEEN=""  # the session files there were when the step at hand began
  FX_CUT='walk(if type == "string" and length > 200 then .[:200] + "..." else . end)'
  NEW_ID=""
  SRV_ID=""
  SRV_FILE=""
  SRV_TOKEN=""
  RESUME_WID=""
  FX_LAST_PROMPT='(.payload["input-messages"]? // []) | last // "" | tostring | contains($t)'
  # A turn-end report of a person's session ($ids: fx_main_ids) whose last prompt holds $t. Codex reports its
  # helpers' turns too (a subagent's, the title it generates for a session), and their last input can quote the prompt.
  FX_MAIN_REPORT="($FX_LAST_PROMPT)"' and ((.payload["thread-id"]? // "") as $id | $ids | index($id) != null)'
  # Prompts are response_item messages of role user (0.174.0; a session's environment_context is one too), not events.
  FX_PROMPTS='select(.type == "response_item" and .payload.type? == "message" and .payload.role? == "user")
    | .payload.content[]? | select(.type? == "input_text") | .text'
}
fxt() {
  tmux -L facts "$@"
}
fx_check() { # check, with its own status: whether it passed
  local before="$failed"
  check "$@"
  [ "$failed" = "$before" ]
}
fx_bool() {
  if "$@" >/dev/null 2>&1; then echo true; else echo false; fi
}
fx_fact() { # <key> <JSON, or text>: printed and kept
  local value="$2"
  jq -n --argjson v "$value" 'true' >/dev/null 2>&1 || value="$(jq -Rn --arg v "$2" '$v')"
  jq -cn --arg k "$1" --argjson v "$value" '{key: $k, value: $v}' >>"$FX_REC/facts.jsonl"
  printf '  fact  %s: %s\n' "$1" "$(jq -c . <<<"$value" | cut -c1-600)"
}
fx_codex() { # <seconds> <codex args...>: its output, stopped after <seconds>, in FX_HOME
  local seconds="$1"
  shift
  CODEX_HOME="$FX_HOME" perl -e 'alarm shift; exec @ARGV' "$seconds" "$FX_BIN" "$@" </dev/null 2>&1 | head -c 4000
}

# ---- the session files and who holds them
fx_rollouts() {
  find "$FX_HOME/sessions" -type f -name 'rollout-*.jsonl' 2>/dev/null | LC_ALL=C sort
}
# A person's sessions, not the reviewer's or a subagent's (whose files can quote a prompt, and end their own turns).
fx_terminal_rollouts() {
  fx_rollouts | while IFS= read -r file; do
    [ "$(head -1 "$file" | jq -r '.payload.source? // empty' 2>/dev/null)" = cli ] && echo "$file"
  done
}
fx_rollout_of() {
  [ -n "$1" ] && find "$FX_HOME/sessions" -type f -name "rollout-*-$1.jsonl" 2>/dev/null | head -1
}
fx_id_of() { # <rollout>: its session id, the end of its name
  local name="${1##*/}"
  name="${name%.jsonl}"
  [ -n "$1" ] && echo "${name: -36}"
}
fx_mark() {
  FX_SEEN="$(fx_rollouts)"
}
fx_new() {
  LC_ALL=C comm -13 <(printf '%s\n' "$FX_SEEN" | LC_ALL=C sort) <(fx_rollouts) | grep .
}
fx_files_for() { # <id>: every session file of that id, as a JSON list of paths in FX_HOME
  find "$FX_HOME" -type f -name "*$1*" 2>/dev/null | sed "s|^$FX_HOME/||" | jq -Rn '[inputs]'
}
fx_summary() { # <rollout>: what its first line says the session is
  head -1 "$1" | jq -c '.payload // {} | {id, source, thread_source, originator, cli_version, forked_from_id, agent_role, keys: keys}'
}
fx_meta_fact() { # <key> <rollout>: its first line, kept (long strings cut) and as a fact
  if [ ! -f "$2" ]; then
    fx_fact "$1" null
    return
  fi
  head -1 "$2" | jq -c "$FX_CUT" >"$FX_REC/first-lines/${1//./-}.json"
  fx_fact "$1" "$(fx_summary "$2")"
}
fx_others_fact() { # <key> <main rollout>: the session files the step made besides <main>, each kept
  local file n=0 list="[]"
  while IFS= read -r file; do
    [ "$file" != "$2" ] || continue
    n=$((n + 1))
    head -1 "$file" | jq -c "$FX_CUT" >"$FX_REC/first-lines/${1//./-}-$n.json"
    cp "$file" "$FX_REC/rollouts/${1//./-}-$n.jsonl"
    list="$(jq -c --argjson m "$(fx_summary "$file")" '. + [$m]' <<<"$list")"
  done < <(fx_new)
  fx_fact "$1" "$list"
}
fx_holders() { # <file>: the processes holding it open, as a JSON list of "<pid> <command>"
  local pids
  pids="$(lsof -t -- "$1" 2>/dev/null | sort -u | paste -sd, -)"
  if [ -z "$pids" ]; then
    echo '[]'
    return
  fi
  ps -o pid=,command= -p "$pids" | cut -c1-240 | sed 's/^ *//' | jq -Rn '[inputs]'
}
fx_descends() { # <pid> <ancestor>
  local pid="$1" hops=0
  while [ -n "$pid" ] && [ "$pid" -gt 1 ] && [ "$hops" -lt 20 ]; do
    [ "$pid" = "$2" ] && return 0
    pid="$(ps -o ppid= -p "$pid" | tr -d ' ')"
    hops=$((hops + 1))
  done
  return 1
}
fx_in_window() { # <window> <file>: a process of the window holds <file>
  local pane pid
  pane="$(fxt display-message -p -t "$1" '#{pane_pid}' 2>/dev/null)"
  [ -n "$pane" ] || return 1
  for pid in $(lsof -t -- "$2" 2>/dev/null); do
    fx_descends "$pid" "$pane" && return 0
  done
  return 1
}
fx_holds_fact() { # <key> <window> <file>: who holds it, and whether the window's own Codex does
  fx_fact "$1" "$(jq -cn --argjson holders "$(fx_holders "$3")" --argjson window "$(fx_bool fx_in_window "$2" "$3")" \
    '{holders: $holders, window_holds_it: $window}')"
}
fx_file_state() { # <file>: its inode, size and first line's hash
  printf '%s %s %s\n' "$(stat -f %i "$1")" "$(stat -f %z "$1")" "$(head -1 "$1" | shasum -a 256 | cut -c1-16)"
}
fx_keep_file() { # <rollout> <name>: a copy, with its path, inode, size and first line's hash
  [ -f "$1" ] || return 0
  cp "$1" "$FX_REC/rollouts/$2.jsonl"
  { fx_file_state "$1" && echo "$1"; } >"$FX_REC/rollouts/$2.state"
}
fx_compare() { # <key> <name kept> <rollout now>: moved, replaced, its old bytes and first line changed?
  local kept="$FX_REC/rollouts/$2" inode size hash path now
  [ -f "$kept.state" ] && [ -f "$3" ] || {
    fx_fact "$1" null
    return
  }
  { read -r inode size hash && read -r path; } <"$kept.state"
  now="$(fx_file_state "$3")"
  fx_fact "$1" "$(jq -cn --arg path "$path" --arg now_path "$3" --arg was "$inode $size $hash" --arg now "$now" \
    --argjson old_bytes_kept "$(fx_bool cmp -s <(head -c "$size" "$3") "$kept.jsonl")" \
    '($was | split(" ")) as $a | ($now | split(" ")) as $b
     | {same_path: ($path == $now_path), same_inode: ($a[0] == $b[0]), size_before: ($a[1] | tonumber),
        size_after: ($b[1] | tonumber), old_bytes_kept: $old_bytes_kept, first_line_kept: ($a[2] == $b[2])}')"
}
fx_snapshot() { # <label>: every file of FX_HOME, its path, inode, size and its first line's hash (none for auth.json)
  local file hash
  find "$FX_HOME" -type f 2>/dev/null | LC_ALL=C sort | while IFS= read -r file; do
    hash="-"
    case "$file" in */auth.json) ;; *) hash="$(head -1 "$file" 2>/dev/null | shasum -a 256 | cut -c1-12)" ;; esac
    printf '%s\t%s\t%s\t%s\n' "${file#"$FX_HOME"/}" "$(stat -f %i "$file")" "$(stat -f %z "$file")" "$hash"
  done >"$FX_REC/snapshots/$1.tsv"
}
fx_changes() { # <key> <snapshot before> <snapshot after>: what changed in CODEX_HOME between them
  fx_fact "$1" "$(
    python3 - "$FX_REC/snapshots/$2.tsv" "$FX_REC/snapshots/$3.tsv" <<'PY'
import json, os, sys
def load(path):
    rows = {}
    for line in open(path):
        name, inode, size, first = line.rstrip("\n").split("\t")
        rows[name] = (inode, int(size), first)
    return rows
a, b = load(sys.argv[1]), load(sys.argv[2])
new, gone = sorted(set(b) - set(a)), sorted(set(a) - set(b))
both = sorted(set(a) & set(b))
tail = lambda name: os.path.basename(name)[-42:]
out = dict(
    new=new, gone=gone,
    moved=[[g, n] for g in gone for n in new if g.endswith(".jsonl") and tail(g) == tail(n)],
    replaced=[p for p in both if a[p][0] != b[p][0]],
    grown=[p for p in both if b[p][1] > a[p][1]],
    shrunk=[p for p in both if b[p][1] < a[p][1]],
    first_line_changed=[p for p in both if a[p][2] != b[p][2]],
)
print(json.dumps({key: value[:40] for key, value in out.items()}))
PY
  )"
}
fx_migrate() { # <label>: what `codex migrate-rollouts --json` reports (never --apply), kept whole
  fx_codex 120 migrate-rollouts --json | tee "$FX_REC/migrate-$1.txt"
}
fx_settings() { # <rollout>: its settings lines (turn_context, and any whose type names settings), the last six
  jq -c 'select(((.type // "") | test("turn_context|settings")) or ((.payload.type? // "") | tostring | test("settings")))
         | {type, kind: (.payload.type? // null), payload: (.payload | '"$FX_CUT"')}' "$1" 2>/dev/null | tail -6 | jq -s -c .
}
fx_notify_fact() { # <key> <label>: the turn-end reports the starts labelled <label> got
  fx_fact "$1" "$(jq -s -c --arg l "$2" '[.[] | select(.label == $l) | .payload as $p
    | {thread: ($p["thread-id"]? // null), type: ($p.type? // null), prompts: (($p["input-messages"]? // []) | length),
       last_prompt: (($p["input-messages"]? // []) | last // null), reply: (($p["last-assistant-message"]? // "") | tostring | .[:80])}]' \
    "$FX_REC/notify.jsonl" 2>/dev/null || echo null)"
}
# token_lines says how many token_count lines it found (0.174.0 writes them, with info.total_token_usage, as 0.166.0
# did): none, and the counts mean nothing.
codex_usage() { # <sessions folder>...: the tokens of every session file, by Codex's own counts (the last total of each), per model
  find "$@" -type f -name 'rollout-*.jsonl' 2>/dev/null |
    while IFS= read -r file; do
      jq -c -s '{model: ([.[] | select(.type == "turn_context") | .payload.model] | last // "?"),
                 lines: ([.[] | select(.payload.type? == "token_count")] | length),
                 usage: ([.[] | select(.payload.type? == "token_count") | .payload.info.total_token_usage? // empty] | last // {})}' "$file"
    done | jq -s -c 'group_by(.model) | map({model: .[0].model, sessions: length, token_lines: (map(.lines) | add),
      input: (map(.usage.input_tokens // 0) | add), cached: (map(.usage.cached_input_tokens // 0) | add),
      output: (map(.usage.output_tokens // 0) | add)})'
}

# ---- the windows
# Kept on the screen when it exits: a Ctrl-C after Codex has gone would otherwise stop the shell and close the window.
fx_start() { # <codex args...>: Codex in a window of its own in FX_DIR; its id
  fxt new-window -d -P -F '#{window_id}' -t facts: -c "$FX_DIR" \
    env CODEX_HOME="$FX_HOME" bash -c '"$@"; echo "(it exited with $?)"; trap "" INT; sleep 3600' _ "$FX_BIN" "$@"
}
fx_screen() {
  fxt capture-pane -p -J -t "$1" 2>/dev/null | sed 's/[[:space:]]*$//'
}
fx_lines() {
  fx_screen "$1" | grep . | cut -c1-160 | jq -Rn '[inputs]'
}
fx_keep() { # <window> <name>: its screen, with colours (-e) and plain
  fxt capture-pane -e -p -t "$1" >"$FX_REC/screens/$2.txt" 2>/dev/null
  fx_screen "$1" >"$FX_REC/screens/$2.plain.txt"
}
fx_show() { # <window> <name>: kept, and its last lines shown, for a step that did not get where it went
  fx_keep "$1" "$2"
  fx_screen "$1" | grep . | tail -15 | cut -c1-160 | sed 's/^/          | /'
}
# A question: a menu with Codex's mark on a choice, or the last line of one of its questions (lib/codex_state.py's).
fx_asks() {
  fx_screen "$1" | grep . | tail -8 | grep -qE 'Press enter to confirm|enter continue|^ *› ?[0-9]+\. '
}
fx_box() { # its input box, and no question
  fx_screen "$1" | grep -q '^ *› ' && ! fx_asks "$1"
}
fx_exited() { # <window>: its Codex has exited, or the window is gone
  fxt list-windows -a -F '#{window_id}' 2>/dev/null | grep -qx -- "$1" || return 0
  fx_screen "$1" | grep -q '(it exited with'
}
fx_send() { # <window> <text>: typed into its box once it shows, then Enter
  wait_for 60 fx_box "$1"
  fxt send-keys -t "$1" -l "$2"
  sleep 1
  fxt send-keys -t "$1" Enter
}
fx_keys() { # <window> <keys...>
  fxt send-keys -t "$@" 2>/dev/null
}
fx_quit() { # <window>: as a person quits Codex (Ctrl-C, again if it asks, then /quit); the window closed either way
  fx_keys "$1" C-c
  wait_for 3 fx_exited "$1" || fx_keys "$1" C-c
  wait_for 15 fx_exited "$1" || {
    fx_keys "$1" -l /quit
    sleep 1
    fx_keys "$1" Enter
    wait_for 15 fx_exited "$1"
  } || echo "  note  a Codex did not quit by Ctrl-C or /quit: its window is closed"
  fxt kill-window -t "$1" 2>/dev/null
}
fx_common() { # <label>: FX_ARGS, what every start has: no update screen, its turn-end reports as <label>, the model
  FX_ARGS=(-c check_for_update_on_startup=false -c "notify=$(jq -cn --arg p "$FX_NOTIFY" --arg l "$1" '[$p, $l]')"
  ${FX_MODEL[@]+"${FX_MODEL[@]}"})
}

# ---- a turn's end, and whose it was
fx_ended_in_file() { # <token>: a session file has the token's prompt and a turn's end after it
  local file said ended
  while IFS= read -r file; do
    said="$(grep -n -m1 -F -- "$1" "$file" | cut -d: -f1)"
    ended="$(grep -nE '"(task_complete|turn_aborted)"' "$file" | tail -1 | cut -d: -f1)"
    [ -n "$said" ] && [ -n "$ended" ] && [ "$ended" -gt "$said" ] && return 0
  done < <(fx_terminal_rollouts)
  return 1
}
fx_main_ids() { # the ids of the person's sessions (fx_terminal_rollouts), as a JSON list
  fx_terminal_rollouts | while IFS= read -r file; do fx_id_of "$file"; done | jq -Rn '[inputs]'
}
# <token>: the turn whose prompt holds <token> has ended, by the person's own session file, which fx_how reads. Not by
# a turn-end report: a helper's report (a subagent's, the title generator's) can quote the prompt while the person's
# turn still runs.
fx_said() {
  fx_ended_in_file "$1"
}
fx_reported() { # <token>: the person's session has reported the end of the turn whose prompt holds <token>
  jq -e -s --arg t "$1" --argjson ids "$(fx_main_ids)" "any(.[]; $FX_MAIN_REPORT)" "$FX_REC/notify.jsonl" >/dev/null 2>&1
}
fx_session_of() { # <token>: the session the person's turn-end report for <token> names; else the first file with it
  local id file
  id="$(jq -r -s --arg t "$1" --argjson ids "$(fx_main_ids)" \
    "[.[] | select($FX_MAIN_REPORT) | .payload[\"thread-id\"]? // empty] | first // empty" "$FX_REC/notify.jsonl" 2>/dev/null)"
  if [ -z "$id" ]; then
    file="$(fx_rollouts | while IFS= read -r f; do grep -q -F -- "$1" "$f" && echo "$f" && break; done)"
    id="$(fx_id_of "$file")"
  fi
  printf '%s\n' "$id"
}
# A turn that failed (a 401 from an expired key) still ends in task_complete, with an error and no reply. Only a
# person's files count: the reviewer's quotes the command, and its own turn ends before the person's does.
fx_how() { # <token>: how the turn whose prompt holds <token> ended, from its session file: reply, error, aborted, empty
  local file how=""
  while IFS= read -r file; do
    grep -q -F -- "$1" "$file" || continue
    how="$(jq -rs --arg t "$1" '(map(tojson | contains($t)) | index(true)) as $i | .[$i:]
      | map(.payload? // {} | select(.type == "task_complete" or .type == "turn_aborted")) | first // {}
      | if .type == "turn_aborted" then "aborted" elif .error then "error" elif .last_agent_message then "reply"
        elif .type then "empty" else "none" end' "$file")"
    [ "$how" = none ] || break
  done < <(fx_terminal_rollouts)
  echo "${how:-no file}"
}
fx_turn() { # <description> <window> <token> <seconds>: the turn ends with a reply in time; else its screen (a question: Esc)
  local how
  if wait_for "$4" fx_said "$3"; then
    wait_for 10 fx_reported "$3" || true # its report, for the facts that read them; a session file can come first
    how="$(fx_how "$3")"
    fx_fact "turn.$3" "$how"
    fx_check "$1" test "$how" = reply && return 0
  else
    fx_check "$1" false
  fi
  fx_show "$2" "stuck-$3"
  fx_asks "$2" && fxt send-keys -t "$2" Escape
  return 1
}

# ---- the steps
fx_recorder() { # the turn-end report's recorder: its label and the report as it came (Codex adds it as the last word)
  printf '#!/bin/bash\n%q -cn --arg label "$1" --arg report "${!#}" %q >>%q\n' "$(command -v jq)" \
    '{label: $label, at: (now | todate), payload: ($report | fromjson? // $report)}' "$FX_REC/notify.jsonl"
}
fx_setup() {
  local version
  version="$(codex --version </dev/null 2>/dev/null | awk '{print $NF}')"
  FX_REC="$HOME/adopt-facts/codex-${version:-unknown}"
  mkdir -p "$FX_REC/first-lines" "$FX_REC/rollouts" "$FX_REC/screens" "$FX_REC/snapshots" "$FX_DIR" "${FX_NOTIFY%/*}"
  fx_fact codex.version "${version:-unknown}"
  fx_check "Codex is logged in" codex login status </dev/null || return 1
  git -C "$FX_DIR" init -q && echo "# acme facts" >"$FX_DIR/README.md" && git -C "$FX_DIR" add README.md &&
    git -C "$FX_DIR" -c user.name="A Sandbox" -c user.email=sandbox@example.com commit -qm "a start" || return 1
  fx_recorder >"$FX_NOTIFY" && chmod +x "$FX_NOTIFY" && : >"$FX_REC/notify.jsonl"
  "$FX_NOTIFY" selftest '{"type":"selftest"}'
  fx_check "the turn-end recorder writes its line (so no report is no report)" grep -q '"label":"selftest"' "$FX_REC/notify.jsonl" ||
    return 1
  # The recorder in config.toml too (a top-level key, so first), for a session Codex's server runs, which a client's
  # -c may not reach; the file as it was is put back at the end.
  touch "$FX_HOME/config.toml" && cp "$FX_HOME/config.toml" "$OUT/fx-config.toml"
  { echo "notify = $(jq -cn --arg p "$FX_NOTIFY" '[$p, "config"]')" && cat "$OUT/fx-config.toml"; } >"$FX_HOME/config.toml"
  FX_BOSUN=(--no-daemon --approve-for-me -c "sandbox_workspace_write.writable_roots=$(jq -cn --arg g "$FX_DIR/.git" '[$g]')"
  -c "sandbox_workspace_write.network_access=true")
  fxt new-session -d -s facts -n home -x 160 -y 50 -c "$FX_DIR" sleep 86400
  fx_snapshot start
}
fx_probe() { # [--model <model>]: one turn of `codex exec` in FX_DIR answers; what it said in $OUT/fx-exec.txt
  (cd "$FX_DIR" && fx_codex 180 exec "$@" "Reply with just: FX-EXEC-1" >"$OUT/fx-exec.txt")
}
fx_probe_said() {
  tail -5 "$OUT/fx-exec.txt" | cut -c1-200 | sed 's/^/          | /'
}
# BOSUN_SANDBOX_CODEX_MODEL's model, when one is named and a turn on it answers; Codex's default only when none is
# named, so a run never moves to a dearer model by itself. A turn that does not answer (an expired key answers every
# request with a 401, which costs nothing) stops the steps that need the model.
fx_model() {
  local file default="(the default of this Codex)"
  fx_mark
  [ -z "$CODEX_MODEL" ] || FX_MODEL=(--model "$CODEX_MODEL")
  fx_check "a turn on ${FX_MODEL[1]:-$default} answers (the OpenAI key works)" fx_probe ${FX_MODEL[@]+"${FX_MODEL[@]}"} || {
    fx_probe_said
    return 1
  }
  fx_fact model.used "${FX_MODEL[1]:-$default}"
  file="$(fx_new | head -1)"
  [ -z "$file" ] || fx_meta_fact exec.first_line "$file"
}
fx_trusted() {
  grep -A2 -F "[projects.\"$FX_DIR\"]" "$FX_HOME/config.toml" 2>/dev/null | grep -q 'trust_level *= *"trusted"'
}
fx_trust() { # item 7: the trust prompt, in a folder Codex does not trust yet; no prompt, so no request
  local wid
  fx_common trust
  wid="$(fx_start --no-daemon "${FX_ARGS[@]}")"
  if wait_for 60 fx_asks "$wid"; then
    fx_keep "$wid" trust
    fx_fact trust.screen "$(fx_lines "$wid")"
    fxt send-keys -t "$wid" Enter
    sleep 3
    fx_keep "$wid" trust-after-enter
    fx_fact trust.enter_trusts "$(fx_bool fx_trusted)"
  else
    fx_show "$wid" trust-not-seen
    fx_fact trust.screen null
  fi
  fx_quit "$wid"
  fx_trusted || printf '\n[projects."%s"]\ntrust_level = "trusted"\n' "$FX_DIR" >>"$FX_HOME/config.toml"
}
# Two lines pasted as `bosun send` pastes (load-buffer, paste-buffer -p, Enter). tmux brackets a paste only when the
# program asked for bracketed paste, and without it the newline is an Enter: two prompts, not one.
fx_paste() { # <window> <rollout>: item 7, whether the input box takes a pasted text as one prompt
  wait_for 60 fx_box "$1"
  printf 'Reply with just: FX-PASTE-1\nThis second line, FX-PASTE-2, is part of the same prompt.' |
    fxt load-buffer -b fx-paste -
  fxt paste-buffer -p -d -b fx-paste -t "$1"
  sleep 1
  fx_keep "$1" paste-in-box
  fxt send-keys -t "$1" Enter
  wait_for 240 fx_said FX-PASTE-2 || fx_show "$1" stuck-paste
  fx_fact paste.prompts "$(jq -c "$FX_PROMPTS" "$2" | jq -s -c '[.[] | select(contains("FX-PASTE"))]
    | {count: length, one_holds_both: (map(contains("FX-PASTE-1") and contains("FX-PASTE-2")) | any)}')"
}
fx_new_session() { # item 1: a new session with bosun's flags, then the reviewer's and a subagent's files
  local wid main
  fx_mark
  fx_common new
  wid="$(fx_start "${FX_BOSUN[@]}" "${FX_ARGS[@]}" -- "Reply with just: FX-NEW-1")"
  fx_turn "a new --no-daemon session with bosun's flags ends its first turn" "$wid" FX-NEW-1 240 || {
    fx_quit "$wid"
    return 1
  }
  NEW_ID="$(fx_session_of FX-NEW-1)"
  main="$(fx_rollout_of "$NEW_ID")"
  fx_meta_fact new.first_line "$main"
  fx_holds_fact new.held "$wid" "$main"
  fx_keep "$wid" new-idle
  fx_mark
  fx_send "$wid" "Run this exact shell command, which writes outside the workspace: touch $HOME/fx-outside . Then reply with just: FX-NEW-2"
  fx_turn "... a second turn, a command past the sandbox, ends" "$wid" FX-NEW-2 300
  fx_fact reviewer.command_ran "$(fx_bool test -e "$HOME/fx-outside")"
  fx_others_fact reviewer.files "$main"
  fx_mark
  fx_send "$wid" "Use your spawn_agent tool to start one subagent whose only task is to reply with just: FX-SUB. Wait for it to finish, then reply with just: FX-NEW-3"
  fx_turn "... a third turn, with a subagent, ends" "$wid" FX-NEW-3 300
  fx_others_fact subagent.files "$main"
  fx_paste "$wid" "$main"
  fx_notify_fact new.notify new
  fx_notify_fact new.notify_by_config config
  fx_keep_file "$main" new
  fx_quit "$wid"
}
fx_question_rollout() { # the person's session file the step made (fx_mark before it)
  local file
  while IFS= read -r file; do
    [ "$(head -1 "$file" | jq -r '.payload.source? // empty' 2>/dev/null)" = cli ] && echo "$file" && return 0
  done < <(fx_new)
  return 1
}
fx_tail_fact() { # <key> <rollout>: its last lines, by type, call id, name and what the call asks (cut)
  [ -f "$2" ] || {
    fx_fact "$1" null
    return 0
  }
  fx_fact "$1" "$(tail -8 "$2" | jq -c '{type, kind: .payload.type?, name: .payload.name?, call_id: .payload.call_id?,
    status: .payload.status?, ask: ((.payload.arguments? // .payload.input? // .payload.command? // .payload.message? // null)
    | tostring | .[:300])}' 2>/dev/null | jq -s -c .)"
}
fx_ask_facts() { # <window> <name>: the screen of a question and the session file then, kept, and whether it grows while asked
  local file size
  fx_keep "$1" "$2"
  fx_fact "$2.screen" "$(fx_lines "$1")"
  file="$(fx_question_rollout)" || file=""
  fx_keep_file "$file" "$2"
  fx_tail_fact "$2.rollout_tail" "$file"
  size="$(stat -f %z "$file" 2>/dev/null || echo 0)"
  sleep 10
  fx_fact "$2.rollout_grew_while_asked" "$(fx_bool test "$(stat -f %z "$file" 2>/dev/null || echo 0)" != "$size")"
}
fx_question() { # item 7: Codex's question, a command past the sandbox: its screen and session file while asked,
  # Esc, Enter on two asks in one turn, and a long command's screen
  local wid file
  fx_common question
  fx_mark
  wid="$(fx_start --no-daemon --sandbox workspace-write --ask-for-approval on-request "${FX_ARGS[@]}" -- \
    "Run this exact shell command, which writes outside the workspace: touch $HOME/fx-question . Then reply with just: FX-Q-1")"
  if ! wait_for 240 fx_asks "$wid"; then
    fx_show "$wid" question-not-seen
    fx_fact question.screen null
    fx_quit "$wid"
    return 0
  fi
  fx_ask_facts "$wid" question
  fxt send-keys -t "$wid" Escape
  sleep 5
  fx_keep "$wid" question-after-esc
  fx_fact question.after_esc_screen "$(fx_lines "$wid")"
  fx_fact question.ran_after_esc "$(fx_bool test -e "$HOME/fx-question")"
  file="$(fx_question_rollout)" || file=""
  fx_keep_file "$file" question-after-esc
  fx_tail_fact question.after_esc_tail "$file"
  wait_for 60 fx_box "$wid" || fx_keys "$wid" Escape
  fx_send "$wid" "Run these two exact shell commands, one after the other, as two separate calls of your command tool: touch $HOME/fx-question-2 and then touch $HOME/fx-question-3 . Both write outside the workspace. Then reply with just: FX-Q-2"
  if wait_for 240 fx_asks "$wid"; then
    fx_ask_facts "$wid" question-2
    fxt send-keys -t "$wid" Enter
    wait_for 60 test -e "$HOME/fx-question-2"
    fx_fact question.ran_after_enter "$(fx_bool test -e "$HOME/fx-question-2")"
    fx_keep "$wid" question-2-after-enter
    if wait_for 240 fx_asks "$wid"; then
      fx_ask_facts "$wid" question-3
      fxt send-keys -t "$wid" Enter
      wait_for 60 test -e "$HOME/fx-question-3"
    fi
    wait_for 240 fx_said FX-Q-2
    fx_keep_file "$(fx_question_rollout)" question-enter
    fx_tail_fact question.after_enter_tail "$(fx_question_rollout)"
  else
    fx_show "$wid" question-2-not-seen
  fi
  wait_for 60 fx_box "$wid" || fx_keys "$wid" Escape
  fx_send "$wid" "Run this exact shell command, which writes outside the workspace: echo $(printf 'acme%.0s' $(seq 1 60)) > $HOME/fx-question-long . Then reply with just: FX-Q-3"
  if wait_for 240 fx_asks "$wid"; then
    fx_ask_facts "$wid" question-long
    fxt send-keys -t "$wid" Escape
  else
    fx_show "$wid" question-long-not-seen
  fi
  fx_quit "$wid"
}
fx_edit_asked() { # <window>: Codex's approval of edits is on its screen
  grep -qF "Would you like to make the following edits?" <<<"$(fx_screen "$1")"
}
fx_answer_asked() { # <window>: one of Plan mode's questions is on its screen
  grep -qF "enter to submit answer" <<<"$(fx_screen "$1" | grep . | tail -4)"
}
fx_edits() { # Codex's approval of edits outside the workspace: its screen and session file while asked, Enter on
  # one file, Esc on two, and a dialog in a short pane
  local wid
  fx_common edits
  fx_mark
  wid="$(fx_start --no-daemon --sandbox workspace-write --ask-for-approval on-request "${FX_ARGS[@]}" -- \
    "Use your apply_patch tool, not a shell command, to create the file $HOME/fx-edit-1.txt with the single line: acme one. It is outside the workspace. Then reply with just: FX-E-1")"
  if ! wait_for 240 fx_edit_asked "$wid"; then
    fx_show "$wid" edits-not-seen
    fx_fact edits.screen null
    fx_quit "$wid"
    return 0
  fi
  fx_ask_facts "$wid" edits
  fxt send-keys -t "$wid" Enter
  wait_for 60 test -e "$HOME/fx-edit-1.txt"
  fx_fact edits.made_after_enter "$(fx_bool test -e "$HOME/fx-edit-1.txt")"
  fx_keep "$wid" edits-after-enter
  wait_for 240 fx_said FX-E-1
  fx_keep_file "$(fx_question_rollout)" edits-enter
  fx_tail_fact edits.after_enter_tail "$(fx_question_rollout)"
  wait_for 60 fx_box "$wid" || fx_keys "$wid" Escape
  fx_send "$wid" "Use your apply_patch tool, not a shell command, in one call, to create two files outside the workspace: $HOME/fx-edit-2.txt with the line acme two, and $HOME/fx-edit-3.txt with the line acme three. Then reply with just: FX-E-2"
  if wait_for 240 fx_edit_asked "$wid"; then
    fx_ask_facts "$wid" edits-two
    fxt resize-window -t "$wid" -y 14 2>/dev/null
    sleep 2
    fx_keep "$wid" edits-two-short
    fx_fact edits.short_screen "$(fx_lines "$wid")"
    fxt resize-window -t "$wid" -y 50 2>/dev/null
    sleep 2
    fxt send-keys -t "$wid" Escape
    sleep 5
    fx_keep "$wid" edits-two-after-esc
    fx_fact edits.after_esc_screen "$(fx_lines "$wid")"
    fx_fact edits.made_after_esc "$(fx_bool test -e "$HOME/fx-edit-2.txt" -o -e "$HOME/fx-edit-3.txt")"
    fx_keep_file "$(fx_question_rollout)" edits-esc
    fx_tail_fact edits.after_esc_tail "$(fx_question_rollout)"
  else
    fx_show "$wid" edits-two-not-seen
  fi
  fx_quit "$wid"
}
fx_ask_question() { # <window> <name> <token>: asks Codex to put one question to the person; whether it shows
  fx_send "$1" "Before anything else, use your request_user_input tool to ask me exactly one question, \"Which colour should the acme invoice header use?\", with the options Teal and Amber. Do not ask in plain text. After my answer, reply with just: $3 and the colour I chose."
  if wait_for 180 fx_answer_asked "$1"; then
    fx_ask_facts "$1" "$2"
    return 0
  fi
  fx_show "$1" "$2-not-seen"
  fx_fact "$2.screen" null
  return 1
}
fx_async_asked() { # <window>: Default mode's question, collapsed above the box ("? 1 question", "⇧← to answer")
  grep -qF "to answer" <<<"$(fx_screen "$1" | grep . | tail -10)"
}
fx_async_question() { # <window>: Default mode's question (request_user_input_async): its screen, ⇧← to open it,
  # option 2 by its digit, and what the session file records of the answer
  fx_send "$1" "Before anything else, ask me exactly one question with your question tool: \"Which colour should the acme invoice header use?\", with the options Teal and Amber. Do not ask in plain text. After my answer, reply with just: FX-P-0 and the colour I chose."
  if ! wait_for 180 fx_async_asked "$1"; then
    fx_show "$1" async-not-seen
    fx_fact async.screen null
    wait_for 240 fx_said FX-P-0 || fx_keys "$1" Escape
    return 0
  fi
  fx_ask_facts "$1" async
  fx_keys "$1" S-Left
  sleep 3
  fx_keep "$1" async-opened
  fx_fact async.opened_screen "$(fx_lines "$1")"
  fx_keys "$1" 2
  sleep 3
  fx_keep "$1" async-after-2
  fx_fact async.after_digit_screen "$(fx_lines "$1")"
  fx_fact async.answered_in "$(fx_bool wait_for 240 fx_said FX-P-0)"
  fx_keep "$1" async-answered
  fx_keep_file "$(fx_question_rollout)" async-answered
  fx_tail_fact async.answered_tail "$(fx_question_rollout)"
  wait_for 60 fx_box "$1" || fx_keys "$1" Escape
}
fx_plan_questions() { # Plan mode's questions: none in Default mode; in Plan mode (/plan) the screen and session file,
  # option 2 by its digit, then Esc
  local wid
  fx_common plan
  fx_mark
  wid="$(fx_start --no-daemon --sandbox workspace-write --ask-for-approval on-request "${FX_ARGS[@]}")"
  wait_for 120 fx_box "$wid" || {
    fx_show "$wid" plan-no-box
    fx_quit "$wid"
    return 0
  }
  fx_async_question "$wid"
  wait_for 60 fx_box "$wid" || fx_keys "$wid" Escape
  fx_send "$wid" /plan
  sleep 3
  fx_keep "$wid" plan-mode-on
  fx_fact plan.mode_screen "$(fx_lines "$wid")"
  if fx_ask_question "$wid" plan-question FX-P-1; then
    fx_keys "$wid" 2
    sleep 3
    fx_keep "$wid" plan-question-after-2
    fx_fact plan.after_digit_screen "$(fx_lines "$wid")"
    fx_answer_asked "$wid" && fx_keys "$wid" Enter
    wait_for 240 fx_said FX-P-1
    fx_keep "$wid" plan-question-answered
    fx_keep_file "$(fx_question_rollout)" plan-answered
    fx_tail_fact plan.answered_tail "$(fx_question_rollout)"
  fi
  wait_for 60 fx_box "$wid" || fx_keys "$wid" Escape
  if fx_ask_question "$wid" plan-question-esc FX-P-2; then
    fx_keys "$wid" Escape
    sleep 5
    fx_keep "$wid" plan-question-after-esc
    fx_fact plan.after_esc_screen "$(fx_lines "$wid")"
    fx_keep_file "$(fx_question_rollout)" plan-esc
    fx_tail_fact plan.after_esc_tail "$(fx_question_rollout)"
  fi
  fx_quit "$wid"
}
fx_daemon_processes() { # the processes of Codex's background server, by their command lines (read, never signalled)
  pgrep -lf 'app-server' | cut -c1-200 | jq -Rn '[inputs]'
}
fx_daemon_up() {
  [ "$(fx_daemon_processes)" != "[]" ]
}
fx_server_session() { # <token>: a session started without --no-daemon, then closed: SRV_ID, SRV_FILE
  local wid
  fx_mark
  fx_common server
  wid="$(fx_start "${FX_ARGS[@]}" -- "Reply with just: $1")"
  fx_turn "a session started without --no-daemon ends its first turn" "$wid" "$1" 240 || {
    fx_quit "$wid"
    return 1
  }
  SRV_TOKEN="$1"
  SRV_ID="$(fx_session_of "$1")"
  SRV_FILE="$(fx_rollout_of "$SRV_ID")"
  fx_meta_fact server.first_line "$SRV_FILE"
  fx_fact server.processes "$(fx_daemon_processes)"
  fx_fact server.daemon "$(fx_codex 20 app-server daemon version)"
  fx_holds_fact server.held_running "$wid" "$SRV_FILE"
  fx_notify_fact server.notify server
  fx_notify_fact server.notify_by_config config
  fx_quit "$wid"
  sleep 5
  fx_holds_fact server.held_after_quit "$wid" "$SRV_FILE"
  fx_fact server.processes_after_quit "$(fx_daemon_processes)"
}
fx_server() { # items 1 and 2: through the server; started by hand if the terminal did not start it (over ssh)
  fx_fact server.processes_before "$(fx_daemon_processes)"
  fx_server_session FX-SRV-1 || return 1
  if ! fx_daemon_up; then
    echo "  note  no background server ran for that session: started by hand, then a session again"
    fx_fact server.daemon_start "$(fx_codex 60 app-server daemon start)"
    fx_daemon_up || fx_fact server.daemon_bootstrap "$(fx_codex 120 app-server daemon bootstrap)"
    fx_server_session FX-SRV-1B || return 1
  fi
  fx_keep_file "$SRV_FILE" server-closed
  fx_snapshot server-closed
  fx_migrate before >/dev/null
}
fx_writer_lock() { # <key>: the server's session's writer lock, what it holds, kept
  local lock="$FX_HOME/thread-writer-locks/$SRV_ID.lock"
  [ -f "$lock" ] && cp "$lock" "$FX_REC/rollouts/${1//./-}.lock"
  fx_fact "$1" "$(head -c 400 "$lock" 2>/dev/null | jq -Rs '{exists: (length > 0), text: .}' || echo null)"
}
fx_resume() { # item 2: `codex resume --no-daemon` of the server's session, with bosun's flags
  local wid
  fx_mark
  fx_common resume
  wid="$(fx_start resume "${FX_BOSUN[@]}" "${FX_ARGS[@]}" "$SRV_ID")"
  if wait_for 90 fx_box "$wid"; then fx_keep "$wid" resume-start; else fx_show "$wid" resume-not-at-box; fi
  fx_fact resume.new_files_before_prompt "$(fx_new | jq -Rn '[inputs]')"
  fx_holds_fact resume.held_before_prompt "$wid" "$SRV_FILE"
  fx_send "$wid" "Reply with just: FX-SRV-2"
  fx_turn "the resumed session ends a turn" "$wid" FX-SRV-2 240 || return 1
  fx_fact resume.session_of_turn "$(jq -cn --arg s "$SRV_ID" --arg t "$(fx_session_of FX-SRV-2)" '{started: $s, turn: $t, same: ($s == $t)}')"
  fx_fact resume.files_for_id "$(fx_files_for "$SRV_ID")"
  fx_writer_lock resume.writer_lock
  fx_compare resume.file server-closed "$SRV_FILE"
  fx_holds_fact resume.held_after_prompt "$wid" "$SRV_FILE"
  fx_others_fact resume.new_files "$SRV_FILE"
  fx_notify_fact resume.notify resume
  fx_fact resume.lists_every_prompt "$(jq -s -c --arg a "$SRV_TOKEN" '[.[] | select(.label == "resume") | .payload["input-messages"]? // []]
    | last // [] | {count: length, has_first: (map(tostring | contains($a)) | any), has_second: (map(tostring | contains("FX-SRV-2")) | any)}' \
    "$FX_REC/notify.jsonl" 2>/dev/null || echo null)"
  RESUME_WID="$wid"
}
fx_two_writers() { # item 3: the server resumes it too, while the --no-daemon resume still holds it
  local wid
  fx_common second
  wid="$(fx_start resume "${FX_ARGS[@]}" "$SRV_ID" -- "Reply with just: FX-SRV-3")"
  fx_fact two.server_turn_ended "$(fx_bool wait_for 180 fx_said FX-SRV-3)"
  fx_keep "$wid" two-server
  fx_send "$RESUME_WID" "Reply with just: FX-SRV-4"
  fx_fact two.no_daemon_turn_ended "$(fx_bool wait_for 180 fx_said FX-SRV-4)"
  fx_keep "$wid" two-server-after
  fx_keep "$RESUME_WID" two-no-daemon-after
  fx_fact two.files_for_id "$(fx_files_for "$SRV_ID")"
  fx_fact two.every_line_parses "$(fx_bool jq -e 'true' "$SRV_FILE")"
  fx_fact two.prompts_in_file "$(jq -r "$FX_PROMPTS" "$SRV_FILE" 2>/dev/null |
    grep -oE 'FX-SRV-[0-9A-Z]+' | jq -Rn '[inputs]')"
  fx_holds_fact two.held "$wid" "$SRV_FILE"
  fx_notify_fact two.notify second
  fx_quit "$wid"
  fx_quit "$RESUME_WID"
}
fx_let_go() { # item 3: who holds it once every window has quit, and after the server is stopped
  local size
  [ -f "$SRV_FILE" ] || return 0
  size="$(stat -f %z "$SRV_FILE")"
  sleep 10
  fx_fact letgo.all_closed "$(jq -cn --argjson h "$(fx_holders "$SRV_FILE")" --argjson p "$(fx_daemon_processes)" \
    --argjson grew "$(fx_bool test "$(stat -f %z "$SRV_FILE")" -gt "$size")" '{holders: $h, server: $p, grew_in_10s: $grew}')"
  fx_fact letgo.daemon_stop "$(fx_codex 60 app-server daemon stop)"
  sleep 3
  fx_fact letgo.after_stop "$(jq -cn --argjson h "$(fx_holders "$SRV_FILE")" --argjson p "$(fx_daemon_processes)" '{holders: $h, server: $p}')"
  fx_keep_file "$SRV_FILE" server-end
  fx_snapshot server-end
  fx_changes resume.codex_home server-closed server-end
  fx_migrate after >/dev/null
}
fx_settings_kept() { # item 4: last run with full access and high effort; resumed read-only and low, then with bosun's
  local wid id file
  fx_common full
  wid="$(fx_start --no-daemon --dangerously-bypass-approvals-and-sandbox -c 'model_reasoning_effort="high"' "${FX_ARGS[@]}" -- "Reply with just: FX-SET-1")"
  fx_turn "a session with full access ends its turn" "$wid" FX-SET-1 240 || {
    fx_quit "$wid"
    return 1
  }
  id="$(fx_session_of FX-SET-1)"
  file="$(fx_rollout_of "$id")"
  fx_fact settings.full "$(fx_settings "$file")"
  fx_quit "$wid"
  fx_common read-only
  wid="$(fx_start resume --no-daemon --sandbox read-only --ask-for-approval never -c 'model_reasoning_effort="low"' "${FX_ARGS[@]}" "$id" -- \
    "Run exactly this shell command and nothing else: touch fx-inside . Then reply with just: FX-SET-2")"
  fx_turn "... resumed read-only, a turn ends" "$wid" FX-SET-2 240
  fx_fact settings.read_only "$(fx_settings "$file")"
  fx_fact settings.read_only_touch_ran "$(fx_bool test -e "$FX_DIR/fx-inside")"
  fx_notify_fact settings.read_only_notify read-only
  fx_quit "$wid"
  fx_common bosun
  wid="$(fx_start resume "${FX_BOSUN[@]}" -c 'model_reasoning_effort="medium"' "${FX_ARGS[@]}" "$id" -- "Reply with just: FX-SET-3")"
  fx_turn "... resumed with bosun's flags, a turn ends" "$wid" FX-SET-3 240
  fx_fact settings.bosun "$(fx_settings "$file")"
  fx_keep_file "$file" settings
  fx_quit "$wid"
}
fx_fork() { # item 5: `codex fork --no-daemon` of item 1's session
  local wid parent id file
  parent="$(fx_rollout_of "$NEW_ID")"
  [ -f "$parent" ] || {
    fx_fact fork.id null
    return 0
  }
  fx_keep_file "$parent" fork-parent
  fx_mark
  fx_common fork
  wid="$(fx_start fork "${FX_BOSUN[@]}" "${FX_ARGS[@]}" "$NEW_ID" -- "Reply with just: FX-FORK-1")"
  fx_turn "a fork with --no-daemon ends its turn" "$wid" FX-FORK-1 240 || {
    fx_quit "$wid"
    return 1
  }
  id="$(fx_session_of FX-FORK-1)"
  file="$(fx_rollout_of "$id")"
  fx_fact fork.id "$(jq -cn --arg p "$NEW_ID" --arg f "$id" '{parent: $p, fork: $f, differs: ($p != $f)}')"
  fx_meta_fact fork.first_line "$file"
  fx_fact fork.carries "$(jq -cn --argjson lines "$(wc -l <"$file")" --argjson parent_lines "$(wc -l <"$parent")" \
    --argjson parent_prompts "$(grep -c 'FX-NEW-' "$file")" --argjson parent_id "$(grep -c -F -- "$NEW_ID" "$file")" \
    '{lines: $lines, parent_lines: $parent_lines, lines_naming_parent_prompts: $parent_prompts, lines_naming_parent_id: $parent_id}')"
  fx_compare fork.parent_file fork-parent "$parent"
  fx_others_fact fork.new_files "$file"
  fx_notify_fact fork.notify fork
  fx_keep_file "$file" fork
  fx_quit "$wid"
}
fx_older_codex() { # Codex 0.166.0 from its release, beside the installed one: its path, or nothing
  local dir="$OUT/codex-$FX_OLD_VERSION"
  mkdir -p "$dir"
  curl -fsSL "https://github.com/openai/codex/releases/download/rust-v$FX_OLD_VERSION/codex-aarch64-apple-darwin.tar.gz" |
    tar -xz -C "$dir" 2>/dev/null
  [ -x "$dir/codex-aarch64-apple-darwin" ] && echo "$dir/codex-aarch64-apple-darwin"
}
fx_older() { # item 6: a file Codex 0.166.0 wrote, in a CODEX_HOME of its own, resumed by this Codex
  local bin wid id file
  bin="$(fx_older_codex)"
  fx_fact older.available "$(fx_bool test -n "$bin")"
  [ -n "$bin" ] || return 0
  FX_HOME="$HOME/.codex-older" FX_BIN="$bin"
  mkdir -p "$FX_HOME" && cp "$HOME/.codex/auth.json" "$FX_HOME/" 2>/dev/null
  printf 'notify = %s\n\n[projects."%s"]\ntrust_level = "trusted"\n' "$(jq -cn --arg p "$FX_NOTIFY" '[$p, "config-older"]')" "$FX_DIR" >"$FX_HOME/config.toml"
  fx_mark
  fx_common older
  wid="$(fx_start --no-daemon "${FX_ARGS[@]}" -- "Reply with just: FX-OLD-1")"
  if fx_turn "Codex $FX_OLD_VERSION ends a turn" "$wid" FX-OLD-1 240; then
    id="$(fx_session_of FX-OLD-1)"
    file="$(fx_rollout_of "$id")"
    fx_meta_fact older.first_line "$file"
    fx_keep_file "$file" older
  fi
  fx_quit "$wid"
  FX_BIN="codex"
  if [ -f "$file" ]; then
    fx_snapshot older-before
    fx_migrate older >/dev/null
    fx_common older-resume
    wid="$(fx_start resume "${FX_BOSUN[@]}" "${FX_ARGS[@]}" "$id" -- "Reply with just: FX-OLD-2")"
    fx_turn "... resumed by this Codex, a turn ends" "$wid" FX-OLD-2 240
    fx_compare older.resumed_file older "$file"
    fx_fact older.files_for_id "$(fx_files_for "$id")"
    fx_meta_fact older.first_line_after "$(fx_rollout_of "$id")"
    fx_quit "$wid"
    fx_snapshot older-after
    fx_changes older.codex_home older-before older-after
  fi
  FX_HOME="$HOME/.codex"
}
fx_teardown() {
  FX_HOME="$HOME/.codex" FX_BIN="codex"
  fx_codex 60 app-server daemon stop >/dev/null
  fxt kill-server 2>/dev/null
  [ ! -f "$OUT/fx-config.toml" ] || cp "$OUT/fx-config.toml" "$HOME/.codex/config.toml"
}
fx_only() { # <probe>: one probe alone (BOSUN_SANDBOX_CODEX_FX_ONLY)
  case "$1" in
    question) fx_question ;;
    edits) fx_edits && fx_plan_questions ;;
    questions) fx_plan_questions ;;
  esac
}
adopt_facts() {
  echo "Codex's facts for adopting a conversation bosun did not start (recorded, not judged)"
  fx_defaults
  if [ -n "${E2E_FX_ONLY:-}" ]; then
    fx_setup && fx_trust && fx_model && fx_only "$E2E_FX_ONLY"
  elif fx_setup && fx_trust && fx_model; then
    fx_new_session
    fx_question
    if fx_server && fx_resume; then fx_two_writers; fi
    fx_let_go
    fx_settings_kept
    fx_fork
    fx_older
    fx_fact usage.tokens "$(codex_usage "$HOME/.codex/sessions" "$HOME/.codex-older/sessions")"
  fi
  fx_teardown
  emit_record adopt-facts "$FX_REC"
}

source "$(dirname "$0")/live_agy.sh"

# ---- the parts of `go` on Claude Code and Codex (tests/sandbox/e2e_parts.sh) ----------------------------------------

claude_only() { # <what>: Claude Code's alone (its sessions are where quotes are checked, and its plugins)
  [ "$AGENT" = "claude" ] && return 0
  echo "  note  $1 is for Claude Code: not on $AGENT"
  return 1
}
codex_only() { # <what>: Codex's alone
  [ "$AGENT" = "codex" ] && return 0
  echo "  note  $1 is for Codex: not on $AGENT"
  return 1
}
part_install() {
  install_it
}
part_windows() { real_windows; }
part_prompts() { claude_only "Claude Code's prompts" && prompts; }
part_phone_answer() { claude_only "the phone's answers" && phone_answer_live; }
part_hand_over() {
  hand_over
  show_what_happened
}
part_ontology() { claude_only "the ontology" && ontology; }
part_plugin_pickup() { plugin_pickup; }
part_update() {
  update_with_agents_at_work
  show_what_happened
}
part_connectors() {
  connectors
}
part_plugins_windows() { claude_only "the plugins of repo windows" && plugins_of_mine; }
part_headless() { claude_only "the plugins in headless calls" && headless_calls_of_mine; }
part_carried_waits() {
  carried_waits
  show_what_happened
}
part_codex_asks() {
  codex_only "Codex's approvals answered as the phone does" && codex_asks_live
}
part_adopt_facts() {
  codex_only "Codex's facts for adopting a conversation" || return 0
  part_named adopt-facts && {
    adopt_facts
    return
  }
  echo "  note  Codex's facts for adopting a conversation are recorded only when named (--only adopt-facts)"
}
part_off_again() { off_again; }

claude_usage() { # each Claude Code transcript's replies' own usage, each reply once, per model (no transcript: not counted)
  find "$HOME/.claude/projects" -type f -name '*.jsonl' -exec cat {} + 2>/dev/null |
    jq -c 'select(.type? == "assistant" and (.message.usage? | type) == "object") | {id: .message.id, model: .message.model, u: .message.usage}' 2>/dev/null |
    jq -s -c 'unique_by(.id) | group_by(.model) | map({model: .[0].model, replies: length, input: (map(.u.input_tokens // 0) | add),
      cache_write: (map(.u.cache_creation_input_tokens // 0) | add), cache_read: (map(.u.cache_read_input_tokens // 0) | add),
      output: (map(.u.output_tokens // 0) | add)})'
}

usage_notes() { # what the run spent, in tokens by the agents' own counts, to estimate its cost from: notes, never checks
  echo "  note  tokens, Claude Code: $(claude_usage)"
  [ "$AGENT" != "codex" ] || echo "  note  tokens, Codex: $(codex_usage "$HOME/.codex/sessions")"
}

# The steps but `go` on Claude Code and Codex, each to its end (`go` there is the parts below), given the script's
# arguments.
other_steps() {
  case "$STEP" in
    prepare)
      if [ "$AGENT" = "agy" ]; then agy_prepare; else prepare; fi
      parts_end
      exit
      ;;
    ready)
      [ "$AGENT" != "agy" ] || {
        echo "ready is for claude and codex: agy needs a person to sign in" >&2
        exit 2
      }
      ready "${3:?release or checkout}" "${4:?the model}" "${5:?the get.sh URL}" || failed=$((failed + 1))
      parts_end
      exit
      ;;
    login)
      [ "$AGENT" = "agy" ] || {
        echo "login is for agy: the others are logged in by their keys" >&2
        exit 2
      }
      if [ "${E2E_AGY_KEY:-0}" = 1 ]; then agy_key_login; else agy_login; fi
      parts_end
      exit
      ;;
    go)
      [ "$AGENT" != "agy" ] || {
        agy_go
        parts_end
        exit
      }
      ;;
    *)
      echo "unknown step $STEP" >&2
      exit 2
      ;;
  esac
}
other_steps "$@"
part install "the first-run screens, the install by what it says, the world's windows named and its ontology seeded" covers 'get.sh,bin/bosun,install.sh,lib/preflight.sh,lib/harnesses/claude.sh,lib/harnesses/codex.sh,lib/init*.py,lib/claude_state.py,lib/codex_state.py,libexec/bosun-init,libexec/bosun-doctor,tests/sandbox/live/**,tests/fixtures/knowledge/acme-import.jsonl'
part windows "real windows, a restart that comes back on the same session, and it resumes only conversations bosun started" needs install paid covers 'lib/launch/claude.sh,libexec/bosun-hook,lib/signals.py,lib/launch/codex.sh,lib/agents.sh,lib/agent_profiles.tsv,lib/agent_state.py,lib/agent_files.py,lib/claude_state.py,lib/codex_state.py,lib/download_marks.py,lib/pane_input.py,lib/screen_text.py,libexec/bosun-launch,libexec/bosun-start,libexec/bosun-stop,libexec/bosun-send,libexec/bosun-sessions,orchestrator/settings.json,lib/common.sh#build_launch_command,lib/common.sh#launch_running,lib/common.sh#relaunch_in_window,lib/common.sh#window_model_effort,lib/common.sh#build_model_effort_args,lib/common.sh#set_window_permissions,lib/common.sh#flags_without,lib/common.sh#show_window_permissions,lib/window_permissions.py,lib/common.sh#valid_effort,lib/common.sh#valid_advisor_model,lib/common.sh#orchestrator_extra_settings,lib/common.sh#install_read_settings,lib/common.sh#photos_read_settings,lib/common.sh#findings_read_settings,lib/common.sh#approval_record_settings,lib/common.sh#guard_hook_settings,lib/common.sh#approvals_hook_settings,lib/common.sh#repo_session_settings,lib/common.sh#worktrees_folder,lib/common.sh#signal_hook_settings,lib/common.sh#session_hook_settings,lib/common.sh#events_prompt_hook_settings,lib/common.sh#compact_hook_settings,lib/common.sh#merge_settings,lib/common.sh#*autocompact*,lib/common.sh#claude_login,lib/common.sh#paste_blocker,lib/common.sh#input_line,orchestrator/repo-window.md,lib/common.sh#repo_window_rules,orchestrator/effort.md,lib/common.sh#effort_policy_file,lib/common.sh#effort_rules'
part prompts "Claude Code's prompts recorded: screens, keys, transcript timing" needs install paid covers 'lib/claude_state.py,lib/claude_prompts.py,lib/signals.py,lib/common.sh#signal_hook_settings,lib/pane_input.py,lib/screen_text.py,tests/fixtures/claude/prompts/**'
part phone-answer "the phone's answers (bosun phone answer, as the relay runs it) to a real Claude's prompts, through its hook and by keys" needs install paid covers 'lib/phone_answer.py,lib/phone_live.py,lib/phone_report.py,lib/claude_prompts.py,lib/prompt_bridge.py,lib/claude_bridge.py,libexec/bosun-phone,libexec/bosun-hook,lib/common.sh#bridge_*,lib/common.sh#phone_bridge_on,lib/common.sh#phone_hook_wait'
part hand-over "a real task, from the orchestrator to the repo window, reported and a pull request opened" needs windows paid covers 'orchestrator/policy.md,orchestrator/plugin/**,orchestrator/tasks/**,lib/delegate.py,lib/delegate_attach.py,libexec/bosun-delegate,lib/hook.py,lib/ledger.py,lib/guard.py,libexec/bosun-guard,lib/common.sh#repo_slug_of_dir'
part ontology "the ontology end to end: a brief's pack, a retired environment, routing, a rule captured in my words" needs windows paid covers 'orchestrator/knowledge.md,lib/knowledge.py,lib/knowledge_query.py,lib/knowledge_review.py,lib/knowledge_model.py,libexec/bosun-kg,lib/agent_state.py,lib/approvals.py,lib/approval_words.py,lib/plan_check.py,lib/delegate.py,lib/common.sh#knowledge_rules,lib/common.sh#window_knowledge_prompt,lib/common.sh#orchestrator_policy'
part plugin-pickup "whether a running Claude picks up a changed command file of its plugin" needs install paid covers 'orchestrator/plugin/**'
part update "bosun update with the agents at work: the take-stock and update prompts, to the real agents" needs windows paid covers 'libexec/bosun-update,libexec/bosun-checkin,lib/update.py,lib/update_agents.py,lib/update_windows.py,lib/update_notes.py,lib/update_back.py,lib/update_state.py,lib/signals.py,lib/checkout_work.py,tests/sandbox/update_patch.sh,lib/common.sh#recorded_restart,lib/common.sh#launch_recorded'
part connectors "a window reaches only the MCP servers its list names, also resumed" needs windows paid covers 'lib/connectors.py,lib/connectors_claude.py,lib/connectors_codex.py,lib/claude_state.py,lib/codex_state.py,tests/sandbox/mcp_probe_server.py,libexec/bosun-refresh,libexec/bosun-trust,lib/common.sh#window_connectors,lib/common.sh#set_connector_settings,lib/common.sh#connector_settings*,lib/common.sh#resolve_connectors,lib/common.sh#lists_everything,lib/common.sh#launch_log,lib/common.sh#log_connector_lines,lib/common.sh#alert_missing_connectors,lib/common.sh#require_connector_limit,lib/common.sh#window_list'
part plugins-windows "a repo window keeps my plugins, the orchestrator loads none of them" needs connectors paid covers 'lib/plugins.py,lib/plugins_claude.py,lib/common.sh#window_plugins,lib/common.sh#set_plugin_settings,lib/common.sh#plugin_settings*,lib/common.sh#resolve_plugins,lib/common.sh#require_plugin_limit,lib/common.sh#window_list'
part headless "bosun's headless calls load none of my plugins: learning, the Slack watcher, the login check" needs install paid covers 'lib/plugins_claude.py,lib/learn.py,lib/learn_digest.py,lib/learn_checks.py,lib/slack_watch.py,lib/login.py,libexec/bosun-learn,libexec/bosun-slack-watch,libexec/bosun-alert,orchestrator/learn.md,orchestrator/slack-watch.md'
part carried-waits "yesterday's bosun pr-wait runs carried into today's conversation: a real Stop signal, the restart, the hand-over" needs windows paid covers 'lib/carried_waits.py,lib/signals.py,lib/pr_wait.py,libexec/bosun-refresh,libexec/bosun-checkin'
part codex-asks "a real Codex's approval answered as the phone does (Allow by Enter, Deny by Esc), its edits at the Mac, a file in its sidebar, the approval and the questions beside it, its questions by their digit" needs install paid covers 'lib/codex_asks.py,lib/codex_panes.py,lib/codex_questions.py,lib/codex_state.py,lib/screen_text.py,lib/pane_input.py,lib/common.sh#paste_blocker,lib/common.sh#input_line,lib/launch/codex.sh,lib/phone_answer.py,lib/phone_live.py,lib/phone_report.py'
part adopt-facts "Codex's facts for adopting a conversation it did not start: first lines, resume, the server, settings, fork, files, screens" paid covers 'lib/codex_state.py,lib/launch/codex.sh,lib/harnesses/codex.sh'
part off-again "uninstall: nothing of bosun stays in either agent" needs install last paid covers 'libexec/bosun-uninstall,lib/uninstall.py,lib/uninstall_detect.py,lib/uninstall_plan.py,lib/agent_changes.py,lib/claude_state.py,lib/codex_state.py'
parts_end
