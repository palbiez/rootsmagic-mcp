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
