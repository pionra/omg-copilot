"""Grounded settlement review agent with a safe deterministic fallback."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_REVIEW_CACHE: dict[str, dict[str, Any]] = {}

_SYSTEM = (
    "너는 방송 중계 회사의 월 정산 검토 에이전트다. 코드가 계산한 정산 결과(JSON)만 보고 "
    "정산 담당자가 먼저 확인할 점을 한국어 3~5줄로 쓴다. 한 줄에 한 문장. "
    "숫자는 입력 JSON에 있는 숫자만 그대로 쓰고 새로 계산하거나 합산하지 않는다. "
    "세금은 계산하지 않는다(세무사 처리)."
)


class SettlementReviewAgent:
    name = "settlement_review"

    @staticmethod
    def _numbers(calculation: dict[str, Any]) -> set[str]:
        values: set[str] = set()

        def collect(value: Any) -> None:
            if isinstance(value, bool):
                return
            if isinstance(value, (int, float)):
                values.add(str(value))
                values.add(f"{value:g}")
            elif isinstance(value, dict):
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)

        collect(calculation)
        return values

    def _rule_summary(self, calculation: dict[str, Any]) -> list[str]:
        people = calculation.get("by_person", {})
        lines = [f"{name} 외주 합계 {amount}만원" for name, amount in people.items()]
        lines.append(f"장비비 {calculation.get('equipment_total_manwon', 0)}만원")
        lines.append(f"업체비 {calculation.get('vendor_total_manwon', 0)}만원")
        ratio = calculation.get("labor_ratio_percent")
        lines.append(
            f"견적 대비 인건비 비율 {ratio}%"
            if ratio is not None
            else "견적 대비 비율 확인 필요"
        )
        for item in calculation.get("needs_review", [])[:5]:
            lines.append(f"확인 필요: {item.get('reason', '항목 확인')}")
        return lines[:5]

    def summarize(
        self, calculation: dict[str, Any], llm_text: str | None = None
    ) -> dict[str, Any]:
        values = {
            key: calculation.get(key)
            for key in (
                "total_amount_manwon", "quote_total_manwon", "labor_ratio_percent",
                "equipment_total_manwon", "vendor_total_manwon", "needs_review", "by_person",
            )
        }
        fallback = self._rule_summary(calculation)
        caught_error = None
        source = "규칙"
        lines = fallback
        if llm_text:
            allowed = self._numbers(calculation)
            mentioned = {
                match.group(0)
                for match in re.finditer(r"\d+(?:\.\d+)?", llm_text)
                if not llm_text[match.end():].startswith("cm")
            }
            candidate_lines = [
                line.strip(" -•")
                for line in re.split(r"(?<=[.!?])\s+|\n+", llm_text)
                if line.strip()
            ]
            if mentioned - allowed:
                caught_error = "llm_number_out_of_scope"
            elif 1 <= len(candidate_lines) <= 5:
                source = "LLM"
                lines = candidate_lines
            else:
                caught_error = "llm_summary_line_count_invalid"
        anomalies = [
            str(item.get("reason", "확인 필요"))
            for item in calculation.get("needs_review", [])
        ]
        return {
            "source": source,
            "numbers_source": "code",
            "numbers": values,
            "anomalies": anomalies[:5],
            "lines": lines,
            "caught_error": caught_error,
        }


    def review(self, calculation: dict[str, Any]) -> dict[str, Any]:
        """GPT writes the summary when configured; code still guards every number."""
        from ..llm_openai import LLMUnavailable, chat_text, openai_configured

        if not openai_configured():
            return self.summarize(calculation)
        compact = {
            key: calculation.get(key)
            for key in (
                "period_month", "total_amount_manwon", "quote_total_manwon",
                "labor_ratio_percent", "equipment_total_manwon", "vendor_total_manwon",
                "by_person", "needs_review",
            )
        }
        material = json.dumps(compact, ensure_ascii=False, sort_keys=True, default=str)
        key = hashlib.sha256(material.encode("utf-8")).hexdigest()
        if key in _REVIEW_CACHE:
            return dict(_REVIEW_CACHE[key])
        try:
            text = chat_text(system=_SYSTEM, user=material)
        except LLMUnavailable:
            result = self.summarize(calculation)
            result["caught_error"] = result.get("caught_error") or "llm_unavailable_rules_fallback"
            return result
        result = self.summarize(calculation, text)
        _REVIEW_CACHE[key] = dict(result)
        return result


__all__ = ["SettlementReviewAgent"]
