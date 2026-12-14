"""The files a report names, kept in bosun's state folder so that they outlive the worktree they were
written in (docs/day.md, "Worktrees that are done"; docs/ledger.md for the report).

A repo window writes its findings (an investigation's answer, a review, a run's notes) in its own worktree,
where it may write without a permission prompt, and names the file in `bosun ledger report --result`. The
report keeps a copy here, `$BOSUN_STATE_DIR/findings/<item>/<name>`, and records the copy's path: that path
still holds once `bosun worktrees` removes the worktree, and the orchestrator may read here (a Read rule, as
for the phone's photos). `bosun worktrees` counts a file of a worktree whose copy is here, byte for byte, as
nothing lost, and removes it with the worktree.

Only a regular file of at most MAX_BYTES is kept; a URL, a folder or a bigger file stays a result as it was
given. A copy is never overwritten: the same bytes reuse the copy there, other bytes under the same name take
<name>-2 and on, so every version a report named stays."""

from __future__ import annotations

import os
import stat
import subprocess
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import delegate_attach
import journal


FOLDER = "findings"
MAX_BYTES = 5 * 1024 * 1024
TRACKED = "git tracks it"  # never said: a tracked file holds no worktree
CHUNK = 1024 * 1024


def store(state_dir: Path) -> Path:
    return state_dir / FOLDER


def local_file(result: str, cwd: Path) -> Path | None:
    """<result> as a regular file on this Mac (relative to <cwd>), its real path; None for a URL, a folder, a
    link or a missing file, which stay as given."""
    if not result or "://" in result:
        return None
    path = Path(os.path.expanduser(result))
    path = path if path.is_absolute() else cwd / path
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return Path(os.path.realpath(path)) if stat.S_ISREG(info.st_mode) else None


def tracked(path: Path) -> bool:
    """Whether git tracks <path> in its repository: then its commits keep it, and so does its worktree."""
    try:
        done = subprocess.run(
            ["git", "-C", str(path.parent), "ls-files", "--error-unmatch", "--", path.name],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def why_left(path: Path, home: Path) -> str | None:
    """Why the local file <path> (real) is not kept, or None: outside the home folder, or in a dot folder of
    it (~/.ssh, ~/.config, ~/.claude, bosun's own state), where keys and settings live; too big; or tracked
    by git, which keeps it."""
    home = Path(os.path.realpath(home))
    if home not in path.parents:
        return "it is outside your home folder"
    if path.relative_to(home).parts[0].startswith("."):
        return "it is in a dot folder of your home folder"
    try:
        if path.stat().st_size > MAX_BYTES:
            return f"it is over {MAX_BYTES // (1024 * 1024)} MB"
    except OSError as error:
        return f"it cannot be read: {error.strerror or error}"
    return TRACKED if tracked(path) else None


def kept_files(state_dir: Path) -> Iterator[Path]:
    """Every copy kept, in no order."""
    root = store(state_dir)
    if not root.is_dir():
        return
    for folder in root.iterdir():
        if folder.is_dir() and not folder.is_symlink():
            yield from (path for path in folder.iterdir() if path.is_file() and not path.is_symlink())


def same_bytes(left: Path, right: Path) -> bool:
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
        with left.open("rb") as one, right.open("rb") as two:
            while chunk := one.read(CHUNK):
                if chunk != two.read(CHUNK):
                    return False
            return True
    except OSError:
        return False


def names_for(name: str) -> set[str]:
    """The names a copy of a file named <name> may have: its own, or with a number."""
    return set(delegate_attach.candidate_names(delegate_attach.safe_name(name)))


def copy_of(state_dir: Path, path: Path, candidates: Iterable[Path] | None = None) -> Path | None:
    """The copy kept of <path>: of its name and its bytes (in <candidates>, else the whole store), or None."""
    names = names_for(path.name)
    for kept in candidates if candidates is not None else kept_files(state_dir):
        if kept != path and kept.name in names and same_bytes(kept, path):
            return kept
    return None


def is_kept(state_dir: Path, path: Path) -> bool:
    """Whether <path> is itself a copy in the store."""
    try:
        return path.resolve().is_relative_to(store(state_dir).resolve())
    except OSError:
        return False


def keep(state_dir: Path, item_id: str, path: Path, once: bool = False) -> tuple[Path, bool] | None:
    """A copy of <path> in the item's folder of the store, and whether it is new: the copy there with the
    same bytes, else a new one (never over another). With <once>, None instead of a new one when a copy of
    that name is there already (the file changed since). OSError when it cannot be made."""
    folder = store(state_dir) / delegate_attach.item_folder_name([item_id])
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = path.read_bytes()
    taken = False
    for name in delegate_attach.candidate_names(delegate_attach.safe_name(path.name)):
        target = folder / name
        if target.exists():
            if same_bytes(target, path):
                return target, False
            taken = True
            continue
        if once and taken:
            return None
        try:
            journal.create_new(target, data, 0o600)
        except FileExistsError:
            if same_bytes(target, path):
                return target, False
            continue
        return target, True
    raise OSError(f"no free name for {path.name} in {folder}")


@dataclass(frozen=True)
class Kept:
    """What keeping a report's results did."""

    results: list[str]  # the results, each local file's as its copy's path
    made: list[tuple[Path, Path]] = field(default_factory=list)  # (file, its new copy)
    left: list[str] = field(default_factory=list)  # why a local file was not kept

    def made_lines(self) -> list[str]:
        return [f"kept a copy of {source} at {copy}" for source, copy in self.made]

    def lines(self) -> list[str]:
        return self.made_lines() + self.left


def kept_results(
    state_dir: Path,
    item_id: str,
    results: Sequence[str],
    cwd: Path,
    home: Path | None = None,
    once: bool = False,
) -> Kept:
    """<results> with each local file replaced by its kept copy's path (see keep for <once>). A local file
    that is not kept stays as given, and says why (but for one git tracks)."""
    kept = Kept([])
    for result in results:
        kept.results.append(keep_result(kept, state_dir, item_id, result, (cwd, home or Path.home()), once))
    return kept


def keep_result(
    kept: Kept, state_dir: Path, item_id: str, result: str, where: tuple[Path, Path], once: bool
) -> str:
    """<result> as recorded: its copy's path, or itself; what was done noted in <kept>. <where>: the folder a
    relative result is in, and the home folder."""
    path = local_file(result, where[0])
    if path is None or is_kept(state_dir, path):
        return result
    if why := why_left(path, where[1]):
        if why != TRACKED:
            kept.left.append(f"left {path} as given: {why}")
        return result
    try:
        copy = keep(state_dir, item_id, path, once)
    except OSError as error:
        kept.left.append(f"could not keep a copy of {path}: {error.strerror or error}")
        return result
    if copy is None:
        return result
    if copy[1]:
        kept.made.append((path, copy[0]))
    return str(copy[0])
