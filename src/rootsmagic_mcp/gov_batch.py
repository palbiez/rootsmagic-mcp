from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from .database.connection import ReadOnlyDatabase
from .gov import GovClient, GovError, _name_key, summarize_matches
from .gov_notes import GOV_NOTE


def _lookup(client: GovClient, name: str) -> dict:
    try:
        return {"records": client.exact_name_records(name)}
    except GovError as exc:
        return {"error": str(exc)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Review RootsMagic place matches against GOV")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True, help="New .jsonl review file")
    parser.add_argument("--cache", type=Path, help="Separate .sqlite file for GOV responses")
    parser.add_argument("--after-place-id", type=int, default=0)
    parser.add_argument("--limit", type=int, help="Process at most this many place records")
    args = parser.parse_args()
    if args.report.suffix.lower() != ".jsonl":
        parser.error("--report must end in .jsonl")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    database = ReadOnlyDatabase(args.database)
    if args.cache is not None and args.cache.resolve() == database.path:
        parser.error("--cache must be separate from the RootsMagic database")
    client = GovClient(args.cache, request_interval=0.15)
    rows = database.execute("""
        SELECT PlaceID, Name, Note FROM PlaceTable
        WHERE PlaceType = 0 AND PlaceID > ? AND TRIM(Name) <> ''
        ORDER BY PlaceID LIMIT ?
    """, (args.after_place_id, args.limit if args.limit is not None else -1))
    counts: Counter[str] = Counter()
    last_id = args.after_place_id
    with args.report.open("x", encoding="utf-8", buffering=1) as report:
        with ThreadPoolExecutor(max_workers=8) as executor:
            lookups = {}
            for start in range(0, len(rows), 128):
                group = rows[start:start + 128]
                parts = {}
                for row in group:
                    place_id = row["PlaceID"]
                    locality, _, remainder = row["Name"].partition(",")
                    locality = locality.strip()
                    jurisdiction = remainder.partition(",")[0].strip()
                    parts[place_id] = locality, jurisdiction
                    if not locality or GOV_NOTE.search(row["Note"] or ""):
                        continue
                    for name in (locality, jurisdiction):
                        if name and _name_key(name) not in lookups:
                            lookups[_name_key(name)] = executor.submit(_lookup, client, name)
                for row in group:
                    place_id = row["PlaceID"]
                    locality, jurisdiction = parts[place_id]
                    if not locality:
                        result = {"status": "needs_review", "reason": "empty_first_component"}
                    elif existing := GOV_NOTE.findall(row["Note"] or ""):
                        result = {
                            "status": "existing_note" if len(set(existing)) == 1 else "needs_review",
                            "existing_gov_ids": sorted(set(existing)),
                        }
                    else:
                        places = lookups[_name_key(locality)].result()
                        parents = (
                            lookups[_name_key(jurisdiction)].result() if jurisdiction else {"records": {}}
                        )
                        if error := places.get("error") or parents.get("error"):
                            result = {"status": "api_error", "reason": error}
                        else:
                            matched_parents = {
                                gov_id: [
                                    relation for relation in entry.get("partOf", [])
                                    if relation.get("ref") in parents["records"]
                                ]
                                for gov_id, entry in places["records"].items()
                            }
                            related = {gov_id for gov_id, matches in matched_parents.items() if matches}
                            result = summarize_matches(locality, jurisdiction, places["records"], related)
                            if len(related) == 1:
                                gov_id = next(iter(related))
                                result["matched_memberships"] = matched_parents[gov_id]
                    report.write(json.dumps({
                        "place_id": place_id, "place_name": row["Name"], **result,
                    }, ensure_ascii=False) + "\n")
                    last_id = place_id
                    counts[result["status"]] += 1
    print(json.dumps({"last_place_id": last_id, "counts": counts}))


if __name__ == "__main__":
    main()
