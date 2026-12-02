# Ollama Smoke-Test

Am 02.12.2026 war `http://127.0.0.1:11434` erreichbar. Der Aufruf von `/api/tags` meldete unter anderem `qwen3:8b` mit Tool-Unterstützung, 40.960 Kontextplätzen und Q4_K_M-Quantisierung.

Ein datenfreier Smoke-Test mit `qwen3:8b` und `stream=false` lieferte erfolgreich `Smoke-Test erfolgreich`. Es wurden dabei keine RootsMagic-Daten an Ollama übertragen. Produktive genealogische Auswertungen müssen weiterhin den begrenzten lokalen Kontext und die Trennung von Fakten und Hypothesen verwenden.
