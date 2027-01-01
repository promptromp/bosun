"""Unit tests for lib/pane_input.py and the screen each agent reads: its input box, from a pane capture."""

from __future__ import annotations

import io
import sys
import unittest
import unittest.mock
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_state
import pane_input
import screen_text
from agent_state import AGENTS


RULE = "─" * 60
NAMED_RULE = "─" * 50 + " alpha-2026-01-05-1 ─"
MARK, NBSP = "\u276f", screen_text.NBSP
DIM, RESET, GREY = "\x1b[2m", "\x1b[0m", "\x1b[38;5;244m"
HINT = "Press up to edit queued messages"  # Claude Code's, in its empty box while messages are queued


CLAUDE, CODEX_SCREEN = AGENTS["claude"].PROFILE.screen, AGENTS["codex"].PROFILE.screen


def claude_typed(capture: str) -> str | None:
    return CLAUDE.typed(capture.splitlines())


def codex_typed(capture: str) -> str | None:
    return CODEX_SCREEN.typed(capture.splitlines())


def screen(*box: str, above: str = "⏺ Done.") -> str:
    return "\n".join([above, NAMED_RULE, *box, RULE, "  ~/repo · main", ""])


class TypedTextTest(unittest.TestCase):
    def test_an_empty_line_with_a_non_breaking_space(self) -> None:
        self.assertEqual(claude_typed(screen(f"{MARK}{NBSP} ")), "")

    def test_typed_text(self) -> None:
        self.assertEqual(claude_typed(screen(f"{MARK} /clear")), "/clear")

    def test_a_multi_line_draft(self) -> None:
        self.assertEqual(
            claude_typed(screen(f"{MARK} first line", "  second line")), "first line\n  second line"
        )

    def test_a_dim_placeholder_is_not_typed_text(self) -> None:
        self.assertEqual(claude_typed(screen(f'{MARK} {DIM}Try "fix the tests"{RESET}')), "")

    def test_a_grey_placeholder_is_not_typed_text(self) -> None:
        self.assertEqual(claude_typed(screen(f"{MARK} {GREY}Try something{RESET}")), "")

    def test_typed_text_after_a_coloured_prompt_mark(self) -> None:
        self.assertEqual(claude_typed(screen(f"\x1b[39m{MARK}\x1b[0m half typed")), "half typed")

    def test_a_prompt_mark_in_the_transcript_is_not_the_input_line(self) -> None:
        capture = "\n".join([f"{MARK} an earlier prompt", "⏺ reply", NAMED_RULE, f"{MARK} ", RULE])
        self.assertEqual(claude_typed(capture), "")

    def test_no_input_line_on_screen(self) -> None:
        self.assertIsNone(claude_typed("$ sleep 600\n"))
        self.assertIsNone(claude_typed(f"{MARK} a prompt line with no rule above\n"))


class RejectedTest(unittest.TestCase):
    def test_unknown_command_lines(self) -> None:
        reader = CLAUDE
        capture = "⏺ ok\n  ⎿  Unknown command: /clearLedger\nmore\n"
        self.assertEqual(reader.rejected(capture), ["⎿  Unknown command: /clearLedger"])
        self.assertEqual(reader.rejected("⏺ all fine\n"), [])

    def test_codex_never_rejects_a_paste(self) -> None:
        self.assertEqual(CODEX_SCREEN.rejected("Unknown command: /x\n"), [])

    def test_claude_never_asks_a_question(self) -> None:
        self.assertFalse(CLAUDE.question("  enter continue · esc quit\n"))


CODEX = "\u203a"
CODEX_SCREENS = Path(__file__).resolve().parents[1] / "fixtures" / "codex" / "screens"
# As real Codex 0.166.0 draws it (capture-pane -e), with its status lines under the box.
CODEX_STATUS = "\n  GPT-6-Luna default · ~/work/api\n  ? for shortcuts\n"


class CodexBoxTest(unittest.TestCase):
    def test_empty_shows_a_dim_placeholder(self) -> None:
        capture = f"\x1b[1m{CODEX}\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m\n{CODEX_STATUS}"
        self.assertEqual(codex_typed(capture), "")

    def test_typed_text(self) -> None:
        capture = f"\x1b[1m{CODEX}\x1b[0m half typed words\n{CODEX_STATUS}"
        self.assertEqual(codex_typed(capture), "half typed words")

    def test_a_paste_of_two_lines(self) -> None:
        capture = f"{CODEX} line one\n  line two\n{CODEX_STATUS}"
        self.assertEqual(codex_typed(capture), "line one\n  line two")

    def test_0_174_s_box_between_two_rules_ends_at_the_lower_one(self) -> None:
        # Recorded by the live suite's adopt-facts part: 0.174.0 draws the box between two rules, with its
        # status lines right under the lower one and no blank line between.
        self.assertEqual(codex_typed((CODEX_SCREENS / "idle-0.174.0.ansi").read_text()), "")
        self.assertEqual(
            codex_typed((CODEX_SCREENS / "paste-in-box-0.174.0.txt").read_text()),
            "Reply with just: FX-PASTE-1\n  This second line, FX-PASTE-2, is part of the same prompt.",
        )

    def test_the_box_is_the_last_mark_not_an_earlier_prompt(self) -> None:
        box = f"\x1b[1m{CODEX}\x1b[0m \x1b[2mAsk Codex\x1b[0m"
        capture = f"{CODEX} an earlier prompt\n• OK\n\n{box}\n{CODEX_STATUS}"
        self.assertEqual(codex_typed(capture), "")


# Codex 0.179's screen with a pane beside the conversation, as its paint_divider draws it (Codex's
# tui/src/app/side_pane.rs): a `│` drawn dim on every row, at the same column, then one column of padding.
# Built after its source and its own snapshots (sidebar-chooser-0.179.0.txt is one, a whole frame).
DIM_BAR = "\x1b[2m\u2502\x1b[0m"
RULE = f"\x1b[38;2;128;128;128m{'─' * 60}\x1b[39m"
EMPTY_BOX = f"\x1b[1m\x1b[39m{CODEX}\x1b[0m \x1b[2mAsk Codex to do anything\x1b[0m"
CONVERSATION = ["  >_ OpenAI Codex (v0.179.0)", "", "• Wrote Findings.md.", "", "", RULE, EMPTY_BOX, RULE]
CONVERSATION += ["  GPT-6-Luna default · ~/work/acme-timings", "  ← for agents · ? for shortcuts"]
# A file shown in the sidebar, whose table drew its own bars; its row beside the box is what send read as
# typed text (the box's placeholder and the divider are dim, so only the sidebar's text was left on that row).
# Its foot says how to give it the keys, so the conversation has them.
SIDEBAR = ["\u2039  1:Findings.md \u00d7   +  \u203a", "## Timings", "", "┌────────┬──────────────────┐"]
SIDEBAR += ["│  C / D │ 0:41.02 / 0:44.90 │  Spread %  31 → 33", "├────────┼──────────────────┤"]
SIDEBAR += ["│  A / B │ 0:55.44 / 1:04.43 │  Spread %  50 → 54", "└────────┴──────────────────┘", ""]
SIDEBAR += ["\u2303x s focus sidebar"]
# The same file with the keys: its foot names its own (0.179's sidebar_document_tests snapshot).
FOCUSED = [*SIDEBAR[:-2], "esc close · c copy path · p show path", "↑/↓ read · f3 find · Tab link …"]


def pad(row: str, columns: int) -> str:
    """<row> filled with spaces to <columns> columns, its escape sequences not counted."""
    return row + " " * (columns - len(screen_text.SGR.sub("", row)))


def beside(left: list[str], right: list[str], columns: int) -> str:
    """Two panes side by side, <left> <columns> wide, then the divider and one column of padding."""
    return "\n".join(f"{pad(a, columns)}{DIM_BAR} {b}" for a, b in zip(left, right, strict=True)) + "\n"


def keys_elsewhere(capture: str) -> str | None:
    return CODEX_SCREEN.elsewhere(capture.splitlines())


class CodexPanesTest(unittest.TestCase):
    def test_a_sidebar_beside_an_empty_box_is_no_typed_text(self) -> None:
        capture = beside(CONVERSATION, SIDEBAR, 60) + "\n\n"  # a capture's blank rows under the frame
        self.assertEqual(codex_typed(capture), "")
        self.assertEqual(pane_input.typed_text(capture, "codex"), "")
        self.assertIsNone(keys_elsewhere(capture))
        self.assertFalse(CODEX_SCREEN.question(capture))

    def test_what_was_typed_beside_a_sidebar_is_read_alone(self) -> None:
        typed = [
            f"\x1b[1m{CODEX}\x1b[0m half typed words" if row == EMPTY_BOX else row for row in CONVERSATION
        ]
        self.assertEqual(codex_typed(beside(typed, SIDEBAR, 60)), "half typed words")

    def test_a_sidebar_with_the_keys_takes_a_paste(self) -> None:
        # Its search takes a paste (Codex's TuiEvent::Paste in sidebar_document.rs), and Enter its links.
        capture = beside(CONVERSATION, FOCUSED, 60)
        self.assertEqual(keys_elsewhere(capture), codex_state.KEYS_ELSEWHERE)
        self.assertEqual(codex_typed(capture), "")

    def test_the_command_center_on_the_left_says_nothing_of_the_keys(self) -> None:
        # Its list marks the chosen agent with the same mark, so two panes hold one.
        center = ["Agents", f"{CODEX} acme-timings", "  acme-exporter", *[""] * 7]
        self.assertEqual(keys_elsewhere(beside(center, CONVERSATION, 36)), codex_state.KEYS_ELSEWHERE)
        plain = ["Agents", "  acme-timings", "  acme-exporter", *[""] * 7]
        self.assertEqual(keys_elsewhere(beside(plain, CONVERSATION, 36)), codex_state.KEYS_ELSEWHERE)

    def test_codex_own_frame_of_a_focused_chooser(self) -> None:
        # Codex 0.179's key_chords snapshot: its chooser beside a draft, the chooser with the keys.
        lines = (CODEX_SCREENS / "sidebar-chooser-0.179.0.txt").read_text().splitlines()
        self.assertEqual(screen_text.divider_columns(lines), [79])
        conversation, chooser = screen_text.panes(lines)
        self.assertEqual(codex_state.box_in(conversation), (8, "parent draft"))
        self.assertEqual(chooser[-1].strip(), "f5 g open · esc back · ↑/↓ move …")
        self.assertEqual(CODEX_SCREEN.elsewhere(lines), codex_state.KEYS_ELSEWHERE)

    def test_a_sidebar_in_place_of_the_box_has_the_keys(self) -> None:
        # Recorded by the live suite (codex-asks) on 0.179.0 in an 80-column pane: ⌃x s gave the sidebar
        # the whole screen, its chooser's mark indented, no box in sight; a paste and Enter there open a side
        # chat.
        capture = (CODEX_SCREENS / "sidebar-full-0.179.0.ansi").read_text()
        self.assertEqual(screen_text.divider_columns(capture.splitlines()), [])
        self.assertIsNone(codex_typed(capture))
        self.assertEqual(keys_elsewhere(capture), codex_state.BOX_HIDDEN)

    def test_the_live_suites_sidebar_screens(self) -> None:
        # Recorded by the live suite (codex-asks) on 0.179.0: Findings.md in the sidebar of a 180-column pane,
        # the conversation with the keys, then the sidebar (⌃x s); then the pane at 80 columns, the file
        # filling it.
        beside, focused, full = (
            (CODEX_SCREENS / f"sidebar-{name}-0.179.0.ansi").read_text()
            for name in ("beside", "beside-focused", "file-full")
        )
        self.assertEqual(codex_typed(beside), "")
        self.assertIsNone(keys_elsewhere(beside))
        self.assertEqual(codex_typed(focused), "")
        self.assertEqual(keys_elsewhere(focused), codex_state.KEYS_ELSEWHERE)
        self.assertIsNone(codex_typed(full))
        self.assertEqual(keys_elsewhere(full), codex_state.BOX_HIDDEN)

    def test_a_search_in_the_sidebar_has_the_keys(self) -> None:
        # Also from the live suite: a "/" typed into the sidebar opened its find field, which a paste filled.
        rows = [" Findings.md        \u00d7           +  \u203a", " Snapshot", " # Timings", ""]
        rows += [" Find: with just: CX-PLAN", " No matches \u00b7 full transcript \u00b7 esc cancel"]
        screen = "\n".join(rows)
        self.assertEqual(keys_elsewhere(screen), codex_state.BOX_HIDDEN)
        # Unless the agent is named, a screen without a box is no agent's to judge: a plain shell, Claude's.
        self.assertIsNone(pane_input.keys_elsewhere(screen))

    def test_a_question_beside_a_sidebar_is_still_a_question(self) -> None:
        asking = [
            *CONVERSATION[:5],
            "  Would you like to run the following command?",
            f"{CODEX} 1. Yes, proceed (y)",
        ]
        asking += ["  2. No", "", "  Press enter to confirm or esc to cancel"]
        capture = beside(asking, SIDEBAR, 60)
        self.assertTrue(CODEX_SCREEN.question(capture))
        self.assertIsNone(codex_typed(capture))

    def test_a_table_in_the_conversation_is_no_divider(self) -> None:
        table = ["│ a │ b │", "│ 1 │ 2 │", *[f"{CODEX} typed" if i == 5 else "" for i in range(8)]]
        self.assertEqual(screen_text.divider_columns(table), [])
        self.assertEqual(codex_typed("\n".join(table)), "typed")

    def test_a_tall_table_that_stops_above_the_box_is_no_divider(self) -> None:
        tall = [f"│ row {i} │" for i in range(40)] + [f"{CODEX} typed", "", "  status"]
        self.assertEqual(screen_text.divider_columns(tall), [])
        self.assertEqual(codex_typed("\n".join(tall)), "typed")

    def test_wide_characters_before_the_divider(self) -> None:
        wide = ["结果 done" if row.startswith("•") else row for row in CONVERSATION]
        capture = beside(wide, SIDEBAR, 60).replace("结果 done" + " " * 51, "结果 done" + " " * 49)
        self.assertEqual(screen_text.divider_columns(capture.splitlines()), [60])
        self.assertEqual(codex_typed(capture), "")

    def test_what_is_drawn_faint_stays_faint_in_the_pane_after_a_divider(self) -> None:
        # The faint run starts before the divider and goes on after it.
        left, right = screen_text.split_row("ab \x1b[2m\u2502 placeholder\x1b[0m typed", [3])
        self.assertEqual((screen_text.visible(left), screen_text.visible(right)), ("ab ", " typed"))


class CodexQuestionTest(unittest.TestCase):
    def test_approving_a_command(self) -> None:
        question = "  Would you like to run the following command?"
        capture = f"{question}\n{CODEX} 1. Yes, proceed (y)\n  Press enter to confirm or esc to cancel\n"
        self.assertTrue(CODEX_SCREEN.question(capture))

    def test_trusting_a_folder(self) -> None:
        capture = (
            f"  Trust this folder?\n{CODEX} 1. Trust and continue\n  2. Quit\n\n  enter continue · esc quit\n"
        )
        self.assertTrue(CODEX_SCREEN.question(capture))

    def test_the_real_trust_screen_of_0_174(self) -> None:
        # Recorded by the live suite's adopt-facts part, as a plain capture (what `question` reads);
        # the `.ansi` beside it is the same screen as `capture-pane -e` gives it.
        self.assertTrue(CODEX_SCREEN.question((CODEX_SCREENS / "trust-0.174.0.txt").read_text()))

    def test_the_trust_screen_has_no_box_and_its_option_is_no_typed_text(self) -> None:
        # The chosen option is drawn behind the input line's mark; with `capture-pane -e` only its reverse
        # video tells it apart, so the question decides, as it does on the plain capture.
        for name in ("trust-0.174.0.ansi", "trust-0.174.0.txt"):
            self.assertIsNone(codex_typed((CODEX_SCREENS / name).read_text()), name)

    def test_the_real_approval_question_of_0_174(self) -> None:
        # Recorded by the live suite's adopt-facts part: the question, and no typed text behind it.
        self.assertTrue(CODEX_SCREEN.question((CODEX_SCREENS / "question-0.174.0.txt").read_text()))
        for name in ("question-0.174.0.ansi", "question-0.174.0.txt"):
            self.assertIsNone(codex_typed((CODEX_SCREENS / name).read_text()), name)

    def test_a_conversation_open_in_another_app_is_a_question_with_no_box(self) -> None:
        # Recorded by the live suite's adopt-facts part: a second writer's lock screen, whose keys are r, f
        # and q. Its plain capture still shows an earlier prompt behind the input mark; send types nothing.
        for name in ("open-elsewhere-0.174.0.ansi", "open-elsewhere-0.174.0.txt"):
            screen = (CODEX_SCREENS / name).read_text()
            self.assertTrue(CODEX_SCREEN.question(screen), name)
            self.assertIsNone(codex_typed(screen), name)

    def test_a_normal_screen_is_not_one(self) -> None:
        self.assertFalse(CODEX_SCREEN.question(f"• OK\n\n{CODEX} Ask Codex to do anything\n{CODEX_STATUS}"))

    def test_only_the_bottom_of_the_screen_counts(self) -> None:
        said = "• Codex said: Press enter to confirm\n" + "• more\n" * 8
        self.assertFalse(CODEX_SCREEN.question(said))


class ForegroundRunsTest(unittest.TestCase):
    def test_each_run_with_its_foreground(self) -> None:
        line = "\x1b[38;2;1;2;3m> \x1b[39mtyped \x1b[38;5;246mgrey\x1b[0m \x1b[1;32mgreen\x1b[90mdark"
        runs = [((38, 2, 1, 2, 3), "> "), ((), "typed "), ((38, 5, 246), "grey"), ((32,), "green")]
        self.assertEqual(screen_text.foreground_runs(line), [*runs, ((90,), "dark")])

    def test_spaces_and_bold_keep_the_colour_and_are_no_run(self) -> None:
        line = "\x1b[38;2;9;9;9m   \x1b[1mbold\x1b[22m  \x1b[0m   "
        self.assertEqual(screen_text.foreground_runs(line), [((38, 2, 9, 9, 9), "bold")])

    def test_an_unreadable_extended_colour_keeps_the_last(self) -> None:
        runs = screen_text.foreground_runs("\x1b[31mred\x1b[38mstill")
        self.assertEqual(runs, [((31,), "red"), ((31,), "still")])


class MainTest(unittest.TestCase):
    def run_main(self, command: str, capture: str, *harness: str) -> tuple[int, str]:
        out = io.StringIO()
        argv = ["pane_input.py", command, *(["--harness", harness[0]] if harness else [])]
        with unittest.mock.patch("sys.stdin", io.StringIO(capture)), unittest.mock.patch("sys.stdout", out):
            code = pane_input.main(argv)
        return code, out.getvalue()

    def test_question_exit_codes(self) -> None:
        self.assertEqual(self.run_main("question", "  enter continue · esc quit\n")[0], 0)
        self.assertEqual(self.run_main("question", "• OK\n")[0], pane_input.EXIT_TYPED)

    def test_question_with_harness_reads_only_that_agent(self) -> None:
        question = "  enter continue · esc quit\n"
        self.assertEqual(self.run_main("question", question, "codex")[0], 0)
        self.assertEqual(self.run_main("question", question, "claude")[0], pane_input.EXIT_TYPED)

    def test_claudes_queued_messages_hint_is_no_typed_text(self) -> None:
        # Drawn as plain text, as it reached send's log ("its input line holds unsent text (Press up ...)").
        for line in (f"{MARK} {HINT}", f"{MARK}{NBSP}{HINT}   "):
            for harness in (("claude",), ()):
                with self.subTest(line=line, harness=harness):
                    found = self.run_main("typed", screen(line), *harness)
                    self.assertEqual(found, (pane_input.EXIT_QUEUED, ""))

    def test_text_i_typed_is_typed_text_with_the_hints_words_in_it_too(self) -> None:
        for box in (["fix the build"], [f"why does it say {HINT}"], [f"{HINT}?"], [HINT, "  and more"]):
            with self.subTest(box=box):
                code, typed = self.run_main("typed", screen(f"{MARK} {box[0]}", *box[1:]), "claude")
                self.assertEqual((code, typed), (pane_input.EXIT_TYPED, "\n".join(box) + "\n"))

    def test_another_agents_box_holding_the_hints_words_is_typed_text(self) -> None:
        capture = f"{CODEX} {HINT}\n{CODEX_STATUS}"
        self.assertEqual(self.run_main("typed", capture, "codex")[0], pane_input.EXIT_TYPED)

    def test_typed_without_harness_finds_either_box(self) -> None:
        self.assertEqual(self.run_main("typed", screen(f"{MARK} hi")), (pane_input.EXIT_TYPED, "hi\n"))
        codex = f"{CODEX} half typed words\n{CODEX_STATUS}"
        self.assertEqual(self.run_main("typed", codex), (pane_input.EXIT_TYPED, "half typed words\n"))

    def test_typed_with_harness_reads_only_that_agent(self) -> None:
        codex = f"{CODEX} half typed words\n{CODEX_STATUS}"
        self.assertEqual(
            self.run_main("typed", codex, "codex"), (pane_input.EXIT_TYPED, "half typed words\n")
        )
        self.assertEqual(self.run_main("typed", codex, "claude")[0], pane_input.EXIT_NO_BOX)

    def test_typed_says_why_when_another_pane_may_have_the_keys(self) -> None:
        capture = beside(CONVERSATION, FOCUSED, 60)
        self.assertEqual(
            self.run_main("typed", capture, "codex"),
            (pane_input.EXIT_ELSEWHERE, codex_state.KEYS_ELSEWHERE + "\n"),
        )
        self.assertEqual(self.run_main("typed", capture)[0], pane_input.EXIT_ELSEWHERE)
        self.assertEqual(self.run_main("typed", beside(CONVERSATION, SIDEBAR, 60), "codex"), (0, "\n"))

    def test_rejected_with_harness(self) -> None:
        capture = "Unknown command: /x\n"
        self.assertEqual(self.run_main("rejected", capture, "claude"), (0, capture))
        self.assertEqual(self.run_main("rejected", capture, "codex"), (0, "\n"))

    def test_exit_codes(self) -> None:
        self.assertEqual(self.run_main("typed", screen(f"{MARK} "))[0], pane_input.EXIT_EMPTY)
        self.assertEqual(self.run_main("typed", screen(f"{MARK} hi")), (pane_input.EXIT_TYPED, "hi\n"))
        self.assertEqual(self.run_main("typed", "plain shell\n")[0], pane_input.EXIT_NO_BOX)
        self.assertEqual(self.run_main("rejected", "Unknown command: /x\n"), (0, "Unknown command: /x\n"))

    def test_usage(self) -> None:
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(self.run_main("nope", "")[0], 2)

    def test_an_unknown_agent_is_a_usage_error_naming_the_known_ones(self) -> None:
        err = io.StringIO()
        with unittest.mock.patch("sys.stderr", err):
            self.assertEqual(self.run_main("typed", "", "gemini")[0], 2)
        self.assertEqual(err.getvalue(), "no agent 'gemini': bosun knows claude, codex, agy\n")


if __name__ == "__main__":
    unittest.main()
