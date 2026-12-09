#!/usr/bin/env python3
"""Deterministic D-20 classification evaluation (no Gemini/network)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.agents.classify import classify_event

CASES = [
 {"id":"sandeul","summary":"산들-추(테스트)","start":{"date":"2026-12-01"},"description":"블루스퀘어\nEFP2\ncam2\n3000+300"},
 {"id":"berry","summary":"베리베리-추(테스트)","start":{"date":"2026-12-02"},"description":"올림픽홀\nEFP 4+짐벌1+셀프캠2\ncam4(짐벌1포함)\n1700 차량\n3000+300"},
 {"id":"10cm","summary":"10cm-추(테스트)","start":{"date":"2026-12-03"},"description":"악스홀\nEFP 6\ncam5\n3000+300"},
]

def main() -> None:
    results = [classify_event(case) for case in CASES]
    print(json.dumps({"provider":"rules", "case_count":len(results), "results":results}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
