"""The disk the home folder is on, for the watchdog's disk checks (docs/watchdog.md): whether its free space
is below a threshold, and what to say then, naming bosun's biggest folders (the repo windows' worktrees
folders, the Mac VM suites' kept runs). Free space comes from `shutil.disk_usage` and the folders' sizes from
`du`, each through a function the caller passes, so the checks are tested without a disk. A folder is
measured only for an alert about to go out: `du` over a worktrees folder of a hundred checkouts takes a
minute."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path


GB = 1000**3  # as Finder and `df -H` count: a decimal gigabyte
# A threshold, once alerted, holds until free space is a quarter above it, so space that hovers around it (a
# build that writes and deletes) does not alert again each time it dips.
REARM_FACTOR = 1.25
# The most `du` may take over one folder; a folder it could not measure is named without a size.
DU_SECONDS = 120
SHOWN_FOLDERS = 5

Measure = Callable[[Path], int | None]


def free_bytes(path: Path) -> int:
    """The free space on the volume <path> is on, as a non-admin process may use it."""
    return shutil.disk_usage(path).free


def folder_bytes(path: Path) -> int | None:
    """What <path> takes on disk (`du -sk`, staying on its volume), or None when `du` failed or took too
    long."""
    try:
        done = subprocess.run(
            ["du", "-skx", str(path)],
            capture_output=True,
            text=True,
            timeout=DU_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = done.stdout.split("\t", 1)[0].strip()
    # du exits 1 for a file it could not read (another user's, one deleted as it went): the total still
    # counts.
    return int(first) * 1024 if first.isdigit() else None


def below(free: int, threshold_gb: float, alerted: bool) -> bool:
    """Whether <free> bytes is low for <threshold_gb> (0: the check is off); after an alert, until it rose
    REARM_FACTOR above it."""
    if threshold_gb <= 0:
        return False
    limit = threshold_gb * (REARM_FACTOR if alerted else 1)
    return free < limit * GB


def size_text(size: int) -> str:
    """<size> bytes as Finder would say it: 14.2 GB, 850 MB."""
    if size >= GB:
        return f"{size / GB:.1f} GB"
    return f"{max(size, 0) // 1000**2} MB"


def shown_path(path: Path, home: Path) -> str:
    """<path> with the home folder as ~."""
    try:
        return f"~/{path.relative_to(home)}"
    except ValueError:
        return str(path)


def existing(folders: Iterable[str]) -> list[Path]:
    """The folders that exist, each once, in the order given."""
    seen: list[Path] = []
    for folder in folders:
        path = Path(folder)
        if folder and path.is_dir() and path not in seen:
            seen.append(path)
    return seen


def biggest(folders: Sequence[Path], measure: Measure | None, home: Path) -> str:
    """bosun's folders, biggest first and at most SHOWN_FOLDERS, each with its size when <measure> is given
    and could measure it; "" when there are none."""
    if not folders:
        return ""
    sized = [(folder, measure(folder) if measure else None) for folder in folders]
    sized.sort(key=lambda pair: -(pair[1] or 0))
    shown = [
        f"{shown_path(folder, home)}{f' ({size_text(size)})' if size is not None else ''}"
        for folder, size in sized[:SHOWN_FOLDERS]
    ]
    more = len(sized) - SHOWN_FOLDERS
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def message(free: int, threshold_gb: float, setting: str, folders: str, critical: bool) -> str:
    """The alert: how much is free, below which threshold, bosun's biggest folders and what to do."""
    head = (
        f"Only {size_text(free)} free on the disk of your home folder (below {setting}, {threshold_gb:g} GB)"
    )
    if critical:
        head += ": windows and builds start failing to write soon"
    parts = [head + "."]
    if folders:
        parts.append(f"bosun's biggest folders: {folders}.")
    parts.append("`bosun worktrees` lists the finished worktrees it may remove, and why it keeps the others.")
    return " ".join(parts)
