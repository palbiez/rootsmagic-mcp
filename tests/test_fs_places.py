import json
import sqlite3
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

import pytest

from rootsmagic_mcp.fs_places import (
    ADMINISTRATIVE_GROUP,
    CHURCH_GROUP,
    MUNICIPAL_GROUP,
    SETTLEMENT_GROUP,
    PlacesAPI,
    find_match,
    main,
    plan_header,
    read_plan,
)


def _candidate(fs_id, full_name, place_id=None, period=None):
    return {"fs_id": fs_id, "full_name": full_name, "fs_place_id": place_id, "period": period}


def _row(name, normalized=""):
    return {"PlaceID": 1, "Name": name, "Normalized": normalized, "fsID": 0}


def test_search_uses_entry_id_and_excludes_districts(monkeypatch):
    def place(fs_id, type_id):
        return {
            "id": str(fs_id),
            "display": {"fullName": "Heidelberg, Baden, Deutschland"},
            "type": f"https://api.familysearch.org/platform/places/types/{type_id}",
        }

    def entry(entry_id, places):
        return {"id": str(entry_id), "content": {"gedcomx": {"places": places}}}

    def request_json(request):
        query = parse_qs(urlsplit(request.full_url).query)["q"][0]
        assert query == 'name:"Heidelberg" +typeGroupId:8 -typeId:221 -typeId:312'
        return {
            "entries": [
                entry(9272700, [place(2030, 362), place(9272700, 186), place(222, 580)]),
                entry(12199542, [place(12199542, 221)]),
            ]
        }

    api = PlacesAPI()
    monkeypatch.setattr(api, "client_id", None)
    monkeypatch.setattr(api, "request_json", request_json)
    candidates, truncated = api.search("Heidelberg", "de", SETTLEMENT_GROUP)
    assert [candidate["fs_id"] for candidate in candidates] == [9272700]
    assert not truncated


def test_match_requires_locality_and_all_saved_regions(monkeypatch):
    def search(_, name, language, group):
        if group != SETTLEMENT_GROUP:
            return [], False
        if name == "Buhlertann":
            return [], False
        assert name == "Bühlertann"
        return [
            _candidate(7713792, "Welzheim, Rems-Murr-Kreis, Baden-Württemberg, Deutschland"),
            _candidate(7713984, "Bühlertann, Oberamt Ellwangen, Württemberg"),
        ], False

    monkeypatch.setattr(PlacesAPI, "search", search)
    spellings = {"buhlertann": {"Bühlertann"}}
    api = PlacesAPI()
    exact = find_match(api, _row("Buhlertann, Oberamt Ellwangen, Wuerttemberg"), "de", spellings)
    assert exact["status"] == "exact"
    assert exact["fs_id"] == 7713984
    without_district = find_match(
        api, _row("Buhlertann, Jagstkreis, Wuerttemberg"), "de", spellings
    )
    assert without_district["fs_id"] == 7713984
    missing = find_match(api, _row("Buhlertann, Jagstkreis, Bayern"), "de", spellings)
    assert missing["status"] == "no_results"
    assert not missing["candidates"]


@pytest.mark.parametrize("name", ["Katholisch, Bühlertann", "Katholisch Bühlertann"])
def test_religious_label_searches_locality_and_leaves_result_for_review(monkeypatch, name):
    groups = []

    def search(_, locality, language, group):
        groups.append(group)
        assert locality == "Bühlertann"
        if group == CHURCH_GROUP:
            return [_candidate(1, "Katholisch, Bühlertann, Württemberg")], False
        return [], False

    monkeypatch.setattr(PlacesAPI, "search", search)
    result = find_match(PlacesAPI(), _row(f"{name}, Württemberg"), "de", {})
    assert groups == [SETTLEMENT_GROUP, CHURCH_GROUP]
    assert result["status"] == "review"
    assert result["fs_id"] is None


def test_administrative_fallback_only_after_settlement_and_municipal_search(monkeypatch):
    groups = []

    def search(_, name, language, group):
        groups.append(group)
        if group == ADMINISTRATIVE_GROUP:
            return [_candidate(222, "Deutschland")], False
        return [_candidate(2035, "Hamburg, Deutschland")], False

    monkeypatch.setattr(PlacesAPI, "search", search)
    result = find_match(PlacesAPI(), _row("Deutschland"), "de", {})
    assert groups == [SETTLEMENT_GROUP, MUNICIPAL_GROUP, ADMINISTRATIVE_GROUP]
    assert result["status"] == "review"
    assert [candidate["fs_id"] for candidate in result["candidates"]] == [222]
    assert result["fs_id"] is None


@pytest.mark.parametrize(
    ("ids", "truncated", "status"),
    [
        ([1, 2], False, "ambiguous"),
        ([1], True, "review"),
    ],
)
def test_multiple_or_truncated_settlements_are_never_preselected(
    monkeypatch, ids, truncated, status
):
    def search(_, name, language, group):
        assert group == SETTLEMENT_GROUP
        return [_candidate(fs_id, "Bühlertann, Württemberg") for fs_id in ids], truncated

    monkeypatch.setattr(PlacesAPI, "search", search)
    result = find_match(PlacesAPI(), _row("Bühlertann, Württemberg"), "de", {})
    assert result["status"] == status
    assert result["fs_id"] is None


def test_legacy_plan_requires_a_new_scan(tmp_path):
    source = tmp_path / "test.rmtree"
    plan = tmp_path / "places.jsonl"
    plan.write_text(json.dumps({"format": 1, "source": str(source)}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="alter Suchlogik"):
        read_plan(plan, source)


@pytest.mark.parametrize("same_place", [True, False])
def test_newest_period_is_only_selected_within_same_place(monkeypatch, same_place):
    def search(_, name, language, group):
        return [
            _candidate(
                10980519, "Bottrop, Nordrhein-Westfalen, Deutschland", 1951252, "+1921/+1946"
            ),
            _candidate(
                424874,
                "Bottrop, Nordrhein-Westfalen, Deutschland",
                1951252 if same_place else 999,
                "+1946/",
            ),
        ], True

    monkeypatch.setattr(PlacesAPI, "search", search)
    result = find_match(PlacesAPI(), _row("Bottrop, Nordrhein-Westfalen, Germany"), "de", {})
    assert result["fs_id"] == (424874 if same_place else None)
    assert result["status"] == ("exact" if same_place else "ambiguous")


def test_wuerzburg_repeated_name_with_unincorporated_area_suffix(monkeypatch):
    def search(_, locality, language, group):
        assert locality == "Würzburg"
        return [_candidate(5946369, "Würzburg, Bayern, Deutschland", 1951165, "+1871/")], True

    monkeypatch.setattr(PlacesAPI, "search", search)
    result = find_match(
        PlacesAPI(), _row("Würzburg Gemeindefreies Gebiet, Würzburg, Bayern, Deutschland"), "de", {}
    )
    assert result["fs_id"] == 5946369


def test_confirmed_selections_survive_resume_without_repeating_the_api_lookup(
    tmp_path, monkeypatch
):
    source = tmp_path / "test.rmtree"
    confirmed = tmp_path / "confirmed.jsonl"
    combined = tmp_path / "combined.jsonl"
    places = [
        (242, "Ludwigsburg, Württemberg", 7714235),
        (256, "Ludwigsburg, Baden-Württemberg", 7714234),
    ]
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, PlaceType INTEGER, "
            "Name TEXT, Normalized TEXT, fsID INTEGER)"
        )
        db.executemany(
            "INSERT INTO PlaceTable VALUES (?, 0, ?, '', 0)",
            [(place_id, name) for place_id, name, _ in places],
        )
    with confirmed.open("w", encoding="utf-8") as file:
        file.write(json.dumps(plan_header(source.resolve())) + "\n")
        for place_id, name, fs_id in places:
            file.write(
                json.dumps(
                    {
                        "place_id": place_id,
                        "name": name,
                        "normalized": "",
                        "old_fs_id": 0,
                        "status": "manual",
                        "fs_id": fs_id,
                        "query_errors": [],
                        "candidates": [_candidate(fs_id, name)],
                    }
                )
                + "\n"
            )

    def unexpected_api_request(*args):
        pytest.fail("A manually confirmed row must not be looked up again")

    monkeypatch.setattr(PlacesAPI, "request_json", unexpected_api_request)
    command = ["scan", str(source), str(combined)]
    assert main([*command, "--confirmed-plan", str(confirmed), "--limit", "1"]) == 0
    assert main([*command, "--resume"]) == 0
    assert [(row["place_id"], row["fs_id"]) for row in read_plan(combined, source.resolve())] == [
        (place_id, fs_id) for place_id, _, fs_id in places
    ]
