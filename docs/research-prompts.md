# Reusable research prompts

`build_person_research_prompt` creates a reusable prompt structure from `get_compact_person_context` with separate
`system` and `user` sections.

The template requires a model to keep confirmed data, deterministic findings, and open hypotheses separate. It does not
generate genealogical facts, change the database, or bypass the bounded-context limits.

`estimate_person_prompt_size` also reports character count, a transparent token approximation, and section sizes. This
estimate is not a model-specific tokenizer, but it is useful for an early context-limit check.
