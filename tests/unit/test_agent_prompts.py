"""What bosun reads around a prompt I typed in a Codex or an agy window (Profile.prompts): the notice of an
approval in the wrong window and the session's own scheduled prompts, through each agent's own hook. The
records are in the shapes seen on a Mac (Codex 0.180.0, agy 1.6.6), about acme's invoice exporter."""

from __future__ import annotations

import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_said
import codex_state
import hook
import ledger
import misplaced_approval
from agent_state import AGENTS
from test_misplaced_approval import DONE, WINDOW, World, held_back


NOW = datetime.now(UTC)
CONVERSATION = "00000001-0000-4000-8000-000000000001"


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def said_by_me(world: World) -> list[str]:
    file = ledger.STORE.ledger_file
    data = json.loads(file.read_text()) if file.exists() else {}
    return [str(entry["text"]) for entry in data.get("said", [])]


class Codex(World):
    """A Codex window: its session file, and the report it sends when a turn ends."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.records: list[dict[str, Any]] = []
        self.typed: list[str] = []
        self.event(90, type="session_meta", payload={"id": CONVERSATION, "source": "cli"})
        self.item(80, "UserMessage", "Fix the export")
        self.typed.append("Fix the export")
        self.item(70, "AgentMessage", DONE)

    def event(self, minutes: float, **record: Any) -> None:
        self.records.append({"timestamp": ago(minutes), **record})

    def item(self, minutes: float, kind: str, text: str) -> None:
        item = {"type": kind, "id": f"i-{len(self.records)}", "content": [{"type": "text", "text": text}]}
        self.event(minutes, type="event_msg", payload={"type": "item_completed", "item": item})

    def calls(self, minutes: float, tool: str, arguments: dict[str, Any]) -> None:
        call = {"type": "function_call", "name": tool, "arguments": json.dumps(arguments)}
        self.event(minutes, type="response_item", payload=call)

    def asks(self, minutes: float, title: str) -> None:
        self.calls(
            minutes, "request_user_input_async", {"questions": [{"title": title, "options": ["a", "b"]}]}
        )

    def turn(self, prompt: str, minutes: float = 10, answer: str = "Shall I go on?") -> None:
        """I type <prompt>; Codex answers, the turn ends now and Codex reports it."""
        self.item(minutes, "UserMessage", prompt)
        self.item(minutes / 2, "AgentMessage", answer)
        self.report(prompt)

    def compacts(self, keeps: int) -> None:
        """Codex compacts its history, keeping my newest <keeps> prompts of those reported so far."""
        self.typed = self.typed[-keeps:] if keeps else []

    def report(self, *prompts: str) -> None:
        self.typed += prompts
        folder = self.state / "codex" / "2026" / "12" / "30"
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / f"rollout-2026-12-30T09-00-00-{CONVERSATION}.jsonl"
        file.write_text("".join(json.dumps(record) + "\n" for record in self.records))
        payload = {"thread-id": CONVERSATION, "cwd": "/repo", "input-messages": self.typed}
        argv = ["turn-end", "--harness", "codex", "--window", WINDOW, "--conversation", WINDOW]
        with mock.patch.object(codex_state, "SESSIONS_DIR", self.state / "codex"):
            assert hook.main([*argv, json.dumps(payload)], self.env) == 0


class Agy(World):
    """An agy window: its transcript, and its PreInvocation hook."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.env |= {"BOSUN_CONVERSATION": WINDOW, "BOSUN_WINDOW": WINDOW}
        self.transcript = root / "transcript_full.jsonl"
        self.records: list[dict[str, Any]] = []
        self.prompt("Fix the export", 80)
        self.reply(DONE, 70)

    def record(self, kind: str, source: str, minutes: float, **more: Any) -> None:
        step = {"step_index": len(self.records), "source": source, "type": kind, "status": "DONE"}
        self.records.append({**step, "created_at": ago(minutes)[:19] + "Z", **more})

    def prompt(self, text: str, minutes: float) -> None:
        wrapped = f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nx\n</ADDITIONAL_METADATA>"
        self.record("USER_INPUT", "USER_EXPLICIT", minutes, content=wrapped)

    def reply(self, text: str, minutes: float, *calls: dict[str, Any]) -> None:
        self.record("PLANNER_RESPONSE", "MODEL", minutes, content=text, tool_calls=list(calls))

    def schedules(self, prompt: str, **args: Any) -> None:
        call = {"name": "schedule", "args": {"DurationSeconds": 600, "Prompt": json.dumps(prompt), **args}}
        self.reply("", 60, call)

    def fires(self, prompt: str) -> None:
        self.record("SYSTEM_MESSAGE", "SYSTEM", 1, content=f"<SYSTEM_MESSAGE>\n{prompt}\n</SYSTEM_MESSAGE>")

    def turn(self, prompt: str, *later: str) -> None:
        """I type <prompt>, and agy's hook runs as it is given; <later>: replies the hook finds there too."""
        self.prompt(prompt, 0)
        for text in later:
            self.reply(text, 0)
        self.hook(prompt)

    def hook(self, last_input: str, **over: str) -> None:
        self.transcript.write_text("".join(json.dumps(record) + "\n" for record in self.records))
        payload = {
            "hookEventName": "PreInvocation",
            "conversationId": CONVERSATION,
            "lastUserInput": last_input,
            "transcriptPath": str(self.transcript),
            **over,
        }
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            assert hook.agent_hook(["--harness", "agy", "--event", "PreInvocation"], self.env) == 0


def configured(made: World, monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in made.env.items():
        monkeypatch.setenv(key, value)
    ledger.configure(str(made.state))


@pytest.fixture
def codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Codex:
    made = Codex(tmp_path)
    configured(made, monkeypatch)
    return made


@pytest.fixture
def agy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Agy:
    made = Agy(tmp_path)
    configured(made, monkeypatch)
    monkeypatch.setattr(agy_said, "RECORD_WAIT_SECONDS", 0.0)
    return made


def put(world: World, minutes: float, title: str = "Round the totals") -> str:
    """A proposed task that has waited for my yes for <minutes>; its id."""
    with mock.patch.object(ledger, "now", return_value=ago(minutes)[:19] + "+00:00"):
        return world.spawned(title)


def handed(world: World, minutes: float) -> str:
    """An item the window has held for <minutes>; its id."""
    task = put(world, minutes, "Archive the old exports")
    with mock.patch.object(ledger, "now", return_value=ago(minutes)[:19] + "+00:00"):
        world.ledger("transition", task, "accepted", "--note", "x", "--evidence", "user: yes")
        world.ledger("record-delegation", task, "--window", WINDOW, "--task", "implement")
    return task


def test_every_agent_says_how_its_prompts_are_read() -> None:
    assert [name for name, agent in AGENTS.items() if agent.PROFILE.prompts is None] == []


# ---- Codex: the notice -------------------------------------------------------------------------------


def test_codex_an_approval_in_the_wrong_window_is_told_at_the_turn_s_end(codex: Codex) -> None:
    put(codex, 60)
    codex.turn("Approved all")
    [ask] = codex.notices()
    assert ask["body"].startswith('Your "Approved all" went to the exporter window and approved nothing.')
    assert said_by_me(codex)[-1] == "Approved all"


def test_codex_the_reply_to_the_prompt_is_not_the_one_before_it(codex: Codex) -> None:
    put(codex, 60)
    codex.item(20, "AgentMessage", "Shall I delete the old exports?")
    codex.turn("approved", answer="Deleted.")
    assert held_back(codex, "the window's last reply asks for something")


def test_codex_what_was_put_to_me_after_i_typed_does_not_wait(codex: Codex) -> None:
    put(codex, 5)
    codex.turn("approved", minutes=10)
    assert held_back(codex, "nothing waits")


def test_codex_an_item_reported_done_during_the_turn_was_held_as_i_typed(codex: Codex) -> None:
    put(codex, 60)
    task = handed(codex, 50)
    codex.ledger("transition", task, "done", "--note", "x", "--evidence", "user: yes")
    codex.turn("approved", minutes=10)
    assert held_back(codex, "an item of the window changed since")


def test_codex_an_item_closed_before_i_typed_holds_nothing_back(codex: Codex) -> None:
    put(codex, 60)
    task = handed(codex, 50)
    with mock.patch.object(ledger, "now", return_value=ago(40)[:19] + "+00:00"):
        codex.ledger("transition", task, "done", "--note", "x", "--evidence", "user: yes")
    codex.turn("approved", minutes=10)
    assert len(codex.notices()) == 1


@pytest.mark.parametrize("later", ["Still on the totals.", ""])
def test_codex_an_open_question_of_its_tool_asks(codex: Codex, later: str) -> None:
    put(codex, 60)
    codex.asks(30, "Which rounding")
    if later:
        codex.item(20, "AgentMessage", later)
    codex.turn("approved")
    assert held_back(codex, "the window's last reply asks for something")


def test_codex_an_answer_to_one_question_leaves_the_other_open(codex: Codex) -> None:
    put(codex, 60)
    codex.asks(30, "Which rounding")
    codex.item(25, "UserMessage", f'{codex_state.QUESTION_REPLY}\n[{{"answer":"per line"}}]')
    codex.item(20, "AgentMessage", "Rounding per line.")
    codex.turn("approved")
    assert held_back(codex, "the window's last reply asks for something")


def test_codex_a_message_of_its_tool_is_said_to_me_too(codex: Codex) -> None:
    put(codex, 60)
    codex.calls(30, "send_message_to_user_async", {"message": "The PR is ready on your approval."})
    codex.turn("approved")
    assert held_back(codex, "the window's last reply asks for something")


def test_codex_a_question_before_my_last_message_is_over(codex: Codex) -> None:
    put(codex, 60)
    codex.item(40, "AgentMessage", "Per line?")
    codex.item(35, "UserMessage", "per line")
    codex.item(30, "AgentMessage", DONE)
    codex.turn("approved")
    assert len(codex.notices()) == 1


def test_codex_no_notice_without_the_prompt_s_own_record(codex: Codex) -> None:
    put(codex, 60)
    codex.report("approved")
    assert held_back(codex, "the window's last reply is not known")
    assert said_by_me(codex)[-1] == "approved"


def test_codex_a_record_that_cannot_be_read_is_passed_over(codex: Codex) -> None:
    put(codex, 60)
    codex.event(30, type="event_msg", payload={"type": "item_completed", "item": {"type": "AgentMessage"}})
    codex.event(29, type="event_msg", payload="AgentMessage")
    codex.turn("approved")
    assert len(codex.notices()) == 1


# ---- Codex: which prompts a report has new -----------------------------------------------------------


def types(codex: Codex, *prompts: str) -> None:
    """I type <prompts> in the turn that is running."""
    for prompt in prompts:
        codex.item(5, "UserMessage", prompt)


def test_codex_a_prompt_typed_before_a_compaction_in_its_turn_is_recorded(codex: Codex) -> None:
    for prompt in ("one", "two", "three"):
        codex.turn(prompt)
    types(codex, "merge it", "and the docs", "done")
    codex.typed.append("merge it")
    codex.compacts(
        keeps=2
    )  # the list is four long again at the turn's end: "merge it" is not past the last count
    codex.report("and the docs", "done")
    assert said_by_me(codex) == ["one", "two", "three", "merge it", "and the docs", "done"]


def test_codex_a_list_a_compaction_made_shorter_loses_no_prompt(codex: Codex) -> None:
    for prompt in ("one", "two", "three"):
        codex.turn(prompt)
    types(codex, "merge it", "and the docs")
    codex.compacts(keeps=0)
    codex.report("merge it", "and the docs")
    assert said_by_me(codex)[3:] == ["merge it", "and the docs"]


def test_codex_a_prompt_is_recorded_once_whichever_report_sees_it_first(codex: Codex) -> None:
    codex.turn("one")
    types(codex, "two", "two", "three")  # the same words twice, and one typed after the turn that reports
    codex.report("two", "two")
    codex.report("three")
    codex.report()
    assert said_by_me(codex) == ["one", "two", "two", "three"]


def test_codex_the_first_report_leaves_a_prompt_typed_since_to_the_next(codex: Codex) -> None:
    types(codex, "one", "two")
    codex.report("one")
    assert said_by_me(codex) == ["one"]
    codex.report("two")
    assert said_by_me(codex) == ["one", "two"]


@pytest.mark.parametrize("lost", ["the id", "every id", "the file's records"])
def test_codex_without_the_last_id_the_list_is_counted(codex: Codex, lost: str) -> None:
    codex.turn("one")
    if lost == "the file's records":
        codex.records = codex.records[:1]
    for record in codex.records:
        item = record["payload"].get("item") or {}
        if lost == "every id" or (lost == "the id" and item.get("content", [{}])[0].get("text") == "one"):
            item.pop("id", None)
    codex.report("two", "three")
    assert said_by_me(codex) == ["one", "two", "three"]


# ---- Codex: what it scheduled ------------------------------------------------------------------------

HEARTBEAT = (
    "<heartbeat>\n  <automation_id>exports</automation_id>\n  "
    "<current_time_iso>2026-12-30T09:00:00Z</current_time_iso>\n  <instructions>\n{}\n  </instructions>\n"
    "</heartbeat>"
)


def test_codex_a_scheduled_heartbeat_is_not_mine_and_the_same_words_typed_are(codex: Codex) -> None:
    codex.turn(HEARTBEAT.format("Check the exports."))
    assert said_by_me(codex) == [] and "not typed by me" in codex.log()
    codex.turn("Check the exports.")
    codex.turn("why <heartbeat> every hour?")
    assert said_by_me(codex) == ["Check the exports.", "why <heartbeat> every hour?"]


# ---- agy: the notice ---------------------------------------------------------------------------------


def test_agy_an_approval_in_the_wrong_window_is_told(agy: Agy) -> None:
    put(agy, 60)
    agy.turn("Approved all")
    assert len(agy.notices()) == 1
    assert said_by_me(agy) == ["Approved all"]


def test_agy_a_reply_of_the_same_second_answers_the_prompt(agy: Agy) -> None:
    """agy's times are whole seconds: the reply to the prompt can carry the prompt's own."""
    put(agy, 60)
    agy.reply("Shall I delete the old exports?", 0)
    agy.turn("approved", "Deleted.")
    assert held_back(agy, "the window's last reply asks for something")


def test_agy_a_model_call_with_no_text_said_nothing(agy: Agy) -> None:
    put(agy, 60)
    agy.reply("Ready to merge on your approval.", 30)
    agy.reply("", 20, {"name": "run_command", "args": {}})
    agy.turn("approved")
    assert held_back(agy, "the window's last reply asks for something")


def test_agy_a_question_of_its_tool_asks(agy: Agy) -> None:
    put(agy, 60)
    agy.reply("", 30, {"name": "ask_question", "args": {"Question": "Which rounding"}})
    agy.turn("approved")
    assert held_back(agy, "the window's last reply asks for something")


def test_agy_no_notice_when_the_transcript_does_not_have_the_prompt(agy: Agy) -> None:
    put(agy, 60)
    agy.hook("approved")
    assert held_back(agy, "the window's last reply is not known")
    assert said_by_me(agy) == ["approved"]


@pytest.mark.parametrize("path", ["", "/none/transcript_full.jsonl"])
def test_agy_no_notice_without_a_transcript(agy: Agy, path: str) -> None:
    put(agy, 60)
    agy.hook("approved", transcriptPath=path)
    assert held_back(agy, "the window's last reply is not known")
    assert said_by_me(agy) == ["approved"]


def test_agy_the_record_of_the_prompt_is_waited_for(agy: Agy, monkeypatch: pytest.MonkeyPatch) -> None:
    put(agy, 60)
    monkeypatch.setattr(agy_said, "RECORD_WAIT_SECONDS", 1.0)

    def written(_seconds: float) -> None:
        agy.prompt("approved", 0)
        agy.transcript.write_text("".join(json.dumps(record) + "\n" for record in agy.records))

    with mock.patch("agy_said.time.sleep", side_effect=written) as sleep:
        agy.hook("approved")
    assert len(agy.notices()) == 1 and sleep.call_count == 1


def test_a_time_without_a_zone_is_utc(agy: Agy) -> None:
    put(agy, 60)
    agy.prompt("approved", 0)
    agy.records[-1]["created_at"] = agy.records[-1]["created_at"].removesuffix("Z")
    agy.hook("approved")
    assert len(agy.notices()) == 1 and "ERROR" not in agy.log()


def test_a_change_that_does_not_say_when_counts_as_one_since() -> None:
    item = {"delegation": {"window": WINDOW}, "history": [{"at": ago(60)}]}
    assert not misplaced_approval.changed_since([item], WINDOW, NOW)
    for entry in ({}, {"at": "soon"}):
        assert misplaced_approval.changed_since([{**item, "history": [entry]}], WINDOW, NOW)


# ---- agy: what it scheduled --------------------------------------------------------------------------


def test_agy_a_timer_that_fires_records_nothing(agy: Agy) -> None:
    agy.schedules("Check the exports.")
    agy.turn("keep me posted")
    agy.fires("Check the exports.")
    agy.hook("keep me posted")  # agy repeats my last prompt on the turn the timer starts
    assert said_by_me(agy) == ["keep me posted"]


def test_agy_a_scheduled_prompt_given_as_mine_is_skipped(agy: Agy) -> None:
    agy.schedules('Say "done".\nThen stop.\n')
    agy.schedules("Hourly check.", CronExpression="0 * * * *")
    agy.turn('Say "done".\nThen stop.')
    agy.turn("Hourly check.")
    assert said_by_me(agy) == []
    assert agy.log().count("skipped in exporter: scheduled by the session") == 2


def test_agy_what_i_type_in_a_session_that_schedules_is_recorded(agy: Agy) -> None:
    agy.schedules("Check the exports. This is not a new user message.")
    typed = [
        "Check the exports.",
        "why 'Check the exports. This is not a new user message.' again?",
        "This is not a new user message, ha",
    ]
    for prompt in typed:
        agy.turn(prompt)
    assert said_by_me(agy) == typed


def test_agy_a_prompt_that_is_no_json_string_counts_as_it_is(tmp_path: Path) -> None:
    calls = [{"name": "schedule", "args": args} for args in ({"Prompt": "Check it"}, {"Prompt": 7}, {})]
    file = tmp_path / "t.jsonl"
    file.write_text(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": calls}) + '\n"schedule"\n')
    assert agy_said.scheduled(file) == {"Check it"}
    assert agy_said.scheduled(tmp_path / "none.jsonl") == frozenset()
