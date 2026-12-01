from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from pathlib import Path
from typing import Any


class ProposalStore:
    """Separate proposal database; never writes to the RootsMagic database."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS proposals (
                proposal_id INTEGER PRIMARY KEY, entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL,
                reason TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)""")

    def create(self, entity_type: str, entity_id: str, before: dict[str, Any],
               after: dict[str, Any], reason: str) -> int:
        with sqlite3.connect(self.path) as connection:
            cursor = connection.execute(
                """INSERT INTO proposals(entity_type,entity_id,before_json,after_json,reason,status,created_at)
                   VALUES (?,?,?,?,?,'pending',?)""",
                (entity_type, entity_id, json.dumps(before), json.dumps(after), reason,
                 datetime.now(timezone.utc).isoformat()),
            )
            return int(cursor.lastrowid)

    def list_pending(self) -> list[dict[str, Any]]:
        with sqlite3.connect(self.path) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(
                "SELECT * FROM proposals WHERE status = 'pending' ORDER BY proposal_id"
            )]
