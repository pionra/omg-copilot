"""Approval-gated text and voice input assistant.

The deterministic parser is intentionally usable without an OpenAI key. OpenAI
adapters are injected by the API boundary so tests never make network calls.
"""

from __future__ import annotations

import base64
import inspect
import json
import mimetypes
import os
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol
from urllib import error as url_error
from urllib import request as url_request

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ALLOWED_CHANGE_TYPES = (
    "person_add",
    "person_amount_change",
    "person_remove",
    "person_replace",
    "td_assign",
    "date",
    "equipment",
    "rental",
    "vehicle",
    "status_flag",
    "memo",
)
ALLOWED_FIELD_NAMES = (
    "target_event_id",
    "person",
    "amount_manwon",
    "role",
    "td_name",
    "td_fee",
    "setup_date",
    "show_date",
    "equipment",
    "rental",
    "vehicle",
    "status_flag_action",
    "status_flag",
    "memo",
)
STATUS_FLAGS = ("-예정", "-취소예정", "-취소")


class StructuredChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_type: str = Field(pattern="^(" + "|".join(ALLOWED_CHANGE_TYPES) + ")$")
    fields: dict[str, Any] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)

    @classmethod
    def model_validate(cls, obj: Any, **kwargs: Any) -> "StructuredChange":
        obj = dict(obj)
        fields = dict(obj.get("fields", {}))
        confidence = dict(obj.get("confidence", {}))
        for name in ("amount_manwon", "td_fee"):
            value = fields.get(name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
                fields[name], confidence[name] = "확인 필요", 0.0
        vehicle = fields.get("vehicle")
        if isinstance(vehicle, str) and re.search(
            r"(추가해|삭제해|해 줘|해줘|해주세요|원 추가)", vehicle
        ):
            fields["vehicle"], confidence["vehicle"] = "확인 필요", 0.0
        required_fields = {
            "person_add": ("person",),
            "person_remove": ("person",),
            "person_replace": ("person",),
            "td_assign": ("td_name",),
            "status_flag": ("status_flag", "status_flag_action"),
        }
        for name in required_fields.get(obj.get("change_type"), ()):
            if not fields.get(name):
                fields[name], confidence[name] = "확인 필요", 0.0
        obj["fields"], obj["confidence"] = fields, confidence
        result = super().model_validate(obj, **kwargs)
        unknown = set(result.fields) - set(ALLOWED_FIELD_NAMES)
        unknown_confidence = set(result.confidence) - set(ALLOWED_FIELD_NAMES)
        if unknown or unknown_confidence:
            raise ValueError("structured input contains an unknown field")
        for name, field_value in result.fields.items():
            if name in {"amount_manwon", "td_fee"}:
                if field_value != "확인 필요" and (
                    isinstance(field_value, bool) or not isinstance(field_value, int)
                ):
                    raise ValueError(f"{name} must be numeric")
            elif not isinstance(field_value, str):
                raise ValueError(f"{name} must be a string")
        action = result.fields.get("status_flag_action")
        if action is not None and action not in {"add", "remove", "확인 필요"}:
            raise ValueError("status_flag_action must be add or remove")
        flag = result.fields.get("status_flag")
        if flag is not None and flag not in STATUS_FLAGS and flag != "확인 필요":
            raise ValueError("status_flag is not approved")
        return result

    @property
    def needs_confirmation(self) -> list[str]:
        return list(
            dict.fromkeys(
                [name for name, value in self.confidence.items() if value < 0.7]
                + [name for name, value in self.fields.items() if value == "확인 필요"]
            )
        )


@dataclass(frozen=True)
class CandidateResult:
    candidates: list[dict[str, Any]]
    selection_required: bool


class ExtractionAdapter(Protocol):
    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]: ...


class SpeechAdapter(Protocol):
    def transcribe(self, audio: bytes, *, filename: str, model: str) -> str: ...


def _redact_diagnostic(body: str) -> str:
    """Keep a short provider diagnostic without credential values."""
    redacted = re.sub(
        r"(?i)(authorization\s*:\s*bearer\s+)([^\s,}\"']+)",
        r"\1[REDACTED]",
        body,
    )
    redacted = re.sub(
        (
            r"(?i)([\"']?(?:api[_ -]?key|authorization|bearer|token)"
            r"[\"']?\s*[:=]\s*[\"']?)([^\"'\s,}]+)"
        ),
        r"\1[REDACTED]",
        redacted,
    )
    return redacted


class GeminiRequestError(RuntimeError):
    """A provider error containing only a short, redacted diagnostic."""

    def __init__(self, status_code: int, body: str) -> None:
        self.status_code = status_code
        self.body = _redact_diagnostic(body)[:500]
        super().__init__(f"Gemini {status_code}")


def _openai_change_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "change_type": {"type": "string", "enum": list(ALLOWED_CHANGE_TYPES)},
            "fields": {
                "type": "object",
                "properties": {
                    name: {
                        "type": "integer" if name in {"amount_manwon", "td_fee"} else "string",
                        "description": _FIELD_DESCRIPTIONS[name],
                    }
                    for name in ALLOWED_FIELD_NAMES
                },
            },
            "confidence": {
                "type": "object",
                "properties": {name: {"type": "number"} for name in ALLOWED_FIELD_NAMES},
            },
        },
        "required": ["change_type", "fields", "confidence"],
    }


class OpenAIExtractionAdapter:
    """GPT adapter: same prompt and server-side validation as the Gemini adapter."""

    def __init__(self, api_key: str = "", model: str | None = None) -> None:
        # The shared client reads OPENAI_API_KEY/OPENAI_MODEL; arguments are kept
        # for backward compatibility with existing call sites.
        self.model = model
        self.fallback_reason: str | None = None

    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        from .llm_openai import chat_json

        value = chat_json(
            system="너는 방송 중계 일정 변경 요청을 구조화하는 입력 비서다. JSON만 답한다.",
            user=extraction_prompt(text, candidates),
            schema=_openai_change_schema(),
            schema_name="input_assistant_change",
            strict=False,
            max_tokens=1500,
        )
        return parse_structured_change(value).model_dump()


def provider_from_environment() -> str:
    """Return the configured provider, failing closed for typos."""
    provider = os.getenv("LLM_PROVIDER", "openai").strip().lower() or "openai"
    if provider not in {"gemini", "openai"}:
        raise ValueError("LLM_PROVIDER must be one of: gemini, openai")
    return provider


_FIELD_DESCRIPTIONS = {
    "target_event_id": "후보 일정 중 선택한 Google Calendar 일정 id",
    "person": "추가·삭제·교체할 외주 인원 이름",
    "amount_manwon": "외주 인건비의 만원 단위 정수",
    "role": "인원의 역할 또는 교체할 기존 인원",
    "td_name": "TD로 지정할 사람 이름",
    "td_fee": "TD 비용의 만원 단위 정수",
    "setup_date": "설치일 YYYY-MM-DD",
    "show_date": "공연일 YYYY-MM-DD",
    "equipment": "추가·변경할 장비 이름과 수량",
    "rental": "추가·변경할 렌탈 장비 이름과 수량",
    "vehicle": "차량 종류와 대수만(작업 지시문 금지)",
    "status_flag_action": "상태 플래그 동작 add 또는 remove",
    "status_flag": "제목에 적용할 승인된 상태 플래그",
    "memo": "일정 설명에 남길 메모 내용",
}

_GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "change_type": {
            "type": "STRING",
            "enum": list(ALLOWED_CHANGE_TYPES),
            "description": "허용된 변경 종류",
        },
        "fields": {
            "type": "OBJECT",
            "description": "변경할 일정 필드만 포함",
            "properties": {
                name: {
                    "type": "INTEGER" if name in {"amount_manwon", "td_fee"} else "STRING",
                    "description": _FIELD_DESCRIPTIONS[name],
                    **({"enum": ["add", "remove"]} if name == "status_flag_action" else {}),
                    **({"enum": list(STATUS_FLAGS)} if name == "status_flag" else {}),
                }
                for name in ALLOWED_FIELD_NAMES
            },
        },
        "confidence": {
            "type": "OBJECT",
            "properties": {
                name: {
                    "type": "NUMBER",
                    "description": f"{_FIELD_DESCRIPTIONS[name]}의 신뢰도(0~1)",
                }
                for name in ALLOWED_FIELD_NAMES
            },
        },
    },
    "required": ["change_type", "fields", "confidence"],
}


def _gemini_generate(
    payload: dict[str, Any], *, api_key: str, model: str, timeout: float | None = None
) -> dict[str, Any]:
    """Call Gemini using stdlib HTTP; this function is replaced by fakes in tests."""
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    request = url_request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        request_timeout = timeout or max(1.0, float(os.getenv("GEMINI_TIMEOUT_SECONDS", "15")))
        with url_request.urlopen(request, timeout=request_timeout) as response:
            value = json.loads(response.read().decode("utf-8"))
    except url_error.HTTPError as exc:
        body = exc.read(1024).decode("utf-8", errors="replace")
        raise GeminiRequestError(exc.code, body[:500]) from exc
    except (TimeoutError, url_error.URLError) as exc:
        raise GeminiRequestError(408, "Gemini request timed out") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini request failed") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Gemini returned an invalid response")
    return value


def _gemini_text(response: dict[str, Any]) -> str:
    try:
        parts = response["candidates"][0]["content"]["parts"]
        text = parts[0]["text"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Gemini response did not contain text") from exc
    if not isinstance(text, str):
        raise ValueError("Gemini response text was invalid")
    return text


def extraction_prompt(text: str, candidates: list[dict[str, Any]]) -> str:
    return f"""후보 일정: {candidates}
입력: {text}
SPEC 4·5장 규칙: person은 외주 인원, td_name은 TD 지정자, amount_manwon/td_fee는 만원 정수,
role은 역할, equipment/rental은 장비·렌탈, vehicle은 차량 종류·대수만, status_flag는 제목 플래그다.
문장형 지시문은 필드에 복사하지 말고 값만 추출한다. 후보가 하나면 target_event_id를 선택한다.
허용 fields: {", ".join(ALLOWED_FIELD_NAMES)}. 금액은 정수, vehicle은 종류·대수만 허용한다.
한국어 예시:
1. '윈터페스타에 소연 30만 원 추가해 줘' → person_add, person=소연, amount_manwon=30
2. '콘서트에서 선겸 삭제' → person_remove, person=선겸
3. '촬영 인원을 규에서 소연으로 교체' → person_replace, person=소연, role=규
4. '윈터페스타 TD를 성현으로 지정' → td_assign, td_name=성현
5. '공연 제목에 -취소예정 추가' → status_flag, status_flag_action=add, status_flag=-취소예정
6. '공연 제목의 -예정 삭제' → status_flag, status_flag_action=remove, status_flag=-예정
7. '카메라 장비 추가' → equipment, equipment=카메라
8. '1톤 차량 2대 준비' → vehicle, vehicle=1톤 2대
9. '베리베리 콘서트에서 예지(40)으로 바꿔줘' → person_amount_change, person=예지, amount_manwon=40
구조화 변경만 JSON으로 반환하세요."""


class GeminiAdapter:
    """Gemini text/audio adapter with server-side schema validation."""

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        fallback_model: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.model: str = model or os.getenv("GEMINI_MODEL") or "gemini-3.6-flash"
        self.fallback_model = (
            fallback_model
            or os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
            or "gemini-3.5-flash-lite"
        )
        self.fallback_reason: str | None = None

    def _generate(self, payload: dict[str, Any]) -> dict[str, Any]:
        last: GeminiRequestError | None = None
        primary_status: int | None = None
        # D-18 contract: one input attempt may run for at most 45 seconds.
        deadline = time.monotonic() + 45.0
        configured_timeout = max(1.0, float(os.getenv("GEMINI_TIMEOUT_SECONDS", "15")))

        def call(model: str) -> dict[str, Any]:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GeminiRequestError(408, "Gemini request timed out")
            kwargs: dict[str, Any] = {"api_key": self.api_key, "model": model}
            if "timeout" in inspect.signature(_gemini_generate).parameters:
                kwargs["timeout"] = min(configured_timeout, remaining)
            return _gemini_generate(payload, **kwargs)

        for delay in (0, 1, 3):
            if delay:
                time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
            try:
                return call(self.model)
            except (GeminiRequestError, TimeoutError) as exc:
                if isinstance(exc, TimeoutError):
                    exc = GeminiRequestError(408, "Gemini request timed out")
                last = exc
                primary_status = exc.status_code
                if exc.status_code not in {408, 429, 503}:
                    break
        if self.fallback_model:
            try:
                result = call(self.fallback_model)
                if primary_status is not None:
                    self.fallback_reason = f"Gemini {primary_status} 재시도 후 fallback 모델로 전환"
                return result
            except (GeminiRequestError, TimeoutError) as exc:
                if isinstance(exc, TimeoutError):
                    exc = GeminiRequestError(408, "Gemini request timed out")
                last = exc
                self.fallback_reason = (
                    f"Gemini {primary_status or exc.status_code} 재시도 후 fallback 모델 실패, "
                    "규칙 파서로 전환"
                )
        if last:
            raise last
        raise RuntimeError("Gemini request failed")

    @staticmethod
    def _payload(parts: list[dict[str, Any]], *, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "thinkingConfig": {"thinkingLevel": "minimal"},
            },
        }

    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        prompt = extraction_prompt(text, candidates)
        response = self._generate(self._payload([{"text": prompt}], schema=_GEMINI_RESPONSE_SCHEMA))
        value = decode_llm_json(_gemini_text(response))
        # The server, rather than the model, is authoritative for validation.
        return parse_structured_change(value).model_dump()

    def transcribe_and_extract(self, audio: bytes, *, filename: str) -> tuple[str, dict[str, Any]]:
        mime_type = mimetypes.guess_type(filename)[0] or "audio/webm"
        if filename.lower().endswith(".webm"):
            mime_type = "audio/webm"
        parts: list[dict[str, Any]] = [
            {
                "inlineData": {
                    "mimeType": mime_type,
                    "data": base64.b64encode(audio).decode("ascii"),
                }
            },
            {
                "text": (
                    "음성을 받아쓰고 위 SPEC 규칙에 따라 변경 추출을 JSON으로 반환하세요. "
                    "transcript와 change 필드를 포함하세요. "
                    "후보 id가 하나면 target_event_id를 선택하세요."
                )
            },
        ]
        schema = {
            "type": "OBJECT",
            "properties": {
                "transcript": {"type": "STRING"},
                "change": _GEMINI_RESPONSE_SCHEMA,
            },
            "required": ["transcript", "change"],
        }
        value = decode_llm_json(_gemini_text(self._generate(self._payload(parts, schema=schema))))
        transcript = value.get("transcript")
        change = value.get("change")
        if not isinstance(transcript, str) or not isinstance(change, dict):
            raise ValueError("Gemini audio response did not match the approved schema")
        return transcript, parse_structured_change(change).model_dump()


def parse_structured_change(value: dict[str, Any]) -> StructuredChange:
    try:
        value = dict(value)
        fields = dict(value.get("fields", {}))
        if "date" in fields and "show_date" not in fields:
            fields["show_date"] = fields.pop("date")
        value["fields"] = fields
        confidence = dict(value.get("confidence", {}))
        if "date" in confidence and "show_date" not in confidence:
            confidence["show_date"] = confidence.pop("date")
        value["confidence"] = confidence
        return StructuredChange.model_validate(value)
    except (ValidationError, ValueError) as exc:
        raise ValueError("structured input did not match the approved schema") from exc


def _event_date(event: dict[str, Any]) -> str:
    start = event.get("start", {})
    value = start.get("date", start.get("dateTime", "")) if isinstance(start, dict) else start
    return str(value)[:10]


def _event_end_date(event: dict[str, Any]) -> str:
    end = event.get("end", {})
    value = end.get("date", end.get("dateTime", "")) if isinstance(end, dict) else end
    return str(value)[:10] or _event_date(event)


def _requested_date(text: str) -> str | None:
    full = re.search(r"(20\d{2})[./-]?(\d{1,2})[./-](\d{1,2})", text)
    if full:
        return f"{full.group(1)}-{int(full.group(2)):02d}-{int(full.group(3)):02d}"
    short = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일?", text)
    if not short:
        short = re.search(r"(?<!\d)(\d{1,2})\s*/\s*(\d{1,2})(?!\d)", text)
    if short:
        return f"2026-{int(short.group(1)):02d}-{int(short.group(2)):02d}"
    return None


_GENERIC_TERMS = {
    "추가",
    "삭제",
    "교체",
    "변경",
    "스케줄",
    "스케줄에서",
    "작성해주고",
    "작성하고",
    "에서",
    "으로",
    "에게",
    "일정",
    "공연",
    "인원",
    "담당",
    "지정",
    "준비",
}


def _title_terms(text: str) -> list[str]:
    terms = re.findall(r"[가-힣A-Za-z][가-힣A-Za-z0-9-]{1,}", text)
    return [term for term in terms if term not in _GENERIC_TERMS and not re.search(r"\d", term)]


def candidate_events(
    events: list[dict[str, Any]], text: str, *, target_date: date | None
) -> CandidateResult:
    date_text = target_date.isoformat() if target_date else None
    dates = re.findall(r"(20\d{2})[./-]?(\d{1,2})[./-](\d{1,2})", text)
    if dates and date_text is None:
        year, month, day = dates[0]
        date_text = f"{year}-{int(month):02d}-{int(day):02d}"
    date_text = date_text or _requested_date(text)
    terms = _title_terms(text)
    title_matches = {
        term for term in terms if any(term in str(event.get("summary", "")) for event in events)
    }
    scored: list[tuple[int, dict[str, Any]]] = []
    for event in events:
        title = str(event.get("summary", ""))
        event_date = _event_date(event)
        if date_text and not (event_date <= date_text <= _event_end_date(event)):
            continue
        matching_terms = [term for term in title_matches if term in title]
        # Once the request contains a term found in an event title, use it
        # as a narrowing key rather than offering every event on that date.
        if title_matches and not matching_terms:
            continue
        score = (5 if date_text else 0) + len(matching_terms)
        if score:
            scored.append((score, event))
    scored.sort(key=lambda item: (-item[0], _event_date(item[1]), str(item[1].get("id", ""))))
    candidates = [event for _, event in scored]
    clear = bool(scored) and (len(scored) == 1 or scored[0][0] > scored[1][0])
    return CandidateResult(candidates, not clear)


def _rule_extract(text: str) -> dict[str, Any]:
    amount_targets = re.findall(r"(\d+)\s*(?:만\s*원?)?\s*으?로", text)
    amount_targets += re.findall(r"\((\d+)\)", text)
    amount_change = None
    if amount_targets and re.search(r"금액|말고|수정|바꿔|변경", text):
        # Select the person immediately associated with the requested amount.
        # A request may start with an event title (for example, "베리베리
        # 콘서트에서 예지(40)..."), so the first Korean token is not reliable.
        amount_person_patterns = (
            r"([가-힣]{2,4})\s+\d+\s*말고\s*\d+",
            r"([가-힣]{2,4})\s*금액\s*\d+",
            r"([가-힣]{2,4})\s*\(\d+\)",
            r"([가-힣]{2,4})\s+\d+\s*(?:만\s*원?)?",
        )
        for pattern in amount_person_patterns:
            matches = list(re.finditer(pattern, text))
            if matches:
                amount_change = matches[-1]
                break
    camera_component = re.search(r"(EFP|짐벌|셀프캠|cam|보조)\s*(\d+)\s*(?:대)?", text, re.I)
    if amount_change:
        change_type = "person_amount_change"
    elif camera_component and ("대" in text or "카메라" in text or "캠" in text):
        change_type = "equipment"
    elif "교체" in text:
        change_type = "person_replace"
    elif "삭제" in text or "제거" in text:
        change_type = "person_remove"
    elif "장비" in text or "렌탈" in text or "차량" in text:
        change_type = "equipment" if "장비" in text else ("rental" if "렌탈" in text else "vehicle")
    elif (
        "날짜" in text and not any(token in text for token in ("추가", "삭제", "제거", "교체"))
    ) or (
        re.search(r"20\d{2}[./-]?\d{1,2}[./-]?\d{1,2}", text)
        and not any(token in text for token in ("추가", "삭제", "제거", "교체"))
    ):
        change_type = "date"
    elif "취소" in text or "예정" in text:
        change_type = "status_flag"
    elif "메모" in text or "비고" in text:
        change_type = "memo"
    else:
        change_type = "person_add" if "추가" in text else "memo"
    amount = re.search(r"(\d+)\s*만(?:원)?", text)
    ignored_names = {
        "추가",
        "삭제",
        "제거",
        "교체",
        "변경",
        "날짜",
        "만원",
        "예정",
        "취소",
        "메모",
        "비고",
    }
    names = [name for name in re.findall(r"[가-힣]{2,4}", text) if name not in ignored_names]
    fields: dict[str, Any] = {}
    if names:
        fields["person"] = amount_change.group(1) if amount_change else names[-1]
    if change_type == "equipment" and camera_component:
        fields["equipment"] = f"{camera_component.group(1)} {camera_component.group(2)}"
        fields.pop("person", None)
    if amount_change:
        fields["amount_manwon"] = int(amount_targets[-1])
    elif amount:
        fields["amount_manwon"] = int(amount.group(1))
    date_match = re.search(r"(20\d{2}[./-]?\d{1,2}[./-]?\d{1,2})", text)
    if date_match:
        # Keep the legacy rule-parser diagnostic key; server validation maps it
        # to the Gemini-approved show_date field before accepting the change.
        fields["date"] = date_match.group(1).replace(".", "-").replace("/", "-")
    if change_type == "memo":
        fields["memo"] = text
    if change_type == "status_flag":
        fields["status_flag"] = next((flag for flag in STATUS_FLAGS if flag in text), "-예정")
        fields["status_flag_action"] = "remove" if "삭제" in text or "제거" in text else "add"
    confidence = {key: 0.82 for key in fields}
    if change_type == "memo":
        confidence["memo"] = 0.55
    return {"change_type": change_type, "fields": fields, "confidence": confidence}


def _camera_total(description: str) -> int:
    """Sum each explicit camera component, including included/duplicate notation."""
    total = 0
    patterns = (
        r"\bEFP\s*(\d+)",
        r"짐벌\s*(\d+)(?!\s*포함)",
        r"셀프캠\s*(\d+)",
        r"\bcam\s*(\d+)",
        r"보조\s*(\d+)",
    )
    for pattern in patterns:
        total += sum(int(value) for value in re.findall(pattern, description, re.IGNORECASE))
    return total


def _requested_camera_count(text: str) -> int | None:
    match = re.search(r"(?:카메라|캠)\s*(\d+)\s*대?", text)
    return int(match.group(1)) if match else None


def _person_token(person: Any, amount: Any = None) -> str:
    return f"{person}({amount})" if amount not in (None, "") else str(person)


def _append_preserving(value: str, token: str) -> str:
    if token in value:
        return value
    return f"{value},{token}" if value else token


def _remove_person(value: str, person: Any) -> str:
    pattern = re.compile(
        rf"(?<![\w가-힣])(?:\(TD\))?{re.escape(str(person))}"
        rf"(?:\([^,)]*\))?(?:,|$)"
    )
    return pattern.sub(lambda match: "" if match.group(0).endswith(",") else "", value).strip(",")


def _apply_change(before: dict[str, Any], change: StructuredChange, text: str) -> dict[str, Any]:
    """Apply a narrow edit while retaining every untouched source character."""
    after = dict(before)
    fields = change.fields
    person = fields.get("person")
    amount = fields.get("amount_manwon")
    if change.change_type == "person_add" and person:
        after["location"] = _append_preserving(
            str(before.get("location", "")), _person_token(person, amount)
        )
    elif change.change_type == "person_amount_change" and person and amount is not None:
        location = str(before.get("location", ""))
        pattern = re.compile(
            rf"(?P<prefix>(?:\(TD\))?{re.escape(str(person))})"
            rf"\((?P<amount>[^)]*)\)"
        )
        after["location"] = pattern.sub(
            lambda match: f"{match.group('prefix')}({amount})", location
        )
    elif change.change_type == "person_remove" and person:
        after["location"] = _remove_person(str(before.get("location", "")), person)
    elif change.change_type == "person_replace" and person:
        old = fields.get("memo") or fields.get("role")
        location = (
            _remove_person(str(before.get("location", "")), old)
            if old
            else str(before.get("location", ""))
        )
        after["location"] = _append_preserving(location, _person_token(person, amount))
    elif change.change_type == "td_assign" and fields.get("td_name"):
        after["location"] = _append_preserving(
            str(before.get("location", "")), f"(TD){fields['td_name']}"
        )
    elif change.change_type in {"equipment", "rental", "vehicle"}:
        label = fields.get(change.change_type) or fields.get("role") or text
        camera_edit = re.match(r"(EFP|짐벌|셀프캠|cam|보조)\s+(\d+)$", str(label), re.I)
        if change.change_type == "equipment" and camera_edit:
            description = str(before.get("description", ""))
            after["description"] = re.sub(
                rf"\b{re.escape(camera_edit.group(1))}\s*\d+",
                f"{camera_edit.group(1)} {camera_edit.group(2)}",
                description,
                count=1,
                flags=re.IGNORECASE,
            )
            return after
        line = f"{change.change_type}: {label}"
        description = str(before.get("description", ""))
        after["description"] = (
            description if line in description else f"{description}\n{line}".strip()
        )
    elif change.change_type == "memo":
        memo = str(fields.get("memo", text))
        description = str(before.get("description", ""))
        line = f"메모: {memo}"
        after["description"] = (
            description if line in description else f"{description}\n{line}".strip()
        )
    elif change.change_type == "status_flag":
        flag = str(fields.get("status_flag", ""))
        title = str(before.get("summary", ""))
        if fields.get("status_flag_action") == "remove":
            after["summary"] = title.replace(flag, "")
        elif flag and flag not in title:
            after["summary"] = f"{title}{flag}"
    elif change.change_type == "date":
        new_date = fields.get("show_date") or fields.get("setup_date")
        if new_date:
            start = dict(before.get("start", {})) if isinstance(before.get("start"), dict) else {}
            if "date" in start:
                start["date"] = new_date
            elif "dateTime" in start:
                start["dateTime"] = re.sub(r"^\d{4}-\d{2}-\d{2}", str(new_date), start["dateTime"])
            after["start"] = start
    return after


class InputAssistant:
    def __init__(
        self, *, openai_key: str | None = None, extractor: ExtractionAdapter | None = None
    ) -> None:
        self.openai_key = openai_key if openai_key is not None else os.getenv("OPENAI_API_KEY", "")
        self.extractor = extractor

    def preview(
        self,
        events: list[dict[str, Any]],
        text: str,
        *,
        target_date: date | None = None,
        selected_event_id: str | None = None,
    ) -> dict[str, Any]:
        candidates = candidate_events(events, text, target_date=target_date)
        if selected_event_id:
            selected = [
                event
                for event in candidates.candidates
                if str(event.get("id")) == selected_event_id
            ]
            candidates = CandidateResult(
                selected,
                not bool(selected),
            )
        extracted: StructuredChange | None = None
        if candidates.selection_required and candidates.candidates and self.extractor is not None:
            try:
                extracted = parse_structured_change(
                    self.extractor.extract(text, candidates.candidates)
                )
                target = extracted.fields.get("target_event_id")
                if target and any(
                    str(event.get("id")) == str(target) for event in candidates.candidates
                ):
                    candidates = CandidateResult(
                        [
                            event
                            for event in candidates.candidates
                            if str(event.get("id")) == str(target)
                        ],
                        False,
                    )
            except (ValueError, RuntimeError):
                extracted = None
        if candidates.selection_required or not candidates.candidates:
            return {
                "status": "candidate_selection_required",
                "candidates": candidates.candidates,
                "selection_required": True,
                "calendar_writeback": False,
                "approval_status": "pending",
            }
        # The injected adapter is authoritative in tests and in configured
        # provider paths; the key is only needed by the API boundary to decide
        # whether an adapter should be constructed.
        fallback = self.extractor is None
        if extracted is not None:
            change = extracted
        elif self.extractor is not None:
            raw = self.extractor.extract(text, candidates.candidates)
            try:
                change = parse_structured_change(raw)
            except ValueError:
                fallback = True
                change = parse_structured_change(_rule_extract(text))
        else:
            raw = _rule_extract(text)
            change = parse_structured_change(raw)
        event = candidates.candidates[0]
        if "target_event_id" not in change.fields:
            change.fields["target_event_id"] = str(event.get("id", ""))
        before = {
            key: event.get(key, "")
            for key in ("summary", "location", "description", "start", "end")
        }
        after = _apply_change(before, change, text)
        camera_total = _camera_total(str(before.get("description", "")))
        requested_camera = _requested_camera_count(text)
        camera_check: str | None = None
        if camera_total:
            if requested_camera is None or requested_camera == camera_total:
                camera_check = "확인됨"
            else:
                camera_check = (
                    f"총 카메라 수 불일치(원문 {camera_total}, "
                    f"입력 {requested_camera}): 구성 확인 필요"
                )
            if requested_camera is not None:
                after = dict(before)
        amount_person = change.fields.get("person")
        person_missing = False
        if (
            change.change_type == "person_amount_change"
            and amount_person
            and not re.search(
                rf"(?:^|[.\-,])(?:\(TD\))?{re.escape(str(amount_person))}\([^)]*\)",
                str(before.get("location", "")),
            )
        ):
            person_missing = True
            after = dict(before)
        selected_id = change.fields.get("target_event_id")
        if selected_id and str(selected_id) != str(event.get("id")):
            return {
                "status": "candidate_selection_required",
                "candidates": candidates.candidates,
                "selection_required": True,
                "calendar_writeback": False,
                "approval_status": "pending",
            }
        camera_mismatch = bool(camera_check and camera_check != "확인됨")
        no_change = after == before and not person_missing and not camera_mismatch
        requires_confirmation = person_missing or camera_mismatch or bool(change.needs_confirmation)
        status = (
            "no_change"
            if no_change
            else "needs_confirmation"
            if person_missing or camera_mismatch
            else "preview"
        )
        result = {
            "status": status,
            "event": event,
            "candidates": candidates.candidates,
            "selection_required": False,
            "transcript": text,
            "fallback": fallback,
            "fallback_reason": getattr(self, "fallback_reason", None),
            "change": {**change.model_dump(), "needs_confirmation": change.needs_confirmation},
            "before": before,
            "after": after,
            "calendar_writeback": False,
            "approval_status": (
                "no_change"
                if no_change
                else "needs_confirmation"
                if requires_confirmation
                else "pending"
            ),
            "approval_enabled": (
                not no_change and status == "preview" and not change.needs_confirmation
            ),
        }
        if camera_total:
            result.update({"total_camera_count": camera_total, "camera_check": camera_check})
        if camera_check and camera_check != "확인됨":
            result["confirmation_reason"] = camera_check
        if person_missing:
            result["confirmation_reason"] = "해당 인물 없음, 추가할까요?"
        return result


def safe_log_payload(result: dict[str, Any], *, approved: bool = False) -> dict[str, Any]:
    return {
        "transcript": str(result.get("transcript", ""))[:2000],
        "extraction": result.get("change", {}),
        "confidence": result.get("change", {}).get("confidence", {}),
        "candidate_selection": result.get("selection_required", False),
        "approved": approved,
    }


def decode_llm_json(content: str) -> dict[str, Any]:
    try:
        value = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError("model output was not JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("model output must be a JSON object")
    return value
