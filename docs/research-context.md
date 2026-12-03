# Bounded research context

`get_compact_person_context` builds a bounded context for one local person. It can include direct relationships,
configurable ancestor and descendant depths, source coverage, and related findings.

The query is read-only. `ancestor_depth`, `descendant_depth`, and `max_items` are bounded, so the complete family tree
is not automatically placed into an LLM context. The context contains no generated conclusion; facts and hypotheses
remain separate.
