import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db import SessionLocal
from app.main import _sync_store, app
from app.models import CalendarEvent, EventVersion, SupplementLink, SupplementRequest
from app.supplements import build_change_proposal, parse_supplement_text
from app.sync import CALENDAR_ID, FixtureCalendarSource, SyncService

ADMIN = {"admin_password": "admin-secret"}


@pytest.fixture(autouse=True)
def _admin_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")


def _link(event_id: str) -> dict[str, str]:
    return {"event_id": event_id, "stage": "intake", **ADMIN}


def _client_with_fixture() -> TestClient:
    from pathlib import Path

    path = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
    SyncService(FixtureCalendarSource(path), _sync_store, mode="fixture").sync(CALENDAR_ID)
    return TestClient(app)


def test_natural_language_location_variants_are_normalized() -> None:
    event = {"summary": "공연", "location": "", "description": ""}
    first = build_change_proposal(event, "장소는 올림픽홀")
    second = build_change_proposal(event, "장소 = 올림픽홀")
    assert first["location"] == second["location"] == ""
    assert "올림픽홀" in first["description"]
    assert (
        first["change_plan"]["description"]["after"]
        == second["change_plan"]["description"]["after"]
    )


def test_submission_splits_immediate_fields_and_confirmation_fields() -> None:
    proposal = build_change_proposal(
        {"summary": "공연", "location": "", "description": ""},
        "장소: 올림픽홀\n공연일: 12/25\n카메라: 4대\n견적: 2500",
    )
    assert {item["field"] for item in proposal["items"]} == {
        "location", "performance_date", "camera", "quote"
    }
    assert {item["policy"] for item in proposal["items"]} == {"immediate", "confirmation"}
    assert proposal["approval_route"] == "manual"
    by_field = {item["field"]: item for item in proposal["items"]}
    assert by_field["location"]["before"] == ""
    assert by_field["location"]["after"] == "올림픽홀"
    assert by_field["performance_date"]["after"] == "12/25"
    assert by_field["camera"]["after"] == "미반영 후보: 4대"
    assert by_field["quote"]["after"] == "미반영 후보: 2500"


def test_dates_are_persisted_values_and_notes_are_separate() -> None:
    proposal = build_change_proposal(
        {"summary": "공연", "location": "", "description": ""},
        "장소: 올림픽홀\n\n세팅일: 12/24\n공연일: 12/25\n기타 메모: 테스트",
    )
    assert "세팅일: 12/24" in proposal["description"]
    assert "공연일: 12/25" in proposal["description"]
    assert all(item["after"].find("확인 필요") < 0 for item in proposal["items"])
    parsed = parse_supplement_text("장소: 올림픽홀\n\n기타 메모: 테스트")
    assert parsed["notes"] == ["테스트"]
    assert "기타 메모" not in parsed["fields"]


def test_mixed_submission_writes_safe_fields_and_queues_only_confirmation_fields() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[5]["id"]
    token = client.post(
        "/supplement/links", json={"event_id": event_id, "stage": "operations", **ADMIN}
    ).json()["token"]
    text = "장소: 올림픽홀\n세팅일: 12/24\n공연일: 12/25\n카메라: 4대\n견적: 2500"
    assert client.post(f"/supplement/{token}/preview", json={"raw_text": text}).status_code == 200
    response = client.post(f"/supplement/{token}/approve", json={"raw_text": text})
    assert response.status_code == 200
    body = response.json()
    assert body["calendar_writeback"] is True
    assert body["status"] == "pending_approval"
    assert {item["field"] for item in body["items"]} == {"camera", "quote"}
    with SessionLocal() as session:
        event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.google_event_id == event_id)
        )
        assert event is not None
        assert "올림픽홀" in (event.raw_description or "")
        assert "세팅일: 12/24" in (event.raw_description or "")
        current = session.scalar(
            select(EventVersion).where(
                EventVersion.calendar_event_id == event.id, EventVersion.is_current.is_(True)
            )
        )
        assert current is not None


def test_empty_submission_has_no_approval_items() -> None:
    proposal = build_change_proposal(
        {"summary": "공연", "location": "", "description": ""}, "메모만 남김"
    )
    assert proposal["items"] == []
    assert proposal["approval_allowed"] is False


def test_blank_lines_and_empty_labels_are_ignored_and_pm_is_standard_field() -> None:
    parsed = parse_supplement_text("\n장소:   \n\nPM/거래처: OMG\n견적:\n")
    assert parsed["fields"] == {"pm": "OMG"}
    proposal = build_change_proposal(
        {"summary": "공연", "location": "", "description": ""},
        "\n장소:   \n\n견적:\n",
    )
    assert proposal["items"] == []
    assert proposal["approval_allowed"] is False


def test_get_payload_includes_stage_annotated_missing_items() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[0]["id"]
    response = client.post("/supplement/links", json={"event_id": event_id, **ADMIN})
    assert response.status_code == 201
    payload = client.get(f"/supplement/{response.json()['token']}").json()
    assert payload["missing_items"]
    assert all(
        item["stage"] and item["item"] and item["owner"]
        for item in payload["missing_items"]
    )
    assert {item["stage"] for item in payload["missing_items"]} >= {1, 3}


def test_supplement_examples_become_standard_field_changes_without_llm_math() -> None:
    first = build_change_proposal(
        {"summary": "공연-추", "location": "", "description": ""},
        "소연 30만, 재윤 장비 포함 40만",
        inputter="pm@example.test",
    )
    assert first["location"] == "소연(30).재윤(장비40)"
    assert first["change_plan"]["location"]["before"] == ""
    assert first["change_plan"]["location"]["after"] == "소연(30).재윤(장비40)"
    assert first["input_original"] == "소연 30만, 재윤 장비 포함 40만"
    assert first["status"] == "pending"

    second = build_change_proposal(
        {"summary": "공연-추", "location": "서울", "description": "기존"},
        "세팅 12/18, 공연 12/19, 카메라 6대, 견적 2500",
    )
    assert "세팅일: 12/18" in second["description"]
    assert "공연일: 12/19" in second["description"]
    assert "카메라: 6대" in second["description"]
    assert "견적: 2500" in second["description"]

    uncertain = build_change_proposal(
        {"summary": "공연-추", "location": "", "description": ""},
        "견적 확인 필요",
    )
    assert uncertain["status"] == "needs_confirmation"
    assert "확인 필요" in uncertain["description"]


def test_supplement_link_preview_then_approval_preserves_raw_and_never_writes_calendar() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[0]["id"]
    # The shared development DB may contain a prior run's request.  Isolate this
    # scenario without changing the production rule that valid links are reused.
    with SessionLocal.begin() as session:
        event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.google_event_id == event_id)
        )
        if event is not None:
            request_ids = session.scalars(
                select(SupplementRequest.id).where(
                    SupplementRequest.calendar_event_id == event.id,
                    SupplementRequest.stage == "operations",
                )
            ).all()
            if request_ids:
                session.execute(
                    delete(SupplementLink).where(
                        SupplementLink.supplement_request_id.in_(request_ids)
                    )
                )
                session.execute(
                    delete(SupplementRequest).where(SupplementRequest.id.in_(request_ids))
                )

    link = client.post(
        "/supplement/links", json={"event_id": event_id, "stage": "operations", **ADMIN}
    )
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
    assert approved.json()["status"] == "pending_approval"
    assert approved.json()["raw_text"] == raw_text
    assert approved.json()["approval"] is None
    assert approved.json()["queue_id"]
    assert approved.json()["message"] == "관리자 확인 후 캘린더에 반영됩니다"

    duplicate = client.post(f"/supplement/{token}/approve", json={"raw_text": raw_text})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "supplement already submitted for approval"

    stored = client.get(f"/supplement/{token}").json()
    assert stored["status"] == "pending_approval"
    assert stored["raw_text"] == raw_text
    assert stored["parsed"] == approved.json()["parsed"]
    assert stored["approval"] is None
    # Safe venue/date fields are persisted immediately; the camera item remains queued.
    assert approved.json()["calendar_writeback"] is True
    assert {item["field"] for item in approved.json()["items"]} == {"camera"}


def test_invalid_and_expired_supplement_links_are_rejected() -> None:
    client = _client_with_fixture()
    assert client.get("/supplement/not-a-valid-link").status_code == 404

    event_id = _sync_store.load().events[1]["id"]
    link = client.post("/supplement/links", json=_link(event_id))
    token = link.json()["token"]
    from app.supplements import expire_link_for_test

    expire_link_for_test(token)
    response = client.get(f"/supplement/{token}")
    assert response.status_code == 410
    assert response.json()["detail"] == "supplement link expired"


def test_valid_link_is_reused_and_legacy_event_id_redirects() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[3]["id"]
    first = client.post("/supplement/links", json=_link(event_id))
    second = client.post("/supplement/links", json=_link(event_id))
    assert first.status_code == second.status_code == 201
    assert first.json()["token"] == second.json()["token"]

    legacy = client.get(f"/supplement/{event_id}", follow_redirects=False)
    assert legacy.status_code == 307
    assert legacy.headers["location"] == f"/supplement/{first.json()['token']}"


def test_closed_request_gets_a_new_link() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[4]["id"]
    first = client.post("/supplement/links", json=_link(event_id)).json()
    with SessionLocal.begin() as session:
        request = session.get(SupplementRequest, first["request_id"])
        assert request is not None
        request.status = "approved"
    second = client.post("/supplement/links", json=_link(event_id)).json()
    assert second["token"] != first["token"]
    assert second["request_id"] != first["request_id"]


def test_preview_requires_nonempty_text_and_does_not_approve() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[2]["id"]
    token = client.post("/supplement/links", json={"event_id": event_id, **ADMIN}).json()["token"]

    response = client.post(f"/supplement/{token}/preview", json={"raw_text": "  "})
    assert response.status_code == 422
    assert client.get(f"/supplement/{token}").json()["approval"] is None


def test_supplement_payload_masks_contacts_without_sending_mail() -> None:
    client = _client_with_fixture()
    event_id = _sync_store.load().events[2]["id"]
    token = client.post("/supplement/links", json={"event_id": event_id, **ADMIN}).json()["token"]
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
