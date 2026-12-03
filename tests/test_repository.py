import sqlite3

from rootsmagic_mcp.database.connection import ReadOnlyDatabase
from rootsmagic_mcp.repository import RootsMagicRepository
from rootsmagic_mcp.relationships import RelationshipRepository
from rootsmagic_mcp.validation import ValidationEngine
from rootsmagic_mcp.dates import MAX_SORT_DATE, inspect_date


def make_database(path):
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE PersonTable (PersonID INTEGER PRIMARY KEY, UniqueID TEXT, Sex TEXT,
          Living INTEGER, IsPrivate INTEGER);
        CREATE TABLE NameTable (NameID INTEGER PRIMARY KEY, OwnerID INTEGER, Surname TEXT,
          Given TEXT, Display TEXT, IsPrimary INTEGER);
        CREATE TABLE FamilyTable (FamilyID INTEGER PRIMARY KEY, FatherID INTEGER, MotherID INTEGER);
        CREATE TABLE ChildTable (RecID INTEGER PRIMARY KEY, ChildID INTEGER, FamilyID INTEGER,
          RelFather INTEGER, RelMother INTEGER, ChildOrder INTEGER);
        CREATE TABLE FamilySearchTable (LinkID INTEGER PRIMARY KEY, rmID INTEGER, fsID TEXT,
          Modified INTEGER, fsVersion TEXT, Status INTEGER, TreeID TEXT);
        CREATE TABLE SourceTable (SourceID INTEGER PRIMARY KEY, Name TEXT);
        CREATE TABLE SourceTemplateTable (TemplateID INTEGER PRIMARY KEY, Name TEXT, FieldDefs BLOB);
        CREATE TABLE CitationTable (CitationID INTEGER PRIMARY KEY, SourceID INTEGER, CitationName TEXT);
        CREATE TABLE CitationLinkTable (LinkID INTEGER PRIMARY KEY, CitationID INTEGER,
          OwnerType INTEGER, OwnerID INTEGER, Quality TEXT);
        CREATE TABLE EventTable (EventID INTEGER PRIMARY KEY, EventType INTEGER,
          OwnerType INTEGER, OwnerID INTEGER);
    """)
    connection.execute("INSERT INTO PersonTable VALUES (1, 'U1', 'M', 0, 0)")
    connection.execute("INSERT INTO NameTable VALUES (1, 1, 'Albiez', 'Philipp', 'Philipp Albiez', 1)")
    connection.execute("INSERT INTO FamilySearchTable VALUES (1, 1, 'FS-1', 1, '', 4, '')")
    connection.execute("INSERT INTO SourceTable VALUES (1, 'Testquelle')")
    connection.execute("INSERT INTO SourceTemplateTable VALUES (?, ?, ?)",
                       (101, "Ancestry Record", sqlite3.Binary(
                           b"<Root><Fields><Field><FieldName>Title</FieldName><DisplayName>Title</DisplayName>"
                           b"<Type>Text</Type><VendorExtension>x</VendorExtension></Field></Fields></Root>")))
    connection.execute("INSERT INTO CitationTable VALUES (1, 1, 'Zitat 1')")
    connection.execute("INSERT INTO CitationLinkTable VALUES (1, 1, 0, 1, 'PDO')")
    connection.execute("INSERT INTO EventTable VALUES (1, 1, 0, 1)")
    connection.execute("INSERT INTO EventTable VALUES (2, 2, 0, 1)")
    connection.execute("INSERT INTO CitationLinkTable VALUES (2, 1, 2, 1, 'SDN')")
    connection.commit()
    connection.close()


def test_repository_is_read_only_and_searches(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    repository = RootsMagicRepository(ReadOnlyDatabase(path))
    assert repository.search_persons("Albiez")[0]["person_id"] == 1
    assert repository.get_person_by_familysearch_id("FS-1")[0]["unique_id"] == "U1"
    assert repository.database_info()["compatible"] is True


def test_similar_event_places_returns_review_candidates(tmp_path):
    path = tmp_path / "similar-places.rmtree"
    make_database(path)
    connection = sqlite3.connect(path)
    connection.executescript("""
        ALTER TABLE EventTable ADD COLUMN PlaceID INTEGER;
        CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, Name TEXT);
    """)
    connection.executemany("INSERT INTO PlaceTable VALUES (?, ?)", [(1, "Dettingen"), (2, "Dettlingen")])
    connection.execute("UPDATE EventTable SET PlaceID = 1 WHERE EventID = 1")
    connection.execute("UPDATE EventTable SET PlaceID = 2 WHERE EventID = 2")
    connection.commit()
    connection.close()

    repository = RootsMagicRepository(ReadOnlyDatabase(path))
    result = repository.find_similar_event_places(min_similarity=0.75)
    assert result["status"] == "candidate_review_required"
    assert result["pairs"][0]["place_a"]["name"] == "Dettingen"
    assert result["pairs"][0]["place_b"]["name"] == "Dettlingen"
    assert result["pairs"][0]["examples"][0]["person_id"] == 1


def test_write_is_rejected(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    try:
        database.execute("DELETE FROM PersonTable")
    except ValueError:
        pass
    else:
        raise AssertionError("write query was not rejected")


def test_relationship_and_validation_queries(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    relationships = RelationshipRepository(database)
    assert relationships.children(1) == []
    report = ValidationEngine(database).report()
    assert report["categories"]["relationship"] == 0


def test_polymorphic_citations_and_familysearch_report(tmp_path):
    path = tmp_path / "test.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    from rootsmagic_mcp.sources import SourceRepository

    sources = SourceRepository(database)
    assert sources.person_sources(1)[0]["CitationID"] == 1
    assert sources.event_sources(1)[0]["OwnerType"] == 2
    assert sources.person_source_coverage(1) == {
        "person_id": 1, "total_events": 2, "cited_events": 1,
        "uncited_events": 1, "coverage_ratio": 0.5,
    }
    matrix = sources.person_evidence_matrix(1)
    assert [row["evidence_status"] for row in matrix] == ["cited", "uncited"]
    assert matrix[0]["citations"][0]["quality_decoded"]["evidence"] == "direct"
    assert matrix[1]["citations"] == []
    hypotheses = sources.person_research_hypotheses(1)
    assert hypotheses[0]["type"] == "missing_citation"
    assert hypotheses[0]["event_id"] == 2
    assert sources.owner_citations(1, 1) == []
    assert sources.decode_quality("PDX") == {
        "information": "primary", "evidence": "direct", "source": "derivative"
    }
    report = RootsMagicRepository(database).familysearch_link_report()
    assert report["modified_count"] == 1
    assert report["orphan_candidate_count"] == 1
    assert report["orphan_candidates"][0]["fsID"] == "FS-1"


def test_familysearch_sync_plan_is_bounded_named_and_read_only(tmp_path):
    path = tmp_path / "sync.rmtree"
    make_database(path)
    repository = RootsMagicRepository(ReadOnlyDatabase(path))
    from rootsmagic_mcp.sync import create_familysearch_sync_plan

    plan = create_familysearch_sync_plan(repository, selection="modified", limit=1)
    assert plan["read_only"] is True
    assert plan["summary"]["familysearch_writes"] == 0
    assert plan["batch"]["items"][0]["name"] == "Philipp Albiez"
    assert plan["batch"]["items"][0]["fsID"] == "FS-1"
    assert plan["batch"]["items"][0]["status"] == "pending_manual_rm12"


def test_source_field_roundtrip_and_conservative_date_parser(tmp_path):
    payload = b"<Root><Fields><Field><Name>Page</Name><Value>42 &amp; 43</Value></Field></Fields></Root>"
    from rootsmagic_mcp.sources import SourceRepository

    fields = SourceRepository.decode_fields(payload)
    assert fields == [{"name": "Page", "value": "42 & 43"}]
    assert SourceRepository.encode_fields(fields) == payload
    parsed = inspect_date("D.+20150627..+00000000..", MAX_SORT_DATE)
    assert parsed["kind"] == "exact"
    assert parsed["date"] == "2015-06-27"
    assert parsed["sort_date_is_blank_sentinel"] is True
    assert inspect_date("unknown-rootsmagic-code")["kind"] == "unknown"
    database_path = tmp_path / "template.rmtree"
    make_database(database_path)
    from rootsmagic_mcp.sources import SourceRepository
    sources = SourceRepository(ReadOnlyDatabase(database_path))
    template_fields = sources.source_template_fields(101)
    assert template_fields[0]["FieldName"] == "Title"
    assert template_fields[0]["unknown_elements"] == {"VendorExtension": "x"}
    assert SourceRepository.encode_template_field_defs(template_fields) == (
        b"<Root><Fields><Field><FieldName>Title</FieldName><DisplayName>Title</DisplayName>"
        b"<Type>Text</Type><VendorExtension>x</VendorExtension></Field></Fields></Root>"
    )


def test_paths_collapses_and_cycles(tmp_path):
    path = tmp_path / "relationships.rmtree"
    make_database(path)
    connection = sqlite3.connect(path)
    connection.executemany("INSERT INTO PersonTable(PersonID, UniqueID) VALUES (?, ?)",
                           [(2, "U2"), (3, "U3"), (4, "U4"), (5, "U5")])
    connection.executemany("INSERT INTO FamilyTable(FamilyID, FatherID, MotherID) VALUES (?, ?, ?)",
                           [(1, 2, 3), (2, 4, 5), (3, 4, 5), (4, 1, 5)])
    connection.executemany("INSERT INTO ChildTable(RecID, ChildID, FamilyID, RelFather, RelMother, ChildOrder) VALUES (?, ?, ?, 0, 0, 0)",
                           [(1, 1, 1), (2, 2, 2), (3, 3, 3), (4, 2, 4)])
    connection.commit()
    connection.close()
    relationships = RelationshipRepository(ReadOnlyDatabase(path))
    assert relationships.relationship_path(1, 4)["connected"] is True
    assert any(item["person_id"] == 4 for item in relationships.ancestor_collapses(1))
    assert relationships.relationship_cycles(1)


def test_findings_have_severity_filters_and_stable_pagination(tmp_path):
    path = tmp_path / "findings.rmtree"
    make_database(path)
    connection = sqlite3.connect(path)
    connection.executemany("INSERT INTO PersonTable(PersonID, UniqueID) VALUES (?, ?)",
                           [(2, "U2"), (3, "U3")])
    connection.executemany("INSERT INTO NameTable(NameID, OwnerID, Surname, Given, Display, IsPrimary) VALUES (?, ?, ?, ?, ?, 1)",
                           [(2, 2, "Albiez", "Philipp", "Philipp Albiez"),
                            (3, 3, "Schmidt", "Anna", "Anna Schmidt")])
    connection.execute("INSERT INTO FamilyTable VALUES (2, 1, NULL)")
    connection.execute("INSERT INTO ChildTable VALUES (2, 2, 2, 0, 0, 0)")
    connection.execute("INSERT INTO FamilyTable VALUES (3, 2, 1)")
    connection.execute("INSERT INTO ChildTable VALUES (3, 1, 3, 0, 0, 0)")
    connection.commit()
    connection.close()
    engine = ValidationEngine(ReadOnlyDatabase(path))
    report = engine.findings(limit=1)
    assert report["total"] == 3
    assert report["has_more"] is True
    assert report["items"][0]["severity"] == "error"
    assert {item["severity"] for item in engine.findings()["items"]} == {"error", "review", "info"}
    assert engine.findings(severity="info")["items"][0]["category"] == "completeness"
    assert engine.findings(category="duplicate_name")["total"] == 1
    assert engine.findings(person_id=2)["total"] == 3
    assert engine.findings(branch_root_id=1)["total"] == 3
    assert engine.findings(enabled_rules=["person.same_primary_name"])["total"] == 1
    assert engine.findings(enabled_rules=["family.missing_parent"])["items"][0]["rule_id"] == "family.missing_parent"


def test_compact_person_context_is_bounded(tmp_path):
    path = tmp_path / "context.rmtree"
    make_database(path)
    database = ReadOnlyDatabase(path)
    from rootsmagic_mcp.context import build_person_context
    from rootsmagic_mcp.sources import SourceRepository

    context = build_person_context(
        RootsMagicRepository(database), RelationshipRepository(database),
        SourceRepository(database), ValidationEngine(database), 1,
        ancestor_depth=99, descendant_depth=99, max_items=1,
    )
    assert context["found"] is True
    assert context["person"]["display_name"] == "Philipp Albiez"
    assert len(context["children"]) <= 1
    assert context["limits"] == {"ancestor_depth": 20, "descendant_depth": 20, "max_items": 1}
    assert build_person_context(
        RootsMagicRepository(database), RelationshipRepository(database),
        SourceRepository(database), ValidationEngine(database), 999,
    )["found"] is False


def test_research_prompt_separates_context_and_instructions():
    from rootsmagic_mcp.prompts import build_research_prompt, prompt_metrics

    prompt = build_research_prompt({"person_id": 1, "found": True}, "Nur Quellen prüfen")
    assert "Erfinde keine Personen" in prompt["system"]
    assert "Nur Quellen prüfen" in prompt["user"]
    assert '"person_id":1' in prompt["user"]
    metrics = prompt_metrics(prompt)
    assert metrics["characters"] == len(prompt["system"]) + len(prompt["user"])
    assert metrics["approximate_tokens"] >= 1


def test_conclusion_quality_requires_separate_sections():
    from rootsmagic_mcp.conclusions import validate_conclusion_structure

    valid = validate_conclusion_structure({
        "facts": ["F1"], "findings": [], "hypotheses": ["H1"], "references": ["E1"],
    })
    assert valid["status"] == "acceptable"
    assert valid["truth_evaluation"] == "not_performed"
    invalid = validate_conclusion_structure({"facts": "not-a-list"})
    assert invalid["status"] == "needs_review"
    assert "hypotheses" in invalid["missing_sections"]
