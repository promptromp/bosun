"""lib/config_change.py: what each `bosun config` change makes of a config file's text, and what it
refuses."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import config_change
import learn
import sessions_file
import settings
import window_checkout
from config_change import ConfigRefused


RULE = "learn:2026-12-12/25q7wt"
OTHER = "learn:2026-12-13/aaaaaa"
POLICY = (
    "# My policy\n\nAlways say which PR.\n\n"
    f"<!-- {RULE} (bosun learn) -->\n- Old wording of the rule.\n\n"
    f"<!-- {OTHER} (bosun learn) -->\n- Another rule.\n"
)
KNOWN = settings.defaults(settings.EXAMPLE.read_text())
SETTINGS_KEYS = sorted(settings.BY_KEY)


class PolicyTest(unittest.TestCase):
    def test_a_learn_rule_is_reworded_under_its_marker_and_nothing_else_changes(self) -> None:
        edit = config_change.policy_replace("policy.md", POLICY, "- New wording.\n- On two lines.", RULE)
        self.assertEqual(
            edit.after,
            POLICY.replace("- Old wording of the rule.\n", "- New wording.\n- On two lines.\n"),
        )
        self.assertIn("-- Old wording of the rule.\n+- New wording.", config_change.diff(edit))

    def test_the_last_rule_and_a_rule_removed_with_its_marker(self) -> None:
        edit = config_change.policy_replace("policy.md", POLICY, "- Changed.", OTHER)
        self.assertTrue(edit.after.endswith(f"<!-- {OTHER} (bosun learn) -->\n- Changed.\n"))
        removed = config_change.policy_remove("policy.md", POLICY, RULE)
        self.assertEqual(
            removed.after,
            f"# My policy\n\nAlways say which PR.\n\n<!-- {OTHER} (bosun learn) -->\n- Another rule.\n",
        )

    def test_text_found_exactly_once_or_refused(self) -> None:
        edit = config_change.policy_replace(
            "policy.md", POLICY, "Always name the PR.", old="Always say which PR."
        )
        self.assertIn("Always name the PR.\n", edit.after)
        self.assertNotIn(
            "- Another rule.", config_change.policy_remove("policy.md", POLICY, old="- Another rule.\n").after
        )
        for old, count in (("- ", 4), ("not there", 0)):
            with self.subTest(old=old), self.assertRaisesRegex(ConfigRefused, f"{count} times"):
                config_change.policy_replace("policy.md", POLICY, "x", old=old)

    def test_the_rules_learning_appends_round_trip_and_my_text_after_one_stays(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = learn.Config(state_dir=root / "state", log_dir=root / "logs", config_dir=root)
            policy = root / "policy.md"
            policy.write_text("# Mine\n")
            learn.append_rule(config, RULE, policy, "- First rule,\n  on two lines.")
            learn.append_rule(config, OTHER, policy, "- Second rule.")
            text = policy.read_text() + "\nA paragraph of mine, after the rules.\n"
        replaced = config_change.policy_replace("policy.md", text, "- Reworded.", OTHER).after
        self.assertEqual(replaced, text.replace("- Second rule.", "- Reworded."))
        removed = config_change.policy_remove("policy.md", text, OTHER).after
        self.assertEqual(removed, text.replace(f"\n<!-- {OTHER} (bosun learn) -->\n- Second rule.\n", ""))
        self.assertIn("A paragraph of mine, after the rules.", removed)
        first = config_change.policy_replace("policy.md", text, "- Once.", RULE).after
        self.assertEqual(first, text.replace("- First rule,\n  on two lines.", "- Once."))
        with self.assertRaisesRegex(ConfigRefused, "one paragraph"):
            config_change.policy_replace("policy.md", text, "- One.\n\n- Two.", RULE)

    def test_refusals(self) -> None:
        with self.assertRaisesRegex(ConfigRefused, "no rule under the marker"):
            config_change.policy_replace("policy.md", POLICY, "x", "learn:2026-01-01/zzzzzz")
        with self.assertRaisesRegex(ConfigRefused, "--text needs"):
            config_change.policy_replace("policy.md", POLICY, "  ", RULE)
        for name in ("setup.sh", "../bosun.env", "tasks/../setup.sh", "knowledge/x.md", "/etc/passwd"):
            with self.subTest(name=name), self.assertRaisesRegex(ConfigRefused, "--file takes"):
                config_change.rule_file(name)
        self.assertEqual(config_change.rule_file("tasks/_common.md"), "tasks/_common.md")

    def test_a_rule_added_at_the_end(self) -> None:
        self.assertEqual(config_change.policy_add("policy.md", "# P\n", "- New.").after, "# P\n\n- New.\n")
        self.assertEqual(config_change.policy_add("policy.md", "", "- New.\n").after, "- New.\n")


class EnvTest(unittest.TestCase):
    def test_a_known_key_is_set_every_other_line_kept_and_the_value_only_read(self) -> None:
        text = '# mine\nBOSUN_CHECKIN_MINUTES="30"\n# the end\n'
        edit = config_change.env_set(text, {"BOSUN_CHECKIN_MINUTES": "45"}, KNOWN, SETTINGS_KEYS, True)
        self.assertEqual(edit.after, '# mine\nBOSUN_CHECKIN_MINUTES="45"\n# the end\n')
        added = config_change.env_set(
            text, {"BOSUN_MODEL": "sonnet $(touch x) `id`"}, KNOWN, SETTINGS_KEYS, True
        )
        self.assertIn('BOSUN_MODEL="sonnet \\$(touch x) \\`id\\`"', added.after)
        self.assertIn("# Added by `bosun config`", added.after)

    def test_the_diff_shows_no_other_setting_and_no_secret(self) -> None:
        text = 'BOSUN_MODEL="opus"\nBOSUN_CHECKIN_MINUTES="30"\nBOSUN_EFFORT="high"\nACME_TOKEN="s3cr3t"\n'
        edit = config_change.env_set(text, {"BOSUN_CHECKIN_MINUTES": "45"}, KNOWN, SETTINGS_KEYS, True)
        shown = config_change.diff(edit)
        self.assertIn('-BOSUN_CHECKIN_MINUTES="30"\n+BOSUN_CHECKIN_MINUTES="45"', shown)
        for hidden in ("opus", "BOSUN_EFFORT", "s3cr3t"):
            self.assertNotIn(hidden, shown)
        policy = "Hook: https://hooks.example.com/services/T000/B000/xyz\n\n- Rule.\n"
        shown = config_change.diff(config_change.policy_add("policy.md", policy, "- New."))
        self.assertNotIn("hooks.example.com", shown)

    def test_refused_keys_and_values(self) -> None:
        for wanted, said in [
            ({"BOSUN_NO_SUCH_THING": "1"}, "not a setting bosun knows"),
            ({"BOSUN_DAYS": "MTWRF"}, "bosun settings set"),
            ({"BOSUN_CHECKIN_MINUTES": "soon"}, "takes a number"),
            ({"BOSUN_ACME_API_KEY": "x"}, "holds a secret"),
            ({"BOSUN_CONSOLE_PERSIST_TOKEN": "1"}, "holds a secret"),
        ]:
            with self.subTest(wanted=wanted), self.assertRaisesRegex(ConfigRefused, said):
                config_change.env_set("", wanted, KNOWN, SETTINGS_KEYS, False)
        for pairs, said in [
            (["BOSUN_X"], "BOSUN_<NAME>=<value>"),
            (["lower=1"], "BOSUN_<NAME>"),
            ([], "at least one"),
        ]:
            with self.subTest(pairs=pairs), self.assertRaisesRegex(ConfigRefused, said):
                config_change.assignments(pairs)
        with self.assertRaisesRegex(ConfigRefused, "given twice"):
            config_change.assignments(["BOSUN_MODEL=a", "BOSUN_MODEL=b"])

    def test_what_widens_the_agents_authority_is_set_only_from_a_terminal(self) -> None:
        widening = [
            "BOSUN_APPROVALS_ENABLED",
            "BOSUN_APPROVALS_DENY_UNAPPROVED",
            "BOSUN_STANDING_CLASSES",
            "BOSUN_CLAUDE_FLAGS",
            "BOSUN_ORCHESTRATOR_FLAGS",
            "BOSUN_CONNECTORS",
            "BOSUN_ORCHESTRATOR_CONNECTORS",
            "BOSUN_PLUGINS",
            "BOSUN_RELAXED",
            "BOSUN_ORCHESTRATOR_SETTINGS",
            "BOSUN_CLAUDE_BIN",
            "BOSUN_SETUP_FILE",
            "BOSUN_PHONE_BRIDGE",
            "BOSUN_REPO_MASK",
            "BOSUN_UPDATE_CHANNEL",
        ]
        for key in widening:
            with self.subTest(key=key):
                self.assertIn(key, KNOWN)
                self.assertIn(
                    "only I set it", config_change.env_problem(key, KNOWN, SETTINGS_KEYS, True) or ""
                )
                self.assertIsNone(config_change.env_problem(key, KNOWN, (), False))  # from a terminal
        self.assertIn(
            "bosun settings set", config_change.env_problem("BOSUN_DAYS", KNOWN, SETTINGS_KEYS, True) or ""
        )
        for key in (
            "BOSUN_LEARN_MAX_BUDGET_USD",
            "BOSUN_SLACK_WATCH_MAX_USD_PER_DAY",
            "BOSUN_WAKE",
            "BOSUN_HARNESS",
        ):
            with self.subTest(key=key):
                self.assertIn(
                    "only I set it", config_change.env_problem(key, KNOWN, SETTINGS_KEYS, True) or ""
                )
        for key in ("BOSUN_CHECKIN_MINUTES", "BOSUN_MODEL", "BOSUN_EFFORT", "BOSUN_LEARN_MAX_PROPOSALS"):
            with self.subTest(key=key):
                self.assertIsNone(config_change.env_problem(key, KNOWN, SETTINGS_KEYS, True))

    def test_every_setting_is_the_agents_mine_or_settings_sets(self) -> None:
        """A key added to bosun.env is set by an agent only once someone decided so (AGENT_SETTABLE); until
        then this fails, and from an agent's session the key is refused."""
        undecided = [
            key
            for key in KNOWN
            if not (
                config_change.terminal_only(key) or key in SETTINGS_KEYS or config_change.agent_settable(key)
            )
        ]
        self.assertEqual(undecided, [], "put each in config_change.AGENT_SETTABLE or TERMINAL_ONLY")
        self.assertFalse(config_change.agent_settable("BOSUN_ACME_NEW_THING"))
        known = {**KNOWN, "BOSUN_ACME_NEW_THING": "1"}
        self.assertIn(
            "not among the settings an agent may change",
            config_change.env_problem("BOSUN_ACME_NEW_THING", known, SETTINGS_KEYS, True) or "",
        )


SESSIONS = "# my windows\nsessions:\n  - name: api\n    dir: ~/src/api  # the API\n    model: opus\n"


class SessionsTest(unittest.TestCase):
    def test_add_set_and_remove_a_window_every_other_line_kept(self) -> None:
        values = config_change.session_values(["dir=~/src/web", "effort=high"], ["claude", "codex"])
        added = config_change.sessions_add(SESSIONS, "web", values)
        self.assertEqual(added.after, SESSIONS + "  - name: web\n    dir: ~/src/web\n    effort: high\n")
        changed = config_change.sessions_set(SESSIONS, "api", {"model": "sonnet"})
        self.assertEqual(changed.after, SESSIONS.replace("model: opus", "model: sonnet"))
        dropped = config_change.sessions_set(
            SESSIONS, "api", config_change.session_values(["model="], ["claude"])
        )
        self.assertNotIn("model", dropped.after)
        self.assertIn("dir: ~/src/api  # the API", dropped.after)
        removed = config_change.sessions_remove(added.after, "api")
        self.assertEqual(
            removed.after, "# my windows\nsessions:\n  - name: web\n    dir: ~/src/web\n    effort: high\n"
        )

    def test_fast_forward_is_written_as_yamls_true_or_false(self) -> None:
        def values(*pairs: str) -> dict[str, sessions_file.Value]:
            return config_change.session_values(pairs, ["claude"])

        added = config_change.sessions_add(SESSIONS, "web", values("dir=~/src/web", "fast_forward=false"))
        self.assertEqual(
            added.after, SESSIONS + "  - name: web\n    dir: ~/src/web\n    fast_forward: false\n"
        )
        kept = config_change.sessions_set(SESSIONS, "api", values("fast_forward=false"))
        self.assertEqual(kept.after, SESSIONS + "    fast_forward: false\n")
        _, listed = sessions_file.document(kept.after)
        self.assertIs(listed[0]["fast_forward"], False)
        self.assertIs(window_checkout.says(listed[0]), False)
        moved = config_change.sessions_set(kept.after, "api", values("fast_forward=true"))
        self.assertEqual(moved.after, SESSIONS + "    fast_forward: true\n")
        self.assertFalse(config_change.sessions_set(kept.after, "api", values("fast_forward=false")).changes)
        self.assertEqual(
            config_change.sessions_set(kept.after, "api", values("fast_forward=")).after, SESSIONS
        )
        quoted = kept.after.replace("false", '"false"  # the desk runs from it')
        self.assertEqual(
            config_change.sessions_set(quoted, "api", values("fast_forward=false")).after,
            SESSIONS + "    fast_forward: false  # the desk runs from it\n",
        )

    def test_refusals(self) -> None:
        for pairs, said in [
            (["connectors=all"], "only I set it, by hand"),
            (["plugins=x"], "only I set it, by hand"),
            (["relaxed=aws-read"], "only I set it, by hand"),
            (["permissions=skip"], "permissions widens what the window may do, so only I set it, by hand"),
            (["permissions="], "only I set it, by hand"),
            (["allow=make test"], "allow widens what the window may do"),
            (["unknown=1"], "is not a field.*effort, fast_forward; .*allow only by hand"),
            (["effort=huge"], "effort must be one of"),
            (["harness=other"], "harness must be one of"),
            (["fast_forward=no"], "fast_forward must be true or false, not 'no'"),
            (["fast_forward=False"], "fast_forward must be true or false"),
            (["fast_forward=0"], "fast_forward must be true or false"),
            (["model=a b"], "cannot be a model"),
            (["dir= "], "folder"),
            (["dir"], "<key>=<value>"),
        ]:
            with self.subTest(pairs=pairs), self.assertRaisesRegex(ConfigRefused, said):
                config_change.session_values(pairs, ["claude", "codex"])
        with self.assertRaisesRegex(ConfigRefused, "needs its folder"):
            config_change.sessions_add(SESSIONS, "web", {"model": "opus"})
        with self.assertRaisesRegex(ConfigRefused, "keeps its folder"):
            config_change.sessions_set(SESSIONS, "api", {"dir": None})
        with self.assertRaisesRegex(ConfigRefused, "lists no window"):
            config_change.sessions_remove(SESSIONS, "web")
        with self.assertRaisesRegex(ConfigRefused, "already|twice|name"):
            config_change.sessions_add(SESSIONS, "api", {"dir": "~/x"})
        with self.assertRaisesRegex(ConfigRefused, "is the orchestrator"):
            config_change.window_name("orchestrator", "orchestrator")
        with self.assertRaisesRegex(ConfigRefused, "cannot be a window"):
            config_change.window_name("a b", "orchestrator")


if __name__ == "__main__":
    unittest.main()
