from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import sqlite3
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from typing import Any

from .database.connection import ReadOnlyDatabase, _rmnocase


def export_normalized_place_copy(
    database: ReadOnlyDatabase,
    destination: Path,
    target_place_id: int,
    target_name: str,
    approved_places: list[dict[str, Any]],
) -> int:
    """Create a new database with the approved display names and their sort labels."""
    destination = destination.expanduser().resolve()
    if destination.suffix.lower() != ".rmtree" or destination.exists():
        raise ValueError("Choose a new .rmtree destination")
    if not approved_places:
        raise ValueError("Approve at least one place first")
    with TemporaryDirectory(dir=destination.parent) as directory:
        snapshot = Path(directory) / "normalized.rmtree"
        with closing(sqlite3.connect(snapshot)) as output, database.connect() as source:
            output.create_collation("RMNOCASE", _rmnocase)
            source.backup(output)
            output.execute("PRAGMA journal_mode=DELETE")
            output.execute("BEGIN IMMEDIATE")
            target = output.execute("""
                SELECT Name, Normalized, Reverse FROM PlaceTable
                WHERE PlaceID = ? AND PlaceType = 0
            """, (target_place_id,)).fetchone()
            if target is None or target[0] != target_name:
                raise ValueError("Target place has changed since review")
            for place in approved_places:
                updated = output.execute("""
                    UPDATE PlaceTable SET Name = ?, Normalized = ?, Reverse = ?
                    WHERE PlaceID = ? AND PlaceType = 0
                      AND Name = ? COLLATE BINARY
                """, (*target, place["place_id"], place["old_name"]))
                if updated.rowcount != 1:
                    raise ValueError(f"Place has changed since review: {place['place_id']}")
            integrity = output.execute("PRAGMA integrity_check").fetchall()
            if integrity != [("ok",)]:
                raise RuntimeError("Integrity check failed on the normalized database")
            output.commit()
        # Publish only a complete copy, failing atomically if the destination now exists.
        os.link(snapshot, destination)
    return len(approved_places)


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
            connection.execute("""CREATE TABLE IF NOT EXISTS proposal_audit (
                audit_id INTEGER PRIMARY KEY, proposal_id INTEGER NOT NULL,
                action TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL,
                FOREIGN KEY(proposal_id) REFERENCES proposals(proposal_id))""")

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

    def list_pending(self, entity_type: str | None = None) -> list[dict[str, Any]]:
        with sqlite3.connect(self.path) as connection:
            connection.row_factory = sqlite3.Row
            query = "SELECT * FROM proposals WHERE status = 'pending'"
            params: tuple[str, ...] = ()
            if entity_type is not None:
                query += " AND entity_type = ?"
                params = (entity_type,)
            query += " ORDER BY proposal_id"
            return [dict(row) for row in connection.execute(query, params)]

    def get(self, proposal_id: int) -> dict[str, Any]:
        """Return one proposal with decoded before/after values."""
        with sqlite3.connect(self.path) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT * FROM proposals WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown proposal: {proposal_id}")
        result = dict(row)
        result["before"] = json.loads(result.pop("before_json"))
        result["after"] = json.loads(result.pop("after_json"))
        result["changed_fields"] = sorted(
            key for key in set(result["before"]) | set(result["after"])
            if result["before"].get(key) != result["after"].get(key)
        )
        return result

    def validate(self, proposal_id: int) -> dict[str, Any]:
        """Validate proposal structure without touching the RootsMagic DB."""
        proposal = self.get(proposal_id)
        errors: list[str] = []
        if not proposal["entity_type"].strip():
            errors.append("entity_type is empty")
        if not proposal["entity_id"].strip():
            errors.append("entity_id is empty")
        if not proposal["reason"].strip():
            errors.append("reason is empty")
        if not proposal["changed_fields"]:
            errors.append("before and after are identical")
        return {"proposal_id": proposal_id, "valid": not errors, "errors": errors,
                "changed_fields": proposal["changed_fields"], "status": proposal["status"]}

    def _transition(self, proposal_id: int, status: str, action: str, note: str) -> dict[str, Any]:
        if status not in {"approved", "rejected"}:
            raise ValueError(f"Unsupported proposal status: {status}")
        proposal = self.get(proposal_id)
        if proposal["status"] != "pending":
            raise ValueError(f"Proposal is already {proposal['status']}")
        with sqlite3.connect(self.path) as connection:
            now = datetime.now(timezone.utc).isoformat()
            connection.execute("UPDATE proposals SET status = ? WHERE proposal_id = ?", (status, proposal_id))
            connection.execute(
                "INSERT INTO proposal_audit(proposal_id,action,note,created_at) VALUES (?,?,?,?)",
                (proposal_id, action, note, now),
            )
        return self.get(proposal_id)

    def approve(self, proposal_id: int, note: str) -> dict[str, Any]:
        """Record independent approval; this does not write the RootsMagic DB."""
        if not note.strip():
            raise ValueError("An approval note is required")
        validation = self.validate(proposal_id)
        if not validation["valid"]:
            raise ValueError("Invalid proposal: " + "; ".join(validation["errors"]))
        return self._transition(proposal_id, "approved", "approved", note)

    def reject(self, proposal_id: int, note: str) -> dict[str, Any]:
        if not note.strip():
            raise ValueError("A rejection note is required")
        return self._transition(proposal_id, "rejected", "rejected", note)

    def export(self, destination: str | Path, *, status: str | None = None) -> int:
        """Export proposals for manual RM12 review; never imports or applies them."""
        query = "SELECT * FROM proposals"
        params: tuple[str, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY proposal_id"
        with sqlite3.connect(self.path) as connection:
            connection.row_factory = sqlite3.Row
            rows = [dict(row) for row in connection.execute(query, params)]
        payload = []
        for row in rows:
            payload.append({
                "proposal_id": row["proposal_id"], "entity_type": row["entity_type"],
                "entity_id": row["entity_id"], "before": json.loads(row["before_json"]),
                "after": json.loads(row["after_json"]), "reason": row["reason"],
                "status": row["status"], "created_at": row["created_at"],
            })
        destination = Path(destination).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return len(payload)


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

    def apply_person_name_and_event_correction(
        self,
        *,
        person_id: int,
        old_given: str,
        old_surname: str,
        new_given: str,
        new_surname: str,
        event_id: int,
        old_date: str,
        new_date: str,
        new_sort_date: int,
        place_id: int,
        old_place_name: str,
        new_place_name: str,
        backup_path: str | Path,
        approval: str,
    ) -> dict[str, int | str]:
        """Apply one explicitly identified name/date/place correction.

        All old values are checked inside one transaction. This deliberately does
        not infer IDs from names or FamilySearch IDs and is not exposed as an MCP
        tool until the manual RM12 acceptance checks are complete.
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
            name = connection.execute(
                "SELECT Given, Surname FROM NameTable WHERE OwnerID = ? AND IsPrimary = 1",
                (person_id,),
            ).fetchone()
            if name != (old_given, old_surname):
                raise ValueError(f"Stale person-name proposal: {person_id}")
            event = connection.execute(
                "SELECT Date, PlaceID FROM EventTable WHERE EventID = ?", (event_id,)
            ).fetchone()
            if event != (old_date, place_id):
                raise ValueError(f"Stale event proposal: {event_id}")
            place = connection.execute(
                "SELECT Name FROM PlaceTable WHERE PlaceID = ?", (place_id,)
            ).fetchone()
            if place != (old_place_name,):
                raise ValueError(f"Stale place proposal: {place_id}")
            connection.execute(
                "UPDATE NameTable SET Given = ?, Surname = ?, GivenMP = ?, SurnameMP = ? "
                "WHERE OwnerID = ? AND IsPrimary = 1",
                (new_given, new_surname, new_given, new_surname, person_id),
            )
            connection.execute(
                "UPDATE EventTable SET Date = ?, SortDate = ? WHERE EventID = ?",
                (new_date, new_sort_date, event_id),
            )
            connection.execute(
                "UPDATE PlaceTable SET Name = ?, Normalized = ? WHERE PlaceID = ?",
                (new_place_name, new_place_name, place_id),
            )
            check = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"Integrity check failed after write: {check}")
            connection.commit()
            return {"person_id": person_id, "event_id": event_id, "place_id": place_id,
                    "date": new_date, "place_name": new_place_name}
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
