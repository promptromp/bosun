"""Unit tests for what settled a window's prompt about a call (task:2026-12-14/pn02be): how Claude Code's
transcript says it was answered (`claude_prompts.call_end`, over the prompts recorded on 2.1.332), the report
reading it once and keeping it (`phone_settled.resolve`), and where it was answered: the phone when
`bosun phone answer` noted it (docs/design/phone-relay.md, "What settled a request")."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import claude_prompts
import claude_state
import phone_live
import phone_report
import phone_settled
import pytest
from agent_files import Ask, CallEnd
from phone_settled import Asked, SentAsk, SentCall


PAYLOADS = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "claude" / "prompts" / "2.1.332" / "payloads"
)
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
WINDOW = "acme-api"


def transcript(experiment: str, moment: str = "") -> list[dict[str, Any]]:
    name = f"{experiment}--transcript{'-' + moment if moment else ''}.json"
    found: list[dict[str, Any]] = json.loads((PAYLOADS / name).read_text())
    return found


def asked_call(entries: list[dict[str, Any]]) -> str:
    """The prompt's call: the last a permission or a question is asked about."""
    calls = [c for e in entries for c in claude_prompts.pending(e) if c.tool in ("Bash", "AskUserQuestion")]
    return calls[-1].id


# ---- the transcript ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("experiment", "answer", "choice"),
    [
        ("perm-digit", "Allowed", False),  # 1
        ("perm-enter", "Allowed", False),  # Enter on the first row
        ("perm-esc", "Denied", False),
        ("perm-text", "Denied", False),  # No, then my words as a prompt of their own
        ("q-digit", "Banana", True),  # "Banana (Recommended)" as the phone showed it
        ("q-arrows", "Cherry", True),
        ("q-other", "Durian", True),  # my own words
    ],
)
def test_each_recorded_prompt_says_how_it_was_answered(experiment: str, answer: str, choice: bool) -> None:
    entries = transcript(experiment)
    ended = claude_prompts.call_end(entries, asked_call(entries))
    assert ended is not None and (ended.answer, ended.choice) == (answer, choice)
    assert ended.at.tzinfo is not None


def test_no_answer_until_the_result_lands_and_none_for_what_no_one_answered() -> None:
    shown = transcript("perm-digit", "shown")
    assert claude_prompts.call_end(shown, asked_call(shown)) is None  # still waiting
    multi = transcript("q-multi")
    assert claude_prompts.call_end(multi, asked_call(multi)) is None  # several questions: a dialog's
    entries = transcript("subagent")
    agent = [c for e in entries for c in claude_prompts.pending(e) if c.tool == "Agent"][-1]
    assert claude_prompts.call_end(entries, agent.id) is None  # a subagent's prompt, keyed by its Agent call
    assert claude_prompts.call_end(entries, "toolu_nothing") is None


def test_my_own_words_are_redacted_and_cut(tmp_path: Path) -> None:
    entries = transcript("q-other")
    key = asked_call(entries)
    secret = "ghp_" + "a1B2" * 9  # a made-up token's shape  # pragma: allowlist secret  # gitleaks:allow
    words = f"Use {secret} and then " + "go on " * 20
    for entry in entries:
        if isinstance(entry.get("toolUseResult"), dict) and "answers" in entry["toolUseResult"]:
            used = entry["toolUseResult"]["answers"]
            entry["toolUseResult"]["answers"] = dict.fromkeys(used, words)
    ended = claude_prompts.call_end(entries, key)
    assert ended is not None and ended.choice
    assert secret not in ended.answer and len(ended.answer) <= claude_prompts.ANSWER_CHARS
    sent = {"a": SentAsk("", NOW, NOW, call=CALL, ended=ended)}
    (one,) = phone_settled.settled(sent, {})
    assert one.answer == ended.answer
    assert secret not in json.dumps(phone_settled.sent_json(sent))


def test_a_settings_rule_is_no_one_s_answer() -> None:
    entries = transcript("perm-digit")
    key = asked_call(entries)
    for entry in entries:
        if entry.get("permissionDecision"):
            entry["permissionDecision"] = {**entry["permissionDecision"], "source": "config"}
    assert claude_prompts.call_end(entries, key) is None


def hooked(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """<entries> with the allow a hook gave instead of a key, as Claude Code 2.1.347 recorded the phone's
    answer through bosun's hook (`permissionDecision` source `hook`; live check of task:2026-12-14/pn02be)."""
    for entry in entries:
        if entry.get("permissionDecision"):
            entry["permissionDecision"] = {"decision": "accept", "source": "hook", "reasonType": "hook"}
    return entries


def test_a_hook_s_allow_is_told_apart() -> None:
    entries = hooked(transcript("perm-digit"))
    ended = claude_prompts.call_end(entries, asked_call(entries))
    assert ended is not None and (ended.answer, ended.hook) == ("Allowed", True)


def test_a_hook_s_allow_counts_only_when_the_phone_gave_it() -> None:
    left = NOW + timedelta(seconds=30)
    sent = {"a": SentAsk("", NOW, left, call=CALL, ended=replace(ALLOWED, hook=True))}
    assert phone_settled.settled(sent, {}) == ()  # another hook's: no one's answer
    (one,) = phone_settled.settled(sent, {}, typed={"a"})
    assert (one.answer, one.where) == ("Allowed", "phone")
    assert phone_settled.read_sent(json.loads(json.dumps(phone_settled.sent_json(sent)))) == sent


def test_a_question_refused_is_dismissed() -> None:
    entries = transcript("q-digit")
    key = asked_call(entries)
    for entry in entries:
        if entry.get("toolUseResult") and claude_prompts.result_entry([entry], key):
            entry["toolUseResult"] = claude_prompts.REJECTED_RESULT
    ended = claude_prompts.call_end(entries, key)
    assert ended is not None and (ended.answer, ended.choice) == ("Dismissed", False)


def test_claude_reads_it_from_the_transcript_file(tmp_path: Path) -> None:
    entries = transcript("perm-esc")
    path = tmp_path / "session.jsonl"
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    ended = claude_state.ask_ended(str(path), asked_call(entries))
    assert ended is not None and ended.answer == "Denied"
    assert claude_state.ask_ended("", "toolu_x") is None
    assert claude_state.ask_ended(str(tmp_path / "gone.jsonl"), "toolu_x") is None
    assert claude_state.PROFILE.asks is not None and claude_state.PROFILE.asks.ended is claude_state.ask_ended


# ---- the cache ----------------------------------------------------------------------------------------

CALL = SentCall("claude", "/Users/me/.claude/projects/acme/session.jsonl", "toolu_1")
ALLOWED = CallEnd("Allowed", NOW + timedelta(seconds=40))


def test_a_prompt_is_read_once_after_it_left_and_kept() -> None:
    reads: list[SentCall] = []

    def ended(call: SentCall) -> CallEnd | None:
        reads.append(call)
        return ALLOWED

    waiting = {"a": SentAsk("", NOW, call=CALL)}
    assert phone_settled.resolve(waiting, ended, NOW) == waiting and reads == []  # still asked: not read
    gone = {"a": SentAsk("", NOW, NOW + timedelta(minutes=1), call=CALL)}
    once = phone_settled.resolve(gone, ended, NOW + timedelta(minutes=1))
    assert once["a"].ended == ALLOWED and reads == [CALL]
    assert phone_settled.resolve(once, ended, NOW + timedelta(minutes=2)) == once and reads == [CALL]
    # the ask back in the report: its answer is no longer known
    back = phone_settled.update_sent(once, [("a", Asked(call=CALL))], NOW + timedelta(minutes=3))
    assert back["a"] == SentAsk("", NOW, call=CALL)


def test_a_prompt_with_no_answer_yet_is_read_again_then_given_up() -> None:
    reads: list[SentCall] = []

    def nothing(call: SentCall) -> CallEnd | None:
        reads.append(call)
        return None

    left = NOW + timedelta(minutes=1)
    gone = {"a": SentAsk("", NOW, left, call=CALL)}
    phone_settled.resolve(gone, nothing, left + timedelta(minutes=1))
    phone_settled.resolve(gone, nothing, left + phone_settled.RESOLVE_FOR)
    phone_settled.resolve(gone, nothing, left + phone_settled.RESOLVE_FOR + timedelta(seconds=1))
    assert len(reads) == 2
    assert phone_settled.settled(gone, {}) == ()


def test_where_and_when_a_prompt_was_settled() -> None:
    left = NOW + timedelta(seconds=30)
    sent = {
        "a": SentAsk("", NOW, left, call=CALL, ended=ALLOWED),  # the call ran 10 s after it left
        "b": SentAsk(
            "",
            NOW,
            left,
            call=replace(CALL, key="toolu_2"),
            ended=CallEnd("Cherry", NOW + timedelta(seconds=20), True),
        ),
    }
    first, second = phone_settled.settled(sent, {}, typed={"b"})
    assert (first.answer, first.where, first.at, first.choice) == ("Allowed", "mac", left, False)
    assert (second.answer, second.where, second.at, second.choice) == (
        "Cherry",
        "phone",
        NOW + timedelta(seconds=20),
        True,
    )


def test_a_busy_window_never_pushes_a_proposal_out() -> None:
    """The windows' prompts have a cap of their own, apart from the proposals' and decisions'."""
    prompts = {
        f"toolu_{n:03}:42:s": SentAsk(
            "",
            NOW,
            NOW + timedelta(minutes=n),
            call=replace(CALL, key=f"toolu_{n:03}"),
            ended=CallEnd("Allowed", NOW + timedelta(minutes=n)),
        )
        for n in range(phone_settled.SETTLED_MAX + 10)
    }
    proposal = "proposal:x:1"
    item: dict[str, Any] = {
        "id": "task:2026-12-06/aaaaaa",
        "kind": "task",
        "history": [{"at": "2026-12-14T08:00:30+00:00", "event": "approved", "via": "phone"}],
    }
    sent = {**prompts, proposal: SentAsk(item["id"], NOW - timedelta(hours=1), NOW - timedelta(minutes=59))}
    found = phone_settled.settled(sent, {item["id"]: item})
    asks = [one.ask for one in found]
    assert proposal in asks
    assert len(asks) == phone_settled.SETTLED_MAX + 1
    assert "toolu_000:42:s" not in asks  # the oldest prompts went


def test_one_prompt_under_two_ids_is_settled_under_both() -> None:
    """A long command moves between `<key>-whole` and `<key>` (lib/phone_ids.py): each record the phone has is
    told."""
    left = NOW + timedelta(seconds=30)
    sent = {
        "toolu_1-whole:42:s": SentAsk("", NOW, NOW + timedelta(seconds=5), call=CALL, ended=ALLOWED),
        "toolu_1:42:s": SentAsk("", NOW, left, call=CALL, ended=ALLOWED),
    }
    assert [one.ask for one in phone_settled.settled(sent, {})] == ["toolu_1-whole:42:s", "toolu_1:42:s"]
    # answered on the phone under one of them: both say so
    assert {one.where for one in phone_settled.settled(sent, {}, typed={"toolu_1:42:s"})} == {"phone"}


def test_the_sent_file_keeps_a_call_and_its_answer() -> None:
    sent = {
        "a": SentAsk("", NOW, NOW + timedelta(minutes=1), call=CALL, ended=CallEnd("Durian", NOW, True)),
        "b": SentAsk("", NOW, call=CALL),
        "c": SentAsk("task:2026-12-06/aaaaaa", NOW),
    }
    assert phone_settled.read_sent(json.loads(json.dumps(phone_settled.sent_json(sent)))) == sent
    broken = {"asks": {"x": {"item": "", "seen": "2026-12-14T09:00:00+00:00", "call": {"harness": "claude"}}}}
    assert phone_settled.read_sent(broken) == {}  # neither an item nor a whole call


def test_the_typed_file_keeps_a_day() -> None:
    typed = phone_settled.read_typed(phone_settled.typed_json({}, "a", NOW))
    assert typed == {"a": NOW}
    later = NOW + phone_settled.KEEP + timedelta(seconds=1)
    assert phone_settled.read_typed(phone_settled.typed_json(typed, "b", later)) == {"b": later}
    assert phone_settled.read_typed("not a map") == {}
    assert phone_settled.read_typed({"asks": {"a": "not a time"}}) == {}


# ---- the report and the answer -------------------------------------------------------------------------


def window(agent: str, ask: Ask | None) -> phone_report.WindowFacts:
    return phone_report.WindowFacts(WINDOW, agent, "2.1.332", 42, "s-1", "waiting", NOW, None, ask)


def an_ask(tool: str, key: str = "toolu_1", kind: str = "permission") -> Ask:
    return Ask(key, kind, tool, "acme-api wants to run a command", "ls", (), "Yes", "No", None, True, "", NOW)


def test_the_report_sends_the_prompts_about_a_call_whose_agent_tells() -> None:
    entries: list[dict[str, Any]] = [
        {"name": WINDOW, "agent": {"transcript": "/Users/me/.claude/projects/acme/s-1.jsonl"}},
        {"name": "idle"},
    ]
    permission = an_ask("Bash")
    at_the_mac = replace(an_ask("Edit", "toolu_2"), kind="dialog")  # kept its tool and key
    sent = phone_live.window_sending(entries, [window("claude", permission)])
    assert sent == (
        (
            phone_report.window_ask_id(window("claude", permission), permission),
            Asked(call=SentCall("claude", "/Users/me/.claude/projects/acme/s-1.jsonl", "toolu_1")),
        ),
    )
    assert len(phone_live.window_sending(entries, [window("claude", at_the_mac)])) == 1
    plain = replace(an_ask(""), kind="dialog", key="wait-1")  # its own screen, or a subagent's: no call
    assert phone_live.window_sending(entries, [window("claude", plain)]) == ()
    assert phone_live.window_sending(entries, [window("codex", permission)]) == ()  # no reader that tells
    assert phone_live.window_sending([{"name": WINDOW, "agent": {}}], [window("claude", permission)]) == ()


def test_a_report_says_how_a_prompt_answered_at_the_mac_or_the_phone_was_settled(tmp_path: Path) -> None:
    entries = transcript("perm-digit")
    path = tmp_path / "s-1.jsonl"
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    ask = an_ask("Bash", asked_call(entries))
    sending = phone_live.window_sending(
        [{"name": WINDOW, "agent": {"transcript": str(path)}}], [window("claude", ask)]
    )
    assert phone_live.settled_facts(tmp_path, [], sending, NOW) == ()  # asked
    left = NOW + timedelta(minutes=1)
    (mac,) = phone_live.settled_facts(tmp_path, [], (), left)
    assert (mac.ask, mac.answer, mac.where) == (sending[0][0], "Allowed", "mac")
    assert mac.at <= left
    phone_live.LivePorts({"BOSUN_STATE_DIR": str(tmp_path)}).answered(sending[0][0])
    path.write_text("")  # the transcript moved on: the answer was kept
    (phone,) = phone_live.settled_facts(tmp_path, [], (), left + timedelta(minutes=1))
    assert (phone.answer, phone.where) == ("Allowed", "phone")
