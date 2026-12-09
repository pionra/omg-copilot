"""Input-agent contract exposed from the D-20 agent namespace."""

from ..input_assistant import InputAssistant, StructuredChange, parse_structured_change

__all__ = ["InputAssistant", "StructuredChange", "parse_structured_change"]
