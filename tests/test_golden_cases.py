import json
from pathlib import Path

from app.parser import CalendarParser, normalized_to_expect

ROOT = Path(__file__).parents[1]
GOLDEN = json.loads((ROOT / "fixtures/golden_cases.json").read_text(encoding="utf-8"))
SNAPSHOT = {
    event["id"]: event
    for event in json.loads(
        (ROOT / "fixtures/calendar_snapshot_2026-11-21.json").read_text(encoding="utf-8")
    )
}


def test_golden_cases_parser_contract() -> None:
    parser = CalendarParser()
    assert len(GOLDEN["cases"]) == 23
    for case in GOLDEN["cases"]:
        raw = SNAPSHOT[case["event_id"]]
        actual = normalized_to_expect(parser.parse({"raw": raw})["normalized"])
        expected = case["expect"]
        for key in (
            "category", "pm", "status", "td", "pay", "internal", "vendor",
            "overseas", "quote",
        ):
            if key in expected:
                assert actual[key] == expected[key], case["event_id"]
        for director in expected.get("unpaid_directors", []):
            assert director in actual["unpaid_directors"], case["event_id"]
        for flag in expected.get("flags_include", []):
            assert any(flag in value for value in actual["flags"]), case["event_id"]
        if "in_settlement" in expected:
            assert actual["in_settlement"] is expected["in_settlement"], case["event_id"]
        if "settlement_month" in expected:
            assert actual["settlement_month"] == expected["settlement_month"], case["event_id"]
        for missing in expected.get("missing_excludes", []):
            assert missing not in actual["missing"], case["event_id"]
