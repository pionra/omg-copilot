import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.sync import (
    CALENDAR_ID,
    ConnectionRequiredError,
    FileSyncStore,
    FixtureCalendarSource,
    GoogleCalendarSource,
    MemorySyncStore,
    SyncService,
    validate_events,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"


def test_fixture_sync_preserves_2000_events_and_event_ids() -> None:
    source = FixtureCalendarSource(FIXTURE)
    store = MemorySyncStore()

    result = SyncService(source, store).sync()
    loaded = store.load()
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))

    assert result.status == "success"
    assert result.mode == "fixture"
    assert result.count == 2000
    assert result.event_ids == {event["id"] for event in expected}
    assert {event["id"] for event in loaded.events} == result.event_ids
    assert loaded.events == expected
    assert loaded.parser_inputs[0] == {"raw": expected[0]}
    assert result.next_sync_token is None
    assert any("nextSyncToken" in limitation for limitation in result.limitations)


def test_file_store_read_back_has_same_snapshot(tmp_path: Path) -> None:
    store = FileSyncStore(tmp_path / "sync.json")
    source = FixtureCalendarSource(FIXTURE)

    SyncService(source, store).sync()
    loaded = store.load()

    assert loaded.count == 2000
    assert len(loaded.events) == 2000
    assert {event["id"] for event in loaded.events} == loaded.event_ids
    payload = json.loads((tmp_path / "sync.json").read_text(encoding="utf-8"))
    assert payload["count"] == 2000
    assert payload["event_ids"] == sorted(loaded.event_ids)


def test_duplicate_or_missing_event_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate event id"):
        validate_events([{"id": "same"}, {"id": "same"}])
    with pytest.raises(ValueError, match="missing event id"):
        validate_events([{"summary": "no id"}])


def test_fixture_source_rejects_wrong_calendar_and_has_no_write_method() -> None:
    source = FixtureCalendarSource(FIXTURE)

    with pytest.raises(ValueError, match="exact test calendar"):
        source.fetch_events("some-other-calendar")
    assert not hasattr(source, "insert_event")
    assert not hasattr(source, "update_event")
    assert not hasattr(source, "delete_event")



def test_fixture_sync_api_returns_read_only_sync_result() -> None:
    response = TestClient(app).post("/sync", json={"mode": "fixture"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["mode"] == "fixture"
    assert body["count"] == 2000
    assert len(body["event_ids"]) == 2000
    assert body["source_writes"] == 0
    snapshot = TestClient(app).get("/sync/snapshot")
    assert snapshot.status_code == 200
    assert snapshot.json()["count"] == 2000
    assert len(snapshot.json()["parser_inputs"]) == 2000


def test_fixture_demo_populates_snapshot_during_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main_module, "_sync_store", MemorySyncStore())

    with TestClient(app) as client:
        response = client.get("/board/events")

    assert response.status_code == 200
    assert response.json()["total_count"] == 2000


def test_board_read_api_projects_fixture_and_filters_by_category() -> None:
    client = TestClient(app)
    client.post("/sync", json={"mode": "fixture"})
    response = client.get("/board/events", params={"category": "음향"})

    assert response.status_code == 200
    body = response.json()
    assert body["count"] > 0
    assert body["count"] < body["total_count"]
    assert all(event["category"] == "음향" for event in body["events"])
    first = body["events"][0]
    assert {"event_id", "title", "date", "source"}.issubset(first)
    assert first["source"]["event_id"] == first["event_id"]


def test_board_read_api_rejects_unknown_filter() -> None:
    response = TestClient(app).get("/board/events", params={"category": "unknown"})
    assert response.status_code == 422


def test_board_read_api_filters_by_status_and_allows_frontend_origin() -> None:
    client = TestClient(app)
    client.post("/sync", json={"mode": "fixture"})
    all_events = client.get("/board/events").json()["events"]
    status = next(event["status"] for event in all_events if event["status"] != "초안")

    response = client.get("/board/events", params={"status": status})

    assert response.status_code == 200
    assert response.json()["filter_status"] == status
    assert response.json()["count"] > 0
    assert all(event["status"] == status for event in response.json()["events"])

    cors = client.get(
        "/board/events",
        headers={"Origin": "http://127.0.0.1:3000"},
    )
    assert cors.status_code == 200
    assert cors.headers["access-control-allow-origin"] == "http://127.0.0.1:3000"
    assert cors.headers["access-control-allow-credentials"] == "true"


def test_live_sync_api_is_connection_required_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UnavailableSource:
        def __init__(self) -> None:
            pass

        def fetch_events(self, calendar_id: str) -> list[dict[str, object]]:
            raise ConnectionRequiredError("connection-required")

    monkeypatch.setattr(main_module, "GoogleCalendarSource", UnavailableSource)
    response = TestClient(app).post("/sync", json={"mode": "live"})

    assert response.status_code == 503
    assert response.json()["detail"] == "connection-required"


class _FakeRequest:
    def __init__(self, response: dict[str, object]) -> None:
        self.response = response

    def execute(self) -> dict[str, object]:
        return self.response


class _FakeCalendarList:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def list(self, **kwargs: object) -> _FakeRequest:
        self.calls.append(kwargs)
        page_token = kwargs.get("pageToken")
        if page_token is None:
            return _FakeRequest({
                "items": [{"id": "other", "summary": "다른 캘린더"}],
                "nextPageToken": "calendar-page-2",
            })
        return _FakeRequest({
            "items": [{"id": CALENDAR_ID, "summary": "중계 일정 MVP 테스트"}],
        })


class _FakeEvents:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def list(self, **kwargs: object) -> _FakeRequest:
        self.calls.append(kwargs)
        if kwargs.get("pageToken") is None:
            return _FakeRequest({
                "items": [{"id": "live-1"}],
                "nextPageToken": "events-page-2",
                "nextSyncToken": "should-not-be-used-before-final-page",
            })
        return _FakeRequest({
            "items": [{"id": "live-2"}],
            "nextSyncToken": "sync-123",
        })


class _FakeCalendarService:
    def __init__(self) -> None:
        self.calendar_list = _FakeCalendarList()
        self.events_api = _FakeEvents()

    def calendarList(self) -> _FakeCalendarList:
        return self.calendar_list

    def events(self) -> _FakeEvents:
        return self.events_api


def test_google_source_selects_exact_calendar_and_reads_all_pages() -> None:
    fake = _FakeCalendarService()
    source = GoogleCalendarSource(
        service=fake,
        target_name="중계 일정 MVP 테스트",
        time_min="2026-11-01T00:00:00+09:00",
        time_max="2026-12-01T00:00:00+09:00",
        timezone="Asia/Seoul",
    )

    events = source.fetch_events(CALENDAR_ID)

    assert [event["id"] for event in events] == ["live-1", "live-2"]
    assert source.next_sync_token == "sync-123"
    assert source.page_counts == [1, 1]
    assert len(fake.calendar_list.calls) == 2
    assert len(fake.events_api.calls) == 2
    first_call = fake.events_api.calls[0]
    assert first_call["calendarId"] == CALENDAR_ID
    assert first_call["singleEvents"] is True
    assert first_call["showDeleted"] is False
    assert first_call["orderBy"] == "startTime"
    assert first_call["timeMin"] == "2026-11-01T00:00:00+09:00"
    assert first_call["timeMax"] == "2026-12-01T00:00:00+09:00"
    assert first_call["maxResults"] == 2500


def test_live_sync_uses_source_and_read_back_without_writes(tmp_path: Path) -> None:
    fake = _FakeCalendarService()
    source = GoogleCalendarSource(service=fake, target_name="중계 일정 MVP 테스트")
    store = FileSyncStore(tmp_path / "live-sync.json")

    result = SyncService(source, store, mode="live").sync(CALENDAR_ID)
    loaded = store.load()

    assert result.mode == "live"
    assert result.count == 2
    assert result.next_sync_token == "sync-123"
    assert loaded.event_ids == {"live-1", "live-2"}
    assert loaded.limitations == []
    assert not any(hasattr(fake.events_api, name) for name in ("insert", "update", "delete"))


def test_google_source_rejects_ambiguous_exact_calendar_name() -> None:
    fake = _FakeCalendarService()
    setattr(
        fake.calendar_list,
        "list",
        lambda **kwargs: _FakeRequest({
            "items": [
                {"id": "one", "summary": "중계 일정 MVP 테스트"},
                {"id": "two", "summary": "중계 일정 MVP 테스트"},
            ],
        }),
    )
    source = GoogleCalendarSource(service=fake, target_name="중계 일정 MVP 테스트")

    with pytest.raises(ValueError, match="ambiguous"):
        source.fetch_events("one")
