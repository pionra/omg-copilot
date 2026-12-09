"""Stage review and omission detection for normalized calendar events."""
from __future__ import annotations

import copy
import re
from typing import Any

_STAGE_OWNERS = {1: "작성자(PM)", 2: "PM", 3: "TD", 4: "장비 담당", 5: "TD"}


def _description(raw: dict[str, Any]) -> str:
    value = raw.get("description", "")
    return value if isinstance(value, str) and value != "This is an event reminder" else ""


def _field(text: str, labels: tuple[str, ...]) -> tuple[str, str | None]:
    for label in labels:
        match = re.search(rf"{re.escape(label)}\s*[:：]\s*([^\n,]+)", text, re.IGNORECASE)
        if match:
            value = match.group(1).strip()
            if value:
                return ("planned" if "예정" in value else "filled"), f"{label}: {value}"
    return "missing", None


def _date(raw: dict[str, Any], key: str) -> tuple[str, str | None]:
    value = raw.get(key)
    if isinstance(value, dict):
        value = value.get("date", value.get("dateTime"))
    if isinstance(value, str) and value.strip():
        return "filled", f"{key}: {value}"
    return "missing", None


def _stage(number: int, checks: list[tuple[str, str, str | None]]) -> dict[str, Any]:
    missing = [
        {"stage": number, "item": item, "owner": _STAGE_OWNERS[number]}
        for item, status, _ in checks
        if status == "missing"
    ]
    planned = any(status == "planned" for _, status, _ in checks)
    return {
        "stage": number,
        "owner": _STAGE_OWNERS[number],
        "status": "missing" if missing else ("planned" if planned else "filled"),
        "missing": missing,
        "evidence": [evidence for _, status, evidence in checks if evidence is not None],
    }


def review_event(parsed: dict[str, Any], *, include_optional: bool = True) -> dict[str, Any]:
    """Return a stable, non-mutating review result for one parser output.

    Only values explicitly present in raw or normalized input are considered;
    no inferred value is written back to either input object.
    """
    raw = parsed.get("raw", {})
    normalized = parsed.get("normalized", {})
    if not isinstance(raw, dict) or not isinstance(normalized, dict):
        raise TypeError("review input must contain raw and normalized mappings")
    raw_copy = copy.deepcopy(raw)
    text = _description(raw)
    summary = raw.get("summary", raw.get("title", ""))
    summary = summary if isinstance(summary, str) else ""
    category = normalized.get("category")
    if category != "중계":
        return {"raw": raw_copy, "stages": [], "missing": [], "status": "excluded"}

    title_name = summary.rsplit("-", 1)[0].strip() if "-" in summary else ""
    client = bool(re.search(r"-\s*[^\s().,-]+\s*\([^)]*\)", summary))
    stage1 = _stage(1, [
        (
            "공연명",
            "filled" if title_name else "missing",
            f"공연명: {title_name}" if title_name else None,
        ),
        (
            "PM/거래처",
            "filled" if normalized.get("pm") and client else "missing",
            f"PM: {normalized.get('pm')}" if normalized.get("pm") else None,
        ),
        ("장소", *_field(text, ("장소", "장소명"))),
        (
            "기간",
            "filled"
            if _date(raw, "start")[0] == "filled" and _date(raw, "end")[0] == "filled"
            else "missing",
            "; ".join(x for x in (_date(raw, "start")[1], _date(raw, "end")[1]) if x),
        ),
    ])
    td = normalized.get("td") or []
    td_evidence = None
    if td:
        td_evidence = f"TD: {td}"
        if any(isinstance(item, dict) and item.get("inferred") for item in td):
            td_evidence = f"TD 추론: {td}"
    stage2 = _stage(2, [("TD", "filled" if td else "missing", td_evidence)])

    labor_pay = [
        item for item in normalized.get("pay", [])
        if isinstance(item, dict) and item.get("kind") == "인건비"
    ]
    director_status = "filled" if labor_pay else "missing"
    director_evidence = f"외주 감독: {labor_pay}" if labor_pay else None
    if normalized.get("overseas") or normalized.get("vendor"):
        director_status, director_evidence = "filled", "외주 감독 예외: 해외/업체 단위 일정"
    else:
        planned_match = re.search(r"외주 감독\s*[:：]?\s*예정[^\n]*", text)
        if planned_match:
            director_status, director_evidence = "planned", planned_match.group(0)
    setup_status = (
        "filled"
        if _field(text, ("세팅일",))[0] == "filled"
        and _field(text, ("공연일",))[0] == "filled"
        else ("planned" if "세팅일" in text or "공연일" in text else "missing")
    )
    stage3 = _stage(3, [
        (
            "세팅일·공연일 구분",
            setup_status,
            "세팅일·공연일" if "세팅일" in text and "공연일" in text else None,
        ),
        ("외주 감독", director_status, director_evidence),
        ("카메라 수량", *_field(text, ("카메라", "cam"))),
        (
            "견적",
            "filled" if normalized.get("quote") is not None else "missing",
            f"견적: {normalized.get('quote')}" if normalized.get("quote") is not None else None,
        ),
    ])
    stage4 = _stage(4, [
        (item, *_field(text, labels))
        for item, labels in (("장비", ("장비", "EFP")), ("렌탈", ("렌탈",)), ("차량", ("차량",)))
    ])
    change_status, change_evidence = _field(text, ("변경사항", "변경"))
    effective_status, effective_evidence = _field(text, ("반영일",))
    if change_status == "planned" or effective_status == "planned":
        change_status = "planned"
    elif change_status == "filled" and effective_status == "filled":
        change_status = "filled"
    else:
        change_status = "missing"
    stage5 = _stage(
        5,
        [("변경사항과 반영일", change_status,
          "; ".join(value for value in (change_evidence, effective_evidence) if value) or None)],
    )
    stages = [stage1, stage2, stage3, stage4, stage5]
    if not include_optional:
        # The input demo intentionally asks only for the core scheduling
        # fields.  Keep the full stage model available elsewhere, but do not
        # turn absent equipment/rental/vehicle/change notes into demo misses.
        for stage in stages[3:]:
            stage["missing"] = []
            stage["status"] = "optional"
    missing = [item for stage in stages for item in stage["missing"]]
    return {
        "raw": raw_copy,
        "stages": stages,
        "missing": missing,
        "status": "needs_review" if missing else "complete",
    }


# Alias for callers that prefer the domain term used in SPEC 6.
detect_missing = review_event
