# Schreibschutz und Datenbank-Invarianten

Phase 0 und Phase 1 arbeiten ausschließlich read-only.

## Technischer Schutz

- SQLite wird mit `mode=ro` geöffnet.
- `PRAGMA query_only=ON` wird für jede Verbindung gesetzt.
- Die Datenbank-Schicht akzeptiert nur `SELECT`, `PRAGMA` und read-only `WITH`-Abfragen.
- Die RootsMagic-Kollation `RMNOCASE` wird lokal registriert und nicht in der Datei verändert.

## Fachliche Schutzregeln

- Keine Person, Quelle, Citation, FamilySearch-Verknüpfung oder Medienreferenz wird automatisch geändert oder gelöscht.
- Unbekannte Tabellen, Spalten und Binär-/Payload-Felder werden nicht stillschweigend verworfen.
- Vor zukünftigen Schreiboperationen sind Backup, Schema-Fingerprint, Integritätsprüfung, ein nachvollziehbarer Änderungsbericht und eine Rollback-Möglichkeit erforderlich. Eine zusätzliche unabhängige Freigabe ist nicht zwingend, wenn die Operation ausdrücklich auf einer Arbeitskopie ausgeführt wird.
- Der ursprüngliche Integritätsbefund der gelieferten Kopie wurde vor weiteren Schreibtests durch einen gesicherten `REINDEX` behoben. Vor jedem künftigen fachlichen Schreibvorgang muss erneut ein Integritätscheck durchgeführt werden.
