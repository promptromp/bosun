#!/usr/bin/env python3
"""Prune the folders the Mac VM suites keep on this Mac, keeping the newest few.

`tests/sandbox/mac.sh` keeps a run's screens and pictures in a folder of its own under
`~/Library/Logs/bosun-sandbox` (`BOSUN_SANDBOX_KEEP`), named `<suite>-<YYYYMMDD>-<HHMMSS>`; with pictures
one takes about 18 MB. Before each suite run it calls `prune <root> --keep N`, which deletes all but the N
newest of them, newest by the time in their names, across the suites. Only a real folder whose whole name
has that shape is ever touched: `BOSUN_SANDBOX_KEEP` may name a folder that holds other things too, and a
link or a file is left alone. A missing root is nothing to do.

Usage: tools/sandbox_keep.py prune <root> [--keep N]   (N default 5; exit 0 done, 1 a folder not deleted)
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path


KEEP = 5
RUN_NAME = re.compile(r"[a-z][a-z0-9]*-(\d{8}-\d{6})")


def run_folders(root: Path) -> list[Path]:
    """The run folders under root, oldest first (by the time in the name; the suite breaks a tie)."""
    if not root.is_dir():
        return []
    found = []
    for entry in root.iterdir():
        match = RUN_NAME.fullmatch(entry.name)
        if match and entry.is_dir() and not entry.is_symlink():
            found.append((match.group(1), entry.name, entry))
    return [entry for _, _, entry in sorted(found)]


def stale(root: Path, keep: int) -> list[Path]:
    """The run folders to delete: all but the `keep` newest."""
    folders = run_folders(root)
    return folders[: max(len(folders) - max(keep, 0), 0)]


def prune(root: Path, keep: int) -> tuple[list[Path], list[str]]:
    """Deletes the stale run folders; what it deleted, and what it could not (as messages)."""
    deleted, failed = [], []
    for folder in stale(root, keep):
        try:
            shutil.rmtree(folder)
        except OSError as err:
            failed.append(f"could not delete {folder}: {err.strerror or err}")
        else:
            deleted.append(folder)
    return deleted, failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/sandbox_keep.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("prune", help="delete all but the newest run folders")
    cmd.add_argument("root", type=Path)
    cmd.add_argument("--keep", type=int, default=KEEP)
    args = parser.parse_args(argv)
    if args.keep < 0:
        parser.error("--keep must be 0 or more")
    deleted, failed = prune(args.root, args.keep)
    if deleted:
        print(f"pruned {len(deleted)} kept run folder(s) in {args.root}, kept the newest {args.keep}")
    for message in failed:
        print(message, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
