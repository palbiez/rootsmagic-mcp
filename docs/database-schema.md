# Verifiziertes RootsMagic-12-Schema

Untersucht wurde die bereitgestellte Datei `albiez_weniger.rmtree` am 1. Dezember 2026. Die Datei beginnt mit dem SQLite-Header `SQLite format 3`.

## Datenbank-Metadaten

- `application_id`: `0`
- `user_version`: `0`
- `journal_mode`: `delete`
- erkannte Kollation: `RMNOCASE`
- Schema-Fingerprint (SHA-256): `34a022991fd8a3ba9df1371c9172ce7f3fe3acdacd0b3cc03bfba5e5353bbb0b`
- SQLite-Fremdschlüssel: nicht deklariert; Beziehungen werden über ID-Spalten und Indizes abgebildet.
- Die ursprüngliche Kopie hatte mehrere inkonsistente Namensindizes (`idxSurnameGiven`, `idxSurname` und `idxGiven`). Am 1. Dezember 2026 wurden die Indizes mit `REINDEX` neu aufgebaut; die Tabelleninhalte wurden dabei nicht verändert.
- Die reparierte Arbeitskopie besteht den anschließenden `PRAGMA integrity_check` mit `ok`. Vor der Reparatur wurde [albiez_weniger.before-index-repair-20261201.rmtree](../albiez_weniger.before-index-repair-20261201.rmtree) als Sicherung angelegt.

## Tabellen

Die Datei enthält 31 Tabellen:

`AddressLinkTable`, `AddressTable`, `AncestryTable`, `ChildTable`, `CitationLinkTable`, `CitationTable`, `ConfigTable`, `DNATable`, `EventTable`, `ExclusionTable`, `FANTable`, `FANTypeTable`, `FactTypeTable`, `FamilySearchTable`, `FamilyTable`, `GroupTable`, `HealthTable`, `MediaLinkTable`, `MultimediaTable`, `NameTable`, `PayloadTable`, `PersonTable`, `PlaceTable`, `RoleTable`, `SourceTable`, `SourceTemplateTable`, `TagTable`, `TaskLinkTable`, `TaskTable`, `URLTable`, `WitnessTable`.

Die maschinenlesbare Übersicht der für Phase 1–4 relevanten Tabellen liegt in [rootsmagic12.schema.json](../schemas/rootsmagic12.schema.json). Die zusätzlichen Tabellennamen wurden verifiziert; ihre vollständigen Spalten werden erst bei einer konkreten Funktion als Teil der jeweiligen Abhängigkeit freigegeben. Die Anwendung darf keine nicht dokumentierten Spalten voraussetzen.

## Verifizierte Größen

Die untersuchte Datenbank enthält 14.442 Personen, 6.675 Familien, 37.883 Ereignisse, 4 Quellen, 4 Zitate, 2 Medienobjekte und 14.442 FamilySearch-Verknüpfungen.

Diese Zahlen sind nur ein Snapshot der privaten Quelldatei und gehören nicht in öffentliche Tests oder Dokumentation mit Personendaten.
