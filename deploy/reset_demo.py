#!/usr/bin/env python3
"""Restore the approved ICS source and fixture snapshot for the demo.

The SQLite restore is always local. Google Calendar writes are opt-in via
``--restore-test-calendar`` and can only target the configured test calendar.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings
from app.db import database_path, engine
from app.migrations import upgrade
from app.models import (
    AgentRun,
    AgentRunStep,
    CalendarEvent,
    CalendarSource,
    OpsRun,
    SupplementLink,
    SupplementRequest,
)
from app.sync import CalendarWriteService, GoogleCalendarSource

SNAPSHOT = Path(os.getenv("CALENDAR_SNAPSHOT_PATH", ROOT / "fixtures/calendar_snapshot_2026-11-21.json"))
ICS_ARCHIVE = Path(os.getenv("TEST_ICS_ARCHIVE", ROOT / "fixtures/calendar_archive/test-calendar.ics"))


def _event_datetime(event: dict[str, Any], key: str) -> datetime:
    value = event.get(key, {})
    raw = value if isinstance(value, str) else (
        value.get("dateTime") or value.get("date") if isinstance(value, dict) else None
    )
    if not isinstance(raw, str):
        raise ValueError(f"event {event.get('id', '<unknown>')} has no {key}")
    if len(raw) == 10:
        return datetime.fromisoformat(raw).replace(tzinfo=UTC)
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _backup_operational_records() -> dict[str, Any]:
    """Copy durable operational rows before replacing the demo snapshot DB."""
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        events = {event.id: event.google_event_id for event in session.query(CalendarEvent).all()}
        links = []
        for link, request, event in session.query(SupplementLink, SupplementRequest, CalendarEvent).join(
            SupplementRequest, SupplementRequest.id == SupplementLink.supplement_request_id
        ).join(CalendarEvent, CalendarEvent.id == SupplementRequest.calendar_event_id).all():
            links.append({
                "event_google_id": event.google_event_id,
                "stage": request.stage, "missing_items": request.missing_items,
                "status": request.status, "assignee_email": request.assignee_email,
                "token_hash": link.token_hash, "token_value": link.token_value,
                "expires_at": link.expires_at,
            })
        agents = []
        for row in session.query(AgentRun).all():
            values = {column.name: getattr(row, column.name) for column in AgentRun.__table__.columns}
            values["calendar_event_google_id"] = events.get(row.calendar_event_id)
            agents.append(values)
        steps = [
            {column.name: getattr(row, column.name) for column in AgentRunStep.__table__.columns}
            for row in session.query(AgentRunStep).all()
        ]
        ops = [
            {column.name: getattr(row, column.name) for column in OpsRun.__table__.columns}
            for row in session.query(OpsRun).all()
        ]
        return {"agents": agents, "steps": steps, "ops": ops, "links": links}


def _restore_operational_records(session: Any, backup: dict[str, Any]) -> None:
    """Restore rows byte-for-byte, remapping only regenerated event UUIDs."""
    by_google_id = {event.google_event_id: event.id for event in session.query(CalendarEvent).all()}
    for values in backup["ops"]:
        session.add(OpsRun(**values))
    agent_ids: set[str] = set()
    for values in backup["agents"]:
        values = dict(values)
        values.pop("calendar_event_google_id", None)
        event_google_id = next(
            (item["calendar_event_google_id"] for item in backup["agents"] if item["id"] == values["id"]),
            None,
        )
        values["calendar_event_id"] = by_google_id.get(event_google_id)
        session.add(AgentRun(**values))
        agent_ids.add(values["id"])
    for values in backup["steps"]:
        if values["agent_run_id"] in agent_ids:
            session.add(AgentRunStep(**values))
    session.flush()
    for saved in backup.get("links", []):
        event_id = by_google_id.get(saved["event_google_id"])
        if event_id is None or not saved["token_value"]:
            continue
        request = SupplementRequest(
            calendar_event_id=event_id, stage=saved["stage"],
            missing_items=saved["missing_items"] or [], status=saved["status"],
            assignee_email=saved["assignee_email"],
        )
        session.add(request)
        session.flush()
        session.add(SupplementLink(
            supplement_request_id=request.id, token_hash=saved["token_hash"],
            token_value=saved["token_value"], expires_at=saved["expires_at"],
        ))


def _record_reset(status: str, started_at: datetime, finished_at: datetime, error: str | None = None) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    reset_engine = create_engine(f"sqlite:///{database_path()}", connect_args={"check_same_thread": False})
    try:
        upgrade(reset_engine)
        with Session(reset_engine) as session:
            session.add(OpsRun(
                run_type="demo_reset", trigger_type="systemd", status=status,
                started_at=started_at, finished_at=finished_at,
                duration_ms=max(0, int((finished_at - started_at).total_seconds() * 1000)),
                failure_reason=error, result={"preserved_operational_tables": ["ops_runs", "agent_runs", "agent_run_steps"]},
                alert=status != "success",
            ))
            session.commit()
    finally:
        reset_engine.dispose()
def restore_snapshot_to_database(events: list[dict[str, Any]], calendar_id: str) -> int:
    """Atomically replace the demo snapshot while retaining operational history."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    db = database_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    backup = {"agents": [], "steps": [], "ops": [], "links": []}
    if db.exists():
        upgrade(engine)
        backup = _backup_operational_records()
    temporary = db.with_name(f".{db.name}.reset-tmp")
    if temporary.exists():
        temporary.unlink()
    temporary_engine = create_engine(f"sqlite:///{temporary}", connect_args={"check_same_thread": False})
    try:
        upgrade(temporary_engine)
        with Session(temporary_engine) as session:
            source = CalendarSource(
                google_calendar_id=calendar_id, display_name="OMG demo fixture",
                source_kind="fixture", is_write_allowed=False,
            )
            session.add(source)
            session.flush()
            for event in events:
                creator = event.get("creator")
                session.add(CalendarEvent(
                    calendar_source_id=source.id, google_event_id=event["id"],
                    ical_uid=event.get("iCalUID") or event.get("id"),
                    creator_email=creator.get("email") if isinstance(creator, dict) else None,
                    google_etag=str(event.get("etag", event.get("updated", event["id"]))),
                    google_updated_at=_event_datetime(event, "updated") if event.get("updated") else None,
                    raw_title=event.get("summary"), raw_location=event.get("location"),
                    raw_description=event.get("description"), raw_start=_event_datetime(event, "start"),
                    raw_end=_event_datetime(event, "end"),
                    raw_timezone=(event.get("start") or {}).get("timeZone") if isinstance(event.get("start"), dict) else None,
                    raw_extended_properties=event.get("extendedProperties"),
                    is_deleted=event.get("status") == "cancelled",
                ))
            session.flush()
            _restore_operational_records(session, backup)
            session.commit()
        temporary_engine.dispose()
        os.replace(temporary, db)
        return len(events)
    except Exception:
        temporary_engine.dispose()
        if temporary.exists():
            temporary.unlink()
        raise


def parse_ics(path: Path) -> list[dict[str, Any]]:
    """Parse the portable VEVENT fields needed by the Calendar API writer."""
    lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            if "UID" not in current or "DTSTART" not in current:
                raise ValueError("ICS event must include UID and DTSTART")
            event: dict[str, Any] = {"id": current["UID"], "summary": current.get("SUMMARY", "")}
            for source, target in (("DTSTART", "start"), ("DTEND", "end")):
                if source in current:
                    value = current[source]
                    event[target] = {"date": value} if len(value) == 8 else {"dateTime": value}
            for source, target in (("LOCATION", "location"), ("DESCRIPTION", "description")):
                if source in current:
                    event[target] = current[source]
            events.append(event)
            current = None
        elif current is not None and ":" in line:
            name, value = line.split(":", 1)
            current[name.split(";", 1)[0]] = value
    return events


def restore_test_calendar(ics_events: list[dict[str, Any]], calendar_id: str) -> int:
    source = GoogleCalendarSource()
    writer = CalendarWriteService(source)
    for event in ics_events:
        if writer.insert(calendar_id, event) is None:
            raise RuntimeError("calendar write hourly limit reached")
    return len(ics_events)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore-test-calendar", action="store_true")
    args = parser.parse_args()
    started_at = datetime.now(UTC)
    try:
        snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        if not isinstance(snapshot, list) or not all(isinstance(item, dict) for item in snapshot):
            raise ValueError("calendar snapshot must be a JSON array of event objects")
        calendar_id = settings().calendar_id or "fixture-calendar"
        imported = restore_snapshot_to_database(snapshot, calendar_id)
    except Exception as exc:
        finished_at = datetime.now(UTC)
        if database_path().exists():
            _record_reset("failed", started_at, finished_at, str(exc))
        raise
    _record_reset("success", started_at, datetime.now(UTC))
    if not ICS_ARCHIVE.is_file():
        print(f"ICS archive not found; skipped calendar restore: {ICS_ARCHIVE}")
    else:
        ics_events = parse_ics(ICS_ARCHIVE)
        if args.restore_test_calendar:
            written = restore_test_calendar(ics_events, calendar_id)
            print(f"restored {written} ICS events to test calendar")
        else:
            print(f"validated {len(ics_events)} archived ICS events (calendar write not requested)")
    print(f"imported {imported} fixture events into SQLite at {database_path()}")



if __name__ == "__main__":
    main()