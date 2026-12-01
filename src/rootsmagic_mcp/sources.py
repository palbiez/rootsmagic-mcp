from __future__ import annotations

from xml.etree import ElementTree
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

    @staticmethod
    def decode_fields(payload: bytes | bytearray | memoryview | None) -> list[dict[str, str]]:
        """Decode the observed RootsMagic Source/Citation XML field payload."""
        if not payload:
            return []
        root = ElementTree.fromstring(bytes(payload))
        fields = root.find("Fields")
        if fields is None:
            raise ValueError("Unsupported RootsMagic fields payload: missing Fields element")
        result = []
        for field in fields.findall("Field"):
            name = field.findtext("Name")
            value = field.findtext("Value")
            if name is None or value is None:
                raise ValueError("Unsupported RootsMagic fields payload: incomplete Field element")
            result.append({"name": name, "value": value})
        return result

    @staticmethod
    def encode_fields(fields: list[dict[str, str]]) -> bytes:
        """Encode fields in the observed compact XML form for roundtrip tests."""
        root = ElementTree.Element("Root")
        container = ElementTree.SubElement(root, "Fields")
        for item in fields:
            field = ElementTree.SubElement(container, "Field")
            ElementTree.SubElement(field, "Name").text = item["name"]
            ElementTree.SubElement(field, "Value").text = item["value"]
        return ElementTree.tostring(root, encoding="utf-8", short_empty_elements=False)

    def source_fields(self, source_id: int) -> list[dict[str, str]]:
        row = self.get_source(source_id)
        return self.decode_fields(row["Fields"] if row else None)

    def citation_fields(self, citation_id: int) -> list[dict[str, str]]:
        row = self.get_citation(citation_id)
        return self.decode_fields(row["Fields"] if row else None)

    def owner_citations(self, owner_type: int, owner_id: int) -> list[dict[str, Any]]:
        sql = """SELECT DISTINCT c.CitationID, c.SourceID, c.CitationName, s.Name AS SourceName,
                         cl.OwnerType, cl.OwnerID, cl.Quality
                  FROM CitationLinkTable cl JOIN CitationTable c ON c.CitationID = cl.CitationID
                  LEFT JOIN SourceTable s ON s.SourceID = c.SourceID
                  WHERE cl.OwnerType = ? AND cl.OwnerID = ? ORDER BY c.CitationID"""
        with self.database.connect() as connection:
            return [dict(row) for row in connection.execute(sql, (owner_type, owner_id))]

    def person_sources(self, person_id: int) -> list[dict[str, Any]]:
        return self.owner_citations(0, person_id)

    def decode_quality(self, quality: str | None) -> dict[str, str | None]:
        """Decode the three-part RM citation quality code without changing it."""
        value = quality or "~~~"
        value = (value + "~~~")[:3]
        return {
            "information": {"P": "primary", "S": "secondary", "~": None}.get(value[0], "unknown"),
            "evidence": {"D": "direct", "I": "indirect", "N": "negative", "~": None}.get(value[1], "unknown"),
            "source": {"O": "original", "X": "derivative", "~": None}.get(value[2], "unknown"),
        }
