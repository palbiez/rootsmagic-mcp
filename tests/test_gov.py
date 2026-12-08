from datetime import date
from io import BytesIO
import json
import sqlite3
from urllib.parse import parse_qs, urlparse
from zipfile import ZipFile

import pytest

from rootsmagic_mcp.database.connection import ReadOnlyDatabase, _rmnocase
from rootsmagic_mcp.gov import GovClient
from rootsmagic_mcp.gov_merge import _comparison_from_indexes, _signature
from rootsmagic_mcp.gov_notes import _note_write_baseline, _verify_note_write, apply_gov_notes
from rootsmagic_mcp.gov_refine import _SETTLEMENT_TYPES, _components, _inside_region, _preferred
from rootsmagic_mcp.gov_review import _event_info, _period_support


def test_gov_matches_jurisdiction_and_reports_date_gap(tmp_path, monkeypatch):
    calls = []

    def serve(request, **_):
        url = urlparse(request.full_url)
        calls.append((url.path, parse_qs(url.query)))
        records = [
            {"id": gov_id, "name": [{"lang": "deu", "value": "Eckartsweiler"}]}
            for gov_id in ("ECKLERJN49SE", "ECKLERJN48TV")
        ]
        replies = {
            "/api/searchByNameAndType": records,
            "/api/searchRelatedByName": records[:1],
            "/api/getParentObject": [None],
        }
        return BytesIO(json.dumps(replies[url.path]).encode("utf-8"))

    monkeypatch.setattr("rootsmagic_mcp.gov.urlopen", serve)
    cache = tmp_path / "gov.sqlite"
    client = GovClient(cache, request_interval=0)
    assert client.match("Eckartsweiler")["proposed_note"] is None
    result = client.match("Eckartsweiler", "Öhringen")
    assert result["candidate_count"] == 2
    assert result["proposed_note"] == "GOV: ECKLERJN49SE"
    assert [row["jurisdiction_match"] for row in result["candidates"]] == [True, False]

    jurisdiction = client.jurisdiction("ECKLERJN49SE", date(1974, 7, 1), [32, 36])
    assert jurisdiction["status"] == "no_gov_record_for_date"
    assert calls[-1][1]["julianDate"] == [str(date(1974, 7, 1).toordinal() + 1721425)]
    assert GovClient(cache).match("Eckartsweiler", "Öhringen") == result
    assert len(calls) == 3


def test_gov_note_import_requires_complete_report_and_preserves_existing_text(tmp_path):
    database = ReadOnlyDatabase(tmp_path / "tree.rmtree")
    report = tmp_path / "review.jsonl"
    backup = tmp_path / "backup.zip"
    with sqlite3.connect(database.path) as connection:
        connection.executescript("""
            CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, PlaceType INTEGER, Name TEXT, Note TEXT);
            INSERT INTO PlaceTable VALUES (1, 0, 'Eckartsweiler, Öhringen', 'Originalnotiz');
            INSERT INTO PlaceTable VALUES (2, 0, 'Erlangen, Bayern', NULL);
        """)
    candidate = {
        "place_id": 1, "place_name": "Eckartsweiler, Öhringen", "status": "jurisdiction_candidate",
        "matched_memberships": [{"ref": "object_306661"}],
        "candidates": [{"gov_id": "ECKLERJN49SE", "jurisdiction_match": True}],
        "proposed_note": "GOV: ECKLERJN49SE", "type_verification": {"status": "verified"},
    }
    report.write_text(json.dumps(candidate) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not cover"):
        apply_gov_notes(database, report, backup)
    assert not backup.exists()
    with report.open("a", encoding="utf-8") as file:
        file.write(json.dumps({**candidate, "place_id": 2, "place_name": "Erlangen, Bayern",
                               "type_verification": {"status": "needs_review"}}) + "\n")
    result = apply_gov_notes(database, report, backup)
    assert result == {"updated": 1, "existing": 0, "without_verified_match": 1}
    assert [row["Note"] for row in database.execute("SELECT Note FROM PlaceTable ORDER BY PlaceID")] == [
        "Originalnotiz\n\nGOV: ECKLERJN49SE", None,
    ]
    with ZipFile(backup) as archive:
        assert archive.testzip() is None
        uncopied_db = tmp_path / "original.rmtree"
        uncopied_db.write_bytes(archive.read("tree.rmtree"))
    assert ReadOnlyDatabase(uncopied_db).execute(
        "SELECT Note FROM PlaceTable WHERE PlaceID = 1"
    )[0]["Note"] == "Originalnotiz"


def test_gov_period_must_support_all_events_at_a_place():
    history = {
        "types": [{"value": "150"}],
        "memberships": [{"ref": "oberamt", "beginYear": 1810, "endYear": 1938}],
    }

    def event(raw_date):
        return _event_info({"EventID": 12, "EventType": 1, "OwnerType": 0, "Date": raw_date})

    exact = event("D.+18180510..+00000000..")
    year = event("D.+19380000..+00000000..")
    earlier = event("D.+17760510..+00000000..")
    assert _period_support(history, {"oberamt"}, [exact, year]) == history["memberships"]
    assert _period_support(history, {"oberamt"}, [exact, earlier]) == []
    assert _period_support(history, {"oberamt"}, [event(None)]) == []
    assert _period_support({**history, "types": [{"value": "36"}]}, {"oberamt"}, [exact]) == []


def test_gov_multilingual_match_keeps_country_meaning_and_uses_settlement_types():
    parts = _components("Tübingen, Baden-Wuerttemberg, Alemagne")
    assert parts == ["Tübingen", "Baden-Württemberg", "Deutschland"]
    assert _inside_region([9.05, 48.52], parts[1:])
    assert _inside_region([9.28, 53.82], parts[1:]) is False
    assert {"18", "51", "150"} <= _SETTLEMENT_TYPES
    assert not {"3", "36", "37", "46", "96", "97"} & _SETTLEMENT_TYPES
    city = {"name": [{"value": "Tübingen Universitätsstadt"}], "type": [{"value": "150"}]}
    settlement = {"name": [{"value": "Tübingen"}], "type": [{"value": "51"}],
                  "partOf": [{"ref": "city"}]}
    assert _preferred({"city", "settlement"}, {"city": city, "settlement": settlement}) == {"city"}


def test_gov_note_update_preserves_indexes_built_with_a_different_collation():
    with sqlite3.connect(":memory:") as connection:
        connection.create_collation("RMNOCASE", lambda a, b: -_rmnocase(a, b))
        connection.executescript("""
            CREATE TABLE NameTable (Name TEXT COLLATE RMNOCASE);
            CREATE INDEX name_index ON NameTable(Name);
            INSERT INTO NameTable VALUES ('A'), ('B'), ('C'), ('D'), ('E');
            CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, Note TEXT);
            INSERT INTO PlaceTable VALUES (1, '');
        """)
        connection.create_collation("RMNOCASE", _rmnocase)
        baseline = _note_write_baseline(connection)
        assert baseline[0] != [("ok",)]
        connection.execute("UPDATE PlaceTable SET Note='GOV: ECKLERJN49SE' WHERE PlaceID=1")
        _verify_note_write(connection, baseline)


def test_gov_place_merge_preserves_native_index_equivalence_and_historical_labels():
    comparison = _comparison_from_indexes({
        "idxPlaceName": [("a", 1), ("A", 2), ("b", 3)],
        "idxReversePlaceName": [("A", 4), ("a", 5), ("b", 6)],
    })
    assert comparison("A", "a") == 0
    assert comparison("A", "b") < 0
    assert _signature("Ellwangen, Jagstkreis, Württemberg, Germany") == _signature(
        "Ellwangen, Jagstkreis, Wuerttemberg, Allemagne"
    )
    assert _signature("Ellwangen, Oberamt Ellwangen, Württemberg") != _signature(
        "Ellwangen, Ostalbkreis, Baden-Württemberg"
    )
