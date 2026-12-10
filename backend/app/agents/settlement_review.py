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
    "숫자는 입력 JSON에 있는 숫자만 그대로 쓰고(천 단위 쉼표 없이) "
    "새로 계산하거나 합산하지 않는다. "
    "건수가 필요하면 입력에 있는 확인 필요 건수와 외주 인원 수를 그대로 쓴다. "
    "영어 내부 필드명이나 영어 키를 답변에 사용하지 말고 한국어 설명만 사용한다. "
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
            elif isinstance(value, str):
                # Titles and months carry digits too ("10cm콘서트", "NCT127", "2026-10").
                values.update(re.findall(r"\d+(?:\.\d+)?", value.replace(",", "")))
            elif isinstance(value, dict):
                for key in value:
                    if isinstance(key, str):
                        values.update(re.findall(r"\d+(?:\.\d+)?", key))
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)

        collect(calculation)
        # Counts the reviewer may legitimately mention (e.g. "확인 필요 69건").
        for key in ("needs_review", "by_person", "lines", "events"):
            item = calculation.get(key)
            if isinstance(item, (list, dict)):
                values.add(str(len(item)))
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
        rejected_numbers: list[str] = []
        source = "규칙"
        lines = fallback
        if llm_text:
            allowed = self._numbers(calculation)
            # "8,519만원" is one number, not 8 and 519.
            normalized_text = re.sub(r"(?<=\d),(?=\d{3})", "", llm_text)
            mentioned = {
                match.group(0)
                for match in re.finditer(r"\d+(?:\.\d+)?", normalized_text)
            }
            candidate_lines = [
                line.strip(" -•")
                for line in re.split(r"(?<=[.!?])\s+|\n+", llm_text)
                if line.strip()
            ]
            if mentioned - allowed:
                caught_error = "llm_number_out_of_scope"
                rejected_numbers = sorted(mentioned - allowed)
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
            "rejected_numbers": rejected_numbers[:10],
            "rejected_text": (llm_text or "")[:400] if caught_error and llm_text else None,
        }


    def review(self, calculation: dict[str, Any]) -> dict[str, Any]:
        """GPT writes the summary when configured; code still guards every number."""
        from ..llm_openai import LLMUnavailable, chat_text, openai_configured

        if not openai_configured():
            return self.summarize(calculation)
        # Keep the storage/API contract in English internally, but make the
        # boundary sent to GPT a Korean, user-facing schema.
        compact = {
            "정산 월": calculation.get("period_month"),
            "총 정산액(만원)": calculation.get("total_amount_manwon"),
            "견적 합계(만원)": calculation.get("quote_total_manwon"),
            "견적 대비 인건비 비율(%)": calculation.get("labor_ratio_percent"),
            "장비비 합계(만원)": calculation.get("equipment_total_manwon"),
            "업체비 합계(만원)": calculation.get("vendor_total_manwon"),
            "개인별 정산 금액(만원)": calculation.get("by_person"),
            "확인 필요 항목": calculation.get("needs_review"),
            "확인 필요 건수": len(calculation.get("needs_review") or []),
            "외주 인원 수": len(calculation.get("by_person") or {}),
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
            result["error_message"] = "GPT를 사용할 수 없어 규칙 기반 요약으로 대체했습니다."
            return result
        result = self.summarize(calculation, text)
        error_code = result.get("caught_error")
        result["error_message"] = {
            "llm_number_out_of_scope": (
                "입력 계산에 없는 숫자가 포함되어 규칙 기반 요약으로 대체했습니다."
            ),
            "llm_summary_line_count_invalid": (
                "요약 문장 수가 기준에 맞지 않아 규칙 기반 요약으로 대체했습니다."
            ),
        }.get(error_code) if isinstance(error_code, str) else None
        _REVIEW_CACHE[key] = dict(result)
        return result


__all__ = ["SettlementReviewAgent"]
