"""Unit tests for lib/phone_compose.py: new work composed on the phone, filed and accepted by bosun itself, a
reply on it, and the items the report sends back (docs/design/phone-relay.md, "Compose on the phone"), in a
real scratch ledger."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import event_summary
import events
import ledger
import ledger_changes
import phone_compose
import phone_live
import phone_proposals
import phone_report
import pytest
from phone_compose import Compose, Result
from update_gate import WriteRefused


ON = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "1"}
OFF = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "0"}
WORDS = "Look into why the nightly export fails on large files.\nIt started after Friday's release."
PR_URL = "https://github.com/acme/exporter/pull/12"


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    ledger.configure(directory)
    yield directory
    ledger.configure(directory)


def items(directory: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((directory / "ledger.json").read_text())["items"]
    return found


class Sent:
    def __init__(self, takes: bool = True) -> None:
        self.messages: list[tuple[str, str]] = []
        self.takes = takes

    def __call__(self, window: str, text: str) -> bool:
        self.messages.append((window, text))
        return self.takes


def send(
    directory: Path,
    text: str = WORDS,
    command: str = "cmd-1765100000-abc123",
    env: dict[str, str] | None = None,
    sent: Sent | None = None,
    **given: Any,
) -> Result:
    compose = Compose(text=text, command=command, **given)
    return phone_compose.write(directory, compose, env or ON, sent or Sent())


# ---- the arguments -----------------------------------------------------------------------------------------


def test_the_relay_s_arguments_and_input_make_the_compose() -> None:
    raw = json.dumps({"text": "do it", "hint": "task", "project": "acme-exporter", "window": "api"})
    assert phone_compose.parse(["--command", "cmd-1-a", "--json", "--late"], raw) == Compose(
        text="do it", command="cmd-1-a", hint="task", project="acme-exporter", window="api", late=True
    )
    reply = phone_compose.parse(
        ["--command", "cmd-2"], json.dumps({"text": "ok", "item": "task:2026-12-07/ab12cd"})
    )
    assert reply == Compose(text="ok", command="cmd-2", item="task:2026-12-07/ab12cd")


@pytest.mark.parametrize(
    ("argv", "raw", "error"),
    [
        (["--command", "cmd-1"], "not json", "not JSON"),
        (["--command", "cmd-1"], "[1]", "JSON object of strings"),
        (["--command", "cmd-1"], '{"text": 3}', "JSON object of strings"),
        (["--command", "cmd-1"], '{"text": "x", "when": "today"}', "not when"),
        (["--command", "cmd-1"], '{"text": "x", "hint": "bug"}', "hint must be one of"),
        (["--command", "cmd-1"], '{"text": "x", "window": "-x"}', "window must be a name"),
        (["--command", "cmd-1"], '{"text": "x", "project": "a b"}', "project must be a name"),
        (["--command", "cmd-1"], '{"text": "x", "item": "mypr:a/b#1"}', "item must be a task id"),
        (["--command", "cmd-1"], '{"text": "x", "item": "task:2026-12-07/ab", "hint": "task"}', "not hint"),
        ([], '{"text": "x"}', "--command needs"),
        (["--command", "answer-1"], '{"text": "x"}', "--command needs"),
        (["--command", "cmd-1", "--now"], '{"text": "x"}', "unknown argument --now"),
    ],
)
def test_input_the_relay_never_sends_is_a_usage_error(argv: list[str], raw: str, error: str) -> None:
    found = phone_compose.parse(argv, raw)
    assert isinstance(found, Result) and found.exit == phone_compose.USAGE
    assert error in (found.error or ""), found.error


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("Fix the export", "Fix the export"),
        ("\n\n  Fix   the\texport  \nmore below", "Fix the export"),
        ("word " * 30, ("word " * 15).strip() + phone_compose.ELLIPSIS),
        ("x" * 100, "x" * 79 + phone_compose.ELLIPSIS),
    ],
)
def test_the_title_is_the_first_line_cut_at_a_word(text: str, title: str) -> None:
    assert phone_compose.title_of(text) == title
    assert len(phone_compose.title_of(text)) <= phone_compose.TITLE_MAX


# ---- filing ------------------------------------------------------------------------------------------------


def test_a_compose_on_time_is_a_task_accepted_by_bosun(state: Path) -> None:
    result = send(state, hint="task", project="acme-exporter", window="api")
    assert (result.exit, result.state, result.repeat) == (phone_compose.OK, "accepted", False)
    item = items(state)[result.item or ""]
    assert (item["kind"], item["state"]) == ("task", "accepted")
    assert item["title"] == "Look into why the nightly export fails on large files."
    assert item["fields"]["ask"] == WORDS
    assert item["fields"]["via"] == "user: Sent from the phone (Face ID)"
    entry = next(e for e in item["history"] if e["event"] == "phone-compose")
    assert (entry["note"], entry["via"], entry["command"], entry["filed"]) == (
        WORDS,
        "phone",
        "cmd-1765100000-abc123",
        "accepted",
    )
    assert (entry["hint"], entry["project"], entry["window"]) == ("task", "acme-exporter", "api")
    moved = next(e for e in item["history"] if e["event"] == "transition")
    assert (moved["to"], moved["evidence"], moved["note"]) == (
        "accepted",
        "user: Sent from the phone (Face ID)",
        ledger.PHONE_COMPOSE_NOTE,
    )
    assert WORDS not in moved["evidence"]  # my yes, never my words as a quote
    assert ledger.validate_unlocked(state) == []


def test_a_late_compose_stays_proposed_and_its_card_reaches_the_phone(state: Path) -> None:
    result = send(state, late=True)
    assert (result.exit, result.state) == (phone_compose.OK, "proposed")
    item = items(state)[result.item or ""]
    assert item["state"] == "proposed"
    assert "reached the Mac late" in item["proposal"]["action"]
    facts = phone_proposals.facts_of(item)
    assert facts is not None and facts.answerable and facts.subject == "task"


def test_a_retry_of_the_same_record_files_nothing_again(state: Path) -> None:
    first = send(state)
    before = items(state)
    again = send(state, text="anything")
    assert (again.exit, again.item, again.state, again.repeat) == (
        phone_compose.OK,
        first.item,
        "accepted",
        True,
    )
    assert items(state) == before
    assert len(events.read_queue(events.events_dir(state))) == 1
    late = send(state, command="cmd-2", late=True)
    assert send(state, command="cmd-2").state == "proposed" == late.state  # answered as the first time


@pytest.mark.parametrize("text", ["", "   ", "/model opus", "!rm it", "  # heading", "x" * 2001])
def test_words_a_phone_message_may_not_carry_are_refused(state: Path, text: str) -> None:
    result = send(state, text=text)
    assert result.exit == phone_compose.REFUSED and result.error
    assert not (state / "ledger.json").exists() or not items(state)


def test_secrets_in_the_words_are_redacted_in_the_history_and_the_event(state: Path) -> None:
    token = "ghp_" + "a" * 36
    result = send(state, text=f"rotate the token {token} today")
    entry = next(e for e in items(state)[result.item or ""]["history"] if e["event"] == "phone-compose")
    assert token not in entry["note"]
    (event,) = events.read_queue(events.events_dir(state))
    assert token not in event.detail


def test_a_write_the_update_refuses_is_tried_again(state: Path) -> None:
    @contextmanager
    def refusing(write: bool) -> Iterator[ledger.Ledger]:
        raise WriteRefused("an update is under way")
        yield {}

    with mock.patch.object(ledger, "locked_ledger", refusing):
        result = send(state)
    assert result.exit == phone_compose.NOT_LOCKED and "no writes now" in (result.error or "")


# ---- telling the orchestrator ------------------------------------------------------------------------------


def test_the_orchestrator_hears_of_it_as_a_phone_answer(state: Path) -> None:
    result = send(state, hint="question", project="acme-exporter")
    (event,) = events.read_queue(events.events_dir(state))
    flat = " ".join(WORDS.split())  # an event's text is one line
    assert (event.type, event.item, event.window, event.detail) == (
        "phone-answer",
        result.item,
        "orchestrator",
        flat,
    )
    text = event_summary.compose([event], event_summary.Render(inline_chars=600, max_lines=10))
    (line,) = [line for line in text.splitlines() if line.startswith("- ")]
    # One "you", and no "(proposal on ...)" after: the line names its task already.
    assert line.split(" ", 2)[2] == (
        f"you sent from the phone ({result.item}, accepted on the phone; hint question; "
        f"project acme-exporter): {flat}"
    ), line


def test_with_events_off_it_goes_to_the_orchestrator_as_a_phone_message(state: Path) -> None:
    sent = Sent(takes=False)  # held back by a busy window: the item stands either way
    result = send(state, text="y" * 2000, env=OFF, sent=sent)
    assert result.exit == phone_compose.OK and result.item in items(state)
    ((window, text),) = sent.messages
    assert window == "orchestrator" and text.startswith("From the phone, you sent from the phone (")
    assert len(text) <= phone_compose.MESSAGE_MAX
    assert not events.read_queue(events.events_dir(state))
    assert (
        send(state, command="cmd-9", env={"BOSUN_EVENTS_ENABLED": "0"}).exit == phone_compose.OK
    )  # no window


# ---- a reply -----------------------------------------------------------------------------------------------


def test_a_reply_is_a_note_on_the_item_and_approves_nothing(state: Path) -> None:
    filed = send(state, late=True)
    item_id = filed.item or ""
    proposal = items(state)[item_id]["proposal"]
    result = send(state, text="yes, go ahead", command="cmd-2", item=item_id)
    assert (result.exit, result.item, result.state) == (phone_compose.OK, item_id, "noted")
    item = items(state)[item_id]
    assert item["state"] == "proposed" and item["proposal"] == proposal  # "yes" in a reply accepts nothing
    entry = item["history"][-1]
    assert (entry["event"], entry["note"], entry["via"], entry["command"]) == (
        "phone-note",
        "yes, go ahead",
        "phone",
        "cmd-2",
    )
    again = send(state, text="yes, go ahead", command="cmd-2", item=item_id)
    assert (again.state, again.repeat) == ("noted", True)
    text = event_summary.compose(
        events.read_queue(events.events_dir(state)), event_summary.Render(inline_chars=600, max_lines=10)
    )
    (line,) = [line for line in text.splitlines() if line.startswith("- ")][-1:]
    assert line.split(" ", 2)[2] == (
        f"you replied on the phone about {item_id} (a note, not an approval): yes, go ahead"
    ), line


def test_with_events_off_a_reply_says_you_once(state: Path) -> None:
    item_id = send(state).item or ""
    sent = Sent()
    send(state, text="yes, go ahead", command="cmd-2", item=item_id, env=OFF, sent=sent)
    ((_, text),) = sent.messages
    note = "(a note, not an approval)"
    assert text == f"From the phone, you replied on the phone about {item_id} {note}: yes, go ahead"


def test_a_reply_on_an_item_not_composed_on_the_phone_is_refused(state: Path) -> None:
    run("upsert", "task:2026-12-07/aaaaaa", "--kind", "task", "--title", "From chat")
    before = items(state)
    for item_id in ("task:2026-12-07/aaaaaa", "task:2026-12-07/zzzzzz"):
        result = send(state, text="hi", command="cmd-3", item=item_id)
        assert (result.exit, result.item) == (phone_compose.GONE, item_id)
    assert items(state) == before


def test_the_words_and_the_thread_stay_on_this_mac() -> None:
    """They hold my words, and the orchestrator's reply to them: local, never synced (docs/design/sync.md)."""
    assert {"phone-compose", "phone-note", "reply"} <= set(ledger_changes.LOCAL_HISTORY_EVENTS)


# ---- ledger reply ------------------------------------------------------------------------------------------


def test_ledger_reply_writes_into_the_thread_of_a_composed_item(state: Path) -> None:
    item_id = send(state).item or ""
    assert "replied on" in run("reply", item_id, "Handed to api; a PR soon.")
    entry = items(state)[item_id]["history"][-1]
    assert (entry["event"], entry["note"]) == ("reply", "Handed to api; a PR soon.")
    run("upsert", "task:2026-12-07/aaaaaa", "--kind", "task", "--title", "From chat")
    with pytest.raises(ledger.LedgerError, match="not composed on the phone"):
        run("reply", "task:2026-12-07/aaaaaa", "hello")
    with pytest.raises(ledger.LedgerError, match="at most 2,000"):
        run("reply", item_id, "z" * 2001)
    with pytest.raises(ledger.LedgerError, match="needs its text"):
        run("reply", item_id, "  ")


# ---- what the report sends ---------------------------------------------------------------------------------


def listed(directory: Path) -> list[dict[str, Any]]:
    return list(items(directory).values())


def test_the_report_sends_my_composed_items_with_their_thread_and_children(state: Path) -> None:
    item_id = send(state, hint="task", window="api").item or ""
    send(state, text="thanks", command="cmd-2", item=item_id)
    run("reply", item_id, "Handed to api.")
    run(
        "upsert", "mypr:acme/exporter#12", "--kind", "my-pr", "--title", "Stream large files", "--url", PR_URL
    )
    run("link", item_id, "produces", "mypr:acme/exporter#12")
    run("propose", "mypr:acme/exporter#12", "--run", f"gh pr merge {PR_URL} --squash")
    run(
        "upsert", "task:2026-12-07/aaaaaa", "--kind", "task", "--title", "From chat"
    )  # not composed: left out
    (found,) = phone_compose.composed_facts(listed(state), datetime.now(UTC))
    assert (found.item_id, found.command, found.state, found.open) == (
        item_id,
        "cmd-1765100000-abc123",
        "accepted",
        True,
    )
    assert (found.hint, found.window, found.text) == ("task", "api", WORDS)
    assert [(line.sender, line.text) for line in found.thread] == [
        ("you", "thanks"),
        ("bosun", "Handed to api."),
    ]
    (child,) = found.children
    assert (child.item_id, child.kind, child.url, child.needs_you) == (
        "mypr:acme/exporter#12",
        "my-pr",
        PR_URL,
        True,
    )
    assert found.needs_you  # its PR's merge waits on me


def test_a_spawned_follow_up_waits_on_me_only_while_its_proposal_does(state: Path) -> None:
    # task:2026-12-08/2mr6nc: once the follow-up's acceptance is approved and it is handed over, the item I
    # sent waits on nothing of mine, whatever else its follow-ups and thread hold.
    item_id = send(state).item or ""

    def waits() -> tuple[bool, bool]:
        (found,) = phone_compose.composed_facts(listed(state), datetime.now(UTC))
        (child,) = found.children
        return found.needs_you, child.needs_you

    run("spawn", item_id, "--title", "Fix the doubled word", "--ask", "fix it")
    (child_id,) = [i for i in items(state) if i != item_id]
    assert waits() == (False, False)  # proposed, but nothing put to me yet
    run("propose", child_id, "accept it, then delegate it")
    assert waits() == (True, True)
    run("transition", child_id, "accepted", "--note", "approved", "--evidence", "user: yes")
    assert waits() == (False, False)
    run("reply", item_id, "Handed over.")
    assert waits() == (False, False)


def test_a_closed_item_stays_a_day_then_leaves(state: Path) -> None:
    item_id = send(state).item or ""
    run("transition", item_id, "done", "--note", "answered")
    now = datetime.now(UTC)
    assert [f.item_id for f in phone_compose.composed_facts(listed(state), now)] == [item_id]
    assert phone_compose.composed_facts(listed(state), now + timedelta(hours=25)) == ()
    found = phone_compose.composed_facts(listed(state), now)[0]
    assert not found.open and found.working_in == ""


def test_the_status_carries_compose_projects_and_items_within_their_limits(state: Path) -> None:
    for n in range(phone_report.COMPOSED_MAX + 2):
        send(state, text=f"item {n}\n" + "w" * 1500, command=f"cmd-{n}")
    later = (datetime.now(UTC) + timedelta(minutes=1)).isoformat(timespec="seconds")
    with mock.patch.object(ledger, "now", return_value=later):
        item_id = send(state, command="cmd-last").item or ""
    for n in range(phone_report.COMPOSED_THREAD_MAX + 3):
        run("reply", item_id, f"line {n} " + "r" * 900)
    composed = phone_compose.composed_facts(listed(state), datetime.now(UTC))
    status = phone_report.report(phone_facts(composed, ("api", "acme-exporter", "api")))["mac"]["status"]
    assert (status["compose"], status["projects"]) == (phone_report.COMPOSE_VERSION, ["acme-exporter", "api"])
    assert len(status["items"]) == phone_report.COMPOSED_MAX
    first = status["items"][0]
    assert first["id"] == item_id and first["command"] == "cmd-last"
    assert len(first["thread"]) == phone_report.COMPOSED_THREAD_MAX
    assert first["thread"][-1]["text"].startswith(f"line {phone_report.COMPOSED_THREAD_MAX + 2} ")
    assert all(len(line["text"]) <= phone_report.COMPOSED_TEXT_MAX for line in first["thread"])
    assert all(len(item["text"]) <= phone_report.COMPOSED_TEXT_MAX for item in status["items"])
    assert "hint" not in first and "workingIn" not in first  # what was not given is left out


def test_a_report_that_did_not_read_the_items_says_nothing_of_compose() -> None:
    status = phone_report.report(phone_facts(None, ()))["mac"]["status"]
    assert not {"compose", "projects", "items"} & set(status)


def phone_facts(composed: tuple[phone_report.ComposedFacts, ...] | None, projects: tuple[str, ...]) -> Any:
    now = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    return phone_report.PhoneFacts(
        deployment="home",
        mac_name=None,
        bosun_version="2026.12.7",
        running=True,
        since=now,
        schedule=None,
        wake_locked=None,
        update_available=None,
        idle_seconds=None,
        now=now,
        windows=(),
        watch=(),
        composed=composed,
        projects=projects,
    )


def test_the_projects_are_the_repo_windows_folders() -> None:
    entries = [
        {"kind": "orchestrator", "dir": "/Users/me/Development"},
        {"kind": "session", "dir": "/Users/me/Development/acme-exporter"},
        {"kind": "extra", "dir": "/Users/me/Development/acme-exporter"},
        {"kind": "extra", "dir": "/Users/me/Development/web/"},
        {"kind": "checkin", "dir": "/Users/me"},
        {"kind": "session"},
    ]
    assert phone_live.projects(entries) == ("acme-exporter", "web")


def test_bosun_phone_compose_prints_one_object_on_every_exit(
    state: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {"BOSUN_STATE_DIR": str(state), **ON}
    with mock.patch("sys.stdin.read", return_value='{"text": "do it"}'):
        code = phone_live.compose_command(env, ["--command", "cmd-1", "--json"])
    assert code == 0 and json.loads(capsys.readouterr().out)["state"] == "accepted"
    with mock.patch("sys.stdin.read", return_value="nope"):
        code = phone_live.compose_command(env, ["--command", "cmd-1"])
    assert code == 2 and json.loads(capsys.readouterr().out) == {
        "exit": 2,
        "item": None,
        "state": None,
        "repeat": False,
        "error": "the input is not JSON",
        "photos": None,
    }


# ---- photos ------------------------------------------------------------------------------------------------

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def photo_inbox(tmp: Path, count: int, name: str = "inbox") -> str:
    folder = tmp / name
    folder.mkdir()
    for number in range(1, count + 1):
        (folder / f"{number}.jpg").write_bytes(JPEG + bytes([number]))
    return str(folder)


def test_the_relay_s_photos_count_and_folder_make_the_compose() -> None:
    raw = json.dumps({"text": "look", "photos": "2"})
    found = phone_compose.parse(["--command", "cmd-1", "--photos", "/in/cmd-1"], raw)
    assert found == Compose(text="look", command="cmd-1", photos=2, photos_dir="/in/cmd-1")
    reply = phone_compose.parse(
        ["--command", "cmd-2", "--photos", "/in"],
        json.dumps({"text": "ok", "item": "task:2026-12-07/ab12cd", "photos": "1"}),
    )
    assert isinstance(reply, Compose) and (reply.item, reply.photos) == ("task:2026-12-07/ab12cd", 1)


@pytest.mark.parametrize(
    ("argv", "given", "error"),
    [
        (["--command", "cmd-1"], {"text": "x", "photos": "1"}, "go together"),
        (["--command", "cmd-1", "--photos", "/in"], {"text": "x"}, "go together"),
        (["--command", "cmd-1", "--photos", "/in"], {"text": "x", "photos": "5"}, "at most 4 photos"),
        (["--command", "cmd-1", "--photos", "/in"], {"text": "x", "photos": "0"}, "count from 1 to 4"),
    ],
)
def test_photos_the_relay_never_sends_are_a_usage_error(
    argv: list[str], given: dict[str, str], error: str
) -> None:
    found = phone_compose.parse(argv, json.dumps(given))
    assert isinstance(found, Result) and found.exit == phone_compose.USAGE
    assert error in (found.error or ""), found.error


def test_a_compose_with_photos_keeps_them_with_its_task(state: Path, tmp_path: Path) -> None:
    result = send(state, photos=2, photos_dir=photo_inbox(tmp_path, 2))
    assert result.exit == phone_compose.OK and result.item
    folder = state / "phone-attachments" / result.item.replace(":", "-").replace("/", "-")
    assert result.photos == str(folder)
    assert sorted(path.name for path in folder.iterdir()) == [
        "cmd-1765100000-abc123-1.jpg",
        "cmd-1765100000-abc123-2.jpg",
    ]
    entry = next(e for e in items(state)[result.item]["history"] if e["event"] == "phone-compose")
    assert entry["photos"] == 2
    assert ledger.validate_unlocked(state) == []  # the journal's rebuild, an int extra and all, matches


def test_a_compose_without_photos_records_no_count(state: Path) -> None:
    result = send(state)
    entry = next(e for e in items(state)[result.item or ""]["history"] if e["event"] == "phone-compose")
    assert "photos" not in entry and result.photos is None


def test_photos_that_are_not_right_file_nothing(state: Path, tmp_path: Path) -> None:
    result = send(state, photos=2, photos_dir=photo_inbox(tmp_path, 1))
    assert result.exit == phone_compose.PHOTOS and "holds 1 files" in (result.error or "")
    assert not items(state) if (state / "ledger.json").exists() else True
    assert not (state / "phone-attachments").exists() or not any((state / "phone-attachments").iterdir())


def test_a_retry_whose_inbox_is_gone_is_still_a_repeat(state: Path, tmp_path: Path) -> None:
    first = send(state, photos=1, photos_dir=photo_inbox(tmp_path, 1))
    again = send(state, photos=1, photos_dir=str(tmp_path / "gone"))
    assert (again.exit, again.item, again.repeat) == (phone_compose.OK, first.item, True)


def test_photos_kept_before_a_write_that_failed_are_taken_back(state: Path, tmp_path: Path) -> None:
    def failing(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the disk went away")

    with mock.patch.object(phone_compose, "_extras", failing), pytest.raises(RuntimeError):
        send(state, photos=1, photos_dir=photo_inbox(tmp_path, 1))
    attachments = state / "phone-attachments"
    assert not attachments.exists() or not any(attachments.iterdir())


def test_a_reply_s_photos_join_its_item_and_the_orchestrator_hears_where(state: Path, tmp_path: Path) -> None:
    filed = send(state, photos=1, photos_dir=photo_inbox(tmp_path, 1, "first"))
    item_id = filed.item or ""
    reply = send(
        state,
        text="and this one",
        command="cmd-2",
        item=item_id,
        photos=1,
        photos_dir=photo_inbox(tmp_path, 1, "second"),
    )
    assert (reply.exit, reply.state, reply.photos) == (phone_compose.OK, "noted", filed.photos)
    folder = Path(filed.photos or "")
    assert sorted(path.name for path in folder.iterdir()) == ["cmd-1765100000-abc123-1.jpg", "cmd-2-1.jpg"]
    assert items(state)[item_id]["history"][-1]["photos"] == 1
    lines = [event.summary for event in events.read_queue(events.events_dir(state))]
    assert lines[0].startswith(f"sent from the phone with 1 photo (in {folder}) ("), lines[0]
    assert (
        lines[1]
        == f"replied on the phone about {item_id} with 1 photo (in {folder}) (a note, not an approval):"
    )


def test_with_events_off_the_message_names_the_photos_and_still_fits(state: Path, tmp_path: Path) -> None:
    sent = Sent()
    result = send(state, text="z" * 2000, env=OFF, sent=sent, photos=4, photos_dir=photo_inbox(tmp_path, 4))
    ((_, text),) = sent.messages
    assert f"with 4 photos (in {result.photos})" in text and len(text) <= phone_compose.MESSAGE_MAX
