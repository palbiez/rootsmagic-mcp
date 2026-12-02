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

    def findings(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        severity: str | None = None,
        category: str | None = None,
        person_id: int | None = None,
        branch_root_id: int | None = None,
        enabled_rules: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return deterministic findings with stable filtering and pagination."""
        allowed_severities = {"error", "review", "info"}
        if severity is not None and severity not in allowed_severities:
            raise ValueError(f"Unsupported severity: {severity}")
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        items = self._build_findings()
        if enabled_rules is not None:
            enabled = set(enabled_rules)
            items = [item for item in items if item["rule_id"] in enabled]
        if severity:
            items = [item for item in items if item["severity"] == severity]
        if category:
            items = [item for item in items if item["category"] == category]
        if person_id is not None:
            items = [item for item in items if person_id in item["person_ids"]]
        if branch_root_id is not None:
            branch = self._branch_members(branch_root_id)
            items = [item for item in items if set(item["person_ids"]) & branch]
        severity_order = {"error": 0, "review": 1, "info": 2}
        items.sort(key=lambda item: (
            severity_order[item["severity"]], item["category"], item["finding_id"]
        ))
        total = len(items)
        page = items[offset:offset + limit]
        return {
            "items": page,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + len(page) < total,
            "filters": {
                "severity": severity,
                "category": category,
                "person_id": person_id,
                "branch_root_id": branch_root_id,
                "enabled_rules": enabled_rules,
            },
        }

    def _build_findings(self) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        for conflict in self.relationship_conflicts():
            child_id = int(conflict["ChildID"])
            findings.append({
                "finding_id": f"relationship:{conflict['FamilyID']}:{child_id}",
                "rule_id": "relationship.cycle",
                "severity": "error",
                "category": "relationship",
                "title": "Zyklische Eltern-Kind-Beziehung",
                "message": "Eine Person ist zugleich Kind und Elternteil derselben Familienstruktur.",
                "person_ids": sorted({child_id, conflict["FatherID"], conflict["MotherID"]} - {None}),
                "reference_ids": {"family_id": conflict["FamilyID"], "child_id": child_id},
            })
        for duplicate in self.duplicate_name_candidates(limit=500):
            person_ids = [int(value) for value in str(duplicate["PersonIDs"]).split(",")]
            findings.append({
                "finding_id": f"duplicate_name:{duplicate['Surname']}:{duplicate['Given']}",
                "rule_id": "person.same_primary_name",
                "severity": "review",
                "category": "duplicate_name",
                "title": "Mögliche Personendubletten",
                "message": "Gleicher primärer Name bei mehreren Personen; weitere Daten müssen verglichen werden.",
                "person_ids": person_ids,
                "reference_ids": {"person_ids": person_ids},
            })
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT c.ChildID, c.FamilyID, f.FatherID, f.MotherID
                   FROM ChildTable c JOIN FamilyTable f ON f.FamilyID = c.FamilyID
                   WHERE (f.FatherID IS NULL AND f.MotherID IS NOT NULL)
                      OR (f.FatherID IS NOT NULL AND f.MotherID IS NULL)
                   ORDER BY c.ChildID, c.FamilyID"""
            ).fetchall()
        for row in rows:
            child_id = int(row["ChildID"])
            findings.append({
                "finding_id": f"incomplete_parent:{row['FamilyID']}:{child_id}",
                "rule_id": "family.missing_parent",
                "severity": "info",
                "category": "completeness",
                "title": "Unvollständige Elternangabe",
                "message": "Nur ein Elternteil ist hinterlegt; dies ist ohne weitere Evidenz kein Fehler.",
                "person_ids": sorted({child_id, row["FatherID"], row["MotherID"]} - {None}),
                "reference_ids": {"family_id": row["FamilyID"], "child_id": child_id},
            })
        return findings

    def _branch_members(self, root_id: int) -> set[int]:
        members = {root_id}
        frontier = [root_id]
        with self.database.connect() as connection:
            while frontier:
                placeholders = ",".join("?" for _ in frontier)
                rows = connection.execute(
                    f"SELECT c.ChildID FROM ChildTable c JOIN FamilyTable f ON f.FamilyID = c.FamilyID "
                    f"WHERE f.FatherID IN ({placeholders}) OR f.MotherID IN ({placeholders})",
                    frontier + frontier,
                ).fetchall()
                next_frontier = [int(row["ChildID"]) for row in rows if int(row["ChildID"]) not in members]
                members.update(next_frontier)
                frontier = next_frontier
        return members
