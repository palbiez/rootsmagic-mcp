"""Collect RootsMagic places and FamilySearch responses in a separate SQLite catalog."""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode

from .database.connection import ReadOnlyDatabase
from .fs_place_cache import (
    COUNTRY_TYPES,
    COUNTY_TYPES,
    DISTRICT_TYPES,
    STATE_TYPES,
    quote_identifier,
)
from .fs_place_names import search_name
from .fs_places import (
    DESCRIPTION_URL,
    FORMAL_DATE,
    SEARCH_URL,
    PlacesAPI,
    describe_place,
    place_parts,
    settlement_parts,
    snapshot_parts,
)

PAGE_SIZE = 50
CATALOG_VERSION = "1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS collection_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS FS_places (
    fs_id INTEGER PRIMARY KEY,
    fs_place_id INTEGER,
    full_name TEXT,
    place_name TEXT,
    state TEXT,
    country TEXT,
    county TEXT,
    church TEXT,
    components TEXT,
    type TEXT,
    type_id INTEGER,
    period TEXT,
    valid_from_year INTEGER,
    valid_to_year INTEGER,
    url TEXT,
    parent_fs_id INTEGER,
    fs_country INTEGER,
    fs_state INTEGER,
    fs_county INTEGER,
    fs_other TEXT NOT NULL DEFAULT '[]',
    has_display INTEGER NOT NULL,
    raw_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fs_parent ON FS_places (parent_fs_id);
CREATE INDEX IF NOT EXISTS idx_fs_regions ON FS_places (fs_country,fs_state,fs_county);
CREATE TABLE IF NOT EXISTS FS_queries (
    query_id INTEGER PRIMARY KEY,
    name TEXT COLLATE NOCASE NOT NULL,
    group_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    entry_count INTEGER,
    result_limit_reached INTEGER,
    response_gzip BLOB,
    UNIQUE(name,group_id)
);
CREATE TABLE IF NOT EXISTS FS_query_hits (
    query_id INTEGER NOT NULL REFERENCES FS_queries(query_id),
    position INTEGER NOT NULL,
    fs_id INTEGER NOT NULL REFERENCES FS_places(fs_id),
    score REAL,
    PRIMARY KEY (query_id,position)
);
CREATE TABLE IF NOT EXISTS RM_place_queries (
    rm_place_id INTEGER NOT NULL,
    query_id INTEGER NOT NULL REFERENCES FS_queries(query_id),
    PRIMARY KEY (rm_place_id,query_id)
);
CREATE TABLE IF NOT EXISTS FS_description_requests (
    fs_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS RM_place_event_years (
    rm_place_id INTEGER NOT NULL,
    event_year INTEGER NOT NULL,
    event_count INTEGER NOT NULL,
    PRIMARY KEY(rm_place_id,event_year)
);
CREATE VIEW IF NOT EXISTS FS_candidates AS
    SELECT r.rm_place_id, q.query_id, q.name AS search_name, q.group_id,
           h.position, h.score, q.result_limit_reached, p.*
    FROM RM_place_queries r JOIN FS_queries q USING(query_id)
    JOIN FS_query_hits h USING(query_id) JOIN FS_places p USING(fs_id);
CREATE VIEW IF NOT EXISTS FS_existing_links AS
    SELECT r.PlaceID AS rm_place_id, r.Name AS rm_name, r.fsID AS existing_fs_id,
           coalesce(d.status, CASE WHEN p.has_display=1 THEN 'collected' ELSE 'pending' END)
               AS lookup_status, p.*
    FROM RM_places r LEFT JOIN FS_places p ON p.fs_id=r.fsID
    LEFT JOIN FS_description_requests d ON d.fs_id=r.fsID WHERE r.fsID>0;
"""

PLACE_FIELDS = (
    "fs_id",
    "fs_place_id",
    "full_name",
    "place_name",
    "church",
    "type",
    "type_id",
    "period",
    "valid_from_year",
    "valid_to_year",
    "url",
    "parent_fs_id",
    "has_display",
    "raw_json",
)


def open_catalog(path: Path, source: Path, language: str) -> sqlite3.Connection:
    path = path.expanduser().resolve()
    if path == source or (path.exists() and path.samefile(source)):
        raise ValueError("Die Zieldatei muss vom RootsMagic-Stammbaum getrennt sein.")
    if path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("Als Ziel eine separate SQLite-Datei angeben.")
    db = sqlite3.connect(path, timeout=30)
    try:
        db.row_factory = sqlite3.Row
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "collection_metadata" not in tables:
            raise ValueError("Das Ziel ist kein Erfassungskatalog. Einen neuen Dateinamen wählen.")
        expected = {"version": CATALOG_VERSION, "source": str(source), "language": language}
        if tables and dict(db.execute("SELECT key,value FROM collection_metadata")) != expected:
            raise ValueError("Der Erfassungskatalog gehört zu einer anderen Quelle oder Sprache.")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.executemany(
                "INSERT OR IGNORE INTO collection_metadata VALUES (?,?)", expected.items()
            )
        return db
    except BaseException:
        db.close()
        raise


def snapshot_rootsmagic(source: ReadOnlyDatabase, db: sqlite3.Connection) -> None:
    with source.connect() as rm:
        rm.execute("BEGIN")
        original = [row["name"] for row in rm.execute("PRAGMA table_info(PlaceTable)")]
        if not {"PlaceID", "PlaceType", "Name", "Normalized", "fsID"} <= set(original):
            raise ValueError("RootsMagic-PlaceTable fehlt oder hat ein anderes Schema.")
        places = rm.execute("SELECT * FROM PlaceTable ORDER BY PlaceID").fetchall()
        years = []
        if rm.execute("SELECT 1 FROM sqlite_master WHERE name='EventTable'").fetchone():
            years = rm.execute("""
                SELECT PlaceID,CAST(substr(Date,4,4) AS INTEGER),count(*) FROM EventTable
                WHERE PlaceID>0 AND substr(Date,1,3)='D.+'
                  AND substr(Date,4,4) GLOB '[0-9][0-9][0-9][0-9]'
                  AND CAST(substr(Date,4,4) AS INTEGER)>0 GROUP BY 1,2
            """).fetchall()
    by_place = {}
    for place_id, year, _ in years:
        by_place.setdefault(place_id, []).append(year)
    fields = [quote_identifier(column) for column in original]
    fields[original.index("PlaceID")] += " INTEGER PRIMARY KEY"
    fields.extend(
        (
            "place_name TEXT",
            "state TEXT",
            "country TEXT",
            "county TEXT",
            "church TEXT",
            "components TEXT",
            "event_year_min INTEGER",
            "event_year_max INTEGER",
        )
    )
    values = []
    for row in places:
        parts, church, state, country, county = snapshot_parts(row["Name"] or "")
        event_years = by_place.get(row["PlaceID"], ())
        values.append(
            (
                *row,
                parts[0] if parts else None,
                state,
                country,
                county,
                church,
                json.dumps(parts, ensure_ascii=False),
                min(event_years, default=None),
                max(event_years, default=None),
            )
        )
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='RM_places'").fetchone():
            previous = {
                row[0]: tuple(row)[1:]
                for row in db.execute("SELECT PlaceID,PlaceType,Name,Normalized FROM RM_places")
            }
        db.executemany(
            "DELETE FROM RM_place_queries WHERE rm_place_id=?",
            (
                (row["PlaceID"],)
                for row in places
                if previous.get(row["PlaceID"])
                != (row["PlaceType"], row["Name"], row["Normalized"])
            ),
        )
        db.execute("DROP TABLE IF EXISTS RM_places")
        db.execute(f"CREATE TABLE RM_places ({', '.join(fields)})")
        db.executemany(f"INSERT INTO RM_places VALUES ({','.join('?' for _ in fields)})", values)
        db.execute("DELETE FROM RM_place_event_years")
        db.executemany("INSERT INTO RM_place_event_years VALUES (?,?,?)", years)
        db.execute(
            "DELETE FROM RM_place_queries WHERE rm_place_id NOT IN (SELECT PlaceID FROM RM_places)"
        )


def seed_searches(db: sqlite3.Connection, place_ids: list[int], admin: bool) -> None:
    rows = db.execute("SELECT * FROM RM_places ORDER BY PlaceID")
    requested = set(place_ids)
    with db:
        for row in rows:
            place_id = row["PlaceID"]
            if place_ids and place_id not in requested:
                continue
            db.execute(
                """
                DELETE FROM RM_place_queries WHERE rm_place_id=? AND query_id IN (
                    SELECT query_id FROM FS_queries
                    WHERE status='pending' AND group_id IN (0,3,8,35)
                )
            """,
                (place_id,),
            )
            names = set()
            cleaned = search_name((row["Name"] or "").strip() or row["Normalized"] or "")
            parts = cleaned["parts"]
            parts = settlement_parts(parts) if row["PlaceType"] == 0 else parts
            if parts:
                group = {0: 8, 1: 35}.get(row["PlaceType"], 0)
                names.add((parts[0], group))
                if (cleaned["denomination"] or row["church"]) and group != 0:
                    names.add((parts[0], 3))
                if admin:
                    names.update(
                        (row[column], group)
                        for column, group in (("country", 26), ("state", 27), ("county", 28))
                        if row[column]
                    )
            for name, group in sorted(names):
                if not any(char.isalpha() for char in name):
                    continue
                db.execute(
                    "INSERT OR IGNORE INTO FS_queries(name,group_id) VALUES (?,?)", (name, group)
                )
                query_id = db.execute(
                    "SELECT query_id FROM FS_queries WHERE name=? AND group_id=?", (name, group)
                ).fetchone()[0]
                db.execute(
                    "INSERT OR IGNORE INTO RM_place_queries VALUES (?,?)", (place_id, query_id)
                )
            requested.discard(place_id)
        if requested:
            raise ValueError(f"Unbekannte RootsMagic-PlaceIDs: {sorted(requested)}")


def save_bundle(db: sqlite3.Connection, places: list[dict]) -> None:
    columns = ",".join(PLACE_FIELDS)
    values = ",".join("?" for _ in PLACE_FIELDS)
    update = ",".join(
        f"{field}=coalesce(nullif(excluded.{field},''),FS_places.{field})"
        for field in PLACE_FIELDS[1:]
        if field not in {"full_name", "place_name", "has_display", "raw_json"}
    )
    for raw in places:
        display = raw.get("display") or {}
        place = describe_place(raw, stub=True)
        if place["fs_id"] <= 0:
            raise ValueError("Ungültige FamilySearch-Orts-ID.")
        parts, denomination = place_parts(place["full_name"])
        start, _, end = (place["period"] or "").partition("/")
        start_date = FORMAL_DATE.fullmatch(start)
        end_date = FORMAL_DATE.fullmatch(end)
        place.update(
            place_name=display.get("name") or (parts[0] if parts else None),
            church=denomination,
            valid_from_year=int(start_date[1]) if start_date else None,
            valid_to_year=int(end_date[1]) if end_date else None,
            has_display=int(bool(display.get("fullName"))),
            raw_json=json.dumps(raw, ensure_ascii=False, separators=(",", ":")),
        )
        db.execute(
            f"""
            INSERT INTO FS_places ({columns}) VALUES ({values})
            ON CONFLICT(fs_id) DO UPDATE SET {update},
              full_name=CASE WHEN excluded.has_display=1 OR FS_places.has_display=0
                        THEN coalesce(nullif(excluded.full_name,''), FS_places.full_name)
                        ELSE FS_places.full_name END,
              place_name=CASE WHEN excluded.has_display=1 OR FS_places.has_display=0
                         THEN coalesce(excluded.place_name,FS_places.place_name)
                         ELSE coalesce(FS_places.place_name,excluded.place_name) END,
              has_display=max(FS_places.has_display,excluded.has_display),
              raw_json=CASE WHEN excluded.has_display=1
                         OR (FS_places.has_display=0 AND length(excluded.raw_json)>length(FS_places.raw_json))
                       THEN excluded.raw_json ELSE FS_places.raw_json END
        """,
            [place.get(field) for field in PLACE_FIELDS],
        )


def save_search(db: sqlite3.Connection, query_id: int, response: dict, status: str) -> None:
    entries = response.get("entries", [])
    with db:
        db.execute("DELETE FROM FS_query_hits WHERE query_id=?", (query_id,))
        for position, entry in enumerate(entries, 1):
            bundle = entry["content"]["gedcomx"]["places"]
            hit = int(entry["id"])
            if not any(int(place["id"]) == hit for place in bundle):
                raise ValueError(f"Suchtreffer {hit} fehlt in seiner FamilySearch-Antwort.")
            save_bundle(db, bundle)
            db.execute(
                "INSERT INTO FS_query_hits VALUES (?,?,?,?)",
                (
                    query_id,
                    position,
                    hit,
                    entry.get("score"),
                ),
            )
        db.execute(
            """
            UPDATE FS_queries SET status=?,entry_count=?,result_limit_reached=?,response_gzip=?
            WHERE query_id=?
        """,
            (
                status,
                len(entries),
                int(len(entries) >= PAGE_SIZE or bool(response.get("links", {}).get("next"))),
                gzip.compress(
                    json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode()
                ),
                query_id,
            ),
        )


def collect_searches(db: sqlite3.Connection, api: PlacesAPI, args: argparse.Namespace) -> None:
    placeholders = ",".join("?" for _ in args.place_id)
    scope = f"AND r.rm_place_id IN ({placeholders})" if args.place_id else ""
    queries = db.execute(
        f"""
        SELECT DISTINCT q.* FROM FS_queries q JOIN RM_place_queries r USING(query_id)
        WHERE q.status='pending' {scope}
        ORDER BY CASE q.group_id WHEN 26 THEN 0 WHEN 27 THEN 1 WHEN 28 THEN 2 ELSE 3 END,
                 q.query_id
    """,
        args.place_id,
    ).fetchall()
    for index, query in enumerate(queries, 1):
        name = query["name"].replace("\\", "\\\\").replace('"', '\\"')
        name = name.replace("*", "\\*").replace("?", "\\?")
        criteria = f'name:"{name}"'
        if query["group_id"]:
            criteria += f" +typeGroupId:{query['group_id']}"
        params = urlencode({"q": criteria, "count": PAGE_SIZE})
        try:
            response = api.request_places(
                f"{SEARCH_URL}?{params}", args.language, "application/x-gedcomx-atom+json"
            )
        except HTTPError as error:
            with error:
                body = error.read(8192)
            if error.code == 400 and b"Unable to find place" in body:
                save_search(
                    db, query["query_id"], {"error": body.decode("utf-8", "replace")}, "rejected"
                )
                continue
            raise ValueError(f"FamilySearch-Suche {query['name']!r}: HTTP {error.code}") from error
        except OSError as error:
            raise ValueError(f"FamilySearch-Suche {query['name']!r}: {error}") from error
        save_search(db, query["query_id"], response, "complete")
        if index % 100 == 0:
            print(f"{index}/{len(queries)} Suchanfragen gespeichert.", flush=True)
    print(f"{len(queries)} neue Suchanfragen verarbeitet.")


def collect_descriptions(db: sqlite3.Connection, api: PlacesAPI, args: argparse.Namespace) -> None:
    scope = f"AND PlaceID IN ({','.join('?' for _ in args.place_id)})" if args.place_id else ""
    linked = {
        row[0]
        for row in db.execute(
            f"SELECT DISTINCT CAST(fsID AS INTEGER) FROM RM_places WHERE CAST(fsID AS INTEGER)>0 {scope}",
            args.place_id,
        )
    }
    count = 0
    while True:
        references = {
            row[0]
            for row in db.execute("""
                SELECT DISTINCT p.parent_fs_id FROM FS_places p
                LEFT JOIN FS_places parent ON parent.fs_id=p.parent_fs_id
                WHERE p.parent_fs_id IS NOT NULL AND parent.fs_id IS NULL
            """)
        }
        completed = {row[0] for row in db.execute("SELECT fs_id FROM FS_description_requests")}
        described = {
            row[0] for row in db.execute("SELECT fs_id FROM FS_places WHERE has_display=1")
        }
        pending = sorted(((linked - described) | references) - completed)
        if not pending:
            break
        for fs_id in pending:
            try:
                response = api.request_places(
                    f"{DESCRIPTION_URL}{fs_id}", args.language, "application/x-gedcomx-v1+json"
                )
            except HTTPError as error:
                if error.code not in {404, 410}:
                    raise ValueError(
                        f"FamilySearch-Ortsbeschreibung {fs_id}: HTTP {error.code}"
                    ) from error
                response = {}
            except OSError as error:
                raise ValueError(f"FamilySearch-Ortsbeschreibung {fs_id}: {error}") from error
            bundle = response.get("places", [])
            status = (
                "complete" if any(int(place["id"]) == fs_id for place in bundle) else "unavailable"
            )
            with db:
                save_bundle(db, bundle)
                db.execute("INSERT INTO FS_description_requests VALUES (?,?)", (fs_id, status))
            count += 1
            if count % 100 == 0:
                print(f"{count} einzelne Ortsbeschreibungen verarbeitet.", flush=True)
    print(f"{count} einzelne Ortsbeschreibungen verarbeitet.")


def split_familysearch(db: sqlite3.Connection) -> None:
    rows = {
        row["fs_id"]: row
        for row in db.execute("""
            SELECT fs_id,full_name,place_name,has_display,type_id,parent_fs_id FROM FS_places
        """)
    }
    results = []
    for fs_id, row in rows.items():
        parents = []
        seen = {fs_id}
        parent_id = row["parent_fs_id"]
        while parent_id in rows and parent_id not in seen:
            seen.add(parent_id)
            parent = rows[parent_id]
            parents.append(parent)
            parent_id = parent["parent_fs_id"]
        country = next(
            (p for p in reversed(parents) if p["type_id"] == 580),
            next((p for p in reversed(parents) if p["type_id"] in COUNTRY_TYPES), None),
        )
        county = next(
            (
                p
                for p in parents
                if p is not country
                and p["type_id"] in (COUNTY_TYPES - STATE_TYPES | DISTRICT_TYPES)
            ),
            None,
        )
        state = next(
            (
                p
                for p in parents
                if p is not country and p is not county and p["type_id"] in STATE_TYPES
            ),
            None,
        )
        other = [
            p["fs_id"] for p in parents if p is not country and p is not state and p is not county
        ]
        if row["has_display"]:
            name = row["full_name"]
        else:
            name = ", ".join(p["place_name"] for p in [row, *parents] if p["place_name"])
        parts, _ = place_parts(name or "")
        results.append(
            (
                name,
                json.dumps(parts, ensure_ascii=False),
                *(parent["place_name"] if parent else None for parent in (country, state, county)),
                *(parent["fs_id"] if parent else None for parent in (country, state, county)),
                json.dumps(other),
                fs_id,
            )
        )
    with db:
        db.executemany(
            """
            UPDATE FS_places SET full_name=?,components=?,country=?,state=?,county=?,
                fs_country=?,fs_state=?,fs_county=?,fs_other=? WHERE fs_id=?
        """,
            results,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--language", default="de")
    parser.add_argument(
        "--place-id",
        type=int,
        action="append",
        default=[],
        help="Externe Abrufe auf diese PlaceID begrenzen (wiederholbar).",
    )
    parser.add_argument(
        "--admin", action="store_true", help="Zusätzlich Namenssuchen in Gruppen 26–28."
    )
    parser.add_argument(
        "--snapshot-only", action="store_true", help="Nur RootsMagic-Daten lokal kopieren."
    )
    args = parser.parse_args(argv)
    source = ReadOnlyDatabase(args.database)
    try:
        if not source.path.is_file():
            raise FileNotFoundError(source.path)
        with closing(open_catalog(args.catalog, source.path, args.language)) as db:
            snapshot_rootsmagic(source, db)
            count = db.execute("SELECT count(*) FROM RM_places").fetchone()[0]
            print(f"{count} RootsMagic-Ortszeilen gespeichert.", flush=True)
            if not args.snapshot_only:
                seed_searches(db, args.place_id, args.admin)
                api = PlacesAPI()
                try:
                    collect_searches(db, api, args)
                    collect_descriptions(db, api, args)
                finally:
                    split_familysearch(db)
                count = db.execute("SELECT count(*) FROM FS_places").fetchone()[0]
                print(f"{count} FamilySearch-Ortsbeschreibungen im Katalog.")
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        print(f"Fehler: {error}. Gespeicherte Abrufe bleiben erhalten.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Abgebrochen. Gespeicherte Abrufe bleiben erhalten.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
