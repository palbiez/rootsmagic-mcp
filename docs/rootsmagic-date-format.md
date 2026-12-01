# RootsMagic-Datumsfelder

Die Untersuchung zeigt, dass `EventTable.Date` nicht als ISO-Datum gespeichert wird. Beobachtete exakte Werte haben beispielsweise das Muster:

`D.+20150627..+00000000..`

`EventTable.SortDate` enthält dazu eine große 64-Bit-Sortierzahl. Der Sonderwert `9223372036854775807` wurde ebenfalls beobachtet. Die genaue interne Kodierung von ungefähren, offenen und Bereichsdaten ist noch nicht vollständig verifiziert.

## Implementierungsregeln

- Originalwert und Sortierwert immer gemeinsam bewahren.
- Datumsstrings nicht durch `datetime.fromisoformat` interpretieren.
- Unbekannte Präfixe und Genauigkeitsmarker verlustfrei zurückgeben.
- Sortierwerte nur für Reihenfolge verwenden, nicht als Kalenderdatum ausgeben.
- Vor einer Normalisierung Tests mit exakten, ungefähren, Bereichs- und offenen Datumsangaben ergänzen.

Die Phase-1-Abfragen geben Datumsfelder noch nicht als interpretierte Datumsobjekte aus. Das verhindert falsche genealogische Aussagen.
