"""LangGraph connection point without external calls in M0."""
from typing import Any

from .contracts import AgentGraph


def build_graph() -> AgentGraph:
    """Return the future orchestration graph seam.

    M0 deliberately does not import or invoke LangGraph/OpenAI.
    """
    class PassthroughGraph:
        def invoke(self, state: dict[str, Any]) -> dict[str, Any]:
            return state

    return PassthroughGraph()
