#!/usr/bin/env python3
"""Restore the safe demo inputs and rebuild the local SQLite schema.

The script never contacts Google or sends mail. Live calendar restoration is
intentionally an operator action using the archived ICS in TEST_ICS_ARCHIVE.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import database_path, engine  # noqa: E402
from app.migrations import upgrade  # noqa: E402

SNAPSHOT = Path(os.getenv("CALENDAR_SNAPSHOT_PATH", ROOT / "fixtures/calendar_snapshot_2026-11-21.json"))
ICS_ARCHIVE = Path(os.getenv("TEST_ICS_ARCHIVE", ROOT / "fixtures/calendar_archive/test-calendar.ics"))


def main() -> None:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if not isinstance(snapshot, list) or not all(isinstance(item, dict) for item in snapshot):
        raise SystemExit("calendar snapshot must be a JSON array of event objects")
    if not ICS_ARCHIVE.is_file():
        raise SystemExit(f"missing archived ICS source: {ICS_ARCHIVE}")
    db = database_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    upgrade(engine)
    restored = ROOT / "fixtures/calendar_snapshot_restored.json"
    shutil.copyfile(SNAPSHOT, restored)
    print(f"restored {len(snapshot)} fixture events to {restored}")
    print(f"initialized SQLite schema at {db}")
    print("ICS archive validated; upload it to the test calendar manually when approved")


if __name__ == "__main__":
    main()
