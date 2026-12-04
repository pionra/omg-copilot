"""Read-only calendar synchronization and temporary snapshot storage.

The adapter deliberately has no calendar write operations. Fixture mode is the
safe integration seam until OAuth credentials are supplied for the test calendar.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

CALENDAR_ID = (
    "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff"
    "@group.calendar.google.com"
)


class ConnectionRequiredError(RuntimeError):
    """Raised when a live Calendar connection is requested but unavailable."""


@dataclass(frozen=True)
class SyncSnapshot:
    calendar_id: str
    mode: str
    events: list[dict[str, Any]]
    event_ids: set[str]
    synced_at: str
    next_sync_token: str | None = None

    @property
    def count(self) -> int:
        return len(self.events)

    @property
    def parser_inputs(self) -> list[dict[str, dict[str, Any]]]:
        return [{"raw": copy.deepcopy(event)} for event in self.events]

    @property
    def limitations(self) -> list[str]:
        return (
            []
            if self.next_sync_token
            else ["nextSyncToken unavailable; next sync is a full snapshot"]
        )


@dataclass(frozen=True)
class SyncResult:
    status: str
    mode: str
    count: int
    event_ids: set[str]
    synced_at: str
    next_sync_token: str | None
    limitations: list[str]


class CalendarReadSource(Protocol):
    def fetch_events(self, calendar_id: str) -> list[dict[str, Any]]: ...


class SyncStore(Protocol):
    def save(self, snapshot: SyncSnapshot) -> None: ...

    def load(self) -> SyncSnapshot: ...

    def has_snapshot(self) -> bool: ...


def validate_events(events: list[dict[str, Any]]) -> set[str]:
    """Validate the event identity invariant before anything is stored."""
    event_ids: list[str] = []
    for event in events:
        event_id = event.get("id")
        if not isinstance(event_id, str) or not event_id:
            raise ValueError("missing event id")
        event_ids.append(event_id)
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("duplicate event id")
    return set(event_ids)


class FixtureCalendarSource:
    """Read a Google Calendar API-shaped JSON array from an explicit fixture."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._events = self._read_events()

    def _read_events(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"could not load calendar fixture: {self.path}") from exc
        if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
            raise ValueError("calendar fixture must be a JSON array of event objects")
        validate_events(payload)
        return copy.deepcopy(payload)

    def fetch_events(self, calendar_id: str) -> list[dict[str, Any]]:
        if calendar_id != CALENDAR_ID:
            raise ValueError("fixture source accepts only the exact test calendar")
        return copy.deepcopy(self._events)


class MemorySyncStore:
    def __init__(self) -> None:
        self._snapshot: SyncSnapshot | None = None

    def save(self, snapshot: SyncSnapshot) -> None:
        self._snapshot = copy.deepcopy(snapshot)

    def load(self) -> SyncSnapshot:
        if self._snapshot is None:
            raise FileNotFoundError("no synchronization snapshot has been stored")
        return copy.deepcopy(self._snapshot)

    def has_snapshot(self) -> bool:
        return self._snapshot is not None


class FileSyncStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, snapshot: SyncSnapshot) -> None:
        payload = {
            "schema_version": 1,
            "calendar_id": snapshot.calendar_id,
            "mode": snapshot.mode,
            "synced_at": snapshot.synced_at,
            "next_sync_token": snapshot.next_sync_token,
            "count": snapshot.count,
            "event_ids": sorted(snapshot.event_ids),
            "events": snapshot.events,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def load(self) -> SyncSnapshot:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise FileNotFoundError(
                f"synchronization snapshot is unavailable: {self.path}"
            ) from exc
        events = payload.get("events")
        if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
            raise ValueError("stored synchronization snapshot has invalid events")
        event_ids = validate_events(events)
        declared_ids = payload.get("event_ids")
        if declared_ids != sorted(event_ids) or payload.get("count") != len(events):
            raise ValueError(
                "stored synchronization snapshot identity metadata does not match events"
            )
        return SyncSnapshot(
            calendar_id=payload["calendar_id"],
            mode=payload["mode"],
            events=copy.deepcopy(events),
            event_ids=event_ids,
            synced_at=payload["synced_at"],
            next_sync_token=payload.get("next_sync_token"),
        )

    def has_snapshot(self) -> bool:
        return self.path.is_file()


class SyncService:
    def __init__(self, source: CalendarReadSource, store: SyncStore, mode: str = "fixture") -> None:
        if mode not in {"fixture", "live"}:
            raise ValueError("mode must be fixture or live")
        self.source = source
        self.store = store
        self.mode = mode

    def sync(self, calendar_id: str = CALENDAR_ID) -> SyncResult:
        if self.mode == "live":
            raise ConnectionRequiredError(
                "connection-required: OAuth read-only Calendar credentials are unavailable"
            )
        if calendar_id != CALENDAR_ID:
            raise ValueError("only the exact test calendar is allowed")
        events = self.source.fetch_events(calendar_id)
        event_ids = validate_events(events)
        synced_at = datetime.now(UTC).isoformat()
        snapshot = SyncSnapshot(
            calendar_id=calendar_id,
            mode=self.mode,
            events=events,
            event_ids=event_ids,
            synced_at=synced_at,
        )
        self.store.save(snapshot)
        return SyncResult(
            "success",
            self.mode,
            snapshot.count,
            event_ids,
            synced_at,
            None,
            snapshot.limitations,
        )

    def read_back(self) -> SyncSnapshot:
        return self.store.load()
