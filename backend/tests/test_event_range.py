from datetime import datetime

import pytest

from app.event_range import EventRange, event_start, filter_events


@pytest.mark.parametrize(
    ("value", "included"),
    [
        ("2026-09-30T14:59:59Z", False),
        ("2026-09-30T15:00:00+00:00", True),
        ("2026-11-30T14:59:59Z", True),
        ("2026-11-30T15:00:00Z", False),  # 2026-12-01 00:00 KST
    ],
)
def test_event_range_uses_asia_seoul_start_instant(value: str, included: bool) -> None:
    event = {"id": value, "start": {"dateTime": value}}
    actual = event_start(event)
    assert (actual is not None and actual in EventRange.default()) is included


def test_date_only_event_uses_calendar_day_in_asia_seoul() -> None:
    event = {"id": "day", "start": {"date": "2026-11-30"}}
    assert filter_events([event], EventRange.default()) == [event]


def test_range_rejects_invalid_or_missing_starts() -> None:
    events = [{"id": "missing"}, {"id": "bad", "start": {"dateTime": "nope"}}]
    assert filter_events(events, EventRange.default()) == []


def test_range_end_is_exclusive() -> None:
    value = datetime.fromisoformat("2026-12-01T00:00:00+09:00")
    assert value not in EventRange.default()
