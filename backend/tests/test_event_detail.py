from fastapi.testclient import TestClient

from app.main import _sync_store, app
from app.sync import CALENDAR_ID, FixtureCalendarSource, SyncService


def _client_with_fixture() -> TestClient:
    from pathlib import Path
    path = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
    service = SyncService(FixtureCalendarSource(path), _sync_store, mode="fixture")
    service.sync(CALENDAR_ID)
    return TestClient(app)


def test_event_detail_preserves_raw_normalized_and_source_event_id() -> None:
    client = _client_with_fixture()
    board = client.get("/board/events").json()
    event_id = board["events"][0]["event_id"]

    response = client.get(f"/board/events/{event_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"]["event_id"] == event_id
    assert payload["raw"]["id"] == event_id
    assert payload["raw"]["summary"] == payload["source"]["title"]
    assert payload["normalized"]["category"] == board["events"][0]["category"]
    assert "status" in payload["summary"]
    assert "missing" in payload["summary"]


def test_event_detail_returns_typed_404_for_unknown_event() -> None:
    client = _client_with_fixture()

    response = client.get("/board/events/not-a-real-event")

    assert response.status_code == 404
    assert response.json() == {"detail": "event not found", "event_id": "not-a-real-event"}


def test_people_fixture_is_readable_and_test_only() -> None:
    client = TestClient(app)

    response = client.get("/master/people")

    assert response.status_code == 200
    people = response.json()["people"]
    assert len(people) >= 3
    assert all(person["email"].endswith("@example.test") for person in people)
    assert {"alias", "role", "email"} <= set(people[0])
