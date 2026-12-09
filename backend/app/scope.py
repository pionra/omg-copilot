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
    """Expose pre-cutoff events without inventing review, missing, or approval state."""
    return {
        "status": "정형화 전(원본)",
        "category": None,
        "missing": [],
        "flags": [],
        "source": "calendar",
        "raw": event,
    }
