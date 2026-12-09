import json
from pathlib import Path

from app.agents.classify import classify_event
from app.agents.orchestrator import route_reason
from app.agents.review import review_classification
from app.settlement import calculate_settlement_from_events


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


def test_review_checks_scalar_against_provenance_maps():
    result = {
        "raw": {"summary": "공연-추"},
        "normalized": {
            "camera_operators": 4,
            "evidence": {"camera_operators": "cam4"},
            "confidence": {"camera_operators": 0.4},
        },
    }
    review = review_classification(result)
    assert review["confirmation_status"] == "needs_confirmation"
    assert review["can_confirm"] is False
    assert review["issues"] == [{"field": "camera_operators", "reason": "low_confidence"}]


def test_snapshot_10cm_preserves_quote_and_dolly_labor():
    events = json.loads(
        (Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json").read_text()
    )
    event = next(
        item
        for item in events
        if item.get("summary", "").startswith("10cm콘서트")
        and "EFP 5" in item.get("description", "")
    )
    normalized = classify_event(event)["normalized"]
    임민 = next(item for item in normalized["pay"] if item["name"] == "임민")
    assert 임민["amount"] == 500
    assert normalized["quote"] == 3000
    assert normalized["vat"] == 300


def test_snapshot_10cm_settlement_uses_code_calculation():
    events = json.loads(
        (Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json").read_text()
    )
    event = next(
        item
        for item in events
        if item.get("summary", "").startswith("10cm콘서트")
        and "EFP 5" in item.get("description", "")
    )
    result = calculate_settlement_from_events("2026-10", [event])
    assert result["total_amount_manwon"] == 1055
    assert result["quote_total_manwon"] == 3000
    assert result["labor_ratio_percent"] == 35.17


def test_orchestrator_exposes_six_condition_routes():
    assert route_reason({})[0] == "classify"
    assert route_reason({"classification": {}})[0] == "review"
    assert route_reason({"missing": [1]})[0] == "supplement_request"
    assert route_reason({"writeback_request": True})[0] == "writeback"
    assert route_reason({"settlement_request": True})[0] == "settlement"
    assert route_reason({"settlement_review": True})[0] == "settlement_review"
