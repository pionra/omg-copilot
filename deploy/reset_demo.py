#!/usr/bin/env python3
"""Restore the approved ICS source and fixture snapshot for the demo.

The SQLite restore is always local. Google Calendar writes are opt-in via
``--restore-test-calendar`` and can only target the configured test calendar.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings  # noqa: E402
from app.db import database_path, engine  # noqa: E402
from app.migrations import upgrade  # noqa: E402
from app.models import CalendarEvent, CalendarSource  # noqa: E402
from app.sync import CalendarWriteService, GoogleCalendarSource  # noqa: E402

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


def restore_snapshot_to_database(events: list[dict[str, Any]], calendar_id: str) -> int:
    """Recreate the local demo DB and import every snapshot event."""
    db = database_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    upgrade(engine)
    with engine.begin() as connection:
        source = CalendarSource(
            google_calendar_id=calendar_id,
            display_name="OMG demo fixture",
            source_kind="fixture",
            is_write_allowed=False,
        )
        from sqlalchemy.orm import Session

        with Session(bind=connection) as session:
            session.add(source)
            session.flush()
            for event in events:
                creator = event.get("creator")
                creator_email = creator.get("email") if isinstance(creator, dict) else None
                session.add(
                    CalendarEvent(
                        calendar_source_id=source.id,
                        google_event_id=event["id"],
                        ical_uid=event.get("iCalUID") or event.get("id"),
                        creator_email=creator_email,
                        google_etag=str(event.get("etag", event.get("updated", event["id"]))),
                        google_updated_at=_event_datetime(event, "updated")
                        if event.get("updated")
                        else None,
                        raw_title=event.get("summary"),
                        raw_location=event.get("location"),
                        raw_description=event.get("description"),
                        raw_start=_event_datetime(event, "start"),
                        raw_end=_event_datetime(event, "end"),
                        raw_timezone=(event.get("start") or {}).get("timeZone")
                        if isinstance(event.get("start"), dict)
                        else None,
                        raw_extended_properties=event.get("extendedProperties"),
                        is_deleted=event.get("status") == "cancelled",
                    )
                )
            session.commit()
    return len(events)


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
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if not isinstance(snapshot, list) or not all(isinstance(item, dict) for item in snapshot):
        raise SystemExit("calendar snapshot must be a JSON array of event objects")
    calendar_id = settings().calendar_id or "fixture-calendar"
    restored = ROOT / "fixtures/calendar_snapshot_restored.json"
    shutil.copyfile(SNAPSHOT, restored)
    imported = restore_snapshot_to_database(snapshot, calendar_id)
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
    print(f"copied snapshot to {restored}")


if __name__ == "__main__":
    main()