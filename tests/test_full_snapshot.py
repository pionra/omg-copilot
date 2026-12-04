import json
from pathlib import Path

from app.parser import CalendarParser

SNAPSHOT_PATH = Path(__file__).parents[1] / "fixtures" / "calendar_snapshot_2026-11-21.json"


def test_full_calendar_snapshot_parses_without_exceptions() -> None:
    events = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    parser = CalendarParser()
    outputs = [parser.parse({"raw": event}) for event in events]
    assert len(outputs) == len(events) == 2000
    assert {event["id"] for event in events} == {event["raw"]["id"] for event in outputs}
