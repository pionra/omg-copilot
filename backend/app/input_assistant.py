"""Approval-gated text and voice input assistant.

The deterministic parser is intentionally usable without an OpenAI key. OpenAI
adapters are injected by the API boundary so tests never make network calls.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol
from urllib import error as url_error
from urllib import request as url_request

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class StructuredChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_type: str = Field(
        pattern=r"^(person_add|person_remove|person_replace|date|equipment|rental|vehicle|status|memo)$"
    )
    fields: dict[str, Any] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)

    @property
    def needs_confirmation(self) -> list[str]:
        return [name for name, value in self.confidence.items() if value < 0.7]


@dataclass(frozen=True)
class CandidateResult:
    candidates: list[dict[str, Any]]
    selection_required: bool


class ExtractionAdapter(Protocol):
    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]: ...


class SpeechAdapter(Protocol):
    def transcribe(self, audio: bytes, *, filename: str, model: str) -> str: ...


class OpenAIExtractionAdapter:
    """Small server-side adapter using strict structured JSON output."""

    def __init__(self, api_key: str, model: str) -> None:
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key)
        self.model = model

    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": f"후보 일정: {candidates}\n입력: {text}"}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "input_assistant_change",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "change_type": {"type": "string"},
                            "fields": {"type": "object"},
                            "confidence": {
                                "type": "object",
                                "additionalProperties": {"type": "number"},
                            },
                        },
                        "required": ["change_type", "fields", "confidence"],
                        "additionalProperties": False,
                    },
                },
            },
        )
        content = response.choices[0].message.content or "{}"
        return parse_structured_change(decode_llm_json(content)).model_dump()


def provider_from_environment() -> str:
    """Return the configured provider, failing closed for typos."""
    provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower() or "gemini"
    if provider not in {"gemini", "openai"}:
        raise ValueError("LLM_PROVIDER must be one of: gemini, openai")
    return provider


_GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "change_type": {"type": "STRING"},
        "fields": {"type": "OBJECT"},
        "confidence": {"type": "OBJECT", "additionalProperties": {"type": "NUMBER"}},
    },
    "required": ["change_type", "fields", "confidence"],
}


def _gemini_generate(payload: dict[str, Any], *, api_key: str, model: str) -> dict[str, Any]:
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
        with url_request.urlopen(request, timeout=30) as response:
            value = json.loads(response.read().decode("utf-8"))
    except (OSError, url_error.URLError, json.JSONDecodeError) as exc:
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


class GeminiAdapter:
    """Gemini text/audio adapter with server-side schema validation."""

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    @staticmethod
    def _payload(parts: list[dict[str, Any]], *, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }

    def extract(self, text: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        prompt = f"후보 일정: {candidates}\n입력: {text}\n구조화 변경만 JSON으로 반환하세요."
        response = _gemini_generate(
            self._payload([{"text": prompt}], schema=_GEMINI_RESPONSE_SCHEMA),
            api_key=self.api_key,
            model=self.model,
        )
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
                    "음성을 받아쓰고 변경 추출을 JSON으로 반환하세요: "
                    "transcript와 change 필드를 포함하세요."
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
        value = decode_llm_json(
            _gemini_text(
                _gemini_generate(
                    self._payload(parts, schema=schema),
                    api_key=self.api_key,
                    model=self.model,
                )
            )
        )
        transcript = value.get("transcript")
        change = value.get("change")
        if not isinstance(transcript, str) or not isinstance(change, dict):
            raise ValueError("Gemini audio response did not match the approved schema")
        return transcript, parse_structured_change(change).model_dump()


def parse_structured_change(value: dict[str, Any]) -> StructuredChange:
    try:
        return StructuredChange.model_validate(value)
    except ValidationError as exc:
        raise ValueError("structured input did not match the approved schema") from exc


def _event_date(event: dict[str, Any]) -> str:
    start = event.get("start", {})
    value = start.get("date", start.get("dateTime", "")) if isinstance(start, dict) else start
    return str(value)[:10]


def candidate_events(
    events: list[dict[str, Any]], text: str, *, target_date: date | None
) -> CandidateResult:
    date_text = target_date.isoformat() if target_date else None
    dates = re.findall(r"(20\d{2})[./-]?(\d{1,2})[./-](\d{1,2})", text)
    if dates and date_text is None:
        year, month, day = dates[0]
        date_text = f"{year}-{int(month):02d}-{int(day):02d}"
    terms = [
        term
        for term in re.findall(r"[가-힣A-Za-z0-9]{2,}", text)
        if term not in {"추가", "삭제", "교체", "변경"}
    ]
    scored: list[tuple[int, dict[str, Any]]] = []
    for event in events:
        title = str(event.get("summary", ""))
        event_date = _event_date(event)
        if date_text and event_date != date_text:
            continue
        score = (3 if date_text else 0) + sum(term in title for term in terms)
        if score:
            scored.append((score, event))
    scored.sort(key=lambda item: (-item[0], _event_date(item[1]), str(item[1].get("id", ""))))
    candidates = [event for _, event in scored]
    return CandidateResult(candidates, len(candidates) != 1)


def _rule_extract(text: str) -> dict[str, Any]:
    if "교체" in text:
        change_type = "person_replace"
    elif "삭제" in text or "제거" in text:
        change_type = "person_remove"
    elif "장비" in text or "렌탈" in text or "차량" in text:
        change_type = "equipment" if "장비" in text else ("rental" if "렌탈" in text else "vehicle")
    elif (
        "날짜" in text
        and not any(token in text for token in ("추가", "삭제", "제거", "교체"))
    ) or (
        re.search(r"20\d{2}[./-]?\d{1,2}[./-]?\d{1,2}", text)
        and not any(token in text for token in ("추가", "삭제", "제거", "교체"))
    ):
        change_type = "date"
    elif "취소" in text or "예정" in text:
        change_type = "status"
    elif "메모" in text or "비고" in text:
        change_type = "memo"
    else:
        change_type = "person_add" if "추가" in text else "memo"
    amount = re.search(r"(\d+)\s*만(?:원)?", text)
    ignored_names = {
        "추가", "삭제", "제거", "교체", "변경", "날짜", "만원",
        "예정", "취소", "메모", "비고",
    }
    names = [
        name
        for name in re.findall(r"[가-힣]{2,4}", text)
        if name not in ignored_names
    ]
    fields: dict[str, Any] = {"text": text}
    if names:
        fields["person"] = names[-1]
    if amount:
        fields["amount_manwon"] = int(amount.group(1))
    date_match = re.search(r"(20\d{2}[./-]?\d{1,2}[./-]?\d{1,2})", text)
    if date_match:
        fields["date"] = date_match.group(1).replace(".", "-").replace("/", "-")
    confidence = {key: 0.82 for key in fields if key != "text"}
    if change_type == "memo":
        confidence["text"] = 0.55
    return {"change_type": change_type, "fields": fields, "confidence": confidence}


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
            candidates = CandidateResult(
                [
                    event
                    for event in candidates.candidates
                    if str(event.get("id")) == selected_event_id
                ],
                False,
            )
        if candidates.selection_required:
            return {
                "status": "candidate_selection_required",
                "candidates": candidates.candidates,
                "selection_required": True,
                "calendar_writeback": False,
                "approval_status": "pending",
            }
        fallback = not bool(self.openai_key) or self.extractor is None
        if self.extractor is not None:
            raw = self.extractor.extract(text, candidates.candidates)
        else:
            raw = _rule_extract(text)
        try:
            change = parse_structured_change(raw)
        except ValueError:
            fallback = True
            change = parse_structured_change(_rule_extract(text))
        event = candidates.candidates[0]
        before = {key: event.get(key, "") for key in ("summary", "location", "description")}
        after = dict(before)
        if change.change_type.startswith("person") and change.fields.get("person"):
            after["location"] = (
                f"{change.fields['person']}({change.fields.get('amount_manwon', '')})"
            )
        elif change.change_type == "memo":
            after["description"] = (
                f"{before['description']}\n메모: {change.fields.get('text', text)}".strip()
            )
        return {
            "status": "preview",
            "event": event,
            "candidates": candidates.candidates,
            "selection_required": False,
            "transcript": text,
            "fallback": fallback,
            "change": {**change.model_dump(), "needs_confirmation": change.needs_confirmation},
            "before": before,
            "after": after,
            "calendar_writeback": False,
            "approval_status": "pending",
        }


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
