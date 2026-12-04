"""lib/phone_relay.py: `bosun phone relay`'s checks of the relay's bundle, its placing, the deployment id
written once, and its status; and the launchd job's plist as lib/common.sh renders it
(templates/launchd-relay.plist). Every tool is a fake behind the one runner: nothing here reaches codesign,
launchctl or a real relay."""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import subprocess
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from unittest import mock

import phone_relay
from app_install import Run
from app_release import Publisher


ROOT = Path(__file__).resolve().parents[2]


TEAM = "ABCDE12345"  # a made-up Team ID  # pragma: allowlist secret gitleaks:allow
PUBLISHER = Publisher("ai.example.bosun", TEAM, "acme/bosun")
RELAY_ID = "ai.example.bosun.probe"


def write_relay(bundle: Path, bundle_id: str = RELAY_ID, executable: str = "BosunRelay") -> None:
    """A relay bundle as phone/build.sh makes one, as far as bosun reads it: Info.plist and the executable."""
    (bundle / "Contents" / "MacOS").mkdir(parents=True)
    info = {"CFBundleIdentifier": bundle_id, "CFBundleExecutable": executable}
    (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    program = bundle / "Contents" / "MacOS" / executable
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)


class FakeTools:
    """codesign: verifies unless <broken>; meets a -R requirement only while <developer_id>. The relay's
    `status --json` prints <status> (None: it fails). Every call is kept."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.broken = False
        self.developer_id = True
        self.status: str | None = json.dumps({"contract": 1, "running": True, "health": "ok"})

    def __call__(self, argv: Sequence[str]) -> Run:
        self.calls.append(list(argv))
        if argv[0] == "codesign":
            if self.broken:
                return Run(1, "", f"{argv[-1]}: a sealed resource is missing or invalid")
            meets = "-R" not in argv or self.developer_id
            return Run(0) if meets else Run(3, "", "test-requirement: code failed to satisfy")
        if argv[0] == "launchctl":
            return Run(113, "", "Could not find service")
        if self.status is None:
            return Run(2, "", "BosunRelay: unknown command status")
        return Run(0, self.status)


class World(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.config = self.home / "config"
        self.config.mkdir()
        (self.config / "bosun.env").write_text('BOSUN_START_TIME="09:00"\n')
        self.placed = self.home / ".local" / "share" / "bosun-relay" / "BosunRelay.app"
        self.built = self.home / "build" / "BosunRelay.app"
        write_relay(self.built)
        self.tools = FakeTools()
        self.env = {"BOSUN_CONFIG_DIR": str(self.config), "BOSUN_DEPLOYMENT": ""}

    def on(self, bundle: Path | None, env: dict[str, str] | None = None) -> phone_relay.Placed:
        return phone_relay.on(
            bundle, self.placed, env or self.env, self.tools, publisher=PUBLISHER, host=lambda: "Acme-Laptop"
        )


class OnTest(World):
    def test_on_places_a_checked_bundle(self) -> None:
        placed = self.on(self.built)
        self.assertTrue((self.placed / "Contents" / "MacOS" / "BosunRelay").is_file())
        self.assertEqual(placed.bundle, self.placed)
        self.assertIn(["codesign", "--verify", "--deep", "--strict", str(self.built)], self.tools.calls)

    def test_on_refuses_a_wrong_bundle_id(self) -> None:
        other = self.home / "other" / "BosunRelay.app"
        write_relay(other, "ai.example.bosun")
        with self.assertRaises(phone_relay.RelayError) as refused:
            self.on(other)
        self.assertIn(RELAY_ID, str(refused.exception))
        self.assertFalse(self.placed.exists())

    def test_on_refuses_a_bundle_without_its_executable_or_a_broken_signature(self) -> None:
        (self.built / "Contents" / "MacOS" / "BosunRelay").unlink()
        with self.assertRaises(phone_relay.RelayError) as refused:
            self.on(self.built)
        self.assertIn("BosunRelay", str(refused.exception))
        write_relay(self.home / "b2" / "BosunRelay.app")
        self.tools.broken = True
        with self.assertRaises(phone_relay.RelayError) as refused:
            self.on(self.home / "b2" / "BosunRelay.app")
        self.assertIn("does not verify", str(refused.exception))
        self.assertFalse(self.placed.exists())

    def test_a_placed_copy_that_does_not_verify_is_removed_and_the_one_before_put_back(self) -> None:
        self.on(self.built)
        (self.placed / "Contents" / "v1").write_text("the relay placed before")
        newer = self.home / "newer" / "BosunRelay.app"
        write_relay(newer)
        placed = str(self.placed)
        real = self.tools.__call__

        def copy_breaks(argv: Sequence[str]) -> Run:
            if argv[0] == "codesign" and argv[-1] == placed:
                self.tools.calls.append(list(argv))
                return Run(1, "", f"{placed}: a sealed resource is missing or invalid")
            return real(argv)

        with self.assertRaises(phone_relay.RelayError) as refused:
            phone_relay.on(newer, self.placed, self.env, copy_breaks, publisher=PUBLISHER, host=lambda: "x")
        self.assertIn("the relay there before stays", str(refused.exception))
        self.assertEqual((self.placed / "Contents" / "v1").read_text(), "the relay placed before")
        self.assertEqual(sorted(p.name for p in self.placed.parent.iterdir()), ["BosunRelay.app"])
        self.assertIn(["codesign", "--verify", "--deep", "--strict", placed], self.tools.calls)

    def test_a_first_copy_that_does_not_verify_leaves_nothing_placed(self) -> None:
        placed = str(self.placed)
        real = self.tools.__call__

        def copy_breaks(argv: Sequence[str]) -> Run:
            return Run(1, "", "broken") if argv[0] == "codesign" and argv[-1] == placed else real(argv)

        with self.assertRaises(phone_relay.RelayError):
            phone_relay.on(
                self.built, self.placed, self.env, copy_breaks, publisher=PUBLISHER, host=lambda: "x"
            )
        self.assertEqual(list(self.placed.parent.iterdir()), [])

    def test_on_warns_on_ad_hoc(self) -> None:
        self.tools.developer_id = False
        placed = self.on(self.built)
        [warning] = placed.warnings
        self.assertIn(f"Developer ID ({TEAM})", warning)
        self.assertTrue(self.placed.is_dir())
        [checked] = [call for call in self.tools.calls if "-R" in call]
        self.assertIn(f'identifier "{RELAY_ID}"', checked[checked.index("-R") + 1])

    def test_on_writes_deployment_once(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            placed = self.on(self.built)
        self.assertEqual(placed.deployment, "acme-laptop")
        text = (self.config / "bosun.env").read_text()
        self.assertIn('BOSUN_DEPLOYMENT="acme-laptop"', text)
        self.assertIn('BOSUN_START_TIME="09:00"', text)
        again = self.on(None, {**self.env, "BOSUN_DEPLOYMENT": "acme-laptop"})
        self.assertIsNone(again.deployment)
        self.assertEqual((self.config / "bosun.env").read_text(), text)

    def test_on_replaces_an_empty_deployment_line(self) -> None:
        """BOSUN_DEPLOYMENT="" in bosun.env is unset: `on` writes the id in its place, one line of it."""
        path = self.config / "bosun.env"
        path.write_text('BOSUN_START_TIME="09:00"\nBOSUN_DEPLOYMENT=""\n')
        with contextlib.redirect_stdout(io.StringIO()):
            placed = self.on(self.built, {**self.env, "BOSUN_DEPLOYMENT": ""})
        self.assertEqual(placed.deployment, "acme-laptop")
        lines = [line for line in path.read_text().splitlines() if line.startswith("BOSUN_DEPLOYMENT=")]
        self.assertEqual(lines, ['BOSUN_DEPLOYMENT="acme-laptop"'])

    def test_on_without_bundle_uses_the_placed_one_or_refuses(self) -> None:
        with self.assertRaises(phone_relay.RelayError) as refused:
            self.on(None)
        self.assertIn("--bundle", str(refused.exception))
        self.tools.calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            self.on(self.built)
        marker = self.placed / "Contents" / "kept"
        marker.write_text("the placed one")
        self.on(None, {**self.env, "BOSUN_DEPLOYMENT": "acme"})
        self.assertEqual(marker.read_text(), "the placed one")  # checked where it is, never copied again
        self.assertIn(["codesign", "--verify", "--deep", "--strict", str(self.placed)], self.tools.calls)

    def test_a_new_bundle_replaces_the_placed_one_whole(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.on(self.built)
        (self.placed / "Contents" / "old").write_text("from before")
        self.on(self.built, {**self.env, "BOSUN_DEPLOYMENT": "acme"})
        self.assertFalse((self.placed / "Contents" / "old").exists())
        self.assertEqual([p.name for p in self.placed.parent.iterdir()], ["BosunRelay.app"])


class StatusTest(World):
    def status(self) -> dict[str, object]:
        state = self.home / "state" / "relay"
        return phone_relay.status("com.acme.bosun.relay", self.placed, state, self.tools)

    def test_status_passes_the_relay_s_own_through(self) -> None:
        write_relay(self.placed)
        self.tools.status = json.dumps(
            {
                "contract": 1,
                "running": True,
                "health": "throttled",
                "lastGoodPoll": "2026-12-05T08:00:00Z",
                "lastError": "rate limited",
                "pausedUntil": "2026-12-05T08:05:00Z",
                "openAsks": 1,
                "build": "20261204.1521",
            }
        )
        found = self.status()
        relay = found["relay"]
        assert isinstance(relay, dict)
        self.assertEqual(relay["health"], "throttled")
        self.assertEqual(relay["build"], "20261204.1521")
        self.assertEqual(found["loginItem"], "unknown")
        self.assertIsNone(found["relayError"])
        self.assertEqual(found["job"], {"loaded": False, "state": None, "lastExitCode": None})
        [asked] = [call for call in self.tools.calls if call[0] != "launchctl"]
        program = str(self.placed / "Contents" / "MacOS" / "BosunRelay")
        self.assertEqual(asked, [program, "status", "--json", "--state", str(self.home / "state" / "relay")])

    def test_status_never_fails_on_a_relay_without_status(self) -> None:
        for answer in (None, "not json", "[1]"):
            with self.subTest(answer=answer):
                write_relay(self.placed) if not self.placed.exists() else None
                self.tools.status = answer
                found = self.status()
                self.assertIsNone(found["relay"])
                self.assertIn("status --json", str(found["relayError"]))
        self.placed.joinpath("Contents", "Info.plist").unlink()
        self.assertIn("no relay", str(self.status()["relayError"]))

    def test_the_job_s_state_from_launchctl_print(self) -> None:
        printed = "gui/501/x = {\n\tstate = running\n\tlast exit code = 0\n\tjob state = exited\n}\n"
        self.assertEqual(
            phone_relay.job_fields(printed), {"loaded": True, "state": "running", "lastExitCode": "0"}
        )

    def test_status_text_names_the_job_and_the_relay(self) -> None:
        text = phone_relay.status_text(
            {
                "label": "com.acme.bosun.relay",
                "job": {"loaded": True, "state": "running", "lastExitCode": "0"},
                "bundle": str(self.placed),
                "loginItem": "unknown",
                "relay": {"health": "ok", "lastGoodPoll": "2026-12-05T08:00:00Z", "build": "1"},
                "relayError": None,
            }
        )
        self.assertIn("running", text)
        self.assertIn("health: ok", text)
        self.assertIn("Login Items: unknown", text)


class LeftoversTest(World):
    def test_on_sweeps_leftovers_of_a_cut_short_on_by_exact_name_and_dead_pid(self) -> None:
        """`.BosunRelay.app.new-<pid>` and `.old-<pid>` of a pid that is gone are removed before the placing;
        one of a pid that runs (another `on` at work) and any other name stay."""
        folder = self.placed.parent
        folder.mkdir(parents=True)
        dead_new, dead_old = folder / ".BosunRelay.app.new-111", folder / ".BosunRelay.app.old-112"
        running, other = folder / ".BosunRelay.app.new-222", folder / ".BosunRelay.app.new-333x"
        for leftover in (dead_new, dead_old, running, other):
            (leftover / "Contents").mkdir(parents=True)
        swept = phone_relay.sweep_leftovers(self.placed, alive=lambda pid: pid == 222)
        self.assertEqual(sorted(swept), sorted([dead_new, dead_old]))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted([running.name, other.name]))

    def test_place_sweeps_before_it_copies(self) -> None:
        folder = self.placed.parent
        (folder / ".BosunRelay.app.old-999999999").mkdir(parents=True)
        with mock.patch.object(phone_relay, "pid_alive", return_value=False):
            self.on(self.built)
        self.assertEqual([p.name for p in folder.iterdir()], ["BosunRelay.app"])

    def test_pid_alive_is_true_for_this_process_and_false_for_none(self) -> None:
        self.assertTrue(phone_relay.pid_alive(os.getpid()))
        with mock.patch("phone_relay.os.kill", side_effect=ProcessLookupError):
            self.assertFalse(phone_relay.pid_alive(4242))
        with mock.patch("phone_relay.os.kill", side_effect=PermissionError):
            self.assertTrue(phone_relay.pid_alive(1))


class DoctorTest(unittest.TestCase):
    LABEL = "com.acme.bosun.relay"

    def found(self, job: Mapping[str, object], **more: object) -> dict[str, object]:
        base: dict[str, object] = {"label": self.LABEL, "job": job, "bundle": None, "relay": None}
        return {**base, "relayError": "no relay is placed", **more}

    def test_not_installed_and_off(self) -> None:
        off = {"loaded": False}
        self.assertEqual(phone_relay.doctor_line(self.found(off)), ("ok", "relay: not installed"))
        level, line = phone_relay.doctor_line(self.found(off, bundle="/x/BosunRelay.app"))
        self.assertEqual(level, "ok")
        self.assertIn("off", line)

    def test_loaded_but_not_running_is_a_warning(self) -> None:
        job = {"loaded": True, "state": "not running", "lastExitCode": "78"}
        level, line = phone_relay.doctor_line(self.found(job))
        self.assertEqual(level, "warn")
        self.assertIn("loaded but not running (not running, last exit code 78)", line)

    def test_running_names_its_last_good_poll_and_last_error(self) -> None:
        relay = {"health": "ok", "lastGoodPoll": "2026-12-05T09:00:00Z", "lastError": "iCloud: no account"}
        level, line = phone_relay.doctor_line(self.found({"loaded": True, "state": "running"}, relay=relay))
        self.assertEqual(level, "ok")
        self.assertIn("lastGoodPoll 2026-12-05T09:00:00Z", line)
        self.assertIn("lastError iCloud: no account", line)

    def test_a_relay_that_says_nothing_is_its_reason_not_an_error(self) -> None:
        found = self.found(
            {"loaded": True, "state": "running"}, relayError="the relay's status --json failed: x"
        )
        self.assertEqual(
            phone_relay.doctor_line(found),
            ("ok", "relay: running; its own status: the relay's status --json failed: x"),
        )

    def test_a_relay_that_hangs_is_stopped_at_the_time_limit(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            hangs = Path(folder) / "hangs"
            hangs.write_text("#!/bin/sh\nexec sleep 600\n")
            hangs.chmod(0o755)
            done = phone_relay.run_tool([str(hangs), "status", "--json"], seconds=0.2)
        self.assertEqual(done.returncode, 124)
        self.assertIn("did not finish", done.stderr)
        self.assertLessEqual(phone_relay.STATUS_SECONDS, 10)


class CommandTest(World):
    def test_place_prints_the_deployment_and_warns_on_stderr(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        self.tools.developer_id = False
        with (
            mock.patch.dict(os.environ, self.env, clear=False),
            mock.patch.object(phone_relay, "run_tool", self.tools),
            mock.patch.object(phone_relay, "local_host_name", return_value="acme-laptop"),
            mock.patch.object(phone_relay, "read_publisher", return_value=PUBLISHER),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = phone_relay.main(["place", "--to", str(self.placed), "--bundle", str(self.built)])
        self.assertEqual(code, 0)
        self.assertIn("BOSUN_DEPLOYMENT=acme-laptop", out.getvalue())
        self.assertIn("warning:", err.getvalue())

    def test_place_refused_is_exit_1_in_one_line(self) -> None:
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, self.env, clear=False),
            mock.patch.object(phone_relay, "run_tool", self.tools),
            mock.patch.object(phone_relay, "read_publisher", return_value=PUBLISHER),
            contextlib.redirect_stderr(err),
        ):
            code = phone_relay.main(["place", "--to", str(self.placed)])
        self.assertEqual(code, 1)
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)


def rendered_plist(state: Path, deployment: str) -> dict[str, object]:
    """The relay's plist as lib/common.sh renders it, parsed."""
    script = 'source "$1/lib/common.sh"; load_config; render_relay_plist'
    env = {
        **os.environ,
        "HOME": str(state),
        "BOSUN_CONFIG_DIR": str(state / "config"),
        "BOSUN_STATE_DIR": str(state / "state"),
        "BOSUN_LOG_DIR": str(state / "logs"),
        "BOSUN_LAUNCHD_LABEL": "com.acme.bosun",
        "BOSUN_DEPLOYMENT": deployment,
    }
    done = subprocess.run(  # bosun's own shell library, no input
        ["bash", "-c", script, "_", str(ROOT)],
        capture_output=True,
        text=True,
        env=env,
        stdin=subprocess.DEVNULL,
        check=True,
    )
    loaded = plistlib.loads(done.stdout.encode())
    assert isinstance(loaded, dict)
    return loaded


class PlistTest(unittest.TestCase):
    def test_plist_has_the_spec_keys(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            home = Path(scratch)
            job = rendered_plist(home, "acme-laptop")
            label = "com.acme.bosun.relay"
            program = home / ".local" / "share" / "bosun-relay" / "BosunRelay.app" / "Contents" / "MacOS"
            arguments = job["ProgramArguments"]
            assert isinstance(arguments, list)
            self.assertEqual(arguments[0], str(program / "BosunRelay"))
            self.assertEqual(
                arguments[1:],
                [
                    "run",
                    "--bosun",
                    str(ROOT / "bin" / "bosun"),
                    "--state",
                    str(home / "state" / "relay"),
                    "--label",
                    label,
                    "--deployment",
                    "acme-laptop",
                ],
            )
            self.assertEqual(job["Label"], label)
            self.assertIs(job["RunAtLoad"], True)
            self.assertIs(job["KeepAlive"], True)
            self.assertEqual(job["ThrottleInterval"], 10)
            self.assertEqual(job["Umask"], 63)
            self.assertEqual(job["LimitLoadToSessionType"], "Aqua")
            self.assertIs(job["AbandonProcessGroup"], True)
            self.assertEqual(job["AssociatedBundleIdentifiers"], [phone_relay.relay_bundle_id_of(ROOT)])
            self.assertNotIn("ProcessType", job)
            self.assertEqual(job["StandardInPath"], "/dev/null")
            log = str(home / "logs" / "relay.launchd.out")
            self.assertEqual((job["StandardOutPath"], job["StandardErrorPath"]), (log, log))
            environment = job["EnvironmentVariables"]
            assert isinstance(environment, dict)
            self.assertEqual(environment["BOSUN_VIA_RELAY"], "1")
            self.assertEqual(environment["BOSUN_CONFIG_DIR"], str(home / "config"))

    def test_an_unset_deployment_renders_as_the_phone_cleans_it(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            arguments = rendered_plist(Path(scratch), "")["ProgramArguments"]
            assert isinstance(arguments, list)
            self.assertEqual(arguments[-1], "default")


if __name__ == "__main__":
    unittest.main()
