"""lib/init_wizard.py: the wizard's questions, answered by a list of keys, over fictional facts."""

from __future__ import annotations

import itertools
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_state
import init_plan
import init_wizard
from init_plan import Answers, DayUse, DirState, Facts, Repo, RepoUse
from init_wizard import ENTER, Machine


HOME = "/Users/me"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
TEN_DAYS = tuple(DayUse(f"2026-10-{day:02d}", 9 * 60 + 10, 18 * 60 + 40) for day in range(5, 10))
CONFIG_DIR = f"{HOME}/.config/bosun"


class FakeUi:
    """Keys and lines from lists, and the end of the input when they run out."""

    def __init__(self, keys: str | list[str] = "", lines: tuple[str, ...] = ()) -> None:
        self.keys = list(keys)
        self.lines = list(lines)
        self.screens: list[str] = []
        self.said: list[str] = []
        self.asked: list[str] = []

    def show(self, text: str) -> None:
        self.screens.append(ANSI.sub("", text))

    def say(self, text: str) -> None:
        self.said.append(ANSI.sub("", text))

    def key(self) -> str:
        return self.keys.pop(0) if self.keys else ""

    def line(self, prompt: str) -> str:
        self.asked.append(prompt)
        return self.lines.pop(0) if self.lines else ""


def facts(**changes: Any) -> Facts:
    base = Facts(
        home=HOME,
        today="2026-11-02",
        claude_logged_in=True,
        claude_plan="max",
        gh_logged_in=True,
        repos=(
            RepoUse(f"{HOME}/d/api", 400, "acme"),
            RepoUse(f"{HOME}/d/web", 50, "acme"),
            RepoUse(f"{HOME}/d/toy", 3, "me"),
        ),
    )
    return replace(base, **changes)


def typed_folder(typed: str) -> RepoUse | None:
    return RepoUse(f"{HOME}/{typed}", 0, "typed-owner") if typed.startswith("real") else None


def machine(the_facts: Facts, missing: tuple[str, ...] = ()) -> Machine:
    def plan(answers: Answers) -> init_plan.Plan:
        return init_plan.build_plan(the_facts, answers, DirState(missing=missing), force=True)

    return Machine(plan, typed_folder)


def run(
    keys: str | list[str], the_facts: Facts | None = None, **kwargs: Any
) -> tuple[Answers | None, FakeUi]:
    the_facts = the_facts or facts()
    missing = kwargs.pop("missing", ())
    ui = FakeUi(keys, **kwargs)
    return init_wizard.run(
        ui, the_facts, init_plan.recommend(the_facts), machine(the_facts, missing), CONFIG_DIR
    ), ui


ALL_RECOMMENDED = [ENTER] * 9 + ["y"]


PLAN_COMMANDS = ("./install.sh", "sudo ", "bosun trust", "bosun app")  # the plan's, to be copied whole


def widows(lines: list[str]) -> list[str]:
    """The lines that are one word alone, carried over from the line above it: the same indent, in the same
    paragraph. A drawing (the schedule's day bar) is no word, and a command of the plan's no paragraph."""

    def indent(line: str) -> int:
        return len(line) - len(line.lstrip())

    return [
        line
        for above, line in itertools.pairwise(lines)
        if above.strip()
        and len(line.split()) == 1
        and any(c.isalpha() for c in line)
        and not line.lstrip().startswith(PLAN_COMMANDS)
        and indent(line) == indent(above)
    ]


class ColourTest(unittest.TestCase):
    """The terminal strips these where colour is not wanted (test_init_terminal.py)."""

    def test_keys_and_titles_are_accented_and_what_is_recommended_is_green(self) -> None:
        line = init_wizard.option_lines(init_wizard.Option("y", "Yes, start them", recommended=True))[0]
        self.assertIn(init_wizard.accent("(y)"), line)
        self.assertIn(init_wizard.good("(recommended)"), line)
        self.assertEqual(ANSI.sub("", line), "(y)  Yes, start them (recommended)")
        self.assertIn(init_wizard.accent("Which repos?"), init_wizard.header(1, 7, "Which repos?"))

    def test_a_switched_on_choice_is_marked_in_green(self) -> None:
        self.assertEqual(
            init_wizard.toggle(True, 3), f"[{init_wizard.good('x')}] {init_wizard.accent('(3)')}"
        )
        self.assertEqual(ANSI.sub("", init_wizard.toggle(False, 3)), "[ ] (3)")


class FlowTest(unittest.TestCase):
    def test_return_all_the_way_takes_what_is_recommended(self) -> None:
        the_facts = facts()
        answers, ui = run(ALL_RECOMMENDED, the_facts)
        self.assertEqual(answers, init_plan.recommend(the_facts))
        self.assertIn("nothing has changed yet", ui.screens[-1])

    def test_each_question_gets_a_screen_and_says_which(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        self.assertEqual(len(ui.screens), 10)
        self.assertIn("step 1 of 9", ui.screens[0])
        self.assertIn("step 8 of 9", ui.screens[7])
        self.assertIn("step 9 of 9", ui.screens[8])
        self.assertIn("What should the phone call this Mac?", ui.screens[8])

    def test_q_anywhere_changes_nothing(self) -> None:
        for at in range(10):
            answers, ui = run([ENTER] * at + ["q"])
            self.assertIsNone(answers)
            self.assertEqual(len(ui.screens), at + 1)

    def test_the_end_of_the_input_is_like_q(self) -> None:
        self.assertIsNone(run([ENTER])[0])

    def test_r_starts_again_and_forgets_the_answers(self) -> None:
        answers, ui = run(["2", ENTER, "r", *ALL_RECOMMENDED])
        assert answers is not None
        self.assertEqual([r.name for r in answers.repos], ["api"])
        self.assertEqual(sum("step 1 of 9" in screen for screen in ui.screens), 3)

    def test_r_on_the_plan_starts_again(self) -> None:
        _, ui = run([*[ENTER] * 9, "r", "q"])
        self.assertIn("step 1 of 9", ui.screens[-1])

    def test_keys_that_mean_nothing_are_ignored(self) -> None:
        answers, ui = run(["z", "!", *ALL_RECOMMENDED])
        self.assertIsNotNone(answers)
        self.assertEqual(len(ui.screens), 10)

    def test_every_screen_offers_a_way_out(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        for screen in ui.screens:
            self.assertIn("(q) quit and change nothing", screen)
            self.assertIn("(r) restart", screen)

    def test_recommended_is_marked(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        for screen in ui.screens[1:7]:
            self.assertIn("(recommended)", screen)

    def test_lines_fit_terminal_app_s_80_columns_and_no_paragraph_ends_on_a_word_alone(self) -> None:
        """Every screen of every question, for the Macs that ask more of them, and the plan: what the wizard
        writes fits 80 columns (Terminal.app's default), broken between words, and a paragraph never leaves
        its last word alone on a line ("...and their subagents" / "too."). The plan's commands are left
        whole, as they are to be copied: a line that starts with one may be longer."""
        ours = "wakepoweron at 8:01AM weekdays only"
        walks = {
            "recommended": facts(days=TEN_DAYS, has_battery=True),
            "slack": facts(slack_plugin=True, repeating_wake="wake at 6:00AM"),
            "agents": facts(ready_agents=("claude", "codex", "agy"), agent_default=("opus", "high")),
            "connectors and aws": facts(connectors=("acme-tracker",), aws_sso_profiles=("acme-dev",)),
            "rerun": facts(
                env={"BOSUN_DAYS": "MTWRF", "BOSUN_START_TIME": "08:00"},
                repeating_wake=ours,
                repeating=(ours,),
                app_present=True,
            ),
        }
        for name, the_facts in walks.items():
            for keys in ([ENTER] * 14, [ENTER] * 6 + ["n"] * 3 + [ENTER] * 6):
                _, ui = run(keys, the_facts)
                with self.subTest(walk=name, keys=keys):
                    for screen in ui.screens:
                        lines = screen.splitlines()
                        for line in lines:
                            if not line.lstrip().startswith(PLAN_COMMANDS):
                                self.assertLessEqual(len(line), 80, line)
                        self.assertEqual(widows(lines), [], screen)
        ui = FakeUi([ENTER])
        init_wizard.ask_start(ui)
        self.assertTrue(all(len(line) <= 80 for line in ui.said[0].splitlines()), ui.said[0])
        self.assertEqual(widows(ui.said[0].splitlines()), [], ui.said[0])

    def test_the_advisor_s_choices_are_broken_evenly(self) -> None:
        """What PR #215's pictures showed at 80 columns: each of these ended on a word alone."""
        screen = "\n".join(
            line
            for option in init_wizard.advisor_options(Answers())
            for line in init_wizard.option_lines(option)
        )
        for alone in ("too.", "ones.", "(/advisor)."):
            self.assertNotIn(f"\n     {alone}\n", ANSI.sub("", screen) + "\n")

    def test_a_paragraph_is_broken_earlier_rather_than_end_on_a_word_alone(self) -> None:
        text = "Each Claude window consults Fable at key moments, and their subagents too."
        self.assertEqual(
            init_plan.wrap(text, "     "),
            ["     Each Claude window consults Fable at key moments, and their", "     subagents too."],
        )
        self.assertEqual(init_plan.wrap("short enough", "  "), ["  short enough"])
        self.assertEqual(init_plan.wrap("one " + "x" * 90), ["one", "x" * 90])  # a word too long stays whole

    def test_a_blocked_plan_cannot_be_accepted(self) -> None:
        answers, ui = run([*[ENTER] * 9, "y", "y", "q"], missing=("~/gone",))
        self.assertIsNone(answers)
        self.assertIn("No such folder: ~/gone", ui.screens[-1])
        self.assertNotIn("(y) do it", ui.screens[-1])


class ReposTest(unittest.TestCase):
    def test_the_most_used_is_on_and_the_rest_listed(self) -> None:
        _, ui = run("q")
        self.assertIn("[x] (1)  ~/d/api", ui.screens[0])
        self.assertIn("you typed 400 prompts here in the last 30 days", ui.screens[0])
        self.assertIn("[ ] (2)  ~/d/web", ui.screens[0])
        self.assertIn("[ ] (3)  ~/d/toy", ui.screens[0])

    def test_the_count_says_what_it_counts(self) -> None:
        self.assertEqual(init_wizard.used_label(1, 30), "you typed 1 prompt here in the last 30 days")
        self.assertEqual(init_wizard.used_label(12, 14), "you typed 12 prompts here in the last 14 days")
        self.assertEqual(init_wizard.used_label(0, 30), "")  # found in the usual folders: no count to show

    def test_a_digit_switches_a_repo(self) -> None:
        answers, ui = run(["1", "3", *ALL_RECOMMENDED])
        assert answers is not None
        self.assertEqual([r.name for r in answers.repos], ["toy"])
        self.assertIn("[ ] (1)", ui.screens[1])
        self.assertIn("[x] (3)", ui.screens[2])

    def test_a_digit_that_is_not_listed_means_nothing(self) -> None:
        answers, _ = run(["7", *ALL_RECOMMENDED])
        assert answers is not None
        self.assertEqual(len(answers.repos), 1)

    def test_the_mask_and_the_folder_follow_the_choice(self) -> None:
        answers, _ = run(["3", *ALL_RECOMMENDED])
        assert answers is not None
        self.assertEqual(answers.repo_mask, "acme me")
        self.assertEqual(answers.repos_dir, "~/d")

    def test_all_off_is_allowed(self) -> None:
        answers, _ = run(["1", *ALL_RECOMMENDED])
        assert answers is not None
        self.assertEqual(answers.repos, ())

    def test_add_a_folder(self) -> None:
        answers, ui = run(["a", *ALL_RECOMMENDED], lines=("real/new",))
        assert answers is not None
        self.assertEqual(ui.asked, ["Folder: "])
        self.assertIn("new", [r.name for r in answers.repos])
        self.assertIn("typed-owner", answers.repo_mask)
        self.assertIn("[x] (4)  ~/real/new", ui.screens[1])

    def test_a_folder_that_is_not_one_is_not_added(self) -> None:
        answers, _ = run(["a", *ALL_RECOMMENDED], lines=("nope",))
        assert answers is not None
        self.assertEqual(len(answers.repos), 1)

    def test_the_scope_follows_the_ticked_repos(self) -> None:
        the_facts = facts(
            repos=(RepoUse(f"{HOME}/d/api", 400, "acme"), RepoUse(f"{HOME}/w/web", 50, "my-org"))
        )
        answers, _ = run(ALL_RECOMMENDED, the_facts)
        assert answers is not None
        self.assertEqual([r.name for r in answers.repos], ["api"])
        self.assertEqual((answers.repo_mask, answers.repos_dir), ("acme", "~/d"))
        self.assertEqual(answers, init_plan.recommend(the_facts))
        answers, _ = run(["1", "2", *ALL_RECOMMENDED], the_facts)
        assert answers is not None
        self.assertEqual((answers.repo_mask, answers.repos_dir), ("my-org", "~/w"))  # narrowed

    def test_with_nothing_ticked_the_scope_is_the_repos_you_use_never_every_repo(self) -> None:
        the_facts = facts(
            repos=(RepoUse(f"{HOME}/d/api", 400, "acme"), RepoUse(f"{HOME}/w/web", 50, "my-org"))
        )
        answers, _ = run(["1", *ALL_RECOMMENDED], the_facts)
        assert answers is not None
        self.assertEqual(answers.repos, ())
        self.assertEqual(answers.repo_mask, "acme my-org")

    def test_at_most_nine_are_listed(self) -> None:
        many = tuple(RepoUse(f"{HOME}/d/r{n}", 100 - n) for n in range(15))
        _, ui = run("q", facts(repos=many))
        self.assertIn("(9)", ui.screens[0])
        self.assertNotIn("(10)", ui.screens[0])

    def test_nothing_found_says_what_to_do(self) -> None:
        _, ui = run("q", facts(repos=()))
        self.assertIn("None found", ui.screens[0])

    def test_a_rerun_keeps_a_windows_options_and_its_scope(self) -> None:
        listed = ({"name": "api", "dir": f"{HOME}/d/api", "model": "haiku"},)
        env = {
            "BOSUN_REPO_MASK": "my-org",
            "BOSUN_REPOS_DIR": "$HOME/elsewhere",
            "BOSUN_DAYS": "MTWRF",
            "BOSUN_ORCHESTRATOR_CONNECTORS": "",  # set: a config from before the key would ask about all
            **APP_AND_LOGIN,
        }
        the_facts = facts(files={"sessions.yml": "...", "bosun.env": "..."}, sessions=listed, env=env)
        answers, _ = run(ALL_RECOMMENDED, the_facts)
        assert answers is not None
        self.assertEqual(answers.repos, (Repo("api", "~/d/api", {"model": "haiku"}),))
        self.assertEqual((answers.repo_mask, answers.repos_dir), ("my-org", "~/elsewhere"))


FOUND = ("claude.ai Acme Mail", "plugin:acme-tracker:tracker", "acme-local")
WITH_CONNECTORS = [ENTER, ENTER, *[ENTER] * 8, "y"]  # repos, connectors, then the eight others


APP_AND_LOGIN = {"BOSUN_MENU_APP": "1", "BOSUN_START_AT_LOGIN": "1"}  # a re-run keeping both


def rerun_facts(value: str, found: tuple[str, ...] = FOUND) -> Facts:
    """A re-run whose bosun.env gives the orchestrator <value>."""
    env = {"BOSUN_DAYS": "MTWRF", "BOSUN_ORCHESTRATOR_CONNECTORS": value, **APP_AND_LOGIN}
    return facts(files={"bosun.env": "..."}, env=env, connectors=found)


class ConnectorsTest(unittest.TestCase):
    def test_none_found_and_none_kept_asks_nothing(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        self.assertFalse(any("connectors" in screen.lower() for screen in ui.screens[:-1]))

    def test_connectors_screen_toggles(self) -> None:
        answers, ui = run([ENTER, "1", "3", "1", "2", *WITH_CONNECTORS[1:]], facts(connectors=FOUND))
        assert answers is not None
        screen = ui.screens[1]
        self.assertIn("step 2 of 10", screen)
        self.assertIn("Which connectors may the orchestrator use?", screen)
        for number, name in enumerate(FOUND, 1):
            self.assertIn(f"[ ] ({number})  {name}", screen)  # nothing ticked by its name
        self.assertIn("Slack", screen)
        self.assertIn("BOSUN_CONNECTORS", screen)
        self.assertIn("(enter) next", screen)
        self.assertTrue(all(len(line) <= 90 and line == line.rstrip() for line in screen.splitlines()))
        self.assertIn("[x] (1)  claude.ai Acme Mail", ui.screens[2])
        self.assertEqual(answers.orchestrator_connectors, "plugin:acme-tracker:tracker, acme-local")
        self.assertIn("step 10 of 10", ui.screens[-2])

    def test_return_keeps_none(self) -> None:
        answers, _ = run(WITH_CONNECTORS, facts(connectors=FOUND))
        assert answers is not None
        self.assertEqual(answers.orchestrator_connectors, "")

    def test_a_rerun_starts_from_what_the_config_says(self) -> None:
        answers, ui = run(WITH_CONNECTORS, rerun_facts("acme-local, claude.ai Acme Mail"))
        assert answers is not None
        self.assertIn("[x] (1)  claude.ai Acme Mail", ui.screens[1])
        self.assertIn("[ ] (2)  plugin:acme-tracker:tracker", ui.screens[1])
        self.assertIn("[x] (3)  acme-local", ui.screens[1])
        self.assertEqual(answers.orchestrator_connectors, "claude.ai Acme Mail, acme-local")

    def test_all_line_switches_off_when_a_server_is_ticked(self) -> None:
        _, ui = run([ENTER, "q"], rerun_facts("all"))
        self.assertIn("[x] (1)  all", ui.screens[1])
        self.assertIn("[ ] (2)  claude.ai Acme Mail", ui.screens[1])
        answers, ui = run(WITH_CONNECTORS, rerun_facts("all"))
        assert answers is not None
        self.assertEqual(answers.orchestrator_connectors, "all")
        answers, ui = run([ENTER, "3", *WITH_CONNECTORS[1:]], rerun_facts("all"))
        assert answers is not None
        self.assertIn("[ ] (1)  all", ui.screens[2])
        self.assertIn("[x] (3)  plugin:acme-tracker:tracker", ui.screens[2])
        self.assertEqual(answers.orchestrator_connectors, "plugin:acme-tracker:tracker")
        answers, _ = run([ENTER, "3", "1", *WITH_CONNECTORS[1:]], rerun_facts("all"))
        assert answers is not None
        self.assertEqual(answers.orchestrator_connectors, "all")  # all again stands alone

    def test_unfound_names_are_kept_and_marked(self) -> None:
        the_facts = rerun_facts("acme-gone, acme-local", found=("acme-local",))
        answers, ui = run(WITH_CONNECTORS, the_facts)
        assert answers is not None
        self.assertIn("[x] (1)  acme-local", ui.screens[1])
        self.assertRegex(ui.screens[1], r"\[x\] \(2\)  acme-gone +not found")
        self.assertEqual(answers.orchestrator_connectors, "acme-local, acme-gone")
        answers, _ = run([ENTER, "2", *WITH_CONNECTORS[1:]], the_facts)
        assert answers is not None
        self.assertEqual(answers.orchestrator_connectors, "acme-local")

    def test_a_url_pattern_is_marked_as_one_not_as_not_found(self) -> None:
        """A pattern names no one server, so `claude mcp list` never shows it."""
        _, ui = run(
            WITH_CONNECTORS, rerun_facts("https://mcp.example.com/*, acme-gone", found=("acme-local",))
        )
        self.assertRegex(ui.screens[1], r"\[x\] \(2\)  https://mcp\.example\.com/\* +a pattern")
        self.assertRegex(ui.screens[1], r"\[x\] \(3\)  acme-gone +not found")

    def test_a_kept_name_is_asked_about_though_nothing_is_found(self) -> None:
        answers, ui = run([ENTER, "1", *WITH_CONNECTORS[1:]], rerun_facts("acme-gone", found=()))
        assert answers is not None
        self.assertIn("step 2 of 10", ui.screens[1])
        self.assertEqual(answers.orchestrator_connectors, "")
        self.assertIn("step 10 of 10", ui.screens[-2])  # the count stays, though the answer is now none

    def test_names_past_the_ninth_stay_as_they_are(self) -> None:
        many = tuple(f"acme-{n}" for n in range(12))
        answers, ui = run(WITH_CONNECTORS, rerun_facts("acme-10, acme-1", found=many))
        assert answers is not None
        self.assertNotIn("(10)", ui.screens[1])
        self.assertIn("3 more", ui.screens[1])
        self.assertEqual(answers.orchestrator_connectors, "acme-1, acme-10")


class ScheduleTest(unittest.TestCase):
    def test_a_day_is_drawn_on_its_ruler(self) -> None:
        ruler, bar = init_wizard.day_bar("06:00", "18:00")
        self.assertEqual(len(bar), init_wizard.CHUNKS_PER_DAY)
        self.assertEqual(bar, "·" * 12 + "█" * 24 + "·" * 12)
        self.assertTrue(ruler.startswith("00"))

    def test_past_midnight_wraps_around(self) -> None:
        bar = init_wizard.day_bar("22:00", "02:00")[1]
        self.assertEqual(bar, "█" * 4 + "·" * 40 + "█" * 4)

    def test_your_history_is_quoted(self) -> None:
        _, ui = run([ENTER, "q"], facts(days=TEN_DAYS))
        self.assertIn("Your usual first prompt is 09:10", ui.screens[1])

    def test_the_options_do_not_repeat(self) -> None:
        options = init_wizard.schedule_options(Answers())
        self.assertEqual([o.label for o in options], ["Mon-Fri, 08:00 to 20:00", "Something else"])

    def test_the_same_hours_on_weekdays_and_the_default_are_offered(self) -> None:
        options = init_wizard.schedule_options(Answers(days="MTWRFSU", start="09:00", until="20:30"))
        self.assertEqual(
            [o.label for o in options],
            [
                "Mon-Sun, 09:00 to 20:30",
                "Mon-Fri, 09:00 to 20:30",
                "Mon-Fri, 08:00 to 20:00",
                "Something else",
            ],
        )
        self.assertTrue(options[0].recommended)

    def test_picking_one(self) -> None:
        answers, _ = run([ENTER, "1", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"])
        assert answers is not None
        self.assertEqual((answers.days, answers.start, answers.until), ("MTWRF", "08:00", "20:00"))

    def test_typing_your_own(self) -> None:
        answers, _ = run(
            [ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"],
            lines=("MWF", "07:15", "16:45"),
        )
        assert answers is not None
        self.assertEqual((answers.days, answers.start, answers.until), ("MWF", "07:15", "16:45"))

    def test_return_keeps_each_part(self) -> None:
        answers, _ = run(
            [ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"], lines=("", "07:15", "")
        )
        assert answers is not None
        self.assertEqual((answers.days, answers.start, answers.until), ("MTWRF", "07:15", "20:00"))

    def test_what_makes_no_sense_is_asked_again(self) -> None:
        answers, ui = run(
            [ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"],
            lines=("XX", "25:00", "", "MWF", "07:00", "16:00"),
        )
        assert answers is not None
        self.assertEqual(answers.days, "MWF")
        self.assertTrue(any("must use each of" in screen and "HH:MM" in screen for screen in ui.screens))


class OtherQuestionsTest(unittest.TestCase):
    def test_without_the_slack_plugin_the_watcher_is_not_offered(self) -> None:
        _, ui = run([ENTER, ENTER, "q"])
        self.assertIn("not offered", ui.screens[2])
        self.assertNotIn("with the Slack watcher", ui.screens[2])

    def test_with_it_the_watcher_is_recommended(self) -> None:
        answers, ui = run(ALL_RECOMMENDED, facts(slack_plugin=True))
        assert answers is not None
        self.assertTrue(answers.slack_watch)
        self.assertIn("Proactive, with the Slack watcher (recommended)", ui.screens[2])

    def test_proactive_without_the_watcher_can_be_picked(self) -> None:
        answers, _ = run(
            [ENTER, ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"],
            facts(slack_plugin=True),
        )
        assert answers is not None
        self.assertTrue(answers.events and answers.learning and answers.knowledge)
        self.assertFalse(answers.slack_watch)

    def test_little_else_turns_it_all_off(self) -> None:
        answers, _ = run([ENTER, ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"])
        assert answers is not None
        self.assertFalse(
            answers.events
            or answers.approvals
            or answers.learning
            or answers.knowledge
            or answers.slack_watch
        )

    def test_the_agent_s_default_comes_first_and_a_model_can_be_chosen(self) -> None:
        _, ui = run([ENTER, ENTER, ENTER, "q"], facts(agent_default=("fable", "high")))
        question = ui.screens[3]
        self.assertIn("(1)  Claude Code's default (recommended)", question)
        self.assertIn("Now fable, high effort, as /model and /effort last saved it.", question)
        self.assertLess(question.index("(1)"), question.index("opus"))
        answers, _ = run([ENTER, ENTER, ENTER, "3", ENTER, ENTER, ENTER, ENTER, ENTER, "y"])
        assert answers is not None
        self.assertEqual(answers.model, "sonnet")
        answers, _ = run(ALL_RECOMMENDED)
        assert answers is not None
        self.assertEqual(answers.model, init_plan.AGENT_DEFAULT)

    def test_the_agent_s_default_says_so_when_nothing_was_saved(self) -> None:
        (first, *_) = init_wizard.model_options(facts(), Answers(model="opus"))
        self.assertEqual(first.preview[0], "Now Claude Code's own choice for your plan.")
        self.assertFalse(first.recommended)

    def test_the_advisor_follows_the_model_and_can_be_changed(self) -> None:
        _, ui = run([*[ENTER] * 4, "q"])
        self.assertIn("Should a stronger model advise Claude's windows?", ui.screens[4])
        self.assertIn("Leave it to Claude Code (recommended)", ui.screens[4])
        self.assertIn("Its effort cannot be chosen", ui.screens[4])
        answers, _ = run([ENTER, ENTER, ENTER, ENTER, "2", *[ENTER] * 4, "y"])
        assert answers is not None
        self.assertEqual(answers.advisor, "fable")

    def test_an_advisor_of_your_own_stays_on_offer(self) -> None:
        options = init_wizard.advisor_options(Answers(advisor="claude-fable-5-2"))
        self.assertEqual(options[-1].label, "claude-fable-5-2, as now")
        self.assertTrue(options[-1].recommended)
        self.assertEqual(sum(option.recommended for option in options), 1)

    def test_a_model_of_your_own_stays_on_offer(self) -> None:
        options = init_wizard.model_options(facts(), Answers(model="haiku"))
        self.assertEqual(options[-1].label, "haiku, as now")
        self.assertTrue(options[-1].recommended)

    def test_codex_is_only_offered_when_it_is_ready(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        self.assertFalse(any("Which agent" in screen for screen in ui.screens))

    def test_the_agent_question_shows_each_agent_as_its_profile_says(self) -> None:
        profile = replace(codex_state.PROFILE, display_name="Acme Agent", setup_preview=("Acme line.",))
        with mock.patch.object(codex_state, "PROFILE", profile):
            _, ui = run([*ALL_RECOMMENDED, ENTER], facts(ready_agents=("claude", "codex")))
        question = next(screen for screen in ui.screens if "Which agent" in screen)
        self.assertIn("Acme Agent", question)
        self.assertIn("Acme line.", question)

    def test_choosing_codex_asks_nothing_about_claude_s_permissions(self) -> None:
        answers, ui = run(
            [ENTER, ENTER, ENTER, "2", ENTER, ENTER, ENTER, ENTER, ENTER, "y"],
            facts(ready_agents=("claude", "codex")),
        )
        assert answers is not None
        self.assertEqual(answers.harness, "codex")
        self.assertTrue(any("Which agent" in screen for screen in ui.screens))
        self.assertTrue(any("model should the orchestrator" in screen for screen in ui.screens))
        self.assertFalse(any("handle permissions" in screen for screen in ui.screens))
        self.assertIn("step 8 of 9", ui.screens[7])

    def test_staying_on_claude_code_asks_as_before(self) -> None:
        answers, ui = run(
            [ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y"],
            facts(ready_agents=("claude", "codex")),
        )
        assert answers is not None
        self.assertEqual(answers.harness, "claude")
        self.assertTrue(any("handle permissions" in screen for screen in ui.screens))
        self.assertIn("step 9 of 10", ui.screens[8])

    def test_auto_mode_is_recommended_and_says_what_it_does(self) -> None:
        answers, ui = run(ALL_RECOMMENDED)
        assert answers is not None
        self.assertEqual(answers.permissions, "auto")
        self.assertIn("Auto mode (recommended)", ui.screens[5])
        self.assertIn("blocks risky ones", " ".join(ui.screens[5].split()))
        self.assertIn("slightly more tokens", " ".join(ui.screens[5].split()))

    def test_skipping_permission_checks_is_a_choice_that_says_what_it_costs(self) -> None:
        answers, ui = run([ENTER, ENTER, ENTER, ENTER, ENTER, "2", ENTER, ENTER, ENTER, "y"])
        assert answers is not None
        self.assertEqual(answers.permissions, "bypass")
        self.assertIn("no protection against prompt injection", " ".join(ui.screens[5].split()))
        self.assertIn("accept its warning once", " ".join(ui.screens[5].split()))

    def test_the_wake_says_what_it_runs_and_that_it_needs_your_password(self) -> None:
        _, ui = run([*[ENTER] * 6, "q"], facts(has_battery=True))
        self.assertIn("sudo pmset repeat wakeorpoweron MTWRF 08:01:00", ui.screens[6])
        self.assertIn("password once", ui.screens[6])
        self.assertIn("charger", ui.screens[6])
        # what bosun doctor checks: on power, and the lid open or an external display (never the lid alone)
        self.assertIn("the lid open or an external display connected", " ".join(ui.screens[6].split()))

    def test_someone_elses_wake_is_kept_unless_you_say_otherwise(self) -> None:
        the_facts = facts(repeating_wake="wake at 6:00AM")
        answers, ui = run([*[ENTER] * 6, ENTER, ENTER, ENTER, "y"], the_facts)
        assert answers is not None
        self.assertFalse(answers.wake)
        self.assertIn("this replaces: wake at 6:00AM", ui.screens[6])
        answers, _ = run([*[ENTER] * 6, "y", ENTER, ENTER, "y"], the_facts)
        assert answers is not None
        self.assertTrue(answers.wake)

    def test_a_no_says_it_cancels_bosun_s_own_wake(self) -> None:
        ours = "wakepoweron at 8:01AM weekdays only"
        rerun = facts(
            env={"BOSUN_DAYS": "MTWRF", "BOSUN_START_TIME": "08:00"}, repeating_wake=ours, repeating=(ours,)
        )
        options = init_wizard.wake_options(rerun, init_plan.recommend(rerun))
        no = next(option for option in options if option.key == "n")
        self.assertIn("bosun's repeating wake is cancelled: sudo pmset repeat cancel", " ".join(no.preview))
        first = next(o for o in init_wizard.wake_options(facts(), Answers()) if o.key == "n")
        self.assertNotIn("cancelled", " ".join(first.preview))

    def test_the_menu_bar_app_is_asked_after_the_wake_and_recommended(self) -> None:
        answers, ui = run(ALL_RECOMMENDED)
        assert answers is not None
        self.assertTrue(answers.menu_app)
        screen = ui.screens[7]
        self.assertIn("step 8 of 9", screen)
        self.assertIn("Add bosun to the menu bar, and start it when you log in?", screen)
        self.assertIn("(recommended)", screen)
        self.assertIn("Show bosun in the menu bar and start it", screen)
        self.assertIn("Open at Login", screen)  # what yes does
        self.assertIn("wake by itself", ui.screens[6])

    def test_the_name_is_kept_changed_or_asked_again(self) -> None:
        keep = facts(computer_name="Acme laptop")
        answers, ui = run(ALL_RECOMMENDED, keep)
        assert answers is not None
        self.assertEqual(answers.mac_name, "Acme laptop")
        self.assertIn("Acme laptop", ui.screens[8])
        self.assertEqual(ui.asked, [])
        keys = [*[ENTER] * 8, "c", ENTER, "y"]
        answers, ui = run(keys, keep, lines=("a|b", "  Desk  "))
        assert answers is not None
        self.assertEqual(answers.mac_name, "Desk")
        self.assertEqual(ui.asked, ["Name [Acme laptop]: "] * 2)
        self.assertTrue(any("must not contain |" in said for said in ui.said))
        answers, _ = run(keys, keep, lines=("",))
        assert answers is not None
        self.assertEqual(answers.mac_name, "Acme laptop")

    def test_a_set_name_can_be_taken_away(self) -> None:
        answers, ui = run([*[ENTER] * 8, "n", "y"], facts(computer_name="Acme laptop"))
        assert answers is not None
        self.assertEqual(answers.mac_name, "")
        self.assertIn("(n) no name", ui.screens[8])
        unnamed, ui = run(ALL_RECOMMENDED, facts(computer_name=""))
        assert unnamed is not None
        self.assertNotIn("(n) no name", ui.screens[8])

    def test_the_app_is_not_asked_while_there_is_no_signed_build_to_install(self) -> None:
        gone = facts(app_unavailable="app/publisher.json has no team_id yet")
        answers, ui = run([*[ENTER] * 9, "y"], gone)
        assert answers is not None
        self.assertFalse(answers.menu_app)
        self.assertFalse(any("menu bar" in screen.split("nothing has changed")[0] for screen in ui.screens))
        self.assertEqual(len(ui.screens), 10)
        self.assertIn("step 1 of 9", ui.screens[0])
        self.assertIn("step 7 of 9", ui.screens[6])
        self.assertIn("Start bosun when you log in?", ui.screens[7])
        self.assertIn("step 8 of 9", ui.screens[7])
        self.assertTrue(answers.start_at_login)
        self.assertIn("no signed build to install", ui.screens[-1])

    def test_no_says_where_it_is_installed_that_the_app_stays(self) -> None:
        _, ui = run([*[ENTER] * 7, "q"], facts(app_present=True))
        self.assertIn("stays", ui.screens[7])
        self.assertIn("bosun app remove", ui.screens[7])
        _, ui = run([*[ENTER] * 7, "q"])
        self.assertNotIn("bosun app remove", ui.screens[7])

    def test_no_to_the_menu_bar_app_is_the_answer(self) -> None:
        answers, _ = run([*[ENTER] * 7, "n", ENTER, ENTER, "y"])
        assert answers is not None
        self.assertFalse(answers.menu_app)

    def test_one_question_has_three_answers_for_the_app_and_the_start(self) -> None:
        answers, ui = run([*[ENTER] * 7, "m", ENTER, "y"])
        assert answers is not None
        self.assertEqual((answers.menu_app, answers.start_at_login), (True, False))
        self.assertIn("It starts at the morning time, or when you click Start.", ui.screens[7])
        self.assertIn("Show bosun in the menu bar and start it during your hours", ui.screens[7])
        self.assertEqual(len(ui.screens), 10)  # only the name is asked after m
        self.assertIn("step 8 of 9", ui.screens[7])
        answers, _ = run(ALL_RECOMMENDED)
        assert answers is not None
        self.assertEqual((answers.menu_app, answers.start_at_login), (True, True))

    def test_after_no_the_start_alone_is_asked(self) -> None:
        answers, ui = run([*[ENTER] * 7, "n", "y", ENTER, "y"])
        assert answers is not None
        self.assertEqual((answers.menu_app, answers.start_at_login), (False, True))
        self.assertIn("step 9 of 10", ui.screens[8])  # the total grows once "No" is the answer
        self.assertIn("Yes, start it when I log in during my hours", ui.screens[8])
        answers, _ = run([*[ENTER] * 7, "n", "n", ENTER, "y"])
        assert answers is not None
        self.assertFalse(answers.start_at_login)

    def test_the_recommended_answer_follows_the_answers(self) -> None:
        def recommended(answers: Answers) -> list[str]:
            return [o.key for o in init_wizard.menu_app_options(facts(), answers) if o.recommended]

        self.assertEqual(recommended(Answers()), ["y"])
        self.assertEqual(recommended(Answers(start_at_login=False)), ["m"])
        self.assertEqual(recommended(Answers(menu_app=False)), ["n"])

    def test_aws_is_only_asked_when_there_are_profiles(self) -> None:
        _, ui = run(ALL_RECOMMENDED)
        self.assertFalse(any("AWS" in screen for screen in ui.screens))
        answers, ui = run([*[ENTER] * 8, "2", ENTER, ENTER, "y"], facts(aws_sso_profiles=("dev", "prod")))
        assert answers is not None
        self.assertEqual(answers.aws_sso_profiles, ("prod",))
        self.assertIn("step 9 of 10", ui.screens[8])


class BeforeAndAfterTest(unittest.TestCase):
    def test_starting_says_what_will_happen_and_keeps_the_screen(self) -> None:
        ui = FakeUi([ENTER])
        self.assertTrue(init_wizard.ask_start(ui))
        self.assertEqual(ui.screens, [])
        self.assertIn("chores", ui.said[0])
        self.assertIn("asks you before anything goes out", " ".join(ui.said[0].split()))

    def test_not_starting_is_fine(self) -> None:
        self.assertFalse(init_wizard.ask_start(FakeUi("n")))
        self.assertFalse(init_wizard.ask_start(FakeUi("q")))
        self.assertFalse(init_wizard.ask_start(FakeUi("")))


if __name__ == "__main__":
    unittest.main()
