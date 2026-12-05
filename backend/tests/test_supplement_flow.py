from fastapi.testclient import TestClient

from app.main import _sync_store, app
from app.sync import CALENDAR_ID, FixtureCalendarSource, SyncService


def _client_with_fixture() -> TestClient:
    from pathlib import Path

    path = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
    SyncService(FixtureCalendarSource(path), _sync_store, mode="fixture").sync(CALENDAR_ID)
    return TestClient(app)


def test_supplement_link_preview_then_approval_preserves_raw_and_never_writes_calendar() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[0]["id"]

    link = client.post("/supplement/links", json={"event_id": event_id, "stage": "operations"})
    assert link.status_code == 201
    token = link.json()["token"]
    assert token and token not in link.json()["token_hash"]

    landing = client.get(f"/supplement/{token}")
    assert landing.status_code == 200
    assert landing.json()["status"] == "pending"
    assert landing.json()["event"]["event_id"] == event_id

    raw_text = "장소: 서울 상암\nTD: 추\n카메라: 3대"
    preview = client.post(f"/supplement/{token}/preview", json={"raw_text": raw_text})
    assert preview.status_code == 200
    assert preview.json()["status"] == "preview"
    assert preview.json()["raw_text"] == raw_text
    assert preview.json()["parsed"]["location"] == "서울 상암"

    before = client.get(f"/supplement/{token}").json()
    assert before["status"] == "responded"
    assert before["approval"] is None

    approved = client.post(f"/supplement/{token}/approve", json={"raw_text": raw_text})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["raw_text"] == raw_text
    assert approved.json()["approval"]["approved"] is True

    duplicate = client.post(f"/supplement/{token}/approve", json={"raw_text": raw_text})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "supplement already approved"

    stored = client.get(f"/supplement/{token}").json()
    assert stored["status"] == "approved"
    assert stored["raw_text"] == raw_text
    assert stored["parsed"] == approved.json()["parsed"]
    assert stored["approval"]["approved"] is True
    assert approved.json()["calendar_writeback"] is False


def test_invalid_and_expired_supplement_links_are_rejected() -> None:
    client = _client_with_fixture()
    assert client.get("/supplement/not-a-valid-link").status_code == 404

    event_id = _sync_store.load().events[1]["id"]
    link = client.post("/supplement/links", json={"event_id": event_id, "stage": "intake"})
    token = link.json()["token"]
    from app.supplements import expire_link_for_test

    expire_link_for_test(token)
    response = client.get(f"/supplement/{token}")
    assert response.status_code == 410
    assert response.json()["detail"] == "supplement link expired"


def test_preview_requires_nonempty_text_and_does_not_approve() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[2]["id"]
    token = client.post("/supplement/links", json={"event_id": event_id}).json()["token"]

    response = client.post(f"/supplement/{token}/preview", json={"raw_text": "  "})
    assert response.status_code == 422
    assert client.get(f"/supplement/{token}").json()["approval"] is None


def test_supplement_payload_masks_contacts_without_sending_mail() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[2]["id"]
    token = client.post("/supplement/links", json={"event_id": event_id}).json()["token"]
    raw_text = "장소: 서울\n연락처: alice@" + "private.example / 010-" + "4124-4220"

    preview = client.post(f"/supplement/{token}/preview", json={"raw_text": raw_text})
    assert preview.status_code == 200
    body = preview.json()
    assert "alice@" + "private.example" not in str(body)
    assert "010-" + "4124-4220" not in str(body)
    assert "name@example.test" in str(body)
    assert "010-0000-0000" in str(body)

    landing = client.get(f"/supplement/{token}").json()
    assert "alice@" + "private.example" not in str(landing)
    assert "010-" + "4124-4220" not in str(landing)
