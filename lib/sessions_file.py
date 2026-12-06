"""Adding one window's entry to sessions.yml, or taking one out, as text: every other line of the file, its
comments included, stays as it was, and the result is proved by reading the file again with the reader bosun
reads it with (Ruby's YAML.safe_load, as window_specs in lib/common.sh): the same document, with exactly that
entry added or gone. Anything it cannot prove is refused (Doubt), never written. `bosun adopt --add` and
`bosun adopt --forget` write through it (lib/adopt.py). Pure but for the Ruby it runs to read YAML.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import init_plan


# Reads YAML on stdin as the list [document], so that an empty file (null) reads too.
READ_YAML = "require 'yaml'; require 'json'; print JSON.generate([YAML.safe_load(STDIN.read)])"
READ_TIMEOUT_SECONDS = 30
KEY = "sessions"
BLOCK = re.compile(r"^sessions:[ \t]*(#.*)?\n?$")  # `sessions:`, its list in the lines below
EMPTY = re.compile(r"^sessions:[ \t]*\[\][ \t]*(#.*)?\n?$")  # `sessions: []`, init's for no repos
DEFAULT_INDENT = 2  # an item's `- ` under `sessions:`, as bosun init writes it

Document = dict[str, Any]
Reader = Callable[[str], Any]


class Doubt(Exception):
    """sessions.yml could not be changed with certainty; the text says why, in one line."""


def read_yaml(text: str) -> Any:
    """<text> read as bosun reads sessions.yml (Ruby's YAML.safe_load: no aliases, no tags), as JSON's types;
    Doubt when Ruby cannot read it."""
    try:
        result = subprocess.run(
            ["ruby", "-e", READ_YAML],
            input=text,
            capture_output=True,
            text=True,
            timeout=READ_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise Doubt(f"could not run ruby to read it: {exc}") from exc
    if result.returncode != 0:
        said = (result.stderr.strip().splitlines() or ["it exited " + str(result.returncode)])[-1]
        raise Doubt(f"it does not read as YAML bosun takes: {said}")
    return json.loads(result.stdout)[0]


def document(text: str, read: Reader = read_yaml) -> tuple[Document, list[dict[str, Any]]]:
    """The file's document and its list of windows, each an entry with a name; Doubt for a file whose shape is
    not the one bosun reads (a mapping, its `sessions` a list of such entries, no name twice)."""
    doc = read(text) if text.strip() else None
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise Doubt("it is not a mapping of keys, as bosun reads it")
    return doc, _windows(doc.get(KEY))


def _windows(listed: object) -> list[dict[str, Any]]:
    """The document's list of windows; Doubt unless each is an entry with a name, no name twice."""
    if listed is None:
        return []
    if not isinstance(listed, list) or not all(
        isinstance(entry, dict) and isinstance(entry.get("name"), str) for entry in listed
    ):
        raise Doubt("its sessions are not a list of entries, each with a name")
    names = [entry["name"] for entry in listed]
    if len(set(names)) != len(names):
        raise Doubt("it lists a window twice")
    return listed


def entry_lines(entry: Mapping[str, str], indent: int) -> list[str]:
    """<entry> as lines of the list: `- name: ...` at <indent>, its other keys under it."""
    pad = " " * indent
    first, *rest = entry.items()
    lines = [f"{pad}- {first[0]}: {init_plan.yaml_scalar(first[1])}\n"]
    return lines + [f"{pad}  {key}: {init_plan.yaml_scalar(value)}\n" for key, value in rest]


def _key_lines(lines: Sequence[str]) -> list[int]:
    """The lines that start the top-level key `sessions`."""
    return [i for i, line in enumerate(lines) if line.startswith(f"{KEY}:")]


def _block_end(lines: Sequence[str], start: int) -> int:
    """The index after the list under `sessions:` at <start>: its lines are indented, items at the left
    margin (`- `), blank, or comments; it ends at the next line of another top-level key."""
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line.strip() and not line[0].isspace() and not line.startswith(("#", "-")):
            break
        end += 1
    return end


def _content_end(lines: Sequence[str], start: int, end: int) -> int:
    """The index after the last line between <start> and <end> that holds more than a comment."""
    last = start
    for i in range(start + 1, end):
        if lines[i].strip() and not lines[i].lstrip().startswith("#"):
            last = i
    return last + 1


def _item_indent(lines: Sequence[str], start: int, end: int) -> int:
    """How far the list's items are indented (`- ` at that column); DEFAULT_INDENT for an empty list. Doubt
    for indentation with a tab."""
    for line in lines[start + 1 : end]:
        if line[: len(line) - len(line.lstrip())].count("\t"):
            raise Doubt("its list is indented with tabs")
    for line in lines[start + 1 : end]:
        stripped = line.lstrip(" ")
        if stripped.startswith("- ") or stripped.rstrip("\n") == "-":
            return len(line) - len(stripped)
    return DEFAULT_INDENT


def _with_newline(lines: list[str]) -> list[str]:
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return lines


def _inserted(text: str, doc: Document, entry: Mapping[str, str]) -> str:
    """<text> with <entry>'s lines put at the end of its list (or a list made for it), as text."""
    lines = _with_newline(text.splitlines(keepends=True))
    keys = _key_lines(lines)
    if len(keys) > 1:
        raise Doubt("it has more than one line that starts `sessions:`")
    if not keys:
        if KEY in doc:
            raise Doubt("its `sessions` key is not written as `sessions:` at the start of a line")
        return "".join([*lines, f"{KEY}:\n", *entry_lines(entry, DEFAULT_INDENT)])
    at = keys[0]
    if EMPTY.match(lines[at]):
        return "".join([*lines[:at], f"{KEY}:\n", *entry_lines(entry, DEFAULT_INDENT), *lines[at + 1 :]])
    if not BLOCK.match(lines[at]):
        raise Doubt("its sessions are not written as a list under `sessions:` (one bosun can add to)")
    end = _block_end(lines, at)
    put = _content_end(lines, at, end)
    new = entry_lines(entry, _item_indent(lines, at, end))
    return "".join([*lines[:put], *new, *lines[put:]])


def add(text: str, entry: Mapping[str, str], read: Reader = read_yaml) -> str:
    """sessions.yml's <text> with <entry> (its `name` first) added at the end of its list, every other line as
    it was. Doubt, with nothing to write, for a file of another shape, a window it lists already, or a result
    that does not read back as the same document with exactly that entry added."""
    doc, listed = document(text, read)
    if any(item["name"] == entry["name"] for item in listed):
        raise Doubt(f"it lists a window {entry['name']} already")
    new_text = _inserted(text, doc, entry)
    expected = {**doc, KEY: [*listed, dict(entry)]}
    if read(new_text) != expected:
        raise Doubt("bosun could not add the entry without changing what else the file says")
    return new_text


def _items(lines: Sequence[str], at: int) -> list[tuple[int, int]]:
    """Each item of the list under `sessions:` at <at>, as (first line, the index after its last line)."""
    end = _block_end(lines, at)
    indent = _item_indent(lines, at, end)
    starts = [
        i
        for i in range(at + 1, end)
        if lines[i].startswith(" " * indent + "-") and not lines[i][indent + 1 :].startswith("-")
    ]
    bounds = [*starts, end]
    return [(start, _content_end(lines, start, bounds[n + 1])) for n, start in enumerate(starts)]


def _without(text: str, expected: Document, read: Reader) -> str | None:
    """<text> with the one item of its list taken out that leaves it reading as <expected>, if one does."""
    lines = _with_newline(text.splitlines(keepends=True))
    keys = _key_lines(lines)
    if len(keys) != 1 or not BLOCK.match(lines[keys[0]]):
        raise Doubt("its sessions are not written as a list under `sessions:`")
    at = keys[0]
    head = [*lines[:at], f"{KEY}: []\n"] if not expected[KEY] else lines[: at + 1]
    for start, end in _items(lines, at):
        candidate = "".join([*head, *lines[at + 1 : start], *lines[end:]])
        if read(candidate) == expected:
            return candidate
    return None


def remove(text: str, name: str, written: Mapping[str, str], read: Reader = read_yaml) -> str:
    """sessions.yml's <text> without window <name>'s entry, every other line as it was: only when the entry
    is still <written> (what bosun adopt added), never one changed since. Doubt otherwise, with nothing to
    write."""
    doc, listed = document(text, read)
    found = [item for item in listed if item["name"] == name]
    if not found:
        raise Doubt(f"it lists no window {name}")
    if found[0] != dict(written):
        raise Doubt(f"the entry of {name} was changed since bosun adopt added it")
    rest = [item for item in listed if item["name"] != name]
    found_text = _without(text, {**doc, KEY: rest}, read)
    if found_text is not None:
        return found_text
    raise Doubt(f"bosun could not take out the entry of {name} without changing what else the file says")
