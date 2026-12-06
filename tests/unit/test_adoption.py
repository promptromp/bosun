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
from unittest import mock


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

    def test_nothing_changed_writes_nothing(self) -> None:
        adoption.put(self.state, adopted(greet=False))
        before = adoption.path(self.state).stat()
        self.assertFalse(adoption.greeted(self.state, "acme-api", "01a1-0000"))  # greeted already
        self.assertIsNone(adoption.drop(self.state, "acme-web"))  # none to drop
        adoption.put(self.state, adopted(greet=False))  # the same again
        after = adoption.path(self.state).stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_a_file_that_does_not_parse_is_never_written_over(self) -> None:
        self.state.mkdir()
        adoption.path(self.state).write_text("{not json")
        with self.assertRaises(adoption.Unreadable):
            adoption.put(self.state, adopted())
        with self.assertRaises(adoption.Unreadable):
            adoption.drop(self.state, "acme-api")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertFalse(adoption.greeted(self.state, "acme-api", "01a1-0000"))  # a turn's end goes on
        self.assertIn("adopted.json", err.getvalue())
        self.assertEqual(adoption.path(self.state).read_text(), "{not json")

    def test_an_entry_it_cannot_read_is_kept_as_it_is(self) -> None:
        self.state.mkdir()
        adoption.path(self.state).write_text(json.dumps({"odd": {"window": "odd", "from": "a later bosun"}}))
        adoption.put(self.state, adopted())
        raw = json.loads(adoption.path(self.state).read_text())
        self.assertEqual(raw["odd"], {"window": "odd", "from": "a later bosun"})
        self.assertEqual(list(adoption.read(self.state)), ["acme-api"])

    def test_the_replace_is_flushed_with_its_folder(self) -> None:
        with mock.patch.object(adoption, "_flush") as flush:
            adoption.put(self.state, adopted())
        self.assertEqual(flush.call_count, 2)  # the new file's bytes, then the folder's rename

    def test_a_replaced_entry_is_kept_with_the_adoption(self) -> None:
        replaced = {"entry": {"id": "01a1-9999", "cwd": "/work/acme-api", "prompts": 4}}
        adoption.put(self.state, Adoption(**{**adopted().__dict__, "replaced": replaced}))
        found = adoption.find(self.state, "acme-api")
        self.assertEqual(found.replaced if found else None, replaced)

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
