# FamilySearch batch synchronization

## Verified boundary

RootsMagic 12 provides the supported FamilySearch integration. FamilySearch Central scans linked people and reports
people changed on FamilySearch; Person Tools can compare and transfer data for an individual. AutoMatch can process
multiple people and create links, but it does not exchange genealogical facts. RootsMagic documentation does not expose
a supported batch fact-transfer API that this MCP can call.

The SQLite Tools research reports that opening FamilySearch Central performs a full linked-person version check and that
the `Modified` flag identifies people shown as changed. These observations are useful for a queue, but the timing and
behavior are version- and network-dependent.

## Implemented MCP MVP

`create_familysearch_sync_plan` creates a bounded, deterministic, read-only queue from the local database. Supported
selections are:

- `all_linked`: all rows with a FamilySearch ID
- `modified`: linked rows with `Modified=1`
- `orphan_candidates`: linked rows with an empty `fsVersion`

Each item contains the local RM ID, the person’s name, FamilySearch ID, status, version, and a stable operation ID.
Names are always included because RootsMagic cannot search by FS ID. Pagination prevents a full tree from being loaded
into one MCP response.

Example MCP call:

```json
{
  "selection": "modified",
  "limit": 100,
  "offset": 0
}
```

The result is a review plan. It reports `familysearch_writes=0` and `pending_manual_rm12` for every candidate.

## Recommended mass-sync workflow

1. Create a plan with `selection=modified` and process it in pages.
2. Open FamilySearch Central in RM12 and allow its scan to finish. Do not close the window early.
3. Use the RM12 changed-person filter and review each named person from the queue.
4. Transfer only explicitly approved facts, sources, or notes in RM12.
5. Re-read `Status`, `fsVersion`, and `Modified` through the MCP after the RM12 operation.
6. Store the plan, decisions, errors, and before/after metadata in the separate audit/proposal store.

## What is not implemented

- Direct FamilySearch API access or OAuth credentials.
- Automatic fact writes to FamilySearch.
- GUI automation of RM12.
- Direct updates to `FamilySearchTable` as a substitute for synchronization.
- Automatic conflict resolution, merges, deletions, or overwriting of existing facts.

## Future options

### RM12 staging import

If RM12 can export/import the desired FamilySearch scope into a separate staging database, the MCP can compare the
staging and working copies by FamilySearch ID and produce a three-way plan. This supports inbound analysis without an
API key, but completeness of imported sources, notes, media, and relationships must be measured first.

### FamilySearch API service

A separate FamilySearch MCP could provide direct read/write operations only after OAuth, application approval,
compatibility review, AI disclosure, data-retention, rate-limit, and user-approval requirements are satisfied. The
official API documentation states that applications need OAuth 2.0 access tokens and that compatibility is reviewed by
operation type. This is a separate project boundary, not an implicit extension of the RootsMagic MCP.

### GUI automation

Windows UI automation is a possible fallback, but it is fragile, version-dependent, interactive, and difficult to audit.
It must not be used until RM12 task behavior, failure recovery, and user-approval prompts are tested on a disposable copy.
