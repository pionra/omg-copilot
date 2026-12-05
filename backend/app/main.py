"""FastAPI application boundary."""
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .db import database_is_reachable
from .parser import CalendarParser
from .sync import (
    CALENDAR_ID,
    ConnectionRequiredError,
    FixtureCalendarSource,
    GoogleCalendarSource,
    MemorySyncStore,
    SyncService,
)

app = FastAPI(title="OMG 중계 일정·정산 코파일럿", version="0.1.0")

_cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOW_ORIGINS", "*").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"]
)

_FIXTURE_PATH = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
_sync_store = MemorySyncStore()


class SyncRequest(BaseModel):
    mode: Literal["fixture", "live"] = "fixture"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "database": "ok" if database_is_reachable() else "error"}


@app.post("/sync")
def sync_calendar(request: SyncRequest) -> dict[str, object]:
    """Run either the explicit fixture seam or the read-only OAuth source."""
    source = (
        FixtureCalendarSource(_FIXTURE_PATH)
        if request.mode == "fixture"
        else GoogleCalendarSource()
    )
    service = SyncService(source, _sync_store, mode=request.mode)
    try:
        result = service.sync(CALENDAR_ID)
    except ConnectionRequiredError as exc:
        detail = (
            "oauth-approval-required"
            if "oauth-approval-required" in str(exc)
            else "connection-required"
        )
        raise HTTPException(status_code=503, detail=detail) from exc
    return {
        "status": result.status,
        "mode": result.mode,
        "calendar_id": CALENDAR_ID,
        "count": result.count,
        "event_ids": sorted(result.event_ids),
        "synced_at": result.synced_at,
        "next_sync_token": result.next_sync_token,
        "limitations": result.limitations,
        "source_writes": 0,
        "page_counts": getattr(source, "page_counts", []),
    }


@app.get("/sync/snapshot")
def read_sync_snapshot() -> dict[str, object]:
    """Read the in-memory snapshot for the board/parser integration seam."""
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    return {
        "status": "success",
        "mode": snapshot.mode,
        "calendar_id": snapshot.calendar_id,
        "count": snapshot.count,
        "event_ids": sorted(snapshot.event_ids),
        "events": snapshot.events,
        "parser_inputs": snapshot.parser_inputs,
        "limitations": snapshot.limitations,
    }


@app.get("/board/events")
def read_board_events(
    category: Literal["all", "중계", "음향", "송출"] = "all",
    status: Literal["all", "확정", "예정", "취소예정", "취소", "초안"] = "all",
) -> dict[str, object]:
    """Project the temporary sync snapshot into a read-only board contract."""
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    parser = CalendarParser()
    events: list[dict[str, object]] = []
    for raw in snapshot.events:
        normalized = parser.parse({"raw": raw})["normalized"]
        if category != "all" and normalized["category"] != category:
            continue
        if status != "all" and normalized["status"] != status:
            continue
        start = raw.get("start", {})
        date = start.get("date", start.get("dateTime", "")) if isinstance(start, dict) else start
        events.append({
            "event_id": raw["id"],
            "title": raw.get("summary", "(제목 없음)"),
            "date": date[:10] if isinstance(date, str) else "",
            "category": normalized["category"],
            "status": normalized["status"],
            "summary": {
                "pm": normalized.get("pm"),
                "td": normalized.get("td", []),
                "pay": normalized.get("pay", []),
                "flags": normalized.get("flags", []),
            },
            "source": {"event_id": raw["id"], "title": raw.get("summary", ""), "date": date},
        })
    events.sort(key=lambda event: (str(event["date"]), str(event["event_id"])))
    return {
        "status": "success",
        "count": len(events),
        "total_count": snapshot.count,
        "category": category,
        "filter_status": status,
        "events": events,
    }
