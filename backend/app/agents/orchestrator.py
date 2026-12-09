"""Six-way LangGraph-compatible routing without provider side effects."""

from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from typing import Any, cast

ROUTES = (
    "classify",
    "review",
    "supplement_request",
    "writeback",
    "settlement",
    "settlement_review",
)


def route_reason(state: dict[str, Any]) -> tuple[str, str]:
    if state.get("settlement_review"):
        return "settlement_review", "settlement result requires a summary"
    if state.get("settlement_request"):
        return "settlement", "monthly settlement requested"
    if state.get("writeback_request"):
        return "writeback", "approved change is ready for writeback"
    if "review" in state or "classification" in state:
        return "review", "classification needs deterministic review"
    if state.get("missing"):
        return "supplement_request", "required fields are missing"
    return "classify", "calendar change has no classification"


@dataclass
class Orchestrator:
    handlers: dict[str, Any] = field(default_factory=dict)

    def run(self, state: dict[str, Any]) -> dict[str, Any]:
        route, reason = route_reason(state)
        started = monotonic()
        handler = self.handlers.get(route)
        output = cast(dict[str, Any], handler(state) if callable(handler) else state)
        result: dict[str, Any] = dict(output)
        result["route"] = route
        result["execution_log"] = [
            {
                "agent": route,
                "reason": reason,
                "input_summary": sorted(state.keys()),
                "output_summary": sorted(result.keys()),
                "duration_ms": round((monotonic() - started) * 1000, 2),
                "actor": "llm" if route == "classify" else "code",
            }
        ]
        return result


def build_orchestrator(handlers: dict[str, Any] | None = None) -> Orchestrator:
    return Orchestrator(handlers or {})
