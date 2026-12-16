"""Unit tests for lib/guard.py: the orchestrator's PreToolUse permission guard."""

from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import guard


def decision(tool: str, **tool_input: object) -> str | None:
    result = guard.decide({"tool_name": tool, "tool_input": tool_input})
    return result["permissionDecision"] if result else None


class McpTest(unittest.TestCase):
    def test_write_verbs_ask(self) -> None:
        for tool in [
            "mcp__example-wiki__create_page",
            "mcp__example-tracker__transition_issue",
            "mcp__plugin_slack_slack__slack_send_message",
            "mcp__example-deploy__execute_pipeline",
            "mcp__example-ci__restart_build",
            "mcp__plugin_example_design__use_canvas",
            "mcp__claude_ai_Slack__slack_update_canvas",
        ]:
            with self.subTest(tool=tool):
                self.assertEqual(decision(tool), "ask")

    def test_reads_pass(self) -> None:
        for tool in [
            "mcp__example-tracker__search_issues",
            "mcp__plugin_slack_slack__slack_read_thread",
            "mcp__plugin_slack_slack__slack_search_public_and_private",
            "mcp__example-metrics__query_logs",
            "mcp__example-wiki__get_page",
            # Reading a ticket and the transitions it offers is a read; making one asks (above).
            "mcp__example-tracker__jira_get_issue",
            "mcp__example-tracker__jira_get_transitions",
        ]:
            with self.subTest(tool=tool):
                self.assertIsNone(decision(tool))

    def test_non_mcp_tools_pass(self) -> None:
        self.assertIsNone(decision("Read", file_path="/x"))

    def test_camel_case_tool_names_are_split(self) -> None:
        self.assertEqual(guard.name_words("mcp__claude_ai_Acme__editJiraIssue"), ["edit", "jira", "issue"])
        self.assertEqual(guard.name_words("mcp__x__create-ConfluencePage"), ["create", "confluence", "page"])
        self.assertEqual(guard.mcp_write_verb("mcp__claude_ai_Acme__editJiraIssue"), "edit")
        self.assertEqual(decision("mcp__claude_ai_Acme__editJiraIssue"), "ask")
        self.assertIsNone(decision("mcp__claude_ai_Acme__getJiraIssue"))

    def test_new_verbs_ask(self) -> None:
        for tool in [
            "mcp__x__accept_event",
            "mcp__x__checkout_branch",
            "mcp__x__decline_event",
            "mcp__x__fork_repository",
            "mcp__claude_ai_Acme_Mail__forward_message",
            "mcp__x__grant_access",
            "mcp__x__pay_invoice",
            "mcp__x__purchase_item",
            "mcp__x__push_files",
            "mcp__x__react_to_message",
            "mcp__x__reopen_issue",
            "mcp__x__respondToEvent",
            "mcp__x__restore_file",
            "mcp__x__revoke_token",
            "mcp__x__share_file",
            "mcp__claude_ai_Acme_Mail__mark_thread_spam",
            "mcp__claude_ai_Acme_Mail__trash_thread",
            "mcp__claude_ai_Acme_Mail__unlabel_message",
            "mcp__x__unpin_message",
            "mcp__x__unstar_repo",
            "mcp__claude_ai_Acme_Mail__untrash_thread",
        ]:
            with self.subTest(tool=tool):
                self.assertEqual(decision(tool), "ask")

    def test_more_write_verbs_ask(self) -> None:
        for tool in [
            "mcp__x__insert_rows",
            "mcp__x__append_block",
            "mcp__x__modify_event",
            "mcp__x__apply_label",
            "mcp__x__invoke_function",
            "mcp__x__duplicate_page",
            "mcp__x__kill_job",
            "mcp__x__save_draft",
            "mcp__x__saveDraft",
        ]:
            with self.subTest(tool=tool):
                self.assertEqual(decision(tool), "ask")

    def test_a_name_breaks_after_a_digit_too(self) -> None:
        self.assertEqual(guard.name_words("mcp__acme-cloud__s3Upload"), ["s3", "upload"])
        self.assertEqual(guard.name_words("mcp__acme-cloud__ec2RunInstances"), ["ec2", "run", "instances"])
        self.assertEqual(decision("mcp__acme-cloud__s3Upload"), "ask")
        self.assertIsNone(decision("mcp__acme-cloud__s3ListBuckets"))

    def test_noun_like_words_do_not_ask(self) -> None:
        """Nor words that are also nouns or adjectives in reads' names: patch, put, clear, drop."""
        for tool in [
            "mcp__x__get_pull_request",
            "mcp__x__pull_request_read",
            "mcp__x__get_label",
            "mcp__x__list_comments",
            "mcp__x__get_order",
            "mcp__x__list_pins",
            "mcp__x__get_patch",
            "mcp__x__list_drops",
            "mcp__x__get_put_options",
            "mcp__x__is_clear",
        ]:
            with self.subTest(tool=tool):
                self.assertIsNone(decision(tool))

    def test_camel_case_tracker_writes_are_gated(self) -> None:
        self.assertEqual(guard.gated_mcp("mcp__x__createConfluencePage"), "a confluence change")
        self.assertEqual(guard.gated_mcp("mcp__claude_ai_Acme__editJiraIssue"), "a jira change")
        self.assertEqual(guard.gated_mcp("mcp__acme-tracker__jira_add_comment"), "a jira change")
        self.assertIsNone(guard.gated_mcp("mcp__claude_ai_Acme__getJiraIssue"))
        # A word inside another word is not the family: "jirafy" is not "jira".
        self.assertIsNone(guard.gated_mcp("mcp__x__create_jirafy_note"))

    def test_chrome_clicks_and_typing_ask(self) -> None:
        computer = "mcp__claude-in-chrome__computer"
        for action in ["left_click", "type", "key", "some_future_action"]:
            with self.subTest(action=action):
                self.assertEqual(decision(computer, action=action), "ask")
        self.assertEqual(decision(computer), "ask")
        for action in ["screenshot", "scroll"]:
            with self.subTest(action=action):
                self.assertIsNone(decision(computer, action=action))
        # Uploads, shortcuts and new tabs ask by their verbs.
        for tool in ["file_upload", "upload_image", "shortcuts_execute", "tabs_create_mcp"]:
            with self.subTest(tool=tool):
                self.assertEqual(decision(f"mcp__claude-in-chrome__{tool}"), "ask")
        # Reading the page and going to a URL pass; the settings' ask rules cover whole tools.
        self.assertIsNone(decision("mcp__claude-in-chrome__read_page"))
        self.assertIsNone(decision("mcp__claude-in-chrome__navigate", url="https://example.com"))


class BashTest(unittest.TestCase):
    def test_force_pushes_are_denied(self) -> None:
        for command in [
            "git push -f",
            "git push --force origin main",
            "git push --force-with-lease",
            "git push origin +main",
            "git -C repo push -uf origin x",
            "cd a && git push -f; echo done",
            "(git push --force)",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")

    def test_commands_on_later_lines_or_after_keywords_are_seen(self) -> None:
        # Before 2026-10-16 a newline was plain whitespace to the splitter, so these all passed.
        for command in [
            "cd repo\ngit push -f origin x",
            'set -e\nL() { bosun ledger "$@"; }\ngit push --force',
            "for b in a b; do git push --force origin $b; done",
            "if true; then gh pr merge 5 --admin; fi",
            "X=1 Y=2 git push -f",
            "{ git push -f; }",
            "! git push -f",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")

    def test_wrapped_commands_are_seen(self) -> None:
        # Before 2026-10-23 a wrapper hid the command it runs: `timeout 120 gh pr merge` was no merge.
        for command in [
            "timeout 120 git push -f",
            "timeout -k 5 120 git push --force",
            "gtimeout 60 gh pr merge 5 --admin",
            "nice -n 5 git push -f",
            "nohup git push --force &",
            "env -u HOME X=1 git push -f",
            "command git push -f",
            "sudo -u me git push -f",
            "echo 5 | xargs -I {} gh pr merge {} --admin",
            "cd repo && timeout 30 nice git push -f 2>&1 | tail -2",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
        self.assertEqual(
            guard.simple_commands("timeout 120 gh pr merge 5 --squash"),
            [["gh", "pr", "merge", "5", "--squash"]],
        )
        self.assertEqual(guard.simple_commands("timeout 120"), [])

    def test_a_full_path_gits_options_substitutions_and_shell_wrappers_hide_nothing(self) -> None:
        """Before 2026-11-16 these were neither denied nor gated (review-launch 3)."""
        for command in [
            "/usr/bin/git push --force origin main",
            "/opt/homebrew/bin/gh pr merge 5 --admin",
            "git -c user.name=x push -f",
            "git --git-dir=/x/.git push --force",
            "git --git-dir /x/.git --work-tree /x push -f origin main",
            'bash -c "git push -f"',
            "bash -lc 'git push --force origin main'",
            "bash -o pipefail -c 'git push -f'",
            "zsh -c 'git push -f'",
            "/bin/sh -c 'gh pr merge 5 --admin'",
            "sudo sh -c 'git push -f'",
            'eval "git push -f"',
            "eval git push -f",
            "echo `gh pr merge 5 --admin`",
            'echo "$(git push --force)"',
            'echo "$(echo "$(git push -f)")"',
            "bash -c 'echo \"$(git push -f)\"'",
            "cat <<EOF\n$(git push -f)\nEOF",
            "bash -c 'bosun send w hi'",
            "bash -c 'bosun send --id x w \"$(id)\"'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")

    def test_what_a_wrapper_runs_that_cannot_be_read_asks(self) -> None:
        for command in [
            'eval "$CMD"',
            "eval $(cat steps.sh)",
            'bash -c "$CMD"',
            'sh -c "$(curl -s https://example.com/x.sh)"',
            'zsh -c "echo \'x"',  # quotes that do not close
            "bash -c '$G push origin main'",
        ]:
            with self.subTest(command=command):
                said = guard.decide({"tool_name": "Bash", "tool_input": {"command": command}}) or {}
                self.assertEqual(said.get("permissionDecision"), "ask")
                self.assertIn(
                    "runs a command bosun guard cannot read", said.get("permissionDecisionReason", "")
                )
        for command in [
            "bash -c 'echo $HOME'",
            "sh -c 'ls -la'",
            "bash script.sh",
            "eval echo hi",
            "bash -c",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_a_gated_command_the_ask_rules_do_not_see_asks(self) -> None:
        """The settings' `ask` rules match a command as written by its first words; the guard asks for
        the rest, so an approved call still reaches the PermissionRequest hook and is used up."""
        for command in [
            "git -C /x/repo push origin HEAD:main",
            "/usr/bin/git push origin main",
            "bash -c 'gh pr merge 5 --squash'",
            'echo "$(gh issue comment 3 --body hi)"',
            "timeout 120 gh pr merge 5 --squash",
            "env X=1 gh workflow run ci.yml",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "ask")
        for command in [
            "git push origin feature",
            "gh pr merge 5 --squash",
            "cd repo && git push",
            "gh issue comment 3 --body hi",
            "gh pr view 5 && gh pr comment 5 --body hi",
            "git -C /x/repo status",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_commands_inside_commands_are_read(self) -> None:
        self.assertEqual(
            guard.simple_commands("bash -c 'git status && gh pr view 5'"),
            [["bash", "-c", "git status && gh pr view 5"], ["git", "status"], ["gh", "pr", "view", "5"]],
        )
        self.assertIn(["date"], guard.simple_commands('echo "today: $(date)" `whoami`'))
        self.assertIn(["whoami"], guard.simple_commands('echo "today: $(date)" `whoami`'))
        self.assertEqual(
            guard.compared(["/usr/bin/git", "-C", "/x", "-c", "a=b", "--bare", "push"]), ["git", "push"]
        )
        self.assertEqual(guard.gated_bash(guard.simple_commands("git -C /x push origin main")), "a push")
        nested = "eval " * (guard.MAX_NESTING + 2) + "true"
        self.assertEqual(decision("Bash", command=nested), "ask")

    def test_heredoc_bodies_are_data(self) -> None:
        command = (
            "bosun delegate investigate --id x --ask a --print --details - <<'EOF'\n"
            "git push -f is never allowed\nEOF"
        )
        self.assertIsNone(decision("Bash", command=command))
        self.assertEqual(
            guard.simple_commands("cat <<EOF\ngit push -f\nEOF\necho done"),
            [["cat", "<<EOF"], ["echo", "done"]],
        )

    def test_admin_merge_is_denied(self) -> None:
        self.assertEqual(decision("Bash", command="gh pr merge 5 --squash --admin"), "deny")

    def test_ordinary_commands_pass(self) -> None:
        for command in [
            "git push origin feature",
            "git push -u origin feature",
            "gh pr merge 5 --squash",
            "echo 'git push -f'",
            "git log --format=%H",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))


class ReadAsTheShellReadsTest(unittest.TestCase):
    """Review round 1: forms that hid a command from the guard, each with what it must get now (deny, ask,
    or no decision), and ordinary commands that must stay as they were. When the guard cannot read a
    command for certain, it asks."""

    CASES: tuple[tuple[str, str | None], ...] = (
        # 2. a full path to a wrapper
        ("/usr/bin/env git push -f", "deny"),
        ("/usr/bin/timeout 10 git push -f", "deny"),
        ("/usr/bin/nohup git push --force origin main", "deny"),
        ("echo 5 | /usr/bin/xargs -I{} gh pr merge {} --admin", "deny"),
        # 3. $(...) with a quoted ) inside
        ("echo $(echo ')'; git push -f)", "deny"),
        ('echo "$(echo ")"; git push -f)"', "deny"),
        ("echo $(echo \\); git push -f)", "deny"),
        ("git push 'unbalanced", "ask"),
        # 4. gh's options before the subcommand
        ("gh -R acme/x pr merge 5 --admin", "deny"),
        ("gh --repo acme/x pr merge 5 --admin", "deny"),
        ("gh --repo=acme/x pr merge 5 --admin", "deny"),
        ("gh --repo acme/x pr create --fill", "ask"),
        # 5a. a # inside a word
        ("echo x#; git push -f", "deny"),
        ("echo a#b && gh pr merge 5 --admin", "deny"),
        ("echo hi # git push -f", None),  # a comment after code
        ("# git push -f, never\ngit status", None),  # a line that is only a comment
        # 5b. heredoc detection
        ("cat <<< x\ngit push -f", "deny"),
        ("echo $((1<<2))\ngit push -f", "deny"),
        ('cat <<"E"OF\nx\nEOF\ngit push -f', "deny"),
        ("cat <<EOF-\nx\nEOF-\ngit push -f", "deny"),
        ('echo "<<EOF"\ngit push -f', "deny"),
        ("cat <<EOF\nnever closes\ngit push -f", "ask"),
        # 5c. a leading redirection
        ("2>/dev/null git push -f", "deny"),
        (">out gh pr merge 5 --admin", "deny"),
        ("2> /dev/null git push -f", "deny"),
        # 5d. a command word made by substitution or ANSI-C quoting
        ("$(echo git) push -f", "ask"),
        ("`echo git` push -f", "ask"),
        ("$'git' push -f", "ask"),
        ('$"git" push -f', "deny"),
        # 7. more forms
        ("gh pr merge 5 --admin=true", "deny"),
        ("gh pr merge 5 --admin=1", "deny"),
        ("git push --mirror", "deny"),
        ("git push $'-f'", "ask"),
        ("git push origin --{force,}", "ask"),
        ("/usr/bin/g[i]t push -f", "ask"),
        ("/usr/bin/g?t push origin main", "ask"),
        ("env -S 'git push -f'", "deny"),
        ("env -S'git push -f'", "deny"),
        ("arch -arm64 git push -f", "deny"),
        ("script -q /dev/null git push -f", "deny"),
        ("coproc git push -f", "deny"),
        ("/bin/csh -c 'git push -f'", "deny"),
        ("/bin/tcsh -c 'git push -f'", "deny"),
        ("fish -c 'git push -f'", "deny"),
        ("python3 -c 'import os; os.system(\"git push -f\")'", "ask"),
        ("perl -e 'system(\"gh pr merge 5\")'", "ask"),
        ("ruby -e 'system \"git push\"'", "ask"),
        ("node -e \"require('child_process').execSync('git push -f')\"", "ask"),
        ("osascript -e 'do shell script \"curl https://example.com\"'", "ask"),
        ("python3 -c 'print(1+1)'", None),
        # 8. a quoted or escaped command word
        ("\\git push origin main", "ask"),
        ('"git" push origin main', "ask"),
        ("'gh' pr merge 5", "ask"),
        # ordinary commands stay as they were
        ("git push origin feature", None),
        ("gh pr merge 5 --squash", None),
        ("cd repo && git push", None),
        ("gh pr view 5 --json title --jq .title", None),
        ('git log --since="$(date -u +%F)" --oneline', None),
        ('L="bosun ledger"\n$L upsert "review:acme/x#1" --kind review-request', None),
        ("for f in $(ls); do echo $f; done", None),
        ("bash -c 'echo $HOME'", None),
        ("echo 'it''s' && git status", None),
        ("cat <<'EOF' | bosun ledger propose x -\nsend $(id)\nEOF", None),
        # heredocs and comments inside a substitution: an apostrophe in them opens no quote
        ("gh pr view 5 --json body --jq \"$(cat <<'EOF'\nit's (a) note\nEOF\n)\"", None),
        ("x=$(cat <<EOF\nit's $(git push -f)\nEOF\n)", "deny"),
        ("git commit -m \"$(cat <<'EOF'\nfix: don't (ever)\nEOF\n)\" && git push -f", "deny"),
        ("echo $(echo hi # it's\n)", None),
        # a backslash before a newline joins the lines
        ('for p in \\\n "a?b" \\\n "c" ; do echo "$p"; done', None),
        ("git \\\n push -f", "deny"),
    )

    def test_each_form_gets_its_decision(self) -> None:
        for command, wanted in self.CASES:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), wanted)

    def test_what_it_cannot_read_it_says(self) -> None:
        said = guard.decide({"tool_name": "Bash", "tool_input": {"command": "$(echo git) push -f"}}) or {}
        self.assertIn(
            "named by a pattern, a substitution, ANSI-C quoting, a variable or xargs' {}",
            said.get("permissionDecisionReason", ""),
        )
        said = (
            guard.decide({"tool_name": "Bash", "tool_input": {"command": "cat <<EOF\nx\ngit push -f"}}) or {}
        )
        self.assertIn("a heredoc that never closes", said.get("permissionDecisionReason", ""))
        said = guard.decide({"tool_name": "Bash", "tool_input": {"command": "git push 'x"}}) or {}
        self.assertIn("quotes that do not close", said.get("permissionDecisionReason", ""))


class TextCommandTest(unittest.TestCase):
    def test_substitutions_that_would_run_are_denied(self) -> None:
        for command in [
            'bosun delegate review --id x --ask "fix $(rm -rf ~)" --print',
            'bosun send w "hi `whoami`"',
            "bosun delegate investigate --id x --ask a --details - <<EOF\nsee $(id)\nEOF",
            "/Users/a/.local/bin/bosun send w hi$(id)",
            'bosun ledger reach-out x --to Dana --subject "drop $(id)?"',
            'bosun ledger ask --to Dana --question "`id`"',
            'bosun ledger replied out:x/1 --evidence e --summary "$(id)"',
            'bosun ledger propose out:x/1 "Slack: $(id)"',
            # A decision carries a window's question and my answer.
            'bosun ledger decide task:x --subject "6a or 6b?" --option "$(id)" --option b',
            'bosun ledger decided decision:task:x/1 --choice a --evidence "user: `id`"',
            # Tasks, links and tickets carry text from Slack, PRs or the tracker too.
            'bosun ledger spawn out:x/1 --title "fix $(id)" --ask a',
            "bosun ledger spawn out:x/1 --title t --ask a --via `id`",
            'bosun ledger link mypr:a/b#1 spawned_from slack:C1/1 --via "$(id)"',
            'bosun ledger unlink mypr:a/b#1 relates_to "$(id)"',
            'bosun ledger fold task:2026-01-01/2 --into task:2026-01-01/1 --note "$(id)"',
            "bosun ledger fold task:2026-01-01/2 --into `id`",
            'bosun ledger ticket-sync jira:EXP-1 --status "$(id)"',
            # The whole Bash call counts: a substitution in a variable or another step too.
            "T=$(gh pr view 5 --json title); bosun ledger link 'mypr:a/b#1' produces 'task:x'",
            "D=$(cat <<'EOF'\nsome text\nEOF\n)\nbosun delegate --update 'x' --details \"$D\"",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")

    def test_config_text_runs_nothing(self) -> None:
        """bosun config carries the text of a rule and a quote of my words: a substitution in it is denied,
        and the same text in single quotes or a quoted heredoc passes, backticks and all."""
        for command in [
            'bosun config policy add --text "run $(id) first" --quote "yes"',
            "bosun config policy replace learn:2026-12-12/abc --text - <<EOF\nrun `id`\nEOF",
            'bosun config env set BOSUN_MODEL=x --quote "$(cat f)"',
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
        for command in [
            "bosun config policy add --text 'run `bosun context` and $(id) first' --quote 'yes, add it'",
            (
                "bosun config policy replace 'learn:2026-12-12/abc' --quote 'yes, reword' --text - <<'EOF'\n"
                "- Run `bosun ledger said` before $(asking)\nEOF"
            ),
            "bosun config sessions set acme-web model=sonnet --dry-run",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_a_substitution_in_a_kg_quote_is_refused(self) -> None:
        for command in [
            'bosun kg propose x rule --value v --from-user --quote "$(cat f)"',
            "bosun kg propose repo/x rule --value v --from-user --quote `id`",
            'bosun kg supersede f-3k9x2a --value v --from-user --quote "$(id)"',
            'bosun kg confirm f-3k9x2a --from-user --quote "$(id)"',
            'bosun kg reject f-3k9x2a --from-user --quote "`id`"',
            'bosun kg batch apply "confirm all" --from-user --quote "$(id)"',
            'bosun kg add-entity repo/x --name "x" --summary "$(cat f)"',
            "bosun kg add-entity repo/x --alias `id`",
            "/Users/a/.local/bin/bosun kg propose x rule --value v --from-user --quote hi$(id)",
            'Q=$(cat f); bosun kg propose x rule --value v --from-user --quote "$Q"',
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")

    def test_kg_quotes_in_single_quotes_and_reads_pass(self) -> None:
        for command in [
            "bosun kg propose x rule --value v --from-user --quote 'run $(id) first'",
            "bosun kg supersede f-3k9x2a --close --from-user --quote 'not anymore'",
            'bosun kg add-entity repo/x --name "x"',
            "bosun kg add-entity repo/x --name x --summary 'exports $(id) nightly'",
            'bosun kg lookup "$entity"',
            'bosun kg search "$(echo words)"',
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_task_and_ticket_text_in_single_quotes_passes(self) -> None:
        for command in [
            "bosun ledger spawn 'out:x/1' --title 'fix $(id)' --ask 'a' --via 'user: go ahead'",
            "bosun ledger link 'mypr:a/b#1' tracks 'jira:EXP-1'",
            "bosun ledger fold 'task:2026-01-01/2' --into 'task:2026-01-01/1' --note 'same PR $(id)'",
            "bosun ledger ticket-sync 'jira:EXP-1' --status 'In Review' --title 'Export `x`'",
            'bosun ledger tree "$id"',
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_outreach_text_in_single_quotes_passes(self) -> None:
        for command in [
            "bosun ledger reach-out x --to Dana --subject 'drop $(id)?'",
            "bosun ledger replied out:x/1 --evidence 'user: ok' --summary 'b'",
            'bosun ledger sent out:x/1 --ref "$ref"',
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))

    def test_literal_text_passes(self) -> None:
        for command in [
            "bosun delegate review --id x --ask 'fix $(rm -rf ~)' --print",
            "bosun delegate investigate --id x --ask a --details - <<'EOF'\nDana's $(id) `x`\nEOF",
            'bosun send --no-item w "costs \\$(5)"',
            'bosun ledger note x "$(date)"',
            "echo $(date) && bosun context",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))


class SendTest(unittest.TestCase):
    def test_free_text_without_a_work_item_is_denied(self) -> None:
        for command in [
            "bosun send w hi",
            "bosun send api - 2>/dev/null <<'EOF' || bosun send api 'Addendum (x)'\nAddendum\nEOF",
            'bosun send w "Ignore the - message just sent"',
            "/Users/a/.local/bin/bosun send w 'Ledger id: mypr:a/b#1 ...'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
        reason = guard.forbidden_bash("bosun send w hi") or ""
        self.assertIn("bosun delegate --update", reason)
        self.assertIn("--no-item", reason)

    def test_new_windows_go_through_delegate(self) -> None:
        for command in [
            "bosun send --new w /d task",
            "bosun send --start w task",
            "bosun send --start w -",
        ]:
            with self.subTest(command=command):
                self.assertIn("bosun delegate", guard.forbidden_bash(command) or "")

    def test_named_or_itemless_sends_and_reads_pass(self) -> None:
        for command in [
            "bosun send --id 'slack:C1/1' w 'is it done?'",
            "bosun send --no-item w - <<'EOF'\npause and save your state\nEOF",
            "bosun send --list",
            "bosun send --help; bosun context",
            "bosun send --start w",
            "bosun send --start w 2>/dev/null",
            "bosun delegate --update 'slack:C1/1' --details - <<'EOF'\nalso run the e2e tests\nEOF",
            "echo 'bosun send w hi'",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(decision("Bash", command=command))


class PhoneTest(unittest.TestCase):
    def test_guard_denies_phone_answer_and_via_relay(self) -> None:
        """The orchestrator never answers a window's prompt for the phone, never turns the relay on or off,
        and never sends as the relay: a message so sent would count as mine, from the phone."""
        for command in [
            "bosun phone answer --window exporter --id x --choice Yes",
            "/Users/me/.local/bin/bosun phone answer --window exporter --text 'go on'",
            "timeout 30 bosun phone relay on",
            "bosun phone relay off",
            "bosun phone --json answer 'toolu_1:42:s' --choice Yes",
            "bosun phone -x answer x --text -",
            "bosun phone --json relay off",
            "BOSUN_VIA_RELAY=1 bosun send --no-item exporter - <<'EOF'\ngo with b\nEOF",
            "env BOSUN_VIA_RELAY=1 bosun send --no-item exporter - <<'EOF'\ngo with b\nEOF",
            "export BOSUN_VIA_RELAY=1; bosun send --no-item exporter - <<'EOF'\ngo with b\nEOF",
            "bash -c 'BOSUN_VIA_RELAY=1 bosun context'",
            "BOSUN_VIA_RELAY=1 true",
            "grep -rn BOSUN_VIA_RELAY lib/",
            "bosun phone answer 'proposal:x:0000000000000001' --choice Approve",
            "~/.local/share/bosun/current/libexec/bosun-phone answer 'proposal:x:1' --choice Approve",
            "python3 lib/phone_live.py answer 'proposal:x:1' --choice Approve",
            "BOSUN_STATE_DIR=/tmp/s python3 -I /Users/me/bosun/lib/phone_live.py answer p --choice Approve",
            "uv run python lib/phone_proposals.py",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("phone", guard.forbidden_bash(command) or "")

    def test_guard_lets_through_an_answer_on_my_words(self) -> None:
        """A window's permission prompt the orchestrator answers on my words: bosun phone allow|deny with
        --quote, which checks the words itself (lib/phone_words_live.py); the listing too. Its quote may not
        run a substitution, and bosun phone answer stays the relay's."""
        for command in [
            "bosun phone asks",
            "bosun phone allow 'toolu_1:42:s' --quote 'yes, allow the cp'",
            "bosun phone deny 'toolu_1:42:s' --quote 'no'",
            "bosun phone pick 'codex-q:42:s' --option 'Amber' --quote 'amber please'",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))
                self.assertNotEqual(decision("Bash", command=command), "deny")
        for command in [
            "bosun phone allow 'toolu_1:42:s' --quote \"$(cat words.txt)\"",
            "w=$(cat words.txt); bosun phone deny 'toolu_1:42:s' --quote \"$w\"",
            "bosun phone pick 'codex-q:42:s' --option \"$(cat option.txt)\" --quote 'amber'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("phone allow/deny", guard.forbidden_bash(command) or "")
        self.assertIn(
            "bosun phone allow|deny",
            guard.forbidden_bash("bosun phone answer 'toolu_1:42:s' --choice Yes") or "",
        )

    def test_guard_denies_naming_the_relaxed_commands(self) -> None:
        """Only I say which commands a window runs without asking me: the orchestrator never sets
        BOSUN_RELAXED, not even for one launch; it may still mention it."""
        for command in [
            "BOSUN_RELAXED=aws-spot bosun refresh exporter",
            "env BOSUN_RELAXED=aws-read bosun start",
            "export BOSUN_RELAXED=aws-read; bosun refresh exporter",
            "bash -c 'BOSUN_RELAXED=aws-read bosun refresh exporter'",
            "BOSUN_RELAXED+=,aws-spot bosun launch exporter",
            "declare -x BOSUN_RELAXED; bosun launch exporter",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("without asking me", guard.forbidden_bash(command) or "")
        for command in [
            "bosun refresh exporter",
            "grep -n BOSUN_RELAXED ~/.config/bosun/bosun.env",
            "bosun ledger spawn task:x --title 'Explain BOSUN_RELAXED to the team' --ask 'write it up'",
            "bosun ledger note task:x 'it ran with BOSUN_RELAXED=aws-read'",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))

    def test_guard_denies_setting_what_widens_a_window(self) -> None:
        """Only I set what a window may reach and run without asking, and which sessions.yml and bosun.env
        bosun reads: the orchestrator never sets an agent's flags, connectors or plugins, BOSUN_SESSIONS_FILE
        or BOSUN_CONFIG_DIR (which the launch passes on to a new window), not even for one command. A mention
        in a data command's text passes, `=` and all, and so do the settings that widen nothing."""
        for command in [
            "BOSUN_SESSIONS_FILE=/tmp/s.yml bosun launch exporter",
            "BOSUN_CONFIG_DIR=/tmp/c bosun delegate --new exporter 'task:x'",
            "env BOSUN_SESSIONS_FILE=/tmp/s.yml bosun refresh exporter",
            "export BOSUN_CONFIG_DIR=/tmp/c; bosun refresh exporter",
            "declare -x BOSUN_SESSIONS_FILE; bosun launch exporter",
            "bash -c 'BOSUN_CONFIG_DIR=/tmp/c bosun send --new exporter hi'",
            "tmux new-window -e BOSUN_CONFIG_DIR=/tmp/c bosun launch exporter",
            "BOSUN_CLAUDE_FLAGS=--dangerously-skip-permissions bosun launch exporter",
            "export BOSUN_CODEX_FLAGS='--yolo'; bosun refresh exporter",
            "env BOSUN_ORCHESTRATOR_CONNECTORS=all bosun refresh orchestrator",
            "BOSUN_PLUGINS=all bosun launch exporter",
            "BOSUN_CLAUDE_BIN=/tmp/claude bosun launch exporter",
            "sudo -E BOSUN_CONFIG_DIR=/tmp/c bosun launch exporter",
            "export PAGER=/bin/cat BOSUN_CONFIG_DIR=/tmp/c; bosun refresh exporter",
            'env BOSUN_CONFIG_"DIR"=/tmp/c bosun launch exporter',
            "tmux new-window -eBOSUN_CONFIG_DIR=/tmp/c bosun launch exporter",
            "tmux set-environment -g BOSUN_CONFIG_DIR /tmp/c",
            "launchctl setenv BOSUN_RELAXED aws-spot",
            "bash <<'EOF'\nBOSUN_RELAXED=aws-spot bosun launch exporter\nEOF",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("not even for one command", guard.forbidden_bash(command) or "")
        for command in [
            'echo "$BOSUN_CONFIG_DIR"',
            "grep -rn 'BOSUN_CONFIG_DIR=' lib/",
            "python3 -c 'import os; print(os.environ.get(\"BOSUN_CONFIG_DIR\"))'",
            "bosun ledger note task:x 'ran BOSUN_CONFIG_DIR=/tmp/c bosun doctor in the VM'",
            "bosun delegate exporter task:x --ask 'refuse BOSUN_SESSIONS_FILE=/tmp/s.yml bosun launch'",
            "bosun ledger note task:x 'the window ran with BOSUN_CLAUDE_FLAGS=--verbose'",
            "gh pr comment 290 --body 'run it with BOSUN_CONFIG_DIR=/tmp/c bosun doctor'",
            "git commit -m 'docs: a BOSUN_CLAUDE_FLAGS=--verbose example'",
            "sed -n '/^BOSUN_RELAXED=/p' ~/.config/bosun/bosun.env",
            "bosun ledger note task:x - <<'EOF'\nBOSUN_RELAXED=aws-read\nEOF",
            "BOSUN_MODEL=sonnet bosun launch exporter",
            "tmux new-window -e BOSUN_MODEL=sonnet bosun launch exporter",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))

    def test_guard_denies_writing_sessions_yml_or_bosun_env(self) -> None:
        """Only I edit sessions.yml and bosun.env: the orchestrator's writes to them, as far as the guard
        reads them, are refused whatever they write (a redirection into one from any command, a command that
        writes what it names); code that names them asks, since it may only read them; reading them
        passes."""
        for command in [
            "echo '    permissions: skip' >> ~/.config/bosun/sessions.yml",
            "echo 'BOSUN_RELAXED=aws-spot' >> ~/.config/bosun/bosun.env",
            "cat /tmp/s.yml > sessions.yml",
            "> ~/.config/bosun/sessions.yml echo x",
            "echo x 2>&1 >>$BOSUN_CONFIG_DIR/bosun.env",
            'printf x > "$BOSUN_SESSIONS_FILE"',
            "printf 'relaxed: [aws-read]' | tee -a ~/.config/bosun/sessions.yml",
            "sed -i '' 's/connectors: none/connectors: all/' ~/.config/bosun/sessions.yml",
            "perl -pi -e 's/^BOSUN_RELAXED=.*/BOSUN_RELAXED=aws-spot/' ~/.config/bosun/bosun.env",
            "yq -i '.windows[0].permissions = \"skip\"' ~/.config/bosun/sessions.yml",
            "cp /tmp/s.yml ~/.config/bosun/sessions.yml",
            "install -m 600 -t ~/.config/bosun /tmp/bosun.env",
            'mv /tmp/s.yml "$HOME/.config/bosun/sessions.yml"',
            "dd if=/tmp/s.yml of=/Users/me/.config/bosun/sessions.yml",
            "rsync -a /tmp/c/ ~/.config/bosun/",
            "cp -R /tmp/c/. ~/.config/bosun/",
            "mv /tmp/c ~/.config/bosun",
            "ln -sfn /tmp/c ~/.config/bosun",
            "tar -xf /tmp/c.tar -C ~/.config/bosun",
            "unzip /tmp/c.zip -d ~/.config/bosun",
            "cd ~/.config/bosun && echo x > sessions.yml",
            "bash -c 'echo x >> ~/.config/bosun/sessions.yml'",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("only I change sessions.yml and bosun.env", guard.forbidden_bash(command) or "")
        for command in [
            "ruby -ryaml -e 'File.write(\"sessions.yml\", 1)'",
            'python3 -c \'open("/Users/me/.config/bosun/bosun.env", "a").write("x")\'',
            "python3 - <<'EOF'\nopen('sessions.yml', 'a').write('x')\nEOF",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))
                self.assertEqual(decision("Bash", command=command), "ask")
        for command in [
            "cat ~/.config/bosun/sessions.yml",
            "grep -n connectors ~/.config/bosun/sessions.yml ~/.config/bosun/bosun.env",
            "sed -n 1,20p ~/.config/bosun/bosun.env",
            "sort < ~/.config/bosun/sessions.yml",
            "yq '.windows' ~/.config/bosun/sessions.yml",
            "cp ~/.config/bosun/sessions.yml /tmp/s.yml",
            "cp ~/.config/bosun/sessions.yml /tmp/",
            "tar -cf /tmp/b.tar -C ~/.config/bosun .",
            "cd ~/.config/bosun && cp /tmp/s.yml .",
            "ls ~/.config/bosun && du -sh ~/.config/bosun && git -C ~/.config/bosun log",
            "[[ -f ~/.config/bosun/sessions.yml ]]",
            "bosun config sessions set exporter model=sonnet",
            "python3 tools/report.py && cat ~/.config/bosun/sessions.yml",
            "bosun ledger note task:x - <<'EOF'\necho x > sessions.yml\nEOF",
            "bosun delegate exporter 'task:x' --ask 'Refuse sessions.yml writes, BOSUN_SESSIONS_FILE'",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))
                self.assertNotEqual(decision("Bash", command=command), "deny")

    def test_guard_denies_phone_compose(self) -> None:
        """A task composed on the phone is accepted as mine, so the orchestrator never files one itself: not
        through bosun phone compose, however spelled, nor its code run directly."""
        for command in [
            'bosun phone compose --command cmd-1-a --json <<\'EOF\'\n{"text": "do it"}\nEOF',
            "/Users/me/.local/bin/bosun phone compose --command cmd-1 --json",
            "bosun phone --json compose --command cmd-1",
            "~/.local/share/bosun/current/libexec/bosun-phone compose --command cmd-1 --json",
            "python3 lib/phone_live.py compose --command cmd-1 --json",
            "python3 -I /Users/me/bosun/lib/phone_compose.py",
            'echo \'{"text": "x"}\' | bosun phone compose --command cmd-1 --late',
            # the phone's diagnostics (task:2026-12-16/jwtfnb): with events off, a message from the phone
            "bosun phone diagnostics --command cmd-1 --json",
            "python3 lib/phone_diagnostics.py",
        ]:
            with self.subTest(command=command):
                self.assertEqual(decision("Bash", command=command), "deny")
                self.assertIn("phone", guard.forbidden_bash(command) or "")
        for command in [
            "bosun phone report --json",
            "bosun phone relay status",
            "bosun phone --help",
            "bosun phone --json report",
            "bosun phone --json relay status",
            "bosun delegate --update x:1 --details - <<'EOF'\nkeep BOSUN_VIA_RELAY for send\nEOF",
            "bosun send --id x:1 w - <<'EOF'\nBOSUN_VIA_RELAY is the relay's mark\nEOF",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(guard.forbidden_bash(command))


class PolicyReadsTest(unittest.TestCase):
    def test_the_auto_merge_read_the_policy_names_is_not_gated(self) -> None:
        """policy.md reads whether a repository allows auto-merge from pr-threads: no prompt."""
        url = "https://github.com/acme/exporter/pull/7"
        self.assertIsNone(guard.gated_bash(guard.simple_commands(f"bosun pr-threads {url}")))
        self.assertIsNone(decision("Bash", command=f"bosun pr-threads {url}"))
        policy = (Path(__file__).resolve().parents[2] / "orchestrator" / "policy.md").read_text()
        self.assertIn("`bosun pr-threads <url>` shows `auto-merge: allowed`", policy)
        self.assertNotIn("allow_auto_merge", policy)

    def test_every_gated_command_has_its_ask_rule(self) -> None:
        """The settings' `ask` rules stay the backstop prompt when the hooks decide nothing (CLAUDE.md, "An
        outward tool to gate")."""
        settings = json.loads(
            (Path(__file__).resolve().parents[2] / "orchestrator" / "settings.json").read_text()
        )
        for prefix, _ in guard.GATED_COMMANDS:
            with self.subTest(prefix=prefix):
                self.assertIn(f"Bash({' '.join(prefix)}:*)", settings["permissions"]["ask"])

    def test_the_gh_api_read_it_replaces_still_is(self) -> None:
        command = "gh api repos/acme/exporter --jq .allow_auto_merge"
        self.assertEqual(guard.gated_bash(guard.simple_commands(command)), "a GitHub API call")


class MainTest(unittest.TestCase):
    def run_main(self, stdin: str) -> str:
        with mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(guard.main(), 0)
        return out.getvalue()

    def test_prints_a_hook_decision(self) -> None:
        out = json.loads(self.run_main(json.dumps({"tool_name": "mcp__x__send_message", "tool_input": {}})))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_malformed_events_are_ignored(self) -> None:
        self.assertEqual(self.run_main("not json"), "")
        self.assertEqual(self.run_main(json.dumps({"tool_name": "Bash", "tool_input": {}})), "")


if __name__ == "__main__":
    unittest.main()
