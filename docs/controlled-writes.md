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

## Vorschlags- und Freigabeprotokoll

`ProposalStore` liegt in einer separaten SQLite-Datei und verändert die RootsMagic-Datei nicht. Für jeden
Vorschlag sind Vorher-/Nachher-Werte, Begründung und Status gespeichert. Die Funktionen `get`, `validate`, `approve`
und `reject` unterstützen die Vorschau und eine unabhängige Entscheidung; `proposal_audit` protokolliert Aktion,
Begründung und UTC-Zeitpunkt. `export` erzeugt eine JSON-Prüfliste für die manuelle RM12-Kontrolle. Vorschläge mit
`entity_type=familysearch` können für eine getrennte Warteschlange gefiltert werden.

Die fachliche RM12-Prüfung und eine konkrete Schreibfreigabe bleiben erforderlich. Namen müssen zusätzlich zu
FamilySearch-IDs dokumentiert werden, da RM12 nicht nach diesen IDs sucht.

## FamilySearch-Synchronisierung

Eine lokale SQLite-Änderung ist noch keine FamilySearch-Synchronisierung. Für RootsMagic 12 wurde keine unterstützte
CLI- oder lokale API-Schnittstelle gefunden, mit der der FamilySearch-Task zuverlässig aus dem MCP heraus gestartet
werden kann. Der sichere Ablauf bleibt daher:

1. MCP schreibt nur die ausdrücklich freigegebene Arbeitskopie und erstellt ein Backup.
2. Der Nutzer schließt und öffnet die Arbeitskopie in RM12 und prüft die Änderung.
3. Der Nutzer startet den FamilySearch-Task in RM12 selbst und bestätigt Zielperson, Änderung und Synchronisationsrichtung.
4. Der Nutzer prüft danach Status, Version und `Modified` in RM12; der MCP kann diese Werte anschließend wieder lesen.

Ein MCP-Trigger darf diesen RM12-Schritt erst ersetzen, wenn eine dokumentierte und getestete RootsMagic-Schnittstelle
vorliegt. Direkte Änderungen an `FamilySearchTable` würden keine FamilySearch-Synchronisierung auslösen und sind daher
nicht zulässig.

Der aktuelle `WriteExecutor` unterstützt zunächst nur Ortsnormalisierungen und ist noch nicht als MCP-Tool freigegeben. Das Anlegen fehlender Quellenverknüpfungen benötigt zusätzliche Regeln gegen doppelte Zitate und wird erst nach der Quellen-/Zitat-Analyse freigeschaltet.
