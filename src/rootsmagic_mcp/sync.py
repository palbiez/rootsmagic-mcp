from __future__ import annotations

from typing import Any

from .repository import RootsMagicRepository


def create_familysearch_sync_plan(
    repository: RootsMagicRepository,
    selection: str = "modified",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Create a reviewable batch plan without changing RM12 or FamilySearch."""
    batch = repository.familysearch_sync_batch(selection, limit, offset)
    return {
        "plan_version": "1.0",
        "selection": selection,
        "mode": batch["mode"],
        "read_only": True,
        "total_candidates": batch["total"],
        "batch": batch,
        "summary": {
            "persons_in_batch": len(batch["items"]),
            "pending_manual_rm12": len(batch["items"]),
            "automatic_operations": 0,
            "familysearch_writes": 0,
        },
        "next_steps": [
            "Open FamilySearch Central in RootsMagic 12 and let the scan finish.",
            "Use the corresponding Person Tools filter and review each named person.",
            "Perform approved transfers in RootsMagic 12 and record the result.",
            "Read the FamilySearch metadata again after the RM12 task completes.",
        ],
    }
