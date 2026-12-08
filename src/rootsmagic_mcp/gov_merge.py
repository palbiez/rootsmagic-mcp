from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing
from graphlib import TopologicalSorter
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .database.connection import ReadOnlyDatabase, _rmnocase
from .gov_notes import GOV_NOTE, _index_pages
from .gov_refine import _components, _key, _normalize_component, _place_key


_GOV_ID = re.compile(r"[A-Za-z0-9_]+")
_GEONAMES_ID = re.compile(r"[1-9][0-9]*")
GEONAMES_NOTE = re.compile(r"^GeoNames:[ \t]*([1-9][0-9]*)[ \t]*\r?$", re.MULTILINE | re.IGNORECASE)
_IDENTITY_NOTES = {"GOV": GOV_NOTE, "GeoNames": GEONAMES_NOTE}
_PLACE_FIELDS = ("Abbrev", "Normalized", "Latitude", "Longitude", "LatLongExact", "MasterID", "fsID", "anID")
_PLACE_INDEXES = {"idxPlaceName": "Name", "idxReversePlaceName": "Reverse", "idxPlaceAbbrev": "Abbrev"}


def _signature(name: str) -> tuple[str, ...]:
    parts = _components(name)
    if not parts:
        return ()
    locality = re.sub(r"^(?:st|sankt|saint) ", "sankt ", _place_key(parts[0]))
    return (locality, *(_key(part) for part in parts[1:]))


def _translation_count(name: str) -> int:
    return sum(_key(part) != _key(_normalize_component(part)) for part in name.split(",")[1:])


def _combine_notes(notes: list[str], identities: dict[str, str]) -> str:
    seen = set()
    parts = []
    for note in notes:
        body = note or ""
        for marker in _IDENTITY_NOTES.values():
            body = marker.sub("", body)
        body = body.strip("\r\n")
        if body and body not in seen:
            parts.append(body)
            seen.add(body)
    parts.extend(f"{label}: {identities[label]}" for label in _IDENTITY_NOTES if label in identities)
    return "\n\n".join(parts)


def _is_empty(value) -> bool:
    return value in (None, "", 0)


def _protected_places(connection: sqlite3.Connection) -> set[int]:
    # Keep rows if an unclassified polymorphic link could refer to the ID.
    # Event IDs are a different namespace. The documented event/source and
    # person link kinds do not point to PlaceTable.
    queries = [
        "SELECT OwnerID FROM AddressLinkTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT OwnerID FROM CitationLinkTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT OwnerID FROM MediaLinkTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT OwnerID FROM TaskLinkTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT OwnerID FROM URLTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT OwnerID FROM PayloadTable WHERE OwnerType NOT IN (0,1,2)",
        "SELECT ID1 FROM ExclusionTable UNION SELECT ID2 FROM ExclusionTable",
        "SELECT rmID FROM FamilySearchTable WHERE LinkType <> 0",
        "SELECT rmID FROM AncestryTable WHERE LinkType <> 0",
    ]
    return {row[0] for query in queries for row in connection.execute(query)}


def plan(connection: sqlite3.Connection, assignments: list, open_assignments: list) -> dict:
    places = {
        row["PlaceID"]: dict(row) for row in connection.execute(
            "SELECT * FROM PlaceTable WHERE PlaceType=0 AND TRIM(Name)<>''"
        )
    }
    indexed = {}
    for entry in assignments:
        place_id = entry["place_id"]
        if place_id in indexed or place_id not in places or entry["place_name"] != places[place_id]["Name"]:
            raise ValueError(f"Stale or repeated place in GOV assignments: {place_id}")
        indexed[place_id] = entry
    open_ids = set()
    for entry in open_assignments:
        place_id = entry["place_id"]
        if place_id in open_ids or place_id not in places or entry["place_name"] != places[place_id]["Name"]:
            raise ValueError(f"Stale or repeated open place: {place_id}")
        open_ids.add(place_id)
    if {place_id for place_id, entry in indexed.items() if not entry.get("object_id")} != open_ids:
        raise ValueError("The two input files do not agree on the open place IDs")

    new_links = {}
    notes_to_write = {}
    identities_by_place = {}
    signatures = {}
    gov_by_geonames = defaultdict(set)
    by_gov = defaultdict(set)
    for place_id, row in places.items():
        existing = {}
        for label, marker in _IDENTITY_NOTES.items():
            values = set(marker.findall(row["Note"] or ""))
            if len(values) > 1:
                raise ValueError(f"Conflicting {label} notes on place: {place_id}")
            if values:
                existing[label] = values.pop()
        entry = indexed.get(place_id, {})
        declared = entry.get("object_id")
        supplementary = entry.get("geonames_id")
        incoming = {}
        if declared:
            if not isinstance(declared, str):
                raise ValueError(f"Invalid place identifier: {place_id}")
            if declared.startswith("geonames:"):
                incoming["GeoNames"] = declared.removeprefix("geonames:")
            elif _GOV_ID.fullmatch(declared):
                incoming["GOV"] = declared
            else:
                raise ValueError(f"Invalid GOV ID for place: {place_id}")
        if supplementary is not None:
            supplementary = str(supplementary)
            if "GeoNames" in incoming and incoming["GeoNames"] != supplementary:
                raise ValueError(f"Input GeoNames IDs disagree for place: {place_id}")
            incoming["GeoNames"] = supplementary
        if "GeoNames" in incoming and not _GEONAMES_ID.fullmatch(incoming["GeoNames"]):
            raise ValueError(f"Invalid GeoNames ID for place: {place_id}")
        if any(label in existing and existing[label] != value for label, value in incoming.items()):
            raise ValueError(f"Existing place notes disagree with the input: {place_id}")
        if place_id in open_ids:
            if existing:
                raise ValueError(f"An open assignment already has an identifier: {place_id}")
            continue
        identities = existing | incoming
        if not identities:
            continue
        if identities != existing:
            new_links[place_id] = declared
            notes_to_write[place_id] = _combine_notes([row["Note"]], identities)
        signature = _signature(row["Name"])
        identities_by_place[place_id] = identities
        signatures[place_id] = signature
        gov_id = identities.get("GOV")
        if gov_id:
            by_gov[gov_id].add(signature)
            if geonames_id := identities.get("GeoNames"):
                gov_by_geonames[geonames_id, signature].add(gov_id)

    grouped = defaultdict(list)
    for place_id, identities in identities_by_place.items():
        signature = signatures[place_id]
        geonames_id = identities.get("GeoNames")
        gov_id = identities.get("GOV")
        if not gov_id:
            matches = gov_by_geonames[geonames_id, signature]
            if len(matches) == 1:
                gov_id = next(iter(matches))
        key = ("GOV", gov_id) if gov_id else ("GeoNames", geonames_id)
        grouped[key, signature].append(place_id)

    existing_counts = Counter({
        place_id: n for place_id, n in connection.execute(
            "SELECT PlaceID,COUNT(*) FROM EventTable WHERE PlaceID>0 GROUP BY PlaceID"
        )
    })
    detail_counts = Counter({
        place_id: n for place_id, n in connection.execute(
            "SELECT MasterID,COUNT(*) FROM PlaceTable WHERE MasterID>0 GROUP BY MasterID"
        )
    })
    protected = _protected_places(connection)
    remap = {}
    blocked = []
    for ((label, identifier), _), group in grouped.items():
        group.sort(key=lambda i: (
            i not in protected, -sum(not _is_empty(places[i][k]) for k in _PLACE_FIELDS),
            _translation_count(places[i]["Name"]), -(existing_counts[i] + detail_counts[i]), i,
        ))
        survivors = []
        for item in group:
            donor = places[item]
            donor_identities = identities_by_place[item]
            compatible = next((
                kept for kept in survivors
                if all(_is_empty(donor[field]) or donor[field] == places[kept][field] for field in _PLACE_FIELDS)
                and all(
                    identities_by_place[kept].get(key, value) == value
                    for key, value in donor_identities.items()
                )
            ), None)
            if compatible is not None and item not in protected:
                remap[item] = compatible
                identities_by_place[compatible].update(donor_identities)
                notes_to_write.pop(item, None)
            else:
                if survivors:
                    blocked.append({"place_id": item, "gov_id": identifier if label == "GOV" else None,
                                    "geonames_id": identifier if label == "GeoNames" else None,
                                    "kept_separately": survivors[:],
                                    "reason": "possible ancillary reference" if item in protected else "different place metadata"})
                survivors.append(item)
        for winner in survivors:
            donors = [item for item in group if remap.get(item) == winner]
            if donors or winner in new_links:
                notes_to_write[winner] = _combine_notes(
                    [places[item]["Note"] for item in [winner, *donors]], identities_by_place[winner],
                )
    return {
        "new_assignments": new_links, "remap": remap, "notes": notes_to_write, "open_ids": open_ids,
        "metadata_conflicts": blocked, "gov_ids_with_distinct_labels": sum(len(x) > 1 for x in by_gov.values()),
        "places": places,
    }


def _native_orders(connection: sqlite3.Connection) -> dict[str, list[tuple]]:
    orders = {}
    for index, field in _PLACE_INDEXES.items():
        # This is an index scan, with no text lookup under the substitute collation.
        statement = f'SELECT "{field}", PlaceID FROM PlaceTable INDEXED BY "{index}"'
        orders[index] = [tuple(row) for row in connection.execute(statement)]
    return orders


def _comparison_from_indexes(orders: dict[str, list[tuple]]):
    """Recover a comparison that preserves the on-disk order for existing place keys."""
    graph = defaultdict(set)
    reverse = defaultdict(set)
    for index in ("idxPlaceName", "idxReversePlaceName"):
        previous = None
        for value, _ in orders[index]:
            if not isinstance(value, str):
                previous = None
                continue
            graph[value]
            reverse[value]
            if previous is not None and previous != value:
                graph[previous].add(value)
                reverse[value].add(previous)
            previous = value
    visited = set()
    finished = []
    for node in graph:
        if node in visited:
            continue
        visited.add(node)
        pending = [(node, iter(graph[node]))]
        while pending:
            item, edges = pending[-1]
            child = next(edges, None)
            if child is None:
                finished.append(item)
                pending.pop()
            elif child not in visited:
                visited.add(child)
                pending.append((child, iter(graph[child])))
    components = {}
    for item in reversed(finished):
        if item in components:
            continue
        pending = [item]
        components[item] = item
        while pending:
            child = pending.pop()
            for other in reverse[child]:
                if other not in components:
                    components[other] = item
                    pending.append(other)
    predecessors = {item: set() for item in components.values()}
    for item, children in graph.items():
        for child in children:
            if components[child] != components[item]:
                predecessors[components[child]].add(components[item])
    ranks = {root: i for i, root in enumerate(TopologicalSorter(predecessors).static_order())}
    rank = {key: ranks[root] for key, root in components.items()}
    for index in ("idxPlaceName", "idxReversePlaceName"):
        comparable = [(rank[value], place_id) for value, place_id in orders[index] if isinstance(value, str)]
        if any(left >= right for left, right in zip(comparable, comparable[1:])):
            raise RuntimeError(f"Cannot reproduce the native ordering of {index}")

    def compare(left: str, right: str) -> int:
        if left is None or right is None or left not in rank or right not in rank:
            raise RuntimeError("Unknown RootsMagic place index key during merge")
        return (rank[left] > rank[right]) - (rank[left] < rank[right])

    return compare


def _save_backup(database: ReadOnlyDatabase, backup: Path) -> None:
    with TemporaryDirectory(dir=backup.parent) as work:
        snapshot = Path(work) / database.path.name
        with database.connect() as source, closing(sqlite3.connect(snapshot)) as dest:
            source.backup(dest)
        with ZipFile(backup, "x", ZIP_DEFLATED) as archive:
            archive.write(snapshot, database.path.name)
    with ZipFile(backup) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("The RootsMagic backup could not be verified")


def merge(database: ReadOnlyDatabase, assignments: list, open_assignments: list, backup: Path) -> dict:
    if os.name == "nt":
        processes = subprocess.check_output(
            ["tasklist.exe", "/FO", "CSV", "/NH"], creationflags=subprocess.CREATE_NO_WINDOW,
        ).lower()
        if re.search(rb'^"rootsmagic[^"]*\.exe",', processes, re.MULTILINE):
            raise RuntimeError("Close RootsMagic before applying the place merge")
    with closing(sqlite3.connect(database.path.as_uri() + "?mode=rw", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.create_collation("RMNOCASE", _rmnocase)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            changes = plan(connection, assignments, open_assignments)
            orders = _native_orders(connection)
            connection.create_collation("RMNOCASE", _comparison_from_indexes(orders))
            if [r[0] for r in connection.execute("PRAGMA integrity_check('PlaceTable')")] != ["ok"]:
                raise RuntimeError("The existing place indexes could not be verified")
            for statement in (
                "SELECT 1 FROM sqlite_schema WHERE type='trigger' AND tbl_name IN ('PlaceTable','EventTable','FANTable')",
                "SELECT 1 FROM pragma_index_list('EventTable') i JOIN pragma_index_xinfo(i.name) x WHERE x.key AND (x.name = 'PlaceID' OR x.cid = -2)",
                "SELECT 1 FROM pragma_index_list('FANTable') i JOIN pragma_index_xinfo(i.name) x WHERE x.key AND (x.name = 'PlaceID' OR x.cid = -2)",
            ):
                if connection.execute(statement).fetchone():
                    raise RuntimeError("The database schema requires additional merge review")
            if [r[0] for r in connection.execute("PRAGMA quick_check")] != ["ok"]:
                raise RuntimeError("The existing database failed SQLite quick_check")
            _save_backup(database, backup)
            original = connection.serialize()
            remap = changes["remap"]
            moved = Counter()
            for loser, keeper in remap.items():
                for table, field in (("EventTable", "PlaceID"), ("FANTable", "PlaceID"), ("PlaceTable", "MasterID")):
                    moved[table] += connection.execute(
                        f"UPDATE {table} SET {field}=? WHERE {field}=?", (keeper, loser)
                    ).rowcount
                if any(connection.execute(statement, (loser,)).fetchone() for statement in (
                    "SELECT 1 FROM EventTable WHERE SiteID=?",
                    "SELECT 1 FROM FANTable WHERE SiteID=?",
                )):
                    raise RuntimeError(f"Primary place is referenced as an event detail: {loser}")
                connection.execute("DELETE FROM PlaceTable WHERE PlaceID=? AND PlaceType=0", (loser,))
            connection.executemany("UPDATE PlaceTable SET Note=? WHERE PlaceID=?", (
                (note, item) for item, note in changes["notes"].items()
            ))
            after_orders = _native_orders(connection)
            if any(after_orders[index] != [
                item for item in order if item[1] not in remap
            ] for index, order in orders.items()):
                raise RuntimeError("A place index no longer follows its original RootsMagic ordering")
            for pragma in ("quick_check", "integrity_check('PlaceTable')"):
                if [r[0] for r in connection.execute(f"PRAGMA {pragma}")] != ["ok"]:
                    raise RuntimeError(f"SQLite {pragma} failed after the merge")
            image = connection.serialize()
            size = int.from_bytes(original[16:18], "big") or 65536
            for index in connection.execute("""
                SELECT rootpage FROM sqlite_schema WHERE type='index' AND rootpage>0 AND tbl_name<>'PlaceTable'
            """):
                tree = _index_pages(original, index[0])
                if tree != _index_pages(image, index[0]) or any(
                    original[(page - 1) * size:page * size] != image[(page - 1) * size:page * size]
                    for page in tree
                ):
                    raise RuntimeError("An index outside PlaceTable changed")
    changes["moved"] = dict(moved)
    return changes
