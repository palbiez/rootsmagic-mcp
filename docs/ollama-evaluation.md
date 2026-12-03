# Ollama smoke test

On 2 December 2026, the configured Ollama endpoint was reachable. `/api/tags` reported `qwen3:8b` with tool support, a
40,960-token context, and Q4_K_M quantization.

A data-free smoke test with `qwen3:8b` and `stream=false` returned `Smoke-Test erfolgreich`. No RootsMagic data was sent
to Ollama. Production research must still use bounded local context and keep facts separate from hypotheses.
