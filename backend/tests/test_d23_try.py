import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app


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
    assert main_module._try_records == {}


def test_try_calendar_requires_admin_and_reports_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    payload = {"title": "테스트", "date": "2026-12-23", "location": "", "description": ""}
    denied = TestClient(app).post("/try/calendar", json={**payload, "admin_password": "wrong"})
    assert denied.status_code == 403
    assert main_module._try_records == {}
    created = TestClient(app).post(
        "/try/calendar", json={**payload, "admin_password": "demo-secret"}
    )
    assert created.status_code == 200
    event_id = created.json()["event_id"]
    status = TestClient(app).get(f"/try/calendar/{event_id}/status")
    assert status.json()["stages"] == ["동기화 대기 중", "들어옴", "분류", "검수", "메일"]
