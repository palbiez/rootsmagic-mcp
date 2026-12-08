from __future__ import annotations

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
import threading
import time
import unicodedata
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


GOV_API = "https://gov.genealogy.net/api"
GOV_RECORD = "https://gov.genealogy.net/item/show/"


class GovError(RuntimeError):
    """GOV returned an unavailable or unexpected response."""


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", " ".join(name.casefold().split()))


class GovClient:
    def __init__(self, cache_path: Path | None = None, request_interval: float = 0.25):
        if cache_path is not None and cache_path.suffix.lower() not in {".sqlite", ".sqlite3"}:
            raise ValueError("GOV cache must be a separate .sqlite or .sqlite3 file")
        self.cache_path = cache_path
        self.request_interval = request_interval
        self._next_request = 0.0
        self._request_lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict | list]] = {}
        if cache_path is not None:
            with closing(sqlite3.connect(cache_path)) as connection, connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS gov_response (
                        request TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL
                    )
                """)

    def _get(self, endpoint: str, **parameters: str | int) -> dict | list:
        key = f"{endpoint}?{urlencode(parameters)}"
        cutoff = time.time() - 7 * 86400
        cached = self._cache.get(key)
        if cached is not None and cached[0] >= cutoff:
            return cached[1]
        if self.cache_path is not None:
            with closing(sqlite3.connect(self.cache_path)) as connection:
                cached_row = connection.execute(
                    "SELECT fetched_at, payload FROM gov_response WHERE request = ? AND fetched_at >= ?",
                    (key, cutoff),
                ).fetchone()
            if cached_row is not None:
                payload = json.loads(cached_row[1])
                self._cache[key] = (cached_row[0], payload)
                return payload
        self._wait_for_request()
        request = Request(f"{GOV_API}/{key}", headers={"Accept": "application/json"})
        try:
            with urlopen(request, timeout=15) as response:
                payload = json.load(response)
        except (URLError, TimeoutError, ValueError) as exc:
            raise GovError(f"GOV request failed for {endpoint}: {exc}") from exc
        if not isinstance(payload, (dict, list)):
            raise GovError(f"Unexpected GOV response for {endpoint}")
        fetched_at = time.time()
        self._cache[key] = (fetched_at, payload)
        if self.cache_path is not None:
            with closing(sqlite3.connect(self.cache_path)) as connection, connection:
                connection.execute(
                    "INSERT OR REPLACE INTO gov_response VALUES (?, ?, ?)",
                    (key, fetched_at, json.dumps(payload, ensure_ascii=False)),
                )
        return payload

    def _wait_for_request(self) -> None:
        with self._request_lock:
            time.sleep(max(0.0, self._next_request - time.monotonic()))
            self._next_request = time.monotonic() + self.request_interval

    def match(self, locality: str, jurisdiction: str | None = None, limit: int = 20) -> dict:
        locality = " ".join(locality.split())
        jurisdiction = " ".join(jurisdiction.split()) if jurisdiction else None
        if not locality:
            raise ValueError("Provide a locality name")
        exact = self.exact_name_records(locality)
        related_ids = set()
        if exact and jurisdiction:
            related = self._list(
                "searchRelatedByName", superordinateName=jurisdiction, subordinateName=locality
            )
            related_ids = exact.keys() & {entry["id"] for entry in related}
        return summarize_matches(locality, jurisdiction, exact, related_ids, limit)

    def exact_name_records(self, name: str) -> dict[str, dict]:
        key = _name_key(name)
        records = self._list("searchByNameAndType", placename=name)
        return {
            entry["id"]: entry for entry in records
            if any(_name_key(value["value"]) == key for value in entry.get("name", []))
        }

    def _list(self, endpoint: str, **parameters: str | int) -> list[dict]:
        records = self._get(endpoint, **parameters)
        if not isinstance(records, list) or any(
            record is not None and (not isinstance(record, dict) or not record.get("id"))
            for record in records
        ):
            raise GovError(f"Unexpected GOV list response for {endpoint}")
        return [record for record in records if record is not None]

    def history(self, gov_id: str) -> dict:
        record = self._get("getObject", itemId=gov_id)
        if not isinstance(record, dict) or not record.get("id"):
            raise GovError("Unexpected GOV response for getObject")
        return {
            "gov_id": record["id"], "source": GOV_RECORD + record["id"],
            "names": record.get("name", []), "types": record.get("type", []),
            "memberships": record.get("partOf", []),
        }

    def jurisdiction(self, gov_id: str, event_date: date, type_codes: list[int]) -> dict:
        if not type_codes:
            raise ValueError("Provide at least one GOV object type code")
        parents = self._list(
            "getParentObject", itemId=gov_id, types=",".join(map(str, type_codes)),
            julianDate=event_date.toordinal() + 1721425,
        )
        return {
            "gov_id": gov_id, "event_date": event_date.isoformat(), "type_codes": type_codes,
            "status": "found" if parents else "no_gov_record_for_date",
            "jurisdictions": [
                {"gov_id": parent["id"], "names": parent.get("name", []),
                 "source": GOV_RECORD + parent["id"]}
                for parent in parents
            ],
        }


def summarize_matches(
    locality: str, jurisdiction: str | None, exact: dict[str, dict],
    related_ids: set[str], limit: int = 20,
) -> dict:
    candidates = [
        {
            "gov_id": gov_id,
            "names": record["name"],
            "jurisdiction_match": gov_id in related_ids,
            "source": GOV_RECORD + gov_id,
        }
        for gov_id, record in exact.items()
    ]
    candidates.sort(key=lambda entry: (not entry["jurisdiction_match"], entry["gov_id"]))
    proposed_note = None
    if len(related_ids) == 1:
        proposed_note = f"GOV: {next(iter(related_ids))}"
        status = "jurisdiction_candidate"
    elif len(candidates) == 1 and not jurisdiction:
        status = "name_only_candidate"
    elif not candidates:
        status = "no_exact_name"
    else:
        status = "needs_review"
    return {
        "status": status, "locality": locality, "jurisdiction": jurisdiction,
        "candidate_count": len(candidates),
        "candidates": candidates[:max(1, min(limit, 100))],
        "proposed_note": proposed_note,
    }
