# External MCP client test

`tests/test_mcp_client.py` starts the RootsMagic MCP server over stdio with a synthetic SQLite database. An independent
MCP client initializes the session, lists tools, and calls `get_database_info`. The response is read from MCP text content
and checked for `compatible=true`.

This verifies the protocol boundary between client and server without using private data or the working copy.
