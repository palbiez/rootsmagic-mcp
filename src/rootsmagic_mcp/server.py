from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path

from .changes import export_normalized_place_copy
from .config import Settings
from .database.connection import ReadOnlyDatabase
from .repository import RootsMagicRepository
from .relationships import RelationshipRepository
from .sources import SourceRepository
from .validation import ValidationEngine
from .ollama import OllamaClient
from .dates import inspect_date
from .gov import GovClient
from .context import build_person_context
from .prompts import build_research_prompt, prompt_metrics
from .conclusions import validate_conclusion_structure
from .sync import create_familysearch_sync_plan as build_familysearch_sync_plan


def build_server(
    repository: RootsMagicRepository,
    ollama: OllamaClient | None = None,
    *,
    place_normalization_output: Path | None = None,
    gov_cache: Path | None = None,
):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("Install the project dependencies to run the MCP server") from exc

    mcp = FastMCP("rootsmagic-mcp")
    relationships = RelationshipRepository(repository.database)
    sources = SourceRepository(repository.database)
    validation = ValidationEngine(repository.database)
    if gov_cache is not None and gov_cache.resolve() == repository.database.path:
        raise ValueError("GOV cache must be separate from the RootsMagic database")
    gov = GovClient(gov_cache)

    @mcp.tool()
    def get_database_info() -> dict:
        """Return database compatibility, schema fingerprint and available tables."""
        return repository.database_info()

    @mcp.tool()
    def search_gov_places(locality: str, jurisdiction: str | None = None, limit: int = 20) -> dict:
        """Find exact names in GOV and flag candidates supported by a jurisdiction name.

        Sends only the supplied locality and jurisdiction to CompGen GOV. A
        candidate requires review before saving its GOV identifier in RootsMagic.
        """
        return gov.match(locality, jurisdiction, limit)

    @mcp.tool()
    def get_gov_place_history(gov_id: str) -> dict:
        """Return names and memberships with their original GOV period precision and sources."""
        return gov.history(gov_id)

    @mcp.tool()
    def get_gov_jurisdiction_at_date(
        gov_id: str, event_date: date, type_codes: list[int] | None = None,
    ) -> dict:
        """Look up GOV jurisdiction on an exact ISO date. Defaults to Kreis/Landkreis.

        An empty result signals a gap in GOV, not absence of a jurisdiction.
        """
        return gov.jurisdiction(gov_id, event_date, [32, 36] if type_codes is None else type_codes)

    @mcp.tool()
    def get_tree_statistics() -> dict:
        """Return counts of the supported RootsMagic record types."""
        return repository.tree_statistics()

    @mcp.tool()
    def search_persons(query: str, limit: int = 50) -> list[dict]:
        """Search primary and alternative name records without modifying the database."""
        return repository.search_persons(query, limit)

    @mcp.tool()
    def find_similar_event_places(
        min_similarity: float = 0.80,
        limit: int = 100,
        region_terms: list[str] | None = None,
        include_examples: bool | None = None,
        exclusion_terms: list[str] | None = None,
    ) -> dict:
        """Find similar but non-identical places used by person events, read-only.

        For a regional search, pass region_terms such as ["Ellwangen", "Jagstkreis",
        "Ostalbkreis"]. Both names must contain at least one of these words or
        phrases. The filter runs before ranking and limiting. Regional results
        are compact by default; set include_examples=true to add events and people.
        Set exclusion_terms to exclude homonyms by their jurisdiction.
        For safe renaming of a particular locality, use preview_event_place_normalization.
        """
        return repository.find_similar_event_places(
            min_similarity, limit, region_terms, include_examples, exclusion_terms
        )

    @mcp.tool()
    def preview_event_place_normalization(
        target_place_id: int,
        locality_aliases: list[str],
        confirmation_terms: list[str] | None = None,
        exclusion_terms: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Preview renames to the existing label at target_place_id, read-only.

        locality_aliases must match the complete first comma-separated component.
        Later components can confirm or exclude a jurisdiction, but never make a
        different locality or a site eligible. If confirmation_terms are given,
        an entry without any matching term is flagged for individual review.
        """
        return repository.preview_event_place_normalization(
            target_place_id, locality_aliases, confirmation_terms, exclusion_terms, limit, offset
        )

    if place_normalization_output is not None:
        @mcp.tool()
        def create_normalized_place_copy(
            target_place_id: int,
            expected_target_name: str,
            locality_aliases: list[str],
            approved_places: dict[int, str],
            confirmation_terms: list[str] | None = None,
            exclusion_terms: list[str] | None = None,
            offset: int = 0,
        ) -> dict:
            """After user review, save a new .rmtree copy at the configured path.

            Repeat the preview's arguments and provide the explicitly approved place
            IDs mapped to the exact old names on that page. Changes only eligible
            place labels and their normalized and reverse forms in the new copy.
            """
            report = repository.preview_event_place_normalization(
                target_place_id, locality_aliases, confirmation_terms, exclusion_terms, 100, offset
            )
            if report["new_name"] != expected_target_name:
                raise ValueError("Target place has changed since review")
            eligible = {
                place["place_id"]: place["old_name"] for place in report["places"]
                if place["status"] == "rename_candidate"
            }
            if not approved_places or not approved_places.items() <= eligible.items():
                raise ValueError("Every approved place ID and old name must match an eligible preview row")
            output = place_normalization_output.expanduser().resolve()
            changed = export_normalized_place_copy(
                repository.database, output, target_place_id, expected_target_name,
                [{"place_id": place_id, "old_name": name} for place_id, name in approved_places.items()],
            )
            return {"output_database": str(output), "renamed_places": changed}

    @mcp.tool()
    def get_person(person_id: int) -> dict | None:
        """Retrieve one person by the local RootsMagic identifier."""
        return repository.get_person(person_id)

    @mcp.tool()
    def get_family(family_id: int) -> dict | None:
        """Retrieve a family and its child links."""
        return repository.get_family(family_id)

    @mcp.tool()
    def get_person_by_familysearch_id(familysearch_id: str) -> list[dict]:
        """Resolve a locally stored FamilySearch identifier."""
        return repository.get_person_by_familysearch_id(familysearch_id)

    @mcp.tool()
    def get_parents(person_id: int) -> list[dict]:
        """Return verified parent links for a local person."""
        return relationships.parents(person_id)

    @mcp.tool()
    def get_children(person_id: int) -> list[dict]:
        """Return verified child links for a local person."""
        return relationships.children(person_id)

    @mcp.tool()
    def get_spouses(person_id: int) -> list[dict]:
        """Return spouse links derived from family records."""
        return relationships.spouses(person_id)

    @mcp.tool()
    def get_siblings(person_id: int) -> list[dict]:
        """Return siblings sharing a family link."""
        return relationships.siblings(person_id)

    @mcp.tool()
    def get_ancestors(person_id: int, depth: int = 4) -> list[dict]:
        """Traverse verified parent links up to a bounded generation depth."""
        return relationships.traverse(person_id, "ancestors", depth)

    @mcp.tool()
    def get_descendants(person_id: int, depth: int = 3) -> list[dict]:
        """Traverse verified child links up to a bounded generation depth."""
        return relationships.traverse(person_id, "descendants", depth)

    @mcp.tool()
    def find_relationship_path(start_person_id: int, end_person_id: int) -> dict:
        """Find a bounded path between two people using parent/child edges."""
        return relationships.relationship_path(start_person_id, end_person_id)

    @mcp.tool()
    def find_ancestor_collapses(person_id: int, depth: int = 20) -> list[dict]:
        """Find ancestors reached through multiple parent branches."""
        return relationships.ancestor_collapses(person_id, depth)

    @mcp.tool()
    def detect_relationship_cycles(person_id: int, depth: int = 20) -> list[list[int]]:
        """Detect bounded cycles in parent relationships."""
        return relationships.relationship_cycles(person_id, depth)

    @mcp.tool()
    def get_source(source_id: int) -> dict | None:
        """Retrieve one source without decoding opaque template fields."""
        return sources.get_source(source_id)

    @mcp.tool()
    def get_citation(citation_id: int) -> dict | None:
        """Retrieve one citation and its source name."""
        return sources.get_citation(citation_id)

    @mcp.tool()
    def get_source_template_fields(template_id: int) -> list[dict]:
        """Decode observed SourceTemplateTable.FieldDefs XML."""
        return sources.source_template_fields(template_id)

    @mcp.tool()
    def get_source_fields(source_id: int) -> list[dict]:
        """Decode observed XML fields from a source without modifying them."""
        return sources.source_fields(source_id)

    @mcp.tool()
    def get_citation_fields(citation_id: int) -> list[dict]:
        """Decode observed XML fields from a citation without modifying them."""
        return sources.citation_fields(citation_id)

    @mcp.tool()
    def inspect_rootsmagic_date(value: str | None, sort_date: int | None = None) -> dict:
        """Inspect a RootsMagic date conservatively and preserve its raw value."""
        return inspect_date(value, sort_date)

    @mcp.tool()
    def get_person_sources(person_id: int) -> list[dict]:
        """Return citations linked to a local person."""
        return sources.person_sources(person_id)

    @mcp.tool()
    def get_event_sources(event_id: int) -> list[dict]:
        """Return citations linked to an event fact."""
        return sources.event_sources(event_id)

    @mcp.tool()
    def get_person_source_coverage(person_id: int) -> dict:
        """Return read-only citation coverage for a person's event facts."""
        return sources.person_source_coverage(person_id)

    @mcp.tool()
    def get_person_evidence_matrix(person_id: int) -> list[dict]:
        """Return person events with linked citations and decoded quality."""
        return sources.person_evidence_matrix(person_id)

    @mcp.tool()
    def get_person_research_hypotheses(person_id: int) -> list[dict]:
        """Return deterministic, reviewable research prompts from evidence gaps."""
        return sources.person_research_hypotheses(person_id)

    @mcp.tool()
    def get_compact_person_context(
        person_id: int,
        ancestor_depth: int = 2,
        descendant_depth: int = 1,
        max_items: int = 25,
    ) -> dict:
        """Return a bounded local research context without loading the full tree."""
        return build_person_context(
            repository, relationships, sources, validation, person_id,
            ancestor_depth=ancestor_depth,
            descendant_depth=descendant_depth,
            max_items=max_items,
        )

    @mcp.tool()
    def build_person_research_prompt(
        person_id: int,
        focus: str = "Quellen und Beziehungen prüfen",
        ancestor_depth: int = 2,
        descendant_depth: int = 1,
        max_items: int = 25,
    ) -> dict[str, str]:
        """Build a reusable, fact-separated prompt from a bounded person context."""
        context = build_person_context(
            repository, relationships, sources, validation, person_id,
            ancestor_depth=ancestor_depth,
            descendant_depth=descendant_depth,
            max_items=max_items,
        )
        return build_research_prompt(context, focus)

    @mcp.tool()
    def estimate_person_prompt_size(
        person_id: int,
        focus: str = "Quellen und Beziehungen prüfen",
        ancestor_depth: int = 2,
        descendant_depth: int = 1,
        max_items: int = 25,
    ) -> dict:
        """Estimate the bounded research prompt size before model execution."""
        context = build_person_context(
            repository, relationships, sources, validation, person_id,
            ancestor_depth=ancestor_depth,
            descendant_depth=descendant_depth,
            max_items=max_items,
        )
        return prompt_metrics(build_research_prompt(context, focus))

    @mcp.tool()
    def validate_research_conclusion(conclusion: dict) -> dict:
        """Validate that an LLM conclusion separates facts, findings and hypotheses."""
        return validate_conclusion_structure(conclusion)

    @mcp.tool()
    def get_owner_citations(owner_type: int, owner_id: int) -> list[dict]:
        """Return citations for a polymorphic RootsMagic owner type and ID."""
        return sources.owner_citations(owner_type, owner_id)

    @mcp.tool()
    def decode_citation_quality(quality: str | None) -> dict:
        """Decode a RootsMagic three-character citation quality code."""
        return sources.decode_quality(quality)

    @mcp.tool()
    def get_familysearch_link_report(limit: int = 100) -> dict:
        """Return read-only FamilySearch status and orphan candidates."""
        return repository.familysearch_link_report(limit)

    @mcp.tool()
    def create_familysearch_sync_plan(
        selection: str = "modified",
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Create a paginated, read-only RM12-mediated FamilySearch batch plan."""
        return build_familysearch_sync_plan(repository, selection, limit, offset)

    @mcp.tool()
    def get_validation_report() -> dict:
        """Run bounded deterministic relationship and duplicate-name checks."""
        return validation.report()

    @mcp.tool()
    def get_findings(
        limit: int = 50,
        offset: int = 0,
        severity: str | None = None,
        category: str | None = None,
        person_id: int | None = None,
        branch_root_id: int | None = None,
        enabled_rules: list[str] | None = None,
    ) -> dict:
        """Return stable, paginated validation findings with optional filters."""
        return validation.findings(
            limit=limit,
            offset=offset,
            severity=severity,
            category=category,
            person_id=person_id,
            branch_root_id=branch_root_id,
            enabled_rules=enabled_rules,
        )

    @mcp.tool()
    def list_ollama_models() -> list[str]:
        """List models exposed by the configured Ollama endpoint."""
        if ollama is None:
            return []
        return ollama.list_models()

    @mcp.tool()
    def generate_with_ollama(model: str, prompt: str) -> str:
        """Generate text with an explicitly selected local Ollama model."""
        if ollama is None:
            raise RuntimeError("Ollama is not configured")
        return ollama.generate(model, prompt)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the RootsMagic read-only MCP server")
    parser.add_argument("--database", help="Path to a RootsMagic .rmtree database")
    parser.add_argument("--gov-cache", type=Path, help="Optional separate SQLite cache for GOV")
    parser.add_argument(
        "--place-normalization-output", type=Path,
        help="Enable creation of one normalized copy at this new .rmtree path",
    )
    args = parser.parse_args()
    settings = Settings.from_env(args.database)
    repository = RootsMagicRepository(ReadOnlyDatabase(settings.database_path))
    build_server(
        repository, OllamaClient(settings.ollama_base_url),
        place_normalization_output=args.place_normalization_output,
        gov_cache=args.gov_cache,
    ).run()


if __name__ == "__main__":
    main()
