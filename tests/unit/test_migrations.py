"""lib/migrations.py: the one registry that moves each store, and the config's keys, from an older
format to the code's (docs/design/update.md, "Migrations"). Fictional data."""

from __future__ import annotations

import fcntl
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import config_change
import knowledge
import knowledge_store
import ledger
import migrations
import update_gate
import validation


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "migrations"
NOW = datetime(2026, 11, 6, 9, 30, 5, tzinfo=UTC)
RENAMES = (("OLD", "NEW"), ("GONE", ""))


def step(store: str, was: int, to: int) -> migrations.Migration:
    return migrations.Migration(store, was, to, lambda _ctx: 0, f"{store} {was} -> {to}")


def add_x(ctx: migrations.Context) -> int:
    """A test migration of the ledger from format 1 to 2: "x": 1 on each item. Run again, it changes
    nothing."""
    path = ctx.state_dir / "ledger.json"
    data = json.loads(path.read_text())
    changed = [item for item in data["items"].values() if item.get("x") != 1]
    for item in changed:
        item["x"] = 1
    path.write_text(json.dumps(data, indent=2, sort_keys=True))
    return len(changed)


ADD_X = migrations.Migration("ledger", 1, 2, add_x, "{n} items migrated")


def rebuild_from_journal(ctx: migrations.Context) -> int:
    """A test migration of a ledger that has a journal: ledger.json rebuilt from the journal (in the
    code's format) and stamped, as a write saves it, never edited in place."""
    journal = ledger.journal_at(ctx.state_dir / "journal" / ledger.LEDGER_STREAM)
    position = journal.position()
    made = ledger.rebuilt(journal, position)
    ledger.stamp(made, position)
    (ctx.state_dir / "ledger.json").write_text(json.dumps(made, indent=2, sort_keys=True))
    return len(made["items"])


REBUILD = migrations.Migration("ledger", 1, 2, rebuild_from_journal, "{n} items rebuilt")


def within_a_second[T](call: Callable[[], T]) -> T:
    """<call>'s result, which must come within a second (on a thread of its own, so that a call
    that waits for ever fails the test rather than hanging it)."""
    result: list[T] = []
    thread = threading.Thread(target=lambda: result.append(call()), daemon=True)
    thread.start()
    thread.join(1.0)
    if thread.is_alive() or not result:
        raise AssertionError("it did not return within a second")
    return result[0]


class MigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.ctx = migrations.Context(state_dir=base / "state", config_dir=base / "config")
        self.ctx.state_dir.mkdir()
        self.ctx.config_dir.mkdir()

    def ledger_file(self) -> Path:
        return self.ctx.state_dir / "ledger.json"

    def from_fixture(self, name: str = "ledger-1.json") -> None:
        shutil.copy(FIXTURES / name, self.ledger_file())

    def make_journaled_ledger(self, version: int = 1) -> None:
        """A ledger of format <version> with a journal, made by real writes of a bosun that wrote it."""
        ledger.configure(self.ctx.state_dir)
        with mock.patch.object(ledger, "LEDGER_FORMAT", version):
            for number in (12, 14):
                self.ledger_write("upsert", f"review:acme/exporter#{number}", "--kind", "review-request")

    @staticmethod
    def ledger_write(*argv: str) -> None:
        args = ledger.build_parser().parse_args(
            [*argv, "--title", "T"] if argv[0] == "upsert" else list(argv)
        )
        args.func(args)

    def make_knowledge(self) -> knowledge_store.Paths:
        paths = self.ctx.knowledge
        knowledge.configure(paths.root, git=False, state_dir=str(self.ctx.state_dir))
        args = knowledge.build_parser().parse_args(
            ["add-entity", "repo/invoice-exporter", "--name", "invoice exporter"]
        )
        args.func(args)
        return paths


class TestPath(MigrationTest):
    def test_every_store_has_a_path_to_its_format(self) -> None:
        for store, target in migrations.FORMATS.items():
            with self.subTest(store=store):
                at = 1
                for each in migrations.path(store, 1, target):
                    self.assertEqual((each.store, each.from_version), (store, at))
                    at = each.to_version
                self.assertEqual(at, target)

    def test_a_gap_names_the_missing_step(self) -> None:
        registry = [step("ledger", 1, 2), step("ledger", 3, 4)]
        with self.assertRaisesRegex(migrations.MigrationError, "2 -> 3"):
            migrations.path("ledger", 1, 4, registry)
        self.assertEqual(
            [(s.from_version, s.to_version) for s in migrations.path("ledger", 3, 4, registry)], [(3, 4)]
        )

    def test_going_back_is_refused(self) -> None:
        with self.assertRaisesRegex(migrations.MigrationError, "going back is not supported"):
            migrations.path("ledger", 3, 2)

    def test_a_refusal_is_a_value_error(self) -> None:
        """What bosun update's plan catches."""
        self.assertTrue(issubclass(migrations.MigrationError, ValueError))

    def test_a_store_not_made_yet_needs_no_migration(self) -> None:
        """Format 0 is no store yet: it is made in the code's format."""
        self.assertEqual(migrations.path("ledger", 0, 4, [step("ledger", 1, 2)]), [])

    def test_a_registry_that_does_not_go_forward_is_refused(self) -> None:
        for registry in ([step("ledger", 1, 1)], [step("ledger", 1, 3)], [step("ledger", 1, 2)] * 2):
            with self.subTest(registry=registry), self.assertRaises(migrations.MigrationError):
                migrations.path("ledger", 1, 2, registry)

    def test_the_registry_holds_together(self) -> None:
        """Every migration is of a store this bosun has, goes forward to its format at most, and has a
        summary that takes {n}; FORMATS and the stores read and recorded are the same."""
        migrations.check_registry()
        for each in migrations.REGISTRY:
            with self.subTest(migration=each):
                self.assertIn(each.store, migrations.FORMATS)
                self.assertLess(each.from_version, each.to_version)
                self.assertLessEqual(each.to_version, migrations.FORMATS[each.store])
                each.summary.format(n=1)

    def test_a_registry_that_does_not_hold_together_is_refused(self) -> None:
        def made(store: str, was: int, to: int, summary: str = "{n} moved") -> migrations.Migration:
            return migrations.Migration(store, was, to, lambda _ctx: 0, summary)

        with mock.patch.dict(migrations.FORMATS, {"ledger": 2}):
            for bad, why in (
                (made("tickets", 1, 2), "not a store"),
                (made("ledger", 2, 3), "at most"),
                (made("ledger", 0, 1), "forward"),
                (made("ledger", 2, 2), "forward"),
                (made("ledger", 1, 2, "{count} moved"), "summary"),
                (made("ledger", 1, 2, "{n} moved {"), "summary"),
                (made("ledger", 1, 2, "{0} moved"), "summary"),
                (made("ledger", 1, 2, "{n[0]} moved"), "summary"),
                (made("ledger", 1, 2, "{n.x} moved"), "summary"),
            ):
                with self.subTest(why=why), self.assertRaisesRegex(migrations.MigrationError, why):
                    migrations.check_registry([bad])
        with (
            mock.patch.dict(migrations.FORMATS, {"tickets": 1}),
            self.assertRaisesRegex(migrations.MigrationError, "FORMATS"),
        ):
            migrations.check_registry()

    def test_the_tables_are_read_when_called(self) -> None:
        with (
            mock.patch.object(migrations, "REGISTRY", (step("ledger", 1, 2),)),
            mock.patch.dict(migrations.FORMATS, {"ledger": 2}),
        ):
            self.assertEqual(
                [(s.from_version, s.to_version) for s in migrations.path("ledger", 1, 2)], [(1, 2)]
            )
        self.from_fixture()
        with (
            mock.patch.object(migrations, "REGISTRY", (ADD_X,)),
            mock.patch.dict(migrations.FORMATS, {"ledger": 2}),
        ):
            self.assertEqual(
                migrations.run(self.ctx), [migrations.Applied("ledger", 1, 2, "2 items migrated")]
            )


class TestRun(MigrationTest):
    def test_a_migration_runs_once(self) -> None:
        self.from_fixture()
        with mock.patch.dict(migrations.FORMATS, {"ledger": 2}):
            first = migrations.run(self.ctx, [ADD_X])
            migrated = self.ledger_file().read_text()
            second = migrations.run(self.ctx, [ADD_X])
        self.assertEqual(first, [migrations.Applied("ledger", 1, 2, "2 items migrated")])
        self.assertEqual(second, [])
        self.assertEqual(self.ledger_file().read_text(), migrated)
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 2)
        items = json.loads(migrated)["items"].values()
        self.assertEqual([item["x"] for item in items], [1, 1])

    def test_a_migration_leaves_the_store_valid(self) -> None:
        self.from_fixture()
        with mock.patch.dict(migrations.FORMATS, {"ledger": 2}):
            migrations.run(self.ctx, [ADD_X])
        found = ledger.validate_unlocked(self.ctx.state_dir)
        # the fixture is a ledger from before journals: a note, which `ledger validate` passes
        self.assertEqual([f["detail"] for f in found], [validation.NO_JOURNAL_YET])
        self.assertEqual(validation.report(found, False, "")[1], 0)

    def test_the_version_is_recorded_after_each_migration(self) -> None:
        """A migration that fails leaves the store at the last one that ran, which the next run
        goes on from."""
        self.from_fixture()

        def fails(_ctx: migrations.Context) -> int:
            raise OSError("disk full")

        broken = migrations.Migration("ledger", 2, 3, fails, "{n} items moved")
        with mock.patch.dict(migrations.FORMATS, {"ledger": 3}):
            with self.assertRaisesRegex(OSError, "disk full"):
                migrations.run(self.ctx, [ADD_X, broken])
            self.assertEqual(ledger.store_format(self.ctx.state_dir), 2)
            again = migrations.run(
                self.ctx, [ADD_X, migrations.Migration("ledger", 2, 3, lambda _c: 0, "{n} moved")]
            )
        self.assertEqual(again, [migrations.Applied("ledger", 2, 3, "0 moved")])
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 3)

    def test_a_gap_changes_nothing(self) -> None:
        """Every store's steps are known before any runs."""
        self.from_fixture()
        before = self.ledger_file().read_text()
        with mock.patch.dict(migrations.FORMATS, {"ledger": 2, "knowledge": 2}):
            self.make_knowledge()
            with self.assertRaisesRegex(migrations.MigrationError, "knowledge.*1 -> 2"):
                migrations.run(self.ctx, [ADD_X])
        self.assertEqual(self.ledger_file().read_text(), before)

    def test_the_knowledge_base_records_its_format(self) -> None:
        paths = self.make_knowledge()
        counted = migrations.Migration(
            "knowledge",
            1,
            2,
            lambda ctx: len(knowledge_store.read_jsonl(ctx.knowledge.entities)),
            "{n} entities",
        )
        self.assertEqual(migrations.store_formats(self.ctx), {"ledger": 0, "knowledge": 1})
        with mock.patch.dict(migrations.FORMATS, {"knowledge": 2}):
            applied = migrations.run(self.ctx, [counted])
        self.assertEqual(applied, [migrations.Applied("knowledge", 1, 2, "1 entities")])
        self.assertEqual(knowledge_store.store_format(paths), 2)
        self.assertEqual(knowledge.validate_unlocked(paths), [])

    def test_nothing_to_migrate_changes_nothing(self) -> None:
        self.from_fixture()
        migrations.run(self.ctx)
        before = self.ledger_file().read_text()
        self.assertEqual(migrations.run(self.ctx), [])
        self.assertEqual(self.ledger_file().read_text(), before)
        self.assertFalse(self.ctx.knowledge.root.exists())

    def test_a_registry_that_does_not_hold_together_changes_nothing(self) -> None:
        self.from_fixture()
        before = self.ledger_file().read_text()
        bad = migrations.Migration("ledger", 1, 2, add_x, "{count} items migrated")
        with mock.patch.dict(migrations.FORMATS, {"ledger": 2}):
            with self.assertRaisesRegex(migrations.MigrationError, "summary"):
                migrations.run(self.ctx, [bad])
            self.assertEqual(self.ledger_file().read_text(), before)
            # applied anyway, its line is made before its store moves
            with self.assertRaises(KeyError):
                migrations._apply(self.ctx, bad)
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 1)

    def test_a_store_with_a_journal_is_rebuilt_from_it_and_stays_valid(self) -> None:
        self.make_journaled_ledger()
        with (
            mock.patch.object(ledger, "LEDGER_FORMAT", 2),
            mock.patch.dict(migrations.FORMATS, {"ledger": 2}),
        ):
            applied = migrations.run(self.ctx, [REBUILD])
            again = migrations.run(self.ctx, [REBUILD])
        self.assertEqual((applied, again), ([migrations.Applied("ledger", 1, 2, "2 items rebuilt")], []))
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 2)
        self.assertEqual(ledger.validate_unlocked(self.ctx.state_dir), [])

    def test_a_store_with_a_journal_edited_in_place_is_changed_outside_it(self) -> None:
        """Why a migration of a store with a journal rebuilds its files: the toy ADD_X, which edits
        ledger.json in place, leaves a change validate reports (the next write would adopt it)."""
        self.make_journaled_ledger()
        with mock.patch.dict(migrations.FORMATS, {"ledger": 2}):
            migrations.run(self.ctx, [ADD_X])
        self.assertEqual([f["kind"] for f in ledger.validate_unlocked(self.ctx.state_dir)], ["edited"])


class TestLedger(MigrationTest):
    """The real steps of the ledger, from format 1 to 2 (a decision's recommended option, a proposal's recap)
    and to 3 (a proposal's step that needs the Mac unlocked), on what an older bosun left: a ledger from
    before journals, and one with a journal."""

    TO_2 = "0 items changed (a decision can now carry a recommended option, a proposal a recap)"
    TO_3 = "0 items changed (a proposal can now say that its step needs the Mac unlocked)"
    CHANGED: ClassVar[list[migrations.Applied]] = [
        migrations.Applied("ledger", 1, 2, TO_2),
        migrations.Applied("ledger", 2, 3, TO_3),
    ]

    def test_a_ledger_from_before_journals_goes_to_format_3_once_and_stays_valid(self) -> None:
        self.from_fixture()
        items = json.loads(self.ledger_file().read_text())["items"]
        first, second = migrations.run(self.ctx), migrations.run(self.ctx)
        self.assertEqual((first, second), (self.CHANGED, []))
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 3)
        self.assertEqual(json.loads(self.ledger_file().read_text())["items"], items)
        found = ledger.validate_unlocked(self.ctx.state_dir)
        self.assertEqual([f["detail"] for f in found], [validation.NO_JOURNAL_YET])

    def test_a_ledger_of_format_2_goes_to_format_3_alone(self) -> None:
        self.from_fixture("ledger-2.json")
        items = json.loads(self.ledger_file().read_text())["items"]
        first, second = migrations.run(self.ctx), migrations.run(self.ctx)
        self.assertEqual((first, second), (self.CHANGED[1:], []))
        self.assertEqual(json.loads(self.ledger_file().read_text())["items"], items)
        found = ledger.validate_unlocked(self.ctx.state_dir)
        self.assertEqual([f["detail"] for f in found], [validation.NO_JOURNAL_YET])

    def test_a_journaled_ledger_of_format_2_goes_to_format_3_alone(self) -> None:
        self.make_journaled_ledger(2)
        review = "review:acme/exporter#12"
        with mock.patch.object(ledger, "LEDGER_FORMAT", 2):
            self.ledger_write("propose", review, "review it", "--recap", "What: a review.\nYes: done.")
        items = ledger.load_at(self.ctx.state_dir)["items"]
        self.assertEqual(migrations.run(self.ctx), self.CHANGED[1:])
        self.assertEqual(ledger.store_format(self.ctx.state_dir), 3)
        self.assertEqual(ledger.load_at(self.ctx.state_dir)["items"], items)
        self.assertEqual(ledger.validate_unlocked(self.ctx.state_dir), [])
        self.ledger_write("propose", review, "review it", "--needs-unlocked-mac")
        self.assertEqual(ledger.validate_unlocked(self.ctx.state_dir), [])
        proposal = ledger.load_at(self.ctx.state_dir)["items"][review]["proposal"]
        self.assertIs(proposal["needs_unlocked_mac"], True)

    def test_a_journaled_ledger_goes_to_format_3_and_takes_the_new_fields(self) -> None:
        self.make_journaled_ledger()
        with self.assertRaisesRegex(update_gate.StoreOlder, "format 1"):  # refused until it is migrated
            self.ledger_write("upsert", "task:2026-12-06/aaaaaa", "--kind", "task")
        self.assertEqual(migrations.run(self.ctx), self.CHANGED)
        self.assertEqual(ledger.validate_unlocked(self.ctx.state_dir), [])
        self.ledger_write("upsert", "task:2026-12-06/aaaaaa", "--kind", "task")
        self.ledger_write(
            "transition", "task:2026-12-06/aaaaaa", "accepted", "--note", "taken", "--evidence", "user: y"
        )
        self.ledger_write(
            "decide",
            "task:2026-12-06/aaaaaa",
            "--subject",
            "Which?",
            "--option",
            "A",
            "--option",
            "B",
            "--recommend",
            "B",
        )
        self.ledger_write(
            "propose",
            "review:acme/exporter#12",
            "review it",
            "--recap",
            "What: a review.\nYes: done.",
            "--needs-unlocked-mac",
        )
        self.assertEqual(ledger.validate_unlocked(self.ctx.state_dir), [])
        items = ledger.load_at(self.ctx.state_dir)["items"]
        [decision] = [item for item in items.values() if item["kind"] == "decision"]
        self.assertEqual(decision["fields"]["recommended"], "B")
        self.assertEqual(items["review:acme/exporter#12"]["proposal"]["recap"], "What: a review.\nYes: done.")
        self.assertIs(items["review:acme/exporter#12"]["proposal"]["needs_unlocked_mac"], True)


class TestConfig(MigrationTest):
    def test_config_renames_keep_the_rest(self) -> None:
        self.assertEqual(
            migrations.migrate_config("# note\nOLD=1\nKEEP=2\n", RENAMES),
            ("# note\nNEW=1\nKEEP=2\n", ["OLD is now NEW"]),
        )
        self.assertEqual(
            migrations.migrate_config("# note\nOLD=1\nGONE=3\nKEEP=2\n", RENAMES),
            ("# note\nNEW=1\nKEEP=2\n", ["OLD is now NEW", "GONE removed: bosun no longer reads it"]),
        )

    def test_only_an_assignment_is_renamed(self) -> None:
        given = '# OLD=1 was here\nexport OLD="a b"  # mine\nKEEP_OLD=1\nOLDER=2\necho OLD=3\nKEEP=$OLD\n'
        text, said = migrations.migrate_config(given, RENAMES)
        self.assertEqual(
            text, '# OLD=1 was here\nexport NEW="a b"  # mine\nKEEP_OLD=1\nOLDER=2\necho OLD=3\nKEEP=$OLD\n'
        )
        self.assertEqual(said, ["OLD is now NEW"])

    def test_a_key_renamed_twice_gets_its_current_name(self) -> None:
        """A bosun.env from two versions back: A was renamed B, then B was renamed C."""
        chain = (("A", "B"), ("B", "C"))
        self.assertEqual(migrations.config_names(chain), {"A": "C", "B": "C"})
        self.assertEqual(migrations.migrate_config("A=1\nK=2\n", chain), ("C=1\nK=2\n", ["A is now C"]))
        self.assertEqual(migrations.migrate_config("B=1\n", chain), ("C=1\n", ["B is now C"]))

    def test_a_chain_that_ends_in_a_removal_removes_the_key(self) -> None:
        chain = (("A", "B"), ("B", ""))
        self.assertEqual(migrations.config_names(chain), {"A": "", "B": ""})
        self.assertEqual(
            migrations.migrate_config("A=1\nK=2\n", chain), ("K=2\n", ["A removed: bosun no longer reads it"])
        )

    def test_renames_that_go_round_are_refused(self) -> None:
        for table in ((("A", "B"), ("B", "A")), (("A", "A"),), (("A", "B"), ("B", "C"), ("C", "B"))):
            with self.subTest(table=table), self.assertRaisesRegex(migrations.MigrationError, "go round"):
                migrations.migrate_config("A=1\n", table)

    def test_an_old_key_in_two_rows_is_refused(self) -> None:
        with self.assertRaisesRegex(migrations.MigrationError, "renamed twice"):
            migrations.config_names((("A", "B"), ("A", "C")))
        for table in ((("", "B"),), (("A", "B C"),), (("A=", "B"),)):
            with self.subTest(table=table), self.assertRaisesRegex(migrations.MigrationError, "name a key"):
                migrations.config_names(table)

    def test_the_config_renames_hold_together(self) -> None:
        migrations.config_names()
        self.assertEqual(
            set(migrations.config_names(migrations.CONFIG_RENAMES)), {o for o, _ in migrations.CONFIG_RENAMES}
        )

    def test_the_daily_event_cap_goes_and_the_hourly_one_says_why(self) -> None:
        given = 'BOSUN_EVENTS_ENABLED="1"\nBOSUN_EVENTS_MAX_PER_DAY="576"\n'
        self.assertEqual(
            migrations.migrate_config(given),
            ('BOSUN_EVENTS_ENABLED="1"\n', ["BOSUN_EVENTS_MAX_PER_DAY removed: bosun no longer reads it"]),
        )
        notes = dict(migrations.added_notes({"BOSUN_EVENTS_MAX_PER_HOUR"}, set(), set()))
        self.assertIn("24 deliveries in any hour", notes["BOSUN_EVENTS_MAX_PER_HOUR"])

    def test_a_name_the_file_sets_already_is_not_set_twice(self) -> None:
        for given in ("OLD=1\nNEW=2\n", "NEW=2\nOLD=1\n"):
            with self.subTest(given=given):
                self.assertEqual(
                    migrations.migrate_config(given, RENAMES),
                    ("NEW=2\n", ["OLD dropped: NEW is already set"]),
                )

    def test_of_two_old_keys_the_one_renamed_fewer_times_is_kept(self) -> None:
        """B is what the bosun before this one read; A, an older name of it, was already ignored."""
        chain = (("A", "B"), ("B", "C"))
        self.assertEqual(
            migrations.migrate_config("A=1\nB=2\n", chain),
            ("C=2\n", ["A dropped: C is already set", "B is now C"]),
        )

    def test_of_two_old_keys_renamed_as_often_the_first_in_the_file_is_kept(self) -> None:
        both = (("A", "C"), ("B", "C"))
        self.assertEqual(
            migrations.migrate_config("A=1\nB=2\n", both),
            ("C=1\n", ["A is now C", "B dropped: C is already set"]),
        )
        self.assertEqual(
            migrations.migrate_config("B=2\nA=1\n", both),
            ("C=2\n", ["B is now C", "A dropped: C is already set"]),
        )

    def test_the_tables_are_read_when_called(self) -> None:
        with mock.patch.object(migrations, "CONFIG_RENAMES", RENAMES):
            self.assertEqual(migrations.migrate_config("OLD=1\n"), ("NEW=1\n", ["OLD is now NEW"]))

    def test_the_config_copy_is_kept_only_when_it_changed(self) -> None:
        env = self.ctx.config_dir / "bosun.env"
        env.write_text("# note\nKEEP=2\n")
        env.chmod(0o600)
        with mock.patch.object(migrations, "CONFIG_RENAMES", RENAMES):
            self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW), [])
            self.assertEqual(sorted(p.name for p in self.ctx.config_dir.iterdir()), ["bosun.env"])
            env.write_text("# note\nOLD=1\nKEEP=2\n")
            said = migrations.write_config(self.ctx.config_dir, NOW)
        self.assertEqual(len(said), 1)
        kept = migrations.config_copy(self.ctx.config_dir, NOW)
        self.assertEqual(kept.name, "bosun.env.pre-update-20261106-093005")
        self.assertEqual(sorted(p.name for p in self.ctx.config_dir.iterdir()), ["bosun.env", kept.name])
        self.assertEqual(kept.read_text(), "# note\nOLD=1\nKEEP=2\n")
        self.assertEqual(env.read_text(), "# note\nNEW=1\nKEEP=2\n")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)

    def test_no_config_file_is_nothing_to_change(self) -> None:
        with mock.patch.object(migrations, "CONFIG_RENAMES", RENAMES):
            self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW), [])
        self.assertEqual(list(self.ctx.config_dir.iterdir()), [])

    def test_a_linked_config_stays_a_link(self) -> None:
        """A bosun.env kept with my dotfiles: its target changes, the link stays, and the copy is kept
        in the config folder."""
        dotfiles = Path(self.tmp.name) / "dotfiles"
        dotfiles.mkdir()
        (dotfiles / "bosun.env").write_text("OLD=1\n")
        env = self.ctx.config_dir / "bosun.env"
        env.symlink_to(dotfiles / "bosun.env")
        with mock.patch.object(migrations, "CONFIG_RENAMES", RENAMES):
            self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW), ["OLD is now NEW"])
        self.assertTrue(env.is_symlink())
        self.assertEqual((dotfiles / "bosun.env").read_text(), "NEW=1\n")
        kept = migrations.config_copy(self.ctx.config_dir, NOW)
        self.assertFalse(kept.is_symlink())
        self.assertEqual(kept.read_text(), "OLD=1\n")
        self.assertEqual(sorted(p.name for p in self.ctx.config_dir.iterdir()), ["bosun.env", kept.name])
        self.assertEqual([p.name for p in dotfiles.iterdir()], ["bosun.env"])


ADDED = (
    migrations.AddedKey(
        "BOSUN_KEEPS", "all", "keeps what it did; name what it needs", "had all, now none: set it"
    ),
    migrations.AddedKey("BOSUN_FRESH", None, "starts at its default now"),
)


class TestAddedKeys(MigrationTest):
    """A key an update adds with the value that keeps what an older install did (CONFIG_ADDED): written
    to bosun.env when the update adds it and the file does not set it, with the backup a rename gets."""

    def setUp(self) -> None:
        super().setUp()
        self.env = self.ctx.config_dir / "bosun.env"
        for table, value in (("CONFIG_ADDED", ADDED), ("CONFIG_RENAMES", RENAMES)):
            patch = mock.patch.object(migrations, table, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_kept_key_written_when_the_update_adds_it(self) -> None:
        self.env.write_text("# mine\nKEEP=2")  # no newline at its end
        said = migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_FRESH", "BOSUN_KEEPS"))
        self.assertEqual(said, ['BOSUN_KEEPS="all" added'])
        self.assertEqual(
            self.env.read_text(),
            "# mine\nKEEP=2\n# Added by bosun update: keeps what it did; name what it needs\n"
            'BOSUN_KEEPS="all"\n',
        )
        self.assertEqual(migrations.assigned_keys(self.ctx.config_dir), {"KEEP", "BOSUN_KEEPS"})
        self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_KEEPS",)), [])

    def test_kept_key_not_written_when_already_set(self) -> None:
        for given in ('export BOSUN_KEEPS=""\n', "OLD=1\n"):
            with (
                self.subTest(given=given),
                mock.patch.object(migrations, "CONFIG_RENAMES", (("OLD", "BOSUN_KEEPS"),)),
            ):
                self.env.write_text(given)
                said = migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_KEEPS",))
                self.assertNotIn('BOSUN_KEEPS="all"', self.env.read_text())
                self.assertFalse(any("added" in line for line in said), said)

    def test_kept_key_not_written_when_not_added(self) -> None:
        """An install that already had the key (its default is what it ran with), or a key without a
        kept value: nothing written, no copy kept."""
        self.env.write_text("KEEP=2\n")
        self.assertEqual(
            migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_FRESH", "BOSUN_OTHER")), []
        )
        self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW), [])
        self.assertEqual(self.env.read_text(), "KEEP=2\n")
        self.assertEqual([p.name for p in self.ctx.config_dir.iterdir()], ["bosun.env"])

    def test_no_bosun_env_is_nothing_written(self) -> None:
        """As for renames: an install without one runs on the defaults, and doctor says so."""
        self.assertEqual(migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_KEEPS",)), [])
        self.assertEqual(list(self.ctx.config_dir.iterdir()), [])
        self.assertEqual(migrations.kept_values(("BOSUN_KEEPS",)), {"BOSUN_KEEPS": "all"})
        self.assertEqual(migrations.keys_to_keep(self.ctx.config_dir, ("BOSUN_KEEPS",)), {})

    def test_one_backup_for_renames_and_added_keys(self) -> None:
        self.env.write_text("OLD=1\n")
        self.env.chmod(0o600)
        said = migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_KEEPS",))
        self.assertEqual(said, ["OLD is now NEW", 'BOSUN_KEEPS="all" added'])
        copy = migrations.config_copy(self.ctx.config_dir, NOW)
        self.assertEqual(sorted(p.name for p in self.ctx.config_dir.iterdir()), ["bosun.env", copy.name])
        self.assertEqual(copy.read_text(), "OLD=1\n")
        self.assertTrue(self.env.read_text().startswith("NEW=1\n# Added by bosun update: "))
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)

    def test_bosun_env_link_target_changes(self) -> None:
        dotfiles = Path(self.tmp.name) / "dotfiles"
        dotfiles.mkdir()
        (dotfiles / "bosun.env").write_text("KEEP=2\n")
        self.env.symlink_to(dotfiles / "bosun.env")
        said = migrations.write_config(self.ctx.config_dir, NOW, ("BOSUN_KEEPS",))
        self.assertEqual(said, ['BOSUN_KEEPS="all" added'])
        self.assertTrue(self.env.is_symlink())
        self.assertTrue((dotfiles / "bosun.env").read_text().endswith('BOSUN_KEEPS="all"\n'))
        copy = migrations.config_copy(self.ctx.config_dir, NOW)
        self.assertFalse(copy.is_symlink())
        self.assertEqual(copy.read_text(), "KEEP=2\n")
        self.assertEqual([p.name for p in dotfiles.iterdir()], ["bosun.env"])

    def test_what_the_plan_says_is_written(self) -> None:
        """keys_to_keep, for the plan: the same keys write_config writes."""
        self.env.write_text("KEEP=2\n")
        self.assertEqual(
            migrations.keys_to_keep(self.ctx.config_dir, ("BOSUN_KEEPS", "BOSUN_FRESH")),
            {"BOSUN_KEEPS": "all"},
        )
        self.env.write_text("BOSUN_KEEPS=x\n")
        self.assertEqual(migrations.keys_to_keep(self.ctx.config_dir, ("BOSUN_KEEPS",)), {})

    def test_a_note_is_said_only_where_it_holds(self) -> None:
        """A kept key's note ("keeps what it did") holds only once the update wrote its value; a key whose
        default applies always has its note."""
        added = ("BOSUN_KEEPS", "BOSUN_FRESH", "BOSUN_OTHER")
        self.assertEqual(
            migrations.added_notes(added, ("BOSUN_KEEPS",)),
            [
                ("BOSUN_KEEPS", "keeps what it did; name what it needs"),
                ("BOSUN_FRESH", "starts at its default now"),
            ],
        )
        self.assertEqual(migrations.added_notes(added, ()), [("BOSUN_FRESH", "starts at its default now")])
        self.assertEqual(migrations.added_notes(("BOSUN_OTHER",), ("BOSUN_OTHER",)), [])

    def test_a_kept_key_left_at_its_default_says_so(self) -> None:
        """With no bosun.env to write it to (<unwritten>), a kept key is at its default, which changed
        what the install did: its unset note says so."""
        added = ("BOSUN_KEEPS", "BOSUN_FRESH")
        self.assertEqual(
            migrations.added_notes(added, (), ("BOSUN_KEEPS",)),
            [("BOSUN_KEEPS", "had all, now none: set it"), ("BOSUN_FRESH", "starts at its default now")],
        )
        self.assertEqual(migrations.keys_unwritten(self.ctx.config_dir, added), ("BOSUN_KEEPS",))
        self.env.write_text("KEEP=2\n")
        self.assertEqual(migrations.keys_unwritten(self.ctx.config_dir, added), ())

    def test_which_kept_keys_bosun_env_does_not_set(self) -> None:
        """What bosun doctor warns of, read as the update reads bosun.env: a key absent, or no bosun.env;
        a key set, even to nothing, is my choice."""
        keys = ("BOSUN_KEEPS", "BOSUN_FRESH")
        unset = [("BOSUN_KEEPS", "had all, now none: set it")]
        self.assertEqual(migrations.unset_notes(self.ctx.config_dir, keys), unset)
        self.env.write_text("KEEP=2\n# BOSUN_KEEPS=all\n")
        self.assertEqual(migrations.unset_notes(self.ctx.config_dir, keys), unset)
        self.env.write_text('KEEP=2\nBOSUN_KEEPS=""\n')
        self.assertEqual(migrations.unset_notes(self.ctx.config_dir, keys), [])
        self.env.write_text("export BOSUN_KEEPS=all\n")
        self.assertEqual(migrations.unset_notes(self.ctx.config_dir, keys), [])
        self.assertEqual(migrations.unset_notes(self.ctx.config_dir, ("BOSUN_FRESH",)), [])

    def test_the_keys_bosun_env_sets_that_bosun_does_not_read(self) -> None:
        """What bosun doctor warns of: a typo, with the key it most likely meant; a key renamed or
        removed, which bosun update changes; nothing for a key bosun reads, or one that is not bosun's."""
        known = ("BOSUN_START_TIME", "BOSUN_CHECKIN_MINUTES")
        renames = (("BOSUN_OLD_TIME", "BOSUN_START_TIME"), ("BOSUN_GONE", ""))
        self.env.write_text(
            "BOSUN_START_TIME=08:00\nexport BOSUN_CHECKIN_MINS=30\nBOSUN_OLD_TIME=07:00\n"
            "BOSUN_GONE=1\nBOSUN_ZZZ=1\nAWS_PROFILE=dev\n# BOSUN_COMMENTED=1\n"
        )
        self.assertEqual(
            migrations.unread_notes(self.ctx.config_dir, known, renames),
            [
                ("BOSUN_CHECKIN_MINS", "bosun does not read it: did you mean BOSUN_CHECKIN_MINUTES?"),
                ("BOSUN_GONE", "no longer used; bosun update changes it in bosun.env"),
                ("BOSUN_OLD_TIME", "renamed to BOSUN_START_TIME; bosun update changes it in bosun.env"),
                ("BOSUN_ZZZ", "bosun does not read it"),
            ],
        )
        self.env.unlink()
        self.assertEqual(migrations.unread_notes(self.ctx.config_dir, known, renames), [])

    def test_the_unset_command(self) -> None:
        """`migrations.py unset --config-dir <dir> <key>...`, which bosun doctor runs: a line per key, its
        note after a tab."""
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(
                migrations.main(
                    ["unset", "--config-dir", str(self.ctx.config_dir), "BOSUN_KEEPS", "BOSUN_FRESH"]
                ),
                0,
            )
        self.assertEqual(out.getvalue(), "BOSUN_KEEPS\thad all, now none: set it\n")
        self.env.write_text("BOSUN_KEEPS=\n")
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            migrations.main(["unset", "--config-dir", str(self.ctx.config_dir), "BOSUN_KEEPS"])
        self.assertEqual(out.getvalue(), "")


class TestRevertConfig(MigrationTest):
    """bosun update --back takes an update's changes to bosun.env back (revert_config): each where it still
    reads as the update wrote it; the rest left, and said."""

    def setUp(self) -> None:
        super().setUp()
        self.env = self.ctx.config_dir / "bosun.env"
        for table, value in (("CONFIG_ADDED", ADDED), ("CONFIG_RENAMES", RENAMES)):
            patch = mock.patch.object(migrations, table, value)
            patch.start()
            self.addCleanup(patch.stop)

    BEFORE = "# mine\nOLD=1\nGONE=3\nKEEP=2"  # no newline at its end, as written by hand
    ADDED_KEYS = ("BOSUN_FRESH", "BOSUN_KEEPS")

    def written(self) -> str:
        return migrations.written_config(self.BEFORE, self.ADDED_KEYS)[0]

    def test_undoing_what_the_update_wrote_gives_back_what_it_read(self) -> None:
        for before in (self.BEFORE, self.BEFORE + "\n", "", 'export OLD="a b"\n', "KEEP=2\n"):
            with self.subTest(before=before):
                now = migrations.written_config(before, self.ADDED_KEYS)[0]
                self.assertEqual(migrations.revert_config(now, before, self.ADDED_KEYS).text, before)

    def test_it_says_each_change_taken_back(self) -> None:
        reverted = migrations.revert_config(self.written(), self.BEFORE, self.ADDED_KEYS)
        self.assertEqual(reverted.said, ("NEW is OLD again", "GONE put back", 'BOSUN_KEEPS="all" removed'))
        self.assertEqual(reverted.left, ())

    def test_a_file_changed_since_keeps_what_was_changed(self) -> None:
        """A line of my own added, a renamed key's value changed, the kept value changed: mine stays."""
        now = self.written().replace("NEW=1", "NEW=5").replace('BOSUN_KEEPS="all"', 'BOSUN_KEEPS="slack"')
        now += "MINE=1\n"
        reverted = migrations.revert_config(now, self.BEFORE, self.ADDED_KEYS)
        self.assertIn("NEW=5\n", reverted.text)
        self.assertIn('BOSUN_KEEPS="slack"\n', reverted.text)
        self.assertIn("MINE=1\n", reverted.text)
        # the kept value was changed since: it stays, and so does the comment above it
        self.assertIn(
            '# Added by bosun update: keeps what it did; name what it needs\nBOSUN_KEEPS="slack"\n',
            reverted.text,
        )
        self.assertTrue(reverted.text.endswith(migrations.PUT_BACK + "GONE=3\n"), reverted.text)
        self.assertEqual(reverted.said, ("GONE put back",))
        self.assertEqual(
            reverted.left,
            (
                "NEW was changed since the update: left as it is (the version gone back to: it reads OLD)",
                (
                    "BOSUN_KEEPS was changed since the update: left as it is (the version gone back to: it "
                    "does not read it)"
                ),
            ),
        )

    def test_a_renamed_last_line_without_a_newline_keeps_a_line_added_since_apart(self) -> None:
        """The update wrote the renamed line with a newline only where a line follows it now: taken back, it
        keeps its own ending, so the line written since is never glued to it."""
        reverted = migrations.revert_config("NEW=1\nMINE=1\n", "OLD=1", ())
        self.assertEqual(reverted.text, "OLD=1\nMINE=1\n")
        self.assertEqual(reverted.said, ("NEW is OLD again",))

    def test_so_too_with_a_kept_value_appended_after_it(self) -> None:
        before = "# mine\nOLD=1"
        now = migrations.written_config(before, self.ADDED_KEYS)[0] + "MINE=1\n"
        reverted = migrations.revert_config(now, before, self.ADDED_KEYS)
        self.assertEqual(reverted.text, "# mine\nOLD=1\nMINE=1\n")
        self.assertEqual(reverted.said, ("NEW is OLD again", 'BOSUN_KEEPS="all" removed'))

    def test_a_kept_value_goes_with_the_comment_above_it(self) -> None:
        now = self.written() + "MINE=1\n"
        reverted = migrations.revert_config(now, self.BEFORE, self.ADDED_KEYS)
        self.assertNotIn("# Added by bosun update", reverted.text)
        self.assertNotIn("BOSUN_KEEPS", reverted.text)

    def test_a_removed_key_set_again_since_is_not_put_back_twice(self) -> None:
        now = self.written() + "GONE=4\n"
        reverted = migrations.revert_config(now, self.BEFORE, self.ADDED_KEYS)
        self.assertEqual(reverted.text.count("GONE="), 1)
        self.assertIn("GONE=4\n", reverted.text)

    def test_writing_it_keeps_the_file_first_and_only_when_it_changes(self) -> None:
        self.env.write_text(self.written())
        self.env.chmod(0o600)
        reverted = migrations.revert_written_config(self.ctx.config_dir, NOW, self.BEFORE, self.ADDED_KEYS)
        self.assertEqual(self.env.read_text(), self.BEFORE)
        copy = migrations.back_copy(self.ctx.config_dir, NOW)
        self.assertEqual(copy.name, "bosun.env.pre-back-20261106-093005")
        self.assertEqual(copy.read_text(), self.written())
        self.assertEqual(oct(self.env.stat().st_mode & 0o777), "0o600")
        self.assertEqual(len(reverted.said), 3)
        copy.unlink()
        again = migrations.revert_written_config(self.ctx.config_dir, NOW, self.BEFORE, self.ADDED_KEYS)
        self.assertEqual(again.said, ())
        self.assertFalse(copy.exists())

    def test_no_config_file_is_nothing_to_take_back(self) -> None:
        reverted = migrations.revert_written_config(self.ctx.config_dir, NOW, self.BEFORE, self.ADDED_KEYS)
        self.assertEqual(reverted, migrations.Reverted("", (), ()))
        self.assertFalse(self.env.exists())

    def test_a_linked_config_stays_a_link_and_its_target_changes(self) -> None:
        target = self.ctx.config_dir / "dotfiles" / "bosun.env"
        target.parent.mkdir()
        target.write_text(self.written())
        self.env.symlink_to(target)
        migrations.revert_written_config(self.ctx.config_dir, NOW, self.BEFORE, self.ADDED_KEYS)
        self.assertTrue(self.env.is_symlink())
        self.assertEqual(target.read_text(), self.BEFORE)


class TestConfigAdded(unittest.TestCase):
    def test_the_registry(self) -> None:
        """Each entry a key with a default in lib/common.sh (a key an update adds), and each kept value
        one that stays as it is between double quotes in bosun.env."""
        common = (Path(__file__).resolve().parents[2] / "lib" / "common.sh").read_text()
        keys = [entry.key for entry in migrations.CONFIG_ADDED]
        self.assertEqual(len(keys), len(set(keys)))
        for entry in migrations.CONFIG_ADDED:
            with self.subTest(key=entry.key):
                self.assertIn(f"\n  {entry.key}=", common)
                self.assertTrue(entry.note and "\n" not in entry.note)
                self.assertEqual(
                    entry.unset is not None, entry.kept is not None
                )  # a kept key says it when unset
                self.assertNotIn("\n", entry.unset or "")
                self.assertNotIn("\t", entry.unset or "")  # bosun doctor reads it after a tab
                if entry.kept is not None:
                    self.assertFalse(set(entry.kept) & set('"$`\\\n'), entry.kept)

    def test_after_the_update_that_brings_ci_infra_retry_it_says_how_to_turn_it_on(self) -> None:
        """The standing class stays off (no kept value); the plan, the summary and bosun doctor say how to
        add it, from a terminal (bosun config refuses BOSUN_STANDING_* from an agent), keeping the others."""
        key = "BOSUN_STANDING_INFRA_RETRIES"
        self.assertEqual(migrations.kept_values((key,)), {})
        [(found, note)] = migrations.added_notes((key, "BOSUN_STANDING_INFRA_RETRY_HOURS"), ())
        self.assertEqual(found, key)
        self.assertIn("ci-infra-retry (off by default)", note)
        self.assertIn("from a terminal", note)
        self.assertIn(
            "bosun config env set 'BOSUN_STANDING_CLASSES=<the classes it names> ci-infra-retry'", note
        )
        wanted = config_change.assignments(["BOSUN_STANDING_CLASSES=pr-housekeeping ci-infra-retry"])
        self.assertEqual(wanted, {"BOSUN_STANDING_CLASSES": "pr-housekeeping ci-infra-retry"})
        known = {"BOSUN_STANDING_CLASSES": ""}
        self.assertIsNone(config_change.env_problem("BOSUN_STANDING_CLASSES", known, (), from_agent=False))
        self.assertIn(
            "from a terminal", config_change.env_problem("BOSUN_STANDING_CLASSES", known, (), True) or ""
        )

    def test_start_at_login_stays_off_for_an_older_install(self) -> None:
        entry = next(e for e in migrations.CONFIG_ADDED if e.key == "BOSUN_START_AT_LOGIN")
        self.assertEqual(entry.kept, "0")
        self.assertIn("BOSUN_START_AT_LOGIN=1", entry.note)
        self.assertIn("starts at login", entry.unset or "")
        self.assertEqual(migrations.kept_values(("BOSUN_START_AT_LOGIN",)), {"BOSUN_START_AT_LOGIN": "0"})

    def test_an_older_install_s_orchestrator_keeps_its_plugins(self) -> None:
        """A new install's orchestrator loads none of my plugins; an older one's kept every one."""
        entry = next(e for e in migrations.CONFIG_ADDED if e.key == "BOSUN_ORCHESTRATOR_PLUGINS")
        self.assertEqual(entry.kept, "all")
        self.assertIn("BOSUN_ORCHESTRATOR_PLUGINS", entry.note)
        self.assertIn("now it loads none", entry.unset or "")
        self.assertEqual(
            migrations.kept_values(("BOSUN_PLUGINS", "BOSUN_ORCHESTRATOR_PLUGINS")),
            {"BOSUN_ORCHESTRATOR_PLUGINS": "all"},
        )

    def test_an_older_install_s_orchestrator_keeps_its_connectors(self) -> None:
        self.assertEqual(
            migrations.kept_values(("BOSUN_CONNECTORS", "BOSUN_ORCHESTRATOR_CONNECTORS")),
            {"BOSUN_ORCHESTRATOR_CONNECTORS": "all"},
        )

    def test_an_older_install_keeps_following_main(self) -> None:
        self.assertEqual(migrations.kept_values(("BOSUN_UPDATE_CHANNEL",)), {"BOSUN_UPDATE_CHANNEL": "main"})
        text = (Path(__file__).resolve().parents[2] / "lib" / "common.sh").read_text()
        self.assertIn('\n  BOSUN_UPDATE_CHANNEL="releases"\n', text)  # a new install follows the releases

    def test_an_older_install_has_neither_the_menu_bar_app_nor_an_always_on_console(self) -> None:
        """Both kept at 0, written to bosun.env once: the update's plan and summary say how to add the app
        and that the console can be a background job, in the one update, and never again."""
        keys = ("BOSUN_MENU_APP", "BOSUN_CONSOLE_ALWAYS")
        self.assertEqual(migrations.kept_values(keys), {"BOSUN_MENU_APP": "0", "BOSUN_CONSOLE_ALWAYS": "0"})
        notes = dict(migrations.added_notes(keys, written=keys))
        self.assertIn("bosun app install", notes["BOSUN_MENU_APP"])
        self.assertIn("BOSUN_MENU_APP=1", notes["BOSUN_MENU_APP"])
        self.assertIn("BOSUN_CONSOLE_ALWAYS=1", notes["BOSUN_CONSOLE_ALWAYS"])
        self.assertEqual(migrations.added_notes(keys, written=()), [])  # once written, never said again
        unset = dict(migrations.added_notes(keys, written=(), unwritten=keys))
        self.assertIn("bosun app install", unset["BOSUN_MENU_APP"])
        root = Path(__file__).resolve().parents[2]
        self.assertIn('\n  BOSUN_MENU_APP="0"\n', (root / "lib" / "common.sh").read_text())
        self.assertIn('\nBOSUN_MENU_APP="0"\n', (root / "examples" / "generic" / "bosun.env").read_text())


class TestValidateUnlocked(MigrationTest):
    def test_validate_unlocked_runs_under_a_held_lock(self) -> None:
        """The freeze holds both stores' exclusive locks while it checks them. flock is per open
        file, so a check that took a lock of its own would wait for its own process for ever."""
        self.from_fixture()
        paths = self.make_knowledge()
        with ledger.lock_at(self.ctx.state_dir, fcntl.LOCK_EX), knowledge_store.locked(paths, write=True):
            found = within_a_second(
                lambda: (ledger.validate_unlocked(self.ctx.state_dir), knowledge.validate_unlocked(paths))
            )
        self.assertEqual(found, ([validation.finding("note", validation.NO_JOURNAL_YET, path="journal")], []))

    def test_validate_unlocked_reads_the_folder_it_is_given(self) -> None:
        """Not the configured ledger: the rehearsal checks its copy in the same process."""
        ledger.configure(Path(self.tmp.name) / "elsewhere")
        (self.ctx.state_dir / "ledger.json").write_text(
            json.dumps({"version": 1, "items": {"review:acme/exporter#1": {"kind": "nope", "state": "x"}}})
        )
        found = ledger.validate_unlocked(self.ctx.state_dir)
        self.assertIn("state", [f["kind"] for f in found])
        self.assertEqual(ledger.validate_unlocked(Path(self.tmp.name) / "elsewhere"), [])
        self.assertFalse((Path(self.tmp.name) / "elsewhere").exists())  # it writes nothing


class TestApplied(unittest.TestCase):
    def test_a_migration_that_ran_reads_back_from_the_update_s_record(self) -> None:
        applied = migrations.Applied("ledger", 1, 2, "412 items migrated: 3 kept: as they were")
        self.assertEqual(applied.as_record(), "ledger 1 -> 2: 412 items migrated: 3 kept: as they were")
        self.assertEqual(migrations.Applied.from_record(applied.as_record()), applied)

    def test_a_line_of_another_shape_is_none(self) -> None:
        for text in ("", "ledger: 412 items migrated", "ledger one -> 2: x"):
            self.assertIsNone(migrations.Applied.from_record(text), text)


class TestAssignedKeys(unittest.TestCase):
    def test_the_keys_bosun_env_sets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            self.assertEqual(migrations.assigned_keys(config), set())
            (config / "bosun.env").write_text("A=1\n  export B=2\n#C=3\nD 4\n")
            self.assertEqual(migrations.assigned_keys(config), {"A", "B"})


class TestUserFileChanges(unittest.TestCase):
    def test_a_change_to_my_own_files_carries_the_version_it_came_in(self) -> None:
        """Its entries carry no version yet, so the plan and bosun doctor would list every entry at every
        update, forever after: the first entry needs that version first."""
        unversioned = [entry for entry in migrations.USER_FILE_CHANGES if len(entry) < 3]
        self.assertEqual(
            unversioned,
            [],
            "USER_FILE_CHANGES gained an entry, but its entries carry no version: give each entry the "
            "version it came in, and have the plan (update_facts.plan_for) and bosun doctor "
            "(update_summary.left_to_me) list only those after the version updated from",
        )


if __name__ == "__main__":
    unittest.main()
