"""lib/phone_ids.py, held to the phone's own vectors so the two never disagree."""

import json
import pathlib

import phone_ids
import pytest


FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "phone/Tests/CodecTests/Fixtures"


def _cases(name: str) -> list[dict[str, object]]:
    cases: list[dict[str, object]] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return cases


def test_deployment_clean_vectors() -> None:
    cases = _cases("deployment-clean.json")
    assert cases
    for case in cases:
        assert phone_ids.clean_deployment(str(case["in"])) == case["out"], case


def test_record_name_vectors() -> None:
    cases = _cases("record-name.json")
    assert cases
    for case in cases:
        name = str(case["in"])
        assert phone_ids.valid_record_name(name) is case["valid"], case
        # The phone's `validMac`: the id and its Mac record's name (`mac-<id>`) both valid.
        mac = phone_ids.valid_record_name(name) and phone_ids.valid_record_name(f"mac-{name}")
        assert mac == case["valid"], case


@pytest.mark.parametrize("key", ["toolu_01A", "wait-1796376300000", "a b|c", "_x", "é" * 300, "a" * 300])
def test_ask_id_is_always_a_record_name(key: str) -> None:
    for session in ("session-a", "s" * 300, "é" * 300, "_s", "a b"):
        result = phone_ids.ask_id(key, 4242, session)
        assert phone_ids.valid_record_name(result), (key[:5], session[:5])
        assert len(result.encode()) < 255


def test_ask_id_hashes_odd_session_and_long_key() -> None:
    result = phone_ids.ask_id("k" * 101, 1, "_s é")
    key, pid, session = result.split(":")
    assert len(key) == 32 and pid == "1" and len(session) == 32


def test_ask_id_keeps_a_clean_key() -> None:
    assert phone_ids.ask_id("toolu-0001", 4242, "session-a") == "toolu-0001:4242:session-a"


@pytest.mark.parametrize("bad", [" acme ", "a|b", "a" * 41, "café"])
def test_valid_deployment_refuses_what_clean_changes(bad: str) -> None:
    assert not phone_ids.valid_deployment(bad)


def test_valid_deployment_accepts_a_clean_id() -> None:
    assert phone_ids.valid_deployment("acme-laptop")
    assert not phone_ids.valid_deployment("")
