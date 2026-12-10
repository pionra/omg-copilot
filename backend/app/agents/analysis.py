"""One entry point for "정형화 + 검수" used by the board, detail, /try and the graph.

``analyze_event`` = rule parser (people·money·category) + classify agent (GPT)
+ code review of required fields + verification checks.  Results are cached per
event content and prompt version so GPT is called once per calendar version.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from .classify import LLM, PROMPT_VERSION, classify_event, default_llm, event_span

log = logging.getLogger(__name__)

_STAGE_OWNERS = {1: "작성자(PM)", 2: "PM", 3: "TD", 4: "장비 담당", 5: "TD"}
THRESHOLD = 0.7

_lock = threading.Lock()
_memory: dict[str, Any] = {"results": {}, "manual": {}}
_loaded_path: str | None = None


# --------------------------------------------------------------------------- cache


def _cache_path() -> Path | None:
    explicit = os.getenv("OMG_CLASSIFY_CACHE_PATH", "").strip()
    if explicit:
        return Path(explicit)
    db = os.getenv("OMG_DB_PATH", "").strip()
    return Path(db).with_name("classify_cache.json") if db else None


def _load() -> None:
    global _loaded_path
    path = _cache_path()
    key = str(path) if path else None
    if key == _loaded_path:
        return
    _loaded_path = key
    _memory["results"], _memory["manual"] = {}, {}
    if path and path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _memory["results"] = dict(data.get("results", {}))
            _memory["manual"] = dict(data.get("manual", {}))
        except (OSError, ValueError):
            log.warning("classify cache unreadable; starting empty")


def _save() -> None:
    path = _cache_path()
    if not path:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(_memory, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        log.warning("classify cache could not be written")


def _content_key(raw: dict[str, Any], provider: str) -> str:
    material = json.dumps(
        [
            PROMPT_VERSION,
            provider,
            raw.get("summary"),
            raw.get("location"),
            raw.get("description"),
            raw.get("start"),
            raw.get("end"),
        ],
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def mark_manually_normalized(event_id: str) -> None:
    with _lock:
        _load()
        _memory["manual"][str(event_id)] = True
        _save()


def is_manually_normalized(event_id: Any) -> bool:
    with _lock:
        _load()
        return bool(_memory["manual"].get(str(event_id)))


def clear_cache_for_tests() -> None:
    global _loaded_path
    with _lock:
        _memory["results"], _memory["manual"] = {}, {}
        _loaded_path = None


# --------------------------------------------------------------------------- review


def _stage(number: int, checks: list[tuple[str, bool, str | None]]) -> dict[str, Any]:
    missing = [
        {"stage": number, "item": item, "owner": _STAGE_OWNERS[number]}
        for item, ok, _ in checks
        if not ok
    ]
    return {
        "stage": number,
        "owner": _STAGE_OWNERS[number],
        "status": "missing" if missing else "filled",
        "missing": missing,
        "evidence": [evidence for _, ok, evidence in checks if ok and evidence],
    }


def _location_camera_people(raw: dict[str, Any], normalized: dict[str, Any]) -> list[str]:
    location = str(raw.get("location", "") or "")
    dolly = set(re.findall(r"([가-힣A-Za-z]+)\s*\(\s*달리", location))
    names = [
        str(item.get("name"))
        for item in normalized.get("pay", [])
        if isinstance(item, dict)
        and item.get("kind") == "인건비"
        and item.get("name")
        and str(item.get("name")) not in dolly
    ]
    if re.search(r"(?:^|[-.,\s])규(?=[.,\s-]|$)", location) and "규" not in names:
        names.insert(0, "규")
    return names


def review_fields(raw: dict[str, Any], normalized: dict[str, Any]) -> dict[str, Any]:
    """SPEC 6장 1~3단계 필수 항목 + 검증 규칙 (4·5단계는 선택 항목)."""
    summary = str(raw.get("summary", "") or "")
    title_name = summary.rsplit("-", 1)[0].strip() if "-" in summary else summary.strip()
    client = bool(re.search(r"-\s*[^\s().,-]+(?:\s*,\s*[^\s().,-]+)*\s*\([^)]*\)", summary))
    start, end = event_span(raw)
    venue = normalized.get("venue")
    overseas = bool(normalized.get("overseas") or normalized.get("travel"))
    stage1 = _stage(
        1,
        [
            ("공연명", bool(title_name), f"공연명: {title_name}" if title_name else None),
            (
                "PM/거래처",
                bool(normalized.get("pm")) and client,
                f"PM: {normalized.get('pm')}" if normalized.get("pm") else None,
            ),
            ("장소", bool(venue), f"장소: {venue}" if venue else None),
            ("기간", bool(start and end), f"{start} ~ {end}" if start else None),
        ],
    )
    td = normalized.get("td") or []
    stage2 = _stage(2, [("TD", bool(td), f"TD: {td}" if td else None)])
    labor = [
        item for item in normalized.get("pay", [])
        if isinstance(item, dict) and item.get("kind") == "인건비"
    ]
    director_ok = bool(labor) or overseas or bool(normalized.get("vendor"))
    setup = normalized.get("setup_dates") or []
    show = normalized.get("show_dates") or []
    dates_ok = bool(show) and (bool(setup) or overseas)
    stage3 = _stage(
        3,
        [
            (
                "세팅일·공연일 구분",
                dates_ok,
                f"세팅 {', '.join(setup) or '-'} / 공연 {', '.join(show)}" if dates_ok else None,
            ),
            ("외주 감독", director_ok, "외주 인건비 있음" if labor else "해외·업체 예외"),
            (
                "카메라 수량",
                bool(normalized.get("total_camera_count")) or overseas,
                f"카메라 {normalized.get('total_camera_count')}대",
            ),
            (
                "견적",
                normalized.get("quote") is not None,
                (
                    f"견적 {normalized.get('quote')}만원"
                    if normalized.get("quote") is not None
                    else None
                ),
            ),
        ],
    )
    stage4 = {"stage": 4, "owner": _STAGE_OWNERS[4], "status": "optional",
              "missing": [], "evidence": []}
    stage5 = {"stage": 5, "owner": _STAGE_OWNERS[5], "status": "optional",
              "missing": [], "evidence": []}
    stages = [stage1, stage2, stage3, stage4, stage5]
    missing = [item for stage in stages for item in stage["missing"]]

    checks: list[dict[str, Any]] = []
    for error in normalized.get("caught_errors", []) or []:
        checks.append({**error, "kind": "caught_error"})
    confidence = normalized.get("confidence", {}) or {}
    evidence = normalized.get("evidence", {}) or {}
    for name, value in confidence.items():
        item = evidence.get(name, {})
        if isinstance(item, dict) and item.get("value") not in (None, [], "", False):
            if float(value) < THRESHOLD:
                checks.append(
                    {"field": name, "reason": "low_confidence", "detail": f"신뢰도 {value:.2f}"}
                )
    operators = normalized.get("camera_operators")
    total = normalized.get("total_camera_count") or 0
    if isinstance(operators, int):
        people = _location_camera_people(raw, normalized)
        assistants = normalized.get("assistants") or 0
        if people and len(people) not in {operators, operators + assistants}:
            checks.append(
                {
                    "field": "camera_operators",
                    "reason": "camera_operator_count_mismatch",
                    "detail": (
                        f"카메라맨 수 불일치: 설명 cam{operators}, "
                        f"위치 칸 카메라맨 {len(people)}명({', '.join(people)})"
                    ),
                    "kind": "caught_error",
                }
            )
        if total and operators > total:
            checks.append(
                {
                    "field": "camera_operators",
                    "reason": "operators_exceed_equipment",
                    "detail": f"카메라맨 {operators}명이 장비 {total}대보다 많음",
                    "kind": "caught_error",
                }
            )
    status = "needs_review" if missing else ("needs_confirmation" if checks else "complete")
    return {
        "raw": copy.deepcopy(raw),
        "stages": stages,
        "missing": missing,
        "checks": checks,
        "status": status,
    }


# --------------------------------------------------------------------------- entry


def analyze_event(
    raw: dict[str, Any], *, llm: LLM | None = None, use_default_llm: bool = True
) -> dict[str, Any]:
    chosen = llm if llm is not None else (default_llm() if use_default_llm else None)
    provider = "gpt" if chosen is not None else "rules"
    key = _content_key(raw, provider)
    with _lock:
        _load()
        cached = _memory["results"].get(key)
    if cached is not None and llm is None:
        result = copy.deepcopy(cached)
        result["raw"] = copy.deepcopy(raw)
        return result
    classified = classify_event(raw, llm=chosen)
    normalized = classified["normalized"]
    if normalized.get("category") != "중계":
        review = {"raw": copy.deepcopy(raw), "stages": [], "missing": [], "checks": [],
                  "status": "excluded"}
    else:
        review = review_fields(raw, normalized)
    normalized["review"] = review
    normalized["missing"] = review["missing"]
    normalized["checks"] = review["checks"]
    normalized["review_status"] = review["status"]
    result = {"raw": classified["raw"], "normalized": normalized}
    if normalized.get("source") != "rules_fallback":
        with _lock:
            _load()
            _memory["results"][key] = copy.deepcopy(result)
            _save()
    return result


__all__ = [
    "analyze_event",
    "review_fields",
    "mark_manually_normalized",
    "is_manually_normalized",
    "clear_cache_for_tests",
]
