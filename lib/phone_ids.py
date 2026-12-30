"""The ids the phone relay shares with the phone app: the Mac's deployment id, iCloud record names
and ask ids. Pure. The rules are the phone's (phone/Shared/Codec: `Deployment.clean`, `RecordName`),
held to its test vectors by tests/unit/test_phone_ids.py.

The phone counts graphemes where Python counts code points; the two agree on every vector, and
`valid_deployment` refuses an id where they could differ (anything not ASCII)."""

from __future__ import annotations

import hashlib
import re


DEPLOYMENT_FALLBACK = "default"
DEPLOYMENT_MAX = 40
RECORD_NAME_MAX_BYTES = 255
_PART = re.compile(r"[A-Za-z0-9_-]+")
_HASH_LENGTH = 32
_FIRST_PRINTABLE = 0x21
_LAST_PRINTABLE = 0x7E
_PART_MAX_BYTES = 100


def clean_deployment(text: str) -> str:
    """The phone's `Deployment.clean`: `|` becomes `/`, trimmed, at most 40 characters, `default` if empty."""
    # str.strip() also trims U+001C-U+001F, which Swift's .whitespacesAndNewlines does not;
    # valid_deployment refuses control characters anyway.
    cleaned = text.replace("|", "/").strip()
    return cleaned[:DEPLOYMENT_MAX] if cleaned else DEPLOYMENT_FALLBACK


def valid_record_name(name: str) -> bool:
    """The phone's `RecordName.valid`: printable ASCII, no spaces, 1-255 bytes, not starting with `_`."""
    if not name or len(name.encode()) > RECORD_NAME_MAX_BYTES or name.startswith("_"):
        return False
    return all(_FIRST_PRINTABLE <= ord(c) <= _LAST_PRINTABLE for c in name)


def valid_deployment(id: str) -> bool:  # noqa: A002 - the brief's name for the argument
    """A usable Mac id: a record name, `mac-<id>` too, unchanged by `clean_deployment`, ASCII only."""
    return (
        id.isascii()
        and valid_record_name(id)
        # Redundant after the 40-character cut (it cannot fail), but the spec names it.
        and valid_record_name(f"mac-{id}")
        and clean_deployment(id) == id
    )


def _hashed(part: str) -> str:
    return hashlib.sha256(part.encode()).hexdigest()[:_HASH_LENGTH]


def _safe(part: str, *, limit: int) -> str:
    odd = not _PART.fullmatch(part) or part.startswith("_") or len(part.encode()) > limit
    return _hashed(part) if odd else part


WHOLE_SUFFIX = "-whole"


def ask_id(key: str, pid: int, session: str, *, whole: bool = False) -> str:
    """`<key>:<pid>:<session>`, each part made safe for a record name; always passes `valid_record_name`. With
    <whole> (a long command the phone shows whole) the key is `<key>-whole`: another record than the same
    prompt at the Mac, since the relay saves an ask once by its id, so a prompt that moves between the two
    (its transcript landing late, its hook gone) closes one record and opens the other."""
    key = f"{key}{WHOLE_SUFFIX}" if whole else key
    return f"{_safe(key, limit=_PART_MAX_BYTES)}:{pid}:{_safe(session, limit=_PART_MAX_BYTES)}"


PROPOSAL_PREFIX = "proposal"
_VERSION_LENGTH = 16


def proposal_id(item_id: str, version: tuple[str, ...]) -> str:
    """`proposal:<item>:<version>`: the ledger id made safe (its `:` and `/` always hash it), and 16 hex
    characters over the item id and <version> (what makes the proposal another ask: when it was proposed, its
    spec's hash, a failed call's time). Never `<key>:<pid>:<session>`'s shape, whose middle part is a number,
    and always passes `valid_record_name`."""
    digest = hashlib.sha256("\x00".join((item_id, *version)).encode()).hexdigest()[:_VERSION_LENGTH]
    return f"{PROPOSAL_PREFIX}:{_safe(item_id, limit=_PART_MAX_BYTES)}:{digest}"


def is_proposal_id(text: str) -> bool:
    return text.startswith(f"{PROPOSAL_PREFIX}:")


DECISION_PREFIX = "decision"


def decision_id(item_id: str, version: tuple[str, ...]) -> str:
    """`decision:<item>:<version>`, as proposal_id makes a proposal's: a decision put to me again (its subject
    or options changed, reopened after an answer) is another ask, since the phone keeps a closed id closed."""
    digest = hashlib.sha256("\x00".join((item_id, *version)).encode()).hexdigest()[:_VERSION_LENGTH]
    return f"{DECISION_PREFIX}:{_safe(item_id, limit=_PART_MAX_BYTES)}:{digest}"


UNLOCK_PREFIX = "unlock"


def unlock_id(item_id: str, approved: str) -> str:
    """`unlock:<item>:<version>`, as proposal_id makes a proposal's: one per approval of a step that needs the
    Mac unlocked. Only the Mac answers it, so nothing here reads one back."""
    digest = hashlib.sha256(f"{item_id}\x00{approved}".encode()).hexdigest()[:_VERSION_LENGTH]
    return f"{UNLOCK_PREFIX}:{_safe(item_id, limit=_PART_MAX_BYTES)}:{digest}"


NOTICE_PREFIX = "notice"


def notice_id(window: str, key: str) -> str:
    """`notice:<window>:<version>`: one per prompt I typed (<key>), so that it notifies once. Nothing answers
    it, so nothing here reads one back."""
    digest = hashlib.sha256(key.encode()).hexdigest()[:_VERSION_LENGTH]
    return f"{NOTICE_PREFIX}:{_safe(window, limit=_PART_MAX_BYTES)}:{digest}"


def is_decision_id(text: str) -> bool:
    return text.startswith(f"{DECISION_PREFIX}:")
