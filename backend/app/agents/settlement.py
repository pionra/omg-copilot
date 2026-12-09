"""Settlement agent delegates arithmetic to the trusted calculator."""

from ..settlement import calculate_settlement, calculate_settlement_from_events


class SettlementAgent:
    name = "settlement"

    def run(self, period_month: str, events: list[dict]) -> dict:
        return calculate_settlement_from_events(period_month, events)


__all__ = ["SettlementAgent", "calculate_settlement", "calculate_settlement_from_events"]
