from __future__ import annotations

from typing import Any

from .database.connection import ReadOnlyDatabase
from .database.schema import compatibility, discover_schema, schema_fingerprint
from .models import Person


class RootsMagicRepository:
    def __init__(self, database: ReadOnlyDatabase):
        self.database = database
        self.schema = discover_schema(database)
        self.compatible, self.missing_tables = compatibility(self.schema)
        if not self.compatible:
            raise ValueError(f"Unsupported RootsMagic schema; missing tables: {self.missing_tables}")

    def database_info(self) -> dict[str, Any]:
        return {
            "path": str(self.database.path),
            "mode": "read_only",
            "compatible": self.compatible,
            "missing_tables": self.missing_tables,
            "schema_fingerprint": schema_fingerprint(self.schema),
            "tables": sorted(self.schema),
        }

    def tree_statistics(self) -> dict[str, int]:
        tables = {"persons": "PersonTable", "families": "FamilyTable", "events": "EventTable",
                  "sources": "SourceTable", "citations": "CitationTable", "media": "MultimediaTable"}
        result: dict[str, int] = {}
        with self.database.connect() as connection:
            for label, table in tables.items():
                if table in self.schema:
                    result[label] = connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                else:
                    result[label] = 0
            if "FamilySearchTable" in self.schema:
                result["familysearch_links"] = connection.execute(
                    "SELECT COUNT(*) FROM FamilySearchTable WHERE fsID IS NOT NULL AND fsID <> ''"
                ).fetchone()[0]
            else:
                result["familysearch_links"] = 0
        return result

    @staticmethod
    def _person(row: Any) -> Person:
        return Person(
            person_id=row["PersonID"], unique_id=row["UniqueID"], given=row["Given"],
            surname=row["Surname"], display_name=row["Display"], sex=row["Sex"],
            living=bool(row["Living"]) if row["Living"] is not None else None,
            private=bool(row["IsPrivate"]) if row["IsPrivate"] is not None else None,
        )

    def get_person(self, person_id: int) -> dict[str, Any] | None:
        sql = """SELECT p.*, n.Given, n.Surname, n.Display
                 FROM PersonTable p LEFT JOIN NameTable n
                   ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                 WHERE p.PersonID = ?"""
        with self.database.connect() as connection:
            row = connection.execute(sql, (person_id,)).fetchone()
        return self._person(row).as_dict() if row else None

    def search_persons(self, query: str, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 500))
        pattern = f"%{query}%"
        sql = """SELECT DISTINCT p.*, n.Given, n.Surname, n.Display
                 FROM PersonTable p JOIN NameTable n ON n.OwnerID = p.PersonID
                 WHERE n.Given LIKE ? OR n.Surname LIKE ? OR n.Display LIKE ?
                 ORDER BY n.Surname, n.Given LIMIT ?"""
        with self.database.connect() as connection:
            rows = connection.execute(sql, (pattern, pattern, pattern, limit)).fetchall()
        return [self._person(row).as_dict() for row in rows]

    def get_person_by_familysearch_id(self, familysearch_id: str) -> list[dict[str, Any]]:
        if "FamilySearchTable" not in self.schema:
            return []
        sql = """SELECT p.*, n.Given, n.Surname, n.Display
                 FROM FamilySearchTable f JOIN PersonTable p ON p.PersonID = f.rmID
                 LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                 WHERE f.fsID = ?"""
        with self.database.connect() as connection:
            rows = connection.execute(sql, (familysearch_id,)).fetchall()
        return [self._person(row).as_dict() for row in rows]

    def familysearch_link_report(self, limit: int = 100) -> dict[str, Any]:
        """Return read-only FamilySearch cache states and orphan candidates."""
        limit = max(1, min(limit, 500))
        required = {"FamilySearchTable", "PersonTable", "NameTable"}
        if not required.issubset(self.schema):
            return {"status_counts": [], "modified_count": 0, "orphan_candidates": []}
        with self.database.connect() as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(FamilySearchTable)")}
            status_counts = []
            if "Status" in columns:
                status_counts = [dict(row) for row in connection.execute(
                    "SELECT Status, COUNT(*) AS Count FROM FamilySearchTable GROUP BY Status ORDER BY Status"
                )]
            modified_count = 0
            if "Modified" in columns:
                modified_count = connection.execute(
                    "SELECT COUNT(*) FROM FamilySearchTable WHERE Modified = 1"
                ).fetchone()[0]
            orphan_candidates = []
            orphan_count = 0
            if "fsVersion" in columns:
                orphan_count = connection.execute(
                    "SELECT COUNT(*) FROM FamilySearchTable WHERE fsVersion = ''"
                ).fetchone()[0]
                orphan_candidates = [dict(row) for row in connection.execute(
                    """SELECT f.rmID, f.fsID, f.fsVersion, n.Given, n.Surname
                       FROM FamilySearchTable f
                       LEFT JOIN NameTable n ON n.OwnerID = f.rmID AND n.IsPrimary = 1
                       WHERE f.fsVersion = '' ORDER BY f.rmID LIMIT ?""", (limit,)
                )]
        return {
            "status_counts": status_counts,
            "modified_count": modified_count,
            "orphan_candidate_count": orphan_count,
            "orphan_candidates": orphan_candidates,
        }

    def familysearch_sync_batch(
        self,
        selection: str = "all_linked",
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Return a deterministic, read-only batch for an RM12-mediated sync.

        This creates preparation data only. It never writes to the database or
        calls FamilySearch. Names are included because RM12 does not search by
        FamilySearch ID.
        """
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        allowed = {"all_linked", "modified", "orphan_candidates"}
        if selection not in allowed:
            raise ValueError(f"Unsupported FamilySearch selection: {selection}")
        required = {"FamilySearchTable", "PersonTable", "NameTable"}
        if not required.issubset(self.schema):
            return {"selection": selection, "total": 0, "items": [], "has_more": False}
        conditions = ["f.fsID IS NOT NULL", "f.fsID <> ''"]
        if selection == "modified":
            conditions.append("f.Modified = 1")
        elif selection == "orphan_candidates":
            conditions.append("f.fsVersion = ''")
        where = " AND ".join(conditions)
        with self.database.connect() as connection:
            total = connection.execute(
                f"SELECT COUNT(*) FROM FamilySearchTable f WHERE {where}"
            ).fetchone()[0]
            rows = connection.execute(
                f"""SELECT f.rmID, f.fsID, f.Modified, f.fsVersion, f.Status,
                           n.Given, n.Surname, n.IsPrimary,
                           p.Living, p.IsPrivate
                    FROM FamilySearchTable f
                    JOIN PersonTable p ON p.PersonID = f.rmID
                    LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                    WHERE {where}
                    ORDER BY f.rmID, f.fsID
                    LIMIT ? OFFSET ?""",
                (limit, offset),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["name"] = " ".join(part for part in (item.pop("Given"), item.pop("Surname")) if part).strip()
            item["operation_id"] = f"rm-{item['rmID']}-fs-{item['fsID']}"
            item["action"] = "review_and_sync_in_rootsmagic"
            item["status"] = "pending_manual_rm12"
            items.append(item)
        return {
            "selection": selection,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(items) < total,
            "items": items,
            "mode": "rm12_mediated_read_only",
        }

    def get_family(self, family_id: int) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            family = connection.execute("SELECT * FROM FamilyTable WHERE FamilyID = ?", (family_id,)).fetchone()
            if not family:
                return None
            children = connection.execute(
                "SELECT * FROM ChildTable WHERE FamilyID = ? ORDER BY ChildOrder, RecID", (family_id,)
            ).fetchall()
        return {"family": dict(family), "children": [dict(child) for child in children]}
