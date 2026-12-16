"""Unit tests for lib/phone_diagnostics.py: the phone's diagnostics, sent from its Status page through the
relay (task:2026-12-16/jwtfnb), kept in a file and the orchestrator told, never as my words. Fictional
data."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import event_summary
import events
import ledger
import phone_diagnostics
import pytest
from phone_diagnostics import Result


ON = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "1"}
OFF = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "0"}


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    directory.mkdir()
    ledger.configure(directory)
    yield directory
    ledger.configure(directory)


class Sent:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def __call__(self, window: str, text: str) -> bool:
        self.messages.append((window, text))
        return True


def bundle(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "sentAt": "2026-12-16T09:00:00Z",
        "versions": {"app": "1.0", "build": "20261216.900", "system": "27.2"},
        "status": [
            {"name": "cloudKitAccount", "value": "available"},
            {"name": "outboxPending", "value": "2"},
        ],
        "outbox": [
            {
                "record": "a1",
                "kind": "answer",
                "askId": "ask-1",
                "at": "2026-12-16T08:00:00Z",
                "inFlight": True,
            },
            {
                "record": "e1",
                "kind": "event",
                "name": "app-launch",
                "at": "2026-12-16T08:00:00Z",
                "inFlight": False,
            },
        ],
        "retryCaption": "outbox: sent 0, failed 1: iCloud didn't answer within 30 seconds. (timeout)",
        "lastSendFailure": {
            "at": "2026-12-16T08:59:00Z",
            "failure": {"kind": "timedOut", "detail": "no answer from iCloud in 30 s"},
        },
        "macs": [{"deployment": "work", "reportedAt": "2026-12-16T08:58:00Z", "actions": ["diagnostics"]}],
        "log": [
            {"at": "2026-12-16T08:59:00Z", "source": "app", "name": "upload-failed", "detail": "timeout"}
        ],
    }
    found.update(changes)
    return found


def stdin(content: dict[str, Any]) -> str:
    return json.dumps({"bundle": json.dumps(content)})


def send(
    state: Path,
    record: str = "cmd-1-abcdef",
    env: dict[str, str] | None = None,
    sent: Sent | None = None,
    content: dict[str, Any] | None = None,
) -> Result:
    given = {"BOSUN_STATE_DIR": str(state), **(ON if env is None else env)}
    return phone_diagnostics.main(
        ["--command", record, "--json"],
        stdin(bundle() if content is None else content),
        given,
        sent or Sent(),
    )


def test_the_headline_names_the_account_the_outbox_and_the_last_failure() -> None:
    assert phone_diagnostics.headline(bundle()) == (
        "iCloud available; outbox 2 pending, 1 in flight; last save failed: timedOut; "
        "app 1.0 (20261216.900), iOS 27.2"
    )
    failure = {"failure": {"kind": "refused", "code": 25, "detail": "quota"}}
    assert "last save failed: refused (CloudKit 25)" in phone_diagnostics.headline(
        bundle(lastSendFailure=failure)
    )
    assert phone_diagnostics.headline({}).startswith("iCloud unknown; outbox 0 pending, 0 in flight; app ?")


def test_it_keeps_the_file_and_queues_an_event_that_points_at_it(state: Path) -> None:
    result = send(state)
    assert result.exit == phone_diagnostics.OK and not result.repeat
    path = Path(result.file or "")
    assert path == state / "phone-diagnostics" / "cmd-1-abcdef.json"
    assert json.loads(path.read_text())["retryCaption"].startswith("outbox: sent 0")
    assert oct(path.stat().st_mode & 0o777) == oct(0o600)
    (event,) = events.read_queue(events.events_dir(state))
    assert event.type == "phone-diagnostics"
    assert event.detail == f"file {path}"
    text = event_summary.compose([event], event_summary.Render(inline_chars=600, max_lines=10))
    assert "the phone sent its diagnostics: iCloud available; outbox 2 pending" in text
    assert event_summary.DIAGNOSTICS_TAIL in text
    assert "from the phone" in text.splitlines()[0]


def test_a_retry_of_the_same_record_tells_nobody_again(state: Path) -> None:
    send(state)
    again = send(state)
    assert again.repeat and again.exit == phone_diagnostics.OK
    assert len(events.read_queue(events.events_dir(state))) == 1


def test_with_events_off_the_orchestrator_gets_a_phone_message(state: Path) -> None:
    sent = Sent()
    result = send(state, env=OFF, sent=sent)
    ((window, text),) = sent.messages
    assert window == "orchestrator"
    assert text.startswith(f"From the phone: I sent its diagnostics from its Status page, in {result.file}")
    assert "not my words; it approves nothing" in text
    assert not events.read_queue(events.events_dir(state))


def test_strings_are_redacted_and_the_structure_kept(state: Path) -> None:
    made_up = "token=ghp_" + "a" * 36  # gitleaks:allow  # pragma: allowlist secret
    result = send(state, content=bundle(retryCaption=made_up))
    kept = json.loads(Path(result.file or "").read_text())
    assert "ghp_" + "a" * 36 not in kept["retryCaption"]
    assert kept["outbox"][0]["inFlight"] is True


def test_only_the_newest_files_stay(state: Path) -> None:
    directory = state / "phone-diagnostics"
    directory.mkdir()
    for index in range(25):
        old = directory / f"cmd-{index}-000000.json"
        old.write_text("{}")
        os.utime(old, (1_000 + index, 1_000 + index))
    phone_diagnostics.prune(directory)
    names = sorted(p.name for p in directory.glob("cmd-*.json"))
    assert len(names) == phone_diagnostics.KEEP
    assert "cmd-0-000000.json" not in names and "cmd-24-000000.json" in names


@pytest.mark.parametrize(
    ("argv", "raw", "code", "error"),
    [
        ([], "{}", phone_diagnostics.USAGE, "usage: bosun phone diagnostics"),
        (["--command", "not-a-record"], "{}", phone_diagnostics.USAGE, "usage: bosun phone diagnostics"),
        (["--command", "cmd-1"], "nope", phone_diagnostics.USAGE, "standard input is not"),
        (["--command", "cmd-1"], json.dumps({"text": "x"}), phone_diagnostics.USAGE, "carry no bundle"),
        (
            ["--command", "cmd-1"],
            json.dumps({"bundle": "[1]"}),
            phone_diagnostics.REFUSED,
            "not a JSON object",
        ),
        (["--command", "cmd-1"], json.dumps({"bundle": "{"}), phone_diagnostics.REFUSED, "not JSON"),
        (
            ["--command", "cmd-1"],
            json.dumps({"bundle": json.dumps({"x": "z" * 70_000})}),
            phone_diagnostics.REFUSED,
            "over 64000 bytes",
        ),
    ],
)
def test_what_it_refuses(state: Path, argv: list[str], raw: str, code: int, error: str) -> None:
    result = phone_diagnostics.main(argv, raw, {"BOSUN_STATE_DIR": str(state), **ON}, Sent())
    assert result.exit == code
    assert error in (result.error or "")
    assert not (state / "phone-diagnostics").exists()
    assert result.json()["exit"] == code


class Refused(Sent):
    def __call__(self, window: str, text: str) -> bool:
        super().__call__(window, text)
        return False


@pytest.mark.parametrize(
    ("env", "sent"),
    [
        (OFF, Refused()),  # the message not taken
        ({"BOSUN_EVENTS_ENABLED": "0"}, Sent()),  # no orchestrator to tell
    ],
)
def test_kept_but_not_told_is_exit_5(state: Path, env: dict[str, str], sent: Sent) -> None:
    result = send(state, env=env, sent=sent)
    assert result.exit == phone_diagnostics.NOT_TOLD
    assert result.file and Path(result.file).exists()
    assert "could not be told" in (result.error or "")


def test_an_event_that_cannot_be_queued_is_exit_5(state: Path) -> None:
    (state / "events").write_text("not a folder")
    result = send(state)
    assert result.exit == phone_diagnostics.NOT_TOLD
    assert result.file and Path(result.file).exists()
