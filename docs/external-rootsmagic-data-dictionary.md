# Externe RootsMagic-Referenzen und Übertragbarkeit

## Quellen

- [RM Data Dictionary – SQLite Tools for RootsMagic](https://sqlitetoolsforrootsmagic.com/rm-data-dictionary/)
- [RM12 Data Dictionary – Google Spreadsheet](https://docs.google.com/spreadsheets/d/1VenU0idUAmkbA9kffazvj5RX_dZn6Ncn/edit?gid=552819953#gid=552819953)
- [SQLite Tools for RootsMagic](https://sqlitetoolsforrootsmagic.com/)

Die Website beschreibt das RM12-Dictionary als aktives, gemeinschaftlich gepflegtes Projekt. Die Tabelle wurde am 1. Dezember 2026 über den öffentlichen CSV-Export gelesen. Sie ist eine wertvolle technische Referenz, aber keine alleinige Autorität: Angaben mit dem Hinweis „Not Implemented“, Versionsannahmen und nicht reproduzierbare Beobachtungen müssen gegen die lokale Datei und RootsMagic geprüft werden.

## Erkenntnisse mit unmittelbarem Nutzen

### Beziehungen

- `PersonTable.ParentID` und `PersonTable.SpouseID` verweisen auf eine `FamilyTable.FamilyID` und spiegeln den zuletzt angezeigten Kontext wider. Sie sind deshalb nicht die vollständige Beziehungsquelle.
- Die belastbare Kindverknüpfung bleibt `ChildTable.ChildID -> PersonTable.PersonID` und `ChildTable.FamilyID -> FamilyTable.FamilyID`.
- `ChildTable.RelFather` und `RelMother` sind Beziehungstypen: `0` Geburt, `1` adoptiert, `2` Stiefkind, `3` Pflegekind, `4` verwandt, `5` Vormund, `6` gesiegelt, `7` unbekannt.
- `ChildOrder=0` und `ChildOrder=1000` haben eine RootsMagic-spezifische Bedeutung; die Sortierung darf nicht pauschal als normales Reihenfolgefeld interpretiert werden.
- `FamilyTable.FatherLabel` und `MotherLabel` unterstützen Vater/Mutter, Ehemann/Ehefrau, Partner sowie benutzerdefinierte Bezeichnungen.

Diese Angaben bestätigen die aktuelle Implementierung: Die Beziehungssuche verwendet `ChildTable` und nicht `PersonTable.ParentID` oder `SpouseID` als alleinige Quelle.

### Ereignisse und Orte

- `EventTable.OwnerType=0` bedeutet Person und `OwnerType=1` Familie.
- `EventTable.OwnerID` wird abhängig von `OwnerType` gegen `PersonTable.PersonID` oder `FamilyTable.FamilyID` aufgelöst.
- `EventTable.FamilyID` wird für familienbezogene Zuordnungen wie Adoption oder Siegelung verwendet.
- `PlaceID` bezeichnet den Ort, `SiteID` einen zugeordneten Place-Detail-Datensatz.

Das ist wichtig für Ortsnormalisierung: `PlaceTable` darf nicht isoliert geändert werden, ohne die Verwendung durch `EventTable`, Place Details und gegebenenfalls Task-/Medienlinks zu berücksichtigen.

### Quellen, Zitate und fehlende Verknüpfungen

- `CitationLinkTable.CitationID` verweist auf `CitationTable.CitationID`.
- `OwnerType` wird laut Dictionary unter anderem so verwendet: `0` Person, `1` Familie, `2` Ereignis, `6` Task, `7` Name, `19` Association.
- `OwnerID` wird entsprechend polymorph aufgelöst.
- `Quality` ist ein dreistelliger Code: Information (`P` primär / `S` sekundär / `~` unbekannt), Evidence (`D` direkt / `I` indirekt / `N` negativ / `~` unbekannt), Source (`O` Original / `X` Derivat / `~` unbekannt).
- `CitationTable.Fields` und `SourceTable.Fields` werden als XML-artige strukturierte Felder beschrieben. Das bestätigt die geplante Roundtrip-Prüfung, ersetzt aber noch keinen Decoder.

Damit kann die geplante Erkennung fehlender Quellenverknüpfungen präziser werden: Vor dem Anlegen eines Links müssen `CitationID`, `OwnerType`, `OwnerID` und ein möglicher bestehender Link geprüft werden; der Link darf nicht nur anhand eines Textvergleichs erzeugt werden.

### FamilySearch

- `rmID` ist bei `LinkType=0` die lokale `PersonTable.PersonID`.
- `fsID` ist die Kennung der verknüpften Person im FamilySearch Family Tree.
- `Modified=1` bedeutet, dass RootsMagic die Person im Filter „Person changed on FamilySearch“ führt; das Zurücksetzen erfolgt über RootsMagic.
- `fsVersion` ist ein von FamilySearch gelieferter Versionswert zur Erkennung von Änderungen. Ein leerer Wert kann auf eine durch Zusammenführung entfernte Person hinweisen.
- `Status=0` steht für eine Zuordnung über „Find matches“, `Status=4` für einen Import; `5` wird als nicht mehr verwendet beschrieben.
- `TreeID` ist im Dictionary als nicht implementiert/leer dokumentiert und wird daher nicht als verlässliche FamilySearch-Tree-ID behandelt.

Die offizielle FamilySearch-Dokumentation beschreibt für denselben Zweck Ressourcen-Links, ETags und Change History. Die RootsMagic-Felder sind daher als lokale Cache-/Workflowfelder zu behandeln, nicht als direkte API-Spalten.

## Neue Prüfungen für das Projekt

1. Beziehung-Fixtures mit den vom Nutzer genannten Personenkennungen prüfen und die erwarteten `ChildTable`-Kanten dokumentieren.
2. Tests für die bekannten `RelFather`-/`RelMother`-Werte ergänzen; `SourceTemplateTable.FieldDefs` ist inzwischen separat dekodierbar. Bereichsdaten und unbekannte `DataRec`-/Payload-Formate bleiben spätere Erweiterungen.
3. Für `CitationLinkTable` eine polymorphe Owner-Auflösung und Duplikatprüfung implementieren.
4. Einen read-only-Bericht für verwaiste FamilySearch-Verknüpfungen verwenden: `fsVersion=''` als Kandidat, nicht als automatische Löschentscheidung. Die Arbeitskopie enthält 13.743 solche Kandidaten bei 14.442 FamilySearch-Zeilen; die ungewöhnlich hohe Quote verlangt eine Stichprobenprüfung.
5. `Modified`, `fsVersion` und `Status` nur lesend auswerten; Änderungen weiterhin RootsMagic überlassen.
6. Beim Schreiben von Orten alle referenzierenden Linktabellen und einen Vorher-/Nachher-Bericht berücksichtigen.

Die echte Kopie bestätigt das beobachtete XML-Format zusätzlich: Alle 4 Quellenfelder und alle 4 Citation-Felder wurden dekodiert; die erneute Kodierung war bytegenau identisch. `SourceTemplateTable.FieldDefs` wird als eigenes XML-Format mit bekannten und unbekannten Feldknoten dekodiert. In der geprüften Kopie enthält `PayloadTable` keine Zeilen; eine allgemeine Payload-`DataRec`-Interpretation ist daher weiterhin nicht bestätigt.

## Nicht ungeprüft übernehmen

- Aussagen, die als „Not Implemented“ markiert sind.
- Die Annahme, dass `ParentID`/`SpouseID` alle Beziehungen abbilden.
- Eine direkte Gleichsetzung von `fsVersion` mit einem HTTP-ETag.
- Ein automatisches Reparieren oder Löschen von FamilySearch-Links aufgrund eines einzelnen Feldwerts.
- Schreiboperationen in `Fields`, `FieldDefs`, `DataRec` oder Payload-Spalten ohne Roundtrip-Test.
