#!/usr/bin/env python3
"""Mask contact details in a calendar JSON snapshot without changing its shape."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.contact_mask import (  # noqa: E402
    ALLOWED_CREATOR_EMAIL,
    TEST_CALENDAR_ID,
    mask_text,
    mask_value,
)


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
