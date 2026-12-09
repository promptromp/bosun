"""Photos sent with a compose from the phone (docs/design/phone-composer.md, "Photos"): the relay fetches a
command's photos from iCloud into its inbox (`<state>/relay/inbox/cmd-<id>/`) and runs `bosun phone compose
--photos <that folder>`; here they are checked and kept with the item, in `<state>/phone-attachments/<item>/`,
named by the command that brought them (`cmd-<id>-1.jpg`), so a retry of the same command finds them there and
a reply's photos join the item's. `bosun delegate` copies an item's photos where its window reads them
(lib/delegate_attach.py), and the folder is the record of what the item has: the ledger's history entry only
counts them.

The folder is bosun's working state (`phone-attachments` in lib/file_tables.py): an update's backup does not
hold photos, and bosun uninstall removes them.

Limits (the owner's choice, decision:task:2026-12-08/1amcsr/bmrgej: 4 photos, 2048 pixels, never the
originals): at most MAX_PHOTOS, each a JPEG of at most MAX_BYTES. The phone scales every photo to 2048 pixels
on its long side and re-encodes it as a JPEG without its metadata before it sends it; the Mac checks only the
count, the size and that each file is a JPEG.

The orchestrator reads an item's photos to route it (the owner's choice,
decision:task:2026-12-08/1amcsr/f7krmk): its settings allow reading this folder, and the phone event names the
files. An item with photos is never handed to a window whose agent is not given its worktrees folder (agy):
bosun delegate refuses it (decision:task:2026-12-08/1amcsr/hv7645)."""

from __future__ import annotations

import contextlib
import os
import re
import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import agent_changes
import delegate_attach
import ledger


FOLDER = "phone-attachments"
INBOX = Path("relay") / "inbox"  # where the relay fetches a command's photos, one folder per command
MAX_PHOTOS = 4  # decision:task:2026-12-08/1amcsr/bmrgej
MAX_BYTES = 8 * 1024 * 1024  # a 2048-pixel JPEG is about 1 MB; room for a busy screenshot
JPEG_START = b"\xff\xd8\xff"
SUFFIX = ".jpg"
CHUNK = 1024 * 1024


class PhotoError(Exception):
    """The photos the relay passed cannot be kept; the text says why."""


def count_problem(raw: str) -> str | None:
    """Why the args' `photos` (a count, as text) is not one bosun takes; None when it is."""
    if not raw.isdigit() or raw.startswith("0"):
        return f"photos must be a count from 1 to {MAX_PHOTOS}"
    if int(raw) > MAX_PHOTOS:
        return f"at most {MAX_PHOTOS} photos go with one message"
    return None


def _is_jpeg(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(len(JPEG_START)) == JPEG_START


def _checked(path: Path) -> Path:
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        raise PhotoError(f"{path.name} in the photos folder is not a plain file")
    if info.st_size == 0 or info.st_size > MAX_BYTES:
        raise PhotoError(f"{path.name} is empty or over {MAX_BYTES // (1024 * 1024)} MB")
    if not _is_jpeg(path):
        raise PhotoError(f"{path.name} is not a JPEG")
    return path


def inbox(folder: Path, count: int) -> list[Path]:
    """The <count> photos in the relay's <folder>, in name order, each checked; PhotoError if the folder holds
    anything else or another number of them."""
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise PhotoError(f"{folder} is not a folder")
        names = sorted(entry.name for entry in os.scandir(folder))
    except OSError as error:
        raise PhotoError(f"cannot read the photos folder {folder}: {error.strerror or error}") from error
    if len(names) != count:
        raise PhotoError(f"the message has {count} photos, but the photos folder holds {len(names)} files")
    return [_checked(folder / name) for name in names]


def folder_of(state_dir: Path, item_id: str) -> Path:
    """Where the item's photos are kept: phone-attachments/<the item's id in plain characters>."""
    return state_dir / FOLDER / delegate_attach.item_folder_name([item_id])


def _copy(source: Path, target: Path) -> None:
    """<source> copied to <target> through a hidden temporary name, so a copy cut short never takes the
    photo's name (a retry, which keeps the names it finds, would keep it truncated)."""
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    out = os.open(temporary, flags, 0o600)
    try:
        with source.open("rb") as inp, os.fdopen(out, "wb") as dest:
            while chunk := inp.read(CHUNK):
                dest.write(chunk)
            dest.flush()
            os.fsync(dest.fileno())
        os.rename(temporary, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
        raise


def names_for(command: str, count: int) -> list[str]:
    """The kept photos' names for <command>'s <count> photos: cmd-<id>-1.jpg and on."""
    return [f"{command}-{number}{SUFFIX}" for number in range(1, count + 1)]


def keep(state_dir: Path, item_id: str, command: str, sources: Sequence[Path]) -> list[Path]:
    """<sources> kept with <item_id>, named by <command>; the files this call made (a name already there is
    the same command's earlier run, the relay retrying, and is kept as it is). On a failure nothing this call
    made is left, and PhotoError says why."""
    folder = folder_of(state_dir, item_id)
    made: list[Path] = []
    try:
        for parent in (state_dir / FOLDER, folder):
            with contextlib.suppress(FileExistsError):
                parent.mkdir(mode=0o700)
            if not stat.S_ISDIR(os.lstat(parent).st_mode):
                raise PhotoError(f"{parent} is not a folder")
        for source, name in zip(sources, names_for(command, len(sources)), strict=True):
            target = folder / name
            if not target.exists():
                _copy(source, target)
                made.append(target)
        return made
    except OSError as error:
        forget(made)
        raise PhotoError(f"cannot keep the photos in {folder}: {error.strerror or error}") from error
    except PhotoError:
        forget(made)
        raise


def forget(paths: Sequence[Path]) -> None:
    """Remove <paths> (photos this run kept, when its write did not land), then their folder when empty."""
    for path in paths:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    for folder in {path.parent for path in paths}:
        with contextlib.suppress(OSError):
            folder.rmdir()


def kept_name(name: str) -> bool:
    """Whether <name> is a kept photo (cmd-<id>-<n>.jpg), not a copy cut short (.<name>.<pid>.tmp)."""
    return name.endswith(SUFFIX) and not name.startswith(".")


def of(state_dir: Path, item_ids: Sequence[str]) -> list[Path]:
    """The photos kept with each of <item_ids>, in name order (so in the order they were sent); none when an
    item has no folder."""
    found: list[Path] = []
    for item_id in item_ids:
        folder = folder_of(state_dir, item_id)
        with contextlib.suppress(OSError):
            found += sorted(
                (folder / entry.name for entry in os.scandir(folder) if kept_name(entry.name)),
                key=lambda path: path.name,
            )
    return found


# ---- how long they are kept --------------------------------------------------------------------------------

KEEP_AFTER_END = timedelta(days=14)  # the owner's choice, decision:task:2026-12-08/1amcsr/en84fd
# A folder with no ledger item (a compose cut short), or an inbox the relay left: gone after a day.
ORPHAN_AGE = timedelta(days=1)
PHOTO_NAME = re.compile(r"cmd-[A-Za-z0-9-]{1,80}-\d+\.jpg")


def ends(items: Mapping[str, Any], now: datetime) -> dict[str, bool]:
    """Each item's folder name (as item_folder_name makes it, never parsed back), and whether its photos are
    past keeping: it ended (a terminal state) KEEP_AFTER_END or more ago. Its last change is when it ended, so
    a note after the end keeps its photos longer, never shorter."""
    return {
        delegate_attach.item_folder_name([item_id]): not ledger.is_open(item)
        and ledger.parse_time(item["updated_at"]) + KEEP_AFTER_END <= now
        for item_id, item in items.items()
    }


def past_keeping(name: str, ended: Mapping[str, bool], orphan: bool) -> bool:
    """Whether the folder <name> (one item's, or a hand-over's of several, joined by +) holds photos past
    keeping: each of its items ended long enough ago, or is gone from the ledger and the folder is an <orphan>
    (old enough that no compose is still filing it)."""
    return all(ended.get(part, orphan) for part in name.split("+"))


def _old(path: Path, now: datetime) -> bool:
    return datetime.fromtimestamp(os.lstat(path).st_mtime, UTC) + ORPHAN_AGE <= now


def _empty(folder: Path, wanted: Callable[[str], bool]) -> int:
    """The plain files in <folder> that <wanted> names removed, then the folder if that left it empty; how
    many files went. Never through a link."""
    gone = 0
    for entry in os.scandir(folder):
        if wanted(entry.name) and entry.is_file(follow_symlinks=False):
            os.unlink(entry.path)
            gone += 1
    with contextlib.suppress(OSError):
        folder.rmdir()
    return gone


def _folders(parent: Path) -> list[Path]:
    with contextlib.suppress(OSError):
        return [Path(e.path) for e in os.scandir(parent) if e.is_dir(follow_symlinks=False)]
    return []


def _prune_kept(state_dir: Path, ended: Mapping[str, bool], now: datetime) -> int:
    return sum(
        _empty(folder, lambda _name: True)
        for folder in _folders(state_dir / FOLDER)
        if past_keeping(folder.name, ended, _old(folder, now))
    )


def _prune_copies(state_dir: Path, ended: Mapping[str, bool]) -> int:
    """The photos in the windows' attachments folders past keeping; a file handed over with --attach stays."""
    return sum(
        _empty(folder, lambda name: PHOTO_NAME.fullmatch(name) is not None)
        for worktrees in agent_changes.attachments_made(state_dir)
        for folder in _folders(Path(worktrees) / delegate_attach.FOLDER)
        if past_keeping(folder.name, ended, orphan=True)
    )


def prune(state_dir: Path, now: datetime) -> list[str]:
    """The photos past keeping removed: the kept ones in phone-attachments/, their copies in the windows'
    attachments folders (only the photos: a file handed over with --attach stays), and what the relay left in
    its inbox. One line for what it did, or why it did nothing."""
    try:
        ended = ends(ledger.load_at(state_dir)["items"], now)
    except (ledger.LedgerError, OSError, ValueError) as error:
        return [f"photos: not pruned, the ledger cannot be read ({error})"]
    kept = _prune_kept(state_dir, ended, now)
    copies = _prune_copies(state_dir, ended)
    inbox = sum(_empty(f, lambda _name: True) for f in _folders(state_dir / INBOX) if _old(f, now))
    if not (kept or copies or inbox):
        return []
    return [f"photos: removed {kept} kept, {copies} in windows and {inbox} left in the relay's inbox"]


PRUNE_USAGE = ["prune", "--state-dir", "<dir>"]


def main(argv: Sequence[str]) -> int:
    """`phone_photos.py prune --state-dir <dir>`, which bosun morning runs once a day."""
    if len(argv) != len(PRUNE_USAGE) or list(argv[:2]) != PRUNE_USAGE[:2]:
        print("usage: phone_photos.py prune --state-dir <dir>", file=sys.stderr)
        return 2
    for line in prune(Path(argv[2]), datetime.now(UTC)):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
