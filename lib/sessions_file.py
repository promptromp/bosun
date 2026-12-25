"""Adding one window's entry to sessions.yml, taking one out, or changing keys of one, as text: every other
line of the file, its comments included, stays as it was, and the result is proved by reading the file again
with the reader bosun reads it with (Ruby's YAML.safe_load, as window_specs in lib/common.sh): the same
document, with exactly that entry added, gone or changed. Anything it cannot prove is refused (Doubt), never
written. `bosun adopt --add` and `bosun adopt --forget` write through it (lib/adopt.py), and `bosun window
set` (lib/window_set.py). Pure but for the Ruby it runs to read YAML.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import init_plan


# Reads YAML on stdin as the list [document], so that an empty file (null) reads too. What is wrong in the
# YAML ends it with REFUSED and one line; any other failure is Ruby's own, before it read.
REFUSED = 3
READ_YAML = f"""
require 'yaml'
require 'json'
begin
  print JSON.generate([YAML.safe_load(STDIN.read)])
rescue StandardError => e
  STDERR.puts e.message.lines.first
  exit {REFUSED}
end
"""
SYSTEM_RUBY = "/usr/bin/ruby"  # as SYSTEM_RUBY in lib/common.sh
OTHER_RUBYS = ("RUBYOPT", "RUBYLIB", "GEM_HOME", "GEM_PATH")  # what is set for the first ruby on the PATH
READ_TIMEOUT_SECONDS = 30
KEY = "sessions"
BLOCK = re.compile(r"^sessions:[ \t]*(#.*)?\n?$")  # `sessions:`, its list in the lines below
EMPTY = re.compile(r"^sessions:[ \t]*\[\][ \t]*(#.*)?\n?$")  # `sessions: []`, init's for no repos
DEFAULT_INDENT = 2  # an item's `- ` under `sessions:`, as bosun init writes it
NOTE = re.compile(r"[ \t]+#.*$")  # a comment after a value, with the space before it
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]*")  # a window's `model`: an alias or a full name

Document = dict[str, Any]
Reader = Callable[[str], Any]
Value = str | bool | None  # a key's value in an entry; None takes the key out


class Doubt(Exception):
    """sessions.yml could not be changed with certainty; the text says why, in one line."""


class NotRead(Doubt):
    """Ruby itself did not run, or failed before it read the file: nothing is known of what the file holds."""


def read_yaml(text: str) -> Any:
    """<text> read as bosun reads sessions.yml (Ruby's YAML.safe_load: no aliases, no tags), as JSON's types;
    Doubt when Ruby cannot read it. As in the shell (read_sessions in lib/common.sh), SYSTEM_RUBY reads it
    once when the first ruby on the PATH is missing or does not get to it."""
    try:
        return _read_with("ruby", text, os.environ)
    except NotRead as exc:
        first = os.path.realpath(shutil.which("ruby") or "")
        if not os.access(SYSTEM_RUBY, os.X_OK) or first == os.path.realpath(SYSTEM_RUBY):
            raise
        unread = exc
    try:
        return _read_with(SYSTEM_RUBY, text, {k: v for k, v in os.environ.items() if k not in OTHER_RUBYS})
    except NotRead as exc:
        raise NotRead(f"{unread}; nor did the next one: {exc}") from exc


def _read_with(ruby: str, text: str, env: Mapping[str, str]) -> Any:
    """<text> read by <ruby>; NotRead when that Ruby did not get to it, Doubt when the YAML is at fault."""
    try:
        result = subprocess.run(
            [ruby, "-e", READ_YAML],
            input=text,
            capture_output=True,
            text=True,
            timeout=READ_TIMEOUT_SECONDS,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotRead(f"could not run {ruby} to read it: {exc}") from exc
    said = (result.stderr.strip().splitlines() or ["it said nothing"])[-1]
    if result.returncode == REFUSED:
        raise Doubt(f"it does not read as YAML bosun takes: {said}")
    if result.returncode != 0:
        raise NotRead(f"{ruby}, which reads it, failed (exit {result.returncode}): {said}")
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


def entry_lines(entry: Mapping[str, str | bool], indent: int) -> list[str]:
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


def _inserted(text: str, doc: Document, entry: Mapping[str, str | bool]) -> str:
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


def add(text: str, entry: Mapping[str, str | bool], read: Reader = read_yaml) -> str:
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


def _key_column(first: str, indent: int) -> int:
    """The column of an item's keys, from its first line (`- name: ...` at <indent>); Doubt for an item
    written in one line (`- {name: ...}`)."""
    after = first[indent + 1 :]
    column = indent + 1 + len(after) - len(after.lstrip(" "))
    if first[column:].startswith(("{", "[", "'", '"')) or ":" not in first[column:]:
        raise Doubt("its entry is not written as keys on lines of their own")
    return column


def _key_line(lines: Sequence[str], start: int, end: int, key: str, column: int) -> int | None:
    """The line of the item [<start>, <end>) that holds <key> (at <column>, or after the first line's `- `);
    Doubt for a value that goes on over more lines."""
    for i in range(start, end):
        if lines[i][column:].startswith(f"{key}:") and (i == start or not lines[i][:column].strip()):
            follows = lines[i + 1 : end]
            if follows and follows[0].strip() and len(follows[0]) - len(follows[0].lstrip(" ")) > column:
                raise Doubt(f"its {key} goes on over more than one line")
            return i
    return None


def _changed_line(line: str, column: int, key: str, value: str | bool) -> str:
    """<line> (`key: old # note`) with <value> in place of the old value; its comment kept."""
    rest = line[column + len(key) + 1 :].rstrip("\n")
    note = NOTE.search(rest)
    return f"{line[:column]}{key}: {init_plan.yaml_scalar(value)}{note.group(0) if note else ''}\n"


def _set_key(lines: list[str], bounds: tuple[int, int], column: int, key: str, value: Value) -> None:
    """<lines> with <key> of the item at <bounds> set to <value> (None: taken out), in place."""
    start, end = bounds
    at = _key_line(lines, start, end, key, column)
    if at is None and value is not None:
        lines.insert(
            _content_end(lines, start, end), f"{' ' * column}{key}: {init_plan.yaml_scalar(value)}\n"
        )
    elif at is not None and value is None:
        if at == start:
            raise Doubt(f"its entry starts with {key}; take it out yourself")
        del lines[at]
    elif at is not None and value is not None:
        lines[at] = _changed_line(lines[at], column, key, value)


def _only_keys_changed(before: Sequence[str], after: Sequence[str], keys: Sequence[str]) -> bool:
    """Whether every line that differs between <before> and <after> is a line of one of <keys>."""
    pattern = re.compile(rf"^\s*(- )?({'|'.join(map(re.escape, keys))}):")
    matcher = difflib.SequenceMatcher(a=list(before), b=list(after), autojunk=False)
    for tag, a1, a2, b1, b2 in matcher.get_opcodes():
        if tag != "equal" and not all(pattern.match(line) for line in [*before[a1:a2], *after[b1:b2]]):
            return False
    return True


def _changed_lines(lines: list[str], count: int, index: int, values: Mapping[str, Value]) -> list[str]:
    """<lines> with each key of <values> set or taken out in the <index>th of the list's <count> entries."""
    keys = _key_lines(lines)
    if len(keys) != 1 or not BLOCK.match(lines[keys[0]]):
        raise Doubt("its sessions are not written as a list under `sessions:`")
    items = _items(lines, keys[0])
    if len(items) != count:
        raise Doubt("its list could not be told apart into its entries")
    start, end = items[index]
    column = _key_column(lines[start], _item_indent(lines, keys[0], _block_end(lines, keys[0])))
    new = list(lines)
    for key, value in values.items():
        _set_key(new, (start, end + len(new) - len(lines)), column, key, value)
    return new


def changed_entry(entry: Mapping[str, Any], values: Mapping[str, Value]) -> dict[str, Any]:
    """<entry> with each key of <values> set to its value, or taken out where it is None."""
    kept = {key: value for key, value in entry.items() if key not in values}
    return kept | {key: value for key, value in values.items() if value is not None}


def change(text: str, name: str, values: Mapping[str, Value], read: Reader = read_yaml) -> str:
    """sessions.yml's <text> with window <name>'s entry changed: each key of <values> set to its value, or
    taken out where it is None; every other line as it was, a comment after a changed value kept. The same
    <text> when the entry says that already. Doubt, with nothing to write, for a window it does not list, an
    entry of another shape (one line, a value over more lines), or a result that does not read back as the
    same document with exactly that change."""
    doc, listed = document(text, read)
    names = [item["name"] for item in listed]
    if name not in names:
        raise Doubt(f"it lists no window {name}")
    found = listed[names.index(name)]
    wanted = changed_entry(found, values)
    if wanted == found:
        return text
    lines = _with_newline(text.splitlines(keepends=True))
    new = _changed_lines(lines, len(listed), names.index(name), values)
    expected = {**doc, KEY: [*listed[: names.index(name)], wanted, *listed[names.index(name) + 1 :]]}
    if not _only_keys_changed(lines, new, list(values)) or read("".join(new)) != expected:
        raise Doubt(f"bosun could not change the entry of {name} without changing what else the file says")
    return "".join(new)
