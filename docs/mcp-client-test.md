# Externer MCP-Client-Test

Der Test `tests/test_mcp_client.py` startet den RootsMagic-MCP-Server über stdio mit einer synthetischen SQLite-Datei. Ein unabhängiger MCP-Client initialisiert die Sitzung, listet Werkzeuge und ruft `get_database_info` auf. Die Antwort wird aus dem MCP-Text-Content gelesen und auf `compatible=true` geprüft.

Damit ist die Protokollgrenze zwischen Client und Server getestet; es werden keine privaten Daten und keine Arbeitskopie verwendet.
