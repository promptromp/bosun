"""lib/settings.py: what `bosun settings get` shows and what `bosun settings set` writes and needs done
(docs/design/control-panel.md, "The Settings window")."""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import init_plan
import settings


DEFAULTS = {
    "BOSUN_DAYS": "MTWRF",
    "BOSUN_START_TIME": "08:00",
    "BOSUN_AWAKE_UNTIL": "20:00",
    "BOSUN_START_AT_LOGIN": "1",
    "BOSUN_UPDATE_CHANNEL": "releases",
    "BOSUN_LEARN_AT": "18:30",
    "BOSUN_WAKE_DELAY_MINUTES": "1",
    "BOSUN_MAC_NAME": "",
    "BOSUN_REPO_MASK": "",
}
COMMENTED = """\
# acme's bosun: the schedule first
BOSUN_DAYS="MTWRF"
BOSUN_START_TIME="08:00"   # the morning job

# Features
BOSUN_EVENTS_ENABLED="1"
"""


def get(env_text: str | None = "", error: str | None = None, wake: str = "none") -> dict[str, Any]:
    return settings.view(env_text, error, DEFAULTS, wake, "/Users/me/.config/bosun")


class TestView(unittest.TestCase):
    def test_get_defaults_when_unset(self) -> None:
        shown = get("")
        self.assertEqual(shown["contract"], 1)
        self.assertTrue(shown["readable"])
        self.assertIsNone(shown["error"])
        self.assertEqual(shown["config_dir"], "/Users/me/.config/bosun")
        days = shown["settings"]["BOSUN_DAYS"]
        self.assertEqual(
            {k: days[k] for k in ("value", "default", "set", "valid")},
            {"value": "MTWRF", "default": "MTWRF", "set": False, "valid": True},
        )
        self.assertTrue(days["meaning"])
        self.assertEqual(set(shown["settings"]), {s.key for s in settings.SETTINGS})

    def test_get_shows_an_unknown_value_as_is(self) -> None:
        days = get('BOSUN_DAYS="weekdays"\n')["settings"]["BOSUN_DAYS"]
        self.assertEqual((days["value"], days["valid"], days["set"]), ("weekdays", False, True))

    def test_get_shows_a_line_it_cannot_read_as_written(self) -> None:
        days = get("BOSUN_DAYS=MTWRF SU\n")["settings"]["BOSUN_DAYS"]
        self.assertEqual((days["value"], days["valid"], days["set"]), ("MTWRF SU", False, True))

    def test_get_unreadable(self) -> None:
        """A bosun.env that cannot be read shows no value at all: never the default (the spec's anti-goal)."""
        shown = get(None, "Permission denied")
        self.assertFalse(shown["readable"])
        self.assertEqual(shown["error"], "Permission denied")
        for key, setting in shown["settings"].items():
            self.assertEqual(
                {k: setting[k] for k in ("value", "default", "set", "valid")},
                {"value": None, "default": DEFAULTS[key], "set": False, "valid": False},
            )
            self.assertTrue(setting["meaning"])

    def test_get_of_a_file_the_shell_cannot_load(self) -> None:
        """Readable text the shell cannot load: what it assigns, as written, and why the shell failed."""
        shown = get('BOSUN_DAYS="SU"\nBOSUN_START_TIME=soon\n', "line 3: syntax error")
        self.assertTrue(shown["readable"])
        self.assertEqual(shown["error"], "line 3: syntax error")
        days, start = shown["settings"]["BOSUN_DAYS"], shown["settings"]["BOSUN_START_TIME"]
        self.assertEqual((days["value"], days["set"], days["valid"]), ("SU", True, True))
        self.assertEqual((start["value"], start["set"], start["valid"]), ("soon", True, False))
        until = shown["settings"]["BOSUN_AWAKE_UNTIL"]
        self.assertEqual((until["value"], until["set"], until["valid"]), ("20:00", False, True))

    def test_get_says_whose_wake(self) -> None:
        self.assertEqual(get(wake="other")["wake"], "other")


class TestMacName(unittest.TestCase):
    def test_mac_name_is_offered_and_checked(self) -> None:
        self.assertIn("BOSUN_MAC_NAME", settings.BY_KEY)
        problem = settings.BY_KEY["BOSUN_MAC_NAME"].problem
        self.assertIsNone(problem("Acme laptop"))
        self.assertIsNone(problem(""))
        self.assertIsNone(problem("x" * 40))
        for refused in ("a|b", " x", "x ", "x" * 41, "a\tb", "a\x7fb"):
            with self.subTest(refused):
                self.assertIsNotNone(problem(refused))
        done = settings.change("", ["BOSUN_MAC_NAME=Acme laptop"], DEFAULTS)
        self.assertEqual(init_plan.parse_env(done.text)["BOSUN_MAC_NAME"], "Acme laptop")
        self.assertEqual(done.effects, frozenset())

    def test_deployment_is_not_a_setting(self) -> None:
        self.assertNotIn("BOSUN_DEPLOYMENT", settings.BY_KEY)
        with self.assertRaises(settings.SettingsError) as caught:
            settings.change("", ["BOSUN_DEPLOYMENT=other"], DEFAULTS)
        self.assertIn("BOSUN_DEPLOYMENT", str(caught.exception))


class TestChange(unittest.TestCase):
    def test_set_changes_one_line(self) -> None:
        done = settings.change(COMMENTED, ["BOSUN_START_TIME=09:00"], DEFAULTS)
        # init's writer: the changed line written anew (its own comment goes), every other line as it was
        wanted = COMMENTED.replace('BOSUN_START_TIME="08:00"   # the morning job', 'BOSUN_START_TIME="09:00"')
        self.assertEqual(done.text, wanted)
        self.assertEqual(done.changed, {"BOSUN_START_TIME": ("08:00", "09:00")})
        self.assertLessEqual({settings.JOBS, settings.WAKE}, done.effects)
        self.assertNotIn(settings.KEEP_AWAKE, done.effects)

    def test_set_moves_learn_at(self) -> None:
        done = settings.change(COMMENTED, ["BOSUN_AWAKE_UNTIL=18:00"], DEFAULTS)
        learn = init_plan.learn_at(init_plan.Answers(start="08:00", until="18:00"))
        self.assertEqual(init_plan.parse_env(done.text)["BOSUN_LEARN_AT"], learn)
        self.assertEqual(done.changed["BOSUN_LEARN_AT"], ("18:30", learn))
        self.assertEqual(done.changed["BOSUN_AWAKE_UNTIL"], ("20:00", "18:00"))
        self.assertEqual(done.effects, frozenset({settings.JOBS, settings.KEEP_AWAKE}))

    def test_set_leaves_other_lines(self) -> None:
        text = '# mine\nBOSUN_DAYS="weekdays"\n'
        done = settings.change(text, ["BOSUN_UPDATE_CHANNEL=main"], DEFAULTS)
        self.assertTrue(done.text.startswith(text))
        self.assertEqual(init_plan.parse_env(done.text)["BOSUN_UPDATE_CHANNEL"], "main")
        self.assertEqual(done.changed, {"BOSUN_UPDATE_CHANNEL": ("releases", "main")})
        self.assertEqual(done.effects, frozenset())

    def test_an_added_setting_says_who_added_it(self) -> None:
        done = settings.change("", ["BOSUN_START_AT_LOGIN=0"], DEFAULTS)
        self.assertIn("# Added by `bosun settings`", done.text)
        self.assertEqual(done.effects, frozenset({settings.JOBS}))

    def test_refusals(self) -> None:
        cases = {
            "BOSUN_FOO=1": "BOSUN_FOO",
            "BOSUN_DAYS": "BOSUN_DAYS",
            "BOSUN_DAYS=XYZ": "BOSUN_DAYS",
            "BOSUN_DAYS=": "BOSUN_DAYS",
            "BOSUN_START_TIME=25:00": "BOSUN_START_TIME",
            "BOSUN_START_AT_LOGIN=yes": "BOSUN_START_AT_LOGIN",
            "BOSUN_UPDATE_CHANNEL=beta": "BOSUN_UPDATE_CHANNEL",
        }
        for assignment, key in cases.items():
            with self.subTest(assignment), self.assertRaises(settings.SettingsError) as caught:
                settings.change(COMMENTED, [assignment], DEFAULTS)
            self.assertIn(key, str(caught.exception))
            self.assertNotIn("\n", str(caught.exception))
        with self.assertRaises(settings.SettingsError) as caught:
            settings.change(COMMENTED, ["BOSUN_DAYS=MTWRF", "BOSUN_DAYS=SU"], DEFAULTS)
        self.assertIn("BOSUN_DAYS", str(caught.exception))

    def test_the_schedule_is_checked_whole(self) -> None:
        with self.assertRaises(settings.SettingsError) as caught:
            settings.change(COMMENTED, ["BOSUN_AWAKE_UNTIL=08:00"], DEFAULTS)
        self.assertIn("BOSUN_AWAKE_UNTIL", str(caught.exception))
        with self.assertRaises(settings.SettingsError) as caught:
            settings.change('BOSUN_DAYS="weekdays"\n', ["BOSUN_START_TIME=09:00"], DEFAULTS)
        self.assertIn("BOSUN_DAYS", str(caught.exception))

    def test_nothing_to_set_is_refused(self) -> None:
        with self.assertRaises(settings.SettingsError):
            settings.change(COMMENTED, [], DEFAULTS)

    def test_a_change_that_sets_the_wake_records_it_as_bosun_s(self) -> None:
        """A wake declined (BOSUN_WAKE=0) that `set` then sets (it was bosun's after all, or --replace-wake)
        is bosun's to set from then on, written with the change; without the wake, or with nothing changed,
        BOSUN_WAKE is left as it is."""
        declined = COMMENTED + 'BOSUN_WAKE="0"\n'
        done = settings.change(declined, ["BOSUN_START_TIME=09:00"], DEFAULTS, wake=True)
        self.assertEqual(done.changed[settings.WAKE_OURS], ("0", "1"))
        self.assertEqual(init_plan.parse_env(done.text)["BOSUN_WAKE"], "1")
        self.assertNotIn(
            settings.WAKE_OURS, settings.change(declined, ["BOSUN_START_TIME=09:00"], DEFAULTS).changed
        )
        self.assertEqual(
            settings.change(declined, ["BOSUN_START_TIME=08:00"], DEFAULTS, wake=True).changed, {}
        )
        already = settings.change(COMMENTED, ["BOSUN_START_TIME=09:00"], DEFAULTS, wake=True)
        self.assertEqual(set(already.changed), {"BOSUN_START_TIME"})  # the default is bosun's already

    def test_same_value_changes_nothing(self) -> None:
        for assignment in ("BOSUN_START_TIME=08:00", "BOSUN_UPDATE_CHANNEL=releases"):
            with self.subTest(assignment):
                done = settings.change(COMMENTED, [assignment], DEFAULTS)
                self.assertEqual(done.changed, {})
                self.assertEqual(done.effects, frozenset())
                self.assertEqual(done.text, COMMENTED)


def schedule(event: str) -> str:
    return f"Repeating power events:\n  {event}\nScheduled power events:\n [0]  wake at 11/20/2026 09:00:00\n"


class TestWakeOwner(unittest.TestCase):
    def test_wake_owner(self) -> None:
        ours = schedule(f"wakepoweron at {init_plan.pmset_label('08:01')} weekdays only")
        self.assertEqual(settings.wake_owner("", {}, DEFAULTS), settings.NONE)
        self.assertEqual(settings.wake_owner(ours, {}, DEFAULTS), settings.OURS)
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 6:30AM every day"), {}, DEFAULTS), "other"
        )
        moved = {"BOSUN_START_TIME": "09:00"}
        self.assertEqual(settings.wake_owner(ours, moved, DEFAULTS), settings.OTHER)
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 9:01AM weekdays only"), moved, DEFAULTS), "ours"
        )

    def test_the_days_and_the_time_are_compared_exactly(self) -> None:
        early = {"BOSUN_START_TIME": "01:00", "BOSUN_DAYS": "MTWRFSU"}
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 1:01AM every day"), early, DEFAULTS), "ours"
        )
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 11:01AM every day"), early, DEFAULTS), "other"
        )
        midnight = {"BOSUN_START_TIME": "00:00", "BOSUN_DAYS": "MTWRFSU"}
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 10:01AM every day"), midnight, DEFAULTS), "other"
        )
        on_weekends = schedule("wakepoweron at 8:01AM weekends only")
        self.assertEqual(settings.wake_owner(on_weekends, {}, DEFAULTS), "other")  # the defaults are weekdays
        some_days = {"BOSUN_DAYS": "MWF"}  # what pmset prints only as "Some days": bosun's at its own minute
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 8:01AM Some days"), some_days, DEFAULTS), "ours"
        )
        self.assertEqual(
            settings.wake_owner(schedule("wakepoweron at 9:01AM Some days"), some_days, DEFAULTS), "other"
        )
        self.assertEqual(settings.wake_owner(schedule("wakepoweron at"), {}, DEFAULTS), "other")

    def test_bosun_s_wake_with_bosun_wake_0_is_a_leftover_not_ours_to_move(self) -> None:
        ours = schedule("wakepoweron at 8:01AM weekdays only")
        self.assertEqual(settings.wake_owner(ours, {"BOSUN_WAKE": "0"}, DEFAULTS), settings.LEFTOVER)
        self.assertEqual(settings.wake_owner(ours, {"BOSUN_WAKE": "1"}, DEFAULTS), settings.OURS)
        other = schedule("wakepoweron at 6:30AM every day")
        self.assertEqual(settings.wake_owner(other, {"BOSUN_WAKE": "0"}, DEFAULTS), settings.OTHER)
        self.assertEqual(settings.wake_owner("", {"BOSUN_WAKE": "0"}, DEFAULTS), settings.NONE)

    def test_a_start_that_does_not_parse_owns_no_wake(self) -> None:
        ours = schedule("wakepoweron at 8:01AM weekdays only")
        self.assertEqual(settings.wake_owner(ours, {"BOSUN_START_TIME": "soon"}, DEFAULTS), "other")


class TestOutput(unittest.TestCase):
    def test_result_and_failure(self) -> None:
        result = settings.result({"BOSUN_START_TIME": ("08:00", "09:00")}, ["a note"])
        self.assertEqual(
            result, {"contract": 1, "changed": {"BOSUN_START_TIME": ["08:00", "09:00"]}, "notes": ["a note"]}
        )
        self.assertEqual(settings.failure("no"), {"contract": 1, "error": "no"})

    def test_lines(self) -> None:
        self.assertEqual(
            settings.lines({"BOSUN_START_TIME": ("08:00", "09:00")}, ["a note"]),
            ["BOSUN_START_TIME: 08:00 → 09:00", "a note", "undo: bosun settings set BOSUN_START_TIME=08:00"],
        )
        self.assertEqual(len(settings.lines({}, [])), 1)

    def test_lines_say_the_backup_and_the_undo_of_only_what_can_be_set(self) -> None:
        changed = {
            "BOSUN_REPO_MASK": ("acme", "acme my-org/web"),
            "BOSUN_START_TIME": ("08:00", "09:00"),
            "BOSUN_LEARN_AT": ("18:30", "19:00"),  # moved along: it moves back along
        }
        said = settings.lines(changed, [], "/Users/me/.config/bosun/bosun.env.pre-init-1")
        self.assertEqual(
            said[-2:],
            [
                "backup: /Users/me/.config/bosun/bosun.env.pre-init-1",
                "undo: bosun settings set BOSUN_REPO_MASK=acme BOSUN_START_TIME=08:00",
            ],
        )
        empty = settings.lines({"BOSUN_REPO_MASK": ("", "acme/web")}, [])
        self.assertEqual(empty[-1], "undo: bosun settings set BOSUN_REPO_MASK=")
        spaced = settings.lines({"BOSUN_REPO_MASK": ("acme my-org", "acme")}, [])
        self.assertEqual(spaced[-1], "undo: bosun settings set 'BOSUN_REPO_MASK=acme my-org'")


class TestRepoMask(unittest.TestCase):
    def test_owner_and_repository_words_and_globs_are_taken(self) -> None:
        for mask in ("", "acme", "acme my-org/web", "acme/web-* my-org/api.v2", "my-org/[ab]*", "  acme  "):
            with self.subTest(mask=mask):
                change = settings.change("", [f"BOSUN_REPO_MASK={mask}"], DEFAULTS)
                self.assertEqual(change.effects, frozenset())
                if mask:
                    self.assertIn(f'BOSUN_REPO_MASK="{mask}"', change.text)

    def test_what_is_not_a_mask_is_refused(self) -> None:
        for mask in ("acme/web/extra", "acme;rm", "a\tb", "/web", "acme/", "$HOME", 'acme"', "acme\nweb"):
            with self.subTest(mask=mask), self.assertRaisesRegex(settings.SettingsError, "BOSUN_REPO_MASK"):
                settings.change("", [f"BOSUN_REPO_MASK={mask}"], DEFAULTS)


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = settings.main(list(argv))
    return status, out.getvalue(), err.getvalue()


class TestCommandLine(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.env = self.dir / "bosun.env"
        self.env.write_text(COMMENTED)
        self.example = self.dir / "example.env"
        self.example.write_text("".join(f'{k}="{v}"\n' for k, v in DEFAULTS.items()))
        self.common = ("--config-dir", str(self.dir), "--example", str(self.example))

    def test_get(self) -> None:
        status, out, _ = run("get", *self.common, "--schedule", "")
        self.assertEqual(status, 0)
        shown = json.loads(out)
        self.assertEqual(shown["settings"]["BOSUN_START_TIME"]["set"], True)
        self.assertEqual(shown["wake"], "none")

    def test_get_as_text(self) -> None:
        status, out, _ = run("get", *self.common, "--schedule", "", "--text")
        self.assertEqual(status, 0)
        self.assertIn("BOSUN_START_TIME=08:00  (set)", out)
        self.assertIn("BOSUN_UPDATE_CHANNEL=releases  (default)", out)
        self.assertIn("repeating wake: none", out)
        self.env.write_text('BOSUN_DAYS="weekdays"\n')
        self.assertIn(
            "BOSUN_DAYS=weekdays  (set, not one bosun can use",
            run("get", *self.common, "--schedule", "", "--text")[1],
        )

    def test_get_of_a_folder_with_no_bosun_env(self) -> None:
        self.env.unlink()
        shown = json.loads(run("get", *self.common, "--schedule", "")[1])
        self.assertTrue(shown["readable"])
        self.assertFalse(shown["settings"]["BOSUN_DAYS"]["set"])

    def test_get_with_the_shells_error(self) -> None:
        shown = json.loads(run("get", *self.common, "--schedule", "", "--env-error", "it stops")[1])
        self.assertEqual((shown["readable"], shown["error"]), (True, "it stops"))
        self.assertEqual(shown["settings"]["BOSUN_START_TIME"]["value"], "08:00")
        text = run("get", *self.common, "--schedule", "", "--env-error", "it stops", "--text")[1]
        self.assertIn("bosun cannot load it (it stops)", text)

    def test_get_of_a_bosun_env_that_cannot_be_read(self) -> None:
        self.env.unlink()
        self.env.mkdir()  # reading it fails, as an unreadable file does
        shown = json.loads(run("get", *self.common, "--schedule", "", "--env-error", "the shell's")[1])
        self.assertFalse(shown["readable"])
        self.assertNotEqual(shown["error"], "the shell's")  # why Python could not read it
        self.assertIsNone(shown["settings"]["BOSUN_DAYS"]["value"])
        text = run("get", *self.common, "--schedule", "", "--text")[1]
        self.assertIn("BOSUN_DAYS: cannot be read", text)

    def test_plan(self) -> None:
        status, out, _ = run("plan", *self.common, "BOSUN_START_TIME=09:00")
        self.assertEqual(status, 0)
        self.assertEqual(sorted(out.split()), ["jobs", "wake"])
        status, out, err = run("plan", *self.common, "BOSUN_START_TIME=9")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("BOSUN_START_TIME", err)
        self.assertEqual(self.env.read_text(), COMMENTED)

    def test_wake_owner(self) -> None:
        status, out, _ = run(
            "wake-owner", *self.common, "--schedule", schedule("wakepoweron at 8:01AM weekdays only")
        )
        self.assertEqual((status, out), (0, "ours\n"))

    def test_wake_owner_goes_by_the_settings_in_force(self) -> None:
        """--set: what the environment says over bosun.env, as doctor and install.sh have it."""
        at_nine = schedule("wakepoweron at 9:01AM weekdays only")
        self.assertEqual(run("wake-owner", *self.common, "--schedule", at_nine)[1], "other\n")
        moved = ("--set", "BOSUN_START_TIME=09:00")
        self.assertEqual(run("wake-owner", *self.common, "--schedule", at_nine, *moved)[1], "ours\n")
        declined = ("--set", "BOSUN_WAKE=0")
        self.assertEqual(
            run("wake-owner", *self.common, "--schedule", at_nine, *moved, *declined)[1], "leftover\n"
        )

    def test_get_shows_a_leftover_as_other_to_the_app_and_says_what_it_is(self) -> None:
        self.env.write_text(COMMENTED + 'BOSUN_WAKE="0"\n')
        ours = schedule("wakepoweron at 8:01AM weekdays only")
        self.assertEqual(json.loads(run("get", *self.common, "--schedule", ours)[1])["wake"], "other")
        text = run("get", *self.common, "--schedule", ours, "--text")[1]
        self.assertIn("bosun's from before, though BOSUN_WAKE=0", text)
        self.assertIn("sudo pmset repeat cancel ends it; it removes any other repeating event too", text)

    def test_write(self) -> None:
        status, out, _ = run("write", *self.common, "--stamp", "20261114-090000", "BOSUN_START_TIME=09:00")
        self.assertEqual(status, 0)
        written = json.loads(out)
        self.assertEqual(written["changed"], {"BOSUN_START_TIME": ["08:00", "09:00"]})
        self.assertEqual(init_plan.parse_env(self.env.read_text())["BOSUN_START_TIME"], "09:00")
        backup = self.dir / "bosun.env.pre-init-20261114-090000"
        self.assertEqual(backup.read_text(), COMMENTED)
        self.assertEqual((written["backup"], written["created"]), (str(backup), False))

    def test_write_with_the_wake_records_it(self) -> None:
        self.env.write_text(COMMENTED + 'BOSUN_WAKE="0"\n')
        out = run("write", *self.common, "--stamp", "s0", "--wake", "BOSUN_START_TIME=09:00")[1]
        self.assertEqual(json.loads(out)["changed"]["BOSUN_WAKE"], ["0", "1"])
        self.assertEqual(init_plan.parse_env(self.env.read_text())["BOSUN_WAKE"], "1")

    def put_back(self, written: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status = settings.main(["put-back", "--config-dir", str(self.dir)], stdin=io.StringIO(written))
        return status, err.getvalue()

    def test_put_back_restores_the_backup_the_write_made(self) -> None:
        self.env.chmod(0o600)
        out = run("write", *self.common, "--stamp", "s1", "BOSUN_START_TIME=09:00")[1]
        self.assertEqual(self.put_back(out), (0, ""))
        self.assertEqual(self.env.read_text(), COMMENTED)
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)

    def test_put_back_of_a_bosun_env_the_write_made_removes_it(self) -> None:
        self.env.unlink()
        out = run("write", *self.common, "--stamp", "s2", "BOSUN_START_TIME=09:00")[1]
        self.assertEqual((json.loads(out)["backup"], json.loads(out)["created"]), (None, True))
        self.assertTrue(self.env.exists())
        self.assertEqual(self.put_back(out)[0], 0)
        self.assertFalse(self.env.exists())

    def test_put_back_with_no_backup_leaves_bosun_env(self) -> None:
        """A write that reports no backup and no bosun.env of its own: nothing is removed, and it says so."""
        status, err = self.put_back(json.dumps({"changed": {}, "backup": None, "created": False}))
        self.assertEqual(status, 1)
        self.assertIn("no backup", err)
        self.assertEqual(self.env.read_text(), COMMENTED)
        missing = json.dumps({"changed": {}, "backup": str(self.dir / "gone"), "created": False})
        self.assertEqual(self.put_back(missing)[0], 1)
        self.assertEqual(self.env.read_text(), COMMENTED)

    def test_write_of_nothing_new_writes_nothing(self) -> None:
        status, out, _ = run("write", *self.common, "--stamp", "s", "BOSUN_START_TIME=08:00")
        self.assertEqual((status, json.loads(out)["changed"]), (0, {}))
        self.assertFalse((self.dir / "bosun.env.pre-init-s").exists())

    def test_say(self) -> None:
        changes = json.dumps(settings.result({"BOSUN_DAYS": ("MTWRF", "MTWRFS")}, []))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status = settings.main(["say", "--wake-left", "--json"], stdin=io.StringIO(changes))
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out.getvalue())["notes"], [settings.WAKE_LEFT])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            settings.main(["say"], stdin=io.StringIO(changes))
        said = "BOSUN_DAYS: MTWRF → MTWRFS\nundo: bosun settings set BOSUN_DAYS=MTWRF\n"
        self.assertEqual(out.getvalue(), said)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            settings.main(["say", "--wake-leftover", "--json"], stdin=io.StringIO(changes))
        self.assertEqual(json.loads(out.getvalue())["notes"], [settings.WAKE_LEFTOVER])
        self.assertIn("cancels it (it removes any other repeating event too)", settings.WAKE_LEFTOVER)

    def test_error(self) -> None:
        self.assertEqual(json.loads(run("error", "no")[1]), {"contract": 1, "error": "no"})

    def test_defaults_are_the_example(self) -> None:
        example = Path(__file__).resolve().parents[2] / "examples" / "generic" / "bosun.env"
        found = settings.defaults(example.read_text())
        self.assertEqual(found["BOSUN_DAYS"], init_plan.DEFAULT_DAYS)
        self.assertEqual(found["BOSUN_UPDATE_CHANNEL"], init_plan.DEFAULT_CHANNEL)


ROOT = Path(__file__).resolve().parents[2]


class TestSetHoldsInitsLock(unittest.TestCase):
    """`bosun settings set` holds init's lock for its whole write: while the wizard holds it, set is refused,
    in one line and under --json with the refusal object, and writes nothing."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / "config"
        self.state = self.home / "state"
        self.config.mkdir()
        self.env = self.config / "bosun.env"
        self.env.write_text(COMMENTED)
        self.lock = self.state / "init.lock"

    def hold_inits_lock(self) -> None:
        run_locked = str(ROOT / "lib" / "run_locked.py")
        holder = subprocess.Popen(
            [sys.executable, run_locked, str(self.lock), "0", "busy", "--", "sleep", "30"]
        )
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        deadline = time.monotonic() + 10
        while not self.taken() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.taken(), "the holder never took init's lock")

    def taken(self) -> bool:
        if not self.lock.exists():
            return False
        with self.lock.open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
            return False

    def settings_set(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "BOSUN_CONFIG_DIR": str(self.config),
            "BOSUN_STATE_DIR": str(self.state),
            "BOSUN_LOG_DIR": str(self.state / "logs"),
        }
        return subprocess.run(
            [str(ROOT / "bin" / "bosun"), "settings", "set", *args],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def test_refused_with_the_object_while_init_holds_it(self) -> None:
        self.hold_inits_lock()
        result = self.settings_set("BOSUN_UPDATE_CHANNEL=main", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        refusal = json.loads(result.stdout)
        self.assertEqual(set(refusal), {"contract", "error"})
        self.assertEqual(refusal["contract"], settings.CONTRACT)
        self.assertIn("bosun init or another bosun settings set is running", refusal["error"])
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        self.assertEqual(self.env.read_text(), COMMENTED)
        self.assertEqual(sorted(p.name for p in self.config.iterdir()), ["bosun.env"])

    def test_refused_in_one_line_without_json(self) -> None:
        self.hold_inits_lock()
        result = self.settings_set("BOSUN_UPDATE_CHANNEL=main")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertRegex(
            result.stderr, r"^[^\n]*ERROR: bosun init or another bosun settings set is running[^\n]*\n$"
        )
        self.assertEqual(self.env.read_text(), COMMENTED)


if __name__ == "__main__":
    unittest.main()
