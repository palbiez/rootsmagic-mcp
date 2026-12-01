# Kontrollierte Schreiboperationen

Künftige Schreibfunktionen umfassen unter anderem:

- Normalisierung von `PlaceTable.Name` und `PlaceTable.Normalized`.
- Vorschläge zum Anlegen fehlender `CitationLinkTable`-Verbindungen.
- Weitere klar abgegrenzte, reversible Korrekturen nach Schema- und RootsMagic-Prüfung.

Für neue `CitationLinkTable`-Verbindungen müssen `CitationID`, der polymorphe `OwnerType`/`OwnerID`-Schlüssel, die Qualitätsangabe und bereits vorhandene Links geprüft werden. Ein fehlender Texttreffer allein ist kein ausreichender Änderungsgrund.

Die read-only-Funktion `get_person_evidence_matrix` liefert für jede Ereignis-Tatsache einer Person den Rohdatensatz, die verknüpften Zitate und eine dekodierte Darstellung des dreistelligen Qualitätscodes. Ereignisse ohne Zitat werden als `uncited` ausgewiesen. Diese Matrix ist eine Evidenzübersicht und keine automatische Aussage über Wahrheit oder Fehler; Schreibvorschläge müssen weiterhin separat geprüft und protokolliert werden.

## Ablauf

1. Read-only-Analyse erkennt einen möglichen Änderungsbedarf.
2. Der Server erzeugt einen Vorschlag mit Datensatz-ID, altem Wert, neuem Wert, Begründung und Quellen.
3. Der Nutzer prüft eine Vorher-/Nachher-Vorschau.
4. Vor dem Schreiben wird eine SQLite-Sicherung außerhalb der Datenbankdatei erzeugt.
5. Die Operation muss ausdrücklich auf eine benannte Arbeitskopie zielen und nachvollziehbar bestätigt werden; eine zusätzliche unabhängige Freigabe ist dafür nicht zwingend.
6. Die Operation prüft, dass die alten Werte noch unverändert sind (Stale-Proposal-Schutz).
7. Die Transaktion wird atomar ausgeführt und danach mit `PRAGMA integrity_check` geprüft.
8. Bei Fehlern wird zurückgerollt; die Sicherung bleibt zur manuellen Wiederherstellung erhalten.
9. RootsMagic muss die geänderte Kopie öffnen und fachlich prüfen, bevor eine Funktion als stabil gilt.

Der aktuelle `WriteExecutor` unterstützt zunächst nur Ortsnormalisierungen und ist noch nicht als MCP-Tool freigegeben. Das Anlegen fehlender Quellenverknüpfungen benötigt zusätzliche Regeln gegen doppelte Zitate und wird erst nach der Quellen-/Zitat-Analyse freigeschaltet.
