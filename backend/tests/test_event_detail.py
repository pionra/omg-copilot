from fastapi.testclient import TestClient

from app.main import _event_timeline, _sync_store, app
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


def test_detail_separates_title_and_review_status_and_preserves_html_link() -> None:
    client = _client_with_fixture()
    event_id = client.get("/board/events").json()["events"][0]["event_id"]

    payload = client.get(f"/board/events/{event_id}").json()

    assert "title_status" in payload["summary"]
    assert "review_status" in payload["summary"]
    assert "missing_count" in payload["summary"]
    assert payload["summary"]["missing_count"] == len(payload["summary"]["missing"])
    assert "html_link" in payload["source"]


def test_manual_normalization_records_classification_and_review_runs(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin")
    monkeypatch.setenv("CLASSIFY_PROVIDER", "rules")
    client = _client_with_fixture()
    event_id = client.get("/board/events").json()["events"][0]["event_id"]

    response = client.post(
        f"/board/events/{event_id}/normalize",
        json={"admin_password": "test-admin"},
    )

    assert response.status_code == 200
    runs = client.get(f"/agent-runs?event_id={event_id}").json()["runs"]
    names = {run["agent_name"] for run in runs}
    assert {"collector_parser", "review_supplement"} <= names
    assert all(run["output_summary"]["event_id"] == event_id for run in runs[-2:])
    assert all(run["output_summary"]["provider"] in {"LLM", "규칙 대체"} for run in runs[-2:])


def test_supplement_history_masks_recipient_and_requires_admin_to_send(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin")
    client = _client_with_fixture()
    event_id = client.get("/board/events").json()["events"][0]["event_id"]

    denied = client.post(
        f"/board/events/{event_id}/supplement-request", json={"admin_password": "bad"}
    )
    assert denied.status_code == 403
    sent = client.post(
        f"/board/events/{event_id}/supplement-request",
        json={"admin_password": "test-admin"},
    )
    assert sent.status_code == 200
    history = client.get(f"/board/events/{event_id}/supplements")
    assert history.status_code == 200
    assert history.json()["count"] >= 1
    assert "@" in history.json()["items"][0]["recipient"]
    assert "token" not in history.json()["items"][0]["recipient"]


def test_detail_processing_records_include_runs_supplements_and_confirmation_queue() -> None:
    client = _client_with_fixture()
    event_id = client.get("/board/events").json()["events"][0]["event_id"]

    payload = client.get(f"/board/events/{event_id}").json()

    assert {"agent_runs", "supplement_requests", "confirmation_items", "timeline"} <= payload.keys()
    assert isinstance(payload["timeline"], list)


def test_event_timeline_uses_recorded_agent_runs_and_record_timestamps() -> None:
    runs = [
        {"agent_name": "collector_parser", "trigger_type": "intake", "status": "success",
         "started_at": "2026-12-10T09:01:00+00:00", "finished_at": "2026-12-10T09:02:00+00:00",
         "output_summary": {"execution": "classification"}},
        {"agent_name": "review_supplement", "trigger_type": "review", "status": "success",
         "started_at": "2026-12-10T09:03:00+00:00", "finished_at": "2026-12-10T09:04:00+00:00",
         "output_summary": {"execution": "review"}},
    ]
    result = _event_timeline(runs, [{"created_at": "2026-12-10T09:05:00+00:00"}], [], {})

    assert [(item["key"], item["status"], item["at"]) for item in result[:4]] == [
        ("sync", "completed", "2026-12-10T09:01:00+00:00"),
        ("classification", "completed", "2026-12-10T09:02:00+00:00"),
        ("review", "completed", "2026-12-10T09:04:00+00:00"),
        ("supplement_mail", "completed", "2026-12-10T09:05:00+00:00"),
    ]
    assert result[4]["status"] == "pending"
    assert result[4]["at"] is None


def test_manual_supplement_uses_shared_body_and_absolute_mail_link(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin")
    monkeypatch.setenv("MAIL_LINK_BASE_URL", "https://app.example.test")
    monkeypatch.setenv(
        "TEST_EMAIL_ALLOWLIST",
        "gwang@example.test,chu@example.test,gyu@example.test,jjeon@example.test,"
        "jonggyeong@example.test,seongyeom@example.test,sangjin@example.test,hyeongdal@example.test",
    )
    client = _client_with_fixture()
    event_id = client.get("/board/events").json()["events"][0]["event_id"]

    response = client.post(
        f"/board/events/{event_id}/supplement-request",
        json={"admin_password": "test-admin"},
    )

    assert response.status_code == 200
    assert response.json()["link"].startswith("https://app.example.test/supplement/")
    payload = response.json()["mail_payload"]
    assert payload is None or response.json()["body"] == payload["body"]
    assert "../" not in response.json()["body"]
    assert "['" not in response.json()["body"]
