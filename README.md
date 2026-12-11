# rootsmagic-mcp

Two Model Context Protocol (MCP) servers for RootsMagic 12 and FamilySearch place research.

The project provides local-first genealogical research, evidence analysis, tree validation, duplicate detection,
bounded local-LLM workflows, and controlled correction proposals. It uses Python 3.13, the MCP Python SDK, SQLite,
and optional Ollama integration.

| MCP server | Purpose | Data access |
| --- | --- | --- |
| `rootsmagic` | Genealogical research, tree validation, evidence review and controlled correction proposals | Opens the configured RootsMagic `.rmtree` file read-only by default |
| `rootsmagic-place-search` | Follow-up searches for unresolved places in FamilySearch Places, with progress saved after each place | Reads a JSON Lines review plan and a reference catalog. Stores candidates and progress in the configured `fs-places.sqlite` |

Both servers run locally over stdio. Follow the [Cherry Studio and Ollama setup](docs/ollama-mcp-setup.md)
to register and test them. Use the [place-search guide](docs/familysearch-place-search-mcp.md) to prepare
the input, configure the agent and run the searches.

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

The steps below produce and apply a review plan with the CLI. To research entries that still have
zero candidates after a scan, use the [place-search MCP](docs/familysearch-place-search-mcp.md).
It records candidate evidence for review and leaves `PlaceTable.fsID` unchanged.

`scan` looks up named RootsMagic places with a missing `PlaceTable.fsID` and writes a UTF-8
JSON Lines review plan. It searches FamilySearch for the locality and known spelling variants from
the database, then checks the regional components in order. For settlement matches, repeated
locality names and intermediate districts such as Oberamt, Bezirksamt and Landkreis are optional
when other regional context is available. For a locality without a saved hierarchy, the scan can
use the normalized name's hierarchy for the same locality. Only the place identified by each
search entry can become a candidate.

The scan searches settlements in type group 8 first, excluding the district and parish types.
If no candidate passes the name and hierarchy checks, it searches group 3 for explicitly religious
labels, then groups 48 and 36 for municipal entities and administrative places. When FamilySearch
links several descriptions to one underlying place, the latest documented period wins. An
open-ended period takes precedence over a closed one. Distinct underlying places and tied or
unknown periods remain ambiguous. A capped search can select a unique, open-ended settlement
with regional context. Religious source labels and fallback types still require review.
The plan lists candidates with their historical periods.

```powershell
$env:PYTHONPATH = "src"
python -m rootsmagic_mcp.fs_places scan "tree.rmtree" "places.jsonl" --limit 50
python -m rootsmagic_mcp.fs_places apply "tree.rmtree" "places.jsonl"
```

Omit `--limit` to scan all eligible places. After an interruption or a limited run, continue
in the existing plan with `python -m rootsmagic_mcp.fs_places scan "tree.rmtree" "places.jsonl" --resume`.
The scan continues after the last complete PlaceID. A FamilySearch response of “Unable to find place”
with HTTP 400 is recorded as `query_rejected` for review while the scan continues.
Plans made with the earlier matcher need to be regenerated in a new file.
Use `--place-id` to scan a single place. To select a specific already-reviewed description,
add `--fs-id` with its FamilySearch Place Description ID. The scan verifies that the description
exists and records the explicit selection as `manual` in the plan.
Pass a plan of manual selections to `scan --confirmed-plan "confirmed.jsonl"` to carry them into
a new scan. The scan verifies the saved RootsMagic names and old IDs before reusing a selection.
The new plan records those selections so that `--resume` also works without the original confirmed plan.
Apply the combined plan once it is ready.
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

- [FamilySearch place-search MCP and Cherry Studio prompts](docs/familysearch-place-search-mcp.md)
- [SQLite catalog for FamilySearch place matching](docs/familysearch-place-catalog.md)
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
