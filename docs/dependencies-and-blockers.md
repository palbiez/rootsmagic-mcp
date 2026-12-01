# Abhängigkeiten und Blocker

## Bearbeitungsreihenfolge

1. Phase 0 liefert das verifizierte Schema und die Sicherheitsregeln.
2. Phase 1 baut darauf den read-only Adapter und die MCP-Grundfunktionen.
3. Phase 2 benötigt die verifizierten Familien-/Kind-Beziehungen aus Phase 0.
4. Phase 3 benötigt die bestätigten Quellen-, Zitat- und `Fields`-Strukturen.
5. Phase 4 benötigt Phase 2 und 3, damit Befunde auf Beziehungen und Belege verweisen können.
6. Phase 5 benötigt stabile MCP-Werkzeuge aus Phase 1–4 sowie einen erreichbaren Ollama-Endpunkt.
7. Phase 6 benötigt stabile Identifikatoren und Validierungsbefunde aus Phase 2–4.
8. Phase 7 bleibt bis zur unabhängigen Anwendungsprüfung und expliziten Freigabe deaktiviert.

## Aktuelle technische Blocker

- Die Datenbank meldet bei `PRAGMA integrity_check` einen fehlenden Eintrag im Index `idxSurnameGiven`. Die Kopie wird nicht automatisch repariert; Auswirkungen auf Suchabfragen müssen in Tests bewertet werden.
- Es sind keine SQLite-Fremdschlüssel deklariert. Beziehungen müssen daher über fachliche Schlüssel und Test-Fixtures abgesichert werden.
- Die Kodierung der strukturierten Felder `Fields`, `FieldDefs` und `DataRec` ist noch nicht vollständig dekodiert.
- Die exakte Bedeutung aller FamilySearch-Statuswerte ist nicht verifiziert.
- Phase 5 benötigt den konfigurierten Remote-Ollama-Endpunkt; ein lokaler Fallback auf `localhost` wird nicht angenommen.
- Schreiboperationen auf der Kopie sind technisch möglich, bleiben aber bis zur Erfüllung der in [database-write-invariants.md](./database-write-invariants.md) genannten Voraussetzungen deaktiviert.

Offene Rückfragen werden gesammelt und erst nach Abschluss des aktuellen Arbeitsdurchlaufs gemeinsam behandelt.
