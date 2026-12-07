from datetime import date

import pytest

from app.input_assistant import (
    InputAssistant,
    StructuredChange,
    _rule_extract,
    candidate_events,
    parse_structured_change,
)


def events():
    return [
        {"id": "a", "summary": "콘서트-추(거래처)", "start": {"date": "2026-11-21"}},
        {"id": "b", "summary": "콘서트-쩐(거래처)", "start": {"date": "2026-11-22"}},
        {"id": "c", "summary": "다른 일정-추(거래처)", "start": {"date": "2026-12-01"}},
    ]


def test_candidate_filter_uses_title_and_date_and_marks_ambiguity():
    result = candidate_events(events(), "콘서트 11/21 인원 추가", target_date=date(2026, 11, 21))
    assert [event["id"] for event in result.candidates] == ["a"]
    assert result.selection_required is False

    ambiguous = candidate_events(events(), "콘서트", target_date=None)
    assert len(ambiguous.candidates) == 2
    assert ambiguous.selection_required is True


def test_structured_schema_rejects_unknown_change_type_and_exposes_confidence():
    change = parse_structured_change(
        {
            "change_type": "person_add",
            "fields": {"person": "선겸", "amount_manwon": 30},
            "confidence": {"person": 0.92, "amount_manwon": 0.4},
        }
    )
    assert isinstance(change, StructuredChange)
    assert change.needs_confirmation == ["amount_manwon"]
    with pytest.raises(ValueError):
        parse_structured_change({"change_type": "payment"})


def test_rule_parser_prefers_person_add_when_date_token_is_context():
    text = "2026-10-01 희철이특팬미팅 선겸 30만원 추가"
    change = _rule_extract(text)
    assert change["change_type"] == "person_add"
    assert change["fields"]["person"] == "선겸"
    assert change["fields"]["amount_manwon"] == 30
    assert change["fields"]["date"] == "2026-10-01"
    preview = InputAssistant(openai_key="").preview(
        [{"id": "target", "summary": "희철이특팬미팅", "start": {"date": "2026-10-01"}}],
        text,
    )
    assert preview["change"]["change_type"] == "person_add"
    assert preview["after"]["location"] == "선겸(30)"


def test_text_without_openai_uses_rule_fallback_and_never_writes_before_approval():
    assistant = InputAssistant(openai_key="")
    result = assistant.preview(
        events(), "콘서트-추 11/21 선겸 30만원 추가", target_date=date(2026, 11, 21)
    )
    assert result["fallback"] is True
    assert result["calendar_writeback"] is False
    assert result["approval_status"] == "pending"
    assert result["change"]["confidence"]["person"] >= 0.5
