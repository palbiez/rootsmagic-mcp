# Write protection and database invariants

The read-only adapter opens RootsMagic databases with `mode=ro`.

## Technical protections

- `PRAGMA query_only=ON` is set for every read-only connection.
- The database layer accepts only `SELECT`, `PRAGMA`, and read-only `WITH` queries.
- The RootsMagic `RMNOCASE` collation is registered locally and is not changed in the file.
- Experimental writers require a separate, explicitly named working copy.

## Domain protections

- No person, source, citation, FamilySearch link, or media reference is changed automatically.
- Unknown tables, columns, and binary/payload fields are not silently discarded.
- Every write requires a backup, schema/integrity checks, a change report, and rollback capability.
- Old values are checked inside the transaction to reject stale proposals.
- A successful SQLite integrity check does not replace opening and checking the copy in RootsMagic.
