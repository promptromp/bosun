"""A fictional agy index (<cli>/conversation_summaries.db) for the tests, made from the schema agy 1.5.30
wrote on a Mac (tests/fixtures/agy/conversation-summaries-1.5.30.sql), with rows the tests choose."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path


SCHEMA = Path(__file__).resolve().parents[1] / "fixtures" / "agy" / "conversation-summaries-1.5.30.sql"
WHEN = "2026-11-02 09:00:00+00:00"


def add_row(cli_home: Path, conversation_id: str, folders: tuple[str, ...] = (), **fields: str | int) -> None:
    """A row for <conversation_id> in the index under <cli_home>, made first if it is not there: in <folders>,
    with <fields> (parent, depth, agent, title) as the row's columns, empty or 0 when not given."""
    parent, depth = str(fields.get("parent", "")), int(fields.get("depth", 0))
    agent, title = str(fields.get("agent", "")), str(fields.get("title", ""))
    path = cli_home / "conversation_summaries.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    made = path.exists()
    with contextlib.closing(sqlite3.connect(path)) as db:
        if not made:
            db.executescript(SCHEMA.read_text())
        uris = json.dumps([Path(folder).as_uri() for folder in folders])
        db.execute(
            "insert into conversation_summaries (conversation_id, title, last_modified_time, workspace_uris,"
            " agent_name, parent_conversation_id, nesting_depth, last_user_input_time)"
            " values (?, ?, ?, ?, ?, ?, ?, ?)",
            (conversation_id, title, WHEN, uris, agent, parent, depth, WHEN),
        )
        db.commit()
