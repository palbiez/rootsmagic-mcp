from __future__ import annotations

import argparse
import json

from .config import Settings
from .database.connection import ReadOnlyDatabase
from .repository import RootsMagicRepository


def build_server(repository: RootsMagicRepository):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("Install the project dependencies to run the MCP server") from exc

    mcp = FastMCP("rootsmagic-mcp")

    @mcp.tool()
    def get_database_info() -> dict:
        """Return database compatibility, schema fingerprint and available tables."""
        return repository.database_info()

    @mcp.tool()
    def get_tree_statistics() -> dict:
        """Return counts of the supported RootsMagic record types."""
        return repository.tree_statistics()

    @mcp.tool()
    def search_persons(query: str, limit: int = 50) -> list[dict]:
        """Search primary and alternative name records without modifying the database."""
        return repository.search_persons(query, limit)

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

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the RootsMagic read-only MCP server")
    parser.add_argument("--database", help="Path to a RootsMagic .rmtree database")
    args = parser.parse_args()
    settings = Settings.from_env(args.database)
    repository = RootsMagicRepository(ReadOnlyDatabase(settings.database_path))
    build_server(repository).run()


if __name__ == "__main__":
    main()
