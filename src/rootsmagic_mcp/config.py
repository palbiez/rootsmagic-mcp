from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path
    mode: str = "read_only"
    max_page_size: int = 50
    ollama_base_url: str = "http://127.0.0.1:11434"

    @classmethod
    def from_env(cls, database_path: str | Path | None = None) -> "Settings":
        value = database_path or os.environ.get("ROOTSMAGIC_DATABASE_PATH")
        if not value:
            raise ValueError("Set ROOTSMAGIC_DATABASE_PATH or pass database_path explicitly")
        mode = os.environ.get("ROOTSMAGIC_DATABASE_MODE", "read_only")
        if mode != "read_only":
            raise ValueError("Only read_only mode is supported in phase 1")
        page_size = int(os.environ.get("ROOTSMAGIC_MAX_PAGE_SIZE", "50"))
        if not 1 <= page_size <= 500:
            raise ValueError("ROOTSMAGIC_MAX_PAGE_SIZE must be between 1 and 500")
        ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
        return cls(Path(value).expanduser().resolve(), mode, page_size, ollama_url)
