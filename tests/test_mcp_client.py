import os
import sys
import json
import sqlite3
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from test_repository import make_database


@pytest.mark.anyio
async def test_external_mcp_client_lists_tools_and_reads_database(tmp_path):
    database_path = tmp_path / "mcp-client.rmtree"
    make_database(database_path)
    environment = dict(os.environ)
    source_path = str((Path.cwd() / "src").resolve())
    environment["PYTHONPATH"] = source_path
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "rootsmagic_mcp.server", "--database", str(database_path)],
        env=environment,
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {tool.name for tool in tools.tools}
            assert "get_database_info" in names
            assert "get_findings" in names
            assert "preview_event_place_normalization" in names
            assert "create_normalized_place_copy" not in names
            result = await session.call_tool("get_database_info", {})
            assert result.isError is not True
            payload = json.loads(result.content[0].text)
            assert payload["compatible"] is True
            sync_result = await session.call_tool(
                "create_familysearch_sync_plan",
                {"selection": "all_linked", "limit": 1, "offset": 0},
            )
            assert sync_result.isError is not True
            sync_payload = json.loads(sync_result.content[0].text)
            assert sync_payload["read_only"] is True


@pytest.mark.anyio
async def test_place_normalization_mcp_preserves_localities_and_event_sites(tmp_path):
    database_path = tmp_path / "places.rmtree"
    output_path = tmp_path / "normalized.rmtree"
    make_database(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.executescript("""
            ALTER TABLE EventTable ADD COLUMN PlaceID INTEGER;
            ALTER TABLE EventTable ADD COLUMN SiteID INTEGER;
            CREATE TABLE PlaceTable (
                PlaceID INTEGER PRIMARY KEY, PlaceType INTEGER, Name TEXT, Normalized TEXT,
                Reverse TEXT, MasterID INTEGER
            );
            INSERT INTO PlaceTable VALUES
                (1, 0, 'Ellwangen (Jagst), Ostalbkreis', '', 'Ostalbkreis, Ellwangen (Jagst)', 0),
                (2, 0, 'Ellwangen, Jagstkreis, Württemberg', '', 'Württemberg, Jagstkreis, Ellwangen', 0),
                (3, 0, 'Bühlertann, Oberamt Ellwangen, Württemberg', '', '', 0),
                (4, 0, 'Ellwangen, Leutkirch, Württemberg', '', '', 0),
                (5, 0, 'Ellwangen, Württemberg', '', '', 0),
                (6, 2, 'Neunheim', '', '', 2),
                (7, 0, 'Sankt Vitus Katholisch, Ellwangen, Jagstkreis', '', '', 0),
                (8, 0, 'Schwäbisch Hall, Baden-Württemberg', '', '', 0),
                (9, 0, 'Schwäbisch Hall, Baden-Wuerttemberg', '', '', 0),
                (10, 0, 'Ellwangen, Jagstkreis, Wuerttemberg', '', '', 0);
            UPDATE EventTable SET PlaceID = 2, SiteID = 6 WHERE EventID = 1;
            INSERT INTO EventTable
                SELECT PlaceID + 10, 1, 0, 1, PlaceID, 0 FROM PlaceTable WHERE PlaceType = 0;
        """)

    args = {
        "target_place_id": 1,
        "locality_aliases": ["Ellwangen", "Ellwangen (Jagst)"],
        "confirmation_terms": ["Jagstkreis", "Ostalbkreis", "Oberamt Ellwangen"],
        "exclusion_terms": ["Leutkirch"],
    }
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "rootsmagic_mcp.server", "--database", str(database_path),
            "--place-normalization-output", str(output_path),
        ],
        env={**os.environ, "PYTHONPATH": str(Path("src").resolve())},
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            preview = await session.call_tool("preview_event_place_normalization", args)
            assert not preview.isError
            report = json.loads(preview.content[0].text)
            assert {row["place_id"]: row["status"] for row in report["places"]} == {
                2: "rename_candidate", 4: "excluded_jurisdiction",
                5: "needs_confirmation", 10: "rename_candidate",
            }
            similar = await session.call_tool("find_similar_event_places", {
                "region_terms": ["Ellwangen", "Jagstkreis"], "exclusion_terms": ["Leutkirch"],
                "min_similarity": 0.8, "limit": 1,
            })
            assert not similar.isError
            pairs = json.loads(similar.content[0].text)["pairs"]
            assert {pairs[0][key]["place_id"] for key in ("place_a", "place_b")} == {2, 10}
            assert "examples" not in pairs[0]

            export_args = {**args, "expected_target_name": report["new_name"], "approved_places": {
                "2": "Ellwangen, Jagstkreis, Württemberg",
            }}
            invalid = await session.call_tool("create_normalized_place_copy", {
                **export_args, "approved_places": {"3": "Bühlertann, Oberamt Ellwangen, Württemberg"},
            })
            assert invalid.isError and not output_path.exists()
            exported = await session.call_tool("create_normalized_place_copy", export_args)
            assert not exported.isError
            assert (await session.call_tool("create_normalized_place_copy", export_args)).isError

    with sqlite3.connect(database_path) as source, sqlite3.connect(output_path) as output:
        assert source.execute("SELECT Name FROM PlaceTable WHERE PlaceID = 2").fetchone()[0] == (
            "Ellwangen, Jagstkreis, Württemberg"
        )
        assert output.execute("SELECT Name, Reverse FROM PlaceTable WHERE PlaceID = 2").fetchone() == (
            report["new_name"], "Ostalbkreis, Ellwangen (Jagst)",
        )
        assert output.execute("SELECT Name, MasterID FROM PlaceTable WHERE PlaceID = 6").fetchone() == (
            "Neunheim", 2,
        )
        assert output.execute("SELECT PlaceID, SiteID FROM EventTable WHERE EventID = 1").fetchone() == (
            2, 6,
        )
        assert output.execute("SELECT Name FROM PlaceTable WHERE PlaceID = 3").fetchone()[0].startswith(
            "Bühlertann,"
        )
