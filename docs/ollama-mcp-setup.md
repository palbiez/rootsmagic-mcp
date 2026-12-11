# Connect the RootsMagic MCP servers to Cherry Studio and Ollama

Cherry Studio can use Ollama as its local model provider and start either MCP server over stdio.
The `rootsmagic` server provides tree research and validation tools. The `rootsmagic-place-search`
server runs FamilySearch follow-up queries and stores the results in a separate SQLite cache.
The place-search server does not call Ollama.

## 1. Install and start Ollama

Install Ollama for your operating system and verify that the service is running:

```powershell
ollama serve
```

In a second terminal, download a model. The tested model is:

```powershell
ollama pull qwen3:8b
ollama list
```

Use the local endpoint configured by your Ollama installation, for example `http://localhost:11434`. If Ollama runs on
another machine, set `OLLAMA_BASE_URL` to that machine's address only when the service is intentionally exposed and
firewall access is restricted. Do not commit the address to this repository.

## 2. Configure the RootsMagic database server

Set the endpoint before starting the server:

```powershell
$env:OLLAMA_BASE_URL = "http://localhost:11434"
$env:PYTHONPATH = "src"
python -m rootsmagic_mcp.server --database .\<working-copy>.rmtree
```

For the network endpoint:

```powershell
$env:OLLAMA_BASE_URL = "http://<ollama-host>:11434"
```

The server lists available models and requires an explicit model name for generation. Use `qwen3:8b`; no model is
hard-coded in the server.

## 3. Configure an MCP client

An MCP client such as an MCP-capable desktop application must start the server over stdio. The generic configuration is:

```json
{
  "mcpServers": {
    "rootsmagic": {
      "command": "python",
      "args": [
        "-m",
        "rootsmagic_mcp.server",
        "--database",
        "C:\\path\\to\\<working-copy>.rmtree"
      ],
      "env": {
        "PYTHONPATH": "C:\\path\\to\\rootsmagic-mcp\\src",
        "OLLAMA_BASE_URL": "http://localhost:11434"
      }
    }
  }
}
```

Replace the paths with absolute paths on the machine that runs the MCP server. If the client runs on another machine,
the database path is local to the server process, while `OLLAMA_BASE_URL` must point to the machine running Ollama.

### Cherry Studio on Windows

Install the project's dependencies in the Python environment that Cherry Studio will launch.
From the repository folder, use Python 3.13 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In Cherry Studio, open **Einstellungen → MCP → Hinzufügen → Von JSON importieren** and add the
RootsMagic database server if it is not already registered.

```json
{
  "mcpServers": {
    "rootsmagic": {
      "command": "C:\\AI\\rootsmagic-mcp\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "rootsmagic_mcp.server",
        "--database",
        "C:\\path\\to\\<working-copy>.rmtree"
      ],
      "env": {
        "PYTHONPATH": "C:\\AI\\rootsmagic-mcp\\src",
        "ROOTSMAGIC_DATABASE_MODE": "read_only",
        "OLLAMA_BASE_URL": "http://localhost:11434"
      }
    }
  }
}
```

Replace the database path with the working copy used for the current task. The Python executable must be the one from
the virtual environment in the MCP checkout. Configure Ollama in Cherry Studio separately with the local endpoint and
select the installed model, for example `qwen3:8b`. Restart or refresh the MCP connection after saving the server.

Successful verification in Cherry Studio consists of seeing the RootsMagic tools and calling `get_database_info`.
Keep `ROOTSMAGIC_DATABASE_MODE` set to `read_only` while validating the connection.

For the second server, import the [place-search configuration](familysearch-place-search-mcp.md#register-in-cherry-studio)
as a separate entry. In the settings of each agent, select the appropriate MCP server under **Fähigkeiten → MCP-Server**.
Verify `rootsmagic` with `get_database_info` and `rootsmagic-place-search` with `get_open_place_search_status`.

### Calling tools from the chat

You can ask the agent to call a tool by name. For example:

```text
Führe auf dem RootsMagic MCP `get_findings` aus und fasse die Ergebnisse auf Deutsch zusammen.
```

No person ID is required for this request. The tool uses its defaults (`limit=50`, `offset=0`) and returns the first
page of findings across the database. For more results, ask the agent to continue with the next page, for example:

```text
Rufe `get_findings` mit offset=50 und limit=50 auf und fasse nur neue Findings zusammen.
```

For a specific person, provide a name rather than an ID if possible. The agent should first call `search_persons` and
then call `get_findings` with the matching `person_id`:

```text
Suche nach Maria Mustermann und zeige anschließend nur die Findings für diese Person.
```

You can also provide the ID directly:

```text
Führe `get_findings` für person_id=123 aus.
```

For similar places in life events, call the dedicated tool rather than `get_findings`:

```text
Suche mit `find_similar_event_places` nach ähnlichen, aber nicht identischen Orten der Lebensereignisse.
Prüfe insbesondere Varianten wie „Dettingen“ und „Dettlingen“ und gib die betroffenen Personen mit Namen aus.
```

The result is a candidate list only. Similarity does not prove that two historical places are identical; verify the
place hierarchy, jurisdiction, dates, and sources before proposing a normalization.

For a regional search, send the filter with the MCP call. The filter uses the stored place labels and applies to
both names before the limit. Set `include_examples` to `true` if you need the linked person and event examples.

```json
{
  "region_terms": ["Ellwangen", "Jagstkreis", "Jagst-Kreis", "Ostalbkreis"],
  "exclusion_terms": ["Leutkirch", "Rot an der Rot", "Landkreis Biberach"],
  "min_similarity": 0.8,
  "limit": 100
}
```

Use `preview_event_place_normalization` to review renames for one locality. The first comma-separated component
must match a supplied locality alias. For **Ellwangen (Jagst), Ostalbkreis, Baden-Württemberg, Deutschland**,
replace the example `target_place_id` with the PlaceID from your database.

```json
{
  "target_place_id": 1,
  "locality_aliases": ["Ellwangen", "Ellwangen (Jagst)", "Ellwangen (Oa. Ellwangen)"],
  "confirmation_terms": [
    "Ellwangen (Jagst)", "Ellwangen (Oa. Ellwangen)", "Ellwangen, Ellwangen",
    "Oberamt Ellwangen", "Ellwangen Fürstpropstei", "Jagstkreis", "Ostalbkreis"
  ],
  "exclusion_terms": ["Leutkirch", "Rot an der Rot", "Landkreis Biberach"]
}
```

Review the rows marked `needs_confirmation` against their sources before adding any confirmation term.
Bühlertann, other nearby localities and church labels have their own first components. Existing event site
links such as Neunheim are preserved.

To enable `create_normalized_place_copy`, append `--place-normalization-output` and an unused absolute
`.rmtree` path to the server's argument list and reconnect. Repeat the preview filters, set
`expected_target_name` to the reviewed target name, and map each reviewed ID to its exact old name in
`approved_places`. The tool creates a new database file and rechecks the approved names. The source stays
read-only. Each place record keeps its ID, so identical labels can still appear as several rows. Open the copy
in RootsMagic to review the result.

### GOV and historical places

- `search_gov_places` resolves a locality with an optional jurisdiction hint. For example, use
  `{"locality":"Eckartsweiler","jurisdiction":"Öhringen"}` and review the match to `ECKLERJN49SE`.
- `get_gov_place_history` returns the original GOV validity periods, precision and source references.
- `get_gov_jurisdiction_at_date` looks up jurisdiction on an ISO date. An empty result can be a gap in GOV.

Run the batch matcher with the same Python environment as the MCP. Omit `--limit` to cover all primary places.
The tool reads the tree and writes a new JSONL report. It sends the primary locality and optional second place
component to GOV. It checks for a direct, uniquely matching GOV parent reference and logs lookup errors for review.
It does not send person records, notes or event dates. Use `--after-place-id` and a new report path when resuming an
interrupted inspection. Use `--cache` for a separate, reusable SQLite response cache.
The MCP server can also use this file via `--gov-cache`.

```powershell
python -m rootsmagic_mcp.gov_batch --database tree.rmtree --report gov-review.jsonl --cache gov-cache.sqlite --limit 20
```

In RootsMagic, use a separate line such as `GOV: ECKLERJN49SE` for a verified match. The identifier refers to the
place across time. The validity periods of names and administrative memberships belong in the gazetteer, with
their sources and original precision. The batch matcher and the GOV MCP tools are read-only.

After running a complete report, check the matched GOV object types and then apply the verified notes with
RootsMagic closed. Only verified locality matches are applied. The importer checks that the report describes
the current place list, preserves existing note text and saves a verified ZIP backup before the transaction.

The follow-up analysis in `rootsmagic_mcp.gov_refine` filters GOV results by object type, compares multilingual
place labels and uses event dates and the named jurisdictions as evidence. FamilySearch candidates are reported
separately. For unresolved RootsMagic places, the report includes event IDs, person or family IDs and year precision.

```powershell
python -m rootsmagic_mcp.gov_notes --report gov-review.jsonl --verify-to gov-verified.jsonl
python -m rootsmagic_mcp.gov_notes --database tree.rmtree --report gov-verified.jsonl --backup before-gov.zip
```

Cherry Studio may ask you to confirm the tool call. This is expected and should remain enabled for write-capable tools;
the RootsMagic server itself remains read-only when `ROOTSMAGIC_DATABASE_MODE=read_only` is configured.

### Recommended Cherry Studio agent configuration

Use a dedicated agent, for example `Roots magic Gen`, with a German system prompt that keeps the model focused on
genealogical evidence and prevents unauthorized database changes:

```text
Du bist ein spezialisierter Assistent für genealogische und familiengeschichtliche Recherchen.

Dir stehen die Werkzeuge des RootsMagic MCP Servers zur Verfügung.

Regeln:

- Verwende bei Fragen zu Personen, Familien, Ereignissen und Quellen vorrangig die MCP-Werkzeuge.
- Ermittle benötigte Personen-IDs selbstständig.
- Führe bei Bedarf mehrere aufeinanderfolgende Tool Calls aus.
- Erfinde keine Personen, Daten, Orte oder Verwandtschaftsbeziehungen.
- Unterscheide belegte Fakten von genealogischen Hypothesen.
- Berücksichtige hinterlegte Quellen und Quellenzitate.
- Weise ausdrücklich auf widersprüchliche oder fehlende Daten hin.
- Führe ohne ausdrückliche Genehmigung keine schreibenden oder löschenden Operationen aus.
- Antworte auf Deutsch.
```

The working configuration was verified with Cherry Studio using the Windows Python executable from the MCP
checkout, the local RootsMagic working copy, `PYTHONPATH` pointing to `src`, and `ROOTSMAGIC_DATABASE_MODE=read_only`.
The database filename is intentionally not included in this documentation; configure the local working-copy path only
inside Cherry Studio. Keep the system prompt separate from the MCP server configuration so that it can be revised
without changing the server process.

## 4. Verify the connection

First verify Ollama independently:

```powershell
Invoke-RestMethod "$env:OLLAMA_BASE_URL/api/tags"
```

Then use the MCP client to initialize the server and call `get_database_info`. For model-backed research, call the
available Ollama/model tool with `model="qwen3:8b"`. Keep the context bounded with the person-context and prompt tools.

## Safety notes

- Ollama is local, but prompts can still contain private genealogical data; restrict network exposure.
- The MCP server is read-only by default.
- A local LLM may produce hypotheses, not genealogical proof.
- Facts, deterministic findings, hypotheses, and references remain separate.
- FamilySearch synchronization must still be started and confirmed in RootsMagic; Ollama cannot perform that task.
