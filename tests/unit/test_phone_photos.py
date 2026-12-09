"""Unit tests for lib/phone_photos.py: photos sent with a compose from the phone, checked in the relay's
folder, kept with their item and pruned 14 days after it ends (docs/design/phone-composer.md, "Photos")."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import ledger
import phone_compose
import phone_photos
import pytest


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
ITEM = "task:2026-12-08/ab12cd"
COMMAND = "cmd-1765100000-abc123"


def inbox(folder: Path, *bodies: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for number, body in enumerate(bodies, start=1):
        (folder / f"{number}.jpg").write_bytes(body)
    return folder


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        ("1", None),
        ("4", None),
        ("5", "at most 4 photos go with one message"),
        ("0", "photos must be a count from 1 to 4"),
        ("02", "photos must be a count from 1 to 4"),
        ("two", "photos must be a count from 1 to 4"),
        ("", "photos must be a count from 1 to 4"),
    ],
)
def test_the_count_is_one_to_four(raw: str, problem: str | None) -> None:
    assert phone_photos.count_problem(raw) == problem


def test_the_inbox_gives_its_photos_in_name_order(tmp_path: Path) -> None:
    folder = inbox(tmp_path / "in", JPEG, JPEG + b"2")
    assert phone_photos.inbox(folder, 2) == [folder / "1.jpg", folder / "2.jpg"]


@pytest.mark.parametrize(
    ("bodies", "count", "error"),
    [
        ((JPEG,), 2, "the message has 2 photos, but the photos folder holds 1 files"),
        ((b"\x89PNG\r\n\x1a\n" + b"\x00" * 8,), 1, "1.jpg is not a JPEG"),
        ((b"",), 1, "1.jpg is empty or over 8 MB"),
    ],
)
def test_an_inbox_that_is_not_right_is_refused(
    tmp_path: Path, bodies: tuple[bytes, ...], count: int, error: str
) -> None:
    folder = inbox(tmp_path / "in", *bodies)
    with pytest.raises(phone_photos.PhotoError, match=error):
        phone_photos.inbox(folder, count)


def test_a_photo_over_the_size_limit_is_refused(tmp_path: Path) -> None:
    folder = inbox(tmp_path / "in", JPEG + b"\x00" * 32)
    with (
        mock.patch.object(phone_photos, "MAX_BYTES", 64),
        pytest.raises(phone_photos.PhotoError, match="over"),
    ):
        phone_photos.inbox(folder, 1)


def test_a_link_in_the_inbox_is_refused(tmp_path: Path) -> None:
    folder = inbox(tmp_path / "in")
    (tmp_path / "secret.jpg").write_bytes(JPEG)
    (folder / "1.jpg").symlink_to(tmp_path / "secret.jpg")
    with pytest.raises(phone_photos.PhotoError, match="not a plain file"):
        phone_photos.inbox(folder, 1)


def test_a_missing_inbox_is_refused(tmp_path: Path) -> None:
    with pytest.raises(phone_photos.PhotoError, match="cannot read the photos folder"):
        phone_photos.inbox(tmp_path / "gone", 1)


def test_photos_are_kept_with_the_item_named_by_their_command(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    sources = phone_photos.inbox(inbox(tmp_path / "in", JPEG, JPEG + b"2"), 2)
    made = phone_photos.keep(state, ITEM, COMMAND, sources)
    folder = state / "phone-attachments" / "task-2026-12-08-ab12cd"
    assert made == [folder / f"{COMMAND}-1.jpg", folder / f"{COMMAND}-2.jpg"]
    assert [path.read_bytes() for path in made] == [JPEG, JPEG + b"2"]
    assert oct(folder.stat().st_mode & 0o777) == "0o700"
    assert oct(made[0].stat().st_mode & 0o777) == "0o600"
    assert phone_photos.of(state, [ITEM]) == made


def test_a_retry_keeps_what_the_first_run_kept_and_makes_nothing(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    sources = phone_photos.inbox(inbox(tmp_path / "in", JPEG), 1)
    first = phone_photos.keep(state, ITEM, COMMAND, sources)
    assert phone_photos.keep(state, ITEM, COMMAND, sources) == []
    assert phone_photos.of(state, [ITEM]) == first


def test_a_reply_s_photos_join_the_item_s(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    sources = phone_photos.inbox(inbox(tmp_path / "in", JPEG), 1)
    phone_photos.keep(state, ITEM, "cmd-1", sources)
    phone_photos.keep(state, ITEM, "cmd-2", sources)
    assert [path.name for path in phone_photos.of(state, [ITEM])] == ["cmd-1-1.jpg", "cmd-2-1.jpg"]


def test_a_copy_cut_short_leaves_no_photo_and_nothing_made(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    sources = phone_photos.inbox(inbox(tmp_path / "in", JPEG, JPEG), 2)
    real = os.rename
    calls = []

    def second_fails(source: str | Path, target: str | Path) -> None:
        calls.append(target)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        real(source, target)

    with (
        mock.patch("phone_photos.os.rename", second_fails),
        pytest.raises(phone_photos.PhotoError, match="No space left"),
    ):
        phone_photos.keep(state, ITEM, COMMAND, sources)
    assert not phone_photos.folder_of(state, ITEM).exists()


def test_a_temporary_name_is_never_a_kept_photo(tmp_path: Path) -> None:
    folder = phone_photos.folder_of(tmp_path, ITEM)
    folder.mkdir(parents=True)
    (folder / f".{COMMAND}-1.jpg.123.tmp").write_bytes(JPEG)
    (folder / f"{COMMAND}-1.jpg").write_bytes(JPEG)
    assert [path.name for path in phone_photos.of(tmp_path, [ITEM])] == [f"{COMMAND}-1.jpg"]


def test_an_item_without_photos_has_none(tmp_path: Path) -> None:
    assert phone_photos.of(tmp_path, [ITEM]) == []


# ---- how long they are kept --------------------------------------------------------------------------------


T0 = datetime(2026, 12, 8, 12, tzinfo=UTC)


def item(state: str, updated: datetime, kind: str = "task") -> dict[str, object]:
    return {"kind": kind, "state": state, "updated_at": updated.isoformat()}


def test_photos_are_past_keeping_14_days_after_their_item_ends() -> None:
    items = {
        "task:2026-12-08/open01": item("accepted", T0 - timedelta(days=90)),
        "task:2026-12-08/done13": item("done", T0 - timedelta(days=13)),
        "task:2026-12-08/done14": item("done", T0 - timedelta(days=14)),
    }
    ended = phone_photos.ends(items, T0)
    assert ended == {
        "task-2026-12-08-open01": False,
        "task-2026-12-08-done13": False,
        "task-2026-12-08-done14": True,
    }
    assert phone_photos.past_keeping("task-2026-12-08-done14", ended, orphan=False)
    assert not phone_photos.past_keeping("task-2026-12-08-done13", ended, orphan=True)
    # A hand-over of several items: only when every one of them is past keeping.
    assert not phone_photos.past_keeping("task-2026-12-08-done14+task-2026-12-08-open01", ended, orphan=True)
    # Gone from the ledger: only an orphan, old enough that no compose is still filing it.
    assert not phone_photos.past_keeping("task-2026-12-08-filing", ended, orphan=False)
    assert phone_photos.past_keeping("task-2026-12-08-filing", ended, orphan=True)


@pytest.fixture
def state(tmp_path: Path) -> Path:
    directory = tmp_path / "state"
    ledger.configure(directory)
    return directory


def filed(state: Path, tmp_path: Path, command: str) -> str:
    folder = inbox(tmp_path / command, JPEG)
    compose = phone_compose.Compose(text="look at this", command=command, photos=1, photos_dir=str(folder))
    result = phone_compose.write(state, compose, {}, lambda _w, _t: True)
    assert result.exit == phone_compose.OK and result.item
    return result.item


def close(state: Path, item_id: str) -> None:
    with ledger.locked_ledger(write=True) as book:
        book["items"][item_id]["state"] = "done"


def test_the_prune_removes_what_is_past_keeping_and_only_that(state: Path, tmp_path: Path) -> None:
    ended, open_ = filed(state, tmp_path, "cmd-1"), filed(state, tmp_path, "cmd-2")
    close(state, ended)
    worktrees = tmp_path / "acme-api.worktrees"
    window = worktrees / ".bosun-attachments" / delegate_attach_name(ended)
    window.mkdir(parents=True)
    (window / "cmd-1-1.jpg").write_bytes(JPEG)
    (window / "notes.txt").write_text("handed over with --attach")  # never a photo: it stays
    relay_left = state / "relay" / "inbox" / "cmd-9"
    relay_left.mkdir(parents=True)
    (relay_left / "1.jpg").write_bytes(JPEG)
    with mock.patch("agent_changes.attachments_made", return_value=(str(worktrees),)):
        assert phone_photos.prune(state, datetime.now(UTC) + timedelta(days=13)) == [
            "photos: removed 0 kept, 0 in windows and 1 left in the relay's inbox"
        ]
        assert phone_photos.prune(state, datetime.now(UTC) + timedelta(days=15)) == [
            "photos: removed 1 kept, 1 in windows and 0 left in the relay's inbox"
        ]
    assert not phone_photos.folder_of(state, ended).exists()
    assert phone_photos.of(state, [open_])  # an open item's photos stay
    assert sorted(path.name for path in window.iterdir()) == ["notes.txt"]


def delegate_attach_name(item_id: str) -> str:
    return item_id.replace(":", "-").replace("/", "-")


def test_a_folder_a_compose_is_still_filing_stays(state: Path, tmp_path: Path) -> None:
    filed(state, tmp_path, "cmd-1")  # a ledger to read
    filing = phone_photos.folder_of(state, "task:2026-12-08/zzzzzz")
    filing.mkdir()
    (filing / "cmd-3-1.jpg").write_bytes(JPEG)
    assert phone_photos.prune(state, datetime.now(UTC)) == []
    assert filing.exists()
    later = datetime.now(UTC) + timedelta(days=2)
    assert phone_photos.prune(state, later) == [
        "photos: removed 1 kept, 0 in windows and 0 left in the relay's inbox"
    ]


def test_a_ledger_that_cannot_be_read_prunes_nothing(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "ledger.json").write_text("not json")
    (lines,) = [phone_photos.prune(state, T0)]
    assert lines and lines[0].startswith("photos: not pruned, the ledger cannot be read")


def test_the_prune_s_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert phone_photos.main(["prune"]) == 2
    assert phone_photos.main(["prune", "--state-dir", str(tmp_path)]) == 0
