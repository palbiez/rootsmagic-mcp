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

Die externe RM12-Referenz nennt für `ChildTable.RelFather` und `RelMother` die Werte 0 Geburt, 1 adoptiert, 2 Stiefkind, 3 Pflegekind, 4 verwandt, 5 Vormund, 6 gesiegelt und 7 unbekannt. Für `CitationLinkTable.OwnerType` werden unter anderem 0 Person, 1 Familie, 2 Ereignis, 6 Task, 7 Name und 19 Association beschrieben. Diese Werte werden als Prüfhypothesen übernommen und gegen lokale Datensätze getestet; sie werden nicht als deklarierte SQLite-Fremdschlüssel ausgegeben.

## Verifizierte FamilySearch-Beziehungsprobe

Die vom Nutzer genannten FamilySearch-IDs wurden in der Arbeitskopie über `FamilySearchTable.fsID` aufgelöst. Die erwartete Kette ist in den lokalen Daten vorhanden:

- `G4XT-6Q6` (PersonID 1) hat als Eltern `G4XT-SPC` (PersonID 2) und `G4XT-4PH` (PersonID 3).
- `G4XT-SPC` hat als Eltern `G4XT-CDS` (PersonID 8) und `G4XT-VNC` (PersonID 6).
- `G4XT-4PH` hat als Eltern `G4XT-PYY` (PersonID 11) und `G4XT-D7R` (PersonID 7).

Die Zuordnung wurde über `ChildTable`/`FamilyTable` geprüft; die `RelFather`- und `RelMother`-Werte sind in diesem Datenausschnitt jeweils `0` (Geburt). Die IDs werden nur in dieser privaten Dokumentation genannt und nicht in öffentliche Testdaten übernommen.

Mehrere Eltern, ein fehlender Elternteil, mehrere Ehepartner sowie Kinder mit mehreren Partnern werden als zulässige reale Fallvarianten behandelt. Die Hinweise zu `KHNY-T1D`, `L5T5-3G9`, `L5T5-MFC` und `9JM9-8JB` sind daher keine pauschalen Datenbankfehler; sie müssen in der Validierung als Kontextbefunde bzw. mögliche FamilySearch-Synchronisationsstände ausgegeben werden.

## Unbekannte oder nicht deklarierte Strukturen

- Es gibt keine deklarierte Foreign-Key-Prüfung.
- `Fields`, `FieldDefs`, `DataRec` und `PayloadTable.DataRec` sind versionsabhängige strukturierte Felder; ihr Format ist in Phase 0 noch nicht vollständig dekodiert.
- `SortDate` ist eine interne Sortierzahl, kein allgemein verwendbares Unix-Zeitformat.
- `RMNOCASE` muss beim Öffnen registriert werden; ohne diese Kollation schlagen Abfragen fehl.
