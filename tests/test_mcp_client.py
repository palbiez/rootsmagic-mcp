import os
import sys
import json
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
