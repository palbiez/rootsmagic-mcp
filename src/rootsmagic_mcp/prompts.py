from __future__ import annotations

import json
import math
from typing import Any


def build_research_prompt(context: dict[str, Any], focus: str = "Quellen und Beziehungen prüfen") -> dict[str, str]:
    """Build a reusable prompt without adding facts to the local context."""
    if not focus.strip():
        raise ValueError("focus must not be empty")
    payload = json.dumps(context, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    system = (
        "Du analysierst genealogische Daten vorsichtig. Trenne bestätigte Fakten, "
        "deterministische Findings und offene Hypothesen. Erfinde keine Personen, "
        "Daten, Quellen oder Beziehungen. Schlage keine Datenbankänderung ohne "
        "explizite Freigabe vor."
    )
    user = f"Aufgabe: {focus}\n\nLokaler Kontext (unverändert, begrenzt):\n{payload}"
    return {"system": system, "user": user}


def prompt_metrics(prompt: dict[str, str]) -> dict[str, Any]:
    """Estimate prompt size using a transparent, model-independent heuristic."""
    sections = {name: len(value) for name, value in prompt.items()}
    characters = sum(sections.values())
    return {
        "characters": characters,
        "approximate_tokens": math.ceil(characters / 4),
        "sections": sections,
        "estimation": "characters divided by four; model tokenizer may differ",
    }
