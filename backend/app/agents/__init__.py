"""D-20 deterministic agent contracts and orchestration helpers.

Provider adapters are optional.  The rule implementation is the safe default so
local tests never make a network request.
"""

from .classify import ClassifyAgent, classify_event, parse_free_description
from .orchestrator import Orchestrator, route_reason
from .review import ReviewAgent, review_classification

__all__ = [
    "ClassifyAgent",
    "classify_event",
    "parse_free_description",
    "ReviewAgent",
    "review_classification",
    "Orchestrator",
    "route_reason",
]
