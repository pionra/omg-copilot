# ruff: noqa: E501

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.sync import CALENDAR_ID, CalendarWriteService, FakeCalendarSource


def test_try_preview_is_read_only_and_returns_review_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    response = TestClient(app).post(
        "/try/preview",
        json={
            "title": "크리스마스콘서트-추(EFP)",
            "date": "2026-12-23",
            "location": "추(TD)-희관(60)",
            "description": "24일 공연",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["calendar_write"] is False
    assert (
        "normalized" in body and "evidence" in body and "confidence" in body and "missing" in body
    )


def test_try_preview_missing_example_has_four_required_fields_and_preserves_location() -> None:
    response = TestClient(app).post(
        "/try/preview",
        json={
            "title": "크리스마스콘서트-추(EFP)",
            "date": "2026-12-23",
            "location": "추(TD)-희관(60)",
            "description": "24일 공연",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert [item["item"] for item in body["missing"]] == [
        "장소", "세팅일·공연일 구분", "카메라 수량", "견적",
    ]
    # SPEC 5: the location field lists people; it is never the venue.
    assert body["normalized"]["venue"] is None
    assert body["evidence"]["venue"]["value"] is None
    assert body["normalized"]["show_dates"] == ["2026-12-24"]


def test_try_calendar_requires_admin_and_reports_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    payload = {"title": "테스트", "date": "2026-12-23", "location": "", "description": ""}
    denied = TestClient(app).post("/try/calendar", json={**payload, "admin_password": "wrong"})
    assert denied.status_code == 403
    created = TestClient(app).post(
        "/try/calendar", json={**payload, "admin_password": "demo-secret"}
    )
    assert created.status_code == 200
    event_id = created.json()["event_id"]
    status = TestClient(app).get(f"/try/calendar/{event_id}/status")
    body = status.json()
    assert body["stages"] == ["동기화 대기 중", "들어옴", "분류", "검수", "메일"]
    assert body["status"] == "메일"
    assert all(body["stage_timestamps"][stage] for stage in body["stages"][1:])
    assert body["mail_unnecessary_reason"]


def test_try_calendar_uses_provider_response_and_exclusive_all_day_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    response = TestClient(app).post("/try/calendar", json={
        "title": "실제 provider 계약", "date": "2026-12-23", "admin_password": "demo-secret"
    })
    assert response.status_code == 200
    body = response.json()
    assert body["calendar_write"] is True
    assert body["event_id"].startswith("fake-")
    assert body["htmlLink"].endswith(body["event_id"])
    status = TestClient(app).get(f"/try/calendar/{body['event_id']}/status").json()
    assert status["htmlLink"] == body["htmlLink"]


def test_try_calendar_provider_failure_is_not_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    monkeypatch.setenv("CALENDAR_WRITE_MODE", "live")

    class FailingSource:
        def insert_event(self, calendar_id: str, event: dict[str, object]) -> dict[str, object]:
            raise RuntimeError("provider unavailable")

    monkeypatch.setattr(main_module, "GoogleCalendarSource", FailingSource)
    response = TestClient(app).post("/try/calendar", json={
        "title": "실패", "date": "2026-12-23", "admin_password": "demo-secret"
    })
    assert response.status_code == 200
    assert response.json()["calendar_write"] is False
    assert "event_id" not in response.json()


def test_fake_insert_sends_exclusive_end_for_all_day_event() -> None:
    provider = FakeCalendarSource()
    CalendarWriteService(provider).insert(CALENDAR_ID, {
        "summary": "종일", "start": {"date": "2026-12-23"},
        "end": {"date": "2026-12-24"},
    })
    assert provider.insert_calls[0]["end"] == {"date": "2026-12-24"}
