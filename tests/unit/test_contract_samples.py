"""tools/contract_samples.py: the JSON the menu bar app's Swift tests decode, written from part 1's own pure
functions (and quit's run over fake ports), so a change to what `bosun status --json` and the rest print
fails here until the fixtures under app/ are written again (`uv run python tools/contract_samples.py`).
Fictional data: acme's invoice exporter."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import contract_samples as cs
import quit_live
import update
import update_plan


ROOT = Path(__file__).resolve().parents[2]
SAMPLES = cs.samples()


def names(prefix: str) -> list[str]:
    return sorted(name for name in SAMPLES if name.startswith(prefix))


class FixturesAreTrueTest(unittest.TestCase):
    def test_the_committed_fixtures_are_what_the_tool_writes(self) -> None:
        on_disk = {path.stem: path.read_text() for path in cs.FIXTURES.glob("*.json")}
        written = {name: cs.render(value) for name, value in SAMPLES.items()}
        self.assertEqual(
            sorted(on_disk),
            sorted(written),
            "fixtures and the tool disagree on the files: run `uv run python tools/contract_samples.py`",
        )
        for name, text in written.items():
            with self.subTest(name=name):
                self.assertEqual(on_disk[name], text, f"{name}.json is stale: write the fixtures again")

    def test_main_writes_every_fixture_and_removes_one_that_is_no_longer_made(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "gone.json").write_text("{}")
            cs.write(folder)
            self.assertEqual(sorted(p.stem for p in folder.glob("*.json")), sorted(SAMPLES))
            self.assertEqual(json.loads((folder / "status-ok.json").read_text())["level"], "ok")

    def test_the_fixtures_are_written_the_same_in_any_time_zone(self) -> None:
        import os
        import time

        before = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "Pacific/Auckland"
            time.tzset()
            elsewhere = {name: cs.render(value) for name, value in cs.samples().items()}
        finally:
            if before is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = before
            time.tzset()
        self.assertEqual(elsewhere, {name: cs.render(value) for name, value in SAMPLES.items()})


class WhatTheAppReadsTest(unittest.TestCase):
    def test_every_object_but_the_updates_plan_carries_contract_1(self) -> None:
        for name, value in SAMPLES.items():
            if name.startswith(("update-plan", "update-treatments", "exits")):
                continue
            with self.subTest(name=name):
                self.assertEqual(value["contract"], 1)

    def test_status_has_each_level_and_the_three_stops_the_menu_tells_apart(self) -> None:
        levels = {name: SAMPLES[name]["level"] for name in names("status-")}
        self.assertEqual(
            levels,
            {
                "status-agent-exited": "ok",
                "status-attention": "error",
                "status-error": "error",
                "status-error-over": "error",
                "status-ok": "ok",
                "status-quit-unfinished": "error",
                "status-resting": "ok",
                "status-running-error": "error",
                "status-running-outside-hours": "ok",
                "status-sign-in-waits": "ok",
                "status-starting-outside-hours": "ok",
                "status-stopped": "stopped",
                "status-update-done": "ok",
                "status-update-failed": "ok",
                "status-update-handed-over": "ok",
                "status-update-running": "ok",
                "status-warning": "warning",
                "status-windows-unreadable": "error",
            },
        )
        self.assertTrue(SAMPLES["status-stopped"]["stopped"]["morning_paused"])
        self.assertIn("did not finish", SAMPLES["status-quit-unfinished"]["sentence"])
        self.assertIn("Resting outside your hours until Wed 08:00", SAMPLES["status-resting"]["sentence"])
        self.assertEqual(SAMPLES["status-update-running"]["update"]["state"], "running")

    def test_status_names_a_sign_in_that_waits_for_you_as_a_field_and_a_detail_line(self) -> None:
        sample = SAMPLES["status-sign-in-waits"]
        self.assertIn("the AWS SSO login for SSO session acme", sample["setup_waits"]["what"])
        self.assertTrue(
            any(line.startswith("Setup waits for you: the AWS SSO login") for line in sample["detail"])
        )
        self.assertIsNone(SAMPLES["status-ok"]["setup_waits"])

    def test_status_tells_the_record_the_last_update_left(self) -> None:
        self.assertIsNone(SAMPLES["status-ok"]["update"]["last"])
        for name, step in (("status-update-done", "done"), ("status-update-failed", "restored")):
            with self.subTest(name=name):
                update = SAMPLES[name]["update"]
                self.assertEqual((update["state"], update["last"]["step"]), ("none", step))
                self.assertEqual(update["last"]["started_at"], "2026-11-11T09:59:30+00:00")

    def test_an_update_that_handed_its_windows_over_is_not_running_and_says_what_comes_of_them(self) -> None:
        sample = SAMPLES["status-update-handed-over"]
        self.assertEqual((sample["update"]["state"], sample["update"]["last"]["step"]), ("none", "agents"))
        self.assertIn("acme-web restarts for the update once you answer it", sample["detail"])

    def test_running_tells_a_bosun_to_start_from_one_that_runs_with_an_error(self) -> None:
        running = {name: SAMPLES[name]["running"] for name in names("status-")}
        self.assertEqual(
            running,
            {
                "status-agent-exited": True,
                "status-attention": True,
                "status-error": False,
                "status-error-over": True,
                "status-ok": True,
                "status-quit-unfinished": True,
                "status-resting": False,
                "status-running-error": True,
                "status-running-outside-hours": True,
                "status-sign-in-waits": True,
                "status-starting-outside-hours": False,
                "status-stopped": False,
                "status-update-done": True,
                "status-update-failed": True,
                "status-update-handed-over": True,
                "status-update-running": True,
                "status-warning": True,
                "status-windows-unreadable": None,
            },
        )
        self.assertIn("with an error", SAMPLES["status-running-error"]["sentence"])
        self.assertIn("could not be read", SAMPLES["status-windows-unreadable"]["sentence"])

    def test_starting_is_said_only_while_the_morning_run_sets_bosun_up(self) -> None:
        starting = [name for name in names("status-") if SAMPLES[name]["starting"]]
        self.assertEqual(starting, ["status-starting-outside-hours"])
        sample = SAMPLES["status-starting-outside-hours"]
        self.assertEqual(sample["sentence"], "bosun is starting (the morning run)")
        self.assertEqual((sample["running"], sample["schedule"]["in_hours"]), (False, False))

    def test_status_names_the_windows_that_need_you_from_a_finding_and_from_a_wait_at_a_prompt(self) -> None:
        attention = SAMPLES["status-attention"]["attention"]
        self.assertEqual([a["window"] for a in attention], ["acme-exporter", "acme-web"])
        self.assertEqual(attention[0]["problem"], SAMPLES["status-attention"]["problems"][0])
        self.assertIn("bosun attach acme-exporter", attention[0]["problem"])
        self.assertNotIn(
            attention[1]["problem"], SAMPLES["status-attention"]["problems"]
        )  # no level counts it
        warned = SAMPLES["status-warning"]["attention"]
        self.assertEqual(
            warned, [{"window": "acme-web", "problem": SAMPLES["status-warning"]["problems"][0]}]
        )
        self.assertEqual(SAMPLES["status-stopped"]["attention"], [])

    def test_status_has_windows_waiting_for_you_and_a_keep_awake_somewhere(self) -> None:
        self.assertTrue(SAMPLES["status-ok"]["waiting"])
        self.assertIsNotNone(SAMPLES["status-ok"]["keep_awake_until"])
        self.assertTrue(SAMPLES["status-warning"]["problems"])

    def test_the_update_check_has_an_update_a_current_one_a_skipped_one_and_a_failure(self) -> None:
        self.assertTrue(SAMPLES["update-check-available"]["available"])
        self.assertTrue(SAMPLES["update-check-available"]["latest"]["notes"])
        self.assertFalse(SAMPLES["update-check-current"]["available"])
        self.assertTrue(SAMPLES["update-check-skipped"]["skipped"])
        self.assertTrue(SAMPLES["update-check-skipped"]["available"])
        self.assertTrue(SAMPLES["update-check-failed"]["error"])
        self.assertIsNone(SAMPLES["update-check-failed-no-commit"]["installed"]["commit"])

    def test_the_updates_plan_is_the_dry_runs_object_and_one_of_them_is_blocked_and_one_is_none(self) -> None:
        self.assertEqual(sorted(SAMPLES["update-plan"]), ["contract", "error", "plan", "summary", "update"])
        self.assertEqual(SAMPLES["update-plan"]["contract"], update.CONTRACT)
        self.assertEqual(SAMPLES["update-plan-none"]["contract"], update.CONTRACT)
        self.assertEqual(SAMPLES["update-plan"]["plan"]["blockers"], [])
        self.assertTrue(SAMPLES["update-plan-blocked"]["plan"]["blockers"])
        self.assertIsNone(SAMPLES["update-plan-none"]["plan"])

    def test_the_plan_has_a_window_for_each_treatment_the_dialog_must_place(self) -> None:
        shown = {how for _name, how in SAMPLES["update-plan"]["plan"]["windows"]}
        self.assertEqual(shown, {t.value for t in update_plan.Treatment})

    def test_the_treatments_are_every_one_bosun_has_so_the_app_cannot_miss_a_new_one(self) -> None:
        self.assertEqual(SAMPLES["update-treatments"], [t.value for t in update_plan.Treatment])

    def test_quit_has_the_plan_with_and_without_a_refusal_and_each_result(self) -> None:
        self.assertEqual(SAMPLES["quit-plan"]["busy"], ["acme-exporter"])
        for name in ("quit-plan", "quit-plan-refused", "quit-plan-failed", "quit-result-busy"):
            self.assertIsInstance(SAMPLES[name]["wait_minutes"], int, name)
            self.assertIsInstance(SAMPLES[name]["lock_wait_seconds"], int, name)
            self.assertEqual(SAMPLES[name]["steps_seconds"], quit_live.STEPS_SECONDS, name)
        self.assertEqual(SAMPLES["quit-plan"]["waiting"], ["acme-web"])
        self.assertIsNone(SAMPLES["quit-plan"]["refused"])
        self.assertIs(SAMPLES["quit-plan"]["relay_loaded"], False)  # an added field: the contract only grows
        self.assertIs(SAMPLES["quit-result-stopped-relay"]["relay_loaded"], True)
        self.assertTrue(SAMPLES["quit-plan-refused"]["refused"])
        results = {name: SAMPLES[name]["result"] for name in names("quit-result-")}
        self.assertEqual(
            results,
            {
                "quit-result-busy": "busy",
                "quit-result-failed": "failed",
                "quit-result-failed-early": "failed",
                "quit-result-refused": "refused",
                "quit-result-stopped": "stopped",
                "quit-result-stopped-console-running": "stopped",
                "quit-result-stopped-relay": "stopped",
            },
        )

    def test_a_plan_that_could_not_look_is_the_failed_object_with_its_error_and_the_plans_keys(self) -> None:
        failed = SAMPLES["quit-plan-failed"]
        self.assertEqual((failed["result"], failed["contract"]), ("failed", 1))
        self.assertIn("tmux did not answer", failed["error"])
        self.assertEqual(failed["windows"], [])
        self.assertEqual(sorted(failed), sorted(SAMPLES["quit-result-failed-early"]))

    def test_no_fixture_names_the_real_publisher(self) -> None:
        publisher = json.loads((ROOT / "app" / "publisher.json").read_text())
        for name, text in {name: cs.render(value) for name, value in SAMPLES.items()}.items():
            with self.subTest(name=name):
                self.assertNotIn(publisher["bundle_id"], text)
        self.assertNotIn(publisher["bundle_id"], (ROOT / "tools" / "contract_samples.py").read_text())

    def test_a_quit_that_stopped_says_what_it_did_and_a_failed_one_how_to_finish(self) -> None:
        stopped: dict[str, Any] = SAMPLES["quit-result-stopped"]
        self.assertEqual(
            (stopped["console"], stopped["console_port"], stopped["morning_paused"]),
            ("stopped", None, True),
        )
        still = SAMPLES["quit-result-stopped-console-running"]
        self.assertEqual((still["console"], still["console_port"]), ("still running", 8765))
        self.assertIn("quit --stop-now", SAMPLES["quit-result-failed"]["error"])
        self.assertIsNone(SAMPLES["quit-result-busy"].get("error"))
        self.assertTrue(SAMPLES["quit-result-busy"]["busy"])

    def test_each_quit_fixture_has_the_exit_status_its_run_returned(self) -> None:
        self.assertEqual(sorted(SAMPLES["exits"]), names("quit-"))
        self.assertEqual(
            SAMPLES["exits"],
            {
                "quit-plan": 0,
                "quit-plan-refused": 0,
                "quit-plan-failed": 1,
                "quit-result-busy": 3,
                "quit-result-failed": 1,
                "quit-result-failed-early": 1,
                "quit-result-refused": 1,
                "quit-result-stopped": 0,
                "quit-result-stopped-console-running": 0,
                "quit-result-stopped-relay": 0,
            },
        )

    def test_app_status_is_installed_and_not_installed(self) -> None:
        self.assertEqual(SAMPLES["app-status"]["installed"], "0.1.0")
        self.assertIsNone(SAMPLES["app-status-not-installed"]["installed"])


if __name__ == "__main__":
    unittest.main()


class PhoneReportSampleTest(unittest.TestCase):
    def test_phone_report_sample_is_current(self) -> None:
        for name, value in cs.phone_samples().items():
            with self.subTest(name=name):
                on_disk = (cs.PHONE_FIXTURES / name).read_text()
                self.assertEqual(on_disk, cs.render(value), f"{name} is stale: write the fixtures again")

    def test_write_phone_keeps_the_vectors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "deployment-clean.json").write_text("{}")
            cs.write_phone(folder)
            kept = sorted(p.name for p in folder.glob("*.json"))
            self.assertEqual(
                kept,
                [
                    "deployment-clean.json",
                    "phone-report-command.json",
                    "phone-report-compose.json",
                    "phone-report-decision.json",
                    "phone-report-notice.json",
                    "phone-report-proposal.json",
                    "phone-report-unlock.json",
                    "phone-report.json",
                ],
            )

    def test_the_command_sample_is_whole_and_its_own_record(self) -> None:
        (ask,) = cs.phone_samples()["phone-report-command.json"]["asks"]
        self.assertEqual((ask["kind"], ask["answerable"], ask["category"]), ("command", True, "ASK_AT_MAC"))
        self.assertEqual(ask["id"], "toolu-0003-whole:4242:session-a")
        self.assertGreater(len(ask["command"]), 600)
        self.assertTrue(ask["body"].endswith("\u2026") and ask["command"].startswith(ask["body"][:-1]))

    def test_app_samples_have_no_phone_report(self) -> None:
        self.assertNotIn("phone-report", SAMPLES)
        with tempfile.TemporaryDirectory() as tmp:
            cs.write(Path(tmp))
            self.assertFalse((Path(tmp) / "phone-report.json").exists())

    def test_the_sample_keeps_the_values_the_phone_pins(self) -> None:
        report = cs.phone_samples()["phone-report.json"]
        asks = report["asks"]
        self.assertEqual(
            [a["id"] for a in asks],
            ["toolu-0001:4242:session-a", "toolu-0002:4243:session-b", "wait-1796376300000:4244:session-c"],
        )
        self.assertEqual([a["window"] for a in asks], ["acme-api", "orchestrator", "acme-docs"])
        self.assertEqual([a["held"] for a in asks], [False, False, True])
        self.assertEqual(asks[0]["since"], "2026-12-04T09:15:00Z")
        self.assertEqual((asks[1]["options"], asks[1]["recommended"]), (["CSV", "JSON", "Parquet"], 2))
        self.assertEqual((asks[0]["yes"], asks[0]["no"], asks[0]["takesText"]), ("Yes", "No", True))
        self.assertEqual(report["mac"]["status"]["name"], "Acme laptop")
        self.assertEqual(report["watch"], ["/Users/me/.local/state/bosun/signals"])
        # the phone's relay tests name the dialog by its id (RelayEngine*Tests), and its report test the
        # windows, the activity's states and the working acme-web row's words (RelayReportTests)
        dialog = asks[2]
        self.assertEqual(
            (dialog["id"], dialog["window"], dialog["kind"]),
            ("wait-1796376300000:4244:session-c", "acme-docs", "dialog"),
        )
        status = report["mac"]["status"]
        self.assertEqual(status["bosunVersion"], "2026.12.1")
        self.assertEqual(status["windows"], ["orchestrator", "acme-api", "acme-docs", "acme-web"])
        activity = status["activity"]
        self.assertEqual([e["state"] for e in activity], ["waiting"] * 3 + ["working", "exited"])
        working = activity[-2]
        self.assertEqual(working["window"], "acme-web")
        self.assertEqual(working["doing"], "Running the invoice-exporter tests")
        self.assertEqual(activity[-1]["window"], "acme-tools")  # its agent exited: no window to send to
        self.assertEqual(activity[-1]["doing"], "agent exited 10:12 (status 0)")
