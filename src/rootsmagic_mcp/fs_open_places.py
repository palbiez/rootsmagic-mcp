"""Resumable FamilySearch research in the separate legacy Places cache."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager, suppress
from dataclasses import dataclass
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode

from mcp.server.fastmcp import FastMCP

from .database.connection import ReadOnlyDatabase
from .fs_place_cache import COUNTY_TYPES, STATE_TYPES, PlaceCache
from .fs_place_names import search_name
from .fs_places import (
    CHURCH_GROUP, DISTRICT_NAME, SEARCH_URL, SETTLEMENT_GROUP,
    PlacesAPI, check_plan_header, describe_place, place_parts, region_keys, spelling_keys,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS FS_open_place_progress (
    input_hash TEXT NOT NULL, place_id INTEGER NOT NULL, original_name TEXT NOT NULL,
    kind TEXT NOT NULL, status TEXT NOT NULL, completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (input_hash, place_id)
);
CREATE TABLE IF NOT EXISTS FS_open_place_pages (
    id INTEGER PRIMARY KEY, criteria TEXT NOT NULL, start INTEGER NOT NULL,
    language TEXT NOT NULL, response_gzip BLOB NOT NULL,
    UNIQUE (criteria, start, language)
);
CREATE TABLE IF NOT EXISTS FS_open_place_queries (
    input_hash TEXT NOT NULL, place_id INTEGER NOT NULL,
    page_id INTEGER NOT NULL REFERENCES FS_open_place_pages(id),
    purpose TEXT NOT NULL,
    PRIMARY KEY (input_hash, place_id, page_id, purpose),
    FOREIGN KEY (input_hash, place_id)
      REFERENCES FS_open_place_progress(input_hash, place_id)
);
CREATE TABLE IF NOT EXISTS FS_open_place_candidates (
    input_hash TEXT NOT NULL, place_id INTEGER NOT NULL,
    fs_id INTEGER NOT NULL REFERENCES FS_places(fs_id),
    role TEXT NOT NULL CHECK (role IN ('candidate', 'geographic_context')),
    page_id INTEGER NOT NULL REFERENCES FS_open_place_pages(id),
    PRIMARY KEY (input_hash, place_id, fs_id),
    FOREIGN KEY (input_hash, place_id)
      REFERENCES FS_open_place_progress(input_hash, place_id)
);
CREATE TABLE IF NOT EXISTS FS_open_place_workers (
    input_hash TEXT PRIMARY KEY, state TEXT NOT NULL, error TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CHURCH = re.compile(r"\b(?:church|chapel|parish|kirche|pfarrei|gotteshaus|kapelle)\b", re.I)
CEMETERY = re.compile(r"\b(?:cemetery|graveyard|churchyard|burial ground|friedhof|kirchhof)\b", re.I)
COUNTY_AFFIX = re.compile(
    r"^(?:county(?: of)?|landkreis|kreis|bezirk|district(?: of)?|oberamt|bezirksamt)\s+"
    r"|\s+(?:county|district)$", re.I,
)
CHURCH_AFFIX = re.compile(
    r"^(?:church of|parish church of)\s+|\s+(?:church|parish|katholisch|evangelisch)$",
    re.I,
)
MODERN_PARTS = {"königreich württemberg": "Württemberg", "deutsches reich": "Deutschland",
                "german empire": "Germany"}
HISTORICAL_NAMES = {"prussia": "Preußen", "westphalia": "Westfalen",
                    "hesse-nassau": "Hessen-Nassau", "kingdom of württemberg": "Württemberg"}
HISTORICAL_REGIONS = {"preußen", "westfalen", "hessen-nassau", "württemberg"}
KNOWN_SPELLINGS = {"goeschweiller": "Göschweiler", "buhlerzell": "Bühlerzell",
                   "abtsgmund": "Abtsgmünd"}
PAGE_SIZE = 100
LANGUAGE = "de"


@dataclass(frozen=True)
class Query:
    parts: tuple[str, ...]
    label: str
    kind: str
    role: str = "candidate"
    group: int | None = None

    def criteria(self, parent: int | None) -> str:
        escaped = [re.sub(r'([\\\"*?])', r"\\\1", part) for part in self.parts]
        result = 'name:"' + ", ".join(escaped) + '"'
        if self.group is not None:
            result += f" +typeGroupId:{self.group}"
        if parent is not None:
            result += f" +parentId:{parent}~"
        return result


def plan_queries(name: str, normalized: str | None = None) -> tuple[str, list[Query]]:
    original, _ = place_parts(name)
    cleaned = search_name(name)
    parts = cleaned["parts"]
    if not original or not parts:
        return "unknown", []
    label = original[0]
    if CEMETERY.search(label):
        kind = "cemetery"
        queries = [Query(original, label, kind)]
    elif CHURCH.search(label) or cleaned["denomination"]:
        kind = "church"
        # A leading denomination, unlike a dedication, is not a building name.
        subject = label if " " in label else parts[0]
        queries = [Query(original, subject, kind, group=CHURCH_GROUP)]
    elif DISTRICT_NAME.search(label) or COUNTY_AFFIX.search(label):
        kind = "administrative"
        locality = COUNTY_AFFIX.sub("", label).strip()
        return kind, list(dict.fromkeys([
            Query(original, locality, kind, group=28),
            Query((locality, *original[1:]), locality, kind, group=28),
        ]))
    elif region_label(label).casefold() in HISTORICAL_REGIONS:
        variants = [original, tuple(region_label(p) for p in original)]
        return "historical_region", list(dict.fromkeys(
            Query(p, p[0], "historical_region", group=27) for p in variants
        ))
    else:
        kind = "locality"
        queries = []
    if kind in {"church", "cemetery"}:
        locality = parts if parts[0] != label else original[1:]
        if len(locality) >= 2:
            queries.append(Query(tuple(locality), locality[0], "locality", "geographic_context",
                                 SETTLEMENT_GROUP))
        return kind, queries
    variants = [parts, tuple(region_label(p) for p in parts)]
    if normalized and (alternate := search_name(normalized)["parts"]):
        variants.append(alternate)
    variants.append((KNOWN_SPELLINGS.get(parts[0].casefold(), parts[0]),
                     *(MODERN_PARTS.get(p.casefold(), region_label(p)) for p in parts[1:])))
    return kind, list(dict.fromkeys(Query(p, p[0], kind, group=SETTLEMENT_GROUP) for p in variants))


class OpenPlaceSearch:
    def __init__(self, source: Path, cache: Path, catalog: Path):
        self.source = source.resolve(strict=True)
        self.cache = cache.resolve(strict=True)
        self.catalog = catalog.resolve(strict=True)
        if self.cache.samefile(self.catalog) or self.cache.suffix.lower() != ".sqlite":
            raise ValueError("Der Schreibcache muss eine separate .sqlite-Datei sein.")
        data = self.source.read_bytes()
        self.fingerprint = sha256(data).hexdigest()
        lines = data.decode("utf-8-sig").splitlines()
        header = json.loads(lines[0])
        self.tree = ReadOnlyDatabase(header["source"])
        check_plan_header(lines[0], self.tree.path, str(self.source))
        self.rows = {}
        for line in lines[1:]:
            if not line.strip():
                continue
            row = json.loads(line)
            pid = row["place_id"]
            if type(pid) is not int or pid <= 0 or pid in self.rows or row["candidates"]:
                raise ValueError(f"Unerwarteter Datensatz für PlaceID {pid}.")
            self.rows[pid] = row
        self.lock_path = self.cache.with_suffix(".open-places.lock")
        self.country_ids = {}
        with ReadOnlyDatabase(self.catalog).connect() as db:
            for fs_id, name in db.execute(
                "SELECT fs_id,place_name FROM FS_places WHERE type_id=580 AND place_name=full_name"
            ):
                for key in region_keys(name):
                    self.country_ids.setdefault(key, set()).add(fs_id)
            historical = db.execute(
                "SELECT fs_id FROM FS_places WHERE type_id=362 AND full_name=?",
                ("Preußen, Deutschland",),
            ).fetchall()
            self.prussia_id = historical[0][0] if len(historical) == 1 else None

    def planned(self, place_id):
        row = self.rows[place_id]
        kind, queries = plan_queries(row["name"], row.get("normalized"))
        output = []
        for query in queries:
            parent = None
            for term in reversed(query.parts[1:]):
                matches = set().union(*(self.country_ids.get(key, ()) for key in region_keys(term)))
                if len(matches) == 1:
                    parent = next(iter(matches))
                    break
            if parent is None and len(query.parts) > 1 and region_label(query.parts[-1]).casefold() == "preußen":
                parent = self.prussia_id
            output.append((query, query.criteria(parent), parent))
        return kind, output

    @contextmanager
    def lock(self):
        with self.lock_path.open("a+b") as lock:
            if not lock.tell():
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            if os.name == "nt":
                import msvcrt
                acquire = lambda: msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                release = lambda: msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                acquire = lambda: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                release = lambda: fcntl.flock(lock, fcntl.LOCK_UN)
            try:
                acquire()
            except OSError:
                yield False
            else:
                try:
                    yield True
                finally:
                    lock.seek(0)
                    release()

    def status(self):
        counts = {}
        worker = None
        with ReadOnlyDatabase(self.cache).connect() as db:
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='FS_open_place_progress'").fetchone():
                counts = dict(db.execute(
                    "SELECT status,COUNT(*) FROM FS_open_place_progress WHERE input_hash=? GROUP BY status",
                    (self.fingerprint,),
                ))
                row = db.execute(
                    "SELECT state,error FROM FS_open_place_workers WHERE input_hash=?",
                    (self.fingerprint,),
                ).fetchone()
                worker = dict(row) if row else None
        pending = len(self.rows) - sum(counts.values())
        with self.lock() as available:
            active = not available
        if worker and worker["state"] == "running" and not active:
            worker = {"state": "interrupted", "error": None}
        return {"source_places": len(self.rows), "pending": pending, "counts": counts,
                "active": active, "worker": worker}

    def candidates(self, place_id):
        if place_id not in self.rows:
            raise ValueError(f"PlaceID {place_id} fehlt in der Eingabe.")
        with ReadOnlyDatabase(self.cache).connect() as db:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='FS_open_place_progress'").fetchone():
                return {"place_id": place_id, "status": "pending", "candidates": []}
            status = db.execute(
                "SELECT status FROM FS_open_place_progress WHERE input_hash=? AND place_id=?",
                (self.fingerprint, place_id),
            ).fetchone()
            records = db.execute("""
                SELECT c.role,p.fs_id,p.fs_place_id,p.full_name,p.type,p.period,p.url,q.criteria
                FROM FS_open_place_candidates c JOIN FS_places p USING(fs_id)
                JOIN FS_open_place_pages q ON q.id=c.page_id
                WHERE c.input_hash=? AND c.place_id=? ORDER BY c.role,p.full_name,p.fs_id
                """, (self.fingerprint, place_id))
            return {"place_id": place_id, "status": status[0] if status else "pending",
                    "candidates": [dict(row) for row in records]}


def keys_for_label(label, kind):
    if kind == "administrative":
        label = COUNTY_AFFIX.sub("", label).strip()
    if kind == "church":
        label = CHURCH_AFFIX.sub("", label).strip()
        label = re.sub(r"^st\.?\s+", "Saint ", label, flags=re.I)
    if kind == "historical_region":
        label = region_label(label)
    return spelling_keys(label)


def region_label(label):
    name = re.sub(r"^(?:provinz|province of)\s+", "", label, flags=re.I)
    return HISTORICAL_NAMES.get(name.casefold(), name)


def compatible(query, description, parent):
    parts, _ = place_parts(description["full_name"])
    if not parts or not keys_for_label(parts[0], query.kind) & keys_for_label(query.label, query.kind):
        return False
    if query.kind == "administrative" and description["type_id"] not in COUNTY_TYPES:
        return False
    if query.kind == "historical_region" and description["type_id"] not in STATE_TYPES:
        return False
    if query.kind == "cemetery" and not CEMETERY.search(description["type"] or ""):
        return False
    if query.kind == "church" and CEMETERY.search(description["type"] or ""):
        return False
    actual_regions = set().union(*(region_keys(region_label(p)) for p in parts[1:]))
    # A verified country restriction is not enough for a church in a different village.
    regions = query.parts[1:-1] if parent else query.parts[1:]
    if regions:
        return bool(actual_regions & region_keys(region_label(regions[0])))
    return not query.parts[1:] or parent is not None


def page(cache, api, criterion, start):
    db = cache.connection
    existing = db.execute(
        "SELECT id,response_gzip FROM FS_open_place_pages WHERE criteria=? AND start=? AND language=?",
        (criterion, start, LANGUAGE),
    ).fetchone()
    if existing:
        return existing[0], json.loads(gzip.decompress(existing[1]))
    params = urlencode({"q": criterion, "start": start, "count": PAGE_SIZE})
    try:
        result = api.request_places(
            f"{SEARCH_URL}?{params}", LANGUAGE, "application/x-gedcomx-atom+json",
        )
    except HTTPError as error:
        if error.code not in {400, 404}:
            raise
        result = {"rejected": error.code}
    encoded = gzip.compress(json.dumps(result, ensure_ascii=False).encode())
    with db:
        page_id = db.execute(
            "INSERT INTO FS_open_place_pages(criteria,start,language,response_gzip) VALUES (?,?,?,?)",
            (criterion, start, LANGUAGE, encoded),
        ).lastrowid
    return page_id, result


def process_place(search, cache, api, place_id):
    kind, queries = search.planned(place_id)
    candidates = {}
    queried = []
    catalog_places = {}
    successful = False
    for query, criterion, parent in queries:
        seen = set()
        start = 0
        while True:
            page_id, result = page(cache, api, criterion, start)
            queried.append((page_id, query.role))
            successful |= "rejected" not in result
            entries = result.get("entries", [])
            ids = {int(entry["id"]) for entry in entries}
            if not ids - seen:
                break
            seen.update(ids)
            for entry in entries:
                hit = int(entry["id"])
                bundle = {int(p["id"]): p for p in entry["content"]["gedcomx"]["places"]}
                desc = describe_place(bundle[hit])
                if not compatible(query, desc, parent):
                    continue
                # The query filter is authoritative for church group membership.
                if hit not in candidates or query.role == "candidate":
                    candidates[hit] = (query.role, page_id)
                for fs_id, place in bundle.items():
                    catalog_places[fs_id] = describe_place(place, stub=fs_id != hit)
            if not (result.get("links") or {}).get("next"):
                break
            start += len(entries)
    has_candidate = any(role == "candidate" for role, _ in candidates.values())
    status = ("candidates" if has_candidate else "context_only" if candidates else "no_results" if successful else
              "query_rejected" if queried else "no_search_name")
    key = (search.fingerprint, place_id)
    db = cache.connection
    with db:
        cache.save_places(list(catalog_places.values()))
        db.execute("""INSERT INTO FS_open_place_progress(input_hash,place_id,original_name,kind,status)
                      VALUES (?,?,?,?,?)""",
                   (*key, search.rows[place_id]["name"], kind, status))
        db.executemany("INSERT OR IGNORE INTO FS_open_place_queries VALUES (?,?,?,?)",
                       ((*key, page_id, role) for page_id, role in queried))
        db.executemany("INSERT INTO FS_open_place_candidates VALUES (?,?,?,?,?)",
                       ((*key, fs_id, role, page_id) for fs_id, (role, page_id) in candidates.items()))
    return status


def work(search, place_id):
    if place_id is not None and place_id not in search.rows:
        raise ValueError(f"PlaceID {place_id} fehlt in der Eingabe.")
    with search.lock() as available:
        if not available:
            return 0
        cache = PlaceCache(search.cache, search.tree, LANGUAGE)
        try:
            db = cache.connection
            db.executescript(SCHEMA)

            def state(value, error=None):
                with db:
                    db.execute("""
                        INSERT INTO FS_open_place_workers(input_hash,state,error) VALUES (?,?,?)
                        ON CONFLICT(input_hash) DO UPDATE SET state=excluded.state,error=excluded.error,
                          updated_at=CURRENT_TIMESTAMP
                        """, (search.fingerprint, value, error))

            state("running")
            existing = {row[0] for row in db.execute(
                "SELECT place_id FROM FS_open_place_progress WHERE input_hash=?", (search.fingerprint,),
            )}
            api = PlacesAPI()
            counts = Counter()
            try:
                for pid in (search.rows if place_id is None else [place_id]):
                    if pid not in existing:
                        counts[process_place(search, cache, api, pid)] += 1
            except Exception as error:
                state("failed", f"PlaceID {pid}: {error}")
                raise
            state("completed")
            print(json.dumps(dict(counts)), flush=True)
        finally:
            cache.close()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--place-id", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    search = OpenPlaceSearch(args.input, args.cache, args.catalog)
    if args.worker:
        return work(search, args.place_id)

    mcp = FastMCP("rootsmagic-place-search")

    @mcp.tool()
    def preview_open_place(place_id: int) -> dict:
        """Show the classification and FamilySearch queries for one input PlaceID."""
        kind, queries = search.planned(place_id)
        return {"place_id": place_id, "original_name": search.rows[place_id]["name"], "kind": kind,
                "queries": [{"criteria": criteria, "role": query.role, "parent_id": parent}
                            for query, criteria, parent in queries]}

    @mcp.tool()
    def start_open_place_search(place_id: int | None = None) -> dict:
        """Start or resume the serial background search. Omit place_id for all open entries."""
        if place_id is not None and place_id not in search.rows:
            raise ValueError(f"PlaceID {place_id} fehlt in der Eingabe.")
        status = search.status()
        if status["active"] or not status["pending"]:
            return status
        if place_id is not None and search.candidates(place_id)["status"] != "pending":
            return search.candidates(place_id)
        command = [sys.executable, "-m", "rootsmagic_mcp.fs_open_places",
                   "--input", str(search.source), "--cache", str(search.cache),
                   "--catalog", str(search.catalog), "--worker"]
        if place_id is not None:
            command.extend(["--place-id", str(place_id)])
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {
            "start_new_session": True,
        }
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, **options,
        )
        return {"started": True, "pid": process.pid, "pending_before_start": status["pending"]}

    @mcp.tool()
    def get_open_place_search_status() -> dict:
        """Report completed and remaining places. No API searches are made."""
        return search.status()

    @mcp.tool()
    def get_open_place_candidates(place_id: int) -> dict:
        """Read stored suggestions and identify geographical context separately."""
        return search.candidates(place_id)

    mcp.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
