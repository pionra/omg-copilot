"""FastAPI application boundary."""
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .db import database_is_reachable
from .sync import (
    CALENDAR_ID,
    ConnectionRequiredError,
    FixtureCalendarSource,
    MemorySyncStore,
    SyncService,
)

app = FastAPI(title="OMG 중계 일정·정산 코파일럿", version="0.1.0")

_FIXTURE_PATH = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
_sync_store = MemorySyncStore()


class SyncRequest(BaseModel):
    mode: Literal["fixture", "live"] = "fixture"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "database": "ok" if database_is_reachable() else "error"}


@app.post("/sync")
def sync_calendar(request: SyncRequest) -> dict[str, object]:
    """Run the explicit fixture seam; live mode fails closed until OAuth exists."""
    source = FixtureCalendarSource(_FIXTURE_PATH)
    service = SyncService(source, _sync_store, mode=request.mode)
    try:
        result = service.sync(CALENDAR_ID)
    except ConnectionRequiredError as exc:
        raise HTTPException(status_code=503, detail="connection-required") from exc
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
