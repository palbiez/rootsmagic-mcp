# Verified relationships

The supplied RootsMagic 12 database declares no SQLite foreign keys. Relationships are therefore domain relationships
that must be validated against column names, indexes, and records.

| Relationship | Link |
|---|---|
| Person – name | `NameTable.OwnerID -> PersonTable.PersonID`; primary name via `IsPrimary` |
| Family – father/mother | `FamilyTable.FatherID` and `MotherID -> PersonTable.PersonID` |
| Family – child | `ChildTable.FamilyID -> FamilyTable.FamilyID`; `ChildID -> PersonTable.PersonID` |
| Event – person/family | `EventTable.OwnerType`, `OwnerID`, and optional `FamilyID` |
| Event – place | `EventTable.PlaceID -> PlaceTable.PlaceID` |
| Event – witness | `WitnessTable.EventID -> EventTable.EventID`; `PersonID -> PersonTable.PersonID` |
| Citation – source | `CitationTable.SourceID -> SourceTable.SourceID` |
| Citation – owner | `CitationLinkTable.CitationID` plus `OwnerType`/`OwnerID` |
| Media – owner | `MediaLinkTable.MediaID` plus `OwnerType`/`OwnerID` |
| FamilySearch – local | `FamilySearchTable.rmID -> PersonTable.PersonID`; `fsID` is the external identifier |
| Ancestry – local | `AncestryTable.rmID`; `anID` is the external identifier |

`OwnerType` is polymorphic. Its allowed values are derived from records and tests for the relevant RootsMagic version,
not from invented constants.

The external RM12 reference describes `ChildTable.RelFather` and `RelMother` as 0 birth, 1 adopted, 2 stepchild,
3 foster child, 4 related, 5 guardian, 6 sealed, and 7 unknown. These values are treated as tested hypotheses and are
not presented as declared SQLite foreign keys.

Multiple parents, missing parents, multiple spouses, and children with multiple partners are valid real-world cases.
They must be reported as contextual findings rather than automatic database errors.
