# rootsmagic-mcp

Model Context Protocol server for RootsMagic 12 databases.

The project is designed for local-first genealogical research, evidence analysis, tree validation, duplicate detection, and controlled correction proposals. It uses Python 3.13, the official MCP Python SDK/FastMCP, SQLite, and optional Ollama integration.

## Safety and privacy

- Read-only by default.
- The original RootsMagic database must never be modified during development; the supplied working copy may be repaired and tested after a backup.
- Personal genealogical data and credentials are excluded from Git.
- FamilySearch synchronization remains mediated by RootsMagic.
- Database writes require a verified backup, schema fingerprint, integrity checks, rollback capability, and an explicit target working copy. Planned operations include place normalization and controlled creation of missing source links.

## Roadmap

1. Reverse-engineer and document the RootsMagic 12 schema.
2. Build the read-only MCP foundation.
3. Add genealogical relationship graph capabilities.
4. Add sources, citations, and evidence analysis.
5. Add deterministic tree validation.
6. Integrate optional Ollama-assisted research workflows.
7. Add controlled correction proposals.
8. Keep experimental database writes disabled until all safety prerequisites are verified.

The detailed project plan is tracked in Linear under `rootsmagic-mcp`.

## Phase 1 status

The read-only foundation is implemented under `src/rootsmagic_mcp/`. It provides schema discovery, compatibility checks, database statistics, person search/retrieval, family retrieval, FamilySearch identifier lookup, and an MCP server entry point. Tests use synthetic SQLite data; the supplied RootsMagic 12 database is opened read-only and its `RMNOCASE` collation is registered locally.

Phase 0 is documented under `docs/` and `schemas/`. Phase 2 relationship traversal, Phase 3 source/citation retrieval, deterministic validation, and a separate proposal store are available as read-only or proposal-only components. The guarded write foundation is documented in [docs/controlled-writes.md](docs/controlled-writes.md); write MCP tools remain disabled until their acceptance tests pass.

Ollama is supported through `OLLAMA_BASE_URL` and defaults to `http://127.0.0.1:11434`. The configured machine also exposes `http://192.168.130.23:11434`. No model is hard-coded; the MCP tool lists available models and requires an explicit model for generation.

The original index-integrity finding was repaired on the working copy after creating a backup; the current SQLite integrity check is clean. Known findings and cross-phase dependencies are collected in [docs/dependencies-and-blockers.md](docs/dependencies-and-blockers.md).
External RM12 data-dictionary findings and their applicability are documented in [docs/external-rootsmagic-data-dictionary.md](docs/external-rootsmagic-data-dictionary.md).
