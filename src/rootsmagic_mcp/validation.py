from __future__ import annotations

from collections import Counter
from typing import Any

from .database.connection import ReadOnlyDatabase


class ValidationEngine:
    def __init__(self, database: ReadOnlyDatabase):
        self.database = database

    def duplicate_name_candidates(self, limit: int = 25) -> list[dict[str, Any]]:
        sql = """SELECT n.Surname, n.Given, COUNT(DISTINCT n.OwnerID) AS PersonCount,
                         GROUP_CONCAT(DISTINCT n.OwnerID) AS PersonIDs
                  FROM NameTable n WHERE n.IsPrimary = 1
                  GROUP BY n.Surname, n.Given HAVING COUNT(DISTINCT n.OwnerID) > 1
                  ORDER BY PersonCount DESC, n.Surname, n.Given LIMIT ?"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (max(1, min(limit, 500)),))]

    def relationship_conflicts(self) -> list[dict[str, Any]]:
        sql = """SELECT c.FamilyID, c.ChildID, f.FatherID, f.MotherID
                 FROM ChildTable c JOIN FamilyTable f ON f.FamilyID = c.FamilyID
                 WHERE c.ChildID IN (f.FatherID, f.MotherID)"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql)]

    def report(self) -> dict[str, Any]:
        conflicts = self.relationship_conflicts()
        duplicates = self.duplicate_name_candidates()
        return {
            "categories": {"relationship": len(conflicts), "duplicate_name": len(duplicates)},
            "relationship_conflicts": conflicts,
            "duplicate_name_candidates": duplicates,
        }
