"""Find FamilySearch place description IDs and apply a reviewed plan to RootsMagic."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .database.connection import ReadOnlyDatabase, _rmnocase

SEARCH_URL = "https://api.familysearch.org/platform/places/search"
TOKEN_URL = "https://ident.familysearch.org/cis-web/oauth2/v3/token"
PAGE_SIZE = 50
MISSING_ID = "(fsID IS NULL OR fsID = 0 OR fsID = '')"


class RejectedPlaceQuery(ValueError):
    """The Places endpoint declined a particular place name."""


class PlacesAPI:
    def __init__(self) -> None:
        self.client_id = os.getenv("FAMILYSEARCH_CLIENT_ID")
        self.token = os.getenv("FAMILYSEARCH_ACCESS_TOKEN")
        self.last_request = float("-inf")

    def request_json(self, request: Request) -> dict:
        for attempt in range(4):
            time.sleep(max(0, 0.5 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                with urlopen(request, timeout=30) as response:
                    return {} if response.status == 204 else json.load(response)
            except HTTPError as error:
                if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                    raise
                retry_after = error.headers.get("Retry-After")
                delay = 2**attempt
                if retry_after:
                    seconds = (
                        int(retry_after)
                        if retry_after.isdigit()
                        else (
                            parsedate_to_datetime(retry_after) - datetime.now(UTC)
                        ).total_seconds()
                    )
                    delay = max(delay, seconds)
                if delay > 120:
                    raise
                time.sleep(delay)
            except (URLError, TimeoutError):
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
        raise AssertionError("request attempts exhausted")

    def obtain_token(self) -> None:
        form = {"client_id": self.client_id, "grant_type": "unauthenticated_session"}
        if ip_address := os.getenv("FAMILYSEARCH_IP_ADDRESS"):
            form["ip_address"] = ip_address
        response = self.request_json(
            Request(
                TOKEN_URL,
                data=urlencode(form).encode(),
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
            )
        )
        self.token = response.get("access_token")
        if not self.token:
            raise ValueError("FamilySearch hat keinen Access Token geliefert.")

    def search(self, name: str, language: str) -> tuple[list[dict], bool]:
        escaped = re.sub(r'([\\"*?])', r"\\\1", name)
        query = urlencode({"q": f'name:"{escaped}"', "count": PAGE_SIZE})
        headers = {
            "Accept": "application/x-gedcomx-atom+json",
            "Accept-Language": language,
        }
        if self.client_id and not self.token:
            self.obtain_token()
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = self.request_json(Request(f"{SEARCH_URL}?{query}", headers=headers))
        except HTTPError as error:
            if error.code == 400:
                with error:
                    body = error.read(8192)
                if b"Unable to find place" in body:
                    raise RejectedPlaceQuery(
                        f"FamilySearch findet für {name!r} keinen Ort (HTTP 400)."
                    ) from error
            if error.code in {401, 403}:
                raise ValueError(
                    f"FamilySearch verweigert den Zugriff (HTTP {error.code}). "
                    "FAMILYSEARCH_ACCESS_TOKEN oder FAMILYSEARCH_CLIENT_ID prüfen."
                ) from error
            raise

        entries = response["entries"] if response else []
        candidates = []
        for entry in entries:
            for place in entry["content"]["gedcomx"]["places"]:
                fs_id = int(place["id"])
                if fs_id <= 0:
                    raise ValueError("FamilySearch hat eine ungültige Orts-ID geliefert.")
                display = place.get("display", {})
                candidates.append(
                    {
                        "fs_id": fs_id,
                        "full_name": display.get("fullName", ""),
                        "names": [item["value"] for item in place.get("names", [])],
                        "type": display.get("type"),
                        "period": place.get("temporalDescription", {}).get("formal"),
                        "score": entry.get("score"),
                        "url": f"https://www.familysearch.org/research/places/?placeId={fs_id}",
                    }
                )
        has_more = len(entries) >= PAGE_SIZE or bool(response.get("links", {}).get("next"))
        return candidates, has_more


def name_key(name: str) -> str:
    name = unicodedata.normalize("NFC", name)
    return ",".join(" ".join(part.split()).casefold() for part in name.split(","))


def find_match(api: PlacesAPI, row: sqlite3.Row, language: str) -> dict:
    name = row["Name"]
    normalized = (row["Normalized"] or "").strip()
    queries = [(name.strip(), language)]
    if normalized and name_key(normalized) != name_key(name):
        queries.append((normalized, "en"))
    local_names = {name_key(value) for value, _ in queries}
    candidates = {}
    exact_ids = set()
    has_more = False
    rejected_queries = []
    for query, query_language in queries:
        try:
            results, truncated = api.search(query, query_language)
        except RejectedPlaceQuery as error:
            rejected_queries.append(str(error))
            continue
        has_more |= truncated
        for result in results:
            fs_id = result["fs_id"]
            candidates.setdefault(fs_id, result)
            if local_names.intersection(map(name_key, [result["full_name"], *result["names"]])):
                exact_ids.add(fs_id)
                candidates[fs_id] = result

    selected = None
    if rejected_queries:
        status = "query_rejected"
    elif len(exact_ids) == 1:
        status = "exact"
        selected = next(iter(exact_ids))
    elif exact_ids:
        status = "ambiguous"
    elif candidates:
        status = "review"
    else:
        status = "no_results"
    return {
        "place_id": row["PlaceID"],
        "name": name,
        "normalized": row["Normalized"],
        "old_fs_id": row["fsID"],
        "status": status,
        "query_errors": rejected_queries,
        "result_limit_reached": has_more,
        "fs_id": selected,
        "candidates": sorted(candidates.values(), key=lambda item: item["fs_id"] not in exact_ids),
    }


def lock_plan(plan: BinaryIO) -> None:
    # The lock is released when the file is closed, including after an interrupted scan.
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(plan.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(plan.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def plan_header(source: Path) -> dict:
    return {"format": 1, "source": str(source)}


def resume_position(plan: BinaryIO, source: Path) -> tuple[int, int]:
    if json.loads(plan.readline()) != plan_header(source):
        raise ValueError(f"Plan gehört zu einer anderen Quelldatenbank: {plan.name}")
    last_id = count = 0
    # Track byte offsets so a partial final write can be removed without touching complete lines.
    while line := plan.readline():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            if line.endswith(b"\n"):
                raise
            plan.seek(-len(line), os.SEEK_CUR)
            plan.truncate()
            print("Unvollständige letzte Zeile entfernt. Der Ort wird erneut abgefragt.")
            break
        place_id = row["place_id"]
        if type(place_id) is not int or place_id <= last_id:
            raise ValueError("Für die Wiederaufnahme müssen die PlaceIDs im Plan aufsteigend sein.")
        last_id = place_id
        count += 1
    return last_id, count


def write_plan_line(plan: BinaryIO, row: dict) -> None:
    plan.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
    plan.flush()


def scan(database: ReadOnlyDatabase, args: argparse.Namespace) -> None:
    api = PlacesAPI()
    counts = Counter()
    with args.plan.open("r+b" if args.resume else "x+b") as plan:
        lock_plan(plan)
        after_place_id = args.after_place_id
        if args.resume:
            after_place_id, saved = resume_position(plan, database.path)
            print(f"{saved} Einträge im Prüfplan. Setze nach PlaceID {after_place_id} fort.")
            plan.seek(-1, os.SEEK_END)
            if plan.read(1) != b"\n":
                plan.write(b"\n")
        else:
            write_plan_line(plan, plan_header(database.path))
        rows = database.execute(
            f"""
            SELECT PlaceID, Name, Normalized, fsID FROM PlaceTable
            WHERE PlaceType = 0 AND TRIM(Name) <> '' AND {MISSING_ID} AND PlaceID > ?
            ORDER BY PlaceID LIMIT ?
            """,
            (after_place_id, args.limit),
        )
        for index, row in enumerate(rows, 1):
            try:
                result = find_match(api, row, args.language)
            except (OSError, ValueError, KeyError) as error:
                raise ValueError(
                    f"PlaceID {row['PlaceID']} ({row['Name']!r}): {error}. "
                    "Mit scan --resume an dieser Stelle fortsetzen."
                ) from error
            write_plan_line(plan, result)
            counts[result["status"]] += 1
            for error in result["query_errors"]:
                print(f"PlaceID {row['PlaceID']}: {error}", file=sys.stderr)
            if index % 100 == 0:
                print(f"{index}/{len(rows)} geprüft, letzte PlaceID {row['PlaceID']}.", flush=True)
    print(f"{len(rows)} geprüft. " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    if rows:
        print(f"Letzte PlaceID {rows[-1]['PlaceID']}.")


def read_plan(plan: Path, source: Path) -> list[dict]:
    with plan.open(encoding="utf-8-sig") as file:
        if json.loads(file.readline()) != plan_header(source):
            raise ValueError(f"Plan gehört zu einer anderen Quelldatenbank: {plan}")
        return [json.loads(line) for line in file if line.strip()]


def backup_database(database: ReadOnlyDatabase) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = database.path.with_name(f"{database.path.stem}.before-fs-places-{timestamp}.rmtree")
    with TemporaryDirectory(dir=backup.parent) as directory:
        snapshot = Path(directory) / "backup.rmtree"
        with database.connect() as source, closing(sqlite3.connect(snapshot)) as output:
            source.backup(output)
            output.execute("PRAGMA journal_mode=DELETE")
        os.link(snapshot, backup)
    return backup


def apply(database: ReadOnlyDatabase, plans: list[Path]) -> tuple[int, Path | None]:
    updates = {}
    for plan in plans:
        for row in read_plan(plan, database.path):
            fs_id = row["fs_id"]
            if fs_id is None:
                continue
            if (
                type(fs_id) is not int
                or fs_id <= 0
                or fs_id not in {candidate["fs_id"] for candidate in row["candidates"]}
            ):
                raise ValueError(f"Ungültige Kandidaten-ID für PlaceID {row['place_id']}.")
            place_id = row["place_id"]
            if place_id in updates:
                raise ValueError(
                    f"PlaceID {place_id} kommt mehrfach in den ausgewählten Plänen vor."
                )
            updates[place_id] = row
    if not updates:
        raise ValueError("Die Pläne enthalten keine ausgewählten FS-IDs.")

    uri = f"{database.path.as_uri()}?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as output, output:
        output.create_collation("RMNOCASE", _rmnocase)
        output.execute("BEGIN IMMEDIATE")
        pending = []
        for place_id, row in updates.items():
            current = output.execute(
                "SELECT Name, Normalized, fsID FROM PlaceTable WHERE PlaceID = ? AND PlaceType = 0",
                (place_id,),
            ).fetchone()
            name_and_normalized = (row["name"], row["normalized"])
            if current == (*name_and_normalized, row["fs_id"]):
                continue
            if current != (*name_and_normalized, row["old_fs_id"]):
                raise ValueError(f"PlaceID {place_id} hat sich seit der Suche geändert.")
            if current[2] not in (None, 0, ""):
                raise ValueError(f"PlaceID {place_id} hat bereits eine FS-ID.")
            pending.append((row["fs_id"], place_id))
        if not pending:
            return 0, None

        # A separate read connection saves the committed state while the write lock is held.
        backup = backup_database(database)
        output.executemany("UPDATE PlaceTable SET fsID = ? WHERE PlaceID = ?", pending)
        # RMNOCASE is approximate. quick_check checks structure without comparing index order.
        if output.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite quick_check fehlgeschlagen. Die Änderungen werden verworfen.")
    return len(pending), backup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser(
        "scan", help="Fehlende Orts-IDs suchen und JSONL-Prüfplan erzeugen."
    )
    search.add_argument("database", type=Path)
    search.add_argument("plan", type=Path)
    search.add_argument("--language", default="de")
    search.add_argument("--limit", type=int, default=-1, help="Maximale Anzahl zu prüfender Orte.")
    start = search.add_mutually_exclusive_group()
    start.add_argument(
        "--after-place-id", type=int, default=0, help="Nach dieser PlaceID fortsetzen."
    )
    start.add_argument("--resume", action="store_true", help="Vorhandenen Prüfplan fortsetzen.")
    write = commands.add_parser(
        "apply", help="Ausgewählte IDs nach Sicherung direkt in die .rmtree-Datei schreiben."
    )
    write.add_argument("database", type=Path)
    write.add_argument("plans", type=Path, nargs="+")
    args = parser.parse_args(argv)
    database = ReadOnlyDatabase(args.database)
    try:
        if args.command == "scan":
            scan(database, args)
        else:
            count, backup = apply(database, args.plans)
            if backup:
                print(f"{count} FS-IDs in {database.path} ergänzt.")
                print(f"Sicherung: {backup}")
            else:
                print("Die ausgewählten FS-IDs sind bereits eingetragen.")
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Abgebrochen.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
