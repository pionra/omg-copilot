from datetime import date

import pytest

from app.input_assistant import (
    GeminiRequestError,
    InputAssistant,
    StructuredChange,
    _apply_change,
    _camera_total,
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


def test_camera_total_sums_all_declared_components():
    line = "EFP 4+짐벌1+셀프캠2 / cam4(짐벌1포함)+보조 1"
    assert _camera_total(line) == 12


def test_person_amount_change_parses_four_korean_forms():
    for text in (
        "예지 30 말고 40으로",
        "예지 금액 40으로",
        "예지(40)으로 바꿔줘",
        "예지 40만원으로 수정",
        "베리베리 콘서트에서 예지(40)으로 바꿔줘",
    ):
        change = parse_structured_change(_rule_extract(text))
        assert change.change_type == "person_amount_change", text
        assert change.fields["person"] == "예지"
        assert change.fields["amount_manwon"] == 40


def test_camera_component_change_preserves_other_description_components():
    before = {"description": "EFP 4+짐벌1+셀프캠2 / cam4(짐벌1포함)+보조 1"}
    change = parse_structured_change(_rule_extract("EFP 5대로"))
    after = _apply_change(before, change, "EFP 5대로")
    assert after["description"] == "EFP 5+짐벌1+셀프캠2 / cam4(짐벌1포함)+보조 1"


def test_person_amount_change_replaces_only_existing_location_token():
    before = {"location": "규.은지(60).변정수(60).승훈(짐벌140)-이서.예지(30)"}
    change = parse_structured_change({
        "change_type": "person_amount_change",
        "fields": {"person": "예지", "amount_manwon": 40},
        "confidence": {},
    })
    after = _apply_change(before, change, "예지 40으로")
    assert after["location"] == "규.은지(60).변정수(60).승훈(짐벌140)-이서.예지(40)"


def test_event_title_prefix_does_not_replace_amount_change_person():
    event = {
        "id": "berry",
        "summary": "베리베리 콘서트",
        "location": "규.은지(60).변정수(60).승훈(짐벌140)-이서.예지(30)",
    }
    result = InputAssistant(openai_key="").preview(
        [event], "베리베리 콘서트에서 예지(40)으로 바꿔줘"
    )
    assert result["change"]["change_type"] == "person_amount_change"
    assert result["change"]["fields"]["person"] == "예지"
    assert result["change"]["fields"]["amount_manwon"] == 40
    assert result["status"] != "needs_confirmation"
    assert result["after"]["location"] == (
        "규.은지(60).변정수(60).승훈(짐벌140)-이서.예지(40)"
    )


def test_missing_person_amount_change_needs_confirmation_without_person_add():
    event = {"id": "berry", "summary": "베리베리 콘서트", "location": "이서.예지(30)"}
    result = InputAssistant(openai_key="").preview([event], "베리베리 콘서트 민수 40만원으로 수정")
    assert result["change"]["change_type"] == "person_amount_change"
    assert result["status"] == "needs_confirmation"
    assert "해당 인물 없음" in result["confirmation_reason"]


def test_camera_match_is_no_change_and_confirmation_is_disabled():
    event = {
        "id": "berry", "summary": "베리베리 콘서트",
        "description": "장비 EFP 4+짐벌1+셀프캠2 / cam4(짐벌1포함)+보조 1",
    }
    result = InputAssistant(openai_key="").preview([event], "베리베리 콘서트 카메라 12대")
    assert result["status"] == "no_change"
    assert result["approval_status"] == "no_change"
    assert result["approval_enabled"] is False
    assert result["total_camera_count"] == 12
    assert result["camera_check"] == "확인됨"


def test_camera_mismatch_preserves_source_and_needs_confirmation():
    description = "장비 EFP 4+짐벌1+셀프캠2 / cam4(짐벌1포함)+보조 1"
    event = {"id": "berry", "summary": "베리베리 콘서트", "description": description}
    result = InputAssistant(openai_key="").preview([event], "베리베리 콘서트 카메라 10대")
    assert result["status"] == "needs_confirmation"
    assert result["camera_check"].startswith("총 카메라 수 불일치(원문 12, 입력 10)")
    assert result["before"]["description"] == description
    assert result["after"]["description"] == description


def test_candidate_filter_uses_title_and_date_and_marks_ambiguity():
    result = candidate_events(events(), "콘서트 11/21 인원 추가", target_date=date(2026, 11, 21))
    assert [event["id"] for event in result.candidates] == ["a"]
    assert result.selection_required is False

    ambiguous = candidate_events(events(), "콘서트", target_date=None)
    assert len(ambiguous.candidates) == 2
    assert ambiguous.selection_required is True


def test_candidate_filter_recognizes_korean_dates_and_event_ranges():
    items = [
        {"id": "kaohsiung", "summary": "희철이특팬미팅 가오슝", "start": {"date": "2026-10-01"}},
        {"id": "edc", "summary": "EDC 1일", "start": {"date": "2026-10-01"}},
        {"id": "singapore", "summary": "싱가폴 1일", "start": {"date": "2026-10-01"}},
        {"id": "taipei", "summary": "타이페이 1일", "start": {"date": "2026-10-01"}},
        {
            "id": "range", "summary": "12월 투어", "start": {"date": "2026-12-18"},
            "end": {"date": "2026-12-20"},
        },
    ]
    result = candidate_events(
        items, "10월 1일 희철이특팬미팅 가오슝 스케줄에서 TD는 희웅으로", target_date=None
    )
    assert [item["id"] for item in result.candidates] == ["kaohsiung"]
    assert result.selection_required is False
    assert [item["id"] for item in candidate_events(
        items, "10/1 가오슝", target_date=None
    ).candidates] == ["kaohsiung"]
    assert [item["id"] for item in candidate_events(
        items, "12월 19일 투어", target_date=None
    ).candidates] == ["range"]


def test_gemini_target_event_breaks_candidate_tie():
    class Adapter:
        def extract(self, text, candidates):
            return {
                "change_type": "memo",
                "fields": {"target_event_id": "b", "memo": "확인"},
                "confidence": {"memo": 0.9},
            }

    items = [
        {"id": "a", "summary": "콘서트", "start": {"date": "2026-11-21"}},
        {"id": "b", "summary": "콘서트", "start": {"date": "2026-11-21"}},
    ]
    result = InputAssistant(extractor=Adapter()).preview(items, "콘서트 11/21")
    assert result["selection_required"] is False
    assert result["event"]["id"] == "b"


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


def test_structured_schema_lowers_wrong_numeric_values_to_confirmation():
    change = parse_structured_change(
        {
            "change_type": "person_add",
            "fields": {"person": "소연", "amount_manwon": "30만 원 추가해 줘"},
            "confidence": {},
        }
    )
    assert change.fields["amount_manwon"] == "확인 필요"
    assert "amount_manwon" in change.needs_confirmation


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


def test_provider_defaults_to_openai_and_rejects_unknown(monkeypatch):
    from app.input_assistant import provider_from_environment

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert provider_from_environment() == "openai"
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    assert provider_from_environment() == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        provider_from_environment()


def test_gemini_adapter_validates_structured_response_without_network(monkeypatch):
    from app.input_assistant import GeminiAdapter

    seen = {}

    def fake_request(payload, *, api_key, model):
        seen.update(payload=payload, api_key=api_key, model=model)
        content = (
            '{"change_type":"person_add","fields":{"person":"선겸"},"confidence":{"person":0.91}}'
        )
        return {"candidates": [{"content": {"parts": [{"text": content}]}}]}

    monkeypatch.setattr("app.input_assistant._gemini_generate", fake_request)
    result = GeminiAdapter("not-a-real-key", "gemini-test").extract("선겸 추가", [])
    assert result["change_type"] == "person_add"
    assert result["confidence"]["person"] == 0.91
    assert seen["api_key"] == "not-a-real-key"
    assert seen["model"] == "gemini-test"
    assert seen["payload"]["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_adapter_audio_uses_inline_data_and_returns_transcript(monkeypatch):
    from app.input_assistant import GeminiAdapter

    def fake_request(payload, *, api_key, model):
        assert payload["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "audio/webm"
        content = (
            '{"transcript":"선겸 추가","change":{"change_type":"person_add",'
            '"fields":{"person":"선겸"},"confidence":{"person":0.9}}}'
        )
        return {"candidates": [{"content": {"parts": [{"text": content}]}}]}

    monkeypatch.setattr("app.input_assistant._gemini_generate", fake_request)
    adapter = GeminiAdapter("not-a-real-key", "gemini-test")
    transcript, change = adapter.transcribe_and_extract(b"audio", filename="recording.webm")
    assert transcript == "선겸 추가"
    assert change["fields"]["person"] == "선겸"


def test_gemini_audio_retries_transient_errors_then_uses_fallback(monkeypatch):
    from app.input_assistant import GeminiAdapter, GeminiRequestError

    calls = []
    sleeps = []

    def fake_request(payload, *, api_key, model):
        calls.append(model)
        if len(calls) < 4:
            raise GeminiRequestError(429, "temporary")
        content = '{"transcript":"소연 추가","change":{"change_type":"person_add",'
        content += '"fields":{"person":"소연"},"confidence":{"person":0.9}}}'
        return {"candidates": [{"content": {"parts": [{"text": content}]}}]}

    monkeypatch.setattr("app.input_assistant._gemini_generate", fake_request)
    monkeypatch.setattr("app.input_assistant.time.sleep", sleeps.append)
    transcript, change = GeminiAdapter("key", "primary", "fallback").transcribe_and_extract(
        b"audio", filename="recording.webm"
    )
    assert transcript == "소연 추가"
    assert change["fields"]["person"] == "소연"
    assert calls == ["primary", "primary", "primary", "fallback"]
    assert sleeps == [1, 3]


def test_invalid_adapter_json_falls_back_to_rule_parser():
    class InvalidAdapter:
        def extract(self, text, candidates):
            return {"change_type": "not-approved"}

    result = InputAssistant(openai_key="configured", extractor=InvalidAdapter()).preview(
        [{"id": "target", "summary": "희철이특팬미팅", "start": {"date": "2026-10-01"}}],
        "2026-10-01 희철이특팬미팅 선겸 30만원 추가",
    )
    assert result["fallback"] is True
    assert result["change"]["change_type"] == "person_add"


def test_selected_event_id_must_match_a_candidate():
    result = InputAssistant(openai_key="").preview(
        events(),
        "콘서트 11/21 인원 추가",
        target_date=date(2026, 11, 21),
        selected_event_id="missing",
    )
    assert result["selection_required"] is True
    assert result["calendar_writeback"] is False


def test_approval_payload_contains_only_changed_calendar_fields():
    from app.main import _input_assistant_changes

    original = {
        "summary": "윈터페스타-추 -예정",
        "location": "희웅,(TD)성현",
        "description": "원문",
        "start": {"date": "2026-11-21"},
    }
    proposed = {**original, "location": "희웅,(TD)성현,소연(30)", "input_assistant": True}
    assert _input_assistant_changes(original, proposed) == {"location": "희웅,(TD)성현,소연(30)"}


def test_approval_delta_does_not_send_preview_only_empty_fields():
    original = {"summary": "제목", "location": "기존", "description": "원문"}
    proposed = {
        **original,
        "start": {"date": "2026-11-21"},
        "end": {"date": "2026-11-22"},
        "location": "변경",
    }
    from app.main import _input_assistant_changes

    assert _input_assistant_changes(original, proposed) == {"location": "변경"}


def test_gemini_http_diagnostic_masks_json_credentials():
    error = GeminiRequestError(
        400,
        '{"error":{"message":"Authorization: Bearer secret-token",'
        '"apiKey":"secret-api-key","token":"secret-token-2"}}',
    )
    assert error.status_code == 400
    assert "secret-token" not in error.body
    assert "secret-api-key" not in error.body
    assert "secret-token-2" not in error.body
    assert "[REDACTED]" in error.body


def test_gemini_schema_has_properties_on_every_object_and_no_additional_properties():
    from app.input_assistant import _GEMINI_RESPONSE_SCHEMA

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "OBJECT":
                assert "properties" in node
                assert "additionalProperties" not in node
                for child in node["properties"].values():
                    walk(child)
            else:
                for child in node.values():
                    walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(_GEMINI_RESPONSE_SCHEMA)


@pytest.mark.parametrize(
    ("change_type", "fields", "needle"),
    [
        ("person_add", {"person": "소연", "amount_manwon": 30}, "소연(30)"),
        ("person_remove", {"person": "희웅"}, "(TD)성현"),
        ("person_replace", {"person": "소연", "role": "희웅"}, "소연"),
        ("td_assign", {"td_name": "소연"}, "(TD)소연"),
        ("equipment", {"equipment": "카메라"}, "equipment: 카메라"),
        ("rental", {"rental": "렌즈"}, "rental: 렌즈"),
        ("vehicle", {"vehicle": "1톤"}, "vehicle: 1톤"),
        ("status_flag", {"status_flag": "-취소예정", "status_flag_action": "add"}, "-취소예정"),
        ("memo", {"memo": "콜타임 확인"}, "메모: 콜타임 확인"),
    ],
)
def test_change_types_preserve_unrelated_source(change_type, fields, needle):
    class Adapter:
        def extract(self, text, candidates):
            return {"change_type": change_type, "fields": fields, "confidence": {}}

    original = {
        "id": "target",
        "summary": "윈터페스타-추 -예정",
        "location": "희웅,(TD)성현",
        "description": "원문 첫 줄\n원문 둘째 줄",
        "start": {"date": "2026-11-21"},
    }
    result = InputAssistant(openai_key="configured", extractor=Adapter()).preview(
        [original], "변경 요청", target_date=date(2026, 11, 21)
    )
    assert result["status"] == "preview"
    assert needle in " ".join(str(value) for value in result["after"].values())
    assert result["after"]["description"].startswith(original["description"])
    if change_type not in {"person_remove", "person_replace"}:
        assert "희웅" in result["after"]["location"]
    assert "(TD)성현" in result["after"]["location"]


def test_vehicle_sentence_is_confirmation_required():
    change = parse_structured_change(
        {
            "change_type": "vehicle",
            "fields": {"vehicle": "30만 원 추가해 줘"},
            "confidence": {"vehicle": 0.9},
        }
    )
    assert change.fields["vehicle"] == "확인 필요"
    assert change.needs_confirmation == ["vehicle"]


def test_gemini_retries_transient_errors_then_uses_fallback(monkeypatch):
    from app.input_assistant import GeminiAdapter, GeminiRequestError

    calls = []
    sleeps = []

    def fake_request(payload, *, api_key, model):
        calls.append(model)
        if len(calls) < 4:
            raise GeminiRequestError(503, "temporary")
        content = '{"change_type":"person_add","fields":{"person":"소연"},'
        content += '"confidence":{"person":0.9}}'
        return {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": content}]
                    }
                }
            ]
        }

    monkeypatch.setattr("app.input_assistant._gemini_generate", fake_request)
    monkeypatch.setattr("app.input_assistant.time.sleep", sleeps.append)
    result = GeminiAdapter("key", "primary", "fallback").extract("소연 추가", [])
    assert result["fields"]["person"] == "소연"
    assert calls == ["primary", "primary", "primary", "fallback"]
    assert sleeps == [1, 3]


def test_gemini_defaults_match_operational_model_contract(monkeypatch):
    from app.input_assistant import GeminiAdapter

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODEL", raising=False)
    adapter = GeminiAdapter("key")
    assert adapter.model == "gemini-3.6-flash"
    assert adapter.fallback_model == "gemini-3.5-flash-lite"


def test_assistant_fixture_has_nineteen_synthetic_cases():
    import json
    from pathlib import Path

    cases = json.loads(
        (Path(__file__).parents[2] / "fixtures" / "assistant_cases.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(cases) == 19
    assert all(case["text"] and case["expected"]["change_type"] for case in cases)
