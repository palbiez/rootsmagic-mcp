# Verified RootsMagic 12 schema

The supplied `albiez_weniger.rmtree` working copy was examined on 1 December 2026. It starts with the SQLite header
`SQLite format 3`.

## Database metadata

- `application_id`: `0`
- `user_version`: `0`
- `journal_mode`: `delete`
- Required collation: `RMNOCASE`
- Schema fingerprint (SHA-256): `34a022991fd8a3ba9df1371c9172ce7f3fe3acdacd0b3cc03bfba5e5353bbb0b`
- SQLite foreign keys are not declared; relationships use ID columns and indexes.
- Inconsistent name indexes were rebuilt with `REINDEX` on the working copy. Table contents were not changed by that repair.
- The repaired working copy passed `PRAGMA integrity_check` with `ok`.

## Tables

The database contains 31 tables:

`AddressLinkTable`, `AddressTable`, `AncestryTable`, `ChildTable`, `CitationLinkTable`, `CitationTable`, `ConfigTable`,
`DNATable`, `EventTable`, `ExclusionTable`, `FactTypeTable`, `FamilySearchTable`, `FamilyTable`, `FANTable`,
`FANTypeTable`, `GroupTable`, `HealthTable`, `MediaLinkTable`, `MultimediaTable`, `NameTable`, `PayloadTable`,
`PersonTable`, `PlaceTable`, `RoleTable`, `SourceTable`, `SourceTemplateTable`, `TagTable`, `TaskLinkTable`,
`TaskTable`, `URLTable`, and `WitnessTable`.

The machine-readable overview for the core phases is in [rootsmagic12.schema.json](../schemas/rootsmagic12.schema.json).
Additional tables and columns must be verified before a feature relies on them.

## Data snapshot

The private working copy contains 14,442 people, 6,675 families, 37,883 events, 4 sources, 4 citations, 2 media
objects, and 14,442 FamilySearch links. These figures are a private snapshot and must not be copied into public tests.
