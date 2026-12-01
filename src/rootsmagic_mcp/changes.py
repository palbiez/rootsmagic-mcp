from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from pathlib import Path
import shutil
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


class WriteAuthorizationError(PermissionError):
    """Raised when a write is attempted without an explicit independent approval."""


class WriteExecutor:
    """Apply narrowly scoped changes only after an explicit, external approval.

    This class is intentionally not exposed as an MCP tool yet. It is the guarded
    foundation for future operations on a verified working copy.
    """

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path).expanduser().resolve()

    def _authorize(self, approval: str, backup_path: Path) -> None:
        if approval != "APPLY_WRITES_TO_WORKING_COPY":
            raise WriteAuthorizationError("Explicit independent write approval is required")
        if backup_path.resolve() == self.database_path:
            raise WriteAuthorizationError("Backup must be different from the database")

    def normalize_places(
        self,
        updates: list[dict[str, Any]],
        *,
        backup_path: str | Path,
        approval: str,
    ) -> int:
        """Update only verified PlaceTable names and preserve old values in the audit.

        Each update must contain ``place_id``, ``old_name`` and ``new_name``. The
        caller must create and review a proposal before passing the approval token.
        """
        backup = Path(backup_path).expanduser().resolve()
        self._authorize(approval, backup)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.database_path, backup)
        connection = sqlite3.connect(self.database_path)
        connection.create_collation("RMNOCASE", lambda a, b: (a.casefold() > b.casefold()) - (a.casefold() < b.casefold()))
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
            changed = 0
            for update in updates:
                row = connection.execute(
                    "SELECT Name FROM PlaceTable WHERE PlaceID = ?", (update["place_id"],)
                ).fetchone()
                if not row or row[0] != update["old_name"]:
                    raise ValueError(f"Stale place proposal: {update['place_id']}")
                connection.execute(
                    "UPDATE PlaceTable SET Name = ?, Normalized = ? WHERE PlaceID = ?",
                    (update["new_name"], update["new_name"], update["place_id"]),
                )
                changed += 1
            check = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"Integrity check failed after write: {check}")
            connection.commit()
            return changed
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
