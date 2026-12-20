"""Codex 0.179's panes side by side, and which of them has the keys (docs/design/harnesses.md, "What Codex
0.179 showed: a sidebar beside the conversation").

Codex draws its sidebar (a file, a side chat, its chooser) and its Command Center beside the conversation,
behind a dim divider (screen_text.panes splits a screen there). The focus shows only at a pane's foot: a
sidebar without the keys says how to give it them ("⌃x s focus sidebar"), one with them names its own ("esc
close · c copy path"). While a panel of Codex's own takes the keys from the sidebar (a live 0.179's
default-mode question panel), the sidebar shows no hints at all: its file stays, its last rows go blank (its
dialog and Plan mode's panel hide the sidebar whole). So a pane has the keys when every other pane says at
its foot that it does not, or, beside such a panel, shows no hints there; nothing else counts: what the
Command Center and a side chat say at their foot is not known, so beside them no pane has the keys, but for
that blank foot.

Pure; the agent modules that read a Codex window's screen (lib/codex_state.py for send's paste,
lib/codex_asks.py for the phone's answers) use it, and it imports neither.
"""

from __future__ import annotations

from collections.abc import Callable

from screen_text import panes, visible


SIDEBAR_UNFOCUSED = "focus sidebar"
HINT_ROWS = 2  # a sidebar's hints at its foot: one or two rows


def foot(pane: list[str]) -> str:
    """The last two lines with anything on them in <pane>, as shown."""
    shown = [text for line in pane if (text := visible(line).strip())]
    return "\n".join(shown[-2:])


def hints_gone(pane: list[str]) -> bool:
    """Whether <pane>'s last HINT_ROWS rows (down to the screen's last drawn row: drawn_rows) show nothing."""
    return not any(visible(line).strip() for line in pane[-HINT_ROWS:])


def without_keys(pane: list[str], modal: bool) -> bool:
    """Whether <pane> says at its foot that it lacks the keys, or, while a panel of Codex's that takes the
    keys is up beside it (<modal>), shows no hints there."""
    return SIDEBAR_UNFOCUSED in foot(pane) or (modal and hints_gone(pane))


def others_without_keys(split: list[list[str]], index: int, modal: bool = False) -> bool:
    """Whether every pane of <split> but the one at <index> lacks the keys (without_keys)."""
    return all(without_keys(pane, modal) for n, pane in enumerate(split) if n != index)


def drawn_rows(lines: list[str]) -> list[str]:
    """<lines> (a screen) down to its last row with anything drawn on it, so that a pane's last rows are the
    screen's and never the empty rows under it."""
    end = next((n for n in range(len(lines), 0, -1) if visible(lines[n - 1]).strip()), 0)
    return lines[:end]


def pane_screens(screen: str) -> list[str]:
    """Each pane of <screen> (a capture, its escape sequences kept) as a screen of its own, left to right;
    the screen whole when nothing divides it."""
    return ["\n".join(pane) for pane in panes(screen.splitlines())]


def shown_with_keys(screen: str, shows: Callable[[str], bool], modal: Callable[[str], bool]) -> bool:
    """Whether a pane of <screen> <shows> what is looked for and has the keys (others_without_keys), so that
    a key pressed now reaches it: the first pane that shows it decides, and whether it shows a panel of
    Codex's that takes the keys (<modal>) says whether the other panes' blank feet count."""
    split = panes(drawn_rows(screen.splitlines()))
    index = next((n for n, pane in enumerate(split) if shows("\n".join(pane))), None)
    return index is not None and others_without_keys(split, index, modal("\n".join(split[index])))
