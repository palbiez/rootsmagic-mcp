from __future__ import annotations

from typing import Any

from .relationships import RelationshipRepository
from .repository import RootsMagicRepository
from .sources import SourceRepository
from .validation import ValidationEngine


def build_person_context(
    repository: RootsMagicRepository,
    relationships: RelationshipRepository,
    sources: SourceRepository,
    validation: ValidationEngine,
    person_id: int,
    *,
    ancestor_depth: int = 2,
    descendant_depth: int = 1,
    max_items: int = 25,
) -> dict[str, Any]:
    """Build a bounded, local-only research context for one person."""
    max_items = max(1, min(max_items, 100))
    person = repository.get_person(person_id)
    if person is None:
        return {"person_id": person_id, "found": False}
    bounded = lambda rows: rows[:max_items]
    return {
        "person_id": person_id,
        "found": True,
        "person": person,
        "parents": bounded(relationships.parents(person_id)),
        "spouses": bounded(relationships.spouses(person_id)),
        "children": bounded(relationships.children(person_id)),
        "ancestors": bounded(relationships.traverse(person_id, "ancestors", ancestor_depth)),
        "descendants": bounded(relationships.traverse(person_id, "descendants", descendant_depth)),
        "source_coverage": sources.person_source_coverage(person_id),
        "findings": bounded(validation.findings(person_id=person_id)["items"]),
        "limits": {
            "ancestor_depth": max(0, min(ancestor_depth, 20)),
            "descendant_depth": max(0, min(descendant_depth, 20)),
            "max_items": max_items,
        },
    }
