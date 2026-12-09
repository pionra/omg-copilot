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
