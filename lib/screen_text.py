"""What reading an agent's screen takes, whichever agent (pure, a leaf module): shared by the readers in
lib/claude_state.py and lib/codex_state.py, which say where each agent's input box is.

A screen is a tmux pane capture. Text an agent draws faint (a placeholder suggestion) is not typed text,
so the capture must keep its escape sequences (`capture-pane -e`): dim or grey runs are dropped.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator


RULE_CHAR = "─"
MIN_RULE_LENGTH = 10
SGR = re.compile(r"\x1b\[([0-9;]*)m")
OTHER_ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-ln-z]|\x1b\][^\x07]*\x07")
NBSP = "\u00a0"

# SGR parameters (ECMA-48). A placeholder is drawn dim, or in a grey foreground: bright black, the
# 256-colour greys (and 8), or a true colour with red = green = blue.
RESET, DIM_ON, DIM_OFF, FG_DEFAULT, FG_BRIGHT_BLACK = 0, 2, 22, 39, 90
FG_EXTENDED, EXTENDED_256, EXTENDED_RGB = 38, 5, 2
GREY_256 = {8, *range(232, 256)}
FG_COLOURS = {*range(30, 38), *range(91, 98)}
SET_FAINT = {DIM_ON: True, FG_BRIGHT_BLACK: True, RESET: False, DIM_OFF: False, FG_DEFAULT: False}
RGB_PARTS = 3


def extended_faint(args: list[int]) -> tuple[bool | None, int]:
    """After 38: whether the colour is grey (None if unreadable), and how many parameters it used."""
    mode = args[0] if args else None
    if mode == EXTENDED_256:
        return (args[1] in GREY_256 if len(args) > 1 else None), 2
    if mode == EXTENDED_RGB:
        rgb = args[1 : 1 + RGB_PARTS]
        return (len(set(rgb)) == 1 if len(rgb) == RGB_PARTS else None), 1 + RGB_PARTS
    return None, 0


def faint_after(params: list[int], faint: bool) -> bool:
    """Whether text is faint after an SGR sequence with <params>."""
    i = 0
    while i < len(params):
        code = params[i]
        if code == FG_EXTENDED:
            grey, used = extended_faint(params[i + 1 :])
            faint = faint if grey is None else grey
            i += used
        elif code in SET_FAINT:
            faint = SET_FAINT[code]
        elif code in FG_COLOURS:
            faint = False
        i += 1
    return faint


def visible(line: str) -> str:
    """<line> without escape sequences and without the runs drawn faint."""
    line = OTHER_ESCAPES.sub("", line)
    kept, faint, pos = [], False, 0
    for match in SGR.finditer(line):
        if not faint:
            kept.append(line[pos : match.start()])
        params = [int(p) for p in match.group(1).split(";") if p] or [RESET]
        faint = faint_after(params, faint)
        pos = match.end()
    if not faint:
        kept.append(line[pos:])
    return "".join(kept)


def foreground_after(params: list[int], colour: tuple[int, ...]) -> tuple[int, ...]:
    """The foreground after an SGR sequence with <params>: its colour's parameters (38;5;n, 38;2;r;g;b or
    one code), () for the terminal's default."""
    i = 0
    while i < len(params):
        code = params[i]
        if code == FG_EXTENDED:
            _, used = extended_faint(params[i + 1 :])
            colour = tuple(params[i : i + 1 + used]) if used else colour
            i += used
        elif code in (RESET, FG_DEFAULT):
            colour = ()
        elif code in FG_COLOURS or code == FG_BRIGHT_BLACK:
            colour = (code,)
        i += 1
    return colour


def foreground_runs(line: str) -> list[tuple[tuple[int, ...], str]]:
    """The text of <line> in runs, each with the foreground it is drawn in (foreground_after's), escape
    sequences taken off; runs of spaces only left out."""
    line = OTHER_ESCAPES.sub("", line)
    runs: list[tuple[tuple[int, ...], str]] = []
    colour: tuple[int, ...] = ()
    pos = 0
    for match in [*SGR.finditer(line), None]:
        text = line[pos : match.start() if match else len(line)]
        if text.strip():
            runs.append((colour, text))
        if match:
            colour = foreground_after([int(p) for p in match.group(1).split(";") if p] or [RESET], colour)
            pos = match.end()
    return runs


def is_rule(line: str) -> bool:
    text = SGR.sub("", line).strip()
    return text.startswith(RULE_CHAR * MIN_RULE_LENGTH)


def box_lines(lines: list[str], mark: str) -> list[str] | None:
    """A box drawn under a horizontal rule: its lines, from the one starting with <mark> down to the next
    rule; None if there is none."""
    for start in range(len(lines) - 1, 0, -1):
        if SGR.sub("", lines[start]).lstrip().startswith(mark) and is_rule(lines[start - 1]):
            end = next((i for i in range(start + 1, len(lines)) if is_rule(lines[i])), len(lines))
            return lines[start:end]
    return None


# ---- panes side by side --------------------------------------------------------------------------------
# An agent can split its screen into panes side by side, with a vertical line between them on every row of
# the screen: Codex 0.179 draws its sidebar (a file it shows, its tabs) to the right of the conversation, and
# its Command Center to the left, each behind a `│` drawn dim on every row (paint_divider, in Codex's
# tui/src/app/side_pane.rs). Read whole, a row is the conversation's text and then the sidebar's: the input
# line, whose placeholder is dim, read as the sidebar's text. A column is a divider when it holds DIVIDER on
# nearly every row.
DIVIDER = "\u2502"
DIVIDER_SHARE = 0.9  # of the screen's rows (a table's column in the conversation reaches only a few)
MIN_DIVIDER_ROWS = 3
TOKENS = re.compile(f"{SGR.pattern}|{OTHER_ESCAPES.pattern}|.", re.DOTALL)


def tokens(line: str) -> list[str]:
    """<line> as its escape sequences and its characters, in order."""
    return [match.group(0) for match in TOKENS.finditer(line)]


def width(char: str) -> int:
    """How many columns a terminal gives <char>: 0 for a combining mark, 2 for a wide one."""
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def cells(line: str) -> dict[int, str]:
    """Each character of <line>, escape sequences taken out, by the column it starts at."""
    found, column = {}, 0
    for token in tokens(line):
        if token.startswith("\x1b") and len(token) > 1:
            continue
        found[column] = token
        column += width(token)
    return found


def divider_columns(lines: list[str]) -> list[int]:
    """The columns that hold DIVIDER on nearly every row of <lines> (a screen) down to its last row with
    anything on it, and on that row, left to right; none for a screen of one pane. A table in the
    conversation can be tall, but the box and the status lines are drawn below it."""
    rows = drawn([cells(line) for line in lines])
    last = rows[-1] if rows else {}
    needed = max(MIN_DIVIDER_ROWS, math.ceil(DIVIDER_SHARE * len(rows)))
    counts = Counter(column for row in rows for column, char in row.items() if char == DIVIDER and column > 0)
    return sorted(column for column, n in counts.items() if n >= needed and last.get(column) == DIVIDER)


def drawn(rows: list[dict[int, str]]) -> list[dict[int, str]]:
    """<rows> (cells by column) down to the last with anything on it."""
    end = next((i for i in range(len(rows), 0, -1) if "".join(rows[i - 1].values()).strip()), 0)
    return rows[:end]


def placed(line: str) -> Iterator[tuple[str, int | None]]:
    """Each token of <line> with the column it is drawn at; None for an escape sequence, which takes none."""
    column = 0
    for token in tokens(line):
        if token.startswith("\x1b") and len(token) > 1:
            yield token, None
        else:
            yield token, column
            column += width(token)


def split_row(line: str, columns: list[int]) -> list[str]:
    """<line> cut at <columns> into one piece per pane, without the dividers and the one column of padding
    after each; every piece starts with the colours set before it, so that what is drawn faint stays faint."""
    pieces: list[str] = []
    current: list[str] = []
    colours: list[str] = []
    padding_at = -1
    for token, at in placed(line):
        if at is None:
            current.append(token)
            colours += [token] if SGR.fullmatch(token) else []
            continue
        if len(pieces) < len(columns) and at >= columns[len(pieces)]:
            pieces.append("".join(current))
            current = list(colours)
        if token == DIVIDER and at in columns:
            padding_at = at + 1
        elif not (at == padding_at and token.isspace()):
            current.append(token)
    pieces.append("".join(current))
    return pieces + [""] * (len(columns) + 1 - len(pieces))


def panes(lines: list[str]) -> list[list[str]]:
    """The panes of a screen, left to right, each as its own lines; the screen itself when it has one."""
    columns = divider_columns(lines)
    if not columns:
        return [lines]
    rows = [split_row(line, columns) for line in lines]
    return [[row[index] for row in rows] for index in range(len(columns) + 1)]
