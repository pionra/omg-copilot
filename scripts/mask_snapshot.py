#!/usr/bin/env python3
"""Mask contact details in a calendar JSON snapshot without changing its shape."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-/])[A-Za-z0-9._%+-]+"
    r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?![A-Za-z0-9.-])"
)
PHONE_RE = re.compile(r"(?<!\d)(?:0\d{1,2}[- .)]?\d{3,4}[- .]?\d{4})(?!\d)")
ALLOWED_CREATOR_EMAIL = "pionra@gmail.com"
TEST_CALENDAR_ID = (
    "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff"
    "@group.calendar.google.com"
)


def mask_text(value: str, *, preserve_creator_email: bool = False) -> str:
    """Replace every contact token in text with deterministic placeholders."""

    def replace_email(match: re.Match[str]) -> str:
        token = match.group(0)
        if preserve_creator_email and token == ALLOWED_CREATOR_EMAIL:
            return token
        if token == TEST_CALENDAR_ID:
            return token
        return "name@example.test"

    masked = EMAIL_RE.sub(replace_email, value)
    return PHONE_RE.sub("010-0000-0000", masked)


def mask_value(
    value: Any,
    *,
    parent_key: str | None = None,
    preserve_creator_email: bool = False,
) -> Any:
    if isinstance(value, str):
        return mask_text(value, preserve_creator_email=preserve_creator_email)
    if isinstance(value, list):
        return [
            mask_value(
                item,
                parent_key=parent_key,
                preserve_creator_email=preserve_creator_email,
            )
            for item in value
        ]
    if isinstance(value, dict):
        return {
            key: mask_value(
                item,
                parent_key=key,
                preserve_creator_email=key == "email"
                and parent_key in {"creator", "organizer"},
            )
            for key, item in value.items()
        }
    return value


def mask_snapshot(input_path: Path, output_path: Path) -> None:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    masked = mask_value(data)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(masked, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    mask_snapshot(args.input, args.output)


if __name__ == "__main__":
    main()
