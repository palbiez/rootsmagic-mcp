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

    def get_source_template(self, template_id: int) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM SourceTemplateTable WHERE TemplateID = ?", (template_id,)
            ).fetchone()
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

    @staticmethod
    def decode_template_field_defs(payload: bytes | bytearray | memoryview | None) -> list[dict[str, Any]]:
        """Decode observed SourceTemplateTable.FieldDefs while preserving unknown elements."""
        if not payload:
            return []
        root = ElementTree.fromstring(bytes(payload))
        fields = root.find("Fields")
        if fields is None:
            raise ValueError("Unsupported RootsMagic FieldDefs payload: missing Fields element")
        result = []
        for field in fields.findall("Field"):
            values = {child.tag: child.text or "" for child in list(field)}
            values["unknown_elements"] = {
                child.tag: child.text or "" for child in list(field)
                if child.tag not in {"FieldName", "DisplayName", "Type", "Hint", "LongHint", "CitationField"}
            }
            result.append(values)
        return result

    @staticmethod
    def encode_template_field_defs(fields: list[dict[str, Any]]) -> bytes:
        """Encode FieldDefs in observed XML form for lossless known-field tests."""
        root = ElementTree.Element("Root")
        container = ElementTree.SubElement(root, "Fields")
        known = ("FieldName", "DisplayName", "Type", "Hint", "LongHint", "CitationField")
        for item in fields:
            field = ElementTree.SubElement(container, "Field")
            for name in known:
                if name in item:
                    ElementTree.SubElement(field, name).text = str(item[name])
            for name, value in item.get("unknown_elements", {}).items():
                ElementTree.SubElement(field, name).text = str(value)
        return ElementTree.tostring(root, encoding="utf-8", short_empty_elements=False)

    def source_template_fields(self, template_id: int) -> list[dict[str, Any]]:
        row = self.get_source_template(template_id)
        return self.decode_template_field_defs(row["FieldDefs"] if row else None)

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

    def event_sources(self, event_id: int) -> list[dict[str, Any]]:
        return self.owner_citations(2, event_id)

    def person_source_coverage(self, person_id: int) -> dict[str, Any]:
        """Calculate citation coverage for a person's event facts."""
        sql = """SELECT COUNT(*) AS total_events,
                         SUM(CASE WHEN EXISTS (
                           SELECT 1 FROM CitationLinkTable cl
                           WHERE cl.OwnerType = 2 AND cl.OwnerID = e.EventID
                         ) THEN 1 ELSE 0 END) AS cited_events
                  FROM EventTable e
                  WHERE e.OwnerType = 0 AND e.OwnerID = ?"""
        with self.database.connect() as connection:
            row = connection.execute(sql, (person_id,)).fetchone()
        total = int(row["total_events"] or 0)
        cited = int(row["cited_events"] or 0)
        return {
            "person_id": person_id,
            "total_events": total,
            "cited_events": cited,
            "uncited_events": total - cited,
            "coverage_ratio": cited / total if total else None,
        }

    def person_evidence_matrix(self, person_id: int) -> list[dict[str, Any]]:
        """Return each person event with its linked citation evidence.

        The result is deliberately descriptive: an event without a citation is
        reported as an open evidence row, while citation quality is decoded but
        never interpreted as proof of correctness.
        """
        with self.database.connect() as connection:
            events = connection.execute(
                "SELECT * FROM EventTable WHERE OwnerType = 0 AND OwnerID = ? ORDER BY EventID",
                (person_id,),
            ).fetchall()
            matrix = []
            for event in events:
                event_data = dict(event)
                citations = self.event_sources(int(event["EventID"]))
                matrix.append({
                    "person_id": person_id,
                    "event": event_data,
                    "citations": [
                        {**citation, "quality_decoded": self.decode_quality(citation.get("Quality"))}
                        for citation in citations
                    ],
                    "evidence_status": "cited" if citations else "uncited",
                })
        return matrix

    def person_research_hypotheses(self, person_id: int) -> list[dict[str, Any]]:
        """Create deterministic, reviewable research prompts from evidence gaps."""
        hypotheses = []
        for row in self.person_evidence_matrix(person_id):
            event = row["event"]
            event_id = int(event["EventID"])
            if row["evidence_status"] == "uncited":
                hypotheses.append({
                    "type": "missing_citation",
                    "event_id": event_id,
                    "statement": "Für dieses Ereignis fehlt eine verknüpfte Quelle oder ein Zitat.",
                    "basis": "no CitationLinkTable row for OwnerType=2 and this EventID",
                    "certainty": "open",
                })
            for citation in row["citations"]:
                quality = citation["quality_decoded"]
                if quality["evidence"] in {"negative", "unknown"}:
                    hypotheses.append({
                        "type": "review_citation_quality",
                        "event_id": event_id,
                        "citation_id": citation["CitationID"],
                        "statement": "Die Belegqualität dieses Zitats sollte fachlich geprüft werden.",
                        "basis": f"citation quality evidence={quality['evidence']}",
                        "certainty": "open",
                    })
        return hypotheses

    def decode_quality(self, quality: str | None) -> dict[str, str | None]:
        """Decode the three-part RM citation quality code without changing it."""
        value = quality or "~~~"
        value = (value + "~~~")[:3]
        return {
            "information": {"P": "primary", "S": "secondary", "~": None}.get(value[0], "unknown"),
            "evidence": {"D": "direct", "I": "indirect", "N": "negative", "~": None}.get(value[1], "unknown"),
            "source": {"O": "original", "X": "derivative", "~": None}.get(value[2], "unknown"),
        }
