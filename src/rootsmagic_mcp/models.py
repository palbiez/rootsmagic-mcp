from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Person:
    person_id: int
    unique_id: str | None
    given: str | None
    surname: str | None
    display_name: str | None
    sex: str | None
    living: bool | None
    private: bool | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
