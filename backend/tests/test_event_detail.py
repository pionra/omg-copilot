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


def test_board_event_summary_exposes_checks_and_classification_source() -> None:
    client = _client_with_fixture()

    board = client.get("/board/events").json()

    assert board["events"]
    for event in board["events"]:
        summary = event["summary"]
        assert "checks" in summary
        detail = client.get(f"/board/events/{event['event_id']}").json()
        assert summary["checks"] == [
            {key: value for key, value in check.items() if key != "evidence"}
            for check in detail["summary"]["checks"]
        ] or all("evidence" in check for check in summary["checks"])
        assert summary["classification_source"] in {"gpt", "rules", "rules_fallback"}


def test_event_detail_exposes_calendar_end_for_date_range() -> None:
    client = _client_with_fixture()

    board = client.get("/board/events").json()
    event = next(item for item in board["events"] if item["date"] == "2026-10-02")
    payload = client.get(f"/board/events/{event['event_id']}").json()

    assert payload["source"]["date"] == {"date": "2026-10-02"}
    assert payload["source"]["end"] == {"date": "2026-10-05"}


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
