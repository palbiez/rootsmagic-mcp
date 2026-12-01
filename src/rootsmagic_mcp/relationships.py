from __future__ import annotations

from collections import deque
from typing import Any

from .database.connection import ReadOnlyDatabase


class RelationshipRepository:
    """Schema-aware relationship queries using the verified family link tables."""

    def __init__(self, database: ReadOnlyDatabase):
        self.database = database

    def parents(self, person_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT p.PersonID, p.UniqueID, p.Sex, n.Given, n.Surname, n.Display,
                         c.RelFather, c.RelMother, c.FamilyID
                  FROM ChildTable c JOIN FamilyTable f ON f.FamilyID = c.FamilyID
                  JOIN PersonTable p ON p.PersonID IN (f.FatherID, f.MotherID)
                  LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                  WHERE c.ChildID = ? ORDER BY p.PersonID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (person_id,))]

    def children(self, person_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT p.PersonID, p.UniqueID, p.Sex, n.Given, n.Surname, n.Display,
                         c.RelFather, c.RelMother, c.FamilyID
                  FROM FamilyTable f JOIN ChildTable c ON c.FamilyID = f.FamilyID
                  JOIN PersonTable p ON p.PersonID = c.ChildID
                  LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                  WHERE f.FatherID = ? OR f.MotherID = ? ORDER BY c.ChildOrder, p.PersonID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (person_id, person_id))]

    def spouses(self, person_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT p.PersonID, p.UniqueID, p.Sex, n.Given, n.Surname, n.Display,
                         f.FamilyID
                  FROM FamilyTable f JOIN PersonTable p
                    ON p.PersonID = CASE WHEN f.FatherID = ? THEN f.MotherID ELSE f.FatherID END
                  LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                  WHERE f.FatherID = ? OR f.MotherID = ? ORDER BY p.PersonID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (person_id, person_id, person_id))]

    def siblings(self, person_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT p.PersonID, p.UniqueID, p.Sex, n.Given, n.Surname, n.Display,
                         c.FamilyID
                  FROM ChildTable c JOIN ChildTable sibling ON sibling.FamilyID = c.FamilyID
                  JOIN PersonTable p ON p.PersonID = sibling.ChildID
                  LEFT JOIN NameTable n ON n.OwnerID = p.PersonID AND n.IsPrimary = 1
                  WHERE c.ChildID = ? AND sibling.ChildID <> ?
                  ORDER BY p.PersonID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (person_id, person_id))]

    def traverse(self, person_id: int, direction: str, depth: int = 4) -> list[dict[str, Any]]:
        if direction not in {"ancestors", "descendants"}:
            raise ValueError("direction must be ancestors or descendants")
        depth = max(0, min(depth, 20))
        result: list[dict[str, Any]] = []
        queue = deque([(person_id, 0)])
        seen = {person_id}
        while queue:
            current, level = queue.popleft()
            if level >= depth:
                continue
            people = self.parents(current) if direction == "ancestors" else self.children(current)
            for person in people:
                child_id = person["PersonID"]
                if child_id in seen:
                    continue
                seen.add(child_id)
                item = dict(person)
                item["generation"] = level + 1
                result.append(item)
                queue.append((child_id, level + 1))
        return result
