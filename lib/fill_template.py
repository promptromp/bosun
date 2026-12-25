"""A template with its placeholders filled in: `__NAME__` becomes the value given as NAME=value. bosun's
launchd jobs are made from templates/*.plist this way (`fill_template` in lib/common.sh). A placeholder with
no value is an error, and nothing is printed then: a job is never written half filled in.

usage: fill_template.py <template> [NAME=value ...]
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path


PLACEHOLDER = re.compile(rb"__([A-Z]+(?:_[A-Z]+)*)__")


class Unfilled(Exception):
    """The placeholders of a template that no value was given for."""


def filled(template: bytes, values: Mapping[bytes, bytes]) -> bytes:
    """<template> with each placeholder's value in its place, as it is: a value is never filled in itself."""
    missing = sorted({name.decode() for name in PLACEHOLDER.findall(template) if name not in values})
    if missing:
        raise Unfilled(", ".join(missing))
    return PLACEHOLDER.sub(lambda found: values[found[1]], template)


def main(argv: Sequence[str]) -> int:
    template = Path(argv[0])
    # (Bytes throughout: launchd starts bosun with no locale, and a path may hold any character.)
    values = dict(os.fsencode(pair).split(b"=", 1) for pair in argv[1:])
    try:
        text = filled(template.read_bytes(), values)
    except OSError as exc:
        print(f"could not read {template}: {exc.strerror}", file=sys.stderr)
        return 1
    except Unfilled as exc:
        print(f"{template}: no value for {exc}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
