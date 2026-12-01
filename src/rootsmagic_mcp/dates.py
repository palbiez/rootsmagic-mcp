from __future__ import annotations

from datetime import date
import re
from typing import Any


MAX_SORT_DATE = 9223372036854775807
_EXACT = re.compile(r"^D\.\+(\d{8})\.\.\+(\d{8})\.\.$")


def inspect_date(value: str | None, sort_date: int | None = None) -> dict[str, Any]:
    """Inspect a RootsMagic date without pretending to decode unknown variants."""
    result: dict[str, Any] = {
        "raw": value,
        "sort_date": sort_date,
        "sort_date_is_blank_sentinel": sort_date == MAX_SORT_DATE,
        "kind": "unknown",
    }
    if not value:
        result["kind"] = "blank"
        return result
    match = _EXACT.fullmatch(value)
    if not match:
        return result
    day_value, time_value = match.groups()
    try:
        parsed = date(int(day_value[:4]), int(day_value[4:6]), int(day_value[6:8]))
    except ValueError:
        return result
    result.update({
        "kind": "exact",
        "date": parsed.isoformat(),
        "year": parsed.year,
        "month": parsed.month,
        "day": parsed.day,
        "time_code": time_value,
    })
    return result
