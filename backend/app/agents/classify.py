# ruff: noqa: E501
"""Classification agent (정형화 에이전트).

GPT reads the free-form calendar text and proposes each field with the exact
source phrase (evidence) and its own confidence.  Code then:

* drops any value whose evidence is not literally present in the original,
* calculates every total (camera count, unmanned cameras) itself,
* falls back to deterministic rules when no key is configured or the call fails.

People and money in the location field stay with the golden-tested rule parser
(``CalendarParser``); the LLM never produces amounts that reach settlement.
"""

from __future__ import annotations

import copy
import html
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable

from ..parser import CalendarParser

log = logging.getLogger(__name__)

PROMPT_VERSION = "gpt-classify-v1"

# field name -> kind
FIELDS: dict[str, str] = {
    "venue": "str",
    "setup_dates": "dates",
    "setup_people": "strs",
    "rehearsal_dates": "dates",
    "rehearsal_people": "strs",
    "show_dates": "dates",
    "show_day_people": "strs",
    "camera_items": "cameras",
    "camera_operators": "int",
    "gimbal_operators": "int",
    "assistants": "int",
    "dolly": "int",
    "lenses": "strs",
    "models": "strs",
    "vehicles": "strs",
    "rental": "strs",
    "own_gear": "strs",
    "recording": "bool",
    "quote_manwon": "int",
    "vat_manwon": "int",
    "travel": "strs",
}

FIELD_LABELS: dict[str, str] = {
    "venue": "장소",
    "setup_dates": "세팅일",
    "setup_people": "세팅 인원",
    "rehearsal_dates": "리허설일",
    "rehearsal_people": "리허설 인원",
    "show_dates": "공연일",
    "show_day_people": "공연일별 내부 인원",
    "camera_items": "카메라 장비",
    "camera_operators": "카메라맨 수",
    "gimbal_operators": "짐벌 운용 인원",
    "assistants": "보조 인력",
    "dolly": "달리",
    "lenses": "렌즈",
    "models": "장비 모델",
    "vehicles": "차량",
    "rental": "렌탈",
    "own_gear": "자사 장비",
    "recording": "녹화(올빠라)",
    "quote_manwon": "견적(만원)",
    "vat_manwon": "부가세(만원)",
    "travel": "출국·귀국",
}

RENTAL_MODELS = {"1700", "이케"}
OWN_MODELS = {"1400", "8375"}
KNOWN_MODELS = RENTAL_MODELS | OWN_MODELS

LLM = Callable[[dict[str, Any]], dict[str, Any]]


# --------------------------------------------------------------------------- text


def clean_text(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.strip() == "This is an event reminder":
        return ""
    text = re.sub(r"<\s*br\s*/?>|</\s*p\s*>|</\s*div\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).replace(" ", " ")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _event_day(raw: dict[str, Any], key: str) -> date | None:
    value = raw.get(key)
    if isinstance(value, dict):
        value = value.get("date") or value.get("dateTime")
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def event_span(raw: dict[str, Any]) -> tuple[date | None, date | None]:
    start = _event_day(raw, "start")
    end = _event_day(raw, "end")
    if start and end and isinstance(raw.get("end"), dict) and "date" in raw["end"] and end > start:
        end = end - timedelta(days=1)  # Calendar all-day end is exclusive
    return start, end or start


def _resolve_day(day: int, start: date | None, month: int | None = None) -> str | None:
    if start is None:
        return None
    year = start.year
    month = month or start.month
    # "28일" written on an event starting 12/30 belongs to the next month only
    # when the day is far before the start; settings are usually 1~3 days before.
    if month == start.month and day < start.day - 10:
        month += 1
        if month == 13:
            month, year = 1, year + 1
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


# --------------------------------------------------------------------------- rules


def _item(value: Any, evidence: str, confidence: float, source: str) -> dict[str, Any]:
    return {"value": value, "evidence": evidence, "confidence": confidence, "source": source}


def _empty(kind: str) -> Any:
    return [] if kind in {"dates", "strs", "cameras"} else (False if kind == "bool" else None)


def _day_ranges(line: str, start: date | None) -> list[str]:
    days: list[str] = []
    for match in re.finditer(
        r"(?:(\d{1,2})\s*[/월]\s*)?(\d{1,2})\s*(?:일)?\s*(?:[-~]\s*(\d{1,2})\s*일?)?", line
    ):
        if not match.group(2):
            continue
        month = int(match.group(1)) if match.group(1) else None
        first = int(match.group(2))
        last = int(match.group(3)) if match.group(3) else first
        if not 1 <= first <= 31 or not 1 <= last <= 31 or last < first or last - first > 14:
            continue
        for day in range(first, last + 1):
            resolved = _resolve_day(day, start, month)
            if resolved:
                days.append(resolved)
        break
    return days


def _names(text: str) -> list[str]:
    return [
        name
        for name in re.split(r"[,.·/\s]+", re.sub(r"\([^)]*\)", "", text))
        if re.fullmatch(r"[가-힣A-Za-z]{1,6}", name)
        and name not in {"세팅", "리허설", "공연", "셋업", "최소인원", "팀"}
    ]


def rule_fields(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Deterministic extraction used when GPT is not configured or fails."""
    text = clean_text(raw.get("description"))
    start, _end = event_span(raw)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    out: dict[str, dict[str, Any]] = {
        name: _item(_empty(kind), "", 0.0, "rules") for name, kind in FIELDS.items()
    }

    keywords = re.compile(
        r"EFP|cam|공연|세팅|셋업|리허설|출국|귀국|입국|장비|렌탈|견적|짐벌|대포|노말|올빠라|"
        r"테라덱|탈리|차량|확인중|야놀자|싱글|^\s*-",
        re.I,
    )
    for line in lines:
        if keywords.search(line) or re.fullmatch(r"[\d+\s]+", line):
            continue
        if re.search(r"\d+\s*일", line):
            continue
        out["venue"] = _item(line, line, 0.75 if line == lines[0] else 0.6, "rules")
        break
    else:
        # "올림픽홀10일 세팅 …" — a venue glued to a date line.
        for line in lines:
            match = re.match(r"([가-힣A-Za-z][가-힣A-Za-z\s]{1,20}?)(?=\d{1,2}\s*일)", line)
            if match and not keywords.search(match.group(1)):
                out["venue"] = _item(match.group(1).strip(), match.group(1), 0.6, "rules")
                break

    for line in lines:
        if re.search(r"세팅|셋업|설치", line) and not out["setup_dates"]["value"]:
            days = _day_ranges(line, start)
            if days:
                out["setup_dates"] = _item(days, line, 0.8, "rules")
                tail = re.split(r"[-:：]", line, maxsplit=1)
                if len(tail) == 2:
                    out["setup_people"] = _item(_names(tail[1]), line, 0.7, "rules")
                if "리허설" in line:
                    out["rehearsal_dates"] = _item(days, line, 0.8, "rules")
        elif "리허설" in line and not out["rehearsal_dates"]["value"]:
            days = _day_ranges(line, start)
            if days:
                out["rehearsal_dates"] = _item(days, line, 0.8, "rules")
        if "공연" in line:
            days = _day_ranges(line, start)
            if days:
                previous = out["show_dates"]["value"] or []
                evidence = out["show_dates"]["evidence"]
                merged = sorted(set(previous) | set(days))
                out["show_dates"] = _item(
                    merged, f"{evidence}\n{line}".strip() if evidence else line, 0.8, "rules"
                )

    camera_line = next((line for line in lines if re.search(r"EFP\s*\d", line, re.I)), "")
    if camera_line:
        head = re.split(r"\(", camera_line, maxsplit=1)[0]
        items = []
        for name, pattern in (
            ("EFP", r"EFP\s*(\d+)"),
            ("짐벌", r"짐벌\s*(\d+)"),
            ("셀프캠", r"셀프캠\s*(\d+)"),
            ("거치", r"거치\s*(\d+)"),
            ("PTZ", r"PTZ\s*(\d+)"),
        ):
            match = re.search(pattern, head, re.I)
            if match and int(match.group(1)) > 0:
                items.append({"name": name, "count": int(match.group(1))})
        if items:
            out["camera_items"] = _item(items, head.strip(), 0.8, "rules")
        tokens: list[str] = []
        lens: list[str] = []
        rental: list[str] = []
        equipment_lines = [camera_line] + [
            line for line in lines if line != camera_line and re.search(r"cam\s*\d|보조", line, re.I)
        ]
        for inside in (
            part
            for line in equipment_lines
            for part in re.findall(r"\(([^)]*)\)", line)
            if "포함" not in part
        ):
            main, *after = inside.split("-", 1)
            tokens += [token.strip() for token in main.split("+") if token.strip()]
            if after:
                lens += [f"{n}배" for n in re.findall(r"(\d+)", after[0])]
            for vendor in re.findall(r"(신동아\s*\d*\s*대?)", inside):
                rental.append(vendor.strip())
        lens += [f"{n}배" for n in re.findall(r"(\d+)\s*배", camera_line) if f"{n}배" not in lens]
        models = [t for t in tokens if t in KNOWN_MODELS or t.startswith("이케")]
        vehicles = [t for t in tokens if re.fullmatch(r"\d{4}", t) and t not in KNOWN_MODELS]
        rental += [t for t in models if t in RENTAL_MODELS or t.startswith("이케")]
        source_line = "\n".join(equipment_lines)
        if models:
            out["models"] = _item(models, source_line, 0.75, "rules")
        if vehicles:
            out["vehicles"] = _item(vehicles, source_line, 0.75, "rules")
        if lens:
            out["lenses"] = _item(lens, source_line, 0.75, "rules")
        if rental:
            out["rental"] = _item(rental, source_line, 0.75, "rules")
    for line in lines:
        if re.search(r"대포|노말|와이드", line) and "신동아" not in line:
            found = re.findall(r"(대포|노말|와이드)\s*(\d+)", line)
            extra = [f"{name}{count}" for name, count in found]
            extra += [f"{n}배" for n in re.findall(r"(\d+)\s*배", line)]
            merged = list(dict.fromkeys([*(out["lenses"]["value"] or []), *extra]))
            if merged:
                out["lenses"] = _item(merged, line, 0.75, "rules")
        if re.search(r"차량", line) and not out["vehicles"]["value"]:
            numbers = re.findall(r"\b(\d{3,4})\b", line)
            if numbers:
                out["vehicles"] = _item(numbers, line, 0.75, "rules")
        if re.search(r"렌탈", line) and not out["rental"]["value"]:
            out["rental"] = _item([line], line, 0.6, "rules")
        if "(OMG)" in line or "자사" in line:
            gear = [g.strip() for g in re.split(r"\+", line.replace("(OMG)", "").lstrip("- "))]
            out["own_gear"] = _item([g for g in gear if g], line, 0.75, "rules")
        if "올빠라" in line:
            out["recording"] = _item(True, line, 0.8, "rules")
        if re.search(r"출국|귀국|입국", line):
            previous = out["travel"]["value"] or []
            out["travel"] = _item([*previous, line], line, 0.8, "rules")

    cam = re.search(r"cam\s*(\d+)", text, re.I)
    if cam:
        out["camera_operators"] = _item(int(cam.group(1)), cam.group(0), 0.8, "rules")
    gimbal = re.search(r"짐벌\s*(\d+)\s*포함", text)
    if gimbal:
        out["gimbal_operators"] = _item(int(gimbal.group(1)), gimbal.group(0), 0.8, "rules")
    assistant = re.search(r"보조\s*(\d+)", text)
    if assistant:
        out["assistants"] = _item(int(assistant.group(1)), assistant.group(0), 0.8, "rules")
    dolly = re.search(r"달리\s*(\d+)", text)
    if dolly:
        out["dolly"] = _item(int(dolly.group(1)), dolly.group(0), 0.8, "rules")

    for line in reversed(lines):
        match = re.fullmatch(r"(?:견적\s*)?(\d{2,5})(?:\s*\+\s*(\d{1,4}))?", line)
        if match:
            out["quote_manwon"] = _item(int(match.group(1)), line, 0.8, "rules")
            if match.group(2):
                out["vat_manwon"] = _item(int(match.group(2)), line, 0.8, "rules")
            break
    return out


# --------------------------------------------------------------------------- GPT

SYSTEM_PROMPT = """너는 방송 중계 회사 OMG의 구글 캘린더 일정을 정형화하는 분류 에이전트다.
일정 원문(제목·위치·설명)을 읽고 지정된 필드를 JSON으로만 답한다.

[규칙 — 회사 캘린더 표기법]
- 설명 첫 줄의 장소명이 장소(venue)다(예: 블루스퀘어, KBS아레나, 올림픽홀, 코엑스 D홀). 위치 칸은 사람 목록이므로 장소가 아니다.
- "2일 세팅 리허설 : 상훈 경준" = 세팅일과 리허설일이 같은 날, 뒤의 이름은 세팅 인원.
- "17일 세팅 리허설 -쌍,이서,규" 처럼 하이픈·콜론 뒤 이름은 그 단계 인원이다.
- "3-4일 공연" = 공연일 3일과 4일(모든 날짜를 나열). "10일 공연 경준" = 그날 내부 인원 경준(show_day_people).
- 날짜의 월·연도는 일정 시작일 기준. 세팅은 보통 공연 1~2일 전이므로 시작일 전날일 수 있다.
- 첫 장비 줄의 숫자 = 카메라 장비 대수. "EFP 4+짐벌1+셀프캠2" → camera_items [EFP 4, 짐벌 1, 셀프캠 2]. "EFP2" → [EFP 2].
- 괄호 안은 모델·차량·렌즈·렌탈: 1400·8375 = 자사 카메라 모델, 1700·이케 = EFP 업체에서 대여하는 모델(rental에도 넣는다), 4자리 숫자 중 모델이 아닌 것(4414, 3131)은 차량 번호, "-60+55배"처럼 하이픈 뒤는 렌즈 배율, "신동아 1대-와이드" = 신동아에서 1대 렌탈(와이드).
- "camN" = 카메라맨 N명(장비 대수가 아님). "cam4(짐벌1포함)" → camera_operators 4, gimbal_operators 1. "보조 1" = assistants 1. "달리 1" = dolly 1. "+TD" = TD 포함(인원 수에 넣지 않음).
- "(OMG)"가 붙은 장비는 자사 장비(own_gear). "올빠라" = 전체 카메라 녹화(recording=true).
- 설명 마지막 줄 숫자 = 견적(만원). "3000+300" = 견적 3000, 부가세 300.
- 출국·귀국·항공편 줄은 travel에 원문 그대로 넣는다.
- 원문에 없는 값은 만들지 말고 null 또는 빈 목록으로 둔다. 금액 합계나 대수 합계를 계산하지 않는다.

[근거·신뢰도]
- evidence에는 그 값을 읽은 원문 구절을 글자 그대로(띄어쓰기 포함) 짧게 복사한다. 원문에 없는 문장은 쓰지 않는다. 값이 없으면 "".
- confidence는 0~1. 표기가 규칙과 정확히 맞으면 0.9 이상, 해석이 필요한 경우 0.6~0.8, 추측이면 0.5 이하.
- 날짜는 YYYY-MM-DD로 답한다.

[예시 1] 제목 "산들콘서트-추(EFP)", 시작 2026-10-02 ~ 종료 2026-10-04,
위치 "상훈(TD)-희관(60),박성준(60)-경준", 설명 "블루스퀘어\\n2일 세팅 리허설 : 상훈 경준\\n3-4일 공연\\n\\n EFP2 (4414+1700)\\ncam2+TD\\n\\n200"
→ venue 블루스퀘어 / setup_dates [2026-10-02] / setup_people [상훈, 경준] / rehearsal_dates [2026-10-02] / show_dates [2026-10-03, 2026-10-04] / camera_items [EFP 2] / camera_operators 2 / models [1700] / vehicles [4414] / rental [1700] / quote_manwon 200
[예시 2] 설명 "KBS아레나\\n\\n2일 세팅 리허설-규,승훈,추,이서\\n3-4일 공연\\n\\n EFP 4+짐벌1+셀프캠2\\ncam4(짐벌1포함)+보조 1(1400+3131-60+55배)\\n\\n600"
→ camera_items [EFP 4, 짐벌 1, 셀프캠 2] / camera_operators 4 / gimbal_operators 1 / assistants 1 / models [1400] / vehicles [3131] / lenses [60배, 55배] / quote_manwon 600
[예시 3] 설명 "올림픽홀\\n\\nEFP 5+짐벌 1 (1400+3131+신동아 1대-와이드)\\n- 대포2+노말2+와이드1(60배+55배)\\n- cam6+TD+달리 1\\n- 테라덱C + 탈리 +홀리B (OMG)\\n\\n7일 세팅(오후1시)-쩐,상훈,나연\\n8일 리허설-쩐,규,달리팀.황진호.대엽\\n9일 공연\\n10일 공연 경준\\n11일 공연 상훈\\n\\n올빠라\\n\\n3000+300"
→ camera_items [EFP 5, 짐벌 1] / camera_operators 6 / dolly 1 / lenses [대포2, 노말2, 와이드1, 60배, 55배] / models [1400] / vehicles [3131] / rental [신동아 1대 와이드] / own_gear [테라덱C, 탈리, 홀리B] / recording true / quote_manwon 3000 / vat_manwon 300 / show_day_people [10일 경준, 11일 상훈]
"""


def _value_schema(kind: str) -> dict[str, Any]:
    if kind == "str":
        return {"type": ["string", "null"]}
    if kind in {"dates", "strs"}:
        return {"type": "array", "items": {"type": "string"}}
    if kind == "cameras":
        return {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "count": {"type": "integer"}},
                "required": ["name", "count"],
                "additionalProperties": False,
            },
        }
    if kind == "int":
        return {"type": ["integer", "null"]}
    return {"type": "boolean"}


def response_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            name: {
                "type": "object",
                "properties": {
                    "value": _value_schema(kind),
                    "evidence": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["value", "evidence", "confidence"],
                "additionalProperties": False,
            }
            for name, kind in FIELDS.items()
        },
        "required": list(FIELDS),
        "additionalProperties": False,
    }


def _user_prompt(raw: dict[str, Any]) -> str:
    start, end = event_span(raw)
    return (
        f"제목: {raw.get('summary', '')}\n"
        f"시작일: {start.isoformat() if start else '알 수 없음'}\n"
        f"종료일: {end.isoformat() if end else '알 수 없음'}\n"
        f"위치: {raw.get('location', '') or ''}\n"
        f"설명:\n{clean_text(raw.get('description'))}"
    )


def openai_llm(raw: dict[str, Any]) -> dict[str, Any]:
    from ..llm_openai import chat_json

    return chat_json(
        system=SYSTEM_PROMPT,
        user=_user_prompt(raw),
        schema=response_schema(),
        schema_name="omg_event_classification",
    )


def default_llm() -> LLM | None:
    from ..llm_openai import openai_configured

    provider = os.getenv("CLASSIFY_PROVIDER", "openai").strip().lower()
    if provider in {"rules", "off", "none"} or not openai_configured():
        return None
    return openai_llm


# --------------------------------------------------------------------------- checks


def _coerce(kind: str, value: Any) -> Any:
    if kind == "str":
        return value.strip() if isinstance(value, str) and value.strip() else None
    if kind == "dates":
        return sorted(
            {v for v in value or [] if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)}
        )
    if kind == "strs":
        return [str(v).strip() for v in value or [] if str(v).strip()]
    if kind == "cameras":
        items = []
        for entry in value or []:
            if isinstance(entry, dict) and isinstance(entry.get("count"), int) and entry["count"] > 0:
                items.append({"name": str(entry.get("name", "")).strip(), "count": entry["count"]})
        return items
    if kind == "int":
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    return bool(value)


def _has_value(value: Any) -> bool:
    return value not in (None, [], "", False)


def verify_llm_fields(
    raw: dict[str, Any], candidate: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Keep only values whose evidence literally appears in the original text."""
    haystack = _squash(
        "\n".join(
            str(part or "")
            for part in (raw.get("summary"), raw.get("location"), clean_text(raw.get("description")))
        )
    )
    fields: dict[str, dict[str, Any]] = {}
    caught: list[dict[str, Any]] = []
    for name, kind in FIELDS.items():
        entry = candidate.get(name) if isinstance(candidate, dict) else None
        entry = entry if isinstance(entry, dict) else {}
        value = _coerce(kind, entry.get("value"))
        evidence = str(entry.get("evidence") or "")
        try:
            confidence = max(0.0, min(1.0, float(entry.get("confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0
        if _has_value(value) and (not evidence.strip() or _squash(evidence) not in haystack):
            caught.append(
                {
                    "field": name,
                    "reason": "evidence_not_in_source",
                    "detail": f"근거 '{evidence[:40]}'가 원문에 없어 값을 버림",
                }
            )
            value, evidence, confidence = _empty(kind), "", 0.0
        fields[name] = _item(value, evidence, confidence, "gpt")
    return fields, caught


# --------------------------------------------------------------------------- main


def _merge_rules_into_gaps(
    fields: dict[str, dict[str, Any]], rules: dict[str, dict[str, Any]]
) -> None:
    """When GPT left a field empty but a deterministic rule found it, keep the rule value."""
    for name in FIELDS:
        if not _has_value(fields[name]["value"]) and _has_value(rules[name]["value"]):
            fields[name] = rules[name]


def classify_event(raw: dict[str, Any], *, llm: LLM | None = None) -> dict[str, Any]:
    """Return ``{"raw", "normalized", "source"}`` with evidence per field."""
    parsed = CalendarParser().parse({"raw": raw})
    normalized = copy.deepcopy(parsed["normalized"])
    rules = rule_fields(raw)
    caught: list[dict[str, Any]] = []
    source = "rules"
    fields = rules
    if llm is not None:
        try:
            fields, caught = verify_llm_fields(raw, llm(raw))
            _merge_rules_into_gaps(fields, rules)
            source = "gpt"
        except Exception as exc:  # provider failure is recoverable by design
            log.warning("caught_error classify GPT fallback: %s", type(exc).__name__)
            caught.append(
                {
                    "field": "*",
                    "reason": "llm_failed_rules_fallback",
                    "detail": f"GPT 호출 실패({type(exc).__name__}) → 규칙으로 대체",
                }
            )
            fields = rules
            source = "rules_fallback"

    for name, item in fields.items():
        normalized[name] = item["value"]
    cameras = normalized.get("camera_items") or []
    total = sum(int(item["count"]) for item in cameras)
    operators = normalized.get("camera_operators")
    normalized["total_camera_count"] = total
    normalized["unmanned_cameras"] = (
        max(total - operators, 0) if isinstance(operators, int) and total else None
    )
    # Compatibility scalars used by settlement, the board and older screens.
    if normalized.get("quote_manwon") is not None:
        normalized["quote"] = normalized["quote_manwon"]
    normalized["vat"] = normalized.get("vat_manwon")
    normalized["setup_date"] = (normalized.get("setup_dates") or [None])[0]
    normalized["rehearsal_date"] = (normalized.get("rehearsal_dates") or [None])[0]
    normalized["show_date"] = (normalized.get("show_dates") or [None])[0]
    normalized["evidence"] = {name: fields[name] for name in FIELDS}
    normalized["confidence"] = {name: fields[name]["confidence"] for name in FIELDS}
    normalized["field_labels"] = FIELD_LABELS
    normalized["source"] = source
    normalized["prompt_version"] = PROMPT_VERSION
    normalized["caught_errors"] = caught
    return {"raw": copy.deepcopy(raw), "normalized": normalized, "source": source}


def parse_free_description(description: str, *, location: str = "") -> dict[str, Any]:
    """Backward-compatible helper: rule extraction for a bare description."""
    raw = {"description": description, "location": location}
    return {name: item for name, item in rule_fields(raw).items()}


@dataclass
class ClassifyAgent:
    llm: LLM | None = None
    call_limit: int = 200
    calls: int = 0
    use_default_llm: bool = True
    name: str = field(default="classify")
    instructions: str = field(default="GPT로 필드·근거·신뢰도를 추출하고 코드가 근거와 합계를 검증한다.")

    def run(self, raw: dict[str, Any]) -> dict[str, Any]:
        if self.calls >= self.call_limit:
            raise RuntimeError("classify call limit exceeded")
        self.calls += 1
        llm = self.llm or (default_llm() if self.use_default_llm else None)
        return classify_event(raw, llm=llm)
