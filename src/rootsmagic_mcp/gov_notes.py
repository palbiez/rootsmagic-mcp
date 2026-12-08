from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .database.connection import ReadOnlyDatabase, _rmnocase
from .gov import GovClient, GovError


GOV_NOTE = re.compile(r"^GOV:[ \t]*([A-Za-z0-9_]+)[ \t]*\r?$", re.MULTILINE)
# GOV Wohnplatz types, plus municipality, municipal city and administrative Ortsteil.
_PLACE_TYPES = {
    "8", "17", "18", "21", "24", "39", "40", "51", "54", "55", "64", "65", "66",
    "67", "68", "69", "87", "90", "102", "111", "118", "120", "121", "129",
    "139", "150", "158", "159", "181", "193", "229", "230", "231", "232", "233",
    "236", "238", "247", "261", "280",
}


def _check_type(client: GovClient, gov_id: str) -> dict:
    try:
        history = client.history(gov_id)
        if history["gov_id"] != gov_id:
            return {"status": "needs_review", "reason": "changed_gov_id"}
        codes = sorted({entry["value"] for entry in history["types"]})
        return {
            "status": "verified" if _PLACE_TYPES.intersection(codes) else "needs_review",
            "gov_type_codes": codes,
        }
    except GovError as exc:
        return {"status": "api_error", "reason": str(exc)}


def verify_note_candidates(report: Path, verified_report: Path) -> dict[str, int]:
    client = GovClient(request_interval=0.15)
    with report.open(encoding="utf-8") as file:
        rows = [json.loads(line) for line in file]
    with verified_report.open("x", encoding="utf-8", buffering=1) as output:
        with ThreadPoolExecutor(max_workers=8) as executor:
            checks = {}
            for row in rows:
                if row["status"] == "jurisdiction_candidate" and row.get("matched_memberships"):
                    marker = GOV_NOTE.fullmatch(row["proposed_note"])
                    if marker is not None and (gov_id := marker[1]) not in checks:
                        checks[gov_id] = executor.submit(_check_type, client, gov_id)
            for row in rows:
                if row["status"] == "jurisdiction_candidate" and row.get("matched_memberships"):
                    marker = GOV_NOTE.fullmatch(row["proposed_note"])
                    if marker is not None:
                        row["type_verification"] = checks[marker[1]].result()
                output.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"places": len(rows), "gov_ids_checked": len(checks)}


def _index_pages(image: bytes, root: int) -> set[int]:
    page_size = int.from_bytes(image[16:18], "big") or 65536
    pending = [root]
    pages = set()
    while pending:
        number = pending.pop()
        if number in pages:
            continue
        if number < 2 or number * page_size > len(image):
            raise RuntimeError("SQLite index page is outside the database image")
        pages.add(number)
        page = memoryview(image)[(number - 1) * page_size:number * page_size]
        if page[0] == 10:
            continue
        if page[0] != 2:
            raise RuntimeError("Unexpected SQLite index page type")
        pending.append(int.from_bytes(page[8:12], "big"))
        for cell in range(int.from_bytes(page[3:5], "big")):
            pointer = 12 + cell * 2
            start = int.from_bytes(page[pointer:pointer + 2], "big")
            pending.append(int.from_bytes(page[start:start + 4], "big"))
    return pages


def _note_write_baseline(connection: sqlite3.Connection) -> tuple:
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RuntimeError("RootsMagic structure check failed before updating place notes")
    integrity = connection.execute("PRAGMA integrity_check(10000)").fetchall()
    if integrity == [("ok",)]:
        return integrity, None, set()
    # RMNOCASE in the Python adapter is approximate. A database rebuilt by
    # RootsMagic itself can have a different index order that it considers valid.
    # Permit the note-only write only if we can show it preserves every index.
    for (message,) in integrity:
        match = re.fullmatch(r"row \d+ missing from index (.+)", message)
        if match is None or not connection.execute(
            "SELECT 1 FROM pragma_index_xinfo(?) WHERE key AND coll = 'RMNOCASE'", (match[1],)
        ).fetchone():
            raise RuntimeError(f"Unexpected RootsMagic integrity issue: {message}")
    if connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='trigger' AND tbl_name='PlaceTable'"
    ).fetchone():
        raise RuntimeError("PlaceTable triggers prevent verifying a note-only operation")
    if connection.execute("""
        SELECT 1 FROM pragma_index_list('PlaceTable') i JOIN pragma_index_xinfo(i.name) x
        WHERE i.partial OR (x.key AND (x.name = 'Note' OR x.cid = -2))
    """).fetchone():
        raise RuntimeError("PlaceTable has an index that can depend on the notes")
    image = connection.serialize()
    roots = {
        row[0] for row in connection.execute(
            "SELECT rootpage FROM sqlite_schema WHERE type='index' AND rootpage>0"
        )
    }
    return integrity, image, roots


def _verify_note_write(connection: sqlite3.Connection, baseline: tuple) -> None:
    expected, old_image, roots = baseline
    if connection.execute("PRAGMA integrity_check(10000)").fetchall() != expected:
        raise RuntimeError("RootsMagic integrity results changed after updating place notes")
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RuntimeError("RootsMagic structure check failed after updating place notes")
    if old_image is not None:
        new_image = connection.serialize()
        size = int.from_bytes(old_image[16:18], "big") or 65536
        for root in roots:
            before, after = _index_pages(old_image, root), _index_pages(new_image, root)
            if before != after or any(
                old_image[(page - 1) * size:page * size] != new_image[(page - 1) * size:page * size]
                for page in before
            ):
                raise RuntimeError("A RootsMagic index changed during a note-only write")


def apply_gov_notes(database: ReadOnlyDatabase, report: Path, backup: Path) -> dict[str, int]:
    """Apply the direct, unique jurisdiction matches from a complete batch report."""
    if backup.suffix.lower() != ".zip" or backup.exists():
        raise ValueError("Choose a new ZIP path for the database backup")
    entries = {}
    with report.open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            place_id = row["place_id"]
            if place_id in entries:
                raise ValueError(f"Duplicate place in report: {place_id}")
            entries[place_id] = row

    with closing(sqlite3.connect(database.path.as_uri() + "?mode=rw", uri=True)) as connection:
        connection.create_collation("RMNOCASE", _rmnocase)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute("""
                SELECT PlaceID, Name, Note FROM PlaceTable
                WHERE PlaceType = 0 AND TRIM(Name) <> ''
            """).fetchall()
            if entries.keys() != {place_id for place_id, _, _ in rows}:
                raise ValueError("The report does not cover the current primary place list")
            updates = []
            existing = 0
            for place_id, name, note in rows:
                row = entries[place_id]
                if row["place_name"] != name:
                    raise ValueError(f"Place label changed since review: {place_id}")
                if GOV_NOTE.search(note or ""):
                    existing += 1
                    continue
                if row["status"] != "jurisdiction_candidate" or not row.get("matched_memberships"):
                    continue
                if row.get("type_verification", {}).get("status") != "verified":
                    continue
                matching = [candidate for candidate in row["candidates"] if candidate["jurisdiction_match"]]
                if len(matching) != 1 or row["proposed_note"] != f"GOV: {matching[0]['gov_id']}":
                    raise ValueError(f"Inconsistent GOV proposal for place: {place_id}")
                proposed_note = row["proposed_note"]
                if not GOV_NOTE.fullmatch(proposed_note):
                    raise ValueError(f"Invalid GOV note for place: {place_id}")
                updated_note = f"{note}\n\n{proposed_note}" if note else proposed_note
                updates.append((updated_note, place_id))

            if updates:
                baseline = _note_write_baseline(connection)
                with TemporaryDirectory(dir=backup.parent) as directory:
                    snapshot = Path(directory) / database.path.name
                    with database.connect() as source, closing(sqlite3.connect(snapshot)) as target:
                        source.backup(target)
                    with ZipFile(backup, "x", ZIP_DEFLATED) as archive:
                        archive.write(snapshot, database.path.name)
                    with ZipFile(backup) as archive:
                        if archive.testzip() is not None:
                            raise RuntimeError("The backup ZIP could not be verified")
                connection.executemany("UPDATE PlaceTable SET Note = ? WHERE PlaceID = ?", updates)
                _verify_note_write(connection, baseline)
    return {
        "updated": len(updates), "existing": existing,
        "without_verified_match": len(rows) - len(updates) - existing,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply uniquely matched GOV notes to RootsMagic")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--verify-to", type=Path, help="Check GOV object types and save a new report")
    args = parser.parse_args()
    if args.verify_to is not None:
        print(json.dumps(verify_note_candidates(args.report, args.verify_to)))
        return
    if args.database is None or args.backup is None:
        parser.error("Applying notes requires --database and --backup")
    print(json.dumps(apply_gov_notes(ReadOnlyDatabase(args.database), args.report, args.backup)))


if __name__ == "__main__":
    main()
