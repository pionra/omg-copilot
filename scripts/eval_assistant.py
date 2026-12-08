#!/usr/bin/env python3
"""Opt-in, read-only Gemini extraction evaluation for the synthetic cases."""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY is required; no request was made.")
        return 2
    # Import the provider only after the explicit opt-in guard.  This keeps a
    # CI or local smoke invocation network-free even without backend extras.
    from app.input_assistant import GeminiAdapter

    cases = json.loads((ROOT / "fixtures" / "assistant_cases.json").read_text(encoding="utf-8"))
    model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    adapter = GeminiAdapter(key, model, os.getenv("GEMINI_FALLBACK_MODEL"))
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for case in cases:
        expected = case["expected"]
        result = adapter.extract(case["text"], [{"id": expected["fields"].get("target_event_id", "")}])
        for field, expected_value in {"change_type": expected["change_type"], **expected["fields"]}.items():
            actual = result.get("change_type") if field == "change_type" else result.get("fields", {}).get(field)
            totals[field][0] += 1
            totals[field][1] += int(actual == expected_value)
    print(f"model: {model}")
    print(f"total_cases: {len(cases)}")
    for field in sorted(totals):
        total, matched = totals[field]
        print(f"{field}: {matched}/{total} ({matched / total:.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
