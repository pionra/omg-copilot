#!/usr/bin/env python3
"""Opt-in, read-only Gemini extraction evaluation for synthetic cases."""
from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def _public_candidates(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if not isinstance(item, dict):
            continue
        start_value = item.get("start")
        start = start_value if isinstance(start_value, dict) else {}
        result.append({
            "id": str(item.get("id", "")),
            "title": str(item.get("summary", item.get("title", ""))),
            "date": str(start.get("date", start.get("dateTime", "")))[:10],
        })
    return result


def _actual_field(result: dict[str, Any], field: str) -> Any:
    return result.get("change_type") if field == "change_type" else result.get("fields", {}).get(field)


def main() -> int:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        print("GEMINI_API_KEY is required; no request was made.", flush=True)
        return 2
    from app.input_assistant import GeminiAdapter

    cases = json.loads((ROOT / "fixtures" / "assistant_cases.json").read_text(encoding="utf-8"))
    model = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    adapter = GeminiAdapter(key, model, os.getenv("GEMINI_FALLBACK_MODEL"))
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    durations: list[float] = []
    wrong: list[dict[str, Any]] = []
    for number, case in enumerate(cases, 1):
        started = time.perf_counter()
        expected = case["expected"]
        expected_values = {"change_type": expected["change_type"], **expected["fields"]}
        actual: dict[str, Any] = {}
        error: str | None = None
        try:
            result = adapter.extract(case["text"], [{"id": expected["fields"].get("target_event_id", "")}])
            actual = {field: _actual_field(result, field) for field in expected_values}
            # Candidate metadata is deliberately reduced to public display fields.
            if "candidates" in result:
                actual["candidates"] = _public_candidates(result["candidates"])
        except Exception as exc:  # one bad case must not stop the evaluation
            error = type(exc).__name__
        elapsed = time.perf_counter() - started
        durations.append(elapsed)
        matched = not error and all(actual.get(field) == value for field, value in expected_values.items())
        for field, expected_value in expected_values.items():
            totals[field][0] += 1
            totals[field][1] += int(not error and actual.get(field) == expected_value)
        print(f"[{number}/{len(cases)}] {'OK' if matched else 'FAIL'} {elapsed:.3f}s", flush=True)
        if not matched:
            wrong.append({"input": case["text"], "expected": expected_values, "actual": actual or {"error": error}})
    print(f"model: {model}")
    print(f"total_cases: {len(cases)}")
    print(f"average_response_seconds: {(sum(durations) / len(durations)) if durations else 0:.3f}")
    for field in sorted(totals):
        total, matched = totals[field]
        print(f"{field}: {matched}/{total} ({matched / total:.1%})")
    print("wrong_cases:")
    for item in wrong:
        print(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
