from __future__ import annotations

from contextlib import contextmanager
import sqlite3
from pathlib import Path
from typing import Iterator


class ReadOnlyDatabase:
    """Open a SQLite database with URI read-only mode and query_only enabled."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        connection = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            connection.create_collation("RMNOCASE", _rmnocase)
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
        finally:
            connection.close()

    def execute(self, sql: str, parameters: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        if not sql.lstrip().lower().startswith(("select", "pragma", "with")):
            raise ValueError("Only read queries are allowed")
        with self.connect() as connection:
            return list(connection.execute(sql, parameters))


def _rmnocase(left: str | None, right: str | None) -> int:
    """Approximate RootsMagic's case-insensitive comparison for read-only access."""
    left_key = (left or "").casefold()
    right_key = (right or "").casefold()
    return (left_key > right_key) - (left_key < right_key)
