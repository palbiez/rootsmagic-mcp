# Validierungsbefunde

`get_findings` liefert eine read-only, deterministische und paginierte Sicht auf die aktuellen Prüfungen.

Jeder Befund enthält eine stabile `finding_id`, `severity`, `category`, eine verständliche Meldung, betroffene `person_ids` und `reference_ids`. Unterstützte Schweregrade sind:

- `error`: verifizierter struktureller Konflikt, zum Beispiel eine zyklische Eltern-Kind-Beziehung.
- `review`: prüfbedürftiger Hinweis, zum Beispiel gleiche primäre Namen bei mehreren Personen.
- `info`: dokumentierte Unvollständigkeit ohne automatische Fehlerbehauptung, zum Beispiel nur ein hinterlegtes Elternteil.

Die Abfrage unterstützt `limit`, `offset`, `severity`, `category`, `person_id`, `branch_root_id` und `enabled_rules`. Aktuelle Regel-IDs sind `relationship.cycle`, `person.same_primary_name` und `family.missing_parent`. Die Sortierung ist stabil nach Schweregrad, Kategorie und `finding_id`; dadurch bleiben Seiten bei unverändertem Datenbestand reproduzierbar.

Die Fälle aus PHI-138 werden damit bewusst nicht pauschal als Hard Error behandelt: mehrere Eltern, Scheidungen, mehrere Partnerschaften oder nur ein Elternteil sind zunächst Kontext-/Quellenbefunde. Automatische FamilySearch-Merges sind nicht Bestandteil dieser read-only-Prüfung.
