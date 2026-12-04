"""FastAPI application boundary."""
from fastapi import FastAPI

from .db import database_is_reachable

app = FastAPI(title="OMG 중계 일정·정산 코파일럿", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "database": "ok" if database_is_reachable() else "error"}
