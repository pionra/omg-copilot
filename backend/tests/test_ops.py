
from fastapi.testclient import TestClient

from app.main import app
from app.ops import BRIEFING_PRIORITY, build_briefing, schedule_definitions


def test_ops_summary_requires_admin_password(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "ops-secret")
    with TestClient(app) as client:
        assert client.get("/ops/summary").status_code == 401
        response = client.get("/ops/summary", headers={"X-Admin-Password": "ops-secret"})
    assert response.status_code == 200
    assert {
        "missing_schedule_count",
        "upcoming_missing_count",
        "unanswered_supplement_count",
        "confirmation_queue_count",
        "caught_error_count_24h",
        "last_synced_at",
        "llm_failure_rate",
        "gemini_failure_rate",
        "priority",
    } <= response.json().keys()


def test_briefing_priority_is_fixed_and_deterministic():
    summary = {
        "upcoming_missing_count": 1,
        "unanswered_supplement_count": 2,
        "confirmation_queue_count": 3,
        "caught_error_count_24h": 4,
    }
    assert BRIEFING_PRIORITY == (
        "upcoming_missing",
        "unanswered_supplement",
        "confirmation_queue",
        "agent_error",
    )
    assert build_briefing(summary).splitlines()[2].startswith("1. 임박 공연 누락")


def test_ops_schedule_has_two_seoul_runs():
    assert schedule_definitions() == [
        {"name": "ops_morning", "hour": 8, "minute": 30, "timezone": "Asia/Seoul"},
        {"name": "ops_evening", "hour": 18, "minute": 30, "timezone": "Asia/Seoul"},
    ]


def test_manual_ops_run_is_recorded_and_read_back(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "ops-secret")
    monkeypatch.setenv("ADMIN_EMAIL", "ops@example.test")
    monkeypatch.setenv("TEST_EMAIL_ALLOWLIST", "ops@example.test")
    with TestClient(app) as client:
        response = client.post(
            "/ops/runs", headers={"X-Admin-Password": "ops-secret"}, json={"trigger": "manual"}
        )
        assert response.status_code == 201
        run_id = response.json()["run"]["id"]
        read_back = client.get("/ops/runs", headers={"X-Admin-Password": "ops-secret"})
    assert any(
        run["id"] == run_id and run["trigger_type"] == "manual" for run in read_back.json()["runs"]
    )
    assert response.json()["run"]["duration_ms"] >= 0
    assert response.json()["run"]["briefing"]
    assert response.json()["run"]["result"]["mail"]["outcome"] == "sent"
    assert response.json()["run"]["result"]["mail"]["payload_recorded"] is True


def test_scheduled_endpoint_sends_fake_mail_and_reads_back(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "ops-secret")
    monkeypatch.setenv("ADMIN_EMAIL", "ops@example.test")
    monkeypatch.setenv("TEST_EMAIL_ALLOWLIST", "ops@example.test")
    with TestClient(app) as client:
        response = client.post(
            "/ops/schedule/ops_morning/run", headers={"X-Admin-Password": "ops-secret"}
        )
        read_back = client.get("/ops/runs", headers={"X-Admin-Password": "ops-secret"})
    assert response.status_code == 201
    run = response.json()["run"]
    assert run["trigger_type"] == "scheduled"
    assert run["result"]["mail"]["outcome"] == "sent"
    assert any(item["id"] == run["id"] for item in read_back.json()["runs"])


def test_sync_failure_alert_and_recovery_are_recorded(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "ops-secret")
    with TestClient(app) as client:
        failed = client.post(
            "/ops/runs",
            headers={"X-Admin-Password": "ops-secret"},
            json={"trigger": "sync", "status": "failure", "failure_reason": "fixture unavailable"},
        )
        recovered = client.post(
            "/ops/runs",
            headers={"X-Admin-Password": "ops-secret"},
            json={"trigger": "sync", "status": "success"},
        )
    assert failed.status_code == 201
    assert failed.json()["alert"] is True
    assert recovered.json()["run"]["status"] == "recovered"
    assert recovered.json()["run"]["failure_reason"] == "fixture unavailable"
