from fastapi.testclient import TestClient

from app.agents.settlement_review import SettlementReviewAgent


def test_settlement_review_rejects_numbers_not_in_calculation():
    result = SettlementReviewAgent().summarize(
        {"by_person": {"10cm": 1055}, "equipment_total_manwon": 40, "vendor_total_manwon": 0,
         "quote_total_manwon": 3000, "labor_ratio_percent": 35.17, "needs_review": []},
        llm_text="10cm 외주비는 1055만원입니다. 예상 마진은 99만원입니다.",
    )
    assert result["source"] == "규칙"
    assert result["caught_error"] == "llm_number_out_of_scope"
    assert "99" not in " ".join(result["lines"])


def test_settlement_review_accepts_grounded_llm_summary():
    result = SettlementReviewAgent().summarize(
        {"by_person": {"10cm": 1055}, "equipment_total_manwon": 40, "vendor_total_manwon": 0,
         "quote_total_manwon": 3000, "labor_ratio_percent": 35.17, "needs_review": []},
        llm_text=(
            "10cm 외주비는 1055만원입니다.\n"
            "장비비는 40만원입니다.\n"
            "견적 대비 인건비 비율은 35.17%입니다."
        ),
    )
    assert result["source"] == "LLM", result
    assert result["caught_error"] is None


def test_agent_runs_support_caught_error_filter(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "secret")
    from app.main import app

    with TestClient(app) as client:
        response = client.get("/agent-runs?status=caught_error")
    assert response.status_code == 200
    assert response.json()["status_filter"] == "caught_error"


def test_normalization_requires_password_and_approval_updates_fixture_calendar(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    monkeypatch.setenv("SYNC_POLL_ENABLED", "false")
    import app.main as main_module

    with TestClient(main_module.app) as client:
        event_id = client.get("/board/events").json()["events"][0]["event_id"]
        before = client.get(f"/board/events/{event_id}").json()["raw"]
        denied = client.post(
            f"/board/events/{event_id}/normalize", json={"admin_password": ""}
        )
        assert denied.status_code == 403
        assert denied.json()["detail"] == "administrator authentication failed"
        proposal_response = client.post(
            f"/board/events/{event_id}/normalize", json={"admin_password": "demo-secret"}
        )
        assert proposal_response.status_code == 200
        proposal = proposal_response.json()
        assert proposal["status"] == "pending_approval"
        assert proposal["calendar_updated"] is False
        pending = client.get(f"/board/events/{event_id}").json()["raw"]
        assert pending == before

        approved = client.post(
            f"/board/events/{event_id}/normalize/approve",
            json={"admin_password": "demo-secret", "approved": True},
        )
        assert approved.status_code == 200
        body = approved.json()
        assert body["status"] == "approved"
        # The fixture seam is not Google Calendar: never report a Calendar write.
        assert body["calendar_updated"] is False
        assert body["saved_in_app"] is True
        assert body["fixture_read_back"]["id"] == event_id
        assert main_module._fixture_overrides[event_id]
        assert client.get(f"/board/events/{event_id}").json()["raw"] != before


def test_normalization_rejection_preserves_fixture_calendar(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "demo-secret")
    monkeypatch.setenv("SYNC_POLL_ENABLED", "false")
    import app.main as main_module

    with TestClient(main_module.app) as client:
        event_id = client.get("/board/events").json()["events"][1]["event_id"]
        before = client.get(f"/board/events/{event_id}").json()["raw"]
        client.post(
            f"/board/events/{event_id}/normalize", json={"admin_password": "demo-secret"}
        )
        rejected = client.post(
            f"/board/events/{event_id}/normalize/approve",
            json={"admin_password": "demo-secret", "approved": False},
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"
        assert rejected.json()["calendar_updated"] is False
        assert "calendar_read_back" not in rejected.json()
        assert client.get(f"/board/events/{event_id}").json()["raw"] == before
