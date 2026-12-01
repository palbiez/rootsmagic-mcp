# Schema-Kompatibilität

Der Phase-1-Adapter akzeptiert eine Datei nur, wenn die verifizierten Kern-Tabellen `PersonTable`, `NameTable`, `FamilyTable` und `ChildTable` vorhanden sind. Der Fingerprint wird über die sortierte Tabellen-/Spaltenstruktur gebildet.

Das ist eine Mindestprüfung, keine Behauptung vollständiger RootsMagic-12-Kompatibilität. Für produktive Nutzung müssen zusätzlich optionale Tabellen und ihre Spalten vor jeder Abfrage geprüft werden.

## Aktueller Befund

- Die bereitgestellte Datei erfüllt die Kernprüfung.
- Die vollständige Tabellen- und Spaltenliste ist in [database-schema.md](./database-schema.md) und [rootsmagic12.schema.json](../schemas/rootsmagic12.schema.json) dokumentiert.
- Es bestehen keine deklarativen Foreign Keys.
- Die `RMNOCASE`-Kollation ist erforderlich.
- Die ursprüngliche Kopie enthielt inkonsistente Namensindizes. Diese wurden auf der Arbeitskopie neu aufgebaut; der anschließende SQLite-Integritätscheck liefert `ok`. Das bestätigt die SQLite-Struktur, ersetzt aber nicht die Prüfung in RootsMagic.
