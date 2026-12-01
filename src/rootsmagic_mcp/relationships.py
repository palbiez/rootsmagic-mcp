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

    def _neighbor_ids(self, person_id: int) -> list[tuple[int, str]]:
        parents = [(row["PersonID"], "parent") for row in self.parents(person_id)]
        children = [(row["PersonID"], "child") for row in self.children(person_id)]
        return parents + children

    def relationship_path(self, start_person_id: int, end_person_id: int, max_nodes: int = 5000) -> dict[str, Any]:
        """Find a bounded path over verified parent/child edges."""
        if start_person_id == end_person_id:
            return {"connected": True, "path": [{"person_id": start_person_id, "edge": None}]}
        queue = deque([start_person_id])
        previous: dict[int, tuple[int, str] | None] = {start_person_id: None}
        while queue and len(previous) <= max(1, min(max_nodes, 10000)):
            current = queue.popleft()
            for neighbor, edge in self._neighbor_ids(current):
                if neighbor in previous:
                    continue
                previous[neighbor] = (current, edge)
                if neighbor == end_person_id:
                    path: list[dict[str, Any]] = [{"person_id": neighbor, "edge": edge}]
                    cursor = current
                    while cursor != start_person_id:
                        prior, prior_edge = previous[cursor]  # type: ignore[misc]
                        path.append({"person_id": cursor, "edge": prior_edge})
                        cursor = prior
                    path.append({"person_id": start_person_id, "edge": None})
                    path.reverse()
                    return {"connected": True, "path": path}
                queue.append(neighbor)
        return {"connected": False, "path": [], "reason": "no_path_or_node_limit"}

    def ancestor_collapses(self, person_id: int, depth: int = 20) -> list[dict[str, Any]]:
        """Find ancestors reached through more than one parent branch."""
        depth = max(0, min(depth, 20))
        queue = deque([(person_id, 0, frozenset())])
        paths: dict[int, set[frozenset[int]]] = {}
        while queue:
            current, level, branches = queue.popleft()
            if level >= depth:
                continue
            for parent in self.parents(current):
                ancestor = int(parent["PersonID"])
                next_branches = branches | {int(parent["PersonID"])} if level == 0 else branches
                paths.setdefault(ancestor, set()).add(next_branches)
                queue.append((ancestor, level + 1, next_branches))
        return [
            {"person_id": ancestor, "branch_count": len(branch_sets)}
            for ancestor, branch_sets in sorted(paths.items())
            if len(branch_sets) > 1
        ]

    def relationship_cycles(self, person_id: int, depth: int = 20) -> list[list[int]]:
        """Detect parent cycles without allowing traversal to run indefinitely."""
        cycles: set[tuple[int, ...]] = set()

        def visit(current: int, path: tuple[int, ...], remaining: int) -> None:
            if remaining <= 0:
                return
            for parent in self.parents(current):
                ancestor = int(parent["PersonID"])
                if ancestor in path:
                    index = path.index(ancestor)
                    cycle = path[index:] + (ancestor,)
                    cycles.add(cycle)
                else:
                    visit(ancestor, path + (ancestor,), remaining - 1)

        visit(person_id, (person_id,), max(0, min(depth, 20)))
        return [list(cycle) for cycle in sorted(cycles)]
