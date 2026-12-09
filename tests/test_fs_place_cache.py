import json
import sqlite3
from contextlib import closing

from rootsmagic_mcp.database.connection import ReadOnlyDatabase
from rootsmagic_mcp.fs_place_cache import PlaceCache
from rootsmagic_mcp.fs_places import PlacesAPI, snapshot_parts


def _description(fs_id, type_id, name, parent=None, *, hit=False):
    row = {
        "id": str(fs_id),
        "type": f"https://api.familysearch.org/platform/places/types/{type_id}",
        "names": [{"value": name}],
    }
    if hit:
        row["display"] = {"fullName": name}
        row["temporalDescription"] = {"formal": "+1871/+1945"}
    if parent:
        row["jurisdiction"] = {"resourceId": str(parent)}
    return row


def test_cache_persists_hits_and_parent_chain_across_runs(tmp_path, monkeypatch):
    source = tmp_path / "test.rmtree"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
            CREATE TABLE PlaceTable (PlaceID INTEGER PRIMARY KEY, PlaceType INTEGER, Name TEXT,
                Normalized TEXT, Note TEXT, fsID INTEGER);
            INSERT INTO PlaceTable VALUES (242, 0, 'Ludwigsburg, Württemberg, Deutschland',
                '', 'Original note', 0);
            CREATE TABLE EventTable (PlaceID INTEGER, Date TEXT);
            INSERT INTO EventTable VALUES (242, 'D.+18540101..+00000000..');
        """)
    cache_path = tmp_path / "places.sqlite"
    database = ReadOnlyDatabase(source)
    places = [
        _description(
            7714235,
            186,
            "Ludwigsburg, Oberamt Ludwigsburg, Württemberg, Deutschland",
            12224172,
            hit=True,
        ),
        _description(12224172, 221, "Oberamt Ludwigsburg", 25612),
        _description(25612, 362, "Württemberg", 222),
        _description(222, 580, "Deutschland"),
    ]
    response = {"entries": [{"id": "7714235", "content": {"gedcomx": {"places": places}}}]}
    api = PlacesAPI()
    monkeypatch.setattr(api, "request_places", lambda *_: response)
    with closing(PlaceCache(cache_path, database, "de")) as cache:
        cache.snapshot(database, snapshot_parts)
        api.cache = cache
        candidates, _ = api.search("Ludwigsburg", "de", 8)
        assert [candidate["fs_id"] for candidate in candidates] == [7714235]
        assert cache.requests == 1
        cache.record_match(
            {
                "place_id": 242,
                "fs_id": 7714235,
                "status": "manual",
                "name": "Ludwigsburg, Württemberg, Deutschland",
                "candidates": candidates,
            }
        )
    with closing(PlaceCache(cache_path, database, "de", offline=True)) as reopened:
        api.cache = reopened
        api.offline = True
        assert api.search("LUDWIGSBURG", "de", 8)[0] == candidates
        assert reopened.requests == 0
        assert reopened.hits == 1
        db = reopened.connection
        assert db.execute("SELECT count(*) FROM FS_places").fetchone()[0] == 4
        assert tuple(
            db.execute("""
            SELECT fs_id, fs_state_id, fs_country_id, fs_province_id, fs_county_id FROM FS_matches
        """).fetchone()
        ) == (7714235, 25612, 222, None, None)
        assert tuple(
            db.execute("""
            SELECT Note, event_year_min, event_year_max FROM RM_places WHERE PlaceID=242
        """).fetchone()
        ) == ("Original note", 1854, 1854)


def test_connection_reset_retries(monkeypatch):
    import gzip
    import io
    from urllib.request import Request

    import rootsmagic_mcp.fs_places as places

    class Response(io.BytesIO):
        status = 200

        def __init__(self):
            super().__init__(gzip.compress(json.dumps({"retried": True}).encode()))
            self.headers = {"Content-Encoding": "gzip"}

    responses = iter([ConnectionResetError(10054, "connection reset"), Response()])

    def open_request(*args, **kwargs):
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(places, "urlopen", open_request)
    monkeypatch.setattr(places.time, "sleep", lambda _: None)
    assert PlacesAPI().request_json(Request("https://api.familysearch.org")) == {"retried": True}
