# Verifizierte Beziehungen

RootsMagic 12 deklariert in der gelieferten Datei keine SQLite-Fremdschlüssel. Beziehungen werden deshalb als fachliche Beziehungen dokumentiert und müssen gegen Spaltennamen, Indizes und Datensätze validiert werden.

| Beziehung | Verknüpfung |
|---|---|
| Person – Name | `NameTable.OwnerID -> PersonTable.PersonID`; primärer Name über `IsPrimary` |
| Familie – Vater/Mutter | `FamilyTable.FatherID` und `MotherID -> PersonTable.PersonID` |
| Familie – Kind | `ChildTable.FamilyID -> FamilyTable.FamilyID`; `ChildID -> PersonTable.PersonID` |
| Ereignis – Person/Familie | `EventTable.OwnerType`, `OwnerID` und optional `FamilyID` |
| Ereignis – Ort | `EventTable.PlaceID -> PlaceTable.PlaceID` |
| Ereignis – Zeugenschaft | `WitnessTable.EventID -> EventTable.EventID`; `PersonID -> PersonTable.PersonID` |
| Zitat – Quelle | `CitationTable.SourceID -> SourceTable.SourceID` |
| Zitat – Eigentümer | `CitationLinkTable.CitationID` plus `OwnerType`/`OwnerID` |
| Medien – Eigentümer | `MediaLinkTable.MediaID` plus `OwnerType`/`OwnerID` |
| FamilySearch – lokal | `FamilySearchTable.rmID -> PersonTable.PersonID` und `fsID` als externe Kennung |
| Ancestry – lokal | `AncestryTable.rmID` mit `anID` als externe Kennung |

`OwnerType` ist ein polymorpher Verweis. Seine zulässigen Werte werden nicht aus erfundenen Konstanten abgeleitet, sondern müssen pro RootsMagic-Version aus vorhandenen Datensätzen und Tests ermittelt werden.

## Unbekannte oder nicht deklarierte Strukturen

- Es gibt keine deklarierte Foreign-Key-Prüfung.
- `Fields`, `FieldDefs`, `DataRec` und `PayloadTable.DataRec` sind versionsabhängige strukturierte Felder; ihr Format ist in Phase 0 noch nicht vollständig dekodiert.
- `SortDate` ist eine interne Sortierzahl, kein allgemein verwendbares Unix-Zeitformat.
- `RMNOCASE` muss beim Öffnen registriert werden; ohne diese Kollation schlagen Abfragen fehl.
