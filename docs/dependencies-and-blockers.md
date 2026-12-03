# Dependencies and blockers

## Delivery order

1. Phase 0 verifies the schema and safety rules.
2. Phase 1 builds the read-only adapter and MCP foundation.
3. Phase 2 depends on verified family and child relationships.
4. Phase 3 depends on verified source, citation, `Fields`, and FieldDefs structures.
5. Phase 4 combines relationship and evidence findings.
6. Phase 5 requires stable MCP tools and a reachable Ollama endpoint.
7. Phase 6 uses stable identifiers and validation findings to create controlled proposals.
8. Phase 7 operates only on an explicitly named working copy with backup, integrity checks, rollback, and a documented decision.

## Current status

- The inconsistent indexes found in the working copy were rebuilt with `REINDEX`; the latest integrity check is `ok`.
- SQLite foreign keys are not declared, so relationships are protected by domain keys, fixtures, and known RootsMagic cases.
- `SourceTable.Fields` and `CitationTable.Fields` are decoded and pass exact round-trip tests. `SourceTemplateTable.FieldDefs` is decoded as a separate XML format. Payload `DataRec` remains unconfirmed because the copy contains no `PayloadTable` rows.
- `rmID`, `fsID`, `Modified`, `fsVersion`, `Status`, and `Sex` are sufficiently constrained for current read-only reports. `TreeID` and direct FamilySearch ETags remain intentionally unused.
- Ollama is optional and must be reachable through the configured `OLLAMA_BASE_URL`.
- FamilySearch synchronization remains a RootsMagic task. No supported RootsMagic CLI/API for triggering it from MCP has been established.

The original blockers for the completed milestones are closed. Remaining work is limited to future format coverage,
additional write operations, and any newly verified RootsMagic integration interface.
