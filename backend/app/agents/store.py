"""Persistence and batch entry points for classification results."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import EventParse
from .classify import ClassifyAgent


def persist_classification(
    session: Session,
    *,
    calendar_event_id: str,
    event_version_id: str,
    raw: dict[str, Any],
    agent: ClassifyAgent | None = None,
) -> EventParse:
    existing = session.scalar(
        select(EventParse).where(EventParse.event_version_id == event_version_id)
    )
    if existing is not None:
        return existing
    result = (agent or ClassifyAgent()).run(raw)
    normalized = result["normalized"]
    row = EventParse(
        calendar_event_id=calendar_event_id,
        event_version_id=event_version_id,
        parser_version="d20-classify-v1",
        raw=result["raw"],
        normalized=normalized,
        confidence=normalized.get("confidence"),
        flags=normalized.get("flags"),
        parse_status="success",
        created_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return row


def classify_batch(
    session: Session, events: list[dict[str, Any]], *, agent: ClassifyAgent | None = None
) -> list[EventParse]:
    rows: list[EventParse] = []
    for event in events:
        version_id = str(
            event.get("event_version_id") or event.get("version_id") or event.get("id")
        )
        event_id = str(event.get("calendar_event_id") or event.get("id"))
        rows.append(
            persist_classification(
                session,
                calendar_event_id=event_id,
                event_version_id=version_id,
                raw=event,
                agent=agent,
            )
        )
    return rows
