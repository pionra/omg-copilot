"""D-23 cutoff and safe projections for pre-cutoff calendar events."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .config import classify_since


def _timestamp(event: dict[str, Any], key: str) -> datetime | None:
    value = event.get(key)
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def event_is_auto_classifiable(event: dict[str, Any]) -> bool:
    """Use Calendar created/updated timestamps, never the event start date."""
    cutoff = classify_since()
    if cutoff is None:
        return False
    return any(
        timestamp is not None and timestamp >= cutoff
        for timestamp in (_timestamp(event, "created"), _timestamp(event, "updated"))
    )


def raw_event_projection(event: dict[str, Any]) -> dict[str, Any]:
    """Expose pre-cutoff events without inventing review, missing, or approval state.

    The deterministic title parser still provides category, PM and the title
    flag so the board can filter 중계/음향/송출 and show who owns the event.
    """
    from .parser import CalendarParser

    try:
        parsed = CalendarParser().parse({"raw": event})["normalized"]
    except Exception:  # a malformed raw event must not break the board
        parsed = {}
    return {
        "status": "정형화 전(원본)",
        "title_status": parsed.get("status"),
        "category": parsed.get("category"),
        "pm": parsed.get("pm"),
        "td": parsed.get("td", []),
        "pay": parsed.get("pay", []),
        "missing": [],
        "checks": [],
        "flags": [],
        "source": "calendar",
        "review_status": "not_normalized",
        "raw": event,
    }
