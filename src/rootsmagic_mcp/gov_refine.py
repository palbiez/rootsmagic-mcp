from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import re
import threading
import time
import unicodedata
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .database.connection import ReadOnlyDatabase
from .gov import GOV_RECORD, GovClient, GovError
from .gov_notes import GOV_NOTE, _PLACE_TYPES
from .gov_review import _active, _event_info, _quicktext


_ALIASES = {
    "alemagne": "Deutschland", "allemagne": "Deutschland", "alemanha": "Deutschland",
    "germany": "Deutschland", "deutschland": "Deutschland",
    "baden wurttemberg": "Baden-Württemberg", "baden wuerttemberg": "Baden-Württemberg",
    "wurttemberg": "Württemberg", "wuerttemberg": "Württemberg", "wrtt": "Württemberg",
    "wuertt": "Württemberg", "bavaria": "Bayern", "baviere": "Bayern",
    "angleterre": "England", "engl": "England", "pays de galles": "Wales",
    "ecosse": "Scotland", "schottland": "Scotland", "irlande": "Ireland",
    "united states of america": "United States", "usa": "United States",
    "etats unis": "United States", "vereinigte staaten": "United States",
    "switzerland": "Schweiz", "suisse": "Schweiz",
    "holy roman empire": "Heiliges Römisches Reich", "german empire": "Deutsches Reich",
    "chann isles": "Channel Islands", "channel isles": "Channel Islands",
}
_SETTLEMENT_TYPES = (_PLACE_TYPES - {"8", "17", "21", "102", "111", "118"}) | {
    "14", "93", "95", "233", "262",
}
_BROAD_KEYS = {
    "deutschland", "baden wurttemberg", "wurttemberg", "baden", "bayern", "prussia", "preussen",
    "deutsches reich", "heiliges romisches reich", "england", "united kingdom", "great britain",
    "scotland", "wales", "ireland", "france", "schweiz", "united states", "british colonial america",
    "british america", "colonial america", "channel islands",
}
_COUNTRY_WINDOWS = {
    "deutschland": (5.8, 15.1, 47.15, 55.2), "baden wurttemberg": (7.4, 10.6, 47.4, 50.0),
    "baden": (7.4, 10.6, 47.4, 50.0), "wurttemberg": (7.4, 10.6, 47.4, 50.0),
    "bayern": (8.9, 13.9, 47.15, 50.6),
    "england": (-6.5, 2.1, 49.8, 56.0), "wales": (-5.8, -2.55, 51.3, 53.55),
    "scotland": (-8.8, -0.5, 54.45, 61.0), "ireland": (-10.9, -5.3, 51.3, 55.6),
    "united kingdom": (-8.9, 2.2, 49.7, 61.0), "great britain": (-8.9, 2.2, 49.7, 61.0),
    "united states": (-171.0, -65.0, 18.5, 72.0), "british colonial america": (-100.0, -65.0, 24.0, 49.5),
    "british america": (-100.0, -50.0, 24.0, 60.0), "colonial america": (-100.0, -65.0, 24.0, 49.5),
    "france": (-5.4, 8.5, 41.0, 51.2), "schweiz": (5.8, 10.6, 45.7, 48.0),
    "channel islands": (-3.0, -1.7, 48.9, 50.0),
}


def _key(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in decomposed if not unicodedata.combining(c))))


def _normalize_component(value: str) -> str:
    value = " ".join(value.strip(" .;").split())
    return _ALIASES.get(_key(value), value)


def _components(name: str) -> list[str]:
    return [token for item in name.split(",") if (token := _normalize_component(item))]


def _place_key(name: str) -> str:
    return re.sub(r"\b(?:universitatsstadt|kreisstadt|landeshauptstadt|stadtgemeinde)\b", "", _key(name)).strip()


def _parts_lookup(value: str) -> list[str]:
    cleaned = re.sub(r"^(?:Oberamt|Landkreis|Kreis|County of)\s+|^Oa\.\s+|\s+County$", "", value, flags=re.I)
    return [value, cleaned] if cleaned and cleaned != value else [value]


def _locality_forms(value: str) -> list[str]:
    variants = [value]
    if saint := re.match(r"^(?:St\.?|Saint|Sankt)\s+(.+)$", value, re.I):
        variants.extend(f"{prefix} {saint[1]}" for prefix in ("St.", "Saint", "Sankt"))
    if "-" in value:
        variants.append(value.replace("-", " "))
    if " upon " in value.casefold() or " on " in value.casefold():
        variants.append(value.replace(" ", "-"))
    if prefix := re.match(r"^(Ober|Unter|Nieder|Klein|Groß)[ -]+(.+)$", value, re.I):
        variants.append(prefix[1] + prefix[2])
    return list(dict.fromkeys(variants))


def _lookup(client: GovClient, name: str, kind: str) -> dict:
    try:
        params = {"placename": name}
        if kind == "settlement":
            params["types"] = ",".join(sorted(_SETTLEMENT_TYPES, key=int))
        records = client._list("searchByNameAndType", **params)
        key = _place_key(name) if kind == "settlement" else _key(name)
        transform = _place_key if kind == "settlement" else _key
        compact = []
        for record in records:
            if not any(transform(x.get("value", "")) == key for x in record.get("name", [])):
                continue
            compact.append({k: record[k] for k in ("id", "name", "partOf", "type", "position") if k in record})
        return {"query": name, "kind": kind, "records": compact}
    except GovError as exc:
        return {"query": name, "kind": kind, "records": [], "error": str(exc)}


def _current_places(database: ReadOnlyDatabase) -> list[dict]:
    return [dict(row) for row in database.execute("""
        SELECT PlaceID, Name, Note FROM PlaceTable
        WHERE PlaceType = 0 AND TRIM(Name) <> '' ORDER BY PlaceID
    """)]


def collect(database: ReadOnlyDatabase, original: Path, output: Path, *, only_variants: bool = False) -> None:
    previous = {row["place_id"]: row for row in json.loads(original.read_text(encoding="utf-8-sig"))["places"]}
    pending = {}
    for row in _current_places(database):
        if GOV_NOTE.search(row["Note"] or ""):
            continue
        parts = _components(row["Name"])
        if not parts:
            continue
        old = previous.get(row["PlaceID"], {})
        if only_variants:
            for variant in _locality_forms(parts[0])[1:]:
                pending[("settlement", _key(variant))] = variant
            continue
        if old.get("place_name") != row["Name"] or old.get("candidates") or row["PlaceID"] == 11887:
            pending[("settlement", _key(parts[0]))] = parts[0]
        original_locality = row["Name"].partition(",")[0].strip()
        if parts[0] != original_locality and _key(parts[0]) != _key(original_locality):
            pending[("settlement", _key(parts[0]))] = parts[0]
        alternative = re.sub(r"\s*\([^)]*\)\s*$", "", parts[0]).strip()
        if alternative and alternative != parts[0]:
            pending[("settlement", _key(alternative))] = alternative
        if old.get("candidates") or old.get("place_name") != row["Name"]:
            for part in parts[1:]:
                for hint in _parts_lookup(part):
                    pending[("parent", _key(hint))] = hint
    print(json.dumps({"gov_queries": len(pending)}), flush=True)
    client = GovClient(request_interval=0.30 if only_variants else 0.15)
    with output.open("x", encoding="utf-8", buffering=1) as file, ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(_lookup, client, name, kind) for (kind, _), name in pending.items()]
        for future in futures:
            file.write(json.dumps(future.result(), ensure_ascii=False) + "\n")


def _event_year(event: dict) -> int | None:
    if period := event["period"]:
        return period[0].year if period[0].year == period[1].year else None
    raw = event["raw_date"] or ""
    if match := re.match(r"D[A-Z.+-]*\+(\d{4})[0-9]{4}", raw):
        return int(match[1]) or None
    return None


def _events(database: ReadOnlyDatabase) -> dict:
    output = defaultdict(list)
    life_years = defaultdict(lambda: defaultdict(set))
    for row in database.execute("""
        SELECT e.EventID,e.EventType,e.OwnerType,e.OwnerID,e.PlaceID,e.Date,f.FatherID,f.MotherID
        FROM EventTable AS e LEFT JOIN FamilyTable AS f ON e.OwnerType=1 AND f.FamilyID=e.OwnerID
        WHERE e.PlaceID>0 OR (e.OwnerType=0 AND e.EventType IN (1,4)) ORDER BY e.EventID
    """):
        event = _event_info(row)
        event["year"] = _event_year(event)
        if event["date"] and len(event["date"]) == 10:
            event["year_precision"] = "exact_date"
        elif event["period"]:
            event["year_precision"] = "year_only"
        elif event["year"]:
            event["year_precision"] = "first_year_in_raw_date"
        else:
            event["year_precision"] = "unknown"
        if row["OwnerType"] == 0:
            event["person_id"] = row["OwnerID"]
            if event["year"] and row["EventType"] in (1, 4):
                field = "birth_years" if row["EventType"] == 1 else "death_years"
                life_years[row["OwnerID"]][field].add(event["year"])
        elif row["OwnerType"] == 1:
            event["family_id"] = row["OwnerID"]
            event["person_ids"] = [row[key] for key in ("FatherID", "MotherID") if row[key]]
        if row["PlaceID"] and row["PlaceID"] > 0:
            output[row["PlaceID"]].append(event)
    for place_events in output.values():
        for event in place_events:
            if event["year"] is None:
                context = life_years.get(event.get("person_id"))
                if context:
                    event["person_life_context"] = {field: sorted(years) for field, years in context.items()}
    return output


def _fs_search(parts: list[str], year: int | None, throttle) -> dict:
    interpreted = ",".join(parts).replace('"', "")
    expression = f'name:"{interpreted}"' + (f" +date:+{year}" if year is not None else "")
    url = "https://api.familysearch.org/platform/places/search?" + urlencode({"q": expression, "count": 12})
    try:
        throttle()
        request = Request(url, headers={"Accept": "application/x-gedcomx-atom+json", "Accept-Language": "en"})
        with urlopen(request, timeout=12) as response:
            result = {} if response.status == 204 else json.load(response)
    except (URLError, TimeoutError, ValueError) as exc:
        return {"error": str(exc), "records": []}
    records = {}
    for entry in result.get("entries", []):
        for place in (entry.get("content") or {}).get("gedcomx", {}).get("places", []):
            display = place.get("display") or {}
            label = display.get("fullName", "")
            if not label or _place_key(display.get("name", "")) != _place_key(parts[0]):
                continue
            kind = display.get("type", "").casefold()
            if not any(term in kind for term in (
                "city", "town", "village", "settlement", "populated", "hamlet", "municipal",
                "borough", "civil parish", "community", "district of a city", "neighborhood",
            )):
                continue
            description_id = place["id"]
            link = ((place.get("links") or {}).get("place") or {}).get("href", "")
            if not link:
                primary = (place.get("identifiers") or {}).get("http://gedcomx.org/Primary", [])
                link = primary[0] if primary else ""
            fs_id = link.split("?")[0].rsplit("/", 1)[-1] if "/places/" in link else None
            records[description_id] = {
                "description_id": description_id, "place_id": fs_id, "label": label,
                "object_type": display.get("type"), "period": place.get("temporalDescription"),
                "coordinates": [place.get("longitude"), place.get("latitude")],
                "source": f"https://api.familysearch.org/platform/places/description/{description_id}",
            }
    return {"records": list(records.values())}


def collect_familysearch(
    database: ReadOnlyDatabase, original: Path, output: Path, review_source: Path | None = None,
) -> None:
    previous = {row["place_id"]: row for row in json.loads(original.read_text(encoding="utf-8-sig"))["places"]}
    events = _events(database)
    groups = {}
    selected = None
    if review_source is not None:
        rows = json.loads(review_source.read_text(encoding="utf-8-sig"))["places"]
        selected = {
            row["place_id"] for row in rows
            if row["follow_up"]["status"] == "gov_needs_review"
            and len(row["follow_up"].get("candidates", [])) == 1
            and row["follow_up"]["candidates"][0].get("region_supported")
            and row["follow_up"]["candidates"][0].get("type_in_period")
        }
    for row in _current_places(database):
        place_id = row["PlaceID"]
        old = previous.get(place_id, {})
        if GOV_NOTE.search(row["Note"] or ""):
            continue
        if selected is not None:
            if place_id not in selected:
                continue
        elif old.get("candidates") and old.get("place_name") == row["Name"]:
            continue
        parts = _components(row["Name"])
        if len(parts) < 2:
            continue
        years = sorted({e["year"] for e in events[place_id] if e["year"] is not None and e["year"] <= 1925})
        year = years[len(years) // 2] if years else None
        # A nearby year is sufficient for a supplementary candidate; the report retains the event's actual year.
        bucket = max(1, year // 10 * 10 + 5) if year is not None else None
        key = ",".join(map(_key, parts)), bucket
        if key not in groups:
            groups[key] = {"parts": parts, "query_year": bucket, "place_ids": []}
        groups[key]["place_ids"].append(place_id)
    print(json.dumps({"fs_queries": len(groups)}), flush=True)
    lock = threading.Lock()
    next_request = 0.0

    def throttle() -> None:
        nonlocal next_request
        with lock:
            time.sleep(max(0.0, next_request - time.monotonic()))
            next_request = time.monotonic() + (0.30 if review_source else 0.16)

    with output.open("x", encoding="utf-8", buffering=1) as file, ThreadPoolExecutor(max_workers=10) as pool:
        scheduled = [
            (group, pool.submit(_fs_search, group["parts"], group["query_year"], throttle))
            for group in groups.values()
        ]
        for group, future in scheduled:
            file.write(json.dumps({**group, **future.result()}, ensure_ascii=False) + "\n")


def _read_lines(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as file:
        return [json.loads(line) for line in file if line.strip()]


def _usable_coordinates(value) -> bool:
    return isinstance(value, (tuple, list)) and len(value) == 2 and all(
        isinstance(number, (int, float)) for number in value
    )


def _inside_region(position, terms: list[str]) -> bool | None:
    windows = [_COUNTRY_WINDOWS[_key(term)] for term in terms if _key(term) in _COUNTRY_WINDOWS]
    if not windows or not _usable_coordinates(position):
        return None
    longitude, latitude = position
    return all(west <= longitude <= east and south <= latitude <= north for west, east, south, north in windows)


def _distance_km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(radians, (*a, *b))
    angle = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 12742 * asin(min(1, sqrt(angle)))


def _load_positions(records: dict) -> dict:
    result = {}
    missing = []
    for gov_id, record in records.items():
        position = record.get("position") or {}
        pair = [position.get("lon"), position.get("lat")]
        if _usable_coordinates(pair):
            result[gov_id] = pair
        elif record.get("type") and {t.get("value") for t in record["type"]} & _SETTLEMENT_TYPES:
            missing.append(gov_id)
    if not missing:
        return result
    for start in range(0, len(missing), 150):
        ids = missing[start:start + 150]
        request = Request(
            "https://gov.genealogy.net/api/position",
            data=json.dumps(ids).encode(), headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=15) as response:
                result.update({k: v for k, v in json.load(response).items() if _usable_coordinates(v)})
        except (URLError, TimeoutError, ValueError) as exc:
            print(json.dumps({"position_lookup_error": str(exc), "count": len(ids)}), flush=True)
    return result


def _fs_period_applies(record: dict, years: set[int]) -> bool:
    if not years:
        return True
    formal = (record.get("period") or {}).get("formal", "")
    if not formal:
        return False
    match = re.fullmatch(r"\+(\d{4})(-\d\d(?:-\d\d)?)?/(?:\+(\d{4})(-\d\d(?:-\d\d)?)?)?", formal)
    if match is None:
        return False
    start = int(match[1]) + bool(match[2])
    end = int(match[3]) - bool(match[4]) if match[3] else 9999
    return min(years) >= start and max(years) <= end


def _fs_candidates(entry: dict, parts: list[str], events: list[dict]) -> list[dict]:
    hints = {_key(h) for v in parts[1:] if _key(v) not in _BROAD_KEYS for h in _parts_lookup(v)}
    years = {e["year"] for e in events if e["year"] is not None}
    filtered = []
    for candidate in entry.get("records", []):
        if _inside_region(candidate["coordinates"], parts[1:]) is False:
            continue
        labels = {_key(h) for v in _components(candidate["label"])[1:] for h in _parts_lookup(v)}
        overlap = sorted(labels & hints)
        if hints and not overlap:
            continue
        filtered.append({
            **candidate, "matching_context": overlap,
            "dated_for_all_known_events": _fs_period_applies(candidate, years),
        })
    return sorted(filtered, key=lambda x: (-len(x["matching_context"]), not x["dated_for_all_known_events"]))


def _preferred(candidate_ids: set[str], records: dict) -> set[str]:
    """Unify a settlement and its directly linked civic entity if names agree."""
    redundant = set()
    for item in candidate_ids:
        record = records[item]
        names = {_place_key(n["value"]) for n in record.get("name", []) if n.get("value")}
        for relation in record.get("partOf", []):
            parent_id = relation.get("ref")
            if parent_id == item or parent_id not in candidate_ids:
                continue
            parent = records[parent_id]
            if not {t.get("value") for t in parent.get("type", [])} & {"18", "93", "150", "262"}:
                continue
            if names & {_place_key(n["value"]) for n in parent.get("name", []) if n.get("value")}:
                redundant.add(item)
    return candidate_ids - redundant or candidate_ids


def _fs_period(description_id: str) -> dict | None:
    if not str(description_id).isdecimal():
        return None
    url = f"https://api.familysearch.org/platform/places/description/{description_id}"
    req = Request(url, headers={"Accept": "application/x-gedcomx-v1+json"})
    try:
        with urlopen(req, timeout=10) as response:
            data = json.load(response)
    except (URLError, TimeoutError, ValueError):
        return None
    return next(
        (place.get("temporalDescription") for place in data.get("places", [])
         if str(place.get("id")) == str(description_id)),
        None,
    )


def _enrich_fs_periods(lookups: list[dict]) -> None:
    candidates = defaultdict(list)
    for row in lookups:
        for choice in _fs_candidates(row, row["parts"], [])[:2]:
            if choice["matching_context"] and not choice["period"]:
                for item in row["records"]:
                    if item["description_id"] == choice["description_id"]:
                        candidates[item["description_id"]].append(item)
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = {}
        for description_id in candidates:
            jobs[description_id] = pool.submit(_fs_period, description_id)
            time.sleep(0.20)
        for identifier, matching in candidates.items():
            if period := jobs[identifier].result():
                for item in matching:
                    item["period"] = period


def _include_current_quicktexts(rows: list[dict], client: GovClient) -> None:
    needed = defaultdict(list)
    for row in rows:
        detail = row["follow_up"]
        if detail["status"] != "gov_needs_review" or not detail.get("candidates"):
            continue
        preferred = min(detail["candidates"], key=lambda candidate: (
            -len(candidate["specific_context"]), -len(candidate["matching_jurisdictions"]),
            not candidate["type_in_period"], not candidate["region_supported"], candidate["gov_id"],
        ))
        identifier = preferred["gov_id"]
        detail["quicktext_candidate"] = identifier
        if identifier not in detail["quicktext"]:
            needed[identifier].append(detail["quicktext"])
    print(json.dumps({"additional_quicktexts": len(needed)}), flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {identifier: pool.submit(_quicktext, client, identifier) for identifier in needed}
        for identifier, destinations in needed.items():
            result = {"source": GOV_RECORD + identifier, **jobs[identifier].result()}
            for destination in destinations:
                destination[identifier] = result


def finalize(
    database: ReadOnlyDatabase, original: Path, gov_path: Path, fs_path: Path, output: Path,
    extra_gov_path: Path | None = None, review_groups: list[dict] | None = None,
    fs_history: bool = False, extra_fs_path: Path | None = None,
) -> dict:
    previous = {row["place_id"]: row for row in json.loads(original.read_text(encoding="utf-8-sig"))["places"]}
    places = _current_places(database)
    events = _events(database)
    gov_rows = _read_lines(gov_path)
    if extra_gov_path is not None:
        gov_rows.extend(_read_lines(extra_gov_path))
    fs_rows = _read_lines(fs_path)
    if extra_fs_path is not None:
        fs_rows.extend(_read_lines(extra_fs_path))
    if fs_history:
        _enrich_fs_periods(fs_rows)
        retry = GovClient(request_interval=0.25)
        for index, row in enumerate(gov_rows):
            if row.get("error"):
                new_result = _lookup(retry, row["query"], row["kind"])
                if not new_result.get("error"):
                    gov_rows[index] = new_result
    gov_queries = {}
    for row in gov_rows:
        key = row["kind"], _key(row["query"])
        if key in gov_queries:
            old_result = gov_queries[key]
            merged = {record["id"]: record for record in [*old_result["records"], *row["records"]]}
            gov_queries[key] = {**row, "records": list(merged.values())}
        else:
            gov_queries[key] = row
    fs_queries = {place_id: row for row in fs_rows for place_id in row["place_ids"]}
    records = {record["id"]: record for row in gov_rows for record in row["records"]}
    # Tübingen University City is the civic entity of the directly linked settlement.
    client = GovClient()
    given = client._get("getObject", itemId="object_1051073")
    assert isinstance(given, dict) and given["id"] == "object_1051073"
    records[given["id"]] = given
    valid_groups = []
    for group in review_groups or []:
        item = client._get("getObject", itemId=group["gov_id"])
        if not isinstance(item, dict) or item.get("id") != group["gov_id"]:
            raise ValueError(f"GOV review group has no exact identifier: {group['gov_id']}")
        allowed_types = set(group.get("object_types", _SETTLEMENT_TYPES))
        if not {entry["value"] for entry in item.get("type", [])} & allowed_types:
            raise ValueError(f"GOV review group has the wrong object type: {group['gov_id']}")
        records[item["id"]] = item
        valid_groups.append({**group, "keys": {_place_key(name) for name in group["names"]}})
    positions = _load_positions(records)
    known = defaultdict(set)
    for place in places:
        if match := GOV_NOTE.search(place["Note"] or ""):
            key = tuple(_key(part) for part in _components(place["Name"]))
            known[key].add(match[1])

    @lru_cache(maxsize=40000)
    def ancestors(gov_id: str, period: tuple[date, date] | None) -> frozenset[str]:
        seen = {gov_id}
        layer = {gov_id}
        for _ in range(5):
            layer = {
                relation["ref"]
                for item in layer
                for relation in records.get(item, {}).get("partOf", [])
                if relation.get("ref") and relation["ref"] not in seen
                and (period is None or _active(relation, period))
            }
            if not layer:
                break
            seen.update(layer)
        return frozenset(seen - {gov_id})

    counts = Counter()
    rows = []
    group_quicktext = {}
    for place in places:
        place_id, name = place["PlaceID"], place["Name"]
        parts = _components(name)
        old = previous.get(place_id, {})
        current_events = events[place_id]
        detail = {
            "events": [{k: v for k, v in e.items() if k != "period"} for e in current_events],
            "quicktext": old.get("follow_up", {}).get("quicktext", {}),
        }
        row = {"place_id": place_id, "place_name": name, "lookup_label": ", ".join(parts), "follow_up": detail}
        rows.append(row)
        if marker := GOV_NOTE.search(place["Note"] or ""):
            detail.update(status="already_recorded", gov_id=marker[1])
        elif place_id == 11887 and parts and _place_key(parts[0]) == "tubingen":
            detail.update(
                status="resolved_by_event_evidence", gov_id=given["id"],
                reason="Vom Benutzer bestätigte Stadt Tübingen. Das GOV führt die Gemeinde als Universitätsstadt.",
                evidence=[{"gov_id": given["id"], "type": "150", "source": GOV_RECORD + given["id"]}],
            )
            sites = (given["id"], "TUBGENJN48MM")
            detail["quicktext"].update({i: {"source": GOV_RECORD + i, **_quicktext(client, i)} for i in sites})
        elif parts:
            periods = {e["period"] for e in current_events if e["period"] is not None} or {None}
            settlement = gov_queries.get(("settlement", _key(parts[0])), {})
            alternatives = re.sub(r"\s*\([^)]*\)\s*$", "", parts[0]).strip()
            options = {c["id"] for c in settlement.get("records", [])}
            for variant in _locality_forms(parts[0])[1:]:
                options.update(c["id"] for c in gov_queries.get(("settlement", _key(variant)), {}).get("records", []))
            # A shortened name supplies context only when the qualifier can be proved separately.
            if alternatives != parts[0] and parts[1:]:
                options.update(c["id"] for c in gov_queries.get(("settlement", _key(alternatives)), {}).get("records", []))
            city_ids = _preferred(options, records)
            hints = {
                part: {
                    c["id"] for k in _parts_lookup(part)
                    for c in gov_queries.get(("parent", _key(k)), {}).get("records", [])
                }
                for part in parts[1:]
            }
            fs_entry = fs_queries.get(place_id, {})
            fs = _fs_candidates(fs_entry, parts, current_events)
            notes_match = known.get(tuple(map(_key, parts)), set())
            keys = {_key(part) for part in parts[1:]}
            date_conflicts = {
                group["gov_id"]: group["from_year"] for group in valid_groups
                if group.get("from_year") and _place_key(parts[0]) in group["keys"]
                and all(keys.intersection({_key(term) for term in alternatives}) for alternatives in group["requires"])
                and any(e["year"] and e["year"] < group["from_year"] for e in current_events)
            }
            contextual = {
                group["gov_id"]: group for group in valid_groups
                if _place_key(parts[0]) in group["keys"]
                and all(keys.intersection({_key(term) for term in alternatives}) for alternatives in group["requires"])
                and (not group.get("bare_only") or len(parts) == 1)
                and group["gov_id"] not in date_conflicts
                and _inside_region(positions.get(group["gov_id"]), parts[1:]) is not False
            }
            for item, group in tuple(contextual.items()):
                if not group.get("object_types"):
                    continue
                valid_types = [
                    entry for entry in records[item].get("type", []) if entry["value"] in group["object_types"]
                ]
                if not all(
                    period is not None and any(_active(entry, period) for entry in valid_types)
                    for period in periods
                ):
                    if item not in group_quicktext:
                        group_quicktext[item] = {"source": GOV_RECORD + item, **_quicktext(client, item)}
                    detail["quicktext"][item] = group_quicktext[item]
                    detail["administrative_candidate"] = {
                        "gov_id": item, "source": GOV_RECORD + item, "type_periods": valid_types,
                        "reason": "Verwaltungseinheit erkannt. Nicht alle Ereignisse fallen sicher in ihre Gültigkeit.",
                    }
                    del contextual[item]
            valid = []
            excluded = []
            for item in sorted(city_ids):
                record = records[item]
                codes = {entry.get("value") for entry in record.get("type", [])}
                if not codes & _SETTLEMENT_TYPES:
                    continue
                region = _inside_region(positions.get(item), parts[1:])
                if region is False:
                    excluded.append({"gov_id": item, "reason": "Koordinaten widersprechen der genannten Region"})
                    continue
                matching = [
                    part for part, ids in hints.items()
                    if ids and all(ids & ancestors(item, period) for period in periods)
                ]
                specific = [part for part in matching if _key(part) not in _BROAD_KEYS]
                fs_near = [
                    entry for entry in fs if entry["matching_context"]
                    and entry["dated_for_all_known_events"] and _usable_coordinates(entry["coordinates"])
                    and _usable_coordinates(positions.get(item))
                    and _distance_km(positions[item], entry["coordinates"]) <= 5
                ]
                active_type = all(
                    period is None or any(
                        entry.get("value") in _SETTLEMENT_TYPES and _active(entry, period)
                        for entry in record.get("type", [])
                    )
                    for period in periods
                )
                valid.append({
                    "gov_id": item, "names": [n["value"] for n in record.get("name", []) if n.get("value")],
                    "type_codes": sorted(codes & _SETTLEMENT_TYPES, key=int), "source": GOV_RECORD + item,
                    "coordinates": positions.get(item), "matching_jurisdictions": matching,
                    "specific_context": specific, "region_supported": region,
                    "type_in_period": active_type, "familysearch_nearby": fs_near[:2],
                })
            detail.update(candidates=valid, rejected_region_candidates=excluded,
                          prior_candidates=[c["gov_id"] for c in old.get("candidates", [])],
                          familysearch_candidates=fs, familysearch_query_year=fs_entry.get("query_year"))
            if settlement.get("error"):
                detail["gov_lookup_error"] = settlement["error"]
            if fs_entry.get("error"):
                detail["familysearch_lookup_error"] = fs_entry["error"]
            strong = [
                candidate for candidate in valid if candidate["type_in_period"]
                and (
                    candidate["specific_context"] and
                    (candidate["region_supported"] or len(candidate["matching_jurisdictions"]) >= 2)
                    or candidate["familysearch_nearby"] and candidate["region_supported"]
                )
            ]
            if date_conflicts:
                conflict_details = ", ".join(f"{item} ab {year}" for item, year in date_conflicts.items())
                detail.update(status="gov_needs_review",
                              reason=f"Mindestens ein Ereignis liegt vor dem belegten Ortszeitraum ({conflict_details}).")
            elif len(contextual) == 1:
                item, decision = next(iter(contextual.items()))
                evidence = {"gov_id": item, "source": GOV_RECORD + item, "geographic_context": decision["requires"],
                            "coordinates": positions.get(item)}
                detail.update(status="resolved_by_event_evidence", gov_id=item, reason=decision["reason"],
                              evidence=[evidence])
                if item not in group_quicktext:
                    group_quicktext[item] = {"source": GOV_RECORD + item, **_quicktext(client, item)}
                detail["quicktext"][item] = group_quicktext[item]
            elif len(notes_match) == 1 and len(parts) >= 2:
                item = next(iter(notes_match))
                detail.update(status="resolved_by_event_evidence", gov_id=item,
                              reason="Bereits bestätigter Ortsname mit gleicher vollständiger Hierarchie nach Sprachabgleich.",
                              evidence=[{"gov_id": item, "reference": "existing_gov_note", "normalized_label": row["lookup_label"]}])
            elif len(strong) == 1 and (
                len(valid) == 1 or len(strong[0]["matching_jurisdictions"]) >= 2
                or any(_place_key(part) != _place_key(parts[0]) for part in strong[0]["specific_context"])
            ):
                chosen = strong[0]
                detail.update(status="resolved_by_event_evidence", gov_id=chosen["gov_id"],
                              reason="Passender Siedlungstyp mit bestätigter regionaler bzw. historischer Zugehörigkeit.",
                              evidence=[chosen])
            elif valid:
                detail.update(status="gov_needs_review", reason="Ortsobjekte vorhanden, aber Typ, Hierarchie und Zeitraum bestätigen keine einzelne Zuordnung.")
            elif fs:
                keys = {c["place_id"] for c in fs if c["matching_context"] and c["dated_for_all_known_events"] and c["place_id"]}
                detail.update(status="familysearch_only" if len(keys) == 1 else "familysearch_needs_review",
                              reason="FamilySearch liefert Ortskandidaten. Eine GOV-ID wurde hierfür nicht bestätigt.")
            else:
                detail.update(status="no_supported_candidate",
                              reason="Kein passendes Siedlungsobjekt aus den abgefragten GOV- und FamilySearch-Daten.")
                if old.get("candidates") and not valid:
                    detail["review_hint"] = "Die früheren Namenskandidaten fielen im Orts- oder Geografiefilter weg."
                elif not fs_entry:
                    detail["review_hint"] = "Der Ort war für diesen FamilySearch-Durchlauf nicht ausgewählt."
        else:
            detail.update(status="no_supported_candidate", reason="Der Ortsname enthält keinen abfragbaren Bestandteil.")
        counts[detail["status"]] += 1
    if fs_history:
        _include_current_quicktexts(rows, GovClient(request_interval=0.15))
    with output.open("x", encoding="utf-8", buffering=1) as file:
        header = {"summary": dict(counts), "event_years": "RootsMagic; leere Jahreszahl = nicht lesbar",
                  "sources": ["CompGen GOV, CC BY-SA 4.0", "FamilySearch Place Authority"]}
        file.write(json.dumps(header, ensure_ascii=False)[:-1] + ',\n"places":[\n')
        for index, row in enumerate(rows):
            file.write((",\n" if index else "") + json.dumps(row, ensure_ascii=False))
        file.write("\n]}\n")
    return dict(counts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Review multilingual RootsMagic place identifications")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--prior-report", type=Path, required=True)
    parser.add_argument("--lookups", type=Path, required=True)
    parser.add_argument("--familysearch", action="store_true")
    parser.add_argument("--variants", action="store_true")
    parser.add_argument("--fs-lookups", type=Path)
    parser.add_argument("--extra-gov-lookups", type=Path)
    parser.add_argument("--review-groups", type=Path)
    parser.add_argument("--fs-history", action="store_true")
    parser.add_argument("--fs-review-source", type=Path)
    parser.add_argument("--extra-fs-lookups", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    database = ReadOnlyDatabase(args.database)
    if args.output is not None:
        if args.fs_lookups is None:
            parser.error("--output requires --fs-lookups")
        groups = json.loads(args.review_groups.read_text(encoding="utf-8-sig")) if args.review_groups else None
        print(json.dumps(finalize(database, args.prior_report, args.lookups, args.fs_lookups, args.output,
                                  args.extra_gov_lookups, groups, args.fs_history, args.extra_fs_lookups)), flush=True)
        return
    if args.familysearch:
        collect_familysearch(database, args.prior_report, args.lookups, args.fs_review_source)
    else:
        collect(database, args.prior_report, args.lookups, only_variants=args.variants)


if __name__ == "__main__":
    main()
