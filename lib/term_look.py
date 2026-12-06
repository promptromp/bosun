"""The installer's look (docs/design/init.md, "The look"): a `==>` heading per phase, as Homebrew and bun
print theirs, the detail under it dimmed, and a mark per line: ✓ done or there, ! for you to do, - for
later, ✗ missing.

Pure: each helper returns its text with the terminal's own 16 colours in it, and `render` takes them out
where colour is not wanted (https://no-color.org: NO_COLOR, TERM=dumb, not a terminal) and puts ASCII for
the marks where the terminal's locale is not UTF-8; `say` never fails on what its stream cannot encode.
lib/look.sh says the same in sh for preflight.sh and install.sh, and get.sh has its own copy (it runs on
its own, before any of bosun is there); tests/unit/test_term_look.py holds the three to one output.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import TextIO


# A parent that shows a child's lines on a terminal through a pipe (bosun init running install.sh, which
# runs bosun doctor) sets it to 1, since the child's own stdout is no terminal; NO_COLOR still wins.
COLOR_ENV = "BOSUN_COLOR"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
RESET, BOLD, DIM, UNDERLINE = "\x1b[0m", "\x1b[1m", "\x1b[2m", "\x1b[4m"
HEAD, ACCENT, GOOD_BOLD = "\x1b[1;34m", "\x1b[1;36m", "\x1b[1;32m"
GREEN, YELLOW, RED, CYAN = "\x1b[32m", "\x1b[33m", "\x1b[31m", "\x1b[36m"
OK, TODO, LATER, FAIL = "✓", "!", "-", "✗"
DOT, BAR = "·", "━"
# What each mark becomes where the locale is not UTF-8 (the last: an en dash). Only these: a repo's path or
# the Mac's name is shown as it is, as before.
ASCII = str.maketrans({OK: "+", FAIL: "x", DOT: "-", BAR: "=", "…": "...", "\u2013": "-"})
INDENT = "    "
BAR_WIDTH = 18


def wants_color(out: TextIO, environ: Mapping[str, str] = os.environ) -> bool:
    if environ.get("NO_COLOR") or environ.get("TERM") == "dumb":
        return False
    return out.isatty() or environ.get(COLOR_ENV) == "1"


def wants_unicode(out: TextIO, environ: Mapping[str, str] = os.environ) -> bool:
    """The marks as they are where the locale says UTF-8 (as lib/look.sh decides) and <out> can write them."""
    locale = environ.get("LC_ALL") or environ.get("LC_CTYPE") or environ.get("LANG") or ""
    if "utf-8" not in locale.lower() and "utf8" not in locale.lower():
        return False
    try:
        (OK + FAIL + DOT + BAR).encode(getattr(out, "encoding", None) or "ascii")
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def render(text: str, color: bool, unicode: bool) -> str:
    """<text> as the terminal shows it: without its colours unless <color>, in ASCII unless <unicode>."""
    text = text if color else ANSI.sub("", text)
    return text if unicode else text.translate(ASCII)


def say(text: str, out: TextIO, environ: Mapping[str, str] = os.environ) -> None:
    """<text> and a newline on <out>, rendered for it: what its encoding cannot write is ?, not an error."""
    shown = render(text, wants_color(out, environ), wants_unicode(out, environ)) + "\n"
    encoding = getattr(out, "encoding", None) or "utf-8"
    out.write(shown.encode(encoding, "replace").decode(encoding))
    out.flush()


def paint(code: str, text: str) -> str:
    return f"{code}{text}{RESET}"


def heading(text: str, note: str = "") -> str:
    """`==> Setting up`, with an optional dimmed note after it."""
    return f"{paint(HEAD, '==>')} {paint(BOLD, text)}" + (f" {paint(DIM, f'{DOT} {note}')}" if note else "")


def ok(text: str) -> str:
    return f"{INDENT}{paint(GREEN, OK)} {text}"


def todo(text: str) -> str:
    """A step of yours before bosun can go on."""
    return f"{INDENT}{paint(YELLOW, TODO)} {text}"


def later(text: str) -> str:
    """Said, and nothing for you to do now."""
    return f"{INDENT}{paint(DIM, LATER)} {text}"


def fail(text: str) -> str:
    return f"{INDENT}{paint(RED, FAIL)} {text}"


def detail(text: str) -> str:
    return f"{INDENT}{paint(DIM, text)}"


def step_bar(step: int, steps: int) -> str:
    """How far the questions have come: the part done in cyan, the rest dimmed."""
    done = round(BAR_WIDTH * step / steps) if steps else 0
    return paint(CYAN, BAR * done) + paint(DIM, BAR * (BAR_WIDTH - done))


def commands(rows: tuple[tuple[str, str], ...]) -> list[str]:
    """The closing table: what each command is for, dimmed, and the command in bold."""
    width = max((len(what) for what, _ in rows), default=0)
    return [f"  {paint(DIM, f'{what:<{width}}')}  {paint(BOLD, command)}" for what, command in rows]


def done(first: str, rest: str = "") -> str:
    """The run's last word: <first> (`bosun is set up.`) in bold green, then <rest>."""
    return paint(GOOD_BOLD, first) + (f" {rest}" if rest else "")
