"""lib/adopt.py: `bosun adopt`, over a stand-in agent in the agent table (it asks every agent the same, never
one by name): the preflight's lines, the refusals, the claim with the adoption record, --add's sessions.yml
entry with its backup, and --forget."""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import adopt
import adoption
from agent_files import ClaimError, Conversation, Found, Recorded, Whose


ID = "01a1-1111"
OTHER = "01a1-2222"
SESSIONS = """\
# my windows
sessions:
  - name: acme-docs
    dir: ~/work/acme-docs
"""


class FakeAgent:
    """An agent as the table has it: what it finds, its table of names, who runs what."""

    HARNESS = "fake"
    PROFILE = SimpleNamespace(
        bin_key="BOSUN_FAKE_BIN", display_name="Fake", state_files=("fake-sessions.json",)
    )

    def __init__(self) -> None:
        self.found: dict[str, Found] = {}
        self.table: dict[str, Recorded] = {}
        self.live: dict[str, int] = {}
        self.logged_in = True
        self.trusts = True
        self.refuse = ""

    def find_conversation(self, session_id: str) -> Found:
        return self.found.get(session_id, Found(Conversation(Whose.MISSING)))

    def claim(self, name: str, _window: str, session_id: str, folder: str) -> None:
        if self.refuse:
            raise ClaimError(self.refuse)
        self.table[name] = Recorded(session_id, folder, {"id": session_id, "cwd": folder})

    def on_record(self, name: str) -> Recorded | None:
        return self.table.get(name)

    def unclaim(self, name: str, session_id: str) -> bool:
        if name in self.table and self.table[name].id == session_id:
            del self.table[name]
            return True
        return False

    def names_of(self, session_id: str) -> tuple[str, ...]:
        return tuple(name for name, recorded in self.table.items() if recorded.id == session_id)

    def restore(self, name: str, entry: dict[str, object]) -> None:
        self.table[name] = Recorded(str(entry["id"]), str(entry["cwd"]), dict(entry))

    def live_pid(self, session_id: str) -> int | None:
        return self.live.get(session_id)

    def ready(self) -> bool:
        return self.logged_in

    def trusted(self, _directory: str) -> bool:
        return self.trusts


class AdoptCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.state = self.root / "state"
        self.sessions = self.root / "config" / "sessions.yml"
        self.sessions.parent.mkdir()
        self.sessions.write_text(SESSIONS)
        self.repo = self.root / "work" / "acme-api"
        self.repo.mkdir(parents=True)
        for command in (["init", "-q"], ["remote", "add", "origin", "git@github.com:acme/api.git"]):
            subprocess.run(["git", "-C", str(self.repo), *command], check=True, stdin=subprocess.DEVNULL)
        self.agent = FakeAgent()
        self.agent.found[ID] = Found(
            Conversation(Whose.PERSON), folder=str(self.repo), file="/codex/rollout-1.jsonl"
        )
        self.installed: str | None = "/usr/local/bin/fake"
        agents = mock.patch.object(adopt, "AGENTS", {"fake": self.agent})
        which = mock.patch.object(adopt, "agent_command", self.agent_command)
        for patch in (agents, which):
            patch.start()
            self.addCleanup(patch.stop)

    def agent_command(self, _harness: str) -> str | None:
        return self.installed

    def run_adopt(self, *argv: str, window: str = "acme-api", command: str = "adopt") -> tuple[int, str, str]:
        common = [
            "--state-dir",
            str(self.state),
            "--sessions-file",
            str(self.sessions),
            "--stamp",
            "20261206-1",
        ]
        common += ["--window", window, "--name", window]
        if command == "adopt" and "--id" not in argv:
            common += ["--id", ID]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = adopt.main([command, *common, *argv])
        return status, out.getvalue(), err.getvalue()

    def listed(self, dir_: Path | None = None, harness: str = "fake") -> tuple[str, ...]:
        return ("--kind", "session", "--listed-dir", str(dir_ or self.repo), "--listed-harness", harness)


class PreflightTest(AdoptCase):
    def test_the_dry_run_says_everything_it_checks_and_writes_nothing(self) -> None:
        status, out, err = self.run_adopt("--harness", "fake", "--add", "--mask", "my-org", "--dry-run")
        self.assertEqual((status, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(
            lines[0], f"conversation  {ID}: a person's Fake conversation (/codex/rollout-1.jsonl)"
        )
        self.assertIn("held by       no process", lines)
        self.assertIn(f"folder        {self.repo} (a git repository; origin acme/api)", lines)
        self.assertIn("bosun settings set 'BOSUN_REPO_MASK=my-org acme/api'", out)
        self.assertIn("agent         Fake: /usr/local/bin/fake, logged in", lines)
        self.assertIn("window        acme-api: not in sessions.yml; no conversation on record", lines)
        self.assertIn("would record", out)
        self.assertIn("sessions.yml  would add acme-api's entry", out)
        self.assertIn("                - name: acme-api", out)
        self.assertIn("undo          bosun adopt --forget acme-api", lines)
        self.assertIn("next          bosun refresh acme-api", out)
        self.assertEqual(
            (self.agent.table, self.state.exists(), self.sessions.read_text()), ({}, False, SESSIONS)
        )

    def test_the_mask_line(self) -> None:
        self.assertIn("covers acme/api (empty: every repository)", adopt.mask_line("", "acme/api"))
        self.assertIn("covers acme/api", adopt.mask_line("ACME", "acme/api"))
        self.assertIn("'BOSUN_REPO_MASK=my-org acme/api'", adopt.mask_line(" my-org ", "acme/api"))
        self.assertIn("no origin remote", adopt.mask_line("acme", ""))

    def test_a_logged_out_agent_is_said_not_refused(self) -> None:
        self.agent.logged_in = False
        status, out, _ = self.run_adopt("--harness", "fake", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("NOT logged in", out)
        self.assertIn("next          bosun adopt acme-api 01a1-1111 --harness fake --add", out)

    def test_whether_the_agent_trusts_the_folder_is_said(self) -> None:
        self.assertIn(
            f"trust         Fake trusts {self.repo}", self.run_adopt("--harness", "fake", "--dry-run")[1]
        )
        self.agent.trusts = False
        status, out, _ = self.run_adopt("--harness", "fake", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn(f"does NOT trust {self.repo} yet, so its window would stall at the trust screen", out)
        self.assertIn(f"bosun trust {self.repo} once sessions.yml names the window", out)

    def test_outside_the_mask_the_trust_line_says_any(self) -> None:
        self.agent.trusts = False
        out = self.run_adopt("--harness", "fake", "--dry-run", "--mask", "someone-else")[1]
        self.assertIn(f"bosun trust --any {self.repo} once", out)

    def test_a_trust_question_that_fails_says_nothing_and_stops_nothing(self) -> None:
        def broken(_directory: str) -> bool:
            raise OSError("unreadable")

        self.agent.trusted = broken  # type: ignore[method-assign]
        status, out, _ = self.run_adopt("--harness", "fake", "--dry-run")
        self.assertEqual(status, 0)
        self.assertNotIn("trust ", out.replace("bosun trust", ""))


class RefusedTest(AdoptCase):
    def refused(self, *argv: str, window: str = "acme-api") -> str:
        table, text = dict(self.agent.table), self.sessions.read_text()
        status, _, err = self.run_adopt(*argv, window=window)
        self.assertEqual(status, adopt.REFUSED, err)
        self.assertEqual((self.agent.table, self.sessions.read_text()), (table, text))
        self.assertFalse(adoption.path(self.state).exists())
        return err

    def test_the_window(self) -> None:
        self.assertIn("cannot be a window's name", self.refused("--harness", "fake", window="../x"))
        self.assertIn(
            "orchestrator window",
            self.refused("--kind", "orchestrator", "--listed-dir", "/", "--listed-harness", "fake"),
        )
        self.assertIn("open in bosun's tmux session", self.refused("--harness", "fake", "--window-open"))
        self.assertIn("go with --add", self.refused("--harness", "fake", "--model", "opus"))

    def test_the_agent(self) -> None:
        self.assertIn("say its agent with --harness", self.refused())
        self.assertIn("no agent 'other'", self.refused("--harness", "other"))
        self.assertIn("not codex", self.refused("--harness", "codex", *self.listed()))
        self.installed = None
        self.assertIn("Fake is not installed", self.refused("--harness", "fake"))

    def test_the_conversation(self) -> None:
        self.assertIn("has no conversation", self.refused("--harness", "fake", "--id", OTHER))
        self.assertIn("cannot be a conversation's id", self.refused("--harness", "fake", "--id", "../x"))
        cases = {
            "a subagent's, not a person's": Found(
                Conversation(Whose.HELPER, "a subagent's"), folder=str(self.repo)
            ),
            "cannot tell whose": Found(Conversation(Whose.UNSUPPORTED), folder=str(self.repo)),
            "not this agent's": Found(Conversation(Whose.UNSUPPORTED), problem="not this agent's"),
            "open in pid 77, 88: close it there first (/quit there)": Found(
                Conversation(Whose.PERSON), folder=str(self.repo), holders=(77, 88), close="/quit there"
            ),
            "lsof did not run": Found(Conversation(Whose.PERSON), folder=str(self.repo), holders=None),
        }
        for said, found in cases.items():
            with self.subTest(said=said):
                self.agent.found[ID] = found
                self.assertIn(said, self.refused("--harness", "fake"))

    def test_the_folder(self) -> None:
        self.assertIn("not in acme-api's folder", self.refused(*self.listed(self.root)))
        plain = self.root / "plain"
        plain.mkdir()
        self.agent.found[ID] = Found(Conversation(Whose.PERSON), folder=str(plain))
        self.assertIn("is no git repository", self.refused("--harness", "fake"))
        self.agent.found[ID] = Found(Conversation(Whose.PERSON), folder=str(self.root / "gone"))
        self.assertIn("is not there", self.refused("--harness", "fake"))

    def test_a_conversation_on_record_and_add(self) -> None:
        self.agent.table["acme-api"] = Recorded(OTHER, str(self.repo))
        self.assertIn("--replace puts this one", self.refused(*self.listed()))
        self.agent.live[OTHER] = 4242
        self.assertIn("runs (pid 4242)", self.refused(*self.listed(), "--replace"))
        self.agent.table.clear()
        self.assertIn("adopt it without --add", self.refused(*self.listed(), "--add"))
        self.sessions.write_text("sessions: [{name: acme-docs, dir: /work}]\n")
        self.assertIn("sessions.yml is left as it is", self.refused("--harness", "fake", "--add"))

    def test_an_agent_that_refuses_the_claim_leaves_no_record(self) -> None:
        self.agent.refuse = "cannot adopt this agent's yet"
        status, _, err = self.run_adopt("--harness", "fake")
        self.assertEqual((status, err), (adopt.REFUSED, "refused: cannot adopt this agent's yet\n"))
        self.assertIsNone(adoption.find(self.state, "acme-api"))

    def test_a_record_that_cannot_be_written_leaves_no_claim(self) -> None:
        self.state.mkdir()
        adoption.path(self.state).write_text("{garbled")
        status, _, err = self.run_adopt("--harness", "fake")
        self.assertEqual(status, adopt.REFUSED)
        self.assertIn("adopted.json", err)
        self.assertEqual(self.agent.table, {})
        self.assertEqual(adoption.path(self.state).read_text(), "{garbled")

    def test_a_window_name_with_a_dot_as_bosun_init_refuses(self) -> None:
        self.assertIn("cannot be a window's name", self.refused("--harness", "fake", window="acme.api"))

    def test_a_conversation_another_window_has_on_record(self) -> None:
        self.agent.table["acme-web"] = Recorded(ID, str(self.repo))
        self.assertIn("is acme-web's conversation already", self.refused("--harness", "fake"))
        self.agent.table.clear()
        held = adoption.Adoption("acme-web", "acme-web", "fake", ID, str(self.repo), "2026-12-06", True)
        adoption.put(self.state, held)
        status, _, err = self.run_adopt("--harness", "fake")
        self.assertEqual(status, adopt.REFUSED)
        self.assertIn("is acme-web's conversation already", err)
        self.assertEqual(self.agent.table, {})


class AdoptedTest(AdoptCase):
    def test_add_claims_it_and_writes_the_entry_after_a_backup(self) -> None:
        status, out, err = self.run_adopt(
            "--harness", "fake", "--add", "--model", "gpt-5.5", "--effort", "high"
        )
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(self.agent.table["acme-api"], Recorded(ID, str(self.repo)))
        found = adoption.find(self.state, "acme-api")
        assert found is not None
        self.assertEqual(
            (found.harness, found.id, found.folder, found.greet), ("fake", ID, str(self.repo), True)
        )
        entry = {
            "name": "acme-api",
            "dir": str(self.repo),
            "harness": "fake",
            "model": "gpt-5.5",
            "effort": "high",
        }
        self.assertEqual(dict(found.listed or {}), entry)
        backup = self.sessions.with_name("sessions.yml.pre-init-20261206-1")
        self.assertEqual(backup.read_text(), SESSIONS)
        self.assertTrue(self.sessions.read_text().startswith(SESSIONS))
        self.assertIn("  - name: acme-api\n", self.sessions.read_text())
        self.assertIn(f"(backup: {backup})", out)
        self.assertIn("undo          bosun adopt --forget acme-api", out)

    def test_in_two_steps_the_second_adds_only_the_entry(self) -> None:
        self.assertEqual(self.run_adopt("--harness", "fake")[0], 0)
        self.assertEqual(self.sessions.read_text(), SESSIONS)
        status, out, _ = self.run_adopt("--harness", "fake", "--add")
        self.assertEqual(status, 0)
        self.assertIn("already: acme-api resumes", out)
        self.assertIn("name: acme-api", self.sessions.read_text())

    def test_a_listed_window_and_replace(self) -> None:
        self.agent.table["acme-api"] = Recorded(OTHER, str(self.repo))
        status, _, _ = self.run_adopt(*self.listed(), "--replace", "--harness", "fake")
        self.assertEqual(status, 0)
        self.assertEqual(self.agent.table["acme-api"].id, ID)
        self.assertEqual(self.sessions.read_text(), SESSIONS)

    def test_a_sessions_yml_write_that_fails_takes_the_claim_back(self) -> None:
        before = {"id": OTHER, "cwd": str(self.repo), "prompts": 3}
        self.agent.table["acme-api"] = Recorded(OTHER, str(self.repo), before)
        with mock.patch.object(adopt, "write_sessions", side_effect=PermissionError("read-only")):
            status, _, err = self.run_adopt("--harness", "fake", "--add", "--replace")
        self.assertEqual(status, adopt.REFUSED)
        self.assertIn("read-only", err)
        self.assertEqual(dict(self.agent.table["acme-api"].entry), before)
        self.assertIsNone(adoption.find(self.state, "acme-api"))


class ForgetTest(AdoptCase):
    def forget(self, *argv: str) -> tuple[int, str, str]:
        return self.run_adopt(*argv, command="forget")

    def test_forget_takes_back_the_record_the_table_and_its_own_entry(self) -> None:
        self.run_adopt("--harness", "fake", "--add")
        status, out, _ = self.forget("--kind", "session", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("would take", out)
        self.assertIn("acme-api", self.sessions.read_text())
        status, out, err = self.forget("--kind", "session")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(self.sessions.read_text(), SESSIONS)
        self.assertEqual(self.agent.table, {})
        self.assertIsNone(adoption.find(self.state, "acme-api"))
        self.assertIn(f"undo          bosun adopt acme-api {ID} --harness fake --add", out)

    def test_forget_after_replace_puts_back_what_it_replaced(self) -> None:
        before = {"id": OTHER, "cwd": str(self.repo), "prompts": 5}
        self.agent.table["acme-api"] = Recorded(OTHER, str(self.repo), before)
        status, out, _ = self.run_adopt(*self.listed(), "--replace", "--harness", "fake")
        self.assertEqual(status, 0)
        self.assertIn(f"undo          bosun adopt --forget acme-api  (puts {OTHER} back)", out)
        status, out, err = self.forget("--kind", "session")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(dict(self.agent.table["acme-api"].entry), before)
        self.assertIsNone(adoption.find(self.state, "acme-api"))
        self.assertIn(f"put back {OTHER} as acme-api's conversation", out)
        self.assertIn(f"undo          bosun adopt acme-api {ID} --harness fake --replace", out)

    def test_forget_after_replacing_an_adoption_puts_that_adoption_back(self) -> None:
        self.agent.found[OTHER] = Found(Conversation(Whose.PERSON), folder=str(self.repo))
        self.assertEqual(self.run_adopt(*self.listed(), "--harness", "fake", "--id", OTHER)[0], 0)
        self.assertEqual(self.run_adopt(*self.listed(), "--harness", "fake", "--replace")[0], 0)
        self.assertEqual(self.forget("--kind", "session")[0], 0)
        self.assertEqual(self.agent.table["acme-api"].id, OTHER)
        found = adoption.find(self.state, "acme-api")
        self.assertEqual(found.id if found else None, OTHER)

    def test_adopting_what_the_table_has_already_puts_nothing_aside_for_forget_to_put_back(self) -> None:
        self.agent.table["acme-api"] = Recorded(ID, str(self.repo), {"id": ID, "cwd": str(self.repo)})
        status, out, _ = self.run_adopt(*self.listed(), "--replace", "--harness", "fake")
        self.assertEqual(status, 0)
        self.assertNotIn("puts", out.split("undo")[1].splitlines()[0])
        self.assertEqual(self.run_adopt(*self.listed(), "--harness", "fake")[0], 0)  # again: changes nothing
        status, out, _ = self.forget("--kind", "session")
        self.assertEqual(status, 0)
        self.assertEqual(self.agent.table, {})
        self.assertIsNone(adoption.find(self.state, "acme-api"))
        self.assertIn("acme-api's next start begins a new conversation", out)
        self.assertNotIn("--replace", out)

    def test_forget_leaves_what_it_replaced_where_another_window_has_it_now(self) -> None:
        self.agent.table["acme-api"] = Recorded(OTHER, str(self.repo), {"id": OTHER, "cwd": str(self.repo)})
        self.assertEqual(self.run_adopt(*self.listed(), "--replace", "--harness", "fake")[0], 0)
        self.agent.table["acme-web"] = Recorded(OTHER, str(self.repo), {"id": OTHER, "cwd": str(self.repo)})
        status, out, _ = self.forget("--kind", "session")
        self.assertEqual(status, 0)
        self.assertNotIn("acme-api", self.agent.table)
        self.assertIn(f"{OTHER} is acme-web's conversation now, so it is not put back", out)
        self.assertIn("acme-api's next start begins a new conversation", out)
        self.assertIn(f"undo          bosun adopt acme-api {ID} --harness fake\n", out)

    def test_forget_with_nothing_replaced_says_the_next_start_is_a_new_conversation(self) -> None:
        self.run_adopt(*self.listed(), "--harness", "fake")
        out = self.forget("--kind", "session")[1]
        self.assertIn("acme-api's next start begins a new conversation, never this one again", out)

    def test_an_entry_it_did_not_write_stays(self) -> None:
        self.run_adopt(*self.listed(), "--harness", "fake")
        status, out, _ = self.forget("--kind", "session")
        self.assertEqual(status, 0)
        self.assertIn("it stays: bosun adopt did not add it", out)
        self.assertEqual(self.sessions.read_text(), SESSIONS)

    def test_refused_for_a_changed_entry_a_running_conversation_or_none(self) -> None:
        self.assertIn("no adopted conversation", self.forget()[2])
        self.run_adopt("--harness", "fake", "--add")
        self.sessions.write_text(self.sessions.read_text().replace("harness: fake", "harness: claude"))
        self.assertIn("take acme-api's entry out yourself first", self.forget("--kind", "session")[2])
        self.agent.found[ID] = Found(Conversation(Whose.PERSON), folder=str(self.repo), holders=(99,))
        self.assertIn("open in pid 99", self.forget("--kind", "session")[2])
        self.assertIn("open in bosun's tmux session", self.forget("--kind", "session", "--window-open")[2])
        self.assertIsNotNone(adoption.find(self.state, "acme-api"))


if __name__ == "__main__":
    unittest.main()
