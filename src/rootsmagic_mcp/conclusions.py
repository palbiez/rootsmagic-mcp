from __future__ import annotations

from typing import Any


def validate_conclusion_structure(conclusion: dict[str, Any]) -> dict[str, Any]:
    """Validate the reviewable shape of an LLM conclusion, not its truth."""
    required = ("facts", "findings", "hypotheses", "references")
    missing = [key for key in required if key not in conclusion]
    wrong_types = [key for key in required if key in conclusion and not isinstance(conclusion[key], list)]
    status = "acceptable" if not missing and not wrong_types else "needs_review"
    return {
        "status": status,
        "missing_sections": missing,
        "sections_with_wrong_type": wrong_types,
        "fact_count": len(conclusion.get("facts", [])) if isinstance(conclusion.get("facts"), list) else 0,
        "finding_count": len(conclusion.get("findings", [])) if isinstance(conclusion.get("findings"), list) else 0,
        "hypothesis_count": len(conclusion.get("hypotheses", [])) if isinstance(conclusion.get("hypotheses"), list) else 0,
        "reference_count": len(conclusion.get("references", [])) if isinstance(conclusion.get("references"), list) else 0,
        "truth_evaluation": "not_performed",
    }
