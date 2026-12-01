from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class OllamaError(RuntimeError):
    """Raised when the configured Ollama endpoint cannot serve a request."""


class OllamaClient:
    def __init__(self, base_url: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.base_url + path, data=body, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise OllamaError(f"Ollama request failed at {self.base_url}{path}") from exc

    def list_models(self) -> list[str]:
        return [model["name"] for model in self._request("/api/tags").get("models", []) if model.get("name")]

    def generate(self, model: str, prompt: str, *, stream: bool = False) -> str:
        if not model.strip():
            raise ValueError("An Ollama model must be selected explicitly")
        result = self._request("/api/generate", {"model": model, "prompt": prompt, "stream": stream})
        return str(result.get("response", ""))
