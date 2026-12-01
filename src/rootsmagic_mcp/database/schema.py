from __future__ import annotations

import hashlib
import json

from .connection import ReadOnlyDatabase

REQUIRED_TABLES = frozenset({"PersonTable", "NameTable", "FamilyTable", "ChildTable"})


def discover_schema(database: ReadOnlyDatabase) -> dict[str, list[str]]:
    with database.connect() as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name"
        ).fetchall()
        return {
            row[0]: [column[1] for column in connection.execute(f'PRAGMA table_xinfo("{row[0]}")')]
            for row in tables
        }


def schema_fingerprint(schema: dict[str, list[str]]) -> str:
    payload = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def compatibility(schema: dict[str, list[str]]) -> tuple[bool, list[str]]:
    missing = sorted(REQUIRED_TABLES.difference(schema))
    return not missing, missing
