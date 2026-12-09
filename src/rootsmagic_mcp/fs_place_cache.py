"""SQLite catalog and RootsMagic snapshot for the FamilySearch place matcher."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from pathlib import Path

from .database.connection import ReadOnlyDatabase

COUNTRY_TYPES = {217, 242, 321, 580, 603}
STATE_TYPES = {137, 156, 172, 215, 217, 242, 261, 318, 321, 323, 337, 362, 375, 394, 521}
COUNTY_TYPES = {156, 170, 171, 172, 209, 215, 221, 277, 318, 344, 366, 394, 521}
DISTRICT_TYPES = {209, 221, 277, 344, 366}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS FS_places (
    fs_id INTEGER PRIMARY KEY,
    fs_place_id INTEGER,
    full_name TEXT,
    type TEXT,
    type_id INTEGER,
    period TEXT,
    url TEXT,
    parent_fs_id INTEGER
);
CREATE TABLE IF NOT EXISTS FS_group_types (
    group_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    PRIMARY KEY (group_id, type_id)
);
CREATE TABLE IF NOT EXISTS FS_queries (
    query_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    truncated INTEGER NOT NULL,
    error TEXT,
    UNIQUE (name, group_id)
);
CREATE TABLE IF NOT EXISTS FS_query_hits (
    query_id INTEGER NOT NULL REFERENCES FS_queries(query_id),
    fs_id INTEGER NOT NULL REFERENCES FS_places(fs_id),
    position INTEGER NOT NULL,
    score REAL,
    PRIMARY KEY (query_id, fs_id)
);
CREATE TABLE IF NOT EXISTS FS_matches (
    rm_place_id INTEGER PRIMARY KEY,
    fs_id INTEGER REFERENCES FS_places(fs_id),
    fs_country_id INTEGER REFERENCES FS_places(fs_id),
    fs_state_id INTEGER REFERENCES FS_places(fs_id),
    fs_province_id INTEGER REFERENCES FS_places(fs_id),
    fs_county_id INTEGER REFERENCES FS_places(fs_id),
    status TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_normalized TEXT
);
CREATE TABLE IF NOT EXISTS RM_place_event_years (
    rm_place_id INTEGER NOT NULL,
    event_year INTEGER NOT NULL,
    event_count INTEGER NOT NULL,
    PRIMARY KEY (rm_place_id, event_year)
);
CREATE VIEW IF NOT EXISTS FS_countries AS
    SELECT p.* FROM FS_places p JOIN FS_group_types g USING (type_id) WHERE g.group_id=26;
CREATE VIEW IF NOT EXISTS FS_states AS
    SELECT p.* FROM FS_places p JOIN FS_group_types g USING (type_id) WHERE g.group_id=27;
CREATE VIEW IF NOT EXISTS FS_counties AS
    SELECT p.* FROM FS_places p JOIN FS_group_types g USING (type_id) WHERE g.group_id=28;
CREATE VIEW IF NOT EXISTS FS_provinces AS SELECT * FROM FS_places WHERE type_id=323;
"""

PLACE_COLUMNS = (
    "fs_id",
    "fs_place_id",
    "full_name",
    "type",
    "type_id",
    "period",
    "url",
    "parent_fs_id",
)


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def label_key(name: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFD", name.casefold())
        if not unicodedata.combining(char)
    ).strip()


class PlaceCache:
    def __init__(self, path: Path, database: ReadOnlyDatabase, language: str, *, offline=False):
        self.path = path.expanduser().resolve()
        if (
            self.path.suffix.lower() not in {".sqlite", ".sqlite3", ".db"}
            or self.path == database.path
            or (self.path.exists() and self.path.samefile(database.path))
        ):
            raise ValueError("Für den Ortscache eine separate .sqlite-Datei angeben.")
        if offline and not self.path.is_file():
            raise ValueError(f"Der Ortscache fehlt: {self.path}")
        self.connection = sqlite3.connect(self.path, timeout=30)
        try:
            self.connection.row_factory = sqlite3.Row
            existing = self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if existing and "cache_metadata" not in {row[0] for row in existing}:
                raise ValueError(f"SQLite-Datei ist kein FamilySearch-Ortscache: {self.path}")
            self.connection.execute("PRAGMA foreign_keys=ON")
            self.connection.executescript(SCHEMA)
            self.connection.execute("PRAGMA journal_mode=WAL")
            expected = {"source": str(database.path), "language": language, "schema_version": "1"}
            with self.connection:
                for key, value in expected.items():
                    self.connection.execute(
                        "INSERT OR IGNORE INTO cache_metadata VALUES (?, ?)", (key, value)
                    )
                actual = dict(self.connection.execute("SELECT key,value FROM cache_metadata"))
                if any(actual.get(key) != value for key, value in expected.items()):
                    raise ValueError("Ortscache gehört zu einer anderen Datenbank oder Sprache.")
                for group, types in ((26, COUNTRY_TYPES), (27, STATE_TYPES), (28, COUNTY_TYPES)):
                    if not self.connection.execute(
                        "SELECT 1 FROM FS_group_types WHERE group_id=? LIMIT 1", (group,)
                    ).fetchone():
                        self.connection.executemany(
                            "INSERT INTO FS_group_types VALUES (?, ?)",
                            ((group, type_id) for type_id in types),
                        )
            self.hits = self.requests = 0
        except BaseException:
            self.connection.close()
            raise

    def close(self) -> None:
        self.connection.close()

    def snapshot(self, database: ReadOnlyDatabase, split) -> None:
        with database.connect() as source:
            source.execute("BEGIN")
            columns = [row["name"] for row in source.execute("PRAGMA table_info(PlaceTable)")]
            if not {"PlaceID", "Name", "Normalized", "PlaceType", "fsID"} <= set(columns):
                raise ValueError("Die RootsMagic-Datei enthält keine unterstützte PlaceTable.")
            places = list(source.execute("SELECT * FROM PlaceTable ORDER BY PlaceID"))
            years = []
            if source.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='EventTable'"
            ).fetchone():
                years = source.execute(
                    """SELECT PlaceID, CAST(substr(Date,4,4) AS INTEGER), count(*)
                       FROM EventTable WHERE PlaceID>0 AND substr(Date,1,3)='D.+'
                       AND substr(Date,4,4) GLOB '[0-9][0-9][0-9][0-9]'
                       AND CAST(substr(Date,4,4) AS INTEGER)>0 GROUP BY 1,2"""
                ).fetchall()
        years_by_place = {}
        for place_id, year, _ in years:
            years_by_place.setdefault(place_id, []).append(year)
        definitions = [quote_identifier(column) for column in columns]
        definitions[columns.index("PlaceID")] += " INTEGER PRIMARY KEY"
        definitions.extend(
            [
                "place_name TEXT",
                "state TEXT",
                "country TEXT",
                "county TEXT",
                "church TEXT",
                "components TEXT",
                "event_year_min INTEGER",
                "event_year_max INTEGER",
            ]
        )
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            self.connection.execute("DROP TABLE IF EXISTS RM_places")
            self.connection.execute(f"CREATE TABLE RM_places ({', '.join(definitions)})")
            placeholders = ",".join("?" for _ in definitions)
            records = []
            for place in places:
                parts, church, state, country, county = split(place["Name"] or "")
                event_years = years_by_place.get(place["PlaceID"], ())
                records.append(
                    (
                        *place,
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
            self.connection.executemany(f"INSERT INTO RM_places VALUES ({placeholders})", records)
            self.connection.execute("DELETE FROM RM_place_event_years")
            self.connection.executemany("INSERT INTO RM_place_event_years VALUES (?, ?, ?)", years)

    def save_places(self, places: list[dict]) -> None:
        columns = ", ".join(PLACE_COLUMNS)
        overwrite = ", ".join(
            f"{name}=coalesce(nullif(excluded.{name},''), FS_places.{name})"
            for name in PLACE_COLUMNS[1:]
            if name != "full_name"
        )
        overwrite += """, full_name=CASE
            WHEN length(coalesce(excluded.full_name,'')) >= length(coalesce(FS_places.full_name,''))
            THEN coalesce(excluded.full_name, FS_places.full_name) ELSE FS_places.full_name END"""
        self.connection.executemany(
            f"""INSERT INTO FS_places ({columns}) VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(fs_id) DO UPDATE SET {overwrite}""",
            ([place.get(column) for column in PLACE_COLUMNS] for place in places),
        )

    def search_result(self, name: str, group: int, *, count_hit: bool = True):
        query = self.connection.execute(
            "SELECT * FROM FS_queries WHERE name=? AND group_id=?", (name.casefold(), group)
        ).fetchone()
        if query is None:
            return None
        self.hits += count_hit
        hits = self.connection.execute(
            """SELECT p.*, h.score FROM FS_query_hits h JOIN FS_places p USING (fs_id)
               WHERE h.query_id=? ORDER BY h.position""",
            (query["query_id"],),
        )
        return [dict(row) for row in hits], bool(query["truncated"]), query["error"]

    def save_search(self, name, group, hits, ancestors, truncated, error=None) -> None:
        with self.connection:
            self.save_places(ancestors)
            self.save_places(hits)
            query_id = self.connection.execute(
                """INSERT INTO FS_queries (name,group_id,truncated,error) VALUES (?,?,?,?)
                   ON CONFLICT(name,group_id) DO UPDATE SET
                   truncated=excluded.truncated,error=excluded.error RETURNING query_id""",
                (name.casefold(), group, truncated, error),
            ).fetchone()[0]
            self.connection.execute("DELETE FROM FS_query_hits WHERE query_id=?", (query_id,))
            self.connection.executemany(
                "INSERT OR IGNORE INTO FS_query_hits VALUES (?,?,?,?)",
                ((query_id, hit["fs_id"], idx, hit.get("score")) for idx, hit in enumerate(hits)),
            )

    def record_match(self, row: dict) -> None:
        with self.connection:
            self.save_places(row["candidates"])
            ancestry = self.connection.execute(
                """WITH RECURSIVE chain(fs_id, depth) AS (
                       SELECT ?, 0
                       UNION ALL
                       SELECT p.parent_fs_id, c.depth+1 FROM chain c JOIN FS_places p USING(fs_id)
                       WHERE p.parent_fs_id IS NOT NULL AND c.depth<24
                   )
                   SELECT p.fs_id,p.type_id,p.full_name,c.depth FROM chain c
                   JOIN FS_places p USING(fs_id) ORDER BY c.depth""",
                (row["fs_id"],),
            ).fetchall()
            groups = {
                group: {
                    entry[0]
                    for entry in self.connection.execute(
                        "SELECT type_id FROM FS_group_types WHERE group_id=?", (group,)
                    )
                }
                for group in (26, 27, 28)
            }
            # Preserve the hierarchy in FS_places and mark explicit local county labels separately.
            stated_regions = {label_key(part) for part in row["name"].split(",")[1:]}
            country = state = province = county = None
            for fs_id, type_id, name, depth in ancestry:
                if type_id in groups[26]:
                    country = fs_id
                elif type_id == 323 and province is None:
                    province = fs_id
                elif type_id in groups[27] and state is None and type_id not in DISTRICT_TYPES:
                    state = fs_id
                elif (
                    type_id in groups[28]
                    and county is None
                    and (depth == 0 or label_key((name or "").split(",")[0]) in stated_regions)
                ):
                    county = fs_id
            self.connection.execute(
                """INSERT INTO FS_matches VALUES (?,?,?,?,?,?,?, ?,?)
                   ON CONFLICT(rm_place_id) DO UPDATE SET
                   fs_id=excluded.fs_id, fs_country_id=excluded.fs_country_id,
                   fs_state_id=excluded.fs_state_id, fs_province_id=excluded.fs_province_id,
                   fs_county_id=excluded.fs_county_id, status=excluded.status,
                   source_name=excluded.source_name, source_normalized=excluded.source_normalized""",
                (
                    row["place_id"],
                    row["fs_id"],
                    country,
                    state,
                    province,
                    county,
                    row["status"],
                    row["name"],
                    row.get("normalized"),
                ),
            )

    def needs_ancestry(self, fs_id: int) -> bool:
        return not self.connection.execute(
            """SELECT 1 FROM FS_places WHERE fs_id=? AND
               (parent_fs_id IS NOT NULL OR type_id IN (SELECT type_id FROM FS_group_types
                WHERE group_id=26))""",
            (fs_id,),
        ).fetchone()

    def save_type_group(self, group: int, type_ids: set[int]) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM FS_group_types WHERE group_id=?", (group,))
            self.connection.executemany(
                "INSERT INTO FS_group_types VALUES (?,?)", ((group, code) for code in type_ids)
            )
            self.connection.execute(
                "INSERT OR REPLACE INTO cache_metadata VALUES (?, 'downloaded')",
                (f"group_{group}",),
            )

    def has_type_group(self, group: int) -> bool:
        return (
            self.connection.execute(
                "SELECT 1 FROM cache_metadata WHERE key=?", (f"group_{group}",)
            ).fetchone()
            is not None
        )

    def admin_terms(self, column: str, limit: int) -> list[str]:
        if column not in {"country", "state", "county"}:
            raise ValueError(f"Unbekannte Verwaltungsebene: {column}")
        return [
            row[0]
            for row in self.connection.execute(
                f"""SELECT min({column}) FROM RM_places
                WHERE PlaceType=0 AND nullif({column},'') IS NOT NULL
                GROUP BY {column} COLLATE NOCASE ORDER BY count(*) DESC, 1 LIMIT ?""",
                (limit,),
            )
        ]

    def linked_places(self, place_id: int | None, limit: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """SELECT r.PlaceID, r.Name, r.Normalized, r.fsID FROM RM_places r
               LEFT JOIN FS_matches m ON m.rm_place_id=r.PlaceID
               WHERE r.PlaceType=0 AND r.fsID>0 AND (? IS NULL OR r.PlaceID=?)
                 AND (? IS NOT NULL OR m.fs_id IS NOT r.fsID)
               ORDER BY r.PlaceID LIMIT ?""",
            (place_id, place_id, place_id, limit),
        ).fetchall()
