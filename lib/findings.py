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
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import delegate_attach
import journal


FOLDER = "findings"
MAX_BYTES = 5 * 1024 * 1024
CHUNK = 1024 * 1024


def store(state_dir: Path) -> Path:
    return state_dir / FOLDER


def plain_place(path: Path, home: Path) -> bool:
    """Whether <path> (real) is in the home folder, but not in a dot folder of it (~/.ssh, ~/.config,
    ~/.claude, bosun's own state): where keys and settings live, which no copy is made of."""
    home = Path(os.path.realpath(home))
    if home not in path.parents:
        return False
    return not path.relative_to(home).parts[0].startswith(".")


def local_file(result: str, cwd: Path, home: Path) -> Path | None:
    """<result> as a regular file of at most MAX_BYTES in a plain place of <home> (relative to <cwd>), else
    None: a URL, a folder, a link, a missing or a bigger file stays as it was given, as does one elsewhere."""
    if not result or "://" in result:
        return None
    path = Path(os.path.expanduser(result))
    path = path if path.is_absolute() else cwd / path
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
        return None
    real = Path(os.path.realpath(path))
    return real if plain_place(real, home) else None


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


def copy_of(state_dir: Path, path: Path, candidates: Iterable[Path] | None = None) -> Path | None:
    """The copy kept of <path>'s bytes (in <candidates>, else the whole store), or None."""
    for kept in candidates if candidates is not None else kept_files(state_dir):
        if kept != path and same_bytes(kept, path):
            return kept
    return None


def is_kept(state_dir: Path, path: Path) -> bool:
    """Whether <path> is itself a copy in the store."""
    try:
        return path.resolve().is_relative_to(store(state_dir).resolve())
    except OSError:
        return False


def keep(state_dir: Path, item_id: str, path: Path) -> tuple[Path, bool]:
    """A copy of <path> in the item's folder of the store, and whether it is new: the copy there with the same
    bytes, else a new one (never over another). OSError when it cannot be made."""
    folder = store(state_dir) / delegate_attach.item_folder_name([item_id])
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = path.read_bytes()
    for name in delegate_attach.candidate_names(delegate_attach.safe_name(path.name)):
        target = folder / name
        if target.exists():
            if same_bytes(target, path):
                return target, False
            continue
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
    failed: list[str] = field(default_factory=list)  # why a file was not kept

    def lines(self) -> list[str]:
        return [f"kept a copy of {source} at {copy}" for source, copy in self.made] + self.failed


def kept_results(
    state_dir: Path, item_id: str, results: Sequence[str], cwd: Path, home: Path | None = None
) -> Kept:
    """<results> with each local file replaced by its kept copy's path. A file that could not be copied stays
    as given, and says why."""
    kept = Kept([])
    for result in results:
        path = local_file(result, cwd, home or Path.home())
        if path is None or is_kept(state_dir, path):
            kept.results.append(result)
            continue
        try:
            copy, new = keep(state_dir, item_id, path)
        except OSError as error:
            kept.results.append(result)
            kept.failed.append(f"could not keep a copy of {path}: {error.strerror or error}")
            continue
        kept.results.append(str(copy))
        if new:
            kept.made.append((path, copy))
    return kept
