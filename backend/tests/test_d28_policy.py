"""D-28: policy (가) auto route, queue view, and settlement close/reopen."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db import SessionLocal
from app.main import _sync_store, app
from app.models import CalendarEvent, SettlementPeriod, SupplementLink, SupplementRequest
from app.supplements import approval_route, build_change_proposal
from app.sync import CALENDAR_ID, FixtureCalendarSource, SyncService

FIXTURE = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"


@pytest.fixture(autouse=True)
def _admin_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")


def _client() -> TestClient:
    SyncService(FixtureCalendarSource(FIXTURE), _sync_store, mode="fixture").sync(CALENDAR_ID)
    return TestClient(app)


def _fresh_link(client: TestClient, index: int) -> tuple[str, str]:
    event_id = _sync_store.load().events[index]["id"]
    with SessionLocal.begin() as session:
        event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.google_event_id == event_id)
        )
        if event is not None:
            ids = session.scalars(
                select(SupplementRequest.id).where(
                    SupplementRequest.calendar_event_id == event.id,
                    SupplementRequest.stage == "technical",
                )
            ).all()
            if ids:
                session.execute(
                    delete(SupplementLink).where(SupplementLink.supplement_request_id.in_(ids))
                )
                session.execute(delete(SupplementRequest).where(SupplementRequest.id.in_(ids)))
    link = client.post(
        "/supplement/links",
        json={"event_id": event_id, "stage": "technical", "admin_password": "admin-secret"},
    )
    assert link.status_code == 201
    return event_id, link.json()["token"]


def test_route_sends_money_and_people_to_queue_and_venue_to_auto() -> None:
    venue = build_change_proposal(
        {"summary": "공연-추", "location": "상진(30)", "description": "세팅 12/18"},
        "장소: 올림픽홀",
    )
    assert venue["approval_route"] == "auto"
    assert venue["description"].splitlines()[0] == "올림픽홀"
    assert venue["location"] == "상진(30)"  # people column untouched

    money = build_change_proposal(
        {"summary": "공연-추", "location": "", "description": ""}, "소연 30만"
    )
    assert money["approval_route"] == "manual"
    assert "위치 칸(인원·금액) 변경" in money["approval_reasons"]

    people = build_change_proposal(
        {"summary": "공연-추", "location": "", "description": ""}, "카메라: 3대"
    )
    assert people["approval_route"] == "manual"

    route, reasons = approval_route(
        {"summary": "a", "location": "", "description": "x\ny"},
        {"summary": "a", "location": "", "description": "x"},
        "메모",
        uncertain=False,
    )
    assert route == "manual" and "기존 줄 수정·삭제" in reasons


def test_auto_route_supplement_is_written_without_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALENDAR_WRITE_MODE", "fixture")
    client = _client()
    _, token = _fresh_link(client, 5)
    raw = "장소: 올림픽홀"
    assert client.post(f"/supplement/{token}/preview", json={"raw_text": raw}).status_code == 200
    approved = client.post(f"/supplement/{token}/approve", json={"raw_text": raw})
    assert approved.status_code == 200
    body = approved.json()
    assert body["approval_route"] == "auto"
    assert body["auto_write"]["status"] == "written"
    assert body["status"] == "approved"
    assert body["calendar_writeback"] is True

    history = client.get("/confirmation-queue", params={"scope": "all"}).json()["items"]
    item = next(row for row in history if row["id"] == body["queue_id"])
    assert item["status"] == "written"
    assert item["approved_by"].startswith("자동 반영")
    assert item["source"] == "보완 링크"


def test_manual_route_waits_in_queue_with_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALENDAR_WRITE_MODE", "fixture")
    client = _client()
    _, token = _fresh_link(client, 6)
    raw = "소연 30만"
    client.post(f"/supplement/{token}/preview", json={"raw_text": raw})
    approved = client.post(f"/supplement/{token}/approve", json={"raw_text": raw}).json()
    assert approved["approval_route"] == "manual"
    assert approved["status"] == "pending_approval"
    assert "auto_write" not in approved

    pending = client.get("/confirmation-queue").json()["items"]
    item = next(row for row in pending if row["id"] == approved["queue_id"])
    assert item["approval_route"] == "manual"
    assert item["change_plan"]["location"]["after"] == "소연(30)"
    assert item["event_title"]


def test_settlement_close_reopen_close_keeps_history(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "settle-secret")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("OMG_EVENT_RANGE_START", "2026-10-01")
    monkeypatch.setenv("OMG_EVENT_RANGE_END", "2026-12-31")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    client = _client()
    with SessionLocal.begin() as session:
        session.execute(delete(SettlementPeriod).where(SettlementPeriod.period_month == "2026-10"))
    assert client.post("/settlement/auth", json={"password": "settle-secret"}).status_code == 200

    first = client.post("/settlement/2026-10/close", json={})
    assert first.status_code == 200
    assert client.post("/settlement/2026-10/close", json={}).status_code == 409

    # The settlement password is not enough to undo a close.
    denied = client.post(
        "/settlement/2026-10/reopen",
        json={"admin_password": "settle-secret", "reason": "재검토"},
    )
    assert denied.status_code == 403
    no_reason = client.post(
        "/settlement/2026-10/reopen", json={"admin_password": "admin-secret", "reason": " "}
    )
    assert no_reason.status_code == 422

    reopened = client.post(
        "/settlement/2026-10/reopen",
        json={"admin_password": "admin-secret", "reason": "확인 필요 정리 후 재마감"},
    )
    assert reopened.status_code == 200
    assert reopened.json() == {"status": "review", "period_month": "2026-10", "reopen_count": 1}

    view = client.get("/settlement/2026-10").json()
    assert view["status"] == "review"
    assert view["close_history"][0]["reason"] == "확인 필요 정리 후 재마감"
    assert "snapshot" not in view["close_history"][0]

    again = client.post("/settlement/2026-10/close", json={})
    assert again.status_code == 200
    months = client.get("/settlement/months").json()["overview"]
    october = next(item for item in months if item["month"] == "2026-10")
    assert october["status"] == "closed"
    assert october["reopen_count"] == 1
    assert client.get("/settlement/2026-10").json()["close_history"][0]["reason"]


def test_supplement_links_require_admin() -> None:
    client = _client()
    event_id = _sync_store.load().events[2]["id"]
    denied = client.post("/supplement/links", json={"event_id": event_id})
    assert denied.status_code == 403


def test_try_supplement_link_only_for_try_events() -> None:
    client = _client()
    event_id = _sync_store.load().events[2]["id"]
    response = client.post(
        f"/try/calendar/{event_id}/supplement-link", json={"admin_password": "admin-secret"}
    )
    assert response.status_code == 404
    wrong = client.post(f"/try/calendar/{event_id}/supplement-link", json={"admin_password": "x"})
    assert wrong.status_code == 403
