from __future__ import annotations

from typing import Any

from .database.connection import ReadOnlyDatabase


class SourceRepository:
    def __init__(self, database: ReadOnlyDatabase):
        self.database = database

    def get_source(self, source_id: int) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM SourceTable WHERE SourceID = ?", (source_id,)).fetchone()
        return dict(row) if row else None

    def get_citation(self, citation_id: int) -> dict[str, Any] | None:
        sql = """SELECT c.*, s.Name AS SourceName
                 FROM CitationTable c LEFT JOIN SourceTable s ON s.SourceID = c.SourceID
                 WHERE c.CitationID = ?"""
        with self.database.connect() as connection:
            row = connection.execute(sql, (citation_id,)).fetchone()
        return dict(row) if row else None

    def person_sources(self, person_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT c.CitationID, c.SourceID, c.CitationName, s.Name AS SourceName,
                         cl.OwnerType, cl.OwnerID, cl.Quality
                  FROM CitationLinkTable cl JOIN CitationTable c ON c.CitationID = cl.CitationID
                  LEFT JOIN SourceTable s ON s.SourceID = c.SourceID
                  WHERE cl.OwnerID = ? ORDER BY c.CitationID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (person_id,))]
