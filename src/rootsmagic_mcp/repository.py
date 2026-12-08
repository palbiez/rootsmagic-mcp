from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
import re
import unicodedata
from typing import Any

from .database.connection import ReadOnlyDatabase
from .database.schema import compatibility, discover_schema, schema_fingerprint
from .models import Person


def _place_words(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.findall(r"[^\W_]+", without_marks))


def _place_terms(terms: list[str] | None) -> tuple[str, ...]:
    return tuple(f" {words} " for term in terms or [] if (words := _place_words(term)))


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

    @staticmethod
    def _normalize_place_name(value: str) -> str:
        decomposed = unicodedata.normalize("NFKD", value.casefold())
        without_marks = "".join(char for char in decomposed if not unicodedata.combining(char))
        return re.sub(r"[^a-z0-9]+", "", without_marks)

    def find_similar_event_places(
        self,
        min_similarity: float = 0.80,
        limit: int = 100,
        region_terms: list[str] | None = None,
        include_examples: bool | None = None,
        exclusion_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        """Find distinct person-event places with similar, non-identical names.

        This is a read-only candidate finder. It does not decide that two places are
        equivalent and it does not change place records or events.
        """
        min_similarity = max(0.50, min(0.99, float(min_similarity)))
        limit = max(1, min(int(limit), 500))
        terms = _place_terms(region_terms)
        exclusions = _place_terms(exclusion_terms)
        if region_terms is not None and not terms:
            raise ValueError("Provide at least one non-empty region term")
        if include_examples is None:
            include_examples = not terms
        required = {"EventTable", "PlaceTable", "NameTable"}
        if not required.issubset(self.schema):
            return {
                "scope": "person_event_places",
                "min_similarity": min_similarity,
                "total_pairs": 0,
                "pairs": [],
                "status": "required_tables_missing",
            }
        with self.database.connect() as connection:
            rows = connection.execute(
                """SELECT e.EventID, e.EventType, e.OwnerID, e.PlaceID,
                          p.Name AS PlaceName, n.Given, n.Surname
                   FROM EventTable e
                   JOIN PlaceTable p ON p.PlaceID = e.PlaceID
                   LEFT JOIN NameTable n ON n.OwnerID = e.OwnerID AND n.IsPrimary = 1
                   WHERE e.OwnerType = 0
                     AND e.PlaceID IS NOT NULL
                     AND p.Name IS NOT NULL AND TRIM(p.Name) <> ''
                   ORDER BY e.PlaceID, e.EventID"""
            ).fetchall()

        places: dict[int, dict[str, Any]] = {}
        for row in rows:
            place_id = int(row["PlaceID"])
            if place_id not in places:
                places[place_id] = {
                    "place_id": place_id,
                    "name": row["PlaceName"],
                    "normalized_name": self._normalize_place_name(row["PlaceName"]),
                    "event_count": 0,
                    "events": [],
                }
            place = places[place_id]
            place["event_count"] += 1
            if include_examples and len(place["events"]) < 5:
                place["events"].append({
                    "event_id": row["EventID"],
                    "event_type": row["EventType"],
                    "person_id": row["OwnerID"],
                    "person_name": " ".join(
                        part for part in (row["Given"], row["Surname"]) if part
                    ).strip(),
                })

        candidates: list[dict[str, Any]] = []
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for place in places.values():
            if terms or exclusions:
                words = f" {_place_words(place['name'])} "
                if any(term in words for term in exclusions):
                    continue
                if terms and not any(term in words for term in terms):
                    continue
            if len(place["normalized_name"]) >= 3:
                buckets["" if terms else place["normalized_name"][:3]].append(place)
        for bucket in buckets.values():
            bucket.sort(key=lambda place: len(place["normalized_name"]))
            for index, left in enumerate(bucket):
                left_length = len(left["normalized_name"])
                max_length_delta = max(2, int(left_length * 0.25))
                for right_index in range(index + 1, len(bucket)):
                    right = bucket[right_index]
                    right_length = len(right["normalized_name"])
                    if terms and 2 * left_length / (left_length + right_length) < min_similarity:
                        break
                    if not terms and right_length - left_length > max_length_delta:
                        break
                    if left["normalized_name"] == right["normalized_name"]:
                        continue
                    matcher = SequenceMatcher(
                        None, left["normalized_name"], right["normalized_name"]
                    )
                    if matcher.quick_ratio() < min_similarity:
                        continue
                    similarity = matcher.ratio()
                    if similarity < min_similarity:
                        continue
                    examples = []
                    for side, place in (("a", left), ("b", right)):
                        for event in place["events"][:5]:
                            examples.append({"side": side, **event})
                    candidates.append(
                        {
                            "place_a": {
                                "place_id": left["place_id"],
                                "name": left["name"],
                            },
                            "place_b": {
                                "place_id": right["place_id"],
                                "name": right["name"],
                            },
                            "similarity": round(similarity, 4),
                            "event_count": left["event_count"] + right["event_count"],
                            **({"examples": examples} if include_examples else {}),
                        }
                    )
        candidates.sort(key=lambda item: (-item["similarity"], item["place_a"]["name"], item["place_b"]["name"]))
        return {
            "scope": "person_event_places",
            "min_similarity": min_similarity,
            "total_pairs": len(candidates),
            "pairs": candidates[:limit],
            "has_more": len(candidates) > limit,
            "status": "candidate_review_required",
        }

    def preview_event_place_normalization(
        self,
        target_place_id: int,
        locality_aliases: list[str],
        confirmation_terms: list[str] | None = None,
        exclusion_terms: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Find event place names suitable for renaming to an existing place label."""
        limit = max(1, min(limit, 100))
        offset = max(0, offset)
        aliases = {_place_words(alias) for alias in locality_aliases}
        aliases.discard("")
        confirmations = _place_terms(confirmation_terms)
        exclusions = _place_terms(exclusion_terms)
        if not aliases or (confirmation_terms is not None and not confirmations):
            raise ValueError("Provide non-empty locality aliases and any required confirmation terms")

        with self.database.connect() as connection:
            target = connection.execute(
                "SELECT Name FROM PlaceTable WHERE PlaceID = ? AND PlaceType = 0",
                (target_place_id,),
            ).fetchone()
            if target is None or not target["Name"] or not target["Name"].strip():
                raise ValueError("Target must be a named primary place")
            target_name = target["Name"]
            if _place_words(target_name.split(",", 1)[0]) not in aliases:
                raise ValueError("Locality aliases must include the first component of the target")
            if any(term in f" {_place_words(target_name)} " for term in exclusions):
                raise ValueError("Target place matches an exclusion term")
            rows = connection.execute("""
                SELECT p.PlaceID, p.Name, COUNT(*) AS EventCount,
                       COUNT(DISTINCT CASE WHEN e.OwnerType = 0 THEN e.OwnerID END) AS PersonCount
                FROM PlaceTable p JOIN EventTable e ON e.PlaceID = p.PlaceID
                WHERE p.PlaceType = 0 AND e.OwnerType IN (0, 1)
                  AND p.Name IS NOT NULL AND p.Name <> ? COLLATE BINARY
                GROUP BY p.PlaceID, p.Name
            """, (target_name,)).fetchall()

        places = []
        for row in rows:
            old_name = row["Name"]
            if _place_words(old_name.split(",", 1)[0]) not in aliases:
                continue
            words = f" {_place_words(old_name)} "
            if any(term in words for term in exclusions):
                status = "excluded_jurisdiction"
            elif confirmations and not any(term in words for term in confirmations):
                status = "needs_confirmation"
            else:
                status = "rename_candidate"
            places.append({
                "place_id": row["PlaceID"],
                "old_name": old_name,
                "event_count": row["EventCount"],
                "person_count": row["PersonCount"],
                "status": status,
            })

        places.sort(key=lambda place: (place["status"] != "rename_candidate", place["place_id"]))
        return {
            "target_place_id": target_place_id,
            "new_name": target_name,
            "rename_candidate_count": sum(place["status"] == "rename_candidate" for place in places),
            "total_places": len(places),
            "has_more": len(places) > offset + limit,
            "places": places[offset:offset + limit],
        }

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
