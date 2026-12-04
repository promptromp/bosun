"""phone/Config/Base.xcconfig: every identifier of the phone app derives from BUNDLE_PREFIX, which
tools/phone_identity.py writes into Config/Publisher.xcconfig, and project.yml reads Base.xcconfig."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "phone" / "Config" / "Base.xcconfig"
PROJECT = ROOT / "phone" / "project.yml"
PINS = (ROOT / "app" / "Package.resolved", ROOT / "phone" / "Package.resolved")
REFERENCE = re.compile(r"\$\((\w+)\)")


def settings(text: str) -> dict[str, str]:
    """The `KEY = value` lines, comments and includes skipped."""
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if sep:
            found[key.strip()] = value.strip()
    return found


def resolve(values: dict[str, str], key: str, depth: int = 0) -> str:
    if depth > 10:
        raise AssertionError(f"{key} refers to itself")
    return REFERENCE.sub(lambda m: resolve(values, m.group(1), depth + 1), values[key])


def config_files(text: str) -> dict[str, str]:
    """project.yml's top-level `configFiles:` mapping, read by lines (no YAML parser here)."""
    found: dict[str, str] = {}
    inside = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            inside = line.rstrip() == "configFiles:"
            continue
        if inside:
            key, _, value = line.strip().partition(":")
            found[key.strip()] = value.strip()
    return found


class PhoneConfigTest(unittest.TestCase):
    def test_every_id_comes_from_the_prefix(self) -> None:
        values = {**settings(BASE.read_text()), "BUNDLE_PREFIX": "com.example.bosun"}
        expected = {
            "PHONE_BUNDLE_ID": "com.example.bosun.phone",
            "NOTIFY_BUNDLE_ID": "com.example.bosun.phone.notify",
            "INTENTS_BUNDLE_ID": "com.example.bosun.phone.intents",
            "RELAY_BUNDLE_ID": "com.example.bosun.probe",
            "CLOUDKIT_CONTAINER": "iCloud.com.example.bosun.poc",
            "APP_GROUP": "group.com.example.bosun.phone",
            "CLOUDKIT_ENV": "Production",
            "MARKETING_VERSION": "0.1",
        }
        self.assertEqual({key: resolve(values, key) for key in expected}, expected)

    def test_the_derived_ids_come_from_the_phone_id(self) -> None:
        """project.yml spells the activity and UI test ids as $(PHONE_BUNDLE_ID) plus a suffix."""
        text = PROJECT.read_text()
        ids = set(re.findall(r'PRODUCT_BUNDLE_IDENTIFIER: "([^"]+)"', text))
        self.assertIn("$(PHONE_BUNDLE_ID).activity", ids)
        self.assertIn("$(PHONE_BUNDLE_ID).uitests", ids)
        values = {**settings(BASE.read_text()), "BUNDLE_PREFIX": "com.example.bosun"}
        derived = [i for i in sorted(ids) if "PHONE_BUNDLE_ID" in i]
        self.assertEqual(
            {i: REFERENCE.sub(lambda m: resolve(values, m.group(1)), i) for i in derived},
            {
                "$(PHONE_BUNDLE_ID).activity": "com.example.bosun.phone.activity",
                "$(PHONE_BUNDLE_ID).uitests": "com.example.bosun.phone.uitests",
                "$(PHONE_BUNDLE_ID)": "com.example.bosun.phone",
            },
        )

    def test_swiftlint_plugins_pin_matches_the_apps(self) -> None:
        def pin(path: Path) -> dict[str, str]:
            pins = json.loads(path.read_text())["pins"]
            (found,) = [p for p in pins if p["identity"] == "swiftlintplugins"]
            return {"version": found["state"]["version"], "revision": found["state"]["revision"]}

        self.assertEqual(pin(PINS[0]), pin(PINS[1]))

    def test_the_includes_come_in_order(self) -> None:
        lines = [line.strip() for line in BASE.read_text().splitlines() if line.strip()]
        includes = [line for line in lines if line.startswith("#include")]
        self.assertIn('"Publisher.xcconfig"', includes[0])
        self.assertEqual(lines[-1], '#include? "Local.xcconfig"')

    def test_the_project_reads_base(self) -> None:
        files = config_files(PROJECT.read_text())
        self.assertEqual(files, {"Debug": "Config/Base.xcconfig", "Release": "Config/Base.xcconfig"})


if __name__ == "__main__":
    unittest.main()
