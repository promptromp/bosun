# shellcheck shell=bash
# How `bosun launch` runs a window on Claude Code, in the functions every agent's module has. Sourced by
# libexec/bosun-launch, which holds the flow they serve.

# shellcheck disable=SC2034  # for run_agent, in the script that sources this
AGENT_BIN="$BOSUN_CLAUDE_BIN"

# A repo window's worktrees folder (worktrees_folder, lib/common.sh) as an additional working directory, so
# that a worktree the agent makes there (the new-work rule) does not stop the window at Claude Code's question
# about a read outside its working directories; nobody may be there to answer it. That folder only, never
# the repository's parent, which would reach every repository beside it. Nothing when there is no such folder.
# Claude Code drops a directory that does not exist when the session starts, so the launch makes it first.
worktrees_folder_settings() {
  local folder
  folder="$(worktrees_folder)"
  [ -n "$folder" ] || return 0
  jq -cn --arg folder "$folder" '{permissions: {additionalDirectories: [$folder]}}'
}

# Claude Code's advisor (BOSUN_ADVISOR_MODEL) as launch settings: a model is `advisorModel`, which Claude Code
# takes for the session over your saved /advisor (never `--advisor`, which stops the launch when the model still
# needs your consent; the setting is skipped instead); off is its documented switch,
# CLAUDE_CODE_DISABLE_ADVISOR_TOOL, since an empty advisorModel falls back to Claude Code's default advisor. Empty:
# nothing, so your own choice applies. Subagents inherit it. Its effort cannot be set.
# Checked by require_advisor_model in the launch's own shell: a die here, in the settings' subshell, would not
# stop it.
advisor_settings() {
  case "$BOSUN_ADVISOR_MODEL" in
    "") ;;
    off) echo '{"env":{"CLAUDE_CODE_DISABLE_ADVISOR_TOOL":"1"}}' ;;
    *) jq -cn --arg model "$BOSUN_ADVISOR_MODEL" '{advisorModel: $model}' ;;
  esac
}
require_advisor_model() {
  valid_advisor_model "$BOSUN_ADVISOR_MODEL" ||
    die "BOSUN_ADVISOR_MODEL must be off, a model's alias or a full model name (got '$BOSUN_ADVISOR_MODEL')"
}

# A repo window's permissions (set_window_permissions, lib/common.sh; docs/permissions.md, "Per-window
# permissions"). Its `allow` prefixes as Claude Code's own allow rules, `Bash(<prefix>:*)`, in the launch's
# settings: Claude Code reads a command's parts itself, so `make test && curl ...` is no `make test`. Nothing for
# none.
permission_settings() {
  [ "${permissions_allow:-[]}" != "[]" ] || return 0
  jq -cn --argjson allow "$permissions_allow" '{permissions: {allow: [$allow[] | "Bash(\(.):*)"]}}'
}

# Sets window_flags to BOSUN_CLAUDE_FLAGS, as every repo window gets them; with `permissions: skip`, without
# their --permission-mode and with --dangerously-skip-permissions. Claude Code shows a warning for that flag once
# per machine, whose cursor starts on "No, exit": a skip window does not start until someone accepted it
# (claude_state.py bypass-accepted), since nobody may be at the window to answer it.
# shellcheck disable=SC2154  # set_window_permissions and flags_without (lib/common.sh) set what it reads
set_window_flags() { # <window>
  # shellcheck disable=SC2206  # the flags are words, on purpose
  window_flags=($BOSUN_CLAUDE_FLAGS)
  [ "$permissions_mode" = skip ] || return 0
  python3 "$BOSUN_ROOT/lib/claude_state.py" bypass-accepted </dev/null ||
    launch_refused "$1" "it has permissions: skip, and Claude Code's warning for --dangerously-skip-permissions was never accepted on this Mac: run claude --dangerously-skip-permissions once, choose Yes, then /exit"
  flags_without "$BOSUN_CLAUDE_FLAGS" "--permission-mode" "--dangerously-skip-permissions"
  window_flags=(${kept_flags[@]+"${kept_flags[@]}"} --dangerously-skip-permissions)
}

# The orchestrator has its own flags, settings, plugin and policy, and the hooks of
# orchestrator_extra_settings; a repo session gets the hooks of repo_session_settings (lib/common.sh) and
# its worktrees folder (worktrees_folder_settings). Both are given the conversation's name, which the
# SessionStart hook keeps bosun's record of across /clear (session_hook_settings).
# Both get the connectors their list names (connector_settings), in place of any the settings file names, and
# a `false` for each plugin of mine their plugin list leaves out (plugin_settings); a repo session its
# permissions (permission_settings, set_window_flags).
# shellcheck disable=SC2154  # build_model_effort_args and set_autocompact_flag (lib/common.sh) set their arrays; harness: libexec/bosun-launch's
build_agent_args() { # <window> <session name> <model> <effort>
  # Here, in the launch's own shell: the lookup runs once, and a failure stops the launch. The settings
  # built below must still hold the limits (require_connector_limit, require_plugin_limit).
  set_connector_settings "$1"
  set_plugin_settings "$1"
  set_window_permissions "$1"
  require_advisor_model
  if is_orchestrator "$1"; then
    build_model_effort_args "$3" "$4" "$BOSUN_ORCHESTRATOR_SETTINGS" \
      "$({
        orchestrator_extra_settings "$2"
        advisor_settings
        connector_settings "$1"
        plugin_settings "$1"
      } | merge_settings)"
    require_connector_limit "$1" "$connector_settings_json"
    require_plugin_limit "$1" "$plugin_settings_json"
    # shellcheck disable=SC2206  # the flags are words, on purpose
    agent_args=($BOSUN_ORCHESTRATOR_FLAGS "${model_effort_args[@]}"
      --plugin-dir "$BOSUN_INSTALL/orchestrator/plugin"
      --append-system-prompt "$(orchestrator_policy)")
  else
    build_model_effort_args "$3" "$4" "" "$({
      repo_session_settings "$1" "$2"
      worktrees_folder_settings
      advisor_settings
      connector_settings "$1"
      plugin_settings "$1"
      permission_settings
    } | merge_settings)"
    require_connector_limit "$1" "$connector_settings_json"
    require_plugin_limit "$1" "$plugin_settings_json"
    set_window_flags "$1"
    agent_args=(${window_flags[@]+"${window_flags[@]}"} ${model_effort_args[@]+"${model_effort_args[@]}"})
    # The window's own rules (repo_window_rules), then with BOSUN_KNOWLEDGE_ENABLED=1 the ontology's, after the model
    # and effort (launch_settings reads those back from ps). Their files are launch inputs (launch_texts): an update
    # that changes one restarts the window, which cannot be asked to re-read what its system prompt holds.
    # The effort policy (effort_rules) follows them: Claude's subagents take an effort of their own.
    window_prompt="$(repo_window_rules)"$'\n\n'"$(effort_rules)"
    # shellcheck disable=SC2034  # for the launch record and --fingerprint, in libexec/bosun-launch
    launch_texts=("$BOSUN_INSTALL/orchestrator/repo-window.md" "$(effort_policy_file "$BOSUN_INSTALL")")
    knowledge_prompt="$(window_knowledge_prompt "$harness")"
    if [ -n "$knowledge_prompt" ]; then
      window_prompt+=$'\n\n'"$knowledge_prompt"
      launch_texts+=("$BOSUN_INSTALL/orchestrator/knowledge.md")
    fi
    agent_args+=(--append-system-prompt "$window_prompt")
  fi
  # BOSUN_AUTOCOMPACT_TOKENS: Claude Code compacts the conversation past that size by itself.
  set_autocompact_flag "$1"
  agent_args+=(${autocompact_flag[@]+"${autocompact_flag[@]}"} --name "$2" --remote-control "$1")
}

# What a new session starts with. BOSUN_ORCHESTRATOR_MORNING_CHORES=0: today's conversation starts idle.
first_prompt() { # <window> <prompt given, or empty>
  if [ -z "$2" ] && is_orchestrator "$1" && [ "$BOSUN_ORCHESTRATOR_MORNING_CHORES" = "1" ]; then
    echo "/bosun:chores morning"
  else
    printf '%s' "$2"
  fi
}

# A new conversation starts with an id bosun made (--session-id), on record under the conversation's name
# before Claude starts (claude_state.py remember; design: docs/design/own-conversations.md), so that the window's
# next launch resumes it by bosun's record alone. A record that cannot be written fails the launch. If Claude
# then fails to start, the entry names an id with no transcript, which resolve takes as none: the next launch
# starts a new conversation. A dry run makes the id, which it prints, but writes nothing. Never on a resume.
# Prompts go after `--`, so one that starts with "-" is not read as an option.
# shellcheck disable=SC2154  # name (the window) and session_name: libexec/bosun-launch's
run_new() { # <prompt, or empty>
  local session_id
  session_id="$(python3 "$BOSUN_ROOT/lib/claude_state.py" new-id)" || die "could not make an id for '$session_name'"
  if [ "$BOSUN_LAUNCH_DRY_RUN" != "1" ]; then
    env BOSUN_STATE_DIR="$BOSUN_STATE_DIR" python3 "$BOSUN_ROOT/lib/claude_state.py" \
      remember "$session_name" "$session_id" "$PWD" "$name" ||
      die "could not record '$session_name' as $session_id in $BOSUN_STATE_DIR/claude-sessions.json; not starting it"
  fi
  if [ -n "$1" ]; then
    run_agent "${agent_args[@]}" --session-id "$session_id" -- "$1"
  else
    run_agent "${agent_args[@]}" --session-id "$session_id"
  fi
}

run_resumed() { # <session id> [prompt]
  if [ -n "${2:-}" ]; then
    run_agent "${agent_args[@]}" --resume "$1" -- "$2"
  else
    run_agent "${agent_args[@]}" --resume "$1"
  fi
}
