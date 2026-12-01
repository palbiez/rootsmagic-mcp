# Abhängigkeiten und Blocker

## Bearbeitungsreihenfolge

1. Phase 0 liefert das verifizierte Schema und die Sicherheitsregeln.
2. Phase 1 baut darauf den read-only Adapter und die MCP-Grundfunktionen.
3. Phase 2 benötigt die verifizierten Familien-/Kind-Beziehungen aus Phase 0.
4. Phase 3 benötigt die bestätigten Quellen-, Zitat- und `Fields`-Strukturen; `FieldDefs`/`DataRec` sind für die aktuellen Abfragen nicht erforderlich und werden als spätere Erweiterung zurückgestellt.
5. Phase 4 benötigt Phase 2 und 3, damit Befunde auf Beziehungen und Belege verweisen können.
6. Phase 5 benötigt stabile MCP-Werkzeuge aus Phase 1–4 sowie einen erreichbaren Ollama-Endpunkt.
7. Phase 6 benötigt stabile Identifikatoren und Validierungsbefunde aus Phase 2–4.
8. Phase 7 arbeitet ausschließlich auf einer ausdrücklich benannten Arbeitskopie; eine zusätzliche externe Freigabe ist dafür nicht zwingend. Backup, Integritätsprüfung, Rollback und eine nachvollziehbare Bestätigung der konkreten Operation bleiben erforderlich.

## Aktuelle technische Blocker

- Der ursprüngliche Indexfehler ist behoben: Die Namensindizes wurden auf der Arbeitskopie neu aufgebaut und `PRAGMA integrity_check` liefert jetzt `ok`. Vor produktiven Änderungen bleibt eine Prüfung der reparierten Datei in RootsMagic erforderlich.
- Es sind keine SQLite-Fremdschlüssel deklariert. Beziehungen werden daher über fachliche Schlüssel, die verifizierten Fixtures und die bekannten RootsMagic-Sonderfälle abgesichert.
- `SourceTable.Fields` und `CitationTable.Fields` sind für das beobachtete XML-Format read-only dekodiert und per exaktem Roundtrip geprüft. `FieldDefs`, `DataRec` und `PayloadTable.DataRec` bleiben versionsabhängig, blockieren aber die aktuellen Milestones nicht.
- Die für die aktuellen read-only-Abfragen benötigte Bedeutung von `rmID`, `fsID`, `Modified`, `fsVersion`, `Status` und `Sex` ist anhand des RM12-Dictionarys und konkreter Datenproben ausreichend eingegrenzt. `TreeID` und die direkte Zuordnung zu FamilySearch-ETags bleiben bewusst unbeansprucht.
- Phase 5 benötigt den konfigurierten Remote-Ollama-Endpunkt; ein lokaler Fallback auf `localhost` wird nicht angenommen.
- Schreiboperationen auf der Kopie sind technisch möglich, sobald die in [database-write-invariants.md](./database-write-invariants.md) genannten Schutzprüfungen erfüllt sind; eine externe Freigabe ist bei einer ausdrücklich benannten Kopie nicht zwingend.

Die ursprünglichen Blocker für die aktuellen Milestones gelten damit als abgearbeitet. Die verbleibenden Punkte sind bewusst als spätere Erweiterungen bzw. fachliche Prüfungen einzelner Schreiboperationen eingeordnet.

Offene Rückfragen werden gesammelt und erst nach Abschluss des aktuellen Arbeitsdurchlaufs gemeinsam behandelt.
