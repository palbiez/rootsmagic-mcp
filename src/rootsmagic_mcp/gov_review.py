from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen

from .database.connection import ReadOnlyDatabase
from .dates import inspect_date
from .gov import GOV_RECORD, GovClient, GovError
from .gov_notes import GOV_NOTE, _PLACE_TYPES, apply_gov_notes


_QUICKTEXT = re.compile(r'<pre class="qt-entry">(.*?)</pre>', re.DOTALL)
_ID = re.compile(r"[A-Za-z0-9_]+")


def _quicktext(client: GovClient, gov_id: str) -> dict:
    if not _ID.fullmatch(gov_id):
        return {"error": "invalid_gov_id"}
    client._wait_for_request()
    try:
        with urlopen(GOV_RECORD + gov_id, timeout=12) as response:
            page = response.read().decode("utf-8")
    except (URLError, TimeoutError, ValueError) as exc:
        return {"error": str(exc)}
    if match := _QUICKTEXT.search(page):
        return {"quicktext": unescape(re.sub(r"<[^>]*>", "", match[1])).strip()}
    return {"error": "GOV object page did not contain Quicktext"}


def _look_up(callback, item: str) -> dict:
    try:
        return callback(item)
    except GovError as exc:
        return {"lookup_error": str(exc)}


def _event_info(row) -> dict:
    parsed = inspect_date(row["Date"])
    display = parsed.get("date")
    period = (date.fromisoformat(display),) * 2 if display else None
    if period is None and (year := re.fullmatch(r"D\.\+(\d{4})0000\.\.\+\d{8}\.\.", row["Date"] or "")):
        if int(year[1]):
            display = year[1]
            period = date(int(display), 1, 1), date(int(display), 12, 31)
    return {
        "event_id": row["EventID"], "event_type": row["EventType"], "owner_type": row["OwnerType"],
        "date": display, "raw_date": row["Date"], "period": period,
    }


def _active(statement: dict, period: tuple[date, date]) -> bool:
    span = statement.get("timespan", {})
    first, last = period
    start = span.get("begin", {}).get("jd")
    end = span.get("end", {}).get("jd")
    if start is not None and first.toordinal() + 1721425 < start:
        return False
    if end is not None and last.toordinal() + 1721425 > end:
        return False
    return statement.get("beginYear", statement.get("year", 1)) <= first.year and (
        last.year <= statement.get("endYear", statement.get("year", 9999))
    )


def _period_support(history: dict, parent_ids: set[str], events: list[dict]) -> list[dict]:
    memberships = [
        row for row in history.get("memberships", [])
        if row.get("ref") in parent_ids and row.keys() & {"timespan", "beginYear", "endYear", "year"}
    ]
    periods = [event["period"] for event in events]
    if not periods or not all(periods):
        return []
    place_types = [row for row in history.get("types", []) if row["value"] in _PLACE_TYPES]
    if not all(any(_active(row, period) for row in place_types) for period in periods):
        return []
    if not all(any(_active(row, period) for row in memberships) for period in periods):
        return []
    return [row for row in memberships if any(_active(row, period) for period in periods)]


def _read_report(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig") as file:
        try:
            data = json.load(file)
        except json.JSONDecodeError:
            file.seek(0)
            return [json.loads(line) for line in file if line.strip()]
    if isinstance(data, list):
        return data
    return data["places"] if "places" in data else [data]


def review_report(
    database: ReadOnlyDatabase, original: Path, output: Path, confirmed: dict,
) -> dict:
    rows = _read_report(original)
    notes = {
        row["PlaceID"]: row["Note"] or "" for row in database.execute(
            "SELECT PlaceID, Note FROM PlaceTable WHERE PlaceType = 0 AND TRIM(Name) <> ''"
        )
    }
    if {r["place_id"] for r in rows} != notes.keys():
        raise ValueError("The reviewed report does not cover the current place list")
    events = defaultdict(list)
    for row in database.execute("SELECT EventID, EventType, OwnerType, PlaceID, Date FROM EventTable ORDER BY EventID"):
        events[row["PlaceID"]].append(_event_info(row))
    client = GovClient(request_interval=0.15)
    date_futures = {}
    parent_futures = {}
    quicktext_futures = {}
    exceptions = confirmed.get("exceptions", {})
    approvals = confirmed.get("approvals", {})
    counts = Counter()
    with ThreadPoolExecutor(max_workers=10) as executor:
        for row in rows:
            place_id = row["place_id"]
            if GOV_NOTE.search(notes[place_id]) or str(place_id) in exceptions:
                continue
            direct = [c["gov_id"] for c in row.get("candidates", []) if c["jurisdiction_match"]]
            for gov_id in direct:
                if gov_id not in date_futures:
                    date_futures[gov_id] = executor.submit(_look_up, client.history, gov_id)
            hint = row.get("jurisdiction")
            if direct and hint and hint not in parent_futures:
                parent_futures[hint] = executor.submit(_look_up, client.exact_name_records, hint)
        for row in rows:
            place_id = row["place_id"]
            identifier = str(place_id)
            candidates = row.get("candidates", [])
            place_events = events[place_id]
            details = {"events": [{k: v for k, v in e.items() if k != "period"} for e in place_events]}
            gov_id = None
            evidence = []
            if marker := GOV_NOTE.search(notes[place_id]):
                details.update(status="already_recorded", gov_id=marker[1])
            elif approval := approvals.get(identifier):
                gov_id = approval["gov_id"]
                details.update(status="resolved_by_event_evidence", reason=approval["reason"], gov_id=gov_id)
                evidence = approval["evidence"]
            elif exception := exceptions.get(identifier):
                details.update(status="needs_review", reason=exception)
            else:
                direct = [c["gov_id"] for c in candidates if c["jurisdiction_match"]]
                hint = row.get("jurisdiction")
                dated = {}
                if direct and hint:
                    parents = parent_futures[hint].result()
                    histories = {i: date_futures[i].result() for i in direct}
                    if "lookup_error" not in parents and all("lookup_error" not in h for h in histories.values()):
                        for item, history in histories.items():
                            if supported := _period_support(history, set(parents), place_events):
                                dated[item] = supported
                if len(dated) == 1:
                    gov_id, evidence = next(iter(dated.items()))
                    details.update(status="resolved_by_event_evidence", gov_id=gov_id,
                                   reason="Only one direct settlement candidate is supported for all dated events")
                elif not candidates:
                    details.update(status="no_gov_candidate", reason="No exact GOV name in the first report")
                else:
                    details.update(status="needs_review", reason=(
                        "A unique settlement and a valid direct parent for all events could not be established"
                        if direct else "No candidate has a confirmed direct parent matching the recorded jurisdiction"
                    ), supported_candidates=list(dated))
            if gov_id:
                details["evidence"] = evidence
            selected = (
                [details["gov_id"]] if details.get("gov_id") else
                [c["gov_id"] for c in candidates if c["jurisdiction_match"]] or
                [c["gov_id"] for c in candidates[:1]]
            )
            extra_ids = confirmed.get("quicktext", {}).get(identifier, [])
            show_ids = list(dict.fromkeys([*extra_ids, *selected]))
            # Keep full candidate IDs separately. One sample is shown when none has a geographic match.
            details["quicktext_candidates"] = show_ids
            details["quicktext_scope"] = (
                "resolved_or_direct" if details.get("gov_id") or any(c["jurisdiction_match"] for c in candidates)
                else "unverified_sample" if show_ids else "no_gov_object"
            )
            for item in show_ids:
                if item not in quicktext_futures:
                    quicktext_futures[item] = executor.submit(_quicktext, client, item)
            row["follow_up"] = details
            counts[details["status"]] += 1
        print(json.dumps({"decisions": counts, "quicktext_objects": len(quicktext_futures)}), flush=True)
        with output.open("x", encoding="utf-8", buffering=1) as file:
            file.write('{"gov_source":"Geschichtliches Ortsverzeichnis (GOV), CompGen, CC BY-SA 4.0",\n"places":[\n')
            for index, row in enumerate(rows):
                details = row["follow_up"]
                details["quicktext"] = {
                    item: {"source": GOV_RECORD + item, **quicktext_futures[item].result()}
                    for item in details.pop("quicktext_candidates")
                }
                file.write((",\n" if index else "") + json.dumps(row, ensure_ascii=False))
            file.write("\n]}\n")
    return {"decisions": dict(counts), "quicktext_objects": len(quicktext_futures)}


def apply_review_notes(
    database: ReadOnlyDatabase, report: Path, approved: dict[int, str], backup: Path,
) -> dict:
    with report.open(encoding="utf-8-sig") as file:
        rows = json.load(file)["places"]
    approved_rows = {
        row["place_id"]: row["follow_up"].get("gov_id") for row in rows
        if row["follow_up"]["status"] == "resolved_by_event_evidence"
        and row["follow_up"].get("evidence")
    }
    if not approved.items() <= approved_rows.items():
        raise ValueError("Approved IDs must match the reviewed report")
    if os.name == "nt":
        processes = subprocess.check_output(
            ["tasklist.exe", "/FO", "CSV", "/NH"], creationflags=subprocess.CREATE_NO_WINDOW
        ).lower()
        if re.search(rb'^"rootsmagic[^"]*\.exe",', processes, re.MULTILINE):
            raise RuntimeError("Close RootsMagic before applying the GOV notes")
    with TemporaryDirectory() as work:
        ready = Path(work) / "checked.jsonl"
        with ready.open("w", encoding="utf-8") as file:
            for row in rows:
                decision = row["follow_up"]
                staged = {**row, "status": "needs_review"}
                if gov_id := approved.get(row["place_id"]):
                    staged.update(
                        status="jurisdiction_candidate", proposed_note=f"GOV: {gov_id}",
                        matched_memberships=decision["evidence"], type_verification={"status": "verified"},
                        candidates=[{"gov_id": gov_id, "jurisdiction_match": True}],
                    )
                file.write(json.dumps(staged, ensure_ascii=False) + "\n")
        changes = apply_gov_notes(database, ready, backup)
    return changes


def main() -> None:
    parser = argparse.ArgumentParser(description="Review GOV place assignments against RootsMagic event dates")
    for argument in ("database", "report", "output", "confirmed"):
        parser.add_argument(f"--{argument}", type=Path, required=True)
    args = parser.parse_args()
    with args.confirmed.open(encoding="utf-8-sig") as file:
        confirmed = json.load(file)
    result = review_report(ReadOnlyDatabase(args.database), args.report, args.output, confirmed)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
