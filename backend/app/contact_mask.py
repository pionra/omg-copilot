"""Deterministic contact masking shared by fixture and calendar ingestion."""
from __future__ import annotations

import re
from typing import Any

EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-/])[A-Za-z0-9._%+-]+@"
    r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?![A-Za-z0-9.-])"
)
PHONE_RE = re.compile(r"(?<!\d)(?:0\d{1,2}[- .)]?\d{3,4}[- .]?\d{4})(?!\d)")
ALLOWED_CREATOR_EMAIL = "pionra@gmail.com"
TEST_CALENDAR_ID = (
    "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff"
    "@group.calendar.google.com"
)


def mask_text(value: str, *, preserve_creator_email: bool = False) -> str:
    if value == TEST_CALENDAR_ID:
        return value

    def replace_email(match: re.Match[str]) -> str:
        token = match.group(0)
        if (preserve_creator_email and token == ALLOWED_CREATOR_EMAIL) or token == TEST_CALENDAR_ID:
            return token
        return "name@example.test"

    return PHONE_RE.sub("010-0000-0000", EMAIL_RE.sub(replace_email, value))


def mask_value(value: Any, *, parent_key: str | None = None) -> Any:
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        return [mask_value(item, parent_key=parent_key) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, str):
                if item == TEST_CALENDAR_ID:
                    result[key] = item
                    continue
                result[key] = mask_text(
                    item,
                    preserve_creator_email=key == "email"
                    and parent_key in {"creator", "organizer"},
                )
            else:
                result[key] = mask_value(item, parent_key=key)
        return result
    return value