"""lib/init_detect.py: what init reads of the Mac (the Mac's names), over a stand-in for `scutil`."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import init_detect


class MacNamesTest(unittest.TestCase):
    def test_both_names_are_read_with_scutil(self) -> None:
        asked: list[tuple[str, ...]] = []

        def output_of(*command: str) -> str | None:
            asked.append(command)
            return {"ComputerName": "Acme laptop\n", "LocalHostName": "acme-laptop\n"}[command[-1]]

        with mock.patch.object(init_detect, "output_of", output_of):
            self.assertEqual(init_detect.mac_names(), ("Acme laptop", "acme-laptop"))
        self.assertEqual(asked, [("scutil", "--get", "ComputerName"), ("scutil", "--get", "LocalHostName")])

    def test_a_name_it_cannot_read_is_empty(self) -> None:
        with mock.patch.object(init_detect, "output_of", lambda *command: None):
            self.assertEqual(init_detect.mac_names(), ("", ""))


if __name__ == "__main__":
    unittest.main()
