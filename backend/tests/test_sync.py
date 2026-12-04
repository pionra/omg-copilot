import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sync import (
    FileSyncStore,
    FixtureCalendarSource,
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


def test_live_sync_api_is_connection_required_without_fallback() -> None:
    response = TestClient(app).post("/sync", json={"mode": "live"})

    assert response.status_code == 503
    assert response.json()["detail"] == "connection-required"

