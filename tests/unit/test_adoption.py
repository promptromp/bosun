"""lib/adoption.py: the record of the conversations `bosun adopt` handed a window, and its first start's
adoption prompt, cleared once a turn has ended in it (or, for an agent that reports no turns, once handed)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import adoption
import agent_state
from adoption import Adoption


def adopted(name: str = "acme-api", harness: str = "codex", greet: bool = True) -> Adoption:
    return Adoption(name, name, harness, "01a1-0000", "/work/acme-api", "2026-12-06T10:00:00+00:00", greet)


class RecordTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name) / "state"

    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = adoption.main(list(argv))
        return status, out.getvalue()

    def test_nothing_on_record_reads_as_none(self) -> None:
        self.assertEqual(adoption.read(self.state), {})
        self.assertFalse(adoption.greeted(self.state, "acme-api"))
        self.assertFalse(self.state.exists())  # a turn's end of a window never adopted writes nothing
        self.assertEqual(self.run_main("state", "--state-dir", str(self.state), "acme-api"), (3, ""))

    def test_put_find_and_drop(self) -> None:
        listed = {"name": "acme-api", "dir": "~/work/acme-api", "harness": "codex"}
        adoption.put(self.state, Adoption(**{**adopted().__dict__, "listed": listed}))
        adoption.put(self.state, adopted("acme-web", "claude"))
        self.assertEqual(
            adoption.find(self.state, "acme-api"), Adoption(**{**adopted().__dict__, "listed": listed})
        )
        status, out = self.run_main("state", "--state-dir", str(self.state), "acme-api")
        self.assertEqual((status, out), (0, "greet\tcodex\t01a1-0000\tacme-api\n"))
        self.assertEqual(adoption.drop(self.state, "acme-web"), adopted("acme-web", "claude"))
        self.assertIsNone(adoption.drop(self.state, "acme-web"))
        _, out = self.run_main("list", "--state-dir", str(self.state))
        self.assertEqual(out, "acme-api\tacme-api\tcodex\t01a1-0000\t/work/acme-api\tgreet\n")

    def test_a_garbled_file_or_entry_reads_as_none(self) -> None:
        self.state.mkdir()
        adoption.path(self.state).write_text("{not json")
        self.assertEqual(adoption.read(self.state), {})
        adoption.path(self.state).write_text(
            json.dumps({"a": {"window": "a"}, "b": [], "c": adopted("c").as_json()})
        )
        self.assertEqual(list(adoption.read(self.state)), ["c"])

    def test_a_turn_s_end_greets_only_its_own_conversation(self) -> None:
        adoption.put(self.state, adopted())
        self.assertFalse(adoption.greeted(self.state, "acme-api", "another-id"))
        self.assertTrue(adoption.greeted(self.state, "acme-api", "01a1-0000"))
        self.assertFalse(adoption.greeted(self.state, "acme-api", "01a1-0000"))  # once
        found = adoption.find(self.state, "acme-api")
        self.assertFalse(found.greet if found else True)

    def test_handed_greets_only_for_an_agent_that_reports_no_turns(self) -> None:
        reports = [name for name, agent in agent_state.AGENTS.items() if agent.PROFILE.turn_end is not None]
        silent = [name for name, agent in agent_state.AGENTS.items() if agent.PROFILE.turn_end is None]
        self.assertTrue(reports and silent)
        adoption.put(self.state, adopted("one", reports[0]))
        adoption.put(self.state, adopted("two", silent[0]))
        self.assertFalse(adoption.handed(self.state, "one"))
        self.assertTrue(adoption.handed(self.state, "two"))
        self.assertEqual(self.run_main("handed", "--state-dir", str(self.state), "one")[0], 0)
        self.assertEqual([a.greet for a in adoption.read(self.state).values()], [True, False])

    def test_the_prompt_names_the_window_and_asks_for_nothing_earlier(self) -> None:
        status, out = self.run_main("prompt", "acme-api")
        self.assertEqual(status, 0)
        self.assertIn("acme-api", out)
        self.assertIn("nothing from earlier", out)


if __name__ == "__main__":
    unittest.main()
