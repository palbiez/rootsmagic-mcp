# FamilySearch place-search MCP

`rootsmagic-place-search` researches unresolved RootsMagic places through the FamilySearch Places
API. It runs locally as a second stdio server alongside [the RootsMagic database server](ollama-mcp-setup.md).
Cherry Studio starts the run and reads its progress. A Python background process handles the searches
independently of the model's context window.

## Prepare the local files

| File | Requirement |
| --- | --- |
| `cherry-ortsrecherche/fs-places-ohne-kandidaten.json` | UTF-8 JSON Lines. Preserve the format-3 header and its local RootsMagic source path. Include one row per PlaceID with an empty `candidates` array. The `.json` extension is intentional. |
| `fs-places.sqlite` | Existing writable cache created by `fs_places scan --cache` for the same tree and response language `de`. The MCP stores new suggestions and progress here. |
| `fs-places-sammlung.sqlite` | Separate reference database created by `fs_place_collect`. The MCP opens it read-only to look up parent descriptions for scoped queries. |

Reuse these files if you already have them. To create them from a working copy, install the
[project dependencies](ollama-mcp-setup.md#cherry-studio-on-windows) and run the following in PowerShell 7
from the repository directory. Use a fresh plan path for the first scan. For an interrupted scan, resume
with the same plan and cache and append `--resume`.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$python = '.\.venv\Scripts\python.exe'
$files = 'C:\Genealogy\RootsMagic'
$tree = Join-Path $files 'tree-working-copy.rmtree'
$plan = Join-Path $files 'places-review.jsonl'
$cache = Join-Path $files 'fs-places.sqlite'
$catalog = Join-Path $files 'fs-places-sammlung.sqlite'
$workDir = Join-Path $files 'cherry-ortsrecherche'
$inputPath = Join-Path $workDir 'fs-places-ohne-kandidaten.json'

& $python -m rootsmagic_mcp.fs_places scan $tree $plan --cache $cache --language de
if ($LASTEXITCODE -ne 0) { throw 'Resume the scan before exporting its open entries.' }

New-Item -ItemType Directory -Force -Path $workDir | Out-Null
$header = Get-Content -LiteralPath $plan -TotalCount 1
$openRows = Get-Content -LiteralPath $plan | Select-Object -Skip 1 | Where-Object {
    $row = ConvertFrom-Json -InputObject $_ -AsHashtable
    $row.Contains('candidates') -and $row.candidates.Count -eq 0
}
@($header) + @($openRows) | Set-Content -LiteralPath $inputPath -Encoding utf8

& $python -m rootsmagic_mcp.fs_place_collect $tree $catalog --language de --admin
```

The scan and collector query FamilySearch. They send place names and geographic context. Keep the
input, databases and request caches local. The catalog can be populated in stages by rerunning the
collector. See the [catalog guide](familysearch-place-catalog.md) for the first-pass cache and the
review and apply workflow.

## Register in Cherry Studio

In **Einstellungen → MCP → Hinzufügen → Von JSON importieren**, import the entry below with paths
adapted to your checkout and data directory. Register it alongside the existing `rootsmagic` server.

```json
{
  "mcpServers": {
    "rootsmagic-place-search": {
      "command": "C:\\AI\\rootsmagic-mcp\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "rootsmagic_mcp.fs_open_places",
        "--input",
        "C:\\Genealogy\\RootsMagic\\cherry-ortsrecherche\\fs-places-ohne-kandidaten.json",
        "--cache",
        "C:\\Genealogy\\RootsMagic\\fs-places.sqlite",
        "--catalog",
        "C:\\Genealogy\\RootsMagic\\fs-places-sammlung.sqlite"
      ],
      "env": {
        "PYTHONPATH": "C:\\AI\\rootsmagic-mcp\\src"
      }
    }
  }
}
```

Assign `rootsmagic-place-search` to **RootsMagic · Ortsrecherche** in the agent settings under
**Fähigkeiten → MCP-Server**. To verify the connection, call `get_open_place_search_status`.
This returns the entry count and saved progress without querying FamilySearch. Use
`preview_open_place` with a PlaceID from the input to inspect its planned queries before starting.

## Run and resume from Cherry Studio

If the agent already has a system prompt, scope any general file-reading or database-write rules
to allow this MCP workflow. The following block can be used as the system prompt for a dedicated
place-search agent.

```text
Du recherchierst historische Ortsangaben aus RootsMagic und antwortest auf Deutsch.
Für die offenen Fälle in cherry-ortsrecherche\fs-places-ohne-kandidaten.json
verwendest du den MCP rootsmagic-place-search.
Der MCP liest die fest konfigurierte Datei, fragt FamilySearch Eintrag für
Eintrag ab und schreibt Kandidaten und Bearbeitungsstand in fs-places.sqlite.
Für diesen Lauf bleiben die RootsMagic-Datenbank und endgültige Zuordnungen unberührt.
Nutze preview_open_place zur Vorschau, get_open_place_search_status für den
Fortschritt und get_open_place_candidates für die Ergebnisse einer PlaceID.
Die Rolle geographic_context bezeichnet den umgebenden Ort und dient der
späteren Prüfung. Ereignisjahre sind bei der Kandidatensuche kein Ausschlussgrund.
Melde den tatsächlichen Werkzeugstatus und verwende ausschließlich belegte FS-IDs.
```

Start a new task with this prompt.

```text
Starte die Ortsrecherche für alle offenen Einträge in
cherry-ortsrecherche\fs-places-ohne-kandidaten.json.
Rufe start_open_place_search ohne place_id auf. Der MCP soll FamilySearch
Eintrag für Eintrag abfragen und Kandidaten direkt in fs-places.sqlite speichern.
Setze einen früheren Lauf bei den noch offenen Einträgen fort.
Rufe anschließend get_open_place_search_status auf und melde den Start,
die Zahl der offenen Einträge und gegebenenfalls den Werkzeugfehler.
```

| Tool | Use |
| --- | --- |
| `preview_open_place` | Show the classification and planned searches for a `place_id` without making API calls. |
| `start_open_place_search` | Start or resume the serial worker. Omit `place_id` for the entire input or supply one open PlaceID for a trial. |
| `get_open_place_search_status` | Show totals, remaining places and whether the worker is active. The run is finished when the worker is inactive and `pending` is zero. |
| `get_open_place_candidates` | Read saved candidate IDs, names, types, validity periods, source URLs and search criteria for one `place_id`. |

The search uses administrative type filters for districts and historical regions. It tries
historical and current names where a known variant applies. For example, it can search for
All Saints Church and Harringworth separately, try Aalen under Württemberg, Deutschland,
or look up York County under South Carolina. A locality found for a church or cemetery is
saved as `geographic_context`. Entries with only this evidence have status `context_only`.
Searches without plausible results have status `no_results`. Rejected queries can be reviewed
from the saved search evidence.

After an interruption or a persistent API error, start again with the same input and cache.
The worker skips entries already committed for that input. Changes to the input file create
a new run identity. Check the saved status before starting another run.

## Review the SQLite results

`FS_places` contains the FamilySearch descriptions. `FS_open_place_candidates` links them to
RootsMagic PlaceIDs with a role. `FS_open_place_progress` records per-entry outcomes.
`FS_open_place_queries` and `FS_open_place_pages` retain the search criteria and compressed
API responses. These tables hold review evidence. Existing decisions remain in `FS_matches`.
Use an explicitly reviewed plan with the [existing apply command](../README.md#familysearch-place-ids)
if you later decide to update the RootsMagic tree.
