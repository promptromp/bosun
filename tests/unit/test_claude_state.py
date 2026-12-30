"""Unit tests for lib/claude_state.py (Claude Code's files) and the bosun-resolve command."""

from __future__ import annotations

import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
import agent_files  # noqa: E402
import claude_state  # noqa: E402
import claude_state as resolve  # noqa: E402  (most tests exercise the lookup)
import signals  # noqa: E402


loader = importlib.machinery.SourceFileLoader("bosun_resolve", str(ROOT / "libexec" / "bosun-resolve"))
sys.dont_write_bytecode = True  # no __pycache__ next to the command in libexec/
spec = importlib.util.spec_from_loader("bosun_resolve", loader)
assert spec is not None
resolve_command = importlib.util.module_from_spec(spec)
loader.exec_module(resolve_command)

WORKDIR = "/work/repo"
RECORDED_TRANSCRIPT = ROOT / "tests" / "fixtures" / "claude" / "prompts" / "2.1.332" / "payloads"
RECORDED_TRANSCRIPT = (
    RECORDED_TRANSCRIPT / "perm-digit--transcript.json"
)  # a terminal conversation, as recorded


class ResolveTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        patches: list[Any] = [
            mock.patch.object(resolve, "PROJECTS_DIR", root / "projects"),
            mock.patch.object(resolve, "LIVE_SESSIONS_DIR", root / "sessions"),
            mock.patch.object(resolve, "CONFIG_FILE", root / "claude.json"),
            mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": str(root / "state")}),
        ]
        self.root = root
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        resolve.LIVE_SESSIONS_DIR.mkdir(parents=True)
        self.project = resolve.project_dir(WORKDIR)
        self.project.mkdir(parents=True)

    def transcript(self, session_id: str, *titles: str, age: float = 0) -> Path:
        path = self.project / f"{session_id}.jsonl"
        lines = [json.dumps({"type": "user"})]
        lines += [
            json.dumps({"type": "custom-title", "customTitle": t, "sessionId": session_id}) for t in titles
        ]
        path.write_text("\n".join(lines) + "\n")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def registry(self, name: str, **entry: object) -> None:
        (resolve.LIVE_SESSIONS_DIR / f"{name}.json").write_text(json.dumps(entry))

    def main(self, *argv: str) -> tuple[int, str]:
        """Run the `bosun resolve` command line."""
        with mock.patch("sys.stdout", io.StringIO()) as out, mock.patch("sys.stderr", io.StringIO()):
            code = resolve_command.main(list(argv))
        return code, out.getvalue().strip()


class NamesTest(ResolveTestCase):
    def test_resolve_reads_only_the_record(self) -> None:
        self.transcript("s1", "bosun")
        self.assertIsNone(resolve.resolve(WORKDIR, "bosun"))
        resolve.remember("bosun", "s1", WORKDIR, "orchestrator")
        self.assertEqual(resolve.resolve(WORKDIR, "bosun"), "s1")
        self.assertEqual(
            resolve.known_names(),
            {"bosun": {"id": "s1", "cwd": os.path.realpath(WORKDIR), "window": "orchestrator"}},
        )

    def test_resolve_ignores_hand_started_same_title(self) -> None:
        self.transcript("mine", "bosun", age=100)
        resolve.remember("bosun", "mine", WORKDIR, "orchestrator")
        self.transcript("by-hand", "bosun", age=1)  # newer, same title, not bosun's
        self.assertEqual(resolve.resolve(WORKDIR, "bosun"), "mine")

    def test_resolve_needs_same_folder_and_transcript(self) -> None:
        resolve.remember("alpha", "gone", WORKDIR, "alpha")
        self.assertIsNone(resolve.resolve(WORKDIR, "alpha"))  # no transcript
        self.transcript("s1", "alpha")
        resolve.remember("alpha", "s1", WORKDIR, "alpha")
        self.assertIsNone(resolve.resolve("/work/other", "alpha"))  # another folder
        self.assertEqual(resolve.resolve(WORKDIR, "alpha"), "s1")

    def test_resolve_with_garbled_record(self) -> None:
        self.transcript("s1", "alpha")
        resolve.names_path().parent.mkdir(parents=True, exist_ok=True)
        resolve.names_path().write_text("{not json")
        self.assertIsNone(resolve.resolve(WORKDIR, "alpha"))
        self.assertEqual(resolve.known_names(), {})
        resolve.names_path().write_text(json.dumps({"alpha": "s1"}))  # an entry that is not an object
        self.assertIsNone(resolve.resolve(WORKDIR, "alpha"))

    def test_resolve_writes_nothing(self) -> None:
        self.transcript("s1", "bosun")
        signals = self.root / "state" / "signals"
        signals.mkdir(parents=True)
        line = {"event": "SessionStart", "session_id": "s1", "cwd": WORKDIR, "source": "startup"}
        (signals / "bosun.jsonl").write_text(json.dumps(line) + "\n")
        self.assertIsNone(resolve.resolve(WORKDIR, "bosun"))
        self.assertFalse(resolve.names_path().exists())

    def test_remember_keeps_other_entries_under_lock(self) -> None:
        """remember reads and replaces the record with its lock held, so a second writer waits for it and
        reads what it wrote, and keeps the entries already there."""
        resolve.remember("a", "s1", WORKDIR, "alpha")
        lock = resolve.names_path().with_name(resolve.NAMES_LOCK)
        held_at: list[str] = []

        def probe(step: str) -> None:
            """Note <step> if another open file cannot take the lock now: it is held."""
            with lock.open("a") as other:
                try:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    held_at.append(step)

        read, write = resolve.known_names, agent_files.write_atomically

        def probed_read() -> dict[str, Any]:
            probe("read")
            return read()

        def probed_write(path: Path, text: str, mode: int | None = None) -> None:
            probe("write")
            write(path, text, mode)

        with (
            mock.patch.object(resolve, "known_names", probed_read),
            mock.patch.object(resolve, "write_atomically", probed_write),
        ):
            resolve.remember("b", "s2", WORKDIR, "beta")
        self.assertEqual(held_at, ["read", "write"])
        self.assertEqual(set(resolve.known_names()), {"a", "b"})

    def test_new_id_is_a_uuid(self) -> None:
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(resolve.main(["new-id"]), 0)
        self.assertEqual(str(uuid.UUID(out.getvalue().strip())), out.getvalue().strip())

    def test_exit_codes(self) -> None:
        self.assertEqual(self.main(WORKDIR, "missing")[0], agent_files.NOT_FOUND)
        self.assertEqual(self.main(WORKDIR)[0], 2)
        code, out = self.main("--help")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Usage: bosun resolve <workdir> <name>"), out)

    def test_the_command_answers_from_the_record(self) -> None:
        self.transcript("s1", "alpha")
        self.assertEqual(self.main(WORKDIR, "alpha")[0], agent_files.NOT_FOUND)
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(resolve.main(["remember", "alpha", "s1", WORKDIR, "alpha"]), 0)
        self.assertEqual(self.main(WORKDIR, "alpha"), (0, "s1"))

    def test_list(self) -> None:
        self.transcript("s1", "alpha")
        self.assertEqual(self.main(WORKDIR, "--list"), (0, "s1  alpha"))


class KeepAdoptTest(ResolveTestCase):
    """A window an older bosun launched has no entry: keep takes the running agent's conversation, adopt the
    newest one bosun's own SessionStart signals name, each only when the name has no entry."""

    def signal(self, window: str, session: str) -> None:
        payload = {"hook_event_name": signals.SESSION_START, "session_id": session, "source": "startup"}
        line = signals.signal_from(payload, datetime.now(UTC))
        assert line is not None
        signals.append(self.root / "state", window, line, 1 << 20)

    def test_adopt_only_same_folder_and_title(self) -> None:
        other = resolve.project_dir("/work/other")
        other.mkdir(parents=True)
        title = {"type": "custom-title", "customTitle": "bosun"}
        (other / "elsewhere.jsonl").write_text(json.dumps(title) + "\n")
        self.transcript("older", "bosun")
        self.transcript("mine", "bosun")
        self.transcript("renamed", "bosun", "other")
        for session in ("older", "mine", "elsewhere", "renamed"):
            self.signal("bosun", session)
        self.assertEqual(resolve.adopt("bosun", WORKDIR, "bosun"), "mine")
        entry = resolve.known_names()["bosun"]
        self.assertEqual(entry, {"id": "mine", "cwd": os.path.realpath(WORKDIR), "window": "bosun"})
        self.assertEqual(resolve.resolve(WORKDIR, "bosun"), "mine")

    def test_adopt_finds_nothing_without_signals(self) -> None:
        self.transcript("mine", "bosun")
        self.assertIsNone(resolve.adopt("bosun", WORKDIR, "bosun"))
        self.signal("another-window", "mine")
        self.assertIsNone(resolve.adopt("bosun", WORKDIR, "bosun"))
        self.assertFalse(resolve.names_path().exists())

    def test_adopt_leaves_an_existing_entry(self) -> None:
        self.transcript("recorded", "bosun")
        self.transcript("newer", "bosun")
        resolve.remember("bosun", "recorded", WORKDIR, "bosun")
        self.signal("bosun", "newer")
        self.assertIsNone(resolve.adopt("bosun", WORKDIR, "bosun"))
        self.assertEqual(resolve.known_names()["bosun"]["id"], "recorded")

    def test_a_forgotten_adoption_is_not_taken_back_from_the_window_s_signals(self) -> None:
        self.transcript("adopted", "bosun")  # it ran in the window, which titled it
        self.signal("bosun", "adopted")
        resolve.claim("bosun", "bosun", "adopted", WORKDIR)
        self.assertTrue(resolve.unclaim("bosun", "adopted"))
        self.assertIsNone(resolve.on_record("bosun"))
        self.assertIsNone(resolve.resolve(WORKDIR, "bosun"))
        self.assertIsNone(
            resolve.adopt("bosun", WORKDIR, "bosun")
        )  # the window's next start begins a new one
        self.assertFalse(resolve.keep("bosun", WORKDIR, "bosun", "adopted"))
        self.assertEqual(resolve.names_of("adopted"), ())
        resolve.remember("bosun", "new", WORKDIR, "bosun")  # which its launch records as ever
        self.assertEqual(resolve.known_names()["bosun"]["id"], "new")

    def test_keep_only_without_entry(self) -> None:
        self.transcript("running", "alpha")
        self.transcript("later", "alpha")
        self.assertFalse(resolve.keep("alpha", WORKDIR, "alpha", "gone"))  # no transcript in the folder
        self.assertFalse(resolve.keep("alpha", WORKDIR, "alpha", "../running"))  # not a session id
        self.assertFalse(resolve.keep("alpha", WORKDIR, "", "running"))
        self.assertFalse(resolve.names_path().exists())
        self.assertTrue(resolve.keep("alpha", WORKDIR, "alpha", "running"))
        self.assertEqual(
            resolve.known_names(),
            {"alpha": {"id": "running", "cwd": os.path.realpath(WORKDIR), "window": "alpha"}},
        )
        self.assertFalse(resolve.keep("alpha", WORKDIR, "alpha", "later"))  # it has an entry now
        self.assertEqual(resolve.resolve(WORKDIR, "alpha"), "running")

    def test_keep_and_adopt_leave_a_stale_entry(self) -> None:
        """Once: a name with any entry is never kept or adopted again, also one whose transcript is not there
        (the id a /clear moved it to has none until its first turn), nor one of another folder."""
        self.transcript("running", "alpha")
        self.signal("alpha", "running")
        resolve.remember("alpha", "after-clear", WORKDIR, "alpha")
        self.assertFalse(resolve.keep("alpha", WORKDIR, "alpha", "running"))
        self.assertFalse(resolve.keep("alpha", WORKDIR, "alpha", "running", dry_run=True))
        self.assertIsNone(resolve.adopt("alpha", WORKDIR, "alpha"))
        self.assertIsNone(resolve.adopt("alpha", WORKDIR, "alpha", dry_run=True))
        self.assertEqual(resolve.known_names()["alpha"]["id"], "after-clear")
        resolve.remember("alpha", "running", "/work/other", "alpha")
        self.assertIsNone(resolve.adopt("alpha", WORKDIR, "alpha"))
        self.assertEqual(resolve.known_names()["alpha"]["cwd"], os.path.realpath("/work/other"))

    def test_dry_run_answers_without_writing(self) -> None:
        self.transcript("running", "alpha")
        self.signal("alpha", "running")
        self.assertTrue(resolve.keep("alpha", WORKDIR, "alpha", "running", dry_run=True))
        self.assertEqual(resolve.adopt("alpha", WORKDIR, "alpha", dry_run=True), "running")
        self.assertFalse(resolve.names_path().exists())

    def test_adopt_reads_each_transcript_once(self) -> None:
        self.transcript("renamed", "bosun", "other")
        for _ in range(3):
            self.signal("bosun", "renamed")
        with mock.patch.object(resolve, "titled_here", wraps=resolve.titled_here) as titled:
            self.assertIsNone(resolve.adopt("bosun", WORKDIR, "bosun"))
        self.assertEqual(titled.call_count, 1)


class FollowTest(ResolveTestCase):
    """The SessionStart hook moves a window's entry to the conversation that follows a /clear, and to nothing
    else: a /resume to another conversation inside the window is not bosun's."""

    def payload(self, source: str, session: str, cwd: str = WORKDIR) -> dict[str, Any]:
        return {"hook_event_name": "SessionStart", "source": source, "session_id": session, "cwd": cwd}

    def test_follow_moves_id_on_clear(self) -> None:
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "after")), "moved")
        self.assertEqual(
            resolve.known_names(),
            {"alpha": {"id": "after", "cwd": os.path.realpath(WORKDIR), "window": "alpha"}},
        )
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "after")), "same")

    def test_follow_ignores_resume_source(self) -> None:
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        record = resolve.names_path().read_text()
        for source in [s for s in ("resume", "startup", "compact", "") if s not in resolve.FOLLOWED_SOURCES]:
            self.assertEqual(resolve.follow("alpha", "alpha", self.payload(source, "other")), "not followed")
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "")), "not followed")
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "../x")), "not followed")
        self.assertEqual(resolve.names_path().read_text(), record)

    def test_follow_ignores_other_folder(self) -> None:
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        self.assertEqual(
            resolve.follow("alpha", "alpha", self.payload("clear", "after", "/work/other")), "other folder"
        )
        payload = self.payload("clear", "after")
        del payload["cwd"]
        self.assertEqual(resolve.follow("alpha", "alpha", payload), "other folder")
        self.assertEqual(resolve.known_names()["alpha"]["id"], "before")

    def test_follow_moves_id_on_clear_inside_worktrees_folder(self) -> None:
        """A repo window works in <repo>.worktrees/...: a /clear there is its own, and the entry keeps its
        folder."""
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        inside = WORKDIR + ".worktrees/fix-export"
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "after", inside)), "moved")
        self.assertEqual(
            resolve.known_names(),
            {"alpha": {"id": "after", "cwd": os.path.realpath(WORKDIR), "window": "alpha"}},
        )

    def test_follow_ignores_folder_with_similar_prefix(self) -> None:
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        for cwd in (WORKDIR + ".worktreesX/fix", WORKDIR + "-other", WORKDIR + "2"):
            with self.subTest(cwd=cwd):
                self.assertEqual(
                    resolve.follow("alpha", "alpha", self.payload("clear", "after", cwd)), "other folder"
                )
        self.assertEqual(resolve.known_names()["alpha"]["id"], "before")

    def test_follow_without_entry_records_nothing(self) -> None:
        self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "after")), "no entry")
        self.assertFalse(resolve.names_path().exists())

    def test_follow_reads_and_writes_under_one_hold_of_the_lock(self) -> None:
        """/clear arriving while a launch writes: the check and the write are one hold of the lock."""
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        holds: list[str] = []
        locked = resolve.names_locked

        def counted() -> Any:
            holds.append("hold")
            return locked()

        with mock.patch.object(resolve, "names_locked", counted):
            self.assertEqual(resolve.follow("alpha", "alpha", self.payload("clear", "after")), "moved")
        self.assertEqual(holds, ["hold"])

    def test_follow_command_line(self) -> None:
        """The hook's command: payload on stdin, one line out, exit 0 whatever came in."""
        resolve.remember("alpha", "before", WORKDIR, "alpha")
        argv = ["follow", "--window", "alpha", "--conversation", "alpha"]
        for stdin, said in (
            (json.dumps(self.payload("clear", "after")), "moved"),
            ("{broken", "not followed"),
            ("[]", "not followed"),
        ):
            with (
                mock.patch("sys.stdin", io.StringIO(stdin)),
                mock.patch("sys.stdout", io.StringIO()) as out,
            ):
                self.assertEqual(resolve.main(argv), 0)
            self.assertEqual(out.getvalue().count("\n"), 1)
            self.assertIn(said, out.getvalue())
        self.assertEqual(resolve.known_names()["alpha"]["id"], "after")
        with (
            mock.patch("sys.stdin", io.StringIO(json.dumps(self.payload("clear", "later")))),
            mock.patch("sys.stdout", io.StringIO()) as out,
            mock.patch.object(resolve, "write_atomically", side_effect=OSError("disk full")),
        ):
            self.assertEqual(resolve.main(argv), 0)
        self.assertTrue(out.getvalue().startswith("ERROR: "), out.getvalue())
        resolve.remember("root", "before", "/", "root")  # "/" has no name to make a worktrees folder of
        with (
            mock.patch("sys.stdin", io.StringIO(json.dumps(self.payload("clear", "after", "/work")))),
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            self.assertEqual(resolve.main(["follow", "--window", "root", "--conversation", "root"]), 0)
        self.assertTrue(out.getvalue().startswith("ERROR: "), out.getvalue())
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(resolve.main(["follow", "--window", "alpha"]), agent_files.USAGE)


class LiveTest(ResolveTestCase):
    def test_a_running_holder_is_found(self) -> None:
        self.registry("live", pid=os.getpid(), sessionId="S")
        self.assertEqual(self.main("--live", "S"), (0, str(os.getpid())))

    def test_dead_pids_and_malformed_entries_are_ignored(self) -> None:
        self.registry("dead", pid=2**22 + 12345, sessionId="S")
        self.registry("bad", sessionId="S")
        (resolve.LIVE_SESSIONS_DIR / "junk.json").write_text("{not json")
        self.assertEqual(self.main("--live", "S")[0], agent_files.NOT_FOUND)

    def test_a_reused_pid_is_stale(self) -> None:
        # This process started long after 1970, so the record cannot be its own.
        self.registry("stale", pid=os.getpid(), sessionId="S", startedAt=1000)
        self.assertEqual(self.main("--live", "S")[0], agent_files.NOT_FOUND)

    def test_a_record_written_after_the_process_started_is_live(self) -> None:
        self.registry("ok", pid=os.getpid(), sessionId="S", startedAt=int(time.time() * 1000))
        self.assertEqual(self.main("--live", "S"), (0, str(os.getpid())))


class ReceivedTest(ResolveTestCase):
    """received: whether a message `bosun send` pasted reached the session, though it still shows in the
    input line (a busy Claude Code queues it there). The shapes are Claude Code 2.1.337's, from a live
    transcript."""

    SENT = "Update to ledger item task:2026-12-05/abc123: the merge queue dropped #7.\n\nRebase it on main."
    PASTED = f'<pasted_content id="3258">\n{SENT}\n</pasted_content id="3258">'
    SINCE = datetime(2026, 12, 5, 12, 26, 14, tzinfo=UTC)

    def write(self, *entries: dict[str, Any]) -> dict[str, Any]:
        path = self.project / "s-1.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries))
        return {"cwd": WORKDIR, "sessionId": "s-1"}

    def queue(self, operation: str, at: str, content: str | None = None) -> dict[str, Any]:
        entry: dict[str, Any] = {"type": "queue-operation", "operation": operation, "timestamp": at}
        if content is not None:
            entry["content"] = content
        return entry

    def test_queued_while_busy_counts(self) -> None:
        for operation in ("enqueue", "remove"):
            with self.subTest(operation=operation):
                record = self.write(self.queue(operation, "2026-12-05T12:26:15.622Z", self.PASTED))
                self.assertTrue(resolve.received(record, self.SENT, self.SINCE))

    def test_a_prompt_of_its_own_counts(self) -> None:
        prompt = {
            "type": "user",
            "timestamp": "2026-12-05T12:26:16Z",
            "message": {"role": "user", "content": self.PASTED},
        }
        self.assertTrue(resolve.received(self.write(prompt), self.SENT, self.SINCE))

    def test_an_earlier_send_another_text_or_a_notification_does_not(self) -> None:
        earlier = self.queue("enqueue", "2026-12-05T12:20:00Z", self.PASTED)
        other = self.queue(
            "enqueue",
            "2026-12-05T12:26:15Z",
            '<pasted_content id="1">\nsomething else\n</pasted_content id="1">',
        )
        picked = self.queue("dequeue", "2026-12-05T12:26:15.7Z")
        for entries in ((earlier,), (earlier, other, picked)):
            with self.subTest(entries=len(entries)):
                self.assertFalse(resolve.received(self.write(*entries), self.SENT, self.SINCE))
        self.assertFalse(resolve.received(self.write(), self.SENT, self.SINCE))  # no transcript entry at all
        self.assertFalse(resolve.received({"cwd": WORKDIR}, self.SENT, self.SINCE))  # no session to read
        self.assertFalse(resolve.received(self.write(earlier), "  ", self.SINCE))

    def test_whitespace_runs_match_as_one(self) -> None:
        record = self.write(self.queue("enqueue", "2026-12-05T12:26:15Z", self.PASTED))
        self.assertTrue(resolve.received(record, self.SENT.replace("\n\n", "\n") + "\n", self.SINCE))


class RecordsTest(ResolveTestCase):
    def test_registered_and_field(self) -> None:
        self.registry(str(os.getpid()), pid=os.getpid(), status="idle", version="2.0")
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(resolve.main(["registered", "1", str(os.getpid())]), 0)
            self.assertEqual(resolve.main(["field", str(os.getpid()), "status"]), 0)
        self.assertEqual(out.getvalue().split(), [str(os.getpid()), "idle"])
        self.assertEqual(resolve.main(["field", str(os.getpid()), "missing"]), agent_files.NOT_FOUND)
        self.assertEqual(resolve.main(["registered", "1"]), agent_files.NOT_FOUND)

    def test_a_record_a_crashed_claude_left_is_no_agent(self) -> None:
        # After a crash (or a power loss) the record stays; its pid may now be another process under a pane.
        mine, dead = str(os.getpid()), str(2**22 + 12345)
        self.registry(mine, pid=os.getpid(), status="idle", startedAt=1000)  # this process started after 1970
        self.registry(dead, pid=int(dead), status="idle")
        self.registry("partial", status="idle")
        self.assertIsNone(resolve.registered([mine, dead, "partial"]))
        self.registry(mine, pid=os.getpid(), status="idle", startedAt=int(time.time() * 1000))
        self.assertEqual(resolve.registered([dead, mine]), mine)


class WhoseTest(ResolveTestCase):
    """Whose a Claude Code conversation is, by its id: a person's when its messages came from the terminal
    (entrypoint "cli", as in the transcript the live suite recorded on 2.1.332), a script's when from
    `claude -p` or the Agent SDK (entrypoint "sdk-..."), a subagent's when they are a sidechain."""

    def write(self, session_id: str, entries: list[dict[str, Any]]) -> None:
        (self.project / f"{session_id}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))

    def recorded(self, **changed: object) -> list[dict[str, Any]]:
        """The recorded transcript, with <changed> in every entry that says where its messages came from."""
        entries = json.loads(RECORDED_TRANSCRIPT.read_text())
        return [{**entry, **changed} if "entrypoint" in entry else entry for entry in entries]

    def test_a_terminal_conversation_is_a_person_s(self) -> None:
        session_id = str(uuid.uuid4())
        self.write(session_id, self.recorded())
        self.assertEqual(
            resolve.whose_conversation(session_id), agent_files.Conversation(agent_files.Whose.PERSON)
        )

    def test_adopt_finds_a_person_s_conversation_with_its_folder_and_holder(self) -> None:
        session_id = str(uuid.uuid4())
        self.write(session_id, self.recorded(cwd=WORKDIR))
        found = resolve.find_conversation(session_id)
        self.assertEqual(found.conversation.whose, agent_files.Whose.PERSON)
        self.assertEqual((found.folder, found.file), (WORKDIR, str(self.project / f"{session_id}.jsonl")))
        self.assertEqual((found.holders, found.problem), ((), ""))
        with mock.patch.object(resolve, "live_pid", return_value=4242):  # its running-session record
            self.assertEqual(resolve.find_conversation(session_id).holders, (4242,))

    def test_adopt_says_a_transcript_outside_its_folder_s_project_cannot_be_resumed_there(self) -> None:
        session_id = str(uuid.uuid4())
        self.write(session_id, self.recorded(cwd="/work/elsewhere"))
        self.assertIn("project folder", resolve.find_conversation(session_id).problem)
        self.assertEqual(
            resolve.find_conversation(str(uuid.uuid4())).conversation.whose, agent_files.Whose.MISSING
        )

    def test_names_of_and_restore(self) -> None:
        session_id = str(uuid.uuid4())
        resolve.claim("acme-api", "acme-api", session_id, WORKDIR)
        resolve.claim("acme-web", "acme-web", "another", WORKDIR)
        self.assertEqual(resolve.names_of(session_id), ("acme-api",))
        entry = dict(resolve.known_names()["acme-web"])
        recorded = resolve.on_record("acme-web")
        self.assertEqual(dict(recorded.entry) if recorded else None, entry)
        resolve.unclaim("acme-web", "another")
        resolve.restore("acme-web", entry)
        self.assertEqual(resolve.known_names()["acme-web"], entry)

    def test_claim_records_it_under_its_lock_and_unclaim_takes_only_that_one_back(self) -> None:
        session_id = str(uuid.uuid4())
        resolve.claim("acme-api", "acme-api", session_id, WORKDIR)
        recorded = resolve.on_record("acme-api")
        self.assertEqual(recorded.id if recorded else None, session_id)
        self.assertEqual(resolve.known_names()["acme-api"]["window"], "acme-api")
        self.assertFalse(resolve.unclaim("acme-api", str(uuid.uuid4())))
        self.assertTrue(resolve.unclaim("acme-api", session_id))
        self.assertIsNone(resolve.on_record("acme-api"))

    def test_a_script_s_or_a_subagent_s_is_a_helper_s(self) -> None:
        for changed, words in (({"entrypoint": "sdk-cli"}, "claude -p"), ({"isSidechain": True}, "subagent")):
            with self.subTest(changed=changed):
                session_id = str(uuid.uuid4())
                self.write(session_id, self.recorded(**changed))
                answer = resolve.whose_conversation(session_id)
                self.assertEqual(answer.whose, agent_files.Whose.HELPER)
                self.assertIn(words, answer.what)

    def test_no_transcript_or_no_message_yet_is_no_conversation(self) -> None:
        empty = str(uuid.uuid4())
        self.write(empty, [{"type": "custom-title", "customTitle": "api-1", "sessionId": empty}])
        for session_id in (str(uuid.uuid4()), empty, "", "*", "../x"):
            with self.subTest(session_id=session_id):
                self.assertEqual(resolve.whose_conversation(session_id).whose, agent_files.Whose.MISSING)


class FirstRunScreensTest(ResolveTestCase):
    def test_claude_in_chrome_s_screen_is_read_from_its_flag(self) -> None:
        resolve.CONFIG_FILE.write_text(json.dumps({"hasCompletedOnboarding": True}))
        self.assertFalse(resolve.chrome_onboarded())
        self.assertEqual(resolve.main(["chrome-onboarded"]), agent_files.NOT_FOUND)
        resolve.CONFIG_FILE.write_text(json.dumps({"hasCompletedClaudeInChromeOnboarding": True}))
        self.assertTrue(resolve.chrome_onboarded())
        self.assertEqual(resolve.main(["chrome-onboarded"]), 0)


class TrustTest(ResolveTestCase):
    def test_trust_keeps_the_rest_of_the_config(self) -> None:
        resolve.CONFIG_FILE.write_text(json.dumps({"theme": "dark", "projects": {"/other": {"x": 1}}}))
        resolve.set_trust(self.tmp_dir(), True)
        config = json.loads(resolve.CONFIG_FILE.read_text())
        self.assertEqual(config["theme"], "dark")
        self.assertEqual(config["projects"]["/other"], {"x": 1})
        self.assertTrue(resolve.trusted(self.tmp_dir()))
        self.assertEqual(resolve.CONFIG_FILE.stat().st_mode & 0o777, 0o600)

    def test_revoke(self) -> None:
        resolve.set_trust(self.tmp_dir(), True)
        resolve.set_trust(self.tmp_dir(), False)
        self.assertFalse(resolve.trusted(self.tmp_dir()))

    def test_a_symlinked_config_is_updated_in_place(self) -> None:
        real = self.root / "real-claude.json"
        real.write_text("{}")
        resolve.CONFIG_FILE.symlink_to(real)
        resolve.set_trust(self.tmp_dir(), True)
        self.assertTrue(resolve.CONFIG_FILE.is_symlink())
        self.assertIn("hasTrustDialogAccepted", real.read_text())

    def test_missing_or_corrupt_config_means_untrusted(self) -> None:
        self.assertFalse(resolve.trusted(self.tmp_dir()))
        resolve.CONFIG_FILE.write_text("{not json")
        self.assertFalse(resolve.trusted(self.tmp_dir()))

    def tmp_dir(self) -> str:
        path = self.root / "repo"
        path.mkdir(exist_ok=True)
        return str(path)


MCP_LIST = """Checking MCP server health…

claude.ai Acme Mail: https://mail.example.com/mcp - ✔ Connected
plugin:acme-tracker:tracker: https://tracker.example.com/mcp (HTTP) - ! Needs authentication
plugin:pdf-tools:pdf: npx -y @acme/pdf-server --stdio - ✔ Connected
acme-local: /Users/me/.local/bin/acme-mcp  - ✔ Connected
claude.ai Acme Metrics: https://metrics.example.com/mcp - ✘ Failed to connect — HTTP 502: bad - try later
"""


def fake_claude(folder: Path, body: str) -> Path:
    path = folder / "fake-claude"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


class McpServersTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_mcp_list_text_parsed(self) -> None:
        (self.root / "listing.txt").write_text(MCP_LIST)
        claude = fake_claude(
            self.root,
            f'[ "$*" = "mcp list" ] || exit 9\npwd -P > "{self.root}/cwd"\n'
            f'[ "$ENABLE_CLAUDEAI_MCP_SERVERS" = true ] || exit 8\ncat "{self.root}/listing.txt"',
        )
        workdir = self.root / "repo"
        workdir.mkdir()
        self.assertEqual(
            resolve.mcp_server_targets(str(claude), workdir),
            {
                "claude.ai Acme Mail": "https://mail.example.com/mcp",
                "plugin:acme-tracker:tracker": "https://tracker.example.com/mcp",
                "plugin:pdf-tools:pdf": "npx -y @acme/pdf-server --stdio",
                "acme-local": "/Users/me/.local/bin/acme-mcp",
                "claude.ai Acme Metrics": "https://metrics.example.com/mcp",
            },
        )
        self.assertEqual((self.root / "cwd").read_text().strip(), str(workdir))

    def test_mcp_list_failure_raises(self) -> None:
        cases = {
            "exit 1": "exited 1",
            "exec sleep 20": "timed out",
            "echo 'Checking MCP server health…'; echo": "no server",
            "echo 'No MCP servers configured.'": "no server",
        }
        for body, why in cases.items():
            # Short only for the one that hangs: on a busy machine a script needs longer than 0.5s to start.
            timeout = 0.5 if "sleep" in body else 30.0
            with self.subTest(body=body), self.assertRaisesRegex(resolve.McpListError, why):
                resolve.mcp_server_targets(str(fake_claude(self.root, body)), self.root, timeout=timeout)
        with self.assertRaisesRegex(resolve.McpListError, "could not run"):
            resolve.mcp_server_targets(str(self.root / "no-claude"), self.root)

    def test_plugin_servers_expand_the_plugin_root(self) -> None:
        tracker = self.root / "plugins" / "acme-tracker"
        pdf = self.root / "plugins" / "pdf-tools"
        for folder, servers in (
            (tracker, {"tracker": {"type": "http", "url": "${CLAUDE_PLUGIN_ROOT}/../t"}}),
            (
                pdf,
                {
                    "pdf": {
                        "command": "${CLAUDE_PLUGIN_ROOT}/bin/pdf",
                        "args": ["--root", "${CLAUDE_PLUGIN_ROOT}/d"],
                    },
                    "preview": {"type": "http", "url": "https://pdf.example.com/mcp"},
                },
            ),
        ):
            folder.mkdir(parents=True)
            (folder / ".mcp.json").write_text(json.dumps({"mcpServers": servers}))
        installed = self.root / "installed_plugins.json"
        plugins = {
            "acme-tracker@market": [{"installPath": str(tracker)}],
            "pdf-tools@market": [{"installPath": str(pdf)}, "not an install"],
            "empty@market": [{"installPath": str(self.root / "nothing")}],
            "odd@market": "not a list",
        }
        installed.write_text(json.dumps({"plugins": plugins}))
        self.assertEqual(
            resolve.plugin_mcp_servers(installed),
            {
                "plugin:acme-tracker:tracker": {"type": "http", "url": f"{tracker}/../t"},
                "plugin:pdf-tools:pdf": {"command": f"{pdf}/bin/pdf", "args": ["--root", f"{pdf}/d"]},
                "plugin:pdf-tools:preview": {"type": "http", "url": "https://pdf.example.com/mcp"},
            },
        )
        self.assertEqual(resolve.plugin_mcp_servers(self.root / "missing.json"), {})
        self.assertIsNone(resolve.slack_plugin_mcp_config(installed))

    def test_an_install_without_an_absolute_path_is_skipped(self) -> None:
        """Path("") / ".mcp.json" would be the window folder's own .mcp.json, read as a plugin's."""
        repo = self.root / "repo"
        repo.mkdir()
        (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"own": {"command": "repo-server"}}}))
        installed = self.root / "installed_plugins.json"
        installs = {"blank@market": [{"installPath": ""}], "relative@market": [{"installPath": "."}]}
        installed.write_text(json.dumps({"plugins": {**installs, "none@market": [{}]}}))
        cwd = Path.cwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, cwd)
        self.assertEqual(resolve.plugin_mcp_servers(installed), {})

    def test_a_variable_left_after_the_plugin_root_is_unexpanded(self) -> None:
        """Claude Code expands other ${VARIABLES} from its own environment, which bosun cannot know."""
        self.assertFalse(resolve.unexpanded({"command": "/opt/pdf", "args": ["--stdio"], "url": None}))
        self.assertFalse(resolve.unexpanded({"command": "x", "args": "not a list"}))
        for config in (
            {"command": "${ACME_HOME}/bin/pdf"},
            {"command": "pdf", "args": ["--token", "${ACME_TOKEN}"]},
            {"type": "http", "url": "https://${ACME_HOST}/mcp"},
        ):
            with self.subTest(config=config):
                self.assertTrue(resolve.unexpanded(config))

    def test_a_listing_that_times_out_leaves_no_server_it_started_behind(self) -> None:
        """`claude mcp list` starts each stdio server to check it; on a timeout its whole process group
        goes, not only the claude process."""
        pid_file = self.root / "server.pid"
        claude = fake_claude(self.root, f'sleep 60 &\necho $! > "{pid_file}"\nexec sleep 60')
        with self.assertRaisesRegex(resolve.McpListError, "timed out"):
            resolve.mcp_server_targets(str(claude), self.root, timeout=1.0)
        server = int(pid_file.read_text())
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and alive(server):
            time.sleep(0.1)
        self.assertFalse(alive(server))


def alive(pid: int) -> bool:
    """Whether <pid> runs (a zombie its new parent has not reaped yet counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = os.popen(f"ps -o stat= -p {pid}").read().strip()  # noqa: S605 - a fixed command, a number
    return bool(state) and not state.startswith("Z")


if __name__ == "__main__":
    unittest.main()


class ContextTokensTest(unittest.TestCase):
    def test_the_latest_turn_with_usage_gives_the_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "s.jsonl"
            turn = {"input_tokens": 10, "cache_read_input_tokens": 200, "cache_creation_input_tokens": 5}
            lines = [
                {"type": "assistant", "message": {"usage": {"input_tokens": 1}}},
                {"type": "assistant", "message": {"usage": turn}},
                {"type": "assistant", "isApiErrorMessage": True, "message": {"usage": {}}},
                {"type": "user", "message": {"content": "hi"}},
            ]
            transcript.write_text("".join(json.dumps(line) + "\n" for line in lines) + "{broken\n")
            self.assertEqual(resolve.context_tokens(transcript), 215)
            self.assertIsNone(resolve.context_tokens(Path(tmp) / "gone.jsonl"))


class ReplyTextsTest(unittest.TestCase):
    """What the session showed its user (reply_texts): the main conversation's text blocks, timed, oldest
    first; a subagent's replies, tool calls and broken lines left out."""

    def test_only_the_main_conversations_text(self) -> None:
        def reply(at: str, *blocks: dict[str, Any], **extra: Any) -> dict[str, Any]:
            return {"type": "assistant", "timestamp": at, "message": {"content": list(blocks)}, **extra}

        text = {"type": "text", "text": "**Needs your approval**\n1. plan"}
        lines = [
            reply("2026-12-05T10:00:05.000Z", {"type": "text", "text": "later"}),
            reply("2026-12-05T10:00:01.000Z", text, {"type": "tool_use", "name": "Bash", "input": {}}),
            reply("2026-12-05T10:00:02.000Z", {"type": "text", "text": "a subagent's"}, isSidechain=True),
            reply("2026-12-05T10:00:03.000Z", {"type": "tool_use", "name": "Bash", "input": {}}),
            {"type": "user", "timestamp": "2026-12-05T10:00:04.000Z", "message": {"content": "assistant"}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "t.jsonl"
            transcript.write_text("".join(json.dumps(line) + "\n" for line in lines) + '{"assistant\n')
            replies = resolve.reply_texts(transcript)
        self.assertEqual([r.text for r in replies], [text["text"], "later"])
        self.assertEqual(replies[0].at, datetime(2026, 12, 5, 10, 0, 1, tzinfo=UTC))


class ScheduledPromptsTest(unittest.TestCase):
    """What a session scheduled for itself (CronCreate, ScheduleWakeup): the calls' own texts."""

    def scheduled(self, *entries: Any) -> frozenset[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.jsonl"
            path.write_text("".join(f"{e if isinstance(e, str) else json.dumps(e)}\n" for e in entries))
            return claude_state.scheduled_prompts(path)

    @staticmethod
    def call(name: str, given: Any) -> dict[str, Any]:
        block = {"type": "tool_use", "id": "toolu_1", "name": name, "input": given}
        return {"type": "assistant", "message": {"role": "assistant", "content": [block]}}

    def test_each_scheduling_call_s_text_is_found_trimmed(self) -> None:
        found = self.scheduled(
            self.call("CronCreate", {"cron": "43 8 * * *", "prompt": "  check\nthe export \n"}),
            self.call("CronCreate", {"cron": "43 8 * * *", "prompt": "check\nthe export"}),  # the entry again
            self.call("ScheduleWakeup", {"delaySeconds": 600, "prompt": "look at the build"}),
        )
        self.assertEqual(found, {"check\nthe export", "look at the build"})

    def test_nothing_else_that_names_the_tools_counts(self) -> None:
        said = {"type": "user", "message": {"content": 'why "CronCreate" and "tool_use"?'}}
        found = self.scheduled(
            self.call("Bash", {"prompt": '"CronCreate"'}),
            self.call("CronCreate", {"cron": "* * * * *"}),
            self.call("ScheduleWakeup", "not an object"),
            {"type": "assistant", "message": '"tool_use" "CronCreate"'},
            said,
            '["tool_use", "CronCreate"]',
            '{"tool_use" "CronCreate"',
        )
        self.assertEqual(found, frozenset())

    def test_a_transcript_that_cannot_be_read_has_none(self) -> None:
        self.assertEqual(claude_state.scheduled_prompts(Path("/nonexistent/s.jsonl")), frozenset())


class AdvisorTest(unittest.TestCase):
    """The advisor: its settings for BOSUN_ADVISOR_MODEL, and whether it pairs with a window's model."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = Path(tmp.name) / "settings.json"
        patch = mock.patch.object(claude_state, "SETTINGS_FILE", self.settings)
        patch.start()
        self.addCleanup(patch.stop)

    def save(self, **values: str) -> None:
        self.settings.write_text(json.dumps(values))

    def test_its_settings(self) -> None:
        self.assertEqual(claude_state.advisor_settings(""), {})
        self.assertEqual(claude_state.advisor_settings("opus"), {"advisorModel": "opus"})
        self.assertEqual(
            claude_state.advisor_settings("off"), {"env": {"CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1"}}
        )

    def test_a_weaker_advisor_is_named(self) -> None:
        self.assertIn(
            "less capable than its model (claude-fable-5-2)",
            claude_state.advisor_pairing("opus", "claude-fable-5-2"),
        )
        self.assertIn(
            "(sonnet) is less capable than its model (opus)", claude_state.advisor_pairing("sonnet", "opus")
        )

    def test_a_pairing_advisor_off_or_unknown_is_fine(self) -> None:
        for advisor, model in (
            ("fable", "opus"),
            ("opus", "opus"),
            ("off", "fable"),
            ("acme-1", "fable"),
            ("opus", "acme-1"),
            ("", ""),
        ):
            with self.subTest(advisor=advisor, model=model):
                self.assertEqual(claude_state.advisor_pairing(advisor, model), "")

    def test_the_saved_choices_stand_in_for_empty_ones(self) -> None:
        self.save(advisorModel="sonnet", model="opus")
        self.assertIn("(sonnet) is less capable than its model (opus)", claude_state.advisor_pairing("", "-"))
        self.assertEqual(claude_state.advisor_pairing("fable", "-"), "")


class AgentAdvisorTest(unittest.TestCase):
    def test_agents_without_an_advisor_have_nothing_to_pair(self) -> None:
        import agent_state

        for harness, agent in agent_state.AGENTS.items():
            if harness != claude_state.HARNESS:
                self.assertEqual(agent.advisor_pairing("haiku", "fable"), "", harness)


class AdvisorContextSuffixTest(unittest.TestCase):
    def test_a_models_context_suffix_keeps_its_family(self) -> None:
        self.assertEqual(claude_state.model_rank("opus[1m]"), claude_state.model_rank("opus"))
        self.assertIn("less capable", claude_state.advisor_pairing("sonnet", "claude-opus-5-5[1m]"))
