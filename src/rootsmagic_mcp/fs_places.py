"""Find FamilySearch place description IDs and apply a reviewed plan to RootsMagic."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .database.connection import ReadOnlyDatabase, _rmnocase
from .fs_place_cache import PlaceCache

SEARCH_URL = "https://api.familysearch.org/platform/places/search"
DESCRIPTION_URL = "https://api.familysearch.org/platform/places/description/"
TYPE_GROUP_URL = "https://api.familysearch.org/platform/places/type-groups/"
TOKEN_URL = "https://ident.familysearch.org/cis-web/oauth2/v3/token"
PAGE_SIZE = 50
PLAN_FORMAT = 3
SETTLEMENT_GROUP = 8
MUNICIPAL_GROUP = 48
ADMINISTRATIVE_GROUP = 36
CHURCH_GROUP = 3
SETTLEMENT_TYPES = {2, 140, 171, 186, 201, 266, 270, 308, 376, 391, 520}
MISSING_ID = "(fsID IS NULL OR fsID = 0 OR fsID = '')"
RELIGIOUS_PREFIX = re.compile(
    r"^(?:(?:römisch[- ]|roman )?(katholisch|catholic)|"
    r"(evangelisch|lutherisch|lutheran|protestantisch|protestant))(?=\s|,|$)[\s,]*",
    re.IGNORECASE,
)
GERMAN_TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})
DISTRICT_NAME = re.compile(
    r"^(?:oberamt|bezirksamt|landkreis|kreis|bezirk|county|district)\s"
    r"|(?:kreis|\s(?:county|district))$",
    re.IGNORECASE,
)
FORMAL_DATE = re.compile(r"([+-]\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")
REGION_NAMES = {
    "germany": "deutschland",
    "united states of america": "united states",
    "vereinigte staaten von amerika": "united states",
    "vereinigte staaten": "united states",
    "vereinigtes königreich": "united kingdom",
    "österreich": "austria",
    "schweiz": "switzerland",
    "frankreich": "france",
}


class RejectedPlaceQuery(ValueError):
    """The Places endpoint declined a particular place name."""


class UncachedPlaceQuery(ValueError):
    """A search requested in offline mode is missing from the catalog."""


class PlacesAPI:
    def __init__(self) -> None:
        self.client_id = os.getenv("FAMILYSEARCH_CLIENT_ID")
        self.token = os.getenv("FAMILYSEARCH_ACCESS_TOKEN")
        self.last_request = float("-inf")
        self.cache: PlaceCache | None = None
        self.offline = False

    def request_json(self, request: Request) -> dict:
        for attempt in range(4):
            time.sleep(max(0, 0.5 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            try:
                with urlopen(request, timeout=30) as response:
                    if response.status == 204:
                        return {}
                    if response.headers.get("Content-Encoding", "").lower() == "gzip":
                        with gzip.GzipFile(fileobj=response) as decoded:
                            return json.load(decoded)
                    return json.load(response)
            except HTTPError as error:
                if error.code not in {408, 429, 500, 502, 503, 504} or attempt == 3:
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
            except (URLError, TimeoutError, ConnectionError, IncompleteRead, EOFError):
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

    def request_places(self, url: str, language: str, media_type: str) -> dict:
        headers = {"Accept": media_type, "Accept-Language": language, "Accept-Encoding": "gzip"}
        if self.client_id and not self.token:
            self.obtain_token()
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return self.request_json(Request(url, headers=headers))

    def search(self, name: str, language: str, group: int) -> tuple[list[dict], bool]:
        if self.cache is not None:
            cached = self.cache.search_result(name, group)
            if cached is not None:
                candidates, truncated, error = cached
                if error:
                    raise RejectedPlaceQuery(error)
                return candidates, truncated
            if self.offline:
                raise UncachedPlaceQuery(f"{name!r}, FamilySearch-Gruppe {group}")
            self.cache.requests += 1
        escaped = re.sub(r'([\\"*?])', r"\\\1", name)
        criteria = f'name:"{escaped}" +typeGroupId:{group}'
        if group == SETTLEMENT_GROUP:
            criteria += " -typeId:221 -typeId:312"
        query = urlencode({"q": criteria, "count": PAGE_SIZE})
        try:
            response = self.request_places(
                f"{SEARCH_URL}?{query}", language, "application/x-gedcomx-atom+json"
            )
        except HTTPError as error:
            if error.code == 400:
                with error:
                    body = error.read(8192)
                if b"Unable to find place" in body:
                    message = f"FamilySearch findet für {name!r} keinen Ort (HTTP 400)."
                    if self.cache is not None:
                        self.cache.save_search(name, group, [], [], False, error=message)
                    raise RejectedPlaceQuery(message) from error
            if error.code in {401, 403}:
                raise ValueError(
                    f"FamilySearch verweigert den Zugriff (HTTP {error.code}). "
                    "FAMILYSEARCH_ACCESS_TOKEN oder FAMILYSEARCH_CLIENT_ID prüfen."
                ) from error
            raise

        entries = response["entries"] if response else []
        candidates = []
        ancestors = []
        for entry in entries:
            hit_id = str(entry["id"])
            places = entry["content"]["gedcomx"]["places"]
            place = next(
                (place for place in places if str(place["id"]) == hit_id),
                None,
            )
            if place is None or not hit_id.isdecimal() or int(hit_id) <= 0:
                raise ValueError(
                    "FamilySearch hat keine gültige Ortsbeschreibung zum Treffer geliefert."
                )
            candidate = describe_place(place)
            if not candidate["full_name"]:
                continue
            if group == SETTLEMENT_GROUP and candidate["type_id"] not in SETTLEMENT_TYPES:
                continue
            candidates.append({**candidate, "score": entry.get("score")})
            if self.cache is not None:
                ancestors.extend(
                    describe_place(item, stub=True) for item in places if item is not place
                )
        has_more = len(entries) >= PAGE_SIZE or bool(response.get("links", {}).get("next"))
        if self.cache is not None:
            self.cache.save_search(name, group, candidates, ancestors, has_more)
            cached = self.cache.search_result(name, group, count_hit=False)
            assert cached is not None
            candidates = cached[0]
        return candidates, has_more

    def description(self, fs_id: int, language: str) -> dict:
        if self.offline:
            raise UncachedPlaceQuery(f"FamilySearch-Ortsbeschreibung {fs_id}")
        response = self.request_places(
            f"{DESCRIPTION_URL}{fs_id}", language, "application/x-gedcomx-v1+json"
        )
        for place in response.get("places", []):
            if str(place.get("id")) == str(fs_id) and place.get("display", {}).get("fullName"):
                result = describe_place(place)
                if self.cache is not None:
                    with self.cache.connection:
                        self.cache.save_places(
                            [
                                describe_place(item, stub=item is not place)
                                for item in response["places"]
                            ]
                        )
                return result
        raise ValueError(f"FamilySearch hat keine Ortsbeschreibung für FS-ID {fs_id} geliefert.")


def describe_place(place: dict, *, stub: bool = False) -> dict:
    fs_id = int(place["id"])
    display = place.get("display", {})
    type_code = (place.get("type") or "").rsplit("/", 1)[-1]
    primary = place.get("identifiers", {}).get("http://gedcomx.org/Primary", [])
    parent = str(place.get("jurisdiction", {}).get("resourceId", ""))
    identifiers = {
        int(match[1])
        for uri in primary
        if (match := re.search(r"/platform/places/([1-9]\d*)$", uri))
    }
    return {
        "fs_id": fs_id,
        "fs_place_id": next(iter(identifiers)) if len(identifiers) == 1 else None,
        "full_name": display.get("fullName")
        or (
            next((name["value"] for name in place.get("names", []) if name.get("value")), "")
            if stub
            else ""
        ),
        "type": display.get("type"),
        "type_id": int(type_code) if type_code.isdecimal() else None,
        "period": place.get("temporalDescription", {}).get("formal"),
        "parent_fs_id": int(parent) if parent.isdecimal() and int(parent) > 0 else None,
        "url": f"https://www.familysearch.org/research/places/?placeId={fs_id}",
    }


def place_parts(name: str) -> tuple[tuple[str, ...], str | None]:
    name = unicodedata.normalize("NFC", name.strip())
    denomination = None
    if prefix := RELIGIOUS_PREFIX.match(name):
        denomination = "catholic" if prefix[1] else "protestant"
        name = name[prefix.end() :]
    return tuple(part for term in name.split(",") if (part := " ".join(term.split()))), denomination


def spelling_keys(name: str) -> set[str]:
    key = unicodedata.normalize("NFC", name.casefold())
    plain = "".join(
        char for char in unicodedata.normalize("NFD", key) if not unicodedata.combining(char)
    )
    return {plain, key.translate(GERMAN_TRANSLITERATION)}


def region_keys(name: str) -> set[str]:
    keys = spelling_keys(name)
    if alias := REGION_NAMES.get(name.casefold()):
        keys.update(spelling_keys(alias))
    return keys


def hierarchy_match(expected: tuple[str, ...], actual: tuple[str, ...]) -> bool:
    if not actual or not spelling_keys(expected[0]) & spelling_keys(actual[0]):
        return False
    if len(expected) == 1:
        return len(actual) == 1
    remaining = iter(actual[1:])
    for part in expected[1:]:
        keys = region_keys(part)
        if not any(keys & region_keys(parent) for parent in remaining):
            return False
    return True


def settlement_parts(parts: tuple[str, ...]) -> tuple[str, ...]:
    if len(parts) < 2:
        return parts
    name = re.sub(r"\s+Gemeindefreies Gebiet$", "", parts[0], flags=re.IGNORECASE)
    if not spelling_keys(name) & spelling_keys(parts[1]):
        name = parts[0]
    parents = tuple(part for part in parts[1:] if not spelling_keys(name) & spelling_keys(part))
    context = tuple(part for part in parents if not DISTRICT_NAME.search(part))
    return (name, *(context or parents))


def snapshot_parts(name: str) -> tuple:
    parts, church = place_parts(name)
    if len(parts) < 2:
        return parts, church, None, None, None
    country = parts[-1]
    middle = parts[1:-1]
    state = next((part for part in reversed(middle) if not DISTRICT_NAME.search(part)), None)
    county = next((part for part in middle if DISTRICT_NAME.search(part)), None)
    if not county and len(middle) >= 2:
        county = middle[0]
    return parts, church, state, country, county


def period_rank(period: str | None) -> tuple | None:
    if not period or period.count("/") != 1:
        return None
    start, end = period.split("/")
    if not start and not end:
        return None
    bounds = []
    for bound in (start, end):
        if not bound:
            bounds.append(())
            continue
        match = FORMAL_DATE.fullmatch(bound)
        if not match:
            return None
        bounds.append(tuple(int(part or 0) for part in match.groups()))
    first, last = bounds
    return (not end, last, first)


def newest_description(candidates: list[dict]) -> dict | None:
    if len(candidates) == 1:
        return candidates[0]
    place_ids = {candidate.get("fs_place_id") for candidate in candidates}
    if len(place_ids) != 1 or None in place_ids:
        return None
    ranks = [period_rank(candidate.get("period")) for candidate in candidates]
    if any(rank is None for rank in ranks):
        return None
    newest = max(ranks)
    return candidates[ranks.index(newest)] if ranks.count(newest) == 1 else None


def locality_spellings(database: ReadOnlyDatabase) -> dict[str, set[str]]:
    spellings = defaultdict(set)
    for row in database.execute("SELECT Name, Normalized FROM PlaceTable WHERE PlaceType = 0"):
        for value in row:
            parts, _ = place_parts(value or "")
            if parts:
                for key in spelling_keys(parts[0]):
                    spellings[key].add(parts[0])
    return spellings


def find_match(
    api: PlacesAPI,
    row: sqlite3.Row,
    language: str,
    spellings: dict[str, set[str]],
    preferred_fs_id: int | None = None,
) -> dict:
    name = row["Name"]
    parts, denomination = place_parts(name)
    normalized, normalized_denomination = place_parts(row["Normalized"] or "")
    denomination = denomination or normalized_denomination
    expected = parts
    if (
        len(parts) == 1
        and len(normalized) > 1
        and spelling_keys(parts[0]) & spelling_keys(normalized[0])
    ):
        expected = (parts[0], *normalized[1:])
    settlement = settlement_parts(expected)
    queries = []
    if not preferred_fs_id and settlement and any(char.isalpha() for char in settlement[0]):
        locality = settlement[0]
        variants = set().union(*(spellings.get(key, set()) for key in spelling_keys(locality)))
        queries = list(
            {query.casefold(): query for query in [*sorted(variants), locality]}.values()
        )

    groups = [SETTLEMENT_GROUP]
    if denomination:
        groups.append(CHURCH_GROUP)
    groups.extend((MUNICIPAL_GROUP, ADMINISTRATIVE_GROUP))
    candidates: dict[int, dict] = {}
    has_more = False
    selected_group = None
    rejected_queries = []
    uncached_queries = []
    for group in groups if queries else ():
        for query in queries:
            try:
                results, truncated = api.search(query, language, group)
            except RejectedPlaceQuery as error:
                rejected_queries.append(str(error))
                continue
            except UncachedPlaceQuery as error:
                uncached_queries.append(str(error))
                continue
            has_more |= truncated
            for result in results:
                actual, actual_denomination = place_parts(result["full_name"] or "")
                if group == CHURCH_GROUP and actual_denomination != denomination:
                    continue
                context = settlement if group == SETTLEMENT_GROUP else expected
                if not hierarchy_match(context, actual):
                    continue
                if group in (MUNICIPAL_GROUP, ADMINISTRATIVE_GROUP) and len(context) != len(actual):
                    continue
                candidates[result["fs_id"]] = result
        if candidates:
            selected_group = group
            break

    selected = None
    winner = newest_description(list(candidates.values()))
    if preferred_fs_id:
        status = "manual"
        selected = preferred_fs_id
        candidates[selected] = api.description(selected, language)
    elif uncached_queries:
        status = "cache_missing"
    elif candidates and winner is None:
        status = "ambiguous"
    elif (
        winner
        and selected_group == SETTLEMENT_GROUP
        and not denomination
        and not rejected_queries
        and (
            not has_more
            or (
                len(settlement) > 1
                and winner.get("fs_place_id")
                and (rank := period_rank(winner.get("period")))
                and rank[0]
            )
        )
    ):
        status = "exact"
        selected = winner["fs_id"]
    elif candidates:
        status = "review"
    elif rejected_queries:
        status = "query_rejected"
    else:
        status = "no_results"
    return {
        "place_id": row["PlaceID"],
        "name": name,
        "normalized": row["Normalized"],
        "old_fs_id": row["fsID"],
        "status": status,
        "type_group_id": selected_group,
        "search_names": queries,
        "query_errors": rejected_queries,
        "uncached_queries": uncached_queries,
        "result_limit_reached": has_more,
        "fs_id": selected,
        "candidates": sorted(candidates.values(), key=lambda candidate: candidate is not winner),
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
    return {"format": PLAN_FORMAT, "source": str(source)}


def check_plan_header(line: str | bytes, source: Path, filename: str) -> dict:
    if isinstance(line, bytes):
        line = line.decode("utf-8-sig")
    if line.lstrip().startswith("["):
        raise ValueError(f"Der Prüfplan muss eine JSONL-Datei sein: {filename}")
    header = json.loads(line)
    if not isinstance(header, dict) or header.get("format") != PLAN_FORMAT:
        raise ValueError(
            f"Prüfplan mit alter Suchlogik: {filename}. Mit scan einen neuen Prüfplan erstellen."
        )
    if header.get("source") != str(source):
        raise ValueError(f"Plan gehört zu einer anderen Quelldatenbank: {filename}")
    return header


def resume_position(plan: BinaryIO, cache: PlaceCache | None = None) -> tuple[int, int]:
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
        if cache is not None:
            cache.record_match(row)
    return last_id, count


def write_plan_line(plan: BinaryIO, row: dict) -> None:
    plan.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
    plan.flush()


def print_cache_stats(cache: PlaceCache) -> None:
    print(f"SQLite-Cache: {cache.hits} wiederverwendete Suchen, {cache.requests} API-Suchen.")


def cache_admin(cache: PlaceCache, args: argparse.Namespace) -> None:
    api = PlacesAPI()
    api.cache = cache
    for group, column in ((26, "country"), (27, "state"), (28, "county")):
        if not cache.has_type_group(group):
            definition = api.request_places(
                f"{TYPE_GROUP_URL}{group}", args.language, "application/json"
            )
            type_ids = {int(item["id"]) for item in definition["elements"]}
            if not type_ids or str(definition.get("id")) != str(group):
                raise ValueError(f"FamilySearch hat Typgruppe {group} nicht geliefert.")
            cache.save_type_group(group, type_ids)
        names = cache.admin_terms(column, args.limit)
        print(f"Gruppe {group}: {len(names)} Namen aus RootsMagic.", flush=True)
        for name in names:
            try:
                api.search(name, args.language, group)
            except RejectedPlaceQuery:
                continue
            except OSError as error:
                raise ValueError(f"Gruppe {group}, Name {name!r}: {error}") from error
    print_cache_stats(cache)


def cache_linked(cache: PlaceCache, args: argparse.Namespace) -> None:
    api = PlacesAPI()
    api.cache = cache
    rows = cache.linked_places(args.place_id, args.limit)
    for row in rows:
        fs_id = row["fsID"]
        if cache.needs_ancestry(fs_id):
            try:
                api.description(fs_id, args.language)
            except (OSError, ValueError, KeyError) as error:
                raise ValueError(f"PlaceID {row['PlaceID']}, FS-ID {fs_id}: {error}") from error
        cache.record_match(
            {
                "place_id": row["PlaceID"],
                "fs_id": fs_id,
                "status": "linked",
                "name": row["Name"],
                "normalized": row["Normalized"],
                "candidates": [],
            }
        )
    print(f"{len(rows)} bestehende Ortsverknüpfungen im Cache erfasst.")


def scan(
    database: ReadOnlyDatabase, args: argparse.Namespace, cache: PlaceCache | None = None
) -> None:
    spellings = locality_spellings(database)
    api = PlacesAPI()
    api.cache = cache
    api.offline = args.offline
    counts = Counter()
    confirmed = {}
    if args.confirmed_plan:
        confirmed = confirmed_places(read_plan(args.confirmed_plan, database.path))
    with args.plan.open("r+b" if args.resume else "x+b") as plan:
        lock_plan(plan)
        after_place_id = args.after_place_id
        if args.resume:
            header = check_plan_header(plan.readline(), database.path, plan.name)
            stored = confirmed_places(header.get("confirmed_places", []))
            if args.confirmed_plan and confirmed != stored:
                raise ValueError(
                    "Die bestätigten Zuordnungen unterscheiden sich vom laufenden Plan."
                )
            confirmed = stored
            after_place_id, saved = resume_position(plan, cache)
            print(f"{saved} Einträge im Prüfplan. Setze nach PlaceID {after_place_id} fort.")
            plan.seek(-1, os.SEEK_END)
            if plan.read(1) != b"\n":
                plan.write(b"\n")
        else:
            header = plan_header(database.path)
            if confirmed:
                header["confirmed_places"] = list(confirmed.values())
            write_plan_line(plan, header)
        if cache is not None and not args.offline:
            for result in confirmed.values():
                fs_id = result["fs_id"]
                if cache.needs_ancestry(fs_id):
                    api.description(fs_id, args.language)
                cache.record_match(result)
        rows = database.execute(
            f"""
            SELECT PlaceID, Name, Normalized, fsID FROM PlaceTable
            WHERE PlaceType = 0 AND TRIM(Name) <> '' AND {MISSING_ID} AND PlaceID > ?
              AND (? IS NULL OR PlaceID = ?)
            ORDER BY PlaceID LIMIT ?
            """,
            (after_place_id, args.place_id, args.place_id, args.limit),
        )
        for index, row in enumerate(rows, 1):
            try:
                result = confirmed.get(row["PlaceID"])
                if result is None:
                    result = find_match(api, row, args.language, spellings, args.fs_id)
                elif (row["Name"], row["Normalized"], row["fsID"]) != (
                    result["name"],
                    result["normalized"],
                    result["old_fs_id"],
                ):
                    raise ValueError("Ortsdaten haben sich seit der manuellen Bestätigung geändert")
            except (OSError, ValueError, KeyError) as error:
                raise ValueError(
                    f"PlaceID {row['PlaceID']} ({row['Name']!r}): {error}. "
                    "Mit scan --resume an dieser Stelle fortsetzen."
                ) from error
            write_plan_line(plan, result)
            if cache is not None:
                cache.record_match(result)
            counts[result["status"]] += 1
            for error in result["query_errors"]:
                print(f"PlaceID {row['PlaceID']}: {error}", file=sys.stderr)
            if index % 100 == 0:
                print(f"{index}/{len(rows)} geprüft, letzte PlaceID {row['PlaceID']}.", flush=True)
                if cache is not None:
                    print_cache_stats(cache)
    print(f"{len(rows)} geprüft. " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    if rows:
        print(f"Letzte PlaceID {rows[-1]['PlaceID']}.")
    if cache is not None:
        print_cache_stats(cache)


def read_plan(plan: Path, source: Path) -> list[dict]:
    with plan.open(encoding="utf-8-sig") as file:
        check_plan_header(file.readline(), source, str(plan))
        return [json.loads(line) for line in file if line.strip()]


def selected_id(row: dict) -> int | None:
    fs_id = row["fs_id"]
    if fs_id is not None and (
        type(fs_id) is not int
        or fs_id <= 0
        or fs_id not in {candidate["fs_id"] for candidate in row["candidates"]}
    ):
        raise ValueError(f"Ungültige Kandidaten-ID für PlaceID {row['place_id']}.")
    return fs_id


def confirmed_places(rows: list[dict]) -> dict[int, dict]:
    confirmed = {}
    for row in rows:
        place_id = row["place_id"]
        if row["status"] != "manual" or selected_id(row) is None:
            raise ValueError(f"PlaceID {place_id} hat keine ausdrückliche manuelle Auswahl.")
        if place_id in confirmed:
            raise ValueError(f"PlaceID {place_id} kommt im bestätigten Plan mehrfach vor.")
        confirmed[place_id] = row
    return confirmed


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
            fs_id = selected_id(row)
            if fs_id is None:
                continue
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
    start.add_argument("--place-id", type=int, help="Nur diese RootsMagic-PlaceID prüfen.")
    search.add_argument("--fs-id", type=int, help="Für --place-id eine geprüfte FS-ID auswählen.")
    search.add_argument(
        "--confirmed-plan", type=Path, help="Manuell bestätigte Zuordnungen in den Scan übernehmen."
    )
    search.add_argument("--cache", type=Path, help="Separater, persistenter SQLite-Ortscache.")
    search.add_argument(
        "--offline", action="store_true", help="Nur Ergebnisse aus --cache verwenden."
    )
    admin = commands.add_parser(
        "cache-admin",
        help="Länder, Staaten/Provinzen und Kreise aus RootsMagic im Cache vorbereiten.",
    )
    admin.add_argument("database", type=Path)
    admin.add_argument("cache", type=Path)
    admin.add_argument("--language", default="de")
    admin.add_argument("--limit", type=int, default=-1, help="Maximale Namen je Typgruppe.")
    linked = commands.add_parser(
        "cache-linked", help="Hierarchien bereits eingetragener FS-IDs in den Cache übernehmen."
    )
    linked.add_argument("database", type=Path)
    linked.add_argument("cache", type=Path)
    linked.add_argument("--language", default="de")
    linked.add_argument("--place-id", type=int)
    linked.add_argument("--limit", type=int, default=-1)
    write = commands.add_parser(
        "apply", help="Ausgewählte IDs nach Sicherung direkt in die .rmtree-Datei schreiben."
    )
    write.add_argument("database", type=Path)
    write.add_argument("plans", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if (
        args.command == "scan"
        and args.fs_id is not None
        and (args.fs_id <= 0 or args.place_id is None or args.place_id <= 0)
    ):
        parser.error("--fs-id erfordert eine positive --place-id und FS-ID.")
    if args.command == "scan" and args.fs_id is not None and args.confirmed_plan:
        parser.error("--fs-id und --confirmed-plan bitte getrennt verwenden.")
    if args.command == "scan" and args.offline and (not args.cache or args.fs_id):
        parser.error("--offline erfordert --cache und kann keine neue FS-ID direkt nachschlagen.")
    database = ReadOnlyDatabase(args.database)
    try:
        if args.command in {"scan", "cache-admin", "cache-linked"} and args.cache:
            offline = args.command == "scan" and args.offline
            with closing(PlaceCache(args.cache, database, args.language, offline=offline)) as cache:
                cache.snapshot(database, snapshot_parts)
                if args.command == "cache-admin":
                    cache_admin(cache, args)
                elif args.command == "cache-linked":
                    cache_linked(cache, args)
                else:
                    scan(database, args, cache)
        elif args.command == "scan":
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
