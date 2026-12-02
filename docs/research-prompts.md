# Wiederverwendbare Forschungsprompts

`build_person_research_prompt` baut aus `get_compact_person_context` eine wiederverwendbare Prompt-Struktur mit getrennten `system`- und `user`-Anteilen.

Die Schablone verpflichtet ein späteres Modell, bestätigte Daten, deterministische Findings und offene Hypothesen getrennt zu behandeln. Sie erzeugt selbst keine genealogischen Fakten, verändert keine Datenbank und übernimmt die Begrenzungen des kompakten Kontexts.

`estimate_person_prompt_size` liefert zusätzlich Zeichenanzahl, transparente Token-Näherung und Abschnittsgrößen. Die Näherung ersetzt keinen modellspezifischen Tokenizer, reicht aber für eine Vorab-Grenzprüfung.
