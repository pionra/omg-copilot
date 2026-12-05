from copy import deepcopy

from app.review import review_event


def test_review_returns_stage_status_and_traceable_evidence_without_mutating_raw() -> None:
    raw = {
        "summary": "공연-추(거래처)",
        "location": "선겸(TD)-대희(60)",
        "start": {"date": "2026-11-07"},
        "end": {"date": "2026-11-09"},
        "description": (
            "장소: 올림픽홀\n세팅일: 2026-11-07\n공연일: 2026-11-08\n"
            "카메라: 3\n견적: 700\n장비: 카메라\n렌탈: 없음\n차량: 없음\n"
            "변경사항: 없음\n반영일: 2026-11-07"
        ),
    }
    parsed = {"raw": deepcopy(raw), "normalized": {
        "category": "중계", "pm": "추", "td": [{"name": "선겸", "fee": None}],
        "pay": [{"name": "대희", "amount": 60, "kind": "인건비"}],
        "quote": 700, "overseas": False, "vendor": [],
    }}

    result = review_event(parsed)

    assert result["raw"] == parsed["raw"]
    assert result["stages"][0]["status"] == "filled"
    assert result["stages"][1]["status"] == "filled"
    assert result["stages"][2]["status"] == "filled"
    assert result["missing"] == []
    assert result["stages"][2]["evidence"]
    assert parsed["raw"] == raw


def test_review_keeps_planned_values_out_of_missing_and_reports_only_stage_owner() -> None:
    parsed = {"raw": {
        "summary": "공연-광(거래처)",
        "start": {"date": "2026-11-07"}, "end": {"date": "2026-11-08"},
        "description": "장소: 잠실\n세팅일: 예정\n공연일: 예정\n카메라: 예정\n외주 감독: 예정 2명",
    }, "normalized": {
        "category": "중계", "pm": "광", "td": [], "pay": [], "quote": None,
        "overseas": False, "vendor": [],
    }}

    result = review_event(parsed)

    assert result["stages"][1]["status"] == "missing"
    assert result["stages"][1]["owner"] == "PM"
    assert result["stages"][2]["status"] == "missing"
    assert all(item["item"] != "외주 감독" for item in result["stages"][2]["missing"])
    assert {item["item"] for item in result["missing"]} == {
        "TD", "견적", "장비", "렌탈", "차량", "변경사항과 반영일"
    }


def test_review_exempts_overseas_and_vendor_from_external_director_requirement() -> None:
    for normalized in (
        {"category": "중계", "pm": "광", "td": [], "pay": [], "quote": 100,
         "overseas": True, "vendor": []},
        {"category": "중계", "pm": "광", "td": [], "pay": [], "quote": 100,
         "overseas": False, "vendor": ["형달팀"]},
    ):
        result = review_event({"raw": {"summary": "공연-광", "start": {"date": "2026-11-07"}},
                               "normalized": normalized})
        assert not any(item["item"] == "외주 감독" for item in result["missing"])


def test_equipment_only_pay_does_not_fill_external_director_requirement() -> None:
    parsed = {
        "raw": {"summary": "공연-광", "location": "TK3대(315)", "start": {"date": "2026-11-07"}},
        "normalized": {
            "category": "중계", "pm": "광", "td": [],
            "pay": [{"name": "TK3대", "amount": 315, "kind": "장비비"}],
            "quote": 100, "overseas": False, "vendor": [],
        },
    }

    result = review_event(parsed)

    assert any(item["item"] == "외주 감독" for item in result["missing"])


def test_parser_infers_td_for_approved_pm_when_location_has_no_td() -> None:
    from app.parser import CalendarParser

    parsed = CalendarParser().parse({
        "raw": {
            "summary": "공연-추",
            "location": "대희(60)",
            "start": {"date": "2026-11-07"},
        }
    })

    assert parsed["normalized"]["td"] == [{"name": "추", "fee": None, "inferred": True}]
    stage2 = parsed["normalized"]["review"]["stages"][1]
    assert stage2["status"] == "filled"
    assert any("TD 추론" in evidence for evidence in stage2["evidence"])
