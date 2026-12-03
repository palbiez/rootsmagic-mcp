# External RootsMagic references and applicability

## Sources

- [RM Data Dictionary – SQLite Tools for RootsMagic](https://sqlitetoolsforrootsmagic.com/rm-data-dictionary/)
- [RM12 Data Dictionary – Google Spreadsheet](https://docs.google.com/spreadsheets/d/1VenU0idUAmkbA9kffazvj5RX_dZn6Ncn/edit?gid=552819953#gid=552819953)
- [SQLite Tools for RootsMagic](https://sqlitetoolsforrootsmagic.com/)

The dictionary is an active community reference, not the sole authority. Claims marked “Not Implemented”, version
assumptions, and observations that cannot be reproduced must be checked against the local database and RootsMagic.

## Findings used by this project

- `ChildTable` is the reliable source for child-family relationships; `PersonTable.ParentID` and `SpouseID` are context fields, not complete relationship sources.
- `RelFather` and `RelMother` use the tested relationship values 0 birth, 1 adopted, 2 stepchild, 3 foster child, 4 related, 5 guardian, 6 sealed, and 7 unknown.
- `EventTable.OwnerType=0` resolves `OwnerID` to a person and `OwnerType=1` to a family. `PlaceID` identifies the place and `SiteID` a place-detail record.
- `CitationLinkTable` uses polymorphic `OwnerType`/`OwnerID`; duplicate checks are required before creating a link.
- `FamilySearchTable.rmID` is the local person ID and `fsID` the external FamilySearch identifier. `Modified`, `fsVersion`, and `Status` are local workflow/cache fields.
- `TreeID` is documented as empty or not implemented and is not treated as a reliable FamilySearch tree identifier.

## Current implementation impact

Source and citation fields pass exact round-trip tests. `SourceTemplateTable.FieldDefs` has a dedicated decoder. The
copy contains no `PayloadTable` rows, so a general Payload `DataRec` interpretation is not confirmed.

FamilySearch metadata is read-only. An empty `fsVersion` is a review candidate, not an automatic deletion or merge rule.
Direct changes to FamilySearch metadata are not a synchronization mechanism.

## Do not assume without a test

- `ParentID` and `SpouseID` represent all relationships.
- `fsVersion` is an HTTP ETag.
- A single field value proves that a FamilySearch link is obsolete.
- `Fields`, `FieldDefs`, `DataRec`, or payload fields can be written without a round-trip test.
