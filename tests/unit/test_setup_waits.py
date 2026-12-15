"""lib/setup_waits.py: what the morning's setup waits for you on, from its record."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import setup_waits


NOW = datetime(2026, 12, 14, 12, 14, 0)  # local and naive


def stamp(moment: datetime) -> str:
    return str(int(moment.timestamp()))


class ParseTest(unittest.TestCase):
    def test_the_last_line_is_what_waits_now(self) -> None:
        first, last = stamp(NOW + timedelta(minutes=1)), stamp(NOW + timedelta(minutes=4))
        text = f"{first}\tgcloud sign-in\n{last}\tthe AWS SSO login\n"
        wait = setup_waits.parse(text, NOW)
        self.assertEqual(wait, setup_waits.SetupWait("the AWS SSO login", NOW + timedelta(minutes=4)))

    def test_an_empty_record_is_nothing(self) -> None:
        self.assertIsNone(setup_waits.parse("", NOW))
        self.assertIsNone(setup_waits.parse("\n\n", NOW))

    def test_a_line_past_its_time_is_nothing(self) -> None:
        self.assertIsNone(setup_waits.parse(f"{stamp(NOW - timedelta(seconds=1))}\tthe AWS SSO login\n", NOW))
        self.assertIsNone(setup_waits.parse(f"{stamp(NOW)}\tthe AWS SSO login\n", NOW))

    def test_a_garbled_line_is_nothing(self) -> None:
        for text in (
            "soon\tthe AWS SSO login\n",
            f"{stamp(NOW + timedelta(minutes=4))}\t \n",
            "no tab at all\n",
        ):
            with self.subTest(text=text):
                self.assertIsNone(setup_waits.parse(text, NOW))

    def test_as_json_has_the_end_with_its_offset(self) -> None:
        out = setup_waits.SetupWait("the AWS SSO login", NOW + timedelta(minutes=4)).as_json()
        self.assertEqual(out["what"], "the AWS SSO login")
        self.assertEqual(
            datetime.fromisoformat(out["until"]).astimezone().replace(tzinfo=None), NOW + timedelta(minutes=4)
        )


class ReadTest(unittest.TestCase):
    def test_read_finds_the_sessions_record(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            self.assertIsNone(setup_waits.read(state, "bosun", NOW))
            setup_waits.file_of(state, "bosun").write_text(
                f"{stamp(NOW + timedelta(minutes=4))}\tthe AWS SSO login\n"
            )
            self.assertEqual(
                setup_waits.read(state, "bosun", NOW),
                setup_waits.SetupWait("the AWS SSO login", NOW + timedelta(minutes=4)),
            )
            self.assertIsNone(setup_waits.read(state, "other", NOW))


if __name__ == "__main__":
    unittest.main()
