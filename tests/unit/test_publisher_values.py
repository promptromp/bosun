"""The publisher's bundle id and Team ID live in app/publisher.json and nowhere else in the repository."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PUBLISHER = "app/publisher.json"


class PublisherValuesTest(unittest.TestCase):
    def test_no_tracked_file_but_the_publisher_names_its_ids(self) -> None:
        values = json.loads((ROOT / PUBLISHER).read_text())
        needles = [values[key].encode() for key in ("bundle_id", "team_id")]
        listing = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True, stdin=subprocess.DEVNULL
        ).stdout
        offenders = []
        for name in listing.decode().split("\0"):
            path = ROOT / name
            if not name or name == PUBLISHER or not path.is_file() or path.is_symlink():
                continue
            data = path.read_bytes()
            if any(needle in data for needle in needles):
                offenders.append(name)
        self.assertEqual(offenders, [], "these files name the publisher's ids (values not shown)")


if __name__ == "__main__":
    unittest.main()
