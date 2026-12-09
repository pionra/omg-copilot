"""Code-only review and cross-source validation for classifications."""

from __future__ import annotations

from typing import Any

THRESHOLD = 0.7


def _value(item: Any) -> Any:
    return item.get("value") if isinstance(item, dict) and "value" in item else item


def review_classification(
    result: dict[str, Any], *, parser_result: dict[str, Any] | None = None
) -> dict[str, Any]:
    normalized = result.get("normalized", {})
    issues: list[dict[str, Any]] = []
    discarded: list[str] = []
    for field, item in list(normalized.items()):
        if isinstance(item, dict) and "value" in item:
            if not item.get("evidence"):
                discarded.append(field)
                normalized.pop(field, None)
            elif float(item.get("confidence", 1.0)) < THRESHOLD:
                issues.append({"field": field, "reason": "low_confidence"})
    # classify_event keeps scalar compatibility while storing provenance in
    # normalized.evidence/confidence. Review both representations.
    evidence_map = normalized.get("evidence", {})
    confidence_map = normalized.get("confidence", {})
    if isinstance(evidence_map, dict):
        for field, metadata in evidence_map.items():
            evidence = metadata.get("evidence") if isinstance(metadata, dict) else metadata
            if not evidence and field in normalized:
                discarded.append(field)
                normalized.pop(field, None)
    if isinstance(confidence_map, dict):
        for field, confidence in confidence_map.items():
            if field in normalized and float(confidence) < THRESHOLD:
                issue = {"field": field, "reason": "low_confidence"}
                if issue not in issues:
                    issues.append(issue)
    operators = _value(normalized.get("camera_operators"))
    total = _value(normalized.get("total_camera_count"))
    if isinstance(operators, int) and isinstance(total, int) and operators > total:
        issues.append(
            {"field": "camera_operators", "reason": "camera_operator_count_exceeds_equipment"}
        )
    if parser_result:
        rule = parser_result.get("normalized", parser_result)
        for field in ("pm", "quote"):
            if field in normalized and field in rule and _value(normalized[field]) != rule[field]:
                issues.append({"field": field, "reason": "rule_parser_mismatch"})
    if not _value(normalized.get("rental")) and total:
        # Missing rental is not an error: SPEC explicitly treats it as N/A.
        pass
    if normalized.get("status") == "확정" and issues:
        confirmation = "needs_confirmation"
    elif issues or discarded:
        confirmation = "needs_confirmation"
    else:
        confirmation = "confirmed"
    title = str(result.get("raw", {}).get("summary", ""))
    title_flag = any(flag in title for flag in ("-예정", "-취소", "-취소예정"))
    return {
        "status": "needs_review" if issues or discarded else "complete",
        "confirmation_status": confirmation,
        "title_flag": title_flag,
        "confidence_threshold": THRESHOLD,
        "issues": issues,
        "discarded_fields": discarded,
        "can_confirm": confirmation == "confirmed" and not title_flag,
        "requires_v2_change_review": str(result.get("source_version", "v1")) not in {"v1", ""},
    }


class ReviewAgent:
    name = "review"
    instructions = "Apply deterministic confidence, evidence, mismatch, and approval gates."

    def run(
        self, result: dict[str, Any], *, parser_result: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return review_classification(result, parser_result=parser_result)
