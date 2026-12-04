import json
from copy import deepcopy
from pathlib import Path

from app.parser import CalendarParser, normalized_to_expect

GOLDEN_PATH = Path(__file__).parents[2] / "fixtures" / "golden_cases.json"


def test_parser_preserves_raw_and_extracts_middle_schedule() -> None:
    raw = {
        "id": "event-1",
        "summary": "이창섭콘서트(수원)-추(컬쳐몬스터)",
        "location": "선겸(TD-300)-대희(60)",
        "start": {"date": "2026-11-07"},
    }
    original = deepcopy(raw)

    result = CalendarParser().parse({"raw": raw})

    assert result["raw"] == original
    assert result["normalized"]["category"] == "중계"
    assert result["normalized"]["pm"] == "추"
    assert result["normalized"]["status"] == "확정"
    assert result["normalized"]["flags"] == []
    assert raw == original


def test_category_rules_are_applied_before_title_parsing() -> None:
    parser = CalendarParser()

    sound = parser.parse({"raw": {"summary": "넬 패스티벌 - 문"}})["normalized"]
    assert sound["category"] == "음향"
    assert sound["pm"] is None
    assert sound["status"] == "확정"
    assert sound["flags"] == ["음향 제외"]
    assert (
        parser.parse({"raw": {"summary": "브콜너 고택 - 진성"}})["normalized"]["category"]
        == "음향"
    )
    assert parser.parse({"raw": {"summary": "위버스-엑소"}})["normalized"]["category"] == "송출"
    assert parser.parse({"raw": {"summary": "종경 off"}})["normalized"]["category"] == "비업무"


def test_status_suffixes_are_removed_before_pm_extraction() -> None:
    parser = CalendarParser()

    for suffix in ("예정", "취소예정", "취소"):
        normalized = parser.parse(
            {"raw": {"summary": f"공연-광(거래처)-{suffix}"}}
        )["normalized"]
        assert normalized["category"] == "중계"
        assert normalized["pm"] == "광"
        assert normalized["status"] == suffix
        assert suffix in normalized["flags"]


def test_golden_category_pm_status_subset() -> None:
    parser = CalendarParser()
    cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]

    for case in cases:
        actual = normalized_to_expect(parser.parse({"raw": case})["normalized"])
        expected = case["expect"]
        for key in ("category", "pm", "status"):
            if key in expected:
                assert actual[key] == expected[key], case["event_id"]


def test_location_parser_extracts_td_pay_internal_and_equipment() -> None:
    normalized = CalendarParser().parse({"raw": {
        "summary": "공연-추",
        "location": "선겸(TD-300)-대희(60).재윤(장비40)-나연",
    }})["normalized"]

    assert normalized["td"] == [{"name": "선겸", "fee": 300}]
    assert normalized["pay"] == [
        {"name": "대희", "amount": 60, "kind": "인건비"},
        {"name": "재윤", "amount": 40, "kind": "인건비", "role": "장비"},
    ]
    assert normalized["internal"] == ["나연"]


def test_location_parser_handles_vendor_overseas_and_flags() -> None:
    parser = CalendarParser()
    vendor = parser.parse({"raw": {"summary": "공연-광", "location": "형달팀."}})["normalized"]
    assert vendor["vendor"] == ["형달팀"]
    assert vendor["pay"] == []

    overseas = parser.parse({"raw": {"summary": "공연(마카오)-광", "location": "쩐"}})["normalized"]
    assert overseas["overseas"] is True
    assert overseas["internal"] == ["쩐"]

    flagged = parser.parse({"raw": {
        "summary": "공연-추", "location": "나연(TD)-은재(0).승훈(짐벌)-경준",
    }})["normalized"]
    assert "금액 0" in flagged["flags"]
    assert "금액 없음" in flagged["flags"]
    assert flagged["internal"] == ["경준"]


def test_location_parser_preserves_raw_and_mixed_delimiters() -> None:
    raw = {"summary": "공연-광", "location": "희웅(TD)-지웅(40).범중(40), 종섭(40). 우신률(80)"}
    result = CalendarParser().parse({"raw": raw})
    assert result["raw"] == raw
    assert [item["name"] for item in result["normalized"]["pay"]] == [
        "지웅", "범중", "종섭", "우신률",
    ]


def test_golden_location_fields_subset() -> None:
    parser = CalendarParser()
    cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["cases"]
    for case in cases:
        expected = case["expect"]
        if expected.get("category") != "중계":
            continue
        actual = normalized_to_expect(parser.parse({"raw": case})["normalized"])
        for key in ("td", "pay", "internal", "vendor", "overseas"):
            if key not in expected:
                continue
            if key == "pay":
                assert actual[key] == expected[key], case["event_id"]
            else:
                assert actual[key] == expected[key], case["event_id"]
        for flag in expected.get("flags_include", []):
            assert any(flag in value for value in actual["flags"]), case["event_id"]


def test_normalized_to_expect_exposes_only_supported_parser_fields() -> None:
    normalized = {"category": "중계", "pm": "추", "status": "확정", "flags": ["x"]}
    assert normalized_to_expect(normalized) == {
        "category": "중계",
        "pm": "추",
        "status": "확정",
        "td": [],
        "pay": [],
        "internal": [],
        "vendor": [],
        "overseas": False,
        "quote": None,
        "flags": ["x"],
        "unpaid_directors": [],
        "settlement_month": None,
        "in_settlement": False,
        "missing": [],
    }
