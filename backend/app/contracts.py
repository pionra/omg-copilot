"""Stable parser contracts for M1 implementation."""
from typing import Any, Protocol, TypedDict


class ParseInput(TypedDict):
    raw: dict[str, Any]


class ParseOutput(TypedDict):
    raw: dict[str, Any]
    normalized: dict[str, Any]


class Parser(Protocol):
    def parse(self, event: ParseInput) -> ParseOutput: ...


class AgentGraph(Protocol):
    """LangGraph integration seam; concrete graph is an M1+ concern."""

    def invoke(self, state: dict[str, Any]) -> dict[str, Any]: ...
