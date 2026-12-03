# FamilySearch metadata

The supplied RootsMagic 12 database contains `FamilySearchTable` with:

`LinkID`, `LinkType`, `rmID`, `fsID`, `Modified`, `fsVersion`, `fsDate`, `Status`, `UTCModDate`, and `TreeID`.

The working copy contains 14,442 FamilySearch links. Current reports treat `Modified`, `fsVersion`, and `Status` as
read-only workflow metadata. A high `Modified` count or an empty `fsVersion` is a review signal, not proof of deletion,
merging, or an error.

`rmID` is resolved locally to a RootsMagic person. `fsID` is retained as an external identifier, but every report also
includes the person’s name because RootsMagic searches by name rather than by FS ID.

## Safety rules

- `rmID` is resolved only against the local database.
- `fsID` is an external identifier, not proof of current synchronization.
- `fsVersion`, `fsDate`, `Modified`, and `Status` are not modified by read-only analysis.
- Synchronization is performed through RootsMagic.
- The MCP must not report a FamilySearch change as synchronized unless it was confirmed outside the database.
