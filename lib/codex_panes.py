"""Codex 0.179's panes side by side, and which of them has the keys (docs/design/harnesses.md, "What Codex
0.179 showed: a sidebar beside the conversation").

Codex draws its sidebar (a file, a side chat, its chooser) and its Command Center beside the conversation,
behind a dim divider (screen_text.panes splits a screen there). The focus shows only at a pane's foot: a
sidebar without the keys says how to give it them ("⌃x s focus sidebar"), one with them names its own ("esc
close · c copy path"). While the default mode's question panel is open, which takes the keys from the
sidebar, the sidebar drops its hint and its file takes that row (a live 0.179; Codex's dialog and Plan mode's
panel hide the sidebar whole). So a pane has the keys when every other pane says at its foot that it does
not, or, beside that panel, does not name keys of its own ("esc close"); nothing else counts: what the
Command Center and a side chat say at their foot is not known, so beside them no pane has the keys, but
beside that panel.

Pure; the agent modules that read a Codex window's screen (lib/codex_state.py for send's paste,
lib/codex_asks.py for the phone's answers) use it, and it imports neither.
"""

from __future__ import annotations

from collections.abc import Callable

from screen_text import panes, visible


SIDEBAR_UNFOCUSED = "focus sidebar"
SIDEBAR_FOCUSED = "esc close"  # the sidebar's own keys, at its foot while it has them


def foot(pane: list[str]) -> str:
    """The last two lines with anything on them in <pane>, as shown."""
    shown = [text for line in pane if (text := visible(line).strip())]
    return "\n".join(shown[-2:])


def without_keys(pane: list[str], modal: bool) -> bool:
    """Whether <pane> says at its foot that it lacks the keys, or, while a panel of Codex's that takes the
    keys is up beside it (<modal>), names no keys of its own there."""
    return SIDEBAR_UNFOCUSED in foot(pane) or (modal and SIDEBAR_FOCUSED not in foot(pane))


def others_without_keys(split: list[list[str]], index: int, modal: bool = False) -> bool:
    """Whether every pane of <split> but the one at <index> lacks the keys (without_keys)."""
    return all(without_keys(pane, modal) for n, pane in enumerate(split) if n != index)


def pane_screens(screen: str) -> list[str]:
    """Each pane of <screen> (a capture, its escape sequences kept) as a screen of its own, left to right;
    the screen whole when nothing divides it."""
    return ["\n".join(pane) for pane in panes(screen.splitlines())]


def shown_with_keys(screen: str, shows: Callable[[str], bool], modal: Callable[[str], bool]) -> bool:
    """Whether a pane of <screen> <shows> what is looked for and has the keys (others_without_keys), so that
    a key pressed now reaches it: the first pane that shows it decides, and whether it shows a panel of
    Codex's that takes the keys (<modal>) says whether the other panes need say they lack them."""
    split = panes(screen.splitlines())
    index = next((n for n, pane in enumerate(split) if shows("\n".join(pane))), None)
    return index is not None and others_without_keys(split, index, modal("\n".join(split[index])))
