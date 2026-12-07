"""Shared, timezone-aware event publication window."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

SEOUL = ZoneInfo("Asia/Seoul")


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"event range must be an ISO date: {value!r}") from exc


def event_start(event: dict[str, Any]) -> datetime | None:
    start = event.get("start")
    value: Any = start.get("dateTime", start.get("date")) if isinstance(start, dict) else start
    if not isinstance(value, str) or not value:
        return None
    try:
        if len(value) == 10:
            return datetime.combine(_parse_date(value), time.min, tzinfo=SEOUL)
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=SEOUL)).astimezone(SEOUL)
    except ValueError:
        return None


@dataclass(frozen=True)
class EventRange:
    start: datetime
    end: datetime

    @classmethod
    def from_dates(cls, start: str, end: str) -> "EventRange":
        start_date = _parse_date(start)
        end_date = _parse_date(end)
        if end_date < start_date:
            raise ValueError("event range end must not precede start")
        return cls(
            datetime.combine(start_date, time.min, tzinfo=SEOUL),
            datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=SEOUL),
        )

    @classmethod
    def default(cls) -> "EventRange":
        return cls.from_dates("2026-10-01", "2026-12-31")

    def __contains__(self, value: object) -> bool:
        return isinstance(value, datetime) and self.start <= value < self.end

    @property
    def start_date(self) -> str:
        return self.start.date().isoformat()

    @property
    def end_date(self) -> str:
        return (self.end.date() - timedelta(days=1)).isoformat()


def filter_events(
    events: Iterable[dict[str, Any]], event_range: EventRange
) -> list[dict[str, Any]]:
    return [
        event
        for event in events
        if (start := event_start(event)) is not None and start in event_range
    ]


def settlement_months(event_range: EventRange) -> tuple[str, ...]:
    """Return every calendar month touched by the inclusive date range."""
    month = event_range.start.date().replace(day=1)
    last = (event_range.end.date() - timedelta(days=1)).replace(day=1)
    months: list[str] = []
    while month <= last:
        months.append(month.strftime("%Y-%m"))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return tuple(months)
