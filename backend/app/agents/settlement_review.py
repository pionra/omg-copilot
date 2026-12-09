"""Settlement review summary generated only from code-calculated values."""

from __future__ import annotations

from typing import Any


class SettlementReviewAgent:
    name = "settlement_review"

    def summarize(self, calculation: dict[str, Any]) -> dict[str, Any]:
        values = {
            key: calculation.get(key)
            for key in (
                "total_amount_manwon",
                "quote_total_manwon",
                "labor_ratio_percent",
                "equipment_total_manwon",
                "needs_review",
            )
        }
        anomalies = [
            str(item.get("reason", "확인 필요")) for item in calculation.get("needs_review", [])
        ]
        return {
            "numbers_source": "code",
            "numbers": values,
            "anomalies": anomalies[:5],
            "lines": [f"확인 필요: {item}" for item in anomalies[:5]],
        }


__all__ = ["SettlementReviewAgent"]
