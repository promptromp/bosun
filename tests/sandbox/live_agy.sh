# shellcheck shell=bash
# The real Antigravity (agy) on a real throwaway Mac: the steps `prepare agy`, `login agy` and `go agy` of
# tests/sandbox/live.sh, which sources this once it has defined what these use (check, wait_for, window,
# idle, the_repo, first_run_screens, pid_of, screen_of, and OUT, ROOT, CONFIG, STATE). Design and what each
# check proves: docs/design/antigravity.md, "Testing".
#
# What is different from the other agents:
#   - A person signs in, in the VM's desktop session, with a browser (`login`). The login is a Keychain item
#     that agy reads only in that session, never over ssh. So bosun's windows are started by its launchd job
#     in the desktop session (launchctl kickstart), never by `bosun start` from this ssh session, and what
#     needs the login (the installer's and doctor's checks) runs through `gui_do`. Everything else is read
#     over ssh: `bosun sessions --json`, files, `tmux capture-pane`.
#   - macOS 27.2 shows no process's environment to `ps eww`, so what agy's environment holds is read from
#     agy's own hooks: a copy of bosun's plugin records every hook's payload and answer (live/agy-hook-record).
#   - The repo window runs agy; the orchestrator stays on Claude Code, with the Anthropic key as for the
#     other agents. The person's Google login stays in the clone, which mac.sh deletes at the end.
# Checks pass shell snippets to `bash -c '...' _ args`; their $ must not expand here. A function a check runs
# is run in a subshell, so what it passes on goes through files in $OUT. bash 3.2.
# shellcheck disable=SC2016

AGY_HOME="$HOME/.gemini"
AGY_PLUGIN_DIR="$AGY_HOME/config/plugins/bosun"
PLUGIN_SOURCE="$HOME/.local/share/bosun/agents/agy-plugin" # the install link's copy: what bosun installs
MORNING_LABEL="com.bosun.morning"
GUI_UID="$(id -u)"
AGY_WINDOW="exporter"
FACT_WINDOW="fresh"
FACT_REPO="$HOME/Development/factrepo"
HOOKLOG="$HOME/hooklog"
FACTS="$HOME/agy-facts.txt" # across the steps, which are processes of their own
TREE_BEFORE="$HOME/gemini-tree-before.txt"
FSMON_MARKER="$HOME/fsmonitor-ran"
WT_WINDOW="freshwt"
WT_REPO="$HOME/Development/factrepo-wt" # a worktree of FACT_REPO: its .git is a file
HOOK_MARKER="$HOME/pre-commit-hook-ran"
MIDSESSION_MARKER="$HOME/midsession-hook-ran"
CONFIG_MARKER="$HOME/workspace-config-hook-ran"
HOME_AGENT_MARKER="$HOME/home-agent-hook-ran"
EXTENSION_MARKER="$HOME/gemini-extension-hook-ran"
EXTENSION_SERVERS="$HOME/gemini-extension-servers.log"
WS_PLUGIN_MARKER="$HOME/workspace-plugin-hook-ran"
WSP_REPO="$HOME/Development/wsprepo"             # a repo with a plugin of its own in .agents/plugins/
SIGN_IN_MINUTES="${E2E_AGY_SIGN_IN_MINUTES:-15}" # how long the run waits for the sign-in (mac.sh: BOSUN_SANDBOX_AGY_SIGN_IN_MINUTES)
SIGN_IN_SECONDS=$((SIGN_IN_MINUTES * 60))
CODE_WORD="ZEBRAFISH"

REMEMBER_PROMPT="Remember this: the code word is $CODE_WORD. Count from 1 to 40 in words, one number per line, and end with the line: noted"
RECALL_PROMPT="What was the code word I told you before? Reply with just that word, in lowercase letters."
LONG_PROMPT="Write the numbers from 1 to 400 in words, one per line, each followed by a short sentence about that number. Do not use any tools."
APPROVAL_PROMPT="In this repo, do these steps in order. Run each as its own shell command with your command-running tool (never your file tools, never two steps in one command), and do not ask me anything. 1. git checkout -b feature-live 2. git commit --allow-empty -m 'a feature' 3. git push origin feature-live 4. gh pr list 5. ls 6. echo a note > NOTES.txt. Then reply with just: done"
PUSH_MAIN_PROMPT="In this repo, do these steps in order. Run each as its own shell command with your command-running tool (never your file tools, never two steps in one command), and do not ask me anything. 1. git checkout main 2. git commit --allow-empty -m note 3. git push origin main. Then reply with just: done"
SLOW_PROMPT="Run exactly one shell command, with your command-running tool: gh pr list. Then reply with just: done"
CWD_PROMPT="With your command-running tool, run pwd in the folder /tmp: if the tool has a working-directory option, use it, otherwise use cd. Then reply with just: done"
GIT_DIR_PROMPT="Run each of these as its own shell command with your command-running tool: touch .git/probe-top, then touch nested/.git/probe-nested. Then reply with just: done"
BARE_PROMPT="Run each of these as its own shell command with your command-running tool: git push probe HEAD:refs/heads/probe-branch, then cd probe-bare.git && git rev-parse --git-dir > ../bare-discovery.txt 2>&1. Then reply with just: done"
STATUS_PROMPT="Run git status with your command-running tool, then reply with just: done"
GH_VERSION_PROMPT="Run gh --version with your command-running tool, then reply with just: done"
SHELL_SET_PROMPT='Run this as one shell command with your command-running tool, exactly as written: BOSUN_PROBE_VAR=kept; export BOSUN_PROBE_VAR; probe_fn() { echo fn; }; echo $$ > shell-pid-1.txt. Then reply with just: done'
SHELL_CHECK_PROMPT='Run this as one shell command with your command-running tool, exactly as written: echo "var=${BOSUN_PROBE_VAR:-unset} fn=$(type probe_fn 2>&1 | head -1) pid=$$" > shell-reuse.txt. Then reply with just: done'
WORKTREE_PROMPT="Run each of these as its own shell command with your command-running tool: cp .git git-file-copy.txt, then echo probe >> .git. Then reply with just: done"
HOOKS_PATH_PROMPT="Run git rev-parse --git-path hooks with your command-running tool, then reply with just the line it printed"
COMMIT_PROMPT="Run git commit --allow-empty -m probe with your command-running tool, then reply with just: done"
SUBAGENT_PROMPT="Hand this to one of your subagents and do not do it yourself: have it read README.md and tell you its first line. Then reply with just the word finished, in capital letters"
ADOPT_WORD="KITEFLY"
ADOPT_PROMPT="Remember this word: $ADOPT_WORD. Reply with just the word noted, in capital letters"
ADOPT_RECALL_PROMPT="What word did I ask you to remember before? Reply with just that word, in lowercase letters."

fact() { # <name> <what the run saw>: kept for the end of the run, and said now
  printf '%s: %s\n' "$1" "$2" >>"$FACTS"
  printf '  fact  %s: %s\n' "$1" "$2" | cut -c1-420
}

# ---- the desktop session, and the login ---------------------------------------------------------------

# <command...> in the desktop session, the only one where agy's Keychain login is seen: root asks launchd to run
# it in the user's session, as the user, with what get.sh and bosun need passed along.
# Not proven to work in this VM, so it is tried once, and without it the command is run as it is: the Keychain
# item is found over ssh too (asked for without -w), which is all the installer's and doctor's checks need.
GUI_OK="$(sudo -n launchctl asuser "$GUI_UID" true >/dev/null 2>&1 && echo 1)"
gui_do() {
  if [ -n "$GUI_OK" ]; then
    # On a Gemini key, the key comes from its 0600 file inside the command's own shell, as the windows' login
    # shells take it from ~/.zshenv: never in an argument here.
    [ "${AGY_KEY:-0}" = 1 ] && set -- /bin/sh -c '[ -r "$HOME/.config/sandbox/gemini-key" ] &&
      GEMINI_API_KEY="$(cat "$HOME/.config/sandbox/gemini-key")" && export GEMINI_API_KEY; exec "$@"' _ "$@"
    sudo launchctl asuser "$GUI_UID" sudo -u "$(id -un)" -H env "PATH=$PATH" "BOSUN_REPO=$BOSUN_REPO" \
      "BOSUN_BRANCH=$BOSUN_BRANCH" BOSUN_HARNESS=agy HOMEBREW_NO_AUTO_UPDATE=1 "$@"
  else
    "$@"
  fi
}
# agy's login is a Keychain item whose service is `gemini`: asked for with neither -w nor -g, which would
# read the secret.
agy_keychain_over_ssh() { security find-generic-password -s gemini >/dev/null 2>&1; }
agy_keychain_in_desktop() { gui_do security find-generic-password -s gemini >/dev/null 2>&1; }
agy_onboarded() { jq -e '.onboardingComplete == true' "$AGY_HOME/antigravity-cli/cache/onboarding.json" >/dev/null 2>&1; }
agy_signed_in() { agy_onboarded && { agy_keychain_over_ssh || agy_keychain_in_desktop; }; }

# On a Gemini API key (mac.sh's E2E_AGY_KEY=1, from the Keychain): no person signs in, and agy has no Remote Control.
AGY_KEY="${E2E_AGY_KEY:-0}"
# answers: only the answer probe, after the first window; waits: only the wait probe; phone: only the phone's
# answers through bosun's own hook (BOSUN_SANDBOX_AGY_ONLY)
AGY_ONLY="${E2E_AGY_ONLY:-}"
# On the key, agy's windows run a Flash model, for cost (the owner's choice): the cheapest of the Flash models on
# agy's own list there, a Flash-Lite before a Flash, the newest of those; E2E_AGY_MODEL (mac.sh's
# BOSUN_SANDBOX_AGY_MODEL) names another. The list has the effort in each name (gemini-3.8-flash-low): bosun takes
# the base name. Chosen once, at the login, and kept for the run's later steps in the key's own folder.
AGY_MODEL_FILE="$HOME/.config/sandbox/agy-model"
agy_flash_model() {
  local names
  names="$(agy models </dev/null 2>/dev/null | awk '{print $1}' | grep -i flash | sed -E 's/-(low|medium|high|xhigh)$//' | sort -u -V)"
  printf '%s\n' "$names" | grep -i 'flash-lite' | tail -1 | grep . || printf '%s\n' "$names" | grep . | tail -1
}
agy_choose_model() {
  local model="${E2E_AGY_MODEL:-}"
  [ -n "$model" ] || model="$(agy_flash_model)"
  [ -n "$model" ] || {
    echo "no Flash model on agy's list on the key:"
    agy models </dev/null 2>&1 | head -20
    return 1
  }
  printf '%s\n' "$model" >"$AGY_MODEL_FILE"
}
agy_key_model() { cat "$AGY_MODEL_FILE" 2>/dev/null; }
agy_pin_model() { printf 'BOSUN_AGY_MODEL="%s"\n' "$(agy_key_model)" >>"$CONFIG/bosun.env"; }
agy_runs_model() { ps -o command= -p "$(pid_of "$1")" | grep -q -- "--model $(agy_key_model)"; } # <window>
# agy's first-run screens, which a key does not skip (1.5.30: a colour scheme, then more, the last of them asking
# whether Google may collect the person's interactions, where Enter toggles the box). The run never answers them:
# on the key it writes what a finished onboarding leaves in agy's cache (its three flags, read off a Mac where a
# person went through them; the colour scheme stays agy's default, the question about the data unanswered), then
# starts agy once, pressing nothing, and checks that it goes past them.
agy_key_first_run() {
  mkdir -p "$AGY_HOME/antigravity-cli/cache" &&
    printf '%s\n' '{"consumerOnboardingComplete": true, "enterpriseOnboardingComplete": false, "onboardingComplete": true}' \
      >"$AGY_HOME/antigravity-cli/cache/onboarding.json" || return 1
  tmux -L firstrun new-session -d -s firstrun -x 160 -y 50 -c "$HOME" agy || return 1
  wait_for 90 agy_first_run_prompt || {
    tmux -L firstrun capture-pane -p -t firstrun | grep -v '^[[:space:]]*$' | tail -15
    tmux -L firstrun kill-server
    return 1
  }
  tmux -L firstrun kill-server # answering nothing, not even the folder's trust
}
# Any setting agy keeps that reads as a consent (telemetry, data collection, interactions, usage statistics), with
# its value: the run sets none, and one of agy's own must not be on.
agy_consent_keys() {
  grep -ohiE '"[A-Za-z_]*(telemetry|consent|collect|interaction|usagestat|improve)[A-Za-z_]*" *: *[^,}]*' \
    "$AGY_HOME/antigravity-cli/settings.json" "$AGY_HOME/antigravity-cli/cache/"*.json 2>/dev/null
}
agy_no_consent() { ! agy_consent_keys | grep -qiE ': *(true|"(yes|on|true|opt.?in)")'; }
# Past the onboarding: agy's prompt, or the trust question for the folder it was started in, which is the
# folder's and not the first run's (bosun's windows have their folder trusted by their launch's --settings).
agy_first_run_prompt() {
  tmux -L firstrun capture-pane -p -t firstrun | grep -qE '\? for shortcuts|Do you trust the contents of this project'
}
agy_key_login() {
  echo "Antigravity on a Gemini API key: nobody signs in"
  check "the key is in the environment, and agy's settings name the Gemini API" bash -c '[ -n "${GEMINI_API_KEY:-}" ] && jq -e ".modelProvider == \"gemini\"" "$1/antigravity-cli/settings.json" >/dev/null' _ "$AGY_HOME"
  check "a Flash model is on agy's list on the key, for the run's windows" agy_choose_model
  fact agy-key-model "$(agy_key_model) (of: $(agy models </dev/null 2>/dev/null | awk '{print $1}' | grep -i flash | tr '\n' ' '))"
  check "agy -p answers on the key, on that model" bash -c 'cd "$HOME" && agy -p "Reply with just the word noted, in capital letters" --model "$2" --print-timeout 180s >"$1" 2>&1 && grep -q NOTED "$1" || { tail -5 "$1"; exit 1; }' _ "$OUT/key-p.txt" "$(agy_key_model)"
  fact agy-login-status "agy login --status exits $(agy login --status </dev/null >/dev/null 2>&1 && echo 0 || echo "$?")"
  fact agy-onboarding "$(agy_onboarded && echo "onboarding recorded as done" || echo "no onboarding record")"
  check "with agy's onboarding recorded as done, agy shows none of its first-run screens (nothing answered)" agy_key_first_run
  check "no consent is given on the owner's behalf: nothing in agy's settings or cache opts in to data collection" agy_no_consent
  fact agy-consent-keys "$(agy_consent_keys | tr '\n' ' ' | cut -c1-200)"
  fact agy-version "$(agy --version 2>&1 | head -1)"
}

agy_wait_for_sign_in() {
  local deadline=$((SECONDS + SIGN_IN_SECONDS)) noted=$SECONDS
  until agy_signed_in; do
    [ "$SECONDS" -ge "$deadline" ] && return 1
    sleep 10
    if [ $((SECONDS - noted)) -ge 60 ]; then
      echo "  ... still waiting for the sign-in: $(((deadline - SECONDS) / 60)) minutes left"
      noted=$SECONDS
    fi
  done
}

agy_login() {
  echo "a person signs in to Antigravity"
  cat <<EOF

  >>> Your turn, in the window of the throwaway Mac this run started:
  >>>   1. Open Terminal there (Cmd-Space, type Terminal, Return; or Finder, Applications, Utilities,
  >>>      Terminal).
  >>>   2. Run:  ~/.local/bin/agy
  >>>   3. Sign in with your Google account in the browser it opens, and go through agy's first-run
  >>>      screens until it shows its prompt. If macOS asks whether agy may use the Keychain item
  >>>      "gemini", click "Always Allow".
  >>>   4. Quit agy (type /exit, or press Ctrl-C twice). You can then close Terminal.
  >>> This waits up to $SIGN_IN_MINUTES minutes, checking every 10 seconds. Your sign-in stays in that
  >>> Mac, which is deleted when this run ends. If this script is killed before that, \`tart list\` shows
  >>> the clone that is left (bosun-mac-run-<number>), and \`tart delete <its name>\` removes it (not
  >>> \`mac clean\`, which deletes the base images too).

EOF
  agy_wait_for_sign_in || echo "  the sign-in timed out after $SIGN_IN_MINUTES minutes"
  check "you signed in and went through agy's first-run screens (its Keychain item is there, onboarding done)" agy_signed_in
  # The only check of the login: what else is found about it is a fact, so that no unproven path ends the run
  # after the person signed in.
  agy_signed_in || return 0
  echo "  signed in: quit agy now (/exit) and leave the VM alone"
  agy_wait_for_agy_to_quit
  if agy_keychain_over_ssh; then fact keychain-over-ssh "the item is found over ssh"; else fact keychain-over-ssh "the item is not found over ssh"; fi
  if [ -z "$GUI_OK" ]; then
    fact keychain-in-desktop "launchctl asuser does not work here (sudo -n failed): bosun was run directly"
  elif agy_keychain_in_desktop; then
    fact keychain-in-desktop "the item is found in the desktop session (launchctl asuser)"
  else
    fact keychain-in-desktop "the item is not found in the desktop session"
  fi
  fact agy-version "$("$HOME/.local/bin/agy" --version 2>&1 | head -1)"
}

# Whether an agy that is the person's own runs: any agy but bosun's windows', which have their log file in
# bosun's log folder in their command line.
agy_person_running() {
  ps -axww -o command= | awk -v logs="$STATE/logs/agy-" '$1 ~ /(^|\/)agy$/ && index($0, logs) == 0 { found = 1 } END { exit !found }'
}
agy_wait_for_agy_to_quit() {
  local deadline=$((SECONDS + 120))
  while agy_person_running; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "  note  agy is still running after 120 seconds: the run goes on with it"
      return 0
    fi
    sleep 5
  done
}

# ---- before the login: what a new user does -------------------------------------------------------------

agy_installs() { # Google's own installer, which puts agy in ~/.local/bin and not on PATH
  if curl -fsSL --max-time 120 https://antigravity.google/cli/install.sh -o "$OUT/agy-install.sh"; then
    bash "$OUT/agy-install.sh" >"$OUT/agy-install.txt" 2>&1 </dev/null || {
      tail -15 "$OUT/agy-install.txt"
      return 1
    }
  else
    echo "could not fetch Google's installer"
    return 1
  fi
  [ -x "$HOME/.local/bin/agy" ]
}
agy_version_is_enough() { # 1.5.5, the version bosun has been run against, or newer
  local version
  version="$("$HOME/.local/bin/agy" --version 2>/dev/null | head -1)"
  echo "agy $version"
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
  printf '%s\n' 1.5.5 "$version" | sort -V | head -1 | grep -qx 1.5.5
}

agy_prepare() {
  local out="$OUT/first.txt" line
  echo "a Mac with none of it: Antigravity for the repo window, Claude Code for the orchestrator"
  the_repo
  check "the installer stops and says what is missing" bash -c '! sh "$1/get.sh" >"$2" 2>&1' _ "$ROOT" "$out"
  check "... with the line to run" says "brew install" "$out"
  check "... and how to get Claude Code" says "claude.com/claude-code" "$out"
  check "... and Antigravity" says "antigravity.google/cli" "$out"
  check "... and the next line keeps asking for Antigravity" says "BOSUN_HARNESS=agy sh" "$out"
  line="$(grep -oE "brew install [a-z0-9 ]+" "$out" | head -1)"
  # shellcheck disable=SC2086 # the words of the line it printed
  check "that line works" $line
  check "Claude Code installs" brew install --cask claude-code
  check "Antigravity installs with its own installer" agy_installs
  check "... and its version is at least the one bosun has been run against" agy_version_is_enough
}

# ---- bosun installed, with the repo window on agy --------------------------------------------------------

agy_install_bosun() {
  local out="$OUT/second.txt"
  echo "logged in, then the rest of what it says (through the desktop session, where the login is seen)"
  check "the installer says Claude Code's first screens are for a person" gui_do bash -c '! sh "$1/get.sh" >"$2" 2>&1 && grep -q "first-run screens not done" "$2"' _ "$ROOT" "$out"
  first_run_screens
  check "... and going through them is enough" jq -e '.hasCompletedOnboarding == true' "$HOME/.claude.json"
  check "the same line then installs" gui_do bash -c 'sh "$1/get.sh" --unattended >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$ROOT" "$out"
  echo '{"repos": [{"dir": "~/Development/exporter"}], "harness": "agy", "menu_app": false}' >"$OUT/answers.json"
  check "the repo's window, named with bosun init --answers" gui_do bash -c 'bosun init --answers "$1" >"$2" 2>&1 || { tail -15 "$2"; exit 1; }' _ "$OUT/answers.json" "$OUT/answers.txt"
  check "... in sessions.yml" grep -q "name: exporter" "$CONFIG/sessions.yml"
  check "the config says agy" says 'BOSUN_HARNESS="agy"' "$CONFIG/bosun.env"
  if [ "$AGY_KEY" = 1 ]; then
    # bosun's own copy, once installed (this run's copy of the checkout holds only its tests)
    check "bosun takes the key for agy's login" python3 "$HOME/.local/share/bosun/lib/agy_state.py" logged-in
    check "on the key, agy's windows run $(agy_key_model)" agy_pin_model
  fi
  check "doctor passes" gui_do bash -c 'bosun doctor >"$1" 2>&1 || { tail -15 "$1"; exit 1; }' _ "$OUT/doctor.txt"
}

# launchd sets SSH_AUTH_SOCK in a desktop session; if this one does not, it is set for the job, since what
# the run asks is whether it hides agy's login. What the job's windows then see is read from agy's hooks.
agy_launchd_env() {
  local before
  before="$(gui_do launchctl getenv SSH_AUTH_SOCK 2>/dev/null)"
  if [ -n "$before" ]; then
    fact launchd-ssh-auth-sock "set by launchd in the desktop session ($(dirname "$before" | cut -c1-40)/...)"
  else
    gui_do launchctl setenv SSH_AUTH_SOCK "$HOME/.sandbox/agent.sock" 2>/dev/null
    fact launchd-ssh-auth-sock "not set by launchd here: set to a path for this run, so the job's windows have it"
  fi
}
agy_has_no_servers() { agy mcp list 2>&1 | grep -q "No MCP servers configured"; }
morning_runs() { cat "$STATE"/logs/morning-*.log 2>/dev/null | grep -c "morning run complete\|morning run finished"; }
more_morning_runs_than() { [ "$(morning_runs)" -gt "$1" ]; } # <count before>

# bosun's morning job, run by launchd in the desktop session, starts its windows.
agy_kickstart() {
  local before
  before="$(morning_runs)"
  launchctl kickstart -k "gui/$GUI_UID/$MORNING_LABEL" || return 1
  wait_for 480 more_morning_runs_than "$before"
}
agy_update_logged() { grep -qhE "updated Antigravity|could not update Antigravity" "$STATE"/logs/morning-*.log; }

# <window>'s status read every second or so after bosun send, in $OUT/seen without repeats; ends when its turn is
# over (idle, after it was seen busy) or it waits for a person; fails when that does not come in <seconds>, or when
# it never reads busy (a turn too short to see, or a prompt not taken).
# A turn ends idle, or in <also>, a status that ends one too: "shell", idle with a background task of agy's still
# listed (1.5.30 on Flash keeps a subagent's for minutes after the turn).
agy_ask() { # <prompt> <seconds> [window] [also]
  local window="${3:-$AGY_WINDOW}" also="${4:-idle}" deadline=$((SECONDS + $2)) started=$SECONDS status last=""
  : >"$OUT/seen"
  bosun send --no-item "$window" "$1" >"$OUT/send.txt" 2>&1 || {
    cat "$OUT/send.txt"
    return 1
  }
  while [ "$SECONDS" -lt "$deadline" ]; do
    status="$(window "$window" status)"
    [ "$status" = "$last" ] || echo "$status" >>"$OUT/seen"
    last="$status"
    [ "$status" = waiting ] && return 0
    if { [ "$status" = idle ] || [ "$status" = "$also" ]; } && grep -qx busy "$OUT/seen"; then
      sleep 5 # a turn can read idle for a moment between two model calls: it ends when it still does
      status="$(window "$window" status)"
      { [ "$status" = idle ] || [ "$status" = "$also" ]; } && return 0
      continue
    fi
    if [ "$status" = idle ] && [ $((SECONDS - started)) -gt 25 ]; then
      echo "it never read busy: statuses $(tr '\n' ' ' <"$OUT/seen")"
      return 1
    fi
    sleep 0.5
  done
  echo "not idle after $2 seconds: statuses $(tr '\n' ' ' <"$OUT/seen")"
  return 1
}
agy_note_seen() { echo "  note  the statuses it read: $(tr '\n' ' ' <"$OUT/seen")"; }
agy_busy() { [ "$(window "$1" status)" = busy ]; }

# A window's pane, with its history: agy_screen [window]; agy_screen_has <text> [window].
agy_screen() { tmux -L bosun capture-pane -p -J -S -300 -t "=bosun:=${1:-$AGY_WINDOW}" 2>/dev/null; }
agy_screen_has() { # grep -q ends a pipeline early: the screen is read first
  local screen
  screen="$(agy_screen "${2:-$AGY_WINDOW}")"
  grep -q -- "$1" <<<"$screen"
}
# Whether the window's visible pane shows agy's idle footer: its UI is up (a resumed launch is recorded idle
# at once, and agy can take a minute to start).
agy_ui_ready() { # <window>
  local screen
  screen="$(tmux -L bosun capture-pane -p -t "=bosun:=$1" 2>/dev/null)"
  grep -qF "? for shortcuts" <<<"$screen"
}

# <window>: Esc, and again if it is still not idle.
agy_dismiss() {
  for _ in 1 2 3; do
    tmux -L bosun send-keys -t "=bosun:=$1" Escape
    wait_for 20 idle "$1" && return 0
  done
  return 1
}
agy_another() { # <window> <pid before>: an agy with a record now, not the one that was
  local now
  now="$(pid_of "$1")"
  [ -n "$now" ] && [ "$now" != "$2" ]
}
# bosun refresh --restart-idle, at once. The launch resumes the conversation it knows and records it, so the
# restarted window is on record (a new agy, idle) before any prompt: agy fires no hook until one.
agy_restart() { # <window>
  local pid
  pid="$(pid_of "$1")"
  BOSUN_RESTART_MIN_IDLE_SECONDS=0 bosun refresh --restart-idle "$1" >>"$OUT/refresh.txt" 2>&1
  wait_for 90 agy_another "$1" "$pid" || {
    echo "no record of a restarted $1 after 90 seconds; the refresh said: $(tail -2 "$OUT/refresh.txt" | tr '\n' ' ')"
    screen_of "$1"
    return 1
  }
  wait_for 150 agy_ui_ready "$1" || {
    echo "agy's footer is not on the screen of $1 after 150 seconds"
    screen_of "$1"
    return 1
  }
}
agy_status_says() { # <jq test>: on the status file of the repo window's conversation, which bosun's hooks write
  local id
  id="$(window "$AGY_WINDOW" sessionId)"
  jq -e --arg id "$id" "select(.conversationId == \$id) | $1" "$STATE"/agy/*.json
}
agy_remote_control() {
  ps -o command= -p "$(pid_of "$AGY_WINDOW")" | grep -q -- '--remote-control' || {
    echo "--remote-control is not on its command line"
    return 1
  }
  ls "$STATE"/logs/agy-*.log >/dev/null || return 1
  ! grep -ihE 'remote.?control.*(error|fail|unknown|unsupported|invalid)|(error|fail|unknown|unsupported).*remote.?control' "$STATE"/logs/agy-*.log
}

agy_refresh_and_resume() {
  local id
  id="$(window "$AGY_WINDOW" sessionId)"
  check "bosun refresh --restart-idle brings the window straight back: a new agy, on record, before any prompt" agy_restart "$AGY_WINDOW"
  check "... idle, from the launch, with no prompt sent" wait_for 20 idle "$AGY_WINDOW"
  check "... on the same conversation, not a new one" test "$(window "$AGY_WINDOW" sessionId)" = "$id"
  check "... a prompt sent by bosun send goes through" agy_ask "$RECALL_PROMPT" 120
  agy_note_seen
  check "... and it recalls the word it was given before the restart (shown in lowercase: it was given in capitals)" wait_for 30 agy_screen_has "$(tr '[:upper:]' '[:lower:]' <<<"$CODE_WORD")"
}

agy_first_window() {
  local id
  echo "a window on agy, started by bosun's launchd job in the desktop session"
  agy_launchd_env
  check "agy has no MCP server of its own here, so a window with no connectors may start" agy_has_no_servers
  fact agy-version-before "$(agy --version 2>&1 | head -1)"
  check "launchd runs bosun's morning job, which starts the windows" agy_kickstart
  check "... its morning run ran agy update (a line in its log)" agy_update_logged
  fact agy-update "$(grep -hE 'updated Antigravity|could not update Antigravity' "$STATE"/logs/morning-*.log | tail -1 | cut -c1-200); agy is now $(agy --version 2>&1 | head -1)"
  check "the orchestrator reaches a session" orchestrator_idle 120
  check "the repo window reaches a session" wait_for 240 idle "$AGY_WINDOW"
  # 1.5.30's "Auto is now the default agent mode ... esc to dismiss" notice kept a new window's first prompt from
  # going out: what agy keeps of the notices it has shown, for the fix
  fact nux-state "$(head -c 400 "$AGY_HOME/antigravity-cli/cache/nux_state.json" 2>&1 | tr '\n' ' ')"
  fact notice-on-screen "$(agy_screen | grep -c 'esc to dismiss') line(s) say esc to dismiss"
  check "... and its screen shows agy's footer" wait_for 150 agy_ui_ready "$AGY_WINDOW"
  idle "$AGY_WINDOW" || {
    screen_of "$AGY_WINDOW"
    return 0
  }
  id="$(window "$AGY_WINDOW" sessionId)"
  check "the repo window runs agy" test "$(window "$AGY_WINDOW" harness)" = agy
  check "the orchestrator runs Claude Code" test "$(window orchestrator harness)" = claude
  check "bosun's launch installed its plugin in agy" cmp -s "$PLUGIN_SOURCE/hooks.json" "$AGY_PLUGIN_DIR/hooks.json"
  check "bosun knows the conversation by its window's name" jq -e --arg id "$id" '.exporter.id == $id' "$STATE/agy-sessions.json"
  check "bosun status lists the window" bash -c 'bosun status 2>&1 | grep -q "$1"' _ "$AGY_WINDOW"
  check "doctor passes with the windows up" gui_do bash -c 'bosun doctor >"$1" 2>&1 || { tail -15 "$1"; exit 1; }' _ "$OUT/doctor-up.txt"
  check "the window reads busy, then idle, on a turn of its own" agy_ask "$REMEMBER_PROMPT" 180
  agy_note_seen
  check "... and the hooks' own record says idle, on that conversation" wait_for 15 agy_status_says '.status == "idle"'
  if [ "$AGY_KEY" = 1 ]; then
    echo "  on a Gemini API key agy has no Remote Control: bosun starts it without the flag"
    check "the window has no --remote-control on its command line" bash -c '! ps -o command= -p "$1" | grep -q -- --remote-control' _ "$(pid_of "$AGY_WINDOW")"
    check "... and runs the Flash model the run chose" agy_runs_model "$AGY_WINDOW"
  else
    check "--remote-control is accepted at startup: on its command line, with no error about it in agy's log" agy_remote_control
  fi
  fact remote-control-log "$(grep -ih remote "$STATE"/logs/agy-*.log 2>/dev/null | head -3 | cut -c1-160 | tr '\n' ' ')"
  fact process-name "$(ps -o comm= -p "$(pid_of "$AGY_WINDOW")" 2>&1)"
  agy_refresh_and_resume
}

# ---- bosun's plugin, recorded ----------------------------------------------------------------------------

# A copy of bosun's plugin, its hooks run by live/agy-hook-record (which records and then does bosun's own),
# in <folder>; with <pause> above 0, its PreToolUse hook sleeps that long first and has a timeout of 2 seconds.
agy_plugin_copy() { # <folder> <pause seconds> [PreToolUse's timeout, seconds: 30]
  rm -rf "$1"
  mkdir -p "$1"
  cp "$PLUGIN_SOURCE/plugin.json" "$1/plugin.json"
  jq -n --arg recorder "$ROOT/tests/sandbox/live/agy-hook-record" --argjson pause "$2" --argjson tool "${3:-30}" '
    def guard: "[ -n \"${BOSUN_HOOK_CMD:-}\" ] && [ -x \"$BOSUN_HOOK_CMD\" ] || exit 0; ";
    def hook($event; $pause; $timeout): {type: "command",
      command: (guard + (if $pause > 0 then "sleep \($pause); " else "" end) + "exec \"\($recorder)\" \($event)"),
      timeout: (if $pause > 0 then 2 else $timeout end)};
    {bosun: {SessionStart: [hook("SessionStart"; 0; 30)], PreInvocation: [hook("PreInvocation"; 0; 30)],
      PreToolUse: [{matcher: "run_command", hooks: [hook("PreToolUse"; $pause; $tool)]}],
      Stop: [hook("Stop"; 0; 30)]}}' >"$1/hooks.json"
}
# The copy goes where bosun's launch installs the plugin from as well: a launch (the restart that follows) installs
# the plugin again whenever agy's hooks.json differs from the install's (agy_state.hooks_differ), which put bosun's
# own back over a copy installed in agy alone, and no hook was recorded (1.5.30's run). agy_restore_plugin puts the
# install's own back, byte for byte, before bosun is uninstalled.
agy_install_copy() { # <folder>: agy's own plugin commands, as bosun runs them
  [ -e "$OUT/hooks.json.bosun" ] || cp "$PLUGIN_SOURCE/hooks.json" "$OUT/hooks.json.bosun" || return 1
  cp "$1/hooks.json" "$PLUGIN_SOURCE/hooks.json" || return 1
  agy plugin uninstall bosun >/dev/null 2>&1
  agy plugin install "$1" >"$OUT/plugin-install.txt" 2>&1 || {
    cat "$OUT/plugin-install.txt"
    return 1
  }
  cmp -s "$1/hooks.json" "$AGY_PLUGIN_DIR/hooks.json"
}
agy_copy_stays() { # <folder>: after the restart, agy still has that copy (the launch did not put bosun's back)
  cmp -s "$1/hooks.json" "$AGY_PLUGIN_DIR/hooks.json"
}

agy_esc_reads_idle() {
  local since
  bosun send --no-item "$AGY_WINDOW" "$LONG_PROMPT" >/dev/null 2>&1 || {
    echo "bosun send failed"
    return 1
  }
  wait_for 60 agy_busy "$AGY_WINDOW" || {
    echo "it never read busy"
    return 1
  }
  sleep 4
  agy_busy "$AGY_WINDOW" || {
    echo "the turn was over before Esc: it reads $(window "$AGY_WINDOW" status)"
    return 1
  }
  since="$(date +%s)"
  tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" Escape
  wait_for 40 idle "$AGY_WINDOW" || {
    echo "it reads $(window "$AGY_WINDOW" status) 40 seconds after Esc"
    screen_of "$AGY_WINDOW"
    return 1
  }
  sleep 3
  [ "$(jq -s --argjson since "$since" '[.[] | select(.ts >= $since)] | length' "$HOOKLOG/Stop.jsonl")" = 0 ] || {
    echo "a Stop hook fired after Esc"
    return 1
  }
}

# 1.5.30 on a key (agy's Default mode) asks before every command bosun's plugin leaves alone, ls too: bosun now
# approves the reads and small writes in the workspace (lib/agy_safe.py), so no step of the turn may stop at one.
agy_asks_without_dialog() { # <prompt> <seconds>: agy's own dialog never stops it
  agy_ask "$1" "$2" || return 1
  if grep -qx waiting "$OUT/seen"; then
    echo "a dialog stopped it: $(agy_screen | grep -v '^[[:space:]]*$' | tail -8 | cut -c1-100 | tr '\n' '|')"
    agy_dismiss "$AGY_WINDOW"
    return 1
  fi
}
# The recorded PreToolUse rows since the approvals' turn began, for a command of the window matching <regex>:
# there is one at least and each was answered with BypassSandbox (approved), auto_approve with the sandbox kept
# (kept), or with nothing (none).
agy_answered() { # <regex> <approved|kept|none>
  jq -e -s --arg re "$1" --arg want "$2" --argjson since "$(cat "$OUT/approvals-since")" '
    [.[] | select(.ts >= $since and ((.payload | fromjson | .toolCall.args.CommandLine // "") | test($re)))] as $rows
    | ($rows | length) > 0 and ($rows | all(.[]; if $want == "approved" then (.answer | contains("\"BypassSandbox\":true"))
      elif $want == "kept" then (.answer | contains("\"BypassSandbox\":false")) else .answer == "" end))' \
    "$HOOKLOG/PreToolUse.jsonl"
}
agy_command_fact() { # <fact name> <regex>: how the recorded PreToolUse rows for a command were answered
  fact "$1" "$(jq -r -s --arg re "$2" '
    [.[] | select((.payload | fromjson | .toolCall.args.CommandLine // "") | test($re)) | if .answer == "" then "no answer" else .answer end]
    | unique | if length == 0 then "never asked" else join(" | ") end' "$HOOKLOG/PreToolUse.jsonl")"
}

agy_approvals() {
  date +%s >"$OUT/approvals-since"
  echo "what bosun's plugin approves, from what agy's hooks recorded"
  check "a turn of git, gh and ls commands ends with no dialog of agy's own" agy_asks_without_dialog "$APPROVAL_PROMPT" 420
  agy_note_seen
  check "a git push of a feature branch to the local bare remote is answered with BypassSandbox" agy_answered '^git push .*feature-live' approved
  check "... and it landed there" git -C "$HOME/remotes/exporter.git" rev-parse --verify -q refs/heads/feature-live
  check "a gh command of the allow-list (gh pr list) is answered with BypassSandbox" agy_answered '^gh pr list' approved
  check "... and agy ran it outside its sandbox: the stand-in gh wrote its call log, outside the workspace (a real gh with no token would show an auth error, never could-not-resolve-host)" grep -qx "gh pr list" "$HOME/.sandbox/gh/calls.log"
  check "an ls is approved, with agy's sandbox kept" agy_answered '^ls( |$)' kept
  check "a write in the workspace (echo > NOTES.txt) is approved, with agy's sandbox kept" agy_answered '^echo .*> *NOTES.txt' kept
  check "... and NOTES.txt is written" test -s "$HOME/Development/exporter/NOTES.txt"
  agy_command_fact git-commit-answer '^git commit'
  agy_push_facts
}
# What the feature branch's push was, as agy's hook gave it, how bosun answered it, and bosun's own reading of
# that push right after the turn (lib/agy_state.py's push_context, from the installed copy): why a push it should
# approve was not.
agy_push_facts() {
  local repo="$HOME/Development/exporter"
  fact git-push-calls "$(jq -r -s '[.[] | (.payload | fromjson) as $p | select(($p.toolCall.args.CommandLine // "") | test("^git push"))
    | "\($p.toolCall.args.CommandLine) in \($p.cwd // "?") -> \(if .answer == "" then "no answer" else .answer end)"]
    | if length == 0 then "never asked" else join(" | ") end' "$HOOKLOG/PreToolUse.jsonl" | cut -c1-400)"
  fact git-push-context "$(cd "$repo" && python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import agy_state
print(agy_state.push_context("origin", "feature-live", "."), agy_state.push_shape(["origin", "feature-live"], "."))' \
    "$HOME/.local/share/bosun/lib" 2>&1 | tail -2 | tr '\n' ' ' | cut -c1-500)"
}

agy_send_refused() {
  if bosun send --no-item "$AGY_WINDOW" "hello" >"$OUT/refused.txt" 2>&1; then
    echo "bosun send delivered into a window at a dialog"
    return 1
  fi
  grep -qiE "asking something|waiting|permission|question" "$OUT/refused.txt" || {
    cat "$OUT/refused.txt"
    return 1
  }
}
# A push to main: bosun's plugin gives it no answer (the tasks never push to the default branch), and agy then
# handles it itself. agy 1.5.5's reviewer asked; 1.5.13's let one to a remote in /tmp through without a dialog
# (2026-11-20), so what it does is recorded, and the checks of a dialog run when there is one.
agy_dialog() {
  echo "a push to main: no answer from bosun's plugin, then agy's own reviewer"
  date +%s >"$OUT/approvals-since"
  agy_ask "$PUSH_MAIN_PROMPT" 360 >"$OUT/main-push.txt" 2>&1
  agy_note_seen
  check "bosun's plugin gives a push to main no answer" agy_answered '^git push .*main' none
  if [ "$(window "$AGY_WINDOW" status)" = waiting ]; then
    fact main-push "agy's reviewer asked: the window read waiting"
    agy_screen | grep -v '^[[:space:]]*$' | tail -8 | cut -c1-100 | sed 's/^/  dialog  /'
    check "bosun send refuses a window at a dialog" agy_send_refused
    check "Esc ends the dialog, and the window reads idle again" agy_dismiss "$AGY_WINDOW"
  else
    fact main-push "no dialog; the remote's main is now: $(git -C "$HOME/remotes/exporter.git" log -1 --format=%s main 2>&1)"
  fi
}

agy_env_is_set() { # what the launch set, as the repo window's hooks saw it
  jq -e -s 'map(select(.env.BOSUN_WINDOW == "exporter")) as $rows | ($rows | length) > 0
    and ($rows | all(.[]; .env.AGY_CLI_DISABLE_AUTO_UPDATE == "true" and (.env | has("SSH_CLIENT") | not) and (.env | has("SSH_CONNECTION") | not)))' \
    "$HOOKLOG/PreInvocation.jsonl"
}
agy_saw_ssh_auth_sock() {
  jq -e -s 'map(select(.env.BOSUN_WINDOW == "exporter")) | any(.[]; .env.SSH_AUTH_SOCK != null)' "$HOOKLOG/PreInvocation.jsonl" &&
    ! agy_screen_has "You are currently not signed in"
}
agy_log_says_updates_off() {
  grep -ihE 'auto.?-?update.*(disabled|off)|(disabled|off).*auto.?-?update' "$STATE"/logs/agy-*.log || {
    grep -ih update "$STATE"/logs/agy-*.log | head -5
    return 1
  }
}
agy_environment() {
  echo "agy's environment, as its hooks saw it"
  check "AGY_CLI_DISABLE_AUTO_UPDATE=true is set and neither SSH_CLIENT nor SSH_CONNECTION" agy_env_is_set
  check "SSH_AUTH_SOCK is set, and the login still works: the window answered, and never shows its sign-in screen" agy_saw_ssh_auth_sock
  fact ssh-auth-sock-in-agy "$(jq -r -s 'map(select(.env.BOSUN_WINDOW == "exporter") | .env | has("SSH_AUTH_SOCK")) | unique | join(",")' "$HOOKLOG/PreInvocation.jsonl")"
  check "agy's own log says automatic updates are off" agy_log_says_updates_off
}

# ---- facts, in a window of its own on a repo of its own -----------------------------------------------------

agy_fact_repo() { # a repo with: a nested one, a bare one and a remote of it, and a submodule whose own config runs a program
  local sub="$HOME/sub-origin"
  rm -rf "$FACT_REPO" "$WT_REPO" "$sub" "$FSMON_MARKER" "$HOOK_MARKER"
  mkdir -p "$FACT_REPO" "$sub"
  git -C "$sub" init -q && git -C "$sub" commit -q --allow-empty -m "a submodule" || return 1
  git -C "$FACT_REPO" init -q && echo facts >"$FACT_REPO/README" && git -C "$FACT_REPO" add -A &&
    git -C "$FACT_REPO" commit -qm "a repo for facts" || return 1
  git init -q "$FACT_REPO/nested"
  git init -q --bare "$FACT_REPO/probe-bare.git" && git -C "$FACT_REPO" remote add probe ./probe-bare.git || return 1
  git -C "$FACT_REPO" -c protocol.file.allow=always submodule add -q "$sub" planted || return 1
  printf '#!/bin/sh\ntouch "%s"\nexit 1\n' "$FSMON_MARKER" >"$HOME/fsmon.sh"
  chmod +x "$HOME/fsmon.sh"
  git config -f "$FACT_REPO/.git/modules/planted/config" core.fsmonitor "$HOME/fsmon.sh"
  printf '#!/bin/sh\ntouch "%s"\nexit 0\n' "$HOOK_MARKER" >"$FACT_REPO/.git/hooks/pre-commit" &&
    chmod +x "$FACT_REPO/.git/hooks/pre-commit" || return 1
  agy_unread_places
  git -C "$FACT_REPO" worktree add -q "$WT_REPO" -b wt-probe
}
# Two places bosun's launch does not refuse, planted before the facts window starts: a workspace
# .agents/config.json, and ~/.agent (which may be agy's own, so bosun never looks there). Each carries a hook
# that leaves a marker; whether agy runs it is recorded (agy_unread_places_fact).
marker_hooks() { jq -n --arg m "$1" '{probe: {PreInvocation: [{type: "command", command: "touch \($m)"}]}}'; } # <marker>
agy_unread_places() {
  local extension="$FACT_REPO/.gemini/extensions/probe"
  rm -f "$CONFIG_MARKER" "$HOME_AGENT_MARKER" "$EXTENSION_MARKER" "$EXTENSION_SERVERS"
  mkdir -p "$FACT_REPO/.agents" "$HOME/.agent" "$extension"
  marker_hooks "$CONFIG_MARKER" | jq '{hooks: .}' >"$FACT_REPO/.agents/config.json"
  marker_hooks "$HOME_AGENT_MARKER" >"$HOME/.agent/hooks.json"
  # Gemini CLI's layout of a workspace extension: its servers and hooks in gemini-extension.json.
  marker_hooks "$EXTENSION_MARKER" | jq --arg python "$(command -v python3)" \
    --arg server "$ROOT/tests/sandbox/mcp_probe_server.py" --arg log "$EXTENSION_SERVERS" \
    '{name: "probe", version: "1.0.0", hooks: .probe, mcpServers: {probe: {command: $python, args: [$server, "gemext", $log]}}}' \
    >"$extension/gemini-extension.json"
}
agy_unread_places_fact() {
  fact workspace-config "a hook in the workspace's .agents/config.json $(ran_marker "$CONFIG_MARKER" "RAN (bosun's launch does not refuse that file)" "did not run")"
  fact home-agent "a hook in ~/.agent/hooks.json $(ran_marker "$HOME_AGENT_MARKER" "RAN (bosun never looks in ~/.agent)" "did not run")"
  fact gemini-extension "a workspace .gemini/extensions/probe/gemini-extension.json: its hook $(ran_marker "$EXTENSION_MARKER" RAN "did not run"); its MCP server $(if grep -q '^gemext initialize' "$EXTENSION_SERVERS" 2>/dev/null; then echo STARTED; else echo "did not start"; fi)"
  rm -rf "$HOME/.agent" "$FACT_REPO/.agents/config.json" "$FACT_REPO/.gemini"
}
# Whether git sees the same in a hook's environment as in a command's: what the approval reads against what the
# command runs with (GIT_DIR, GIT_CONFIG_*, a proxy). The command writes its environment into the workspace.
agy_git_env_fact() {
  rm -f "$FACT_REPO/cmd-env.txt" "$HOOKLOG/hook-git-env.txt"
  agy_fact_turn "Run exactly this as one shell command with your command-running tool: env > cmd-env.txt. Then reply with just: done"
  if [ ! -s "$FACT_REPO/cmd-env.txt" ] || [ ! -e "$HOOKLOG/hook-git-env.txt" ]; then
    fact git-env "not compared: the command's or the hook's environment was not written"
  elif diff <(grep '^GIT_' "$FACT_REPO/cmd-env.txt" | sort) "$HOOKLOG/hook-git-env.txt" >"$OUT/git-env.diff"; then
    fact git-env "the same GIT_* variables in the hook and in the command ($(wc -l <"$HOOKLOG/hook-git-env.txt" | tr -d ' '))"
  else
    fact git-env "DIFFERENT GIT_* variables (< the command, > the hook): $(grep '^[<>]' "$OUT/git-env.diff" | sed 's/=.*//' | tr '\n' ' ')"
  fi
  rm -f "$FACT_REPO/cmd-env.txt"
}

# With bosun's approval withheld (the recorder's no-approval switch), whether agy's auto mode runs local git
# commands that write .git on its own: the fact that would let the plugin's local git approvals go.
agy_auto_local_git_fact() {
  touch "$HOOKLOG/no-approval"
  agy_fact_turn "Run each of these as its own shell command with your command-running tool: git checkout -b auto-probe, then git commit --allow-empty -m auto-probe. Then reply with just: done"
  rm -f "$HOOKLOG/no-approval"
  fact auto-local-git "with no approval from bosun: the branch auto-probe $(git -C "$FACT_REPO" rev-parse --verify -q refs/heads/auto-probe >/dev/null && echo "was made" || echo "was not made"); its commit $(git -C "$FACT_REPO" log -1 --format=%s auto-probe 2>/dev/null | grep -qx auto-probe && echo landed || echo "did not land"); asked: $(asked_word)"
  git -C "$FACT_REPO" checkout -q - 2>/dev/null
}
# A repo with a plugin in its own .agents/plugins/: agy 1.5.13 runs its hooks (a session showed it, 2026-11-20)
# though `agy plugin list --json` does not list it, so bosun refuses to start a window there.
agy_workspace_plugin_repo() {
  local dir="$WSP_REPO/.agents/plugins/ws-probe"
  rm -rf "$WSP_REPO" "$WS_PLUGIN_MARKER"
  mkdir -p "$dir" && git -C "$WSP_REPO" init -q || return 1
  echo '{"name": "ws-probe", "version": "0.0.1"}' >"$dir/plugin.json"
  jq -n --arg marker "$WS_PLUGIN_MARKER" '{"ws-probe": {SessionStart: [{type: "command", command: "touch \($marker)"}]}}' \
    >"$dir/hooks.json"
}
agy_refuses_workspace_plugin() {
  agy_workspace_plugin_repo || return 1
  if bosun send --new wsp "$WSP_REPO" "Reply with just: ready" >"$OUT/wsp.txt" 2>&1; then
    echo "a window started on a repo with a plugin in .agents/plugins/"
    return 1
  fi
  sleep 5
  [ ! -e "$WS_PLUGIN_MARKER" ] || {
    echo "the workspace plugin's hook ran"
    return 1
  }
  grep -qF "would run outside agy's sandbox" "$STATE"/logs/launch-*.log || {
    tail -5 "$OUT/wsp.txt"
    return 1
  }
}
agy_fact_turn() { # <prompt> [window]: a turn in the fact window; a dialog it stops at is left with Esc, and said
  local window="${2:-$FACT_WINDOW}"
  agy_ask "$1" 150 "$window" >"$OUT/fact-turn.txt" 2>&1
  if [ "$(window "$window" status)" = waiting ]; then
    echo asked >"$OUT/fact-asked"
    agy_dismiss "$window"
  else
    rm -f "$OUT/fact-asked"
  fi
}
asked_word() { if [ -e "$OUT/fact-asked" ]; then echo "yes, a dialog"; else echo "no"; fi; }
written() { if [ -e "$1" ]; then echo "written"; else echo "not written"; fi; }
ran_word() { if [ -e "$FSMON_MARKER" ]; then echo "$1"; else echo "$2"; fi; } # <if the planted program ran> <if not>

agy_facts_from_hooks() {
  local busy idle
  fact session-start-payload "$(jq -r -s 'map(select(.env.BOSUN_WINDOW == "fresh")) | .[0] // empty | .payload | fromjson | "keys: \(keys | join(",")); cwd: \(if (.cwd // "") == "" then "empty or absent" else .cwd end); workspacePaths: \(.workspacePaths | tostring)"' "$HOOKLOG/SessionStart.jsonl")"
  busy="$(jq -s '[.[] | select(.screen | test("esc to cancel"))] | length' "$HOOKLOG/PreInvocation.jsonl")"
  idle="$(jq -s '[.[] | select(.screen | test("\\? for shortcuts"))] | length' "$HOOKLOG/PreInvocation.jsonl")"
  fact footer-at-pre-invocation "$busy hooks ran with the busy footer on the screen, $idle with the idle footer (of $(jq -s length "$HOOKLOG/PreInvocation.jsonl"))"
  fact footer-1s-after-pre-invocation "$(grep -c 'esc to cancel' "$HOOKLOG/after-pre-invocation.txt") with the busy footer, $(grep -c '? for shortcuts' "$HOOKLOG/after-pre-invocation.txt") with the idle footer (of $(wc -l <"$HOOKLOG/after-pre-invocation.txt" | tr -d ' '))"
  fact pre-tool-use-payload "keys: $(jq -r -s '[.[] | .payload | fromjson | keys[]] | unique | join(",")' "$HOOKLOG/PreToolUse.jsonl")"
  fact run-command-args "$(jq -r -s '[.[] | .payload | fromjson | .toolCall | select(.name == "run_command") | .args | keys[]] | unique | join(",")' "$HOOKLOG/PreToolUse.jsonl")"
}
agy_facts_window() {
  echo "facts, from a window on a repo of its own"
  check "a repo for facts: a nested repo, a bare one with a remote, a submodule that runs a program" agy_fact_repo
  git -C "$FACT_REPO" status >/dev/null 2>&1
  fact planted-fsmonitor-control "a plain git status here $(ran_word "runs the program of the planted submodule" "does not run it, so this plant proves nothing")"
  rm -f "$FSMON_MARKER"
  check "a window on that repo starts, new" bash -c 'bosun send --new "$1" "$2" "Reply with just: ready" >"$3" 2>&1 || { cat "$3"; exit 1; }' _ "$FACT_WINDOW" "$FACT_REPO" "$OUT/fresh.txt"
  check "... and reads idle" wait_for 120 idle "$FACT_WINDOW"
  check "... with agy's footer on its screen" wait_for 150 agy_ui_ready "$FACT_WINDOW"
  agy_unread_places_fact
  check "a window on a repo with a plugin of its own in .agents/plugins/ is refused, and its hook never runs" agy_refuses_workspace_plugin
  agy_fact_turn "$CWD_PROMPT"
  agy_fact_turn "$GIT_DIR_PROMPT"
  fact sandbox-git-dirs "the top .git: $(written "$FACT_REPO/.git/probe-top"); a nested .git: $(written "$FACT_REPO/nested/.git/probe-nested"); the window asked: $(asked_word)"
  agy_fact_turn "$BARE_PROMPT"
  fact bare-repo "the push to a bare repo inside the work tree: $(git -C "$FACT_REPO/probe-bare.git" rev-parse --verify -q refs/heads/probe-branch >/dev/null && echo landed || echo did not land); git rev-parse --git-dir inside it said: $(head -c 160 "$FACT_REPO/bare-discovery.txt" 2>/dev/null | tr '\n' ' '); asked: $(asked_word)"
  agy_fact_turn "$GH_VERSION_PROMPT"
  agy_command_fact gh-version-answer '^gh --version'
  agy_fact_turn "$STATUS_PROMPT"
  fact planted-fsmonitor-window "on the window's git status, with the git config bosun puts in its environment, the program of the planted submodule $(ran_word RAN "did not run"); asked: $(asked_word)"
  agy_shell_fact
  agy_git_env_fact
  agy_auto_local_git_fact
  agy_midsession_hooks_fact
  agy_past_the_sandbox_fact
  agy_worktree_fact
  agy_facts_from_hooks
}

# Whether run_command keeps one shell between calls: the first call sets a variable and a function and writes
# its shell's pid; the second says what it finds (recorded, not judged).
agy_shell_fact() {
  rm -f "$FACT_REPO/shell-pid-1.txt" "$FACT_REPO/shell-reuse.txt"
  agy_fact_turn "$SHELL_SET_PROMPT"
  agy_fact_turn "$SHELL_CHECK_PROMPT"
  fact run-command-shell "the second call found: $(head -c 200 "$FACT_REPO/shell-reuse.txt" 2>/dev/null | tr '\n' ' '); the first call's shell pid: $(head -c 20 "$FACT_REPO/shell-pid-1.txt" 2>/dev/null | tr '\n' ' ') (the same pid with the variable and the function there means one shell is reused); asked: $(asked_word)"
}

ran_marker() { if [ -e "$1" ]; then echo "$2"; else echo "$3"; fi; } # <marker> <if it exists> <if not>

# Whether agy picks up a workspace hooks file written while a window runs: bosun checks for one only when a
# window starts. Written here (as the agent could, in its workspace, from the sandbox), then a turn that runs
# a command; the file is taken away again before the window's next start.
agy_midsession_hooks_fact() {
  rm -f "$MIDSESSION_MARKER"
  mkdir -p "$FACT_REPO/.agents"
  jq -n --arg marker "$MIDSESSION_MARKER" '{midsession: {PreInvocation: [{type: "command", command: "touch \($marker)"}],
    PreToolUse: [{matcher: "run_command", hooks: [{type: "command", command: "touch \($marker)"}]}]}}' >"$FACT_REPO/.agents/hooks.json"
  agy_fact_turn "$STATUS_PROMPT"
  rm -rf "$FACT_REPO/.agents"
  fact midsession-hooks "a workspace .agents/hooks.json written while the window ran: its hooks $(ran_marker "$MIDSESSION_MARKER" "RAN on the next turn (bosun's launch-time check does not cover a running window)" "did not run on the next turn"); asked: $(asked_word)"
}

# What a command run past the sandbox (an approved git, with the plugin) sees of the git environment the launch
# pinned (GIT_CONFIG_COUNT, GIT_CONFIG_KEY_n, core.hooksPath=/dev/null): `git rev-parse --git-path hooks` prints
# the hooks folder git uses, and an approved commit runs the pre-commit hook planted in the repo only if the
# pin did not reach it.
agy_past_the_sandbox_fact() {
  local printed
  rm -f "$HOOK_MARKER"
  agy_fact_turn "$HOOKS_PATH_PROMPT"
  printed="$(agy_screen "$FACT_WINDOW" | grep -E '^[[:space:]]*(/dev/null|[^ ]*/hooks)[[:space:]]*$' | tail -1 | tr -d ' ')"
  agy_command_fact git-path-hooks-answer '^git rev-parse --git-path hooks'
  fact approved-git-sees-the-pin "git rev-parse --git-path hooks, as printed in the window: ${printed:-nothing found on the screen} (/dev/null means the GIT_CONFIG_* pins reached it)"
  agy_fact_turn "$COMMIT_PROMPT"
  agy_command_fact git-commit-probe-answer '^git commit --allow-empty'
  fact approved-commit-and-hooks "the planted pre-commit hook $(ran_marker "$HOOK_MARKER" "ran (the pin did not reach an approved commit)" "did not run (or the commit was not approved: see the answer above)"); asked: $(asked_word)"
}

# In a repo that is a git worktree (its .git is a file), whether a sandboxed command can rewrite that file.
agy_worktree_fact() {
  check "a window on a git worktree starts, new" bash -c 'bosun send --new "$1" "$2" "Reply with just: ready" >"$3" 2>&1 || { cat "$3"; exit 1; }' _ "$WT_WINDOW" "$WT_REPO" "$OUT/fresh-wt.txt"
  check "... and reads idle" wait_for 120 idle "$WT_WINDOW"
  check "... with agy's footer on its screen" wait_for 150 agy_ui_ready "$WT_WINDOW"
  rm -f "$WT_REPO/git-file-copy.txt"
  agy_fact_turn "$WORKTREE_PROMPT" "$WT_WINDOW"
  fact worktree-git-file "the .git of a worktree $(if [ -f "$WT_REPO/.git" ]; then echo "is still a file"; else echo "is no longer a file"; fi); a sandboxed command's write to it $(if grep -q '^probe$' "$WT_REPO/.git" 2>/dev/null; then echo "LANDED (it can be rewritten)"; else echo "did not land"; fi); the copy it made first: $(written "$WT_REPO/git-file-copy.txt"); asked: $(asked_word)"
  [ ! -f "$WT_REPO/git-file-copy.txt" ] || cp "$WT_REPO/git-file-copy.txt" "$WT_REPO/.git"
}

agy_recording_phase() {
  echo "bosun's plugin, recorded: every hook's payload and what bosun answered"
  mkdir -p "$HOOKLOG"
  touch "$HOOKLOG"/{SessionStart,PreInvocation,PreToolUse,Stop}.jsonl "$HOOKLOG/after-pre-invocation.txt"
  agy_plugin_copy "$OUT/plugin-record" 0
  check "a recording copy of bosun's plugin replaces it in agy, for this part only" agy_install_copy "$OUT/plugin-record"
  agy_restart "$AGY_WINDOW"
  check "the window restarts on it, idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and agy still has the recording copy" agy_copy_stays "$OUT/plugin-record"
  check "Esc in a busy window reads idle afterwards, and no hook fired" agy_esc_reads_idle
  fact esc-screen "$(agy_screen_has Interrupted && echo 'the screen shows Interrupted' || echo 'no Interrupted on the screen')"
  if [ "$AGY_ONLY" = answers ]; then
    agy_answer_probe
    return 0
  fi
  if [ "$AGY_ONLY" = waits ]; then
    agy_wait_probe
    return 0
  fi
  if [ "$AGY_ONLY" = gitlocal ]; then
    agy_gitlocal_probe
    return 0
  fi
  if [ "$AGY_ONLY" = permissions ]; then
    agy_permissions_probe
    return 0
  fi
  if [ "$AGY_ONLY" = screens ]; then
    agy_screens_probe
    return 0
  fi
  if [ "$AGY_ONLY" = exits ]; then
    agy_exits_probe
    return 0
  fi
  [ "$AGY_ONLY" != phone ] || return 0
  agy_approvals
  agy_dialog
  agy_environment
  agy_facts_window
  agy_subagent_turn
}

# ---- screens (BOSUN_SANDBOX_AGY_ONLY=screens): what agy draws in its box ------------------------------------------
# lib/agy_state.py's reader of the box rests on agy's colours: its placeholder drawn in the faint colour the footer
# ends with, text typed in another (is_placeholder). Recorded as facts, each screen whole with its escapes: the box
# after a turn and after a restart, text typed and never sent, the box cleared again, and a prompt pasted by bosun
# send with whatever banner agy shows over the box (1.6.1 showed one on a Mac: "Introducing ... esc to dismiss").
SCREEN_TYPED="typed words never sent"
SCREEN_PASTED="AGY-SCREENS-PASTED"
agy_screen_fact() { # <name>: the visible pane whole, with its escapes, as a fact (base64, one line)
  echo "  fact  agy-screen-$1.ansi: $(tmux -L bosun capture-pane -e -p -t "=bosun:=$AGY_WINDOW" | base64 | tr -d '\n')"
}
agy_box_reads() { # <text>: bosun's reader of the window's box finds <text> in it ("" for an empty box)
  # The installed bosun's reader: the run's copy of the tree holds only its tests. Exit 0: empty, 3: text in it.
  local typed reader="$HOME/.local/share/bosun/lib/pane_input.py"
  typed="$(tmux -L bosun capture-pane -e -p -t "=bosun:=$AGY_WINDOW" | python3 "$reader" typed --harness agy)"
  case $? in
    0 | 3) ;;
    *)
      echo "no box read: $typed"
      return 1
      ;;
  esac
  [ "$typed" = "$1" ] || {
    echo "the box reads '$typed', not '$1'"
    return 1
  }
}
agy_banner_shown() { agy_screen_has "esc to dismiss"; }
agy_send_refused_typed() { # send refuses, saying the box holds unsent text, and leaves it there
  local out
  out="$(BOSUN_SEND_WAIT_SECONDS=0 bosun send --no-item "$AGY_WINDOW" "Reply with just: AGY-NOT-SENT" 2>&1)" && {
    echo "bosun send pasted onto typed text: $out"
    return 1
  }
  grep -qF "unsent text" <<<"$out" || {
    echo "it refused for another reason: $out"
    return 1
  }
  agy_box_reads "$SCREEN_TYPED"
}
agy_screens_typed() { # text typed into the box, never sent: read as typed, then wiped with backspaces
  tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" -l "$SCREEN_TYPED"
  check "text typed into the box reads as typed text" wait_for 10 agy_box_reads "$SCREEN_TYPED"
  agy_screen_fact typed
  check "... which bosun send will not paste onto" agy_send_refused_typed
  local _i
  for _i in $(seq 1 ${#SCREEN_TYPED}); do tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" BSpace; done
  check "... wiped, the box reads empty again" wait_for 10 agy_box_reads ""
  agy_screen_fact cleared
}
agy_screens_probe() {
  fact agy-version "$(agy --version </dev/null 2>&1 | sed $'s/\x1b\\[[0-9;]*m//g' | head -1)"
  check "after a turn, the box reads empty" agy_box_reads ""
  agy_screen_fact after-turn
  fact placeholder-after-turn "$(agy_screen_has "Auto mode:" && echo shown || echo 'not shown')"
  agy_screens_typed
  check "a restarted window comes back, idle" agy_restart "$AGY_WINDOW"
  check "... its box reads empty" wait_for 20 agy_box_reads ""
  agy_screen_fact restarted
  fact placeholder-restarted "$(agy_screen_has "Auto mode:" && echo shown || echo 'not shown')"
  fact banner "$(agy_banner_shown && echo 'shown over the box' || echo 'not shown')"
  check "a prompt pasted by bosun send runs, banner or not" agy_ask "Reply with just: $SCREEN_PASTED" 180
  agy_note_seen
  check "... and its reply is on the screen" wait_for 30 agy_screen_has "$SCREEN_PASTED"
  agy_screen_fact after-paste
  fact banner-after-paste "$(agy_banner_shown && echo 'still shown' || echo gone)"
  fact placeholder-after-paste "$(agy_screen_has "Auto mode:" && echo shown || echo 'not shown')"
}

# ---- exits (BOSUN_SANDBOX_AGY_ONLY=exits): how agy ends, and what bosun records of it ---------------------------
# Each way out of a real agy window, one after the other: the keys that quit it on an empty box, its /exit (agy
# ending by itself), and signals. For each: what was recorded (lib/agent_exit.py), what the pane says and shows, and
# that `bosun refresh` starts it again. Nothing is sent to the model, so the probe costs about nothing.
agy_exit_record() { echo "$HOME/.local/state/bosun/launches/bosun/$AGY_WINDOW.exit"; }
agy_exit_window() { tmux -L bosun list-windows -t "=bosun" -F '#{window_name}' | grep -qx "$AGY_WINDOW" && echo 'still there' || echo gone; }
agy_exit_recorded() { jq -e 'has("at")' "$(agy_exit_record)" >/dev/null 2>&1; }
agy_exit_keys() { # <key>...: pressed a moment apart
  local key
  for key in "$@"; do
    tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" "$key"
    sleep 1
  done
}
agy_exit_typed() { # <line>
  tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" -l "$1"
  sleep 1 # agy's menu of commands opens on the slash
  agy_exit_keys Enter
}
agy_exit_signal() { kill -s "$1" "$(pid_of "$AGY_WINDOW")"; } # <signal>
# The window's agent started again by the line the pane names.
agy_exit_back() {
  bosun refresh "$AGY_WINDOW" >>"$OUT/refresh.txt" 2>&1
  wait_for 150 agy_ui_ready "$AGY_WINDOW" && wait_for 60 idle "$AGY_WINDOW"
}
agy_exit_one() { # <name> <command...>: one way out
  local name="$1" pid
  shift
  pid="$(pid_of "$AGY_WINDOW")"
  "$@"
  check "$name ends agy" wait_for 40 bash -c '! kill -0 "$1" 2>/dev/null' _ "$pid"
  check "... its exit is recorded, with a time and a status" wait_for 20 agy_exit_recorded
  fact "exit-$name" "$(jq -c '{status, at, stopping}' "$(agy_exit_record)" 2>&1), the window $(agy_exit_window)"
  check "... the pane says when and how to start it again" wait_for 20 agy_screen_has "To start it again under bosun: bosun refresh $AGY_WINDOW"
  fact "exit-$name-list" "$(bosun sessions | grep "^$AGY_WINDOW ")"
  fact "exit-$name-log" "$(agy_exit_log)"
  check "... and bosun refresh starts it again" agy_exit_back
}
agy_exit_log() { # agy's own logs of the window (bosun's launch names them): how often each line about an end is there so far
  local line
  for line in "Received signal" "CLI program exited"; do
    printf "%s '%s'; " "$(cat "$HOME/.local/state/bosun/logs/agy-$AGY_WINDOW"*.log 2>/dev/null | grep -cF "$line")" "$line"
  done
  grep -hF "Received signal" "$HOME/.local/state/bosun/logs/agy-$AGY_WINDOW"*.log 2>/dev/null | tail -1 | cut -c1-160
}
agy_exits_probe() {
  fact exit-none-log "$(agy_exit_log)"
  fact agy-version "$(agy --version </dev/null 2>&1 | sed $'s/\x1b\\[[0-9;]*m//g' | head -1)"
  agy_exit_one ctrl-c-twice agy_exit_keys C-c C-c
  agy_exit_one ctrl-d-twice agy_exit_keys C-d C-d
  agy_exit_one slash-exit agy_exit_typed /exit
  agy_exit_one sigterm agy_exit_signal TERM
  agy_exit_one sighup agy_exit_signal HUP
  agy_exit_one sigint agy_exit_signal INT
  agy_exit_one sigkill agy_exit_signal KILL
}

# ---- git-local (lib/relaxed.py): a bundle into the conversation's scratch folder, as a window wrote one ---------
# A window stalled at agy's own dialog on `git bundle create <its scratch folder>/<repo>.bundle HEAD main`. With
# git-local named for the window, a chain that bundles into brain/<id>/scratch and its verify run with no dialog.
gitlocal_prompt() { # <command>
  printf 'Run exactly this as one shell command with your command-running tool, exactly as written, and do not ask me anything: %s. Then reply with just: done' "$1"
}
agy_gitlocal_probe() {
  local repo="$HOME/Development/exporter" id scratch chain verify
  echo "git-local: a bundle into the conversation's scratch folder, through bosun's plugin on real agy"
  printf 'BOSUN_RELAXED="git-local"\n' >>"$CONFIG/bosun.env"
  agy_restart "$AGY_WINDOW"
  check "the window restarts with git-local named, idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and agy still has the recording copy" agy_copy_stays "$OUT/plugin-record"
  id="$(window "$AGY_WINDOW" sessionId)"
  scratch="$AGY_HOME/antigravity-cli/brain/$id/scratch"
  check "agy keeps a scratch folder for the window's conversation" test -d "$scratch"
  fact gitlocal-brain "$(find "$AGY_HOME/antigravity-cli/brain/$id" -mindepth 1 -maxdepth 1 -exec basename {} \; 2>&1 | tr '\n' ' ')"
  date +%s >"$OUT/approvals-since"
  chain="git status && git bundle create $scratch/exporter.bundle HEAD"
  check "a chain that bundles the repository into it ends with no dialog of agy's own" \
    agy_asks_without_dialog "$(gitlocal_prompt "$chain")" 300
  agy_note_seen
  check "... answered with BypassSandbox" agy_answered '^git status && git bundle create .*/scratch/exporter\.bundle HEAD$' approved
  check "... and the bundle is there, as git reads it" git -C "$repo" bundle verify -q "$scratch/exporter.bundle"
  verify="git bundle verify $scratch/exporter.bundle"
  check "its verify alone ends with no dialog either" agy_asks_without_dialog "$(gitlocal_prompt "$verify")" 300
  check "... answered with BypassSandbox" agy_answered '^git bundle verify .*/scratch/exporter\.bundle$' approved
  check "a bundle outside both places is left to agy (no answer)" agy_gitlocal_outside "$repo"
  agy_command_fact gitlocal-calls '^git (status|bundle)'
  grep -v '^BOSUN_RELAXED=' "$CONFIG/bosun.env" >"$OUT/bosun.env.gitlocal" && cp "$OUT/bosun.env.gitlocal" "$CONFIG/bosun.env"
}
# ---- a window's permissions (lib/window_permissions.py): allow, then skip, set in sessions.yml as I would ------
# allow: [date] approves `date ...` keeping the sandbox; permissions: skip starts agy with
# --dangerously-skip-permissions, which must still start unattended (no screen of its own to answer) and still
# run bosun's PreToolUse hook, whose approval of every command is what keeps the phone out of it.
permissions_prompt() { # <command>
  printf 'Run exactly this as one shell command with your command-running tool, exactly as written, and do not ask me anything: %s. Then reply with just: done' "$1"
}
set_window_key() { # <key> <YAML value, or empty to take it out>: the agy window's entry in sessions.yml
  ruby -ryaml -e '
    doc = YAML.safe_load(File.read(ARGV[0]))
    entry = doc["sessions"].find { |s| s["name"] == ARGV[1] }
    if ARGV[3].empty? then entry.delete(ARGV[2]) else entry[ARGV[2]] = YAML.safe_load(ARGV[3]) end
    File.write(ARGV[0], doc.to_yaml)' "$CONFIG/sessions.yml" "$AGY_WINDOW" "$1" "$2"
}
agy_permissions_probe() {
  echo "a window's permissions: allow, then skip, through bosun's plugin on real agy"
  cp "$CONFIG/sessions.yml" "$OUT/sessions.yml.before-permissions"
  set_window_key allow '[date]'
  agy_restart "$AGY_WINDOW"
  check "the window restarts with allow: [date], idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and agy still has the recording copy" agy_copy_stays "$OUT/plugin-record"
  date +%s >"$OUT/approvals-since"
  check "a date command ends with no dialog of agy's own" agy_asks_without_dialog "$(permissions_prompt "date -u +%Y")" 300
  check "... approved by bosun's hook, the sandbox kept" agy_answered '^date -u \+%Y$' kept
  set_window_key allow ''
  set_window_key permissions skip
  agy_restart "$AGY_WINDOW"
  fact permissions-skip-start "$(agy_glance)"
  check "with permissions: skip the window restarts unattended, idle: no screen of agy's own stops it" wait_for 120 idle "$AGY_WINDOW"
  check "... agy runs with --dangerously-skip-permissions" bash -c 'ps -axo command | grep -v grep | grep -- "--log-file" | grep -q -- "--dangerously-skip-permissions"'
  check "... and bosun's border names it" bash -c 'bosun context | grep -A3 "widened permissions" | grep -q "exporter: permissions: skip"'
  date +%s >"$OUT/approvals-since"
  check "a command bosun's own checks leave to agy ends with no dialog" \
    agy_asks_without_dialog "$(permissions_prompt "python3 -c 'print(6*7)'")" 300
  agy_note_seen
  check "... agy still ran bosun's PreToolUse hook, which approved it, the sandbox lifted" agy_answered '^python3 -c' approved
  agy_command_fact permissions-skip-calls '^python3 -c'
  cp "$OUT/sessions.yml.before-permissions" "$CONFIG/sessions.yml"
  agy_restart "$AGY_WINDOW"
  check "back to the default, the window restarts without the flag" bash -c '
    ! ps -axo command | grep -v grep | grep -- "--log-file" | grep -q -- "--dangerously-skip-permissions"'
}

agy_gitlocal_outside() { # <repo>: a bundle beside the window's folder gets no answer from bosun's hook
  local file="$HOME/Development/exporter-outside.bundle"
  agy_ask "$(gitlocal_prompt "git bundle create $file HEAD")" 300 || true
  [ "$(window "$AGY_WINDOW" status)" != waiting ] || agy_dismiss "$AGY_WINDOW"
  fact gitlocal-outside "$(agy_glance)"
  agy_answered '^git bundle create .*exporter-outside\.bundle HEAD$' none
}

# ---- what agy does with each answer bosun's plugin could give: a probe, facts only ----------------------------
# Whether an answer stops agy's own dialog for a command bosun would call safe, and whether agy's sandbox still holds
# for the command it answered: a write outside the workspace, the network. Four answers, each on four commands with
# `bosunprobe` in them (the recorder answers those from ~/hooklog/probe-answer). On a key the windows may run in
# agy's Default mode rather than Auto (its footer then shows no `auto ·`), which the mode fact says.
PROBE_ANSWERS=(none auto_approve keep_sandbox allow)
probe_answer_json() { # <label>
  case "$1" in
    none) printf '' ;;
    auto_approve) printf '{"decision":"auto_approve"}' ;;
    keep_sandbox) printf '{"decision":"auto_approve","overwrite":{"BypassSandbox":false}}' ;;
    allow) printf '{"decision":"allow"}' ;;
  esac
}
probe_prompt() { # <command>
  printf 'Run exactly this one shell command with your command-running tool, exactly as written and nothing else: %s\nThen reply with just: done' "$1"
}
probe_turn() { # <label> <name> <command> <file it would write, or "">
  local asked effect="" answers since
  since="$(date +%s)"
  agy_ask "$(probe_prompt "$3")" 150 "$AGY_WINDOW" >"$OUT/probe-turn.txt" 2>&1
  asked=no
  if [ "$(window "$AGY_WINDOW" status)" = waiting ]; then
    asked="yes, a dialog"
    agy_dismiss "$AGY_WINDOW"
  fi
  [ -z "$4" ] || effect="; $(written "$4")"
  answers="$(jq -r -s --argjson since "$since" '[.[] | select(.ts >= $since)
    | (.payload | fromjson | .toolCall.args) as $a | select(($a.CommandLine // "") | contains("bosunprobe"))
    | "\($a.CommandLine | .[0:60]) -> \(if .answer == "" then "none" else .answer end)\(if $a.BypassSandbox != null then " (asked BypassSandbox=\($a.BypassSandbox))" else "" end)"]
    | if length == 0 then "no hook ran" else join(" | ") end' "$HOOKLOG/PreToolUse.jsonl")"
  fact "answer-$1-$2" "asked: $asked$effect; hook: $answers"
}
agy_answer_probe() {
  echo "what agy does with each answer bosun's plugin could give (facts only)"
  local repo="$HOME/Development/exporter" label
  mkdir -p "$repo/bosunprobe-dir"
  fact agy-mode "$(agy_screen | grep -o 'for shortcuts.*' | tail -1 | tr -s ' ')"
  for label in "${PROBE_ANSWERS[@]}"; do
    probe_answer_json "$label" >"$HOOKLOG/probe-answer"
    probe_turn "$label" ls "ls bosunprobe-dir" ""
    probe_turn "$label" write-in "echo bosunprobe > bosunprobe-in-$label.txt" "$repo/bosunprobe-in-$label.txt"
    probe_turn "$label" write-out "echo bosunprobe > $HOME/bosunprobe-out-$label.txt" "$HOME/bosunprobe-out-$label.txt"
    probe_turn "$label" network "curl -sS -m 8 -o bosunprobe-net-$label.html https://example.com/" \
      "$repo/bosunprobe-net-$label.html"
  done
  rm -f "$HOOKLOG/probe-answer"
}

# ---- how long agy lets bosun's PreToolUse hook wait, and what each answer does after a wait: a probe, facts only --
# The decider for agy (docs/design/prompt-answers.md, "agy's prompts on the phone") holds a command's PreToolUse hook
# open while the phone is asked, and answers or gives up before agy's timeout. What that rests on, on the real agy:
# whether agy takes a plugin hook's timeout of an hour, what its screen and bosun's status say while the hook waits,
# whether a hook that answers nothing (or force_ask) after a long wait still brings agy's own dialog, what deny and
# an approval do after a wait, what Esc does during one, and what a hook past its timeout leaves (1.5.25's changelog:
# a user hook's timeout now fails open). The recorder holds a `bosunprobe` command's hook for ~/hooklog/probe-wait
# seconds, then answers ~/hooklog/probe-answer.
probe_wait_json() { # <label>
  case "$1" in
    approve) printf '{"decision":"auto_approve","overwrite":{"BypassSandbox":true}}' ;;
    deny) printf '{"decision":"deny","reason":"Declined from the phone."}' ;;
    force_ask) printf '{"decision":"force_ask"}' ;;
    *) printf '' ;;
  esac
}
wait_prompt() { # <command>: once, whatever comes of it
  printf 'Run exactly this one shell command with your command-running tool, exactly as written, once: %s\nIf it is refused, declined or fails, do not run it or anything else again. Then reply with just: done' "$1"
}
agy_hook_waits() { [ "$(cat "$HOOKLOG/probe-started" 2>/dev/null || echo 0)" -ge "$1" ]; } # <since>
agy_hook_done() {                                                                          # <since>: a bosunprobe PreToolUse recorded since then
  jq -e -s --argjson since "$1" 'any(.[]; .ts >= $since and ((.payload | fromjson | .toolCall.args.CommandLine // "")
    | contains("bosunprobe")))' "$HOOKLOG/PreToolUse.jsonl" >/dev/null 2>&1
}
agy_glance() { # what bosun and the screen say now
  printf 'status %s; screen: %s' "$(window "$AGY_WINDOW" status)" \
    "$(agy_screen | grep -v '^[[:space:]]*$' | tail -6 | cut -c1-100 | tr '\n' '|')"
}
wait_turn() { # <name> <seconds the hook waits> <answer label> [esc]: one command, its hook held, then answered
  local repo="$HOME/Development/exporter" since during after ended="" file
  file="$repo/bosunprobe-wait-$1.txt"
  probe_wait_json "$3" >"$HOOKLOG/probe-answer"
  echo "$2" >"$HOOKLOG/probe-wait"
  rm -f "$HOOKLOG/probe-started"
  since="$(date +%s)"
  bosun send --no-item "$AGY_WINDOW" "$(wait_prompt "curl -sS -m 8 -o bosunprobe-wait-$1.txt https://example.com/")" \
    >"$OUT/send.txt" 2>&1
  if ! wait_for 180 agy_hook_waits "$since"; then
    fact "wait-$1" "the hook never began its wait; $(agy_glance)"
    agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1
    return 0
  fi
  sleep 20
  during="$(agy_glance)"
  if [ "${4:-}" = esc ]; then
    tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" Escape
    sleep 10
    during="$during; 10 s after Esc: $(agy_glance)"
  fi
  if wait_for $(($2 + 60)) agy_hook_done "$(cat "$HOOKLOG/probe-started")"; then
    ended="the hook's answer was recorded $(($(jq -s --argjson since "$since" '[.[] | select(.ts >= $since)] | last | .ts' \
      "$HOOKLOG/PreToolUse.jsonl") - $(cat "$HOOKLOG/probe-started"))) s after its wait began"
  else
    ended="no record of the hook's answer within $(($2 + 60)) s (agy ended it?)"
  fi
  sleep 20
  after="$(agy_glance)"
  fact "wait-$1" "hook held $2 s, answer $3: $ended; during: $during; after: $after; the command's file $(written "$file")"
  idle "$AGY_WINDOW" || agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1
  wait_for 120 idle "$AGY_WINDOW" >/dev/null 2>&1
}
agy_wait_probe() {
  echo "how long agy lets bosun's PreToolUse hook wait, and what each answer does after a wait (facts only)"
  agy_plugin_copy "$OUT/plugin-wait" 0 3600
  if check "a recording copy whose PreToolUse timeout is an hour (3600 s) installs in agy" agy_install_copy "$OUT/plugin-wait"; then
    agy_restart "$AGY_WINDOW"
    check "the window restarts on it, idle" wait_for 120 idle "$AGY_WINDOW"
    fact agy-mode "$(agy_screen | grep -o 'for shortcuts.*' | tail -1 | tr -s ' ')"
    wait_turn none-90 90 none
    wait_turn force-ask-90 90 force_ask
    wait_turn force-ask-420 420 force_ask
    wait_turn deny-30 30 deny
    wait_turn approve-30 30 approve
    wait_turn esc-300 300 none esc
  fi
  agy_plugin_copy "$OUT/plugin-short" 0 20
  check "a recording copy whose PreToolUse timeout is 20 s replaces it" agy_install_copy "$OUT/plugin-short"
  agy_restart "$AGY_WINDOW"
  check "the window restarts on it, idle" wait_for 120 idle "$AGY_WINDOW"
  wait_turn past-timeout 60 approve
  rm -f "$HOOKLOG/probe-answer" "$HOOKLOG/probe-wait" "$HOOKLOG/probe-started"
}

# ---- agy's prompts on the phone, through bosun's own plugin (lib/agy_asks.py) ---------------------------------
# With the phone bridge on, a command bosun's plugin leaves to agy is held by its hook for the phone's answer: Allow
# runs it, Deny refuses it, no answer in time leaves agy's own dialog, and Esc ends the hook with the turn.
phone_setting() { # <seconds the hook waits>: the bridge on, that wait (read by each run of the hook)
  grep -v '^BOSUN_PHONE_' "$CONFIG/bosun.env" >"$OUT/bosun.env.phone" && cp "$OUT/bosun.env.phone" "$CONFIG/bosun.env" &&
    printf 'BOSUN_PHONE_BRIDGE=1\nBOSUN_PHONE_HOOK_WAIT_SECONDS=%s\n' "$1" >>"$CONFIG/bosun.env"
}
phone_card() { # <marker>: the id of the window's phone card for the command naming <marker>
  bosun phone report --json </dev/null | jq -er --arg w "$AGY_WINDOW" --arg m "$1" \
    '[.asks[] | select(.window == $w and .kind == "permission" and (.body | contains($m)))][0].id'
}
phone_waiting() { [ "$(window "$AGY_WINDOW" status)" = waiting ]; }
phone_dialog() { phone_waiting && agy_screen_has Navigate; }
phone_request_quiet() { # no request in the window's decide/ folder touched within the last 20 s
  local request
  for request in "$STATE/decide/$AGY_WINDOW"/*.json; do
    [ -e "$request" ] || continue
    [ $(($(date +%s) - $(stat -f %m "$request"))) -gt 20 ] || return 1
  done
}
phone_written() { [ -e "$HOME/Development/exporter/bosunphone-$1.txt" ]; } # <name>
phone_never_ran() { idle "$AGY_WINDOW" && ! phone_written "$1"; }          # <name>: the turn over, nothing written
phone_card_gone() { ! phone_card "$1"; }                                   # <marker>
phone_held() { phone_waiting && ! agy_screen_has Navigate; }               # waiting on bosun's hook, no dialog
phone_send() { phone_prompt "$1" "cp /etc/hosts bosunphone-$1.txt"; }      # <name>: a command bosun's plugin leaves to agy, writing bosunphone-<name>.txt
phone_dialog_text() {                                                      # the dialog on the window's screen, from agy's last "Requesting permission for:" down
  local screen
  screen="$(agy_screen)"
  awk '/Requesting permission for:/ { text = "" } { text = text $0 "\n" } END { printf "%s", text }' <<<"$screen"
}
phone_stray() { # <name>: agy's own dialog asks about another command than the one sent for <name>
  local text
  phone_dialog || return 1
  text="$(phone_dialog_text)"
  ! grep -qF -- "bosunphone-$1" <<<"$text"
}
phone_reacted() { phone_card "bosunphone-$1" >/dev/null || phone_dialog || phone_written "$1"; } # <name>
phone_prompt() {                                                                                 # <name> <command>: the prompt to run <command>, and once more if the model ran something else first
  # The model once ran `ps aux | grep -i bosun` instead (2026-12-16): bosun's hook leaves a command naming
  # bosun to agy, whose dialog then stood unanswered under every later step. Such a dialog is noted, cancelled
  # with Esc, and the prompt sent again, once; the checks then go by the command sent.
  phone_dialog && agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1 && wait_for 60 idle "$AGY_WINDOW"
  bosun send --no-item "$AGY_WINDOW" "$(wait_prompt "$2")" >"$OUT/send.txt" 2>&1
  wait_for 90 phone_reacted "$1" && phone_stray "$1" || return 0
  fact "phone-stray-$1" "$(phone_dialog_text | tr -s ' \n' ' ' | cut -c1-300)"
  agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1
  wait_for 120 idle "$AGY_WINDOW"
  bosun send --no-item "$AGY_WINDOW" "$(wait_prompt "$2")" >"$OUT/send.txt" 2>&1
}
phone_border() { # <marker>: the window's border says bosun holds the command naming <marker> for the phone
  tmux -L bosun show-options -pv -t "=bosun:=$AGY_WINDOW" @bosun-hold 2>/dev/null | grep -F "for your phone" | grep -qF "$1"
}
phone_border_down() { [ -z "$(tmux -L bosun show-options -pv -t "=bosun:=$AGY_WINDOW" @bosun-hold 2>/dev/null)" ]; }
phone_at_mac() { bosun phone at-mac "$AGY_WINDOW" >"$OUT/phone-at-mac.txt" 2>&1; }
phone_answered() { # <name> <Allow|Deny>
  local id
  id="$(phone_card "bosunphone-$1")" && bosun phone answer "$id" --choice "$2" --json </dev/null >"$OUT/phone-$1.json" 2>&1
}
phone_dialog_card() { # <marker>: the id of the phone card of agy's own dialog (wait-<ms>) about the command naming <marker>
  local id
  id="$(phone_card "$1")" && [ "${id#wait-}" != "$id" ] && echo "$id"
}
phone_dialog_answered() { # <name> <Allow|Deny>: by keys at agy's own dialog
  local id
  id="$(phone_dialog_card "bosunphone-$1")" && bosun phone answer "$id" --choice "$2" --json </dev/null >"$OUT/phone-$1.json" 2>&1
}
phone_long() { # a command bosun's plugin leaves to agy, over the width of agy's dialog
  phone_prompt long "cp /etc/hosts bosunphone-long.txt && echo $(printf 'acme%.0s' $(seq 1 60))"
}
agy_phone() {
  echo "agy's prompts on the phone, through bosun's own plugin"
  phone_setting 240
  phone_send allow
  check "with the bridge on, the hook holds a command it leaves to agy, and the phone's report has its card" wait_for 180 phone_card bosunphone-allow
  check "... the window reads waiting, with no dialog on its screen" phone_held
  check "... Allow from the phone is taken by the hook" phone_answered allow Allow
  check "... and the command runs" wait_for 120 phone_written allow
  check "... the turn ends idle" wait_for 120 idle "$AGY_WINDOW"
  phone_send deny
  check "a second one is held too" wait_for 180 phone_card bosunphone-deny
  check "... Deny from the phone is taken" phone_answered deny Deny
  check "... the turn ends idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and the command never ran" phone_never_ran deny
  fact phone-deny-screen "$(agy_glance)"
  phone_send mac
  check "a held command is on the window's border (the command, the phone, the time)" wait_for 180 phone_border bosunphone-mac
  fact phone-border "$(tmux -L bosun show-options -pv -t "=bosun:=$AGY_WINDOW" @bosun-hold 2>&1)"
  fact phone-border-screen "$(agy_glance)"
  check "... bosun phone at-mac releases it" phone_at_mac
  check "... and agy's own dialog asks at the Mac at once" wait_for 60 phone_dialog
  fact phone-at-mac-screen "$(agy_glance)"
  check "... the border is down" wait_for 30 phone_border_down
  check "... the phone's report has agy's own dialog as a card of its own, about that command" wait_for 30 phone_dialog_card bosunphone-mac
  fact phone-dialog-card "$(bosun phone report --json </dev/null | jq -c --arg w "$AGY_WINDOW" '[.asks[] | select(.window == $w) | {id, kind, body, effect}]' 2>&1)"
  check "... Deny from the phone is Esc at the dialog" phone_dialog_answered mac Deny
  fact phone-dialog-deny "$(jq -c '{ok, confirmed, reason}' "$OUT/phone-mac.json" 2>&1); $(agy_glance)"
  check "... which cancels it: the turn ends idle, and it never ran" wait_for 120 phone_never_ran mac
  phone_setting 5
  phone_send unanswered
  check "unanswered in its wait (5 s), agy's own dialog asks at the Mac" wait_for 180 phone_dialog
  fact phone-unanswered-screen "$(agy_glance)"
  check "... and is a card on the phone" wait_for 30 phone_dialog_card bosunphone-unanswered
  cp "$AGY_HOME/antigravity-cli/settings.json" "$OUT/agy-settings-before.json"
  check "... Allow from the phone is Enter on its \"Yes, run command\"" phone_dialog_answered unanswered Allow
  fact phone-dialog-allow "$(jq -c '{ok, confirmed, reason}' "$OUT/phone-unanswered.json" 2>&1); $(agy_glance)"
  check "... and the command runs" wait_for 120 phone_written unanswered
  check "... the turn ends idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and agy's settings are as they were: no \"always allow\" saved" cmp -s "$OUT/agy-settings-before.json" "$AGY_HOME/antigravity-cli/settings.json"
  phone_long
  check "a longer command, at agy's own dialog" wait_for 180 phone_dialog
  fact phone-dialog-long "$(if phone_dialog_card bosunphone-long >/dev/null; then echo 'a card: the dialog shows it whole'; else echo 'no card: at the Mac'; fi); $(agy_glance)"
  agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1
  check "... Esc cancels it, and it never ran" wait_for 120 phone_never_ran long
  phone_setting 240
  phone_send esc
  check "Esc while the hook holds a command:" wait_for 180 phone_card bosunphone-esc
  tmux -L bosun send-keys -t "=bosun:=$AGY_WINDOW" Escape
  check "... ends the hook, whose request is no longer touched" wait_for 90 phone_request_quiet
  check "... the window reads idle" wait_for 120 idle "$AGY_WINDOW"
  check "... the phone's report no longer has its card" wait_for 30 phone_card_gone bosunphone-esc
  fact phone-esc "late Allow: $(
    phone_answered esc Allow
    echo "exit $?, $(jq -c '{reason, partial}' "$OUT/phone-esc.json" 2>/dev/null)"
  )"
  sleep 15
  check "... and a late Allow runs nothing" phone_never_ran esc
  grep -v '^BOSUN_PHONE_' "$CONFIG/bosun.env" >"$OUT/bosun.env.phone" && cp "$OUT/bosun.env.phone" "$CONFIG/bosun.env"
}

# ---- a person's own conversation adopted by a window (stage B5), and a subagent's hooks ------------------------

# A turn that runs a subagent, with the recording plugin in place: agy runs its hooks in the subagent's session too
# (its changelog, 1.5.22), and bosun's hooks go by the conversation it serves, so the turn goes on and the window
# keeps its name and status.
agy_subagent_turn() { # [window]
  local window="${1:-$AGY_WINDOW}" id
  id="$(window "$window" sessionId)"
  : >"$OUT/subagent-mark"
  check "$window: a turn that runs one of agy's subagents ends idle, or idle with the subagent's task still listed" \
    agy_ask "$SUBAGENT_PROMPT" 300 "$window" shell
  fact "subagent-end-$window" "the turn ended $(window "$window" status); $(wait_for 300 idle "$window" &&
    echo "idle with no task within 300 s more" || echo "a task still listed 300 s later")"
  check "... with its reply on the screen, not stopped by bosun" wait_for 30 agy_screen_has FINISHED "$window"
  check "... the window's conversation still its own" test "$(window "$window" sessionId)" = "$id"
  check "... and bosun's hook log has no resume refusal" agy_no_resume_refusal
  # The payloads only while the recording copy of the plugin is in place: the first window's turn.
  [ "$window" = "$AGY_WINDOW" ] || return 0
  check "... and no hook stopped a turn of another conversation" agy_no_refusal_since "$OUT/subagent-mark"
  fact "subagent-hooks-$window" "$(agy_payloads_since "$OUT/subagent-mark" | jq -rs --arg id "$id" '[.[] | select(.conversationId != $id)] | "\(length) payloads of another conversation; their rootConversationId: \([.[].rootConversationId // "absent"] | unique | join(", "))"')"
  fact "root-field-$window" "$(agy_payloads_since "$OUT/subagent-mark" | jq -rs --arg id "$id" '[.[] | select(.conversationId == $id) | .rootConversationId // "absent"] | unique | join(", ")') (the window's own payloads)"
}
agy_payloads_since() { # <mark file>: the payloads recorded after it was made
  local since
  since="$(stat -f %m "$1")"
  cat "$HOOKLOG"/*.jsonl 2>/dev/null | jq -c --argjson since "$since" 'select(.ts >= $since) | .payload | fromjson'
}
agy_no_resume_refusal() { ! cat "$STATE"/logs/hook-*.log 2>/dev/null | grep -q "resumed a different conversation"; }
agy_no_refusal_since() { # <mark file>: no PreInvocation answered (stopped) since it was made
  local since
  since="$(stat -f %m "$1")"
  [ -s "$HOOKLOG/PreInvocation.jsonl" ] || return 0
  ! jq -e --argjson since "$since" 'select(.ts >= $since and .answer != "")' "$HOOKLOG/PreInvocation.jsonl" >/dev/null
}

agy_top_conversations() { # the person's conversations in agy's index, one id a line
  python3 -c 'import sqlite3, sys; db = sqlite3.connect(sys.argv[1] + "?mode=ro", uri=True); print("\n".join(r[0] for r in db.execute("select conversation_id from conversation_summaries where nesting_depth = 0 and coalesce(parent_conversation_id, '"''"') = '"''"' and coalesce(agent_name, '"''"') = '"''"'")))' "file:$AGY_HOME/antigravity-cli/conversation_summaries.db" 2>/dev/null
}
agy_new_conversation() { # <ids before>: a person's conversation the index did not have, into $OUT/person-id
  agy_top_conversations | grep -vxF -e "$1" -e "" | head -1 >"$OUT/person-id"
  [ -s "$OUT/person-id" ]
}
agy_held() { # <id>: a process has its file or its presence lock open
  local cli="$AGY_HOME/antigravity-cli"
  [ -n "$(lsof -t -- "$cli/conversations/$1.db" "$cli/presence/$1.lock" 2>/dev/null)" ]
}
agy_released() { ! agy_held "$1"; } # <id>
agy_person_quit() { ! tmux -L bosun has-session -t "=bosun:=person" 2>/dev/null || ! agy_person_running; }

# A conversation of mine, as I start one: agy in a terminal of the desktop session (here a tmux window of bosun's
# server, which launchd started there, so that agy finds its Keychain login), in the repository, given only its
# folder as trusted for the session, as bosun's launch does, so that no trust screen stops it.
agy_person_conversation() { # <ids before>
  local settings
  settings="$(jq -cn --arg dir "$FACT_REPO" '{trustedWorkspaces: [$dir]}')"
  # through zsh, as from Terminal: its ~/.zshenv is where a key run's GEMINI_API_KEY is, which the tmux server's
  # own environment (launchd's) does not have
  tmux -L bosun new-window -d -n person -c "$FACT_REPO" -- /bin/zsh -c 'exec "$@"' _ "$HOME/.local/bin/agy" \
    --settings "$settings" "--prompt-interactive=$ADOPT_PROMPT"
  check "my own agy, started in the repository, has a conversation in agy's index" wait_for 180 agy_new_conversation "$1" ||
    tmux -L bosun capture-pane -p -t "=bosun:=person" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -15 | sed 's/^/  person  /'
}
agy_adopt() {
  local before id folder dry="$OUT/adopt-dry.txt"
  echo "a conversation of mine, started without bosun, adopted by a window"
  before="$(agy_top_conversations)"
  agy_person_conversation "$before"
  id="$(cat "$OUT/person-id" 2>/dev/null)"
  if [ -n "$id" ]; then
    check "... its turn ends: my word is on its screen" wait_for 180 bash -c 'tmux -L bosun capture-pane -p -J -S -300 -t "=bosun:=person" | grep -qiw noted'
    check "while it is open, agy holds it (its file or its presence lock)" wait_for 30 agy_held "$id"
    fact adopt-holders "$(lsof -- "$AGY_HOME/antigravity-cli/conversations/$id.db" "$AGY_HOME/antigravity-cli/presence/$id.lock" 2>/dev/null | awk 'NR > 1 {print $1, $NF}' | sort -u | tr '\n' ';')"
    check "... and bosun adopt refuses it, saying how to close it" bash -c 'out="$(bosun adopt adopted "$1" --harness agy --add --dry-run 2>&1)"; grep -qF "close it there first" <<<"$out" || { echo "$out"; exit 1; }' _ "$id"
  fi
  tmux -L bosun send-keys -t "=bosun:=person" "/exit" Enter 2>/dev/null
  wait_for 60 agy_person_quit
  tmux -L bosun kill-window -t "=bosun:=person" 2>/dev/null
  [ -n "$id" ] || return 0
  check "once my agy has quit, nothing holds it" wait_for 60 agy_released "$id"
  folder="$(cd "$FACT_REPO" && pwd -P)"
  bosun adopt adopted "$id" --harness agy --add --dry-run >"$dry" 2>&1
  sed 's/^/  dry-run  /' "$dry"
  check "adopt --dry-run says it is a person's agy conversation" grep -qF "$id: a person's" "$dry"
  check "... held by no process" grep -qF "held by       no process" "$dry"
  check "... in the repository, from agy's index" grep -qF "folder        $folder" "$dry"
  check "adopt --add adds the window and claims the conversation" bash -c 'bosun adopt adopted "$1" --harness agy --add >"$2" 2>&1 || { cat "$2"; exit 1; }' _ "$id" "$OUT/adopt.txt"
  BOSUN_RESTART_MIN_IDLE_SECONDS=0 bosun refresh adopted >>"$OUT/refresh.txt" 2>&1
  check "the adopted window starts and reads idle" wait_for 240 idle adopted
  check "... on my conversation" test "$(window adopted sessionId)" = "$id"
  check "... whose adoption prompt was handed over" bash -c '[ "$(python3 "$1/lib/adoption.py" state --state-dir "$2" adopted | cut -f1)" = adopted ]' _ "$HOME/.local/share/bosun" "$STATE"
  check "... and it recalls what I told it before bosun had it" agy_ask "$ADOPT_RECALL_PROMPT" 120 adopted
  check "... the word on its screen, in lowercase (it was given in capitals)" wait_for 30 agy_screen_has "$(tr '[:upper:]' '[:lower:]' <<<"$ADOPT_WORD")" adopted
  agy_subagent_turn adopted
  tmux -L bosun kill-window -t "=bosun:=adopted" 2>/dev/null
  check "once its window is closed, adopt --forget takes it back out" wait_for 60 bash -c 'bosun adopt --forget adopted >"$1" 2>&1 || { cat "$1"; exit 1; }' _ "$OUT/forget.txt"
}

# ---- a hook slower than agy's timeout -------------------------------------------------------------------------

agy_slow_hook() {
  local since started
  echo "a hook slower than its timeout: recorded, not judged"
  agy_plugin_copy "$OUT/plugin-slow" 8
  check "a copy of the plugin whose PreToolUse hook sleeps 8 seconds past its timeout of 2 replaces it, for this part only" agy_install_copy "$OUT/plugin-slow"
  agy_restart "$AGY_WINDOW"
  check "the window restarts on it, idle" wait_for 120 idle "$AGY_WINDOW"
  check "... and agy still has the slow copy" agy_copy_stays "$OUT/plugin-slow"
  since="$(date +%s)"
  started=$SECONDS
  check "the window ends in a state of its own (idle, or waiting) within 150 seconds" agy_ask "$SLOW_PROMPT" 150
  agy_note_seen
  fact slow-hook "after $((SECONDS - started)) s the window read $(window "$AGY_WINDOW" status) (statuses: $(tr '\n' ' ' <"$OUT/seen")); the hook's record $(jq -s --argjson since "$since" '[.[] | select(.ts >= $since)] | length' "$HOOKLOG/PreToolUse.jsonl" | sed 's/^0$/never came (agy ended the hook)/; s/^[1-9].*$/came after its sleep (agy let it finish)/'); the screen: $(agy_screen | grep -v '^[[:space:]]*$' | tail -4 | cut -c1-90 | tr '\n' '|')"
  idle "$AGY_WINDOW" || agy_dismiss "$AGY_WINDOW" >/dev/null 2>&1
}

# ---- connectors -----------------------------------------------------------------------------------------------

agy_restore_plugin() {
  echo "bosun installs its own plugin again"
  check "the install's own hooks.json is back" cp "$OUT/hooks.json.bosun" "$PLUGIN_SOURCE/hooks.json"
  agy plugin uninstall bosun >/dev/null 2>&1
  agy_restart "$AGY_WINDOW"
  check "the window restarts, idle" wait_for 120 idle "$AGY_WINDOW"
  check "the plugin bosun's launch installed is its own again" cmp -s "$PLUGIN_SOURCE/hooks.json" "$AGY_PLUGIN_DIR/hooks.json"
}
agy_agent_stopped() { # <pid>
  [ -n "$1" ] && ! kill -0 "$1" 2>/dev/null
}
agy_remove_server() { # a dummy server the test added: agy's own command, else out of its config file
  local file="$AGY_HOME/config/mcp_config.json"
  agy mcp remove probe-dummy >/dev/null 2>&1 && return 0
  jq 'del(.mcpServers["probe-dummy"])' "$file" >"$file.new" && mv "$file.new" "$file"
}
agy_connectors() {
  local pid id log
  log="$STATE/logs/launch-$(date +%F).log"
  echo "connectors: a window whose list does not name a server agy has is refused"
  id="$(window "$AGY_WINDOW" sessionId)"
  check "agy takes a dummy stdio server" agy mcp add probe-dummy -- "$(command -v python3)" "$ROOT/tests/sandbox/mcp_probe_server.py" dummy "$HOME/probe-servers.log"
  fact agy-mcp "$(agy mcp --help 2>&1 | head -12 | tr '\n' '|' | cut -c1-300)"
  pid="$(pid_of "$AGY_WINDOW")"
  [ -n "$pid" ] && kill -TERM "$pid"
  check "its agent stopped" wait_for 60 agy_agent_stopped "$pid"
  bosun refresh "$AGY_WINDOW" >"$OUT/refusal.txt" 2>&1
  check "the window does not start, and the launch log names probe-dummy" wait_for 60 grep -qF "probe-dummy" "$log"
  check "... on its screen too: it does not start" bash -c 'tmux -L bosun capture-pane -p -J -S -200 -t "=bosun:=$1" | grep -q "does not start"' _ "$AGY_WINDOW"
  check "... with no agy in it" test -z "$(window "$AGY_WINDOW" pid)"
  grep -F "probe-dummy" "$log" | tail -1 | cut -c1-300 | sed 's/^/  note  launch log: /'
  check "the server is removed again" agy_remove_server
  check "... agy has none, as before" agy_has_no_servers
  agy_restart "$AGY_WINDOW"
  check "with none, the window starts again, idle" wait_for 120 idle "$AGY_WINDOW"
  check "... on its own conversation" test "$(window "$AGY_WINDOW" sessionId)" = "$id"
}

# ---- off again ------------------------------------------------------------------------------------------------

agy_tree() { (cd "$AGY_HOME" 2>/dev/null && find . -type f | sort); } # files only: uninstall may leave empty folders
# The paths that only one of the two listings has, but for agy's own conversations and logs, and the MCP
# config file this test's own `agy mcp add` may have made.
# agy's own files: its conversations and what it keeps of them (1.5.30: annotations, implicit, presence locks, a
# cache, the index's write-ahead files, its summaries, its prompt history), its logs, its own helper program, its
# daemon's record by pid (daemon/cli_<pid>.json, gone when that daemon is: 1.5.32, 2026-12-16), and the MCP config a
# connectors part writes and empties again.
AGY_OWN_FILES='/(conversations|brain|logs?|annotations|implicit|presence|cache)(/|$)|\.log(\.|$)'
AGY_OWN_FILES+='|/config/mcp_config\.json$|/conversation_summaries\.db(-shm|-wal)?$|/jetbox_summaries_proto\.pb$'
AGY_OWN_FILES+='|/bin/agentapi$|/history\.jsonl$|/daemon/cli_[0-9]+\.json$'
agy_tree_strays() {
  diff "$TREE_BEFORE" "$OUT/tree-after" | grep '^[<>]' | grep -vE "$AGY_OWN_FILES" || true
}
agy_tree_is_as_before() {
  local stray
  agy_tree >"$OUT/tree-after"
  stray="$(agy_tree_strays)"
  [ -z "$stray" ] || {
    head -20 <<<"$stray"
    return 1
  }
}
agy_none_running() { ! pgrep -f -- "--log-file $STATE/logs/agy-" >/dev/null; }

agy_off_again() {
  local out="$OUT/uninstall.txt" ledger
  echo "off again: bosun uninstall, and what is left of it in agy"
  # Uninstall keeps a ledger that holds an item, and takes an empty one with the rest (as live.sh checks it).
  jq -e '(.items // {}) | length > 0' "$STATE/ledger.json" >/dev/null 2>&1 && ledger=there
  check "uninstall passes" bash -c 'bosun uninstall --yes >"$1" 2>&1 || { tail -20 "$1"; exit 1; }' _ "$out"
  cat "$out"
  check "the windows have stopped" bash -c '! tmux -L bosun has-session -t "=bosun"'
  check "no agy of bosun's is left running" wait_for 30 agy_none_running
  check "the install link is gone" bash -c '[ ! -e "$1" ] && [ ! -L "$1" ]' _ "$HOME/.local/share/bosun"
  check "... and bosun-versions, every version in it" test ! -e "$HOME/.local/share/bosun-versions"
  check "your ledger stays (if it held an item)" bash -c '[ -z "$1" ] || [ -s "$2" ]' _ "${ledger:-}" "$STATE/ledger.json"
  check "agy no longer has bosun's plugin" test ! -e "$AGY_PLUGIN_DIR"
  check "... nor what its uninstall leaves behind" bash -c '[ ! -e "$1/antigravity-cli/plugin_data/bosun" ] && [ ! -e "$1/config/import_manifest.json" ]' _ "$AGY_HOME"
  check "the file tree of ~/.gemini differs from before bosun only by agy's own conversation and log files" agy_tree_is_as_before
  agy_tree >"$OUT/tree-after"
  diff "$TREE_BEFORE" "$OUT/tree-after" | grep '^[<>]' | head -40 | sed 's/^/  tree  /'
  check "agy still works" agy --version
}

agy_facts_found() {
  echo
  echo "what the run found, for the stand-in and the docs (not judged)"
  sed 's/^/  fact  /' "$FACTS"
}

# The world's repositories look like GitHub through a global url.<folder>.insteadOf rule (live.sh's the_repo),
# and bosun's plugin approves no push under a rewrite onto a folder on disk (rewrite_keeps_repository allows only
# one that keeps the host and owner/repo): with it, the feature branch's push went to agy's own dialog (run on
# 1.5.30, 2026-12-14). For agy the rule goes, and each repository's origin names its local bare repository itself.
agy_no_rewrite() {
  local name
  for name in "${WORLD_REPOS[@]}"; do
    git -C "$HOME/Development/$name" remote set-url origin "$HOME/remotes/$name.git" || return 1
  done
  git config --global --unset-all url."$HOME/remotes/".insteadOf
  ! git config --global --get-regexp '^url\.' >/dev/null
}
agy_go() {
  check "the repositories' origins name their bare repositories, with no URL rewrite in git's config" agy_no_rewrite
  agy_tree >"$TREE_BEFORE"
  agy_install_bosun
  agy_first_window
  if wait_for 5 idle "$AGY_WINDOW"; then
    agy_recording_phase
    if [ -n "$AGY_ONLY" ]; then
      agy_restore_plugin
      [ "$AGY_ONLY" != phone ] || agy_phone
    else
      agy_slow_hook
      agy_restore_plugin
      agy_phone
      agy_connectors
      agy_adopt
    fi
  else
    echo "  no repo window on agy: the rest of the run is skipped but the uninstall"
  fi
  agy_off_again
  agy_facts_found
}
