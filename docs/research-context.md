# Kompakter Forschungskontext

`get_compact_person_context` erstellt für eine lokale Person einen begrenzten Kontext aus Personendaten, direkten Beziehungen, einer konfigurierbaren Zahl von Vor-/Nachfahrengenerationen, Quellenabdeckung und zugehörigen Findings.

Die Abfrage ist read-only. `ancestor_depth`, `descendant_depth` und `max_items` sind begrenzt; dadurch wird nicht automatisch der gesamte Stammbaum in einen späteren LLM-Kontext geladen. Der Kontext enthält keine generierte Schlussfolgerung. Hypothesen und Fakten bleiben getrennt.
