# Schema compatibility

The Phase 1 adapter accepts a file only when the verified core tables `PersonTable`, `NameTable`, `FamilyTable`, and
`ChildTable` are present. The fingerprint is calculated from the sorted table and column structure.

This is a minimum check, not a claim of complete RootsMagic 12 compatibility. Optional tables and columns must be
checked before every feature that depends on them.

## Current findings

- The supplied working copy passes the core check.
- The complete table and column inventory is documented in [database-schema.md](./database-schema.md) and
  [rootsmagic12.schema.json](../schemas/rootsmagic12.schema.json).
- Declarative foreign keys are absent.
- `RMNOCASE` is required.
- Inconsistent name indexes were rebuilt on the working copy; the subsequent SQLite integrity check returned `ok`.
  This confirms SQLite consistency but does not replace checking the file in RootsMagic.
