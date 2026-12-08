# rootsmagic-mcp

Model Context Protocol server for RootsMagic 12 databases.

The project provides local-first genealogical research, evidence analysis, tree validation, duplicate detection,
bounded local-LLM workflows, and controlled correction proposals. It uses Python 3.13, the MCP Python SDK, SQLite,
and optional Ollama integration.

## Safety and privacy

- Read-only by default.
- The original RootsMagic database must never be modified during development; changes target an explicitly named working copy.
- Personal genealogical data, credentials, private database files, and backups are excluded from Git.
- FamilySearch synchronization remains mediated by RootsMagic.
- Database writes require a backup, schema and integrity checks, stale-value protection, rollback capability, and explicit approval.
- Direct changes to `FamilySearchTable` are not a substitute for a RootsMagic FamilySearch task.

## Current capabilities

- RootsMagic 12 schema discovery and compatibility checks.
- Read-only person, family, event, place, source, citation, and FamilySearch metadata access.
- Relationship traversal, cycle detection, duplicate-name findings, and missing-parent findings.
- Similar but non-identical event-place candidate detection with deterministic similarity scores and review examples.
- Source/citation decoding, FieldDefs decoding, evidence matrices, and research hypotheses.
- Bounded person contexts and reusable research prompts for local Ollama models.
- Structured conclusion validation that separates facts, findings, hypotheses, and references.
- Separate proposal storage with previews, validation, approval/rejection, audit logging, JSON export, and FamilySearch queues.
- Guarded working-copy corrections for explicitly approved name, date, and place changes.

## FamilySearch place IDs

`scan` looks up named RootsMagic places with a missing `PlaceTable.fsID` in FamilySearch Places and
writes a UTF-8 JSON Lines review plan. It queries ordinary places (`PlaceType = 0`) using the saved
name and, when different, the normalized name. The plan selects a FamilySearch Place Description
ID only when the returned full name matches and exactly one ID qualifies. It includes the
candidates and their historical periods for manual review.

```powershell
$env:PYTHONPATH = "src"
python -m rootsmagic_mcp.fs_places scan "tree.rmtree" "places.jsonl" --limit 50
python -m rootsmagic_mcp.fs_places apply "tree.rmtree" "places.jsonl"
```

Omit `--limit` to scan all eligible places. After an interruption or a limited run, continue
in the existing plan with `python -m rootsmagic_mcp.fs_places scan "tree.rmtree" "places.jsonl" --resume`.
The scan continues after the last complete PlaceID. A FamilySearch response of “Unable to find place”
with HTTP 400 is recorded as `query_rejected` for review while the scan continues.
For a separate batch, pass `--after-place-id` with the last PlaceID in the preceding plan.
Pass multiple plan files to `apply` to combine batches.
Set a row's `fs_id` to the chosen candidate's numeric ID to approve it or to `null` to skip it.
Close the tree in RootsMagic before running `apply`. The command verifies the old values and
creates a timestamped backup next to the database. It then writes the selected IDs to the
specified `.rmtree` file in a transaction and runs SQLite `quick_check` before committing.
You can reapply a plan after selecting more IDs. Previously applied selections with unchanged
IDs are skipped.

The script uses anonymous HTTPS lookup by default. To use OAuth, set `FAMILYSEARCH_ACCESS_TOKEN`
or provide your FamilySearch application key in `FAMILYSEARCH_CLIENT_ID` for the
`unauthenticated_session` grant. Set `FAMILYSEARCH_IP_ADDRESS` if needed for the token request.
The [Places Search reference](https://developers.familysearch.org/main/reference/readplaces)
and [authentication guide](https://developers.familysearch.org/main/docs/authentication) describe
the API and grant.

## Documentation

- [Ollama and MCP setup](docs/ollama-mcp-setup.md)
- [FamilySearch batch synchronization](docs/familysearch-batch-sync.md)
- [Controlled writes and FamilySearch synchronization](docs/controlled-writes.md)
- [Research context](docs/research-context.md) and [research prompts](docs/research-prompts.md)
- [Validation findings](docs/validation-findings.md)
- [Database schema](docs/database-schema.md), [relationships](docs/database-relationships.md), and [compatibility](docs/schema-compatibility.md)
- [Sources and external RootsMagic references](docs/external-rootsmagic-data-dictionary.md)
- [MCP client test](docs/mcp-client-test.md)

The detailed project plan is tracked in Linear under `rootsmagic-mcp`.

## Ollama

Ollama is supported through the `OLLAMA_BASE_URL` environment variable. No host address is hard-coded in the
documentation; generation requires an explicit model. The tested local model is `qwen3:8b`. See [Ollama and MCP
setup](docs/ollama-mcp-setup.md).

## Development

Install the runtime dependencies with:

```powershell
python -m pip install -r requirements.txt
```

For development and tests:

```powershell
python -m pip install -r requirements-dev.txt
```

The dependency constraints are also declared in `pyproject.toml`; the requirements files are provided for users who
expect a conventional pip installation entry point.

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q
```

The supplied RootsMagic 12 working copy is used only for controlled local checks. Private database files and credentials
are ignored by Git. The latest verified SQLite integrity check is `ok` after rebuilding inconsistent name indexes on the
working copy.
