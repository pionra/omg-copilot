# ruff: noqa: E501
"""GPT classification agent: evidence check, code totals, fallback and real originals."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.agents import analysis
from app.agents.analysis import analyze_event
from app.agents.classify import FIELDS, classify_event, response_schema

SNAPSHOT = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"

JAURIM = {
    "id": "jaurim",
    "summary": "자우림콘서트-추(모티브)",
    "start": {"date": "2026-12-18"},
    "end": {"date": "2026-12-21"},
    "location": "쌍(TD)-은석(90).상진(90).박성준(90).종인(90)",
    "description": "EFP 3 (1700+4414)\ncam3+TD\n\n올림픽홀\n17일 세팅 리허설 -쌍,이서,규\n18-20일 공연\n\n1000",
}
CHRISTMAS = {
    "id": "xmas",
    "summary": "크리스마스콘서트-추(EFP)",
    "start": {"date": "2026-12-23"},
    "end": {"date": "2026-12-25"},
    "location": "추(TD)-희관(60)",
    "description": "24일 공연",
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OMG_CLASSIFY_CACHE_PATH", str(tmp_path / "cache.json"))
    analysis.clear_cache_for_tests()


def _event(prefix: str, must: str = "") -> dict[str, Any]:
    events = json.loads(SNAPSHOT.read_text())
    return next(
        e for e in events if e.get("summary", "").startswith(prefix) and must in e.get("description", "")
    )


def test_rules_read_real_originals_without_label_words() -> None:
    sandeul = analyze_event(_event("산들콘서트"))["normalized"]
    assert sandeul["venue"] == "블루스퀘어"
    assert sandeul["setup_dates"] == ["2026-10-02"]
    assert sandeul["show_dates"] == ["2026-10-03", "2026-10-04"]
    assert sandeul["total_camera_count"] == 2 and sandeul["camera_operators"] == 2
    assert sandeul["vehicles"] == ["4414"] and sandeul["rental"] == ["1700"]
    assert sandeul["quote"] == 200
    assert sandeul["missing"] == []

    berry = analyze_event(_event("베리베리콘서트"))["normalized"]
    assert berry["venue"] == "KBS아레나"
    assert berry["total_camera_count"] == 7  # EFP 4 + 짐벌 1 + 셀프캠 2 (not 12)
    assert berry["camera_operators"] == 4 and berry["unmanned_cameras"] == 3
    assert berry["assistants"] == 1
    assert berry["models"] == ["1400"] and berry["vehicles"] == ["3131"]
    assert berry["lenses"] == ["60배", "55배"]

    tencm = analyze_event(_event("10cm콘서트", "EFP 5"))["normalized"]
    assert tencm["venue"] == "올림픽홀"
    assert tencm["show_dates"] == ["2026-10-09", "2026-10-10", "2026-10-11"]
    assert tencm["total_camera_count"] == 6 and tencm["camera_operators"] == 6
    assert tencm["dolly"] == 1 and tencm["recording"] is True
    assert tencm["quote"] == 3000 and tencm["vat"] == 300
    assert tencm["checks"] == []  # cam6 == 규·상진·은재·상민·허민·대엽 (임민 = 달리)


def test_five_snapshot_originals_preserve_count_and_evidence() -> None:
    """Run five explicitly selected snapshot originals, not synthetic examples."""
    originals = [
        _event("산들콘서트"),
        _event("베리베리콘서트"),
        _event("10cm콘서트", "EFP 5"),
        _event("JX콘서트중계"),
        _event("펜타곤콘서트"),
    ]

    results = [classify_event(raw) for raw in originals]

    assert len(originals) == 5
    assert len(results) == len(originals)
    for raw, result in zip(originals, results, strict=True):
        raw_text = re.sub(
            r"\s+",
            "",
            " ".join(str(raw.get(key, "")) for key in ("summary", "location", "description")),
        )
        normalized = result["normalized"]
        assert result["source"] == "rules"
        for item in normalized["evidence"].values():
            fragments = [fragment for fragment in re.split(r"\n+", item["evidence"]) if fragment.strip()]
            for fragment in fragments:
                assert re.sub(r"\s+", "", fragment) in raw_text


def test_camera_operator_mismatch_is_caught_and_missing_example_has_four_items() -> None:
    jaurim = analyze_event(JAURIM)["normalized"]
    assert jaurim["missing"] == []
    assert jaurim["setup_dates"] == ["2026-12-17"]
    assert jaurim["show_dates"] == ["2026-12-18", "2026-12-19", "2026-12-20"]
    assert any(check["reason"] == "camera_operator_count_mismatch" for check in jaurim["checks"])

    xmas = analyze_event(CHRISTMAS)["normalized"]
    assert [m["item"] for m in xmas["missing"]] == ["장소", "세팅일·공연일 구분", "카메라 수량", "견적"]


def _fake_gpt(**overrides: Any):
    def llm(raw: dict[str, Any]) -> dict[str, Any]:
        base = {name: {"value": None, "evidence": "", "confidence": 0.0} for name in FIELDS}
        for name in ("setup_dates", "setup_people", "rehearsal_dates", "rehearsal_people", "show_dates",
                     "show_day_people", "camera_items", "lenses", "models", "vehicles", "rental",
                     "own_gear", "travel"):
            base[name]["value"] = []
        base["recording"]["value"] = False
        base.update(overrides)
        return base

    return llm


def test_gpt_values_are_kept_only_with_literal_evidence_and_totals_are_code() -> None:
    llm = _fake_gpt(
        venue={"value": "올림픽홀", "evidence": "올림픽홀", "confidence": 0.95},
        camera_items={"value": [{"name": "EFP", "count": 3}], "evidence": "EFP 3", "confidence": 0.95},
        camera_operators={"value": 3, "evidence": "cam3", "confidence": 0.95},
        # Hallucinated value: the phrase is not in the original text.
        quote_manwon={"value": 1500, "evidence": "견적 1500", "confidence": 0.9},
    )
    normalized = classify_event(JAURIM, llm=llm)["normalized"]
    assert normalized["source"] == "gpt"
    assert normalized["venue"] == "올림픽홀"
    assert normalized["total_camera_count"] == 3  # computed by code
    # The fake 1500 is dropped; the rule value from the real last line fills the gap.
    assert normalized["quote"] == 1000
    assert any(e["reason"] == "evidence_not_in_source" for e in normalized["caught_errors"])


def test_gpt_failure_falls_back_to_rules_and_records_caught_error() -> None:
    def broken(raw: dict[str, Any]) -> dict[str, Any]:
        raise TimeoutError("slow")

    normalized = classify_event(JAURIM, llm=broken)["normalized"]
    assert normalized["source"] == "rules_fallback"
    assert normalized["venue"] == "올림픽홀"
    assert normalized["caught_errors"][0]["reason"] == "llm_failed_rules_fallback"


def test_low_gpt_confidence_needs_human_check() -> None:
    llm = _fake_gpt(venue={"value": "올림픽홀", "evidence": "올림픽홀", "confidence": 0.4})
    normalized = analyze_event(JAURIM, llm=llm)["normalized"]
    assert {"field": "venue", "reason": "low_confidence"} == {
        k: v for k, v in next(c for c in normalized["checks"] if c["field"] == "venue").items()
        if k in {"field", "reason"}
    }


def test_strict_schema_is_valid_for_structured_outputs() -> None:
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(response_schema())


def test_analysis_cache_avoids_second_call(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def counting(raw: dict[str, Any]) -> dict[str, Any]:
        calls["n"] += 1
        return _fake_gpt()(raw)

    monkeypatch.setattr("app.agents.analysis.default_llm", lambda: counting)
    analyze_event(JAURIM)
    analyze_event(JAURIM)
    assert calls["n"] == 1


def test_settlement_review_rejects_invented_numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.settlement_review import SettlementReviewAgent

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        "app.llm_openai.chat_text", lambda **_: "희관 외주 합계는 9999만원입니다."
    )
    result = SettlementReviewAgent().review(
        {"by_person": {"희관": 60}, "total_amount_manwon": 60, "needs_review": []}
    )
    assert result["source"] == "규칙"
    assert result["caught_error"] == "llm_number_out_of_scope"


def test_settlement_review_accepts_commas_months_and_counts() -> None:
    from app.agents.settlement_review import SettlementReviewAgent

    calc = {
        "period_month": "2026-10",
        "total_amount_manwon": 8519,
        "quote_total_manwon": 28545,
        "labor_ratio_percent": 29.84,
        "by_person": {"상진": 310, "희관": 450},
        "needs_review": [{"reason": "10cm콘서트 금액 확인"}] * 69,
    }
    text = (
        "2026-10 총 정산액은 8,519만원, 총 견적은 28,545만원입니다.\n"
        "인건비 비율은 29.84%입니다.\n"
        "확인 필요 69건, 외주 2명이며 10cm콘서트 금액을 먼저 보세요."
    )
    result = SettlementReviewAgent().summarize(calc, text)
    assert result["caught_error"] is None
    assert result["source"] == "LLM"

    bad = SettlementReviewAgent().summarize(calc, "총 정산액은 9,999만원입니다.")
    assert bad["caught_error"] == "llm_number_out_of_scope"
    assert bad["rejected_numbers"] == ["9999"]


def test_settlement_review_sends_korean_boundary_fields_to_gpt(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.settlement_review import SettlementReviewAgent

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    captured: dict[str, str] = {}

    def fake_chat_text(**kwargs: str) -> str:
        captured.update(kwargs)
        return "확인 필요 항목을 먼저 검토하세요."

    monkeypatch.setattr("app.llm_openai.chat_text", fake_chat_text)
    SettlementReviewAgent().review({
        "period_month": "2026-12",
        "total_amount_manwon": 100,
        "quote_total_manwon": 300,
        "by_person": {"선겸": 100},
        "needs_review": [{"reason": "금액 확인"}],
    })

    assert "needs_review_count" not in captured["user"]
    assert "person_count" not in captured["user"]
    assert "by_person" not in captured["user"]
    assert "quote_total_manwon" not in captured["user"]
    assert "확인 필요 건수" in captured["user"]
    assert "개인별 정산 금액" in captured["user"]
    assert "견적 합계" in captured["user"]
    assert "영어 내부 필드명" in captured["system"]


def test_openrouter_key_switches_base_url_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import llm_openai

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    assert llm_openai.openai_configured()
    assert llm_openai.provider_label() == "openrouter"
    assert llm_openai._base_url() == "https://openrouter.ai/api/v1"
    assert llm_openai.openai_model() == "openai/gpt-5.4-mini"
    assert llm_openai._reasoning_kwargs("openai/gpt-5.4-mini") == {
        "extra_body": {"reasoning": {"effort": "low"}}
    }
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert llm_openai._base_url() is None
    assert llm_openai.openai_model() == "gpt-5.4-mini"
