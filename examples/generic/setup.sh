# shellcheck shell=bash
# Setup steps run by `bosun morning` after the network is up (and by `bosun setup`).
# Available helpers (see lib/setup-helpers.sh):
#   ensure_claude_login               Claude Code is logged in and its login works (one tiny request)
#   ensure_aws_sso <profile>          skip if credentials work, else `aws sso login`
#   run_step "<description>" cmd ...  run any command with the login timeout
#   run_sign_in "<description>" cmd   the same, for a command that may wait for you (a sign-in in the browser)
# A failed step is logged and reported, and the remaining steps still run.
# The morning starts the windows once these are done, or once a sign-in waits for you (ensure_aws_sso's browser
# login, a run_sign_in step); the steps after that one run with the windows up, so put what the windows need
# before they start (an agent's update) above the sign-ins.

setup_steps() {
  ensure_claude_login
  # Install the latest Claude Code before sessions start, so the morning refresh restarts them onto it:
  # run_step "update Claude Code" "$BOSUN_CLAUDE_BIN" update
  ensure_aws_sso my-profile
  # run_sign_in "gcloud auth" gcloud auth login --update-adc
}
