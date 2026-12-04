"""tools/phone_identity.py: the phone build's identity xcconfig and export options, from a publisher file.
Run on a placeholder publisher; a refusal names the key, never the value."""

from __future__ import annotations

import contextlib
import io
import json
import plistlib
import sys
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import phone_identity


GOOD = {"bundle_id": "com.example.bosun", "team_id": "EXAMPLE123", "releases": "https://example.com/r"}


class PhoneIdentityTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def publisher(self, data: Mapping[str, object], name: str = "publisher.json") -> Path:
        path = self.dir / name
        path.write_text(json.dumps(data))
        return path

    def good(self) -> phone_identity.Publisher:
        return phone_identity.read_publisher(self.publisher(GOOD))

    def test_the_xcconfig_names_the_prefix_and_the_team(self) -> None:
        text = phone_identity.xcconfig_text(self.good())
        self.assertIn("BUNDLE_PREFIX = com.example.bosun\n", text)
        self.assertIn("DEVELOPMENT_TEAM = EXAMPLE123\n", text)
        self.assertTrue(text.splitlines()[0].startswith("// Made by tools/phone_identity.py"))

    def test_a_bad_team_is_refused_by_its_key_not_its_value(self) -> None:
        cases = [({"team_id": "bad"}, "team_id", "bad"), ({"bundle_id": "nodots"}, "bundle_id", "nodots")]
        for change, key, value in cases:
            with self.assertRaises(phone_identity.IdentityError) as caught:
                phone_identity.read_publisher(self.publisher({**GOOD, **change}))
            self.assertIn(key, str(caught.exception))
            self.assertNotIn(value, str(caught.exception))
        for key in ("bundle_id", "team_id"):
            data = {k: v for k, v in GOOD.items() if k != key}
            with self.assertRaises(phone_identity.IdentityError) as caught:
                phone_identity.read_publisher(self.publisher(data))
            self.assertIn(key, str(caught.exception))

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = phone_identity.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_a_refusal_writes_nothing_and_keeps_the_last_good_file(self) -> None:
        bad = self.publisher({**GOOD, "team_id": "bad"}, "bad.json")
        out = self.dir / "Publisher.xcconfig"
        code, _, err = self.run_main(["xcconfig", "--out", str(out), "--publisher", str(bad)])
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertFalse(out.exists())
        out.write_text("old")
        code, _, _ = self.run_main(["xcconfig", "--out", str(out), "--publisher", str(bad)])
        self.assertEqual(code, 2)
        self.assertEqual(out.read_text(), "old")

    def developer_id_plist(self) -> dict[str, object]:
        text = phone_identity.export_options_text(self.good(), "developer-id", "a profile")
        options: dict[str, object] = plistlib.loads(text.encode())
        return options

    def test_export_options_are_a_plist_with_the_team(self) -> None:
        store = plistlib.loads(phone_identity.export_options_text(self.good(), "app-store-connect").encode())
        self.assertEqual(store["method"], "app-store-connect")
        self.assertEqual(store["destination"], "export")
        self.assertEqual(store["teamID"], "EXAMPLE123")
        self.assertEqual(store["signingStyle"], "automatic")
        self.assertIs(store["manageAppVersionAndBuildNumber"], False)
        self.assertIs(store["uploadSymbols"], True)
        direct = self.developer_id_plist()
        self.assertEqual(direct["method"], "developer-id")
        self.assertNotIn("uploadSymbols", direct)

    def test_developer_id_export_is_manual_with_the_named_profile(self) -> None:
        direct = self.developer_id_plist()
        self.assertEqual(direct["signingStyle"], "manual")
        self.assertEqual(direct["signingCertificate"], "Developer ID Application")
        self.assertEqual(direct["provisioningProfiles"], {"com.example.bosun.probe": "a profile"})
        self.assertEqual(direct["teamID"], "EXAMPLE123")

    def test_developer_id_needs_a_profile(self) -> None:
        out = self.dir / "ExportOptions.plist"
        publisher = str(self.publisher(GOOD))
        argv = ["export-options", "--method", "developer-id", "--out", str(out), "--publisher", publisher]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            phone_identity.main(argv)
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(out.exists())
        code, _, _ = self.run_main([*argv, "--profile", "a profile"])
        self.assertEqual(code, 0)
        self.assertTrue(out.exists())

    def test_app_store_connect_is_unchanged(self) -> None:
        store = plistlib.loads(phone_identity.export_options_text(self.good(), "app-store-connect").encode())
        self.assertEqual(store["signingStyle"], "automatic")
        self.assertNotIn("signingCertificate", store)
        self.assertNotIn("provisioningProfiles", store)
        argv = ["export-options", "--method", "app-store-connect", "--out", str(self.dir / "o.plist")]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            phone_identity.main([*argv, "--profile", "a profile"])
        self.assertEqual(caught.exception.code, 2)

    def test_the_cli_writes_the_file_and_prints_nothing(self) -> None:
        publisher = self.publisher(GOOD)
        out = self.dir / "Publisher.xcconfig"
        code, stdout, stderr = self.run_main(["xcconfig", "--out", str(out), "--publisher", str(publisher)])
        self.assertEqual((code, stdout, stderr), (0, "", ""))
        self.assertEqual(out.read_text(), phone_identity.xcconfig_text(self.good()))


if __name__ == "__main__":
    unittest.main()
