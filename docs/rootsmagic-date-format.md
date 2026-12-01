# RootsMagic-Datumsfelder

Die Untersuchung zeigt, dass `EventTable.Date` nicht als ISO-Datum gespeichert wird. Beobachtete exakte Werte haben beispielsweise das Muster:

`D.+20150627..+00000000..`

`EventTable.SortDate` enthält dazu eine große 64-Bit-Sortierzahl. Der Sonderwert `9223372036854775807` wurde ebenfalls beobachtet. Bereichsdaten werden für dieses Projekt nicht vorausgesetzt. Ungefähre Werte werden als Jahreszahl und zusätzlicher Text behandelt; sie werden nicht automatisch in ein exaktes Kalenderdatum umgewandelt. Das verifizierte exakte Muster wird konservativ erkannt; unbekannte Varianten bleiben unverändert.

## Implementierungsregeln

- Originalwert und Sortierwert immer gemeinsam bewahren.
- Datumsstrings nicht durch `datetime.fromisoformat` interpretieren.
- Unbekannte Präfixe und Genauigkeitsmarker verlustfrei zurückgeben.
- Sortierwerte nur für Reihenfolge verwenden, nicht als Kalenderdatum ausgeben.
- Vor einer Normalisierung Tests mit exakten, ungefähren, Bereichs- und offenen Datumsangaben ergänzen.

Der MCP stellt mit `inspect_rootsmagic_date` eine konservative Inspektion bereit. Sie bewahrt den Originalwert, erkennt nur das bestätigte exakte Muster und kennzeichnet `9223372036854775807` als bekannten Leerwert-Sentinel. Unbekannte Varianten werden nicht als Kalenderdatum ausgegeben.

Die Arbeitskopie bestätigt für `KH8P-FKD` den Geburtseintrag `D.+17650113..+00000000..`, entsprechend dem 13. Januar 1765. Dieses Beispiel ist als Testfall dokumentiert; die Rohkodierung bleibt maßgeblich.
