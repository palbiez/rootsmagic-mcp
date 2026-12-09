# FamilySearch place catalog for RootsMagic

The CLI stores FamilySearch place descriptions in a local SQLite catalog and matches RootsMagic
places against their saved search results. The command can fetch a broad set of candidates once
per distinct name and type group. Every RootsMagic row still gets its own locality, hierarchy
and temporal comparison. The Places API returns ranked results with a limit, so a saved result is
a search snapshot. [FamilySearch Places Search](https://developers.familysearch.org/main/reference/readplaces)

The catalog lives in the RootsMagic repository because it shares the RootsMagic data adapter,
matching rules, review plans and backup logic. Run it as a CLI. The MVP can move to a separate
repository if a second importer or consumer needs the catalog independently of RootsMagic.

## Resume an interrupted scan

```powershell
$env:PYTHONPATH = "src"
$dir = "C:\path\to\tree-folder"
$db = Join-Path $dir "tree.rmtree"
$cache = Join-Path $dir "fs-places.sqlite"
$plan = Join-Path $dir "fs-places-v3.jsonl"

python -m rootsmagic_mcp.fs_places scan $db $plan --resume --cache $cache
```

The existing JSONL plan remains the checkpoint. An existing version 3 plan can acquire a cache on
resume. The saved rows seed the catalog and its match table. Older plans contain the filtered
candidates, so only subsequent searches populate reusable query results. Each successful query is
committed immediately, including empty results. The scan retries connection resets and transient
HTTP failures and observes `Retry-After` on HTTP 429 and 503. A persistent failure leaves the
checkpoint available. [FamilySearch throttling](https://developers.familysearch.org/main/docs/throttling)

To re-match cached data in a new plan without network requests:

```powershell
$offlinePlan = Join-Path $dir "fs-places-offline.jsonl"
python -m rootsmagic_mcp.fs_places scan $db $offlinePlan --cache $cache --offline
```

Pass `--confirmed-plan` if a new plan should carry explicit manual choices forward. An offline
lookup without a saved result is labeled `cache_missing` and receives no automatic selection.
Apply only the reviewed plan you intend to use. The normal `apply` command validates the old
RootsMagic values and creates a backup before writing selected IDs.

## Administrative catalog

```powershell
python -m rootsmagic_mcp.fs_places cache-admin $db $cache
python -m rootsmagic_mcp.fs_places cache-linked $db $cache --place-id 42
```

`cache-admin` extracts and deduplicates administrative name hints from RootsMagic. It looks up
countries and top-level jurisdictions in group 26, states and provinces in group 27, and counties
and districts in group 28, in that order. Use `--limit 10` to test with at most ten names per group.
This preparation is optional. The settlement search also records the parent jurisdictions returned
alongside its results. Type group 8 is the main settlement lookup. Groups 3, 48 and 36 retain
their church, municipal and administrative fallback roles. [FamilySearch type groups](https://developers.familysearch.org/main/reference/readplacetypegroup)

`cache-linked` fills the catalog from IDs already stored in RootsMagic. It can run for one
`--place-id` or in batches with `--limit`. Repeat it to continue across remaining linked places.
The search uses full descriptions for the main results and the explicit parent IDs for the
administrative chain. A parent record can arrive with a short name and no validity dates.

## SQLite tables

| Name | Contents |
|---|---|
| `RM_places` | Snapshot of every RootsMagic `PlaceTable` column, parsed name components, church qualifier, provisional country/state/county hints and earliest/latest usable event year. |
| `RM_place_event_years` | Counts by RootsMagic place and year for events with a recognizable year in the stored date. |
| `FS_places` | One row per FamilySearch Place Description ID with full or available name, type, type ID, formal period, URL, logical place ID and parent description ID. |
| `FS_countries`, `FS_states`, `FS_provinces`, `FS_counties` | Views over the canonical descriptions. The province view exposes FamilySearch type 323. |
| `FS_queries`, `FS_query_hits` | Saved broad searches, order of hits, scores and result-limit markers. |
| `FS_matches` | RootsMagic PlaceID, selected FamilySearch ID, administrative IDs and match status. Manually confirmed and existing links retain their status. |

Use the parents from the selected description to attribute geography. For example, the match for
a historical city can have a country and a state. Its immediate parent is preserved in
`FS_places.parent_fs_id`. The match records a county ID when the RootsMagic name explicitly
contains that county label or the selected place itself is the county.

```sql
SELECT rm_place_id, fs_id, fs_state_id, fs_country_id, fs_province_id, fs_county_id, status
FROM FS_matches
WHERE rm_place_id IN (42, 43);
```

The cache is bound to the source file path and response language. Use a separate cache for a
different tree or locale. Keep it local because the RootsMagic snapshot includes place notes and
event years. The year range is evidence for review. Automatic selection continues to prefer the
newest compatible FamilySearch description.

If a broad settlement lookup reaches its limit, a verified parent description can support a
follow-up search with `+parentId:…~`. Benchmark first-pass speed and match quality on a representative
sample before expanding that strategy to additional historical jurisdictions.
