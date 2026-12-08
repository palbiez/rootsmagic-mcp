# Controlled write operations

Potential future write operations include place normalization, missing citation-link proposals, and other narrowly
defined reversible corrections after schema and RootsMagic checks.

New `CitationLinkTable` links require checking `CitationID`, the polymorphic `OwnerType`/`OwnerID` key, quality, and
existing links. A missing text match alone is not a sufficient reason to create a link.

## Workflow

1. Read-only analysis identifies a possible correction.
2. The server creates a proposal with record ID, old value, new value, reason, and references.
3. The user reviews a before/after preview.
4. A SQLite backup is created outside the database file.
5. The operation targets a named working copy and requires explicit approval.
6. Old values are checked again to reject stale proposals.
7. An atomic transaction is executed and checked with `PRAGMA integrity_check`.
8. Errors roll back; the backup remains available for manual recovery.
9. RootsMagic must open and validate the changed copy before the operation is considered stable.

## Proposal and approval audit

`ProposalStore` uses a separate SQLite file and never changes the RootsMagic database. It stores before/after values,
reason, and status. `get`, `validate`, `approve`, and `reject` support independent review; `proposal_audit` records
the action, reason, and UTC timestamp. `export` creates a JSON review file for RM12. Proposals with
`entity_type=familysearch` can be filtered into a separate queue.

Names must be recorded alongside FamilySearch IDs because RootsMagic does not search by FS ID.

## FamilySearch synchronization

A local SQLite change is not a FamilySearch synchronization. No supported RootsMagic 12 CLI or local API has been found
that reliably starts the FamilySearch task from MCP. The safe workflow is therefore:

1. MCP writes only the explicitly approved working copy and creates a backup.
2. The user closes and reopens the copy in RM12 and reviews the change.
3. The user starts the FamilySearch task in RM12 and confirms target, change, and direction.
4. The user checks status, version, and `Modified` in RM12; MCP can read them afterward.

Direct changes to `FamilySearchTable` do not trigger synchronization and are not permitted as a substitute.

The current `WriteExecutor` is intentionally not exposed as an MCP write tool. Missing citation links require additional
duplicate-prevention rules before they can be enabled.

For place labels, the MCP tool `preview_event_place_normalization` shows eligible renames for an existing target
place. The optional `create_normalized_place_copy` tool applies individually reviewed labels to a new database
file. The configured source is the snapshot for the copy and stays read-only. The export validates the old
labels, updates the display and sort names, and preserves place IDs and event links.
