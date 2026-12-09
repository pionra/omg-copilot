"""Read-only calendar synchronization and temporary snapshot storage.

The adapter deliberately has no calendar write operations. Fixture mode is the
safe integration seam until OAuth credentials are supplied for the test calendar.
"""
from __future__ import annotations

import copy
import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from .config import settings
from .contact_mask import mask_value
from .event_range import filter_events
from .external_limits import calendar_write_limiter
from .oauth import TokenRefreshError, refresh_if_expired, save_credentials

CALENDAR_ID = os.getenv(
    "GOOGLE_CALENDAR_ID",
    "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com",
)


class ConnectionRequiredError(RuntimeError):
    """Raised when a live Calendar connection is requested but unavailable."""


class OAuthApprovalRequiredError(ConnectionRequiredError):
    """Raised when the first interactive OAuth consent has not completed."""


@dataclass(frozen=True)
class SyncSnapshot:
    calendar_id: str
    mode: str
    events: list[dict[str, Any]]
    event_ids: set[str]
    synced_at: str
    next_sync_token: str | None = None
    range_start: str = "2026-10-01"
    range_end: str = "2026-12-31"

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
    changed_events: list[dict[str, Any]] | None = None


class CalendarReadSource(Protocol):
    def fetch_events(self, calendar_id: str) -> list[dict[str, Any]]: ...

    def get_event(self, calendar_id: str, event_id: str) -> dict[str, Any]: ...


class CalendarWriteProvider(Protocol):
    def insert_event(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]: ...


class CalendarWriteService:
    """Rate-limited boundary for every calendar write provider call."""

    def __init__(self, provider: CalendarWriteProvider, *, limiter: Any | None = None) -> None:
        self._provider = provider
        self._limiter = limiter or calendar_write_limiter()

    def insert(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any] | None:
        if not self._limiter.allow():
            return None
        return self._provider.insert_event(calendar_id, event)


class GoogleCalendarSource:
    """Google Calendar source with the app's approved OAuth scopes."""

    SCOPES = (
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/gmail.send",
    )

    def __init__(
        self,
        *,
        credentials_path: Path | None = None,
        token_path: Path | None = None,
        target_name: str | None = None,
        time_min: str | None = None,
        time_max: str | None = None,
        timezone: str = "Asia/Seoul",
        service: Any | None = None,
    ) -> None:
        self.credentials_path = credentials_path or Path(
            os.getenv("GOOGLE_CALENDAR_CREDENTIALS_PATH", "backend/credentials.json")
        )
        self.token_path = token_path or Path(
            os.getenv("GOOGLE_CALENDAR_TOKEN_PATH", "backend/token.json")
        )
        self.target_name = target_name or os.getenv("GOOGLE_CALENDAR_NAME", "중계 일정 MVP 테스트")
        self.time_min = time_min or os.getenv("GOOGLE_CALENDAR_TIME_MIN")
        self.time_max = time_max or os.getenv("GOOGLE_CALENDAR_TIME_MAX")
        self.timezone = timezone
        self._service = service
        self.next_sync_token: str | None = None
        self.sync_token: str | None = None
        self.page_counts: list[int] = []

    @property
    def service(self) -> Any:
        if self._service is None:
            self._service = self._authorize()
        return self._service

    def _authorize(self) -> Any:
        if not self.credentials_path.is_file():
            raise ConnectionRequiredError("connection-required: OAuth credentials are unavailable")
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore[import-untyped]
            from googleapiclient.discovery import build  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ConnectionRequiredError(
                "connection-required: Google Calendar dependencies are unavailable"
            ) from exc

        credentials = None
        if self.token_path.is_file():
            credentials = Credentials.from_authorized_user_file(str(self.token_path), self.SCOPES)
        if credentials:
            credentials = refresh_if_expired(credentials, self.token_path, Request)
        if not credentials or not credentials.valid:
            if self.token_path.is_file():
                raise TokenRefreshError("token_expired")
            flow = InstalledAppFlow.from_client_secrets_file(
                str(self.credentials_path), self.SCOPES
            )
            try:
                credentials = flow.run_local_server(port=0)
            except Exception as exc:
                raise OAuthApprovalRequiredError(
                    "oauth-approval-required: complete the browser consent flow"
                ) from exc
            save_credentials(credentials, self.token_path)
        return build("calendar", "v3", credentials=credentials, cache_discovery=False)

    def _resolve_calendar(self, requested_id: str) -> str:
        if requested_id != CALENDAR_ID:
            raise ValueError("only the exact test calendar is allowed")
        # Do not discover calendars: calendarList requires a broader OAuth scope
        # than the approved calendar.events scope. The configured ID is the
        # allowlisted source of truth and is passed directly to events.list.
        return requested_id

    def fetch_events(self, calendar_id: str) -> list[dict[str, Any]]:
        self._resolve_calendar(calendar_id)
        events: list[dict[str, Any]] = []
        self.page_counts = []
        self.next_sync_token = None
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "calendarId": calendar_id,
                "maxResults": 2500,
                "singleEvents": True,
                "showDeleted": False,
                "timeZone": self.timezone,
            }
            if self.sync_token:
                params["syncToken"] = self.sync_token
            else:
                params.update({"orderBy": "startTime"})
                if self.time_min:
                    params["timeMin"] = self.time_min
                if self.time_max:
                    params["timeMax"] = self.time_max
            if page_token:
                params["pageToken"] = page_token
            try:
                response = self.service.events().list(**params).execute()
            except Exception as exc:
                if "410" in str(exc):
                    raise ValueError("sync token invalid; bounded resync required") from exc
                raise
            page_events = response.get("items", [])
            if not isinstance(page_events, list) or any(
                not isinstance(item, dict) for item in page_events
            ):
                raise ValueError("Google Calendar returned invalid event data")
            events.extend(page_events)
            self.page_counts.append(len(page_events))
            page_token = response.get("nextPageToken")
            if not page_token:
                token = response.get("nextSyncToken")
                self.next_sync_token = token if isinstance(token, str) else None
                break
        return copy.deepcopy(events)

    def insert_event(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
        self._resolve_calendar(calendar_id)
        response = self.service.events().insert(calendarId=calendar_id, body=event).execute()
        if not isinstance(response, dict):
            raise ValueError("Google Calendar returned invalid write response")
        return response

    def get_event(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        self._resolve_calendar(calendar_id)
        response = self.service.events().get(calendarId=calendar_id, eventId=event_id).execute()
        if not isinstance(response, dict):
            raise ValueError("Google Calendar returned invalid event data")
        return response


class FakeCalendarSource:
    """Offline provider seam that exercises the same insert contract as Google."""

    def __init__(self, *, failures: int = 0) -> None:
        self.events: list[dict[str, Any]] = []
        self.failures = failures
        self.insert_calls: list[dict[str, Any]] = []

    def insert_event(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
        if calendar_id != CALENDAR_ID:
            raise ValueError("only the exact test calendar is allowed")
        self.insert_calls.append(copy.deepcopy(event))
        if self.failures:
            self.failures -= 1
            raise RuntimeError("fake calendar provider failure")
        event_id = f"fake-{uuid4().hex}"
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        response = {
            **copy.deepcopy(event),
            "id": event_id,
            "created": now,
            "updated": now,
            "htmlLink": f"https://calendar.google.com/event?eid={event_id}",
            "etag": f'"{event_id}"',
        }
        self.events.append(response)
        return copy.deepcopy(response)

    def get_event(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        if calendar_id != CALENDAR_ID:
            raise ValueError("only the exact test calendar is allowed")
        for event in self.events:
            if event.get("id") == event_id:
                return copy.deepcopy(event)
        raise KeyError(event_id)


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

    def get_event(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        if calendar_id != CALENDAR_ID:
            raise ValueError("fixture source accepts only the exact test calendar")
        for event in self._events:
            if event.get("id") == event_id:
                return copy.deepcopy(event)
        raise KeyError(event_id)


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

    def clear(self) -> None:
        self._snapshot = None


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
            "range_start": snapshot.range_start,
            "range_end": snapshot.range_end,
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
            range_start=payload.get("range_start", "2026-10-01"),
            range_end=payload.get("range_end", "2026-12-31"),
        )

    def has_snapshot(self) -> bool:
        return self.path.is_file()

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


class SyncService:
    def __init__(
        self,
        source: CalendarReadSource,
        store: SyncStore,
        mode: str = "fixture",
        *,
        mask_contacts: bool | None = None,
    ) -> None:
        if mode not in {"fixture", "live"}:
            raise ValueError("mode must be fixture or live")
        self.source = source
        self.store = store
        self.mode = mode
        self.mask_contacts = settings().mask_contacts if mask_contacts is None else mask_contacts

    def sync(
        self,
        calendar_id: str = CALENDAR_ID,
        *,
        required_event_ids: set[str] | None = None,
    ) -> SyncResult:
        if calendar_id != CALENDAR_ID and calendar_id != "fixture-calendar":
            raise ValueError("only the exact test calendar is allowed")
        configured = settings()
        event_range = configured.event_range
        previous = self.store.load() if self.store.has_snapshot() else None
        range_changed = bool(
            previous
            and (
                previous.range_start != event_range.start_date
                or previous.range_end != event_range.end_date
            )
        )
        if range_changed:
            if hasattr(self.store, "clear"):
                self.store.clear()  # type: ignore[attr-defined]
            previous = None
            if isinstance(self.source, GoogleCalendarSource):
                self.source.sync_token = None
        if self.mode == "live" and isinstance(self.source, GoogleCalendarSource):
            if previous and self.source.sync_token is None:
                self.source.sync_token = previous.next_sync_token
        fetched = self.source.fetch_events(calendar_id)
        fetched_ids = {str(event.get("id")) for event in fetched}
        # A just-created event can be absent from an incremental/list response
        # while Calendar's index catches up. Read back app-owned events by ID so
        # the persisted snapshot and pipeline are based on provider data.
        for event_id in required_event_ids or set():
            if event_id in fetched_ids:
                continue
            try:
                fetched.append(self.source.get_event(calendar_id, event_id))
            except Exception:
                continue
        events = filter_events(fetched, event_range)
        if self.mask_contacts:
            events = [mask_value(event) for event in events]
        event_ids = validate_events(events)
        previous_by_id = {event["id"]: event for event in previous.events} if previous else {}
        changed_events = [
            event for event in events
            if previous is not None and previous_by_id.get(event["id"]) != event
        ]
        synced_at = datetime.now(UTC).isoformat()
        next_sync_token = getattr(self.source, "next_sync_token", None)
        snapshot = SyncSnapshot(
            calendar_id=calendar_id,
            mode=self.mode,
            events=events,
            event_ids=event_ids,
            synced_at=synced_at,
            next_sync_token=next_sync_token,
            range_start=event_range.start_date,
            range_end=event_range.end_date,
        )
        self.store.save(snapshot)
        return SyncResult(
            "success",
            self.mode,
            snapshot.count,
            event_ids,
            synced_at,
            next_sync_token,
            snapshot.limitations,
            changed_events,
        )

    def read_back(self) -> SyncSnapshot:
        return self.store.load()


class SyncPoller:
    """Run safe read-only syncs on a configurable interval.

    The caller owns the lifecycle/thread. This small synchronous primitive keeps
    Calendar I/O and orchestration injectable and is also suitable for a FastAPI
    lifespan task.
    """

    def __init__(
        self, service: SyncService, on_change: Any, *, enabled: bool | None = None
    ) -> None:
        self.service = service
        self.on_change = on_change
        self.enabled = (
            enabled
            if enabled is not None
            else os.getenv("SYNC_POLL_ENABLED", "true").lower() not in {"0", "false", "no"}
        )

    @staticmethod
    def interval_seconds() -> float:
        try:
            return max(0.1, float(os.getenv("SYNC_POLL_SECONDS", "20")))
        except ValueError:
            return 20.0

    def poll(self) -> SyncResult | None:
        if not self.enabled:
            return None
        result = self.service.sync()
        for event in result.changed_events or []:
            self.on_change(event)
        return result

    def run_once_after_interval(self) -> SyncResult | None:
        time.sleep(self.interval_seconds())
        return self.poll()
