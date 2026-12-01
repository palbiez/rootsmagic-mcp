# FamilySearch-Metadaten

Die Tabelle `FamilySearchTable` wurde in der gelieferten RootsMagic-12-Datei verifiziert. Sie enthält:

`LinkID`, `LinkType`, `rmID`, `fsID`, `Modified`, `fsVersion`, `fsDate`, `Status`, `UTCModDate`, `TreeID`.

In der untersuchten Datei sind 14.442 Datensätze mit `Status = 4` vorhanden. Die Bedeutung der Statuswerte wird nicht ohne zusätzliche RootsMagic-Dokumentation behauptet.

## Sicherheitsregeln

- `rmID` wird ausschließlich lokal aufgelöst.
- `fsID` wird als vorhandene externe Kennung behandelt, nicht als Beweis einer aktuellen Synchronisierung.
- `fsVersion`, `fsDate`, `Modified` und `Status` werden nicht verändert.
- Synchronisierung erfolgt ausschließlich über RootsMagic.
- Der MCP-Server darf keine FamilySearch-Änderung als erfolgreich melden, wenn sie nicht außerhalb der Datenbank bestätigt wurde.
