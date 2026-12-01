# FamilySearch-Metadaten

Die Tabelle `FamilySearchTable` wurde in der gelieferten RootsMagic-12-Datei verifiziert. Sie enthält:

`LinkID`, `LinkType`, `rmID`, `fsID`, `Modified`, `fsVersion`, `fsDate`, `Status`, `UTCModDate`, `TreeID`.

In der untersuchten Datei sind 14.442 Datensätze mit `Status = 4` vorhanden. Die externe RM12-Referenz beschreibt `Status=0` als Zuordnung über „Find matches“, `Status=4` als Import und `Status=5` als nicht mehr verwendet. Diese Zuordnung wird als dokumentierte Arbeitshypothese übernommen und noch mit Testfällen abgesichert.

Der neue read-only-Bericht findet in der reparierten Kopie 699 Datensätze mit `Modified=1` und 13.743 Datensätze mit leerem `fsVersion`. Diese 13.743 Datensätze werden ausdrücklich nur als Kandidaten ausgegeben. Die hohe Zahl ist ein Warnsignal gegen eine automatische Interpretation als gelöscht oder zusammengeführt und muss in RootsMagic/FamilySearch anhand von Stichproben geprüft werden.

Die konkrete Prüfung bestätigt außerdem: `KH8P-FKD` ist lokal mit PersonID 308 und `Sex=0` verknüpft; `GYPM-6PD` ist lokal mit PersonID 156 und `Sex=2` verknüpft. Nach dem RM12-Dictionary steht `Sex=2` für unbekannt. Die Information wird nur lesend verwendet und nicht in FamilySearch synchronisiert.

Die Referenz beschreibt `Modified=1` als Anzeige im RootsMagic-Filter „Person changed on FamilySearch“ und `fsVersion` als FamilySearch-Versionswert zur Änderungsprüfung. Ein leerer `fsVersion` kann auf eine Zusammenführung bzw. entfernte FamilySearch-Person hindeuten. Das ist ein Kandidat für einen read-only-Bericht, keine automatische Lösch- oder Reparaturregel.

Die offizielle FamilySearch-API verwendet für Änderungsvergleiche Ressourcen-Links, ETags und Change History. `fsVersion` darf daher nicht ohne Nachweis direkt mit einem HTTP-ETag gleichgesetzt werden.

## Sicherheitsregeln

- `rmID` wird ausschließlich lokal aufgelöst.
- `fsID` wird als vorhandene externe Kennung behandelt, nicht als Beweis einer aktuellen Synchronisierung.
- `fsVersion`, `fsDate`, `Modified` und `Status` werden nicht verändert.
- Synchronisierung erfolgt ausschließlich über RootsMagic.
- Der MCP-Server darf keine FamilySearch-Änderung als erfolgreich melden, wenn sie nicht außerhalb der Datenbank bestätigt wurde.
