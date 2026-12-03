# Validation findings

`get_findings` provides a read-only, deterministic, paginated view of current checks.

Every finding contains a stable `finding_id`, `severity`, `category`, a readable message, affected `person_ids`, and
`reference_ids`. Supported severities are:

- `error`: a verified structural conflict, such as a relationship cycle.
- `review`: a condition requiring review, such as identical primary names.
- `info`: documented incompleteness without an automatic error claim, such as only one recorded parent.

The query supports `limit`, `offset`, `severity`, `category`, `person_id`, `branch_root_id`, and `enabled_rules`.
Current rule IDs are `relationship.cycle`, `person.same_primary_name`, and `family.missing_parent`. Sorting is stable
by severity, category, and `finding_id`, so pages remain reproducible while the data is unchanged.

Multiple parents, divorces, multiple partnerships, or one recorded parent are deliberately contextual findings rather
than automatic hard errors. Automatic FamilySearch merges are outside this read-only check.

## Similar event places

`find_similar_event_places` is a separate read-only candidate search for places used by person events. It compares
distinct place names after conservative case, accent, punctuation, and whitespace normalization. It does not decide
that two places are the same and it never changes `PlaceTable` or `EventTable`.

Example prompt:

```text
Suche mit `find_similar_event_places` nach ähnlichen, aber nicht identischen Orten der Lebensereignisse.
Prüfe insbesondere Varianten wie „Dettingen“ und „Dettlingen“ und gib Namen, Orts-IDs, Ähnlichkeitswert sowie
betroffene Personen mit Namen und Ereignis-IDs aus.
```

The result is a review list with `place_a`, `place_b`, a similarity value, event count, and example events. The
similarity threshold defaults to `0.80` and can be adjusted, for example with `min_similarity=0.75`. A lower threshold
finds more candidates but also produces more false positives. Candidate pairs must be checked against the historical
context, sources, jurisdictions, dates, and the actual RootsMagic place hierarchy before any normalization is proposed.
