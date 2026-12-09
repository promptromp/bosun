"""Files handed over with a task (`bosun delegate --attach <path>`): each is copied into the target
window's worktrees folder (`<repo>.worktrees`, worktrees_folder in lib/common.sh), in
`.bosun-attachments/<item>/`, and the task names the copy. That folder is outside the repository, so a copy is
never committed or pushed with the window's work, and the launch grants it to the window's agent
(`Profile.reads_worktrees_folder`: Claude Code's additionalDirectories, Codex's writable roots), so the window
reads it without a permission prompt that nobody may be at the Mac to answer. A path elsewhere (a screenshot
under ~/.claude/uploads) made the window stop at Claude Code's "read outside the working directories" prompt
(2026-12-07).

Every file is checked before any is copied, and the task is sent only once all are: a regular file (a link is
followed to one), at most MAX_BYTES, readable, not in one of bosun's own folders (its config, state, logs
and install hold its settings and records, which are not a task's to hand around), and on no hidden path, as
given or as its links lead (`~/.ssh`, `~/.aws`, `~/.config`, a repository's `.env`: where keys and settings
live), but for the folder Claude Code keeps a pasted image in (UPLOADS). The orchestrator may run `bosun
delegate` without asking, and a copy is read by the window without asking, so these checks are the guard the
permission prompt was. A copy never overwrites or
follows what is there: the window's agent may write in that folder, so each file is created exclusively, and
a name taken gets a number. A hand-over that is not delivered takes its copies back (remove), so a retry
neither leaves them behind nor numbers its own. The worktrees folder an attachments folder is made in goes
on record (agent_changes.record_attachments), also one that was there before bosun, so bosun uninstall
removes the copies there too.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_changes


ROOT = Path(__file__).resolve().parent.parent
FOLDER = agent_changes.ATTACHMENTS  # in the window's worktrees folder; bosun uninstall removes it
MAX_BYTES = 25 * 1024 * 1024
NAME_CHARS = re.compile(r"[^A-Za-z0-9._ +-]+")
MAX_NAME = 120
FALLBACK_NAME = "attachment"
CHUNK = 1024 * 1024
MAX_TRIES = 100  # names tried for one file before giving up (name, name-2, ...)
UPLOADS = Path(".claude") / "uploads"  # under the home folder: where Claude Code keeps a pasted image
HEADER = "Attached (copied where this window reads it without a permission prompt; read it there):"


class AttachError(Exception):
    """An attachment that cannot be handed over; the text says why, for a person to act on."""


def worktrees_folder(directory: str) -> str:
    """The worktrees folder the launch grants a window in <directory> (lib/common.sh's worktrees_folder, the
    one implementation); "" when it has none (not a git repository, or the home folder)."""
    try:
        found = subprocess.run(
            [
                "bash",
                "-c",
                'source "$1/lib/common.sh" && cd "$2" && worktrees_folder',
                "bash",
                ROOT,
                directory,
            ],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return found.stdout.strip() if found.returncode == 0 else ""


def in_any(path: Path, folders: Iterable[Path]) -> bool:
    """Whether <path> is one of <folders> or in one, however either is spelled (agent_changes.spellings)."""
    candidates = agent_changes.spellings(path)
    own = set().union(*(agent_changes.spellings(folder) for folder in folders))
    return any(folder == c or folder in c.parents for c in candidates for folder in own)


def hidden(path: Path, home: Path) -> bool:
    """Whether <path> (absolute) is a hidden file or in a hidden folder, but for those in <home>/UPLOADS."""
    uploads = home / UPLOADS
    if path == uploads or uploads in path.parents:
        return any(part.startswith(".") for part in path.relative_to(uploads).parts)
    return any(part.startswith(".") for part in path.parts[1:])


def check_source(raw: str, own_folders: Sequence[Path], home: Path) -> Path:
    """<raw> as a file that may be attached: its absolute path, or AttachError saying why not."""
    path = Path(os.path.abspath(os.path.expanduser(raw)))
    try:
        info = path.stat()  # a link is followed: what is copied is the file it leads to
    except OSError as error:
        raise AttachError(f"cannot attach {raw}: {error.strerror or error}") from error
    if not stat.S_ISREG(info.st_mode):
        raise AttachError(f"cannot attach {raw}: it is not a file")
    if info.st_size > MAX_BYTES:
        raise AttachError(f"cannot attach {raw}: it is over {MAX_BYTES // (1024 * 1024)} MB")
    if in_any(path, own_folders):
        raise AttachError(f"cannot attach {raw}: it is in one of bosun's own folders")
    if hidden(path, home) or hidden(Path(os.path.realpath(path)), Path(os.path.realpath(home))):
        raise AttachError(
            f"cannot attach {raw}: it is on a hidden path (a dot folder or file, where keys and settings "
            "live); copy what the task needs somewhere plain first"
        )
    if not os.access(path, os.R_OK):
        raise AttachError(f"cannot attach {raw}: it cannot be read")
    return path


def safe_name(name: str) -> str:
    """A file name kept to plain characters, never hidden or empty, at most MAX_NAME characters."""
    cleaned = NAME_CHARS.sub("-", name).strip(" .-")[:MAX_NAME]
    return cleaned or FALLBACK_NAME


def item_folder_name(ids: Sequence[str]) -> str:
    """The item's own folder: its ledger ids in plain characters (task:2026-12-07/ab12cd is
    task-2026-12-07-ab12cd)."""
    return safe_name("+".join(ids).replace(":", "-").replace("/", "-"))


def own_dir(path: Path) -> Path:
    """<path> as a folder of its own: made if missing (mode 0700), refused when it is a link or anything else
    (the window's agent may write beside it)."""
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as error:
        raise AttachError(f"cannot make {path}: {error.strerror or error}") from error
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        raise AttachError(f"cannot attach into {path}: it is not a folder")
    return path


def candidate_names(name: str) -> Iterable[str]:
    stem, dot, suffix = name.rpartition(".")
    stem, suffix = (stem, f".{suffix}") if dot and stem else (name, "")
    yield name
    for number in range(2, MAX_TRIES + 1):
        yield f"{stem}-{number}{suffix}"


def create_exclusive(folder: Path, name: str) -> tuple[Path, int]:
    """A new file in <folder> named <name>, or <name> with a number when that is taken; never through a
    link."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    for candidate in candidate_names(name):
        target = folder / candidate
        try:
            return target, os.open(target, flags, 0o600)
        except FileExistsError:
            continue
    raise AttachError(f"cannot attach {name}: {MAX_TRIES} names are taken in {folder}")


def copy_into(source: Path, folder: Path) -> Path:
    target, out = create_exclusive(folder, safe_name(source.name))
    try:
        with source.open("rb") as inp, os.fdopen(out, "wb") as dest:
            while chunk := inp.read(CHUNK):
                dest.write(chunk)
    except OSError as error:
        raise AttachError(f"cannot copy {source} to {target}: {error.strerror or error}") from error
    return target


def destination(directory: str, state_dir: Path) -> Path:
    """The window's worktrees folder (made, and put on record for bosun uninstall, when the window has not
    made it yet), or AttachError when it has none."""
    folder = worktrees_folder(directory)
    if not folder:
        raise AttachError(
            f"{directory} is not in a git repository, so its window has no worktrees folder to attach into"
        )
    if not os.path.isdir(folder) and agent_changes.make_folder(state_dir, folder) != 0:
        raise AttachError(f"cannot make {folder}, the window's worktrees folder, to attach into")
    return Path(folder)


def attach(
    paths: Sequence[str], directory: str, ids: Sequence[str], state_dir: Path, env: Mapping[str, str]
) -> list[Path]:
    """Copy <paths> for the item <ids> into the worktrees folder of the window in <directory>: every one is
    checked first, then each is copied; the copies' paths, in order."""
    own = agent_changes.bosuns_folders(state_dir, env)
    home = Path(env.get("HOME") or os.path.expanduser("~"))
    sources = [check_source(raw, own, home) for raw in paths]
    folder = item_folder(directory, ids, state_dir)
    return [copy_into(source, folder) for source in sources]


def item_folder(directory: str, ids: Sequence[str], state_dir: Path) -> Path:
    """The item's own folder in the worktrees folder of the window in <directory>, made (and the attachments
    folder put on record for bosun uninstall first) when missing."""
    worktrees = destination(directory, state_dir)
    attachments = worktrees / FOLDER
    if not attachments.exists() and not attachments.is_symlink():
        agent_changes.record_attachments(state_dir, str(worktrees))  # first, so bosun uninstall finds it
    return own_dir(own_dir(attachments) / item_folder_name(ids))


@dataclass(frozen=True)
class Placed:
    """Where each photo is in the window's item folder (all), and which of them this run copied (made)."""

    all: list[Path]
    made: list[Path]


def place_photos(photos: Sequence[Path], directory: str, ids: Sequence[str], state_dir: Path) -> Placed:
    """The phone's photos of the items <ids> (lib/phone_photos.py: bosun's own, so not checked as --attach's
    files are) in the window's item folder: each copied unless a photo of its name is there already (handed
    over before, or in a reply that came since), so a hand-over again or an update copies only what is new.
    Every photo's place, and the copies this call made."""
    folder = item_folder(directory, ids, state_dir)
    placed, made = [], []
    for photo in photos:
        there = folder / safe_name(photo.name)
        if not there.exists():
            there = copy_into(photo, folder)
            made.append(there)
        placed.append(there)
    return Placed(placed, made)


def remove(copies: Sequence[Path]) -> None:
    """Take back <copies> (a hand-over that was not delivered): each file, then its item's folder if that is
    left empty. Only what this run made, never through a link."""
    for copy in copies:
        with contextlib.suppress(FileNotFoundError):
            if not copy.is_symlink():
                copy.unlink()
    for folder in {copy.parent for copy in copies}:
        with contextlib.suppress(OSError):
            folder.rmdir()


def lines(copies: Sequence[Path]) -> str:
    """What the task says of its attachments: where each copy is."""
    return "\n".join([HEADER, *(f"- {copy}" for copy in copies)])
