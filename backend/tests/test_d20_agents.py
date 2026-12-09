from app.agents.classify import classify_event
from app.agents.orchestrator import route_reason
from app.agents.review import review_classification


def test_free_description_uses_equipment_count_and_supply_quote():
    result = classify_event({
        "summary": "베리베리-추(테스트)", "start": {"date": "2026-12-02"},
        "description": "올림픽홀\nEFP 4+짐벌1+셀프캠2\ncam4\n1700 차량\n3000+300",
    })["normalized"]
    assert result["total_camera_count"] == 7
    assert result["camera_operators"] == 4
    assert result["unmanned_cameras"] == 3
    assert result["quote"] == 3000
    assert result["vat"] == 300
    assert result["vehicles"] == ["1700"]


def test_review_does_not_confirm_low_confidence_or_missing_evidence():
    result = {"raw": {"summary": "공연-추"}, "normalized": {
        "camera_operators": {"value": 4, "evidence": "", "confidence": 0.4},
    }}
    review = review_classification(result)
    assert review["confirmation_status"] == "needs_confirmation"
    assert review["can_confirm"] is False
    assert "camera_operators" in review["discarded_fields"]


def test_orchestrator_exposes_six_condition_routes():
    assert route_reason({})[0] == "classify"
    assert route_reason({"classification": {}})[0] == "review"
    assert route_reason({"missing": [1]})[0] == "supplement_request"
    assert route_reason({"writeback_request": True})[0] == "writeback"
    assert route_reason({"settlement_request": True})[0] == "settlement"
    assert route_reason({"settlement_review": True})[0] == "settlement_review"
