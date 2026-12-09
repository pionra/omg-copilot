"""Grounded settlement review agent with a safe deterministic fallback."""

from __future__ import annotations

import re
from typing import Any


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


__all__ = ["SettlementReviewAgent"]
