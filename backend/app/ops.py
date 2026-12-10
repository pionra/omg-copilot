"""Read-mostly operations summaries, scheduled runs, and safe run records."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AgentRun, ConfirmationQueueItem, OpsRun, SupplementRequest

BRIEFING_PRIORITY = (
    "upcoming_missing",
    "unanswered_supplement",
    "confirmation_queue",
    "agent_error",
)


def schedule_definitions() -> list[dict[str, object]]:
    return [
        {"name": "ops_morning", "hour": 8, "minute": 30, "timezone": "Asia/Seoul"},
        {"name": "ops_evening", "hour": 18, "minute": 30, "timezone": "Asia/Seoul"},
    ]


def _count_missing(events: list[dict[str, Any]], parser: Any, now: datetime) -> tuple[int, int]:
    missing = upcoming = 0
    until = now + timedelta(days=7)
    for event in events:
        normalized = parser.parse({"raw": event})["normalized"]
        items = normalized.get("missing", [])
        if not items:
            continue
        missing += 1
        start = event.get("start", {})
        value = start.get("dateTime", start.get("date")) if isinstance(start, dict) else None
        try:
            date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            if now <= date <= until:
                upcoming += 1
        except (TypeError, ValueError):
            continue
    return missing, upcoming


def summary(
    *,
    events: list[dict[str, Any]],
    parser: Any,
    session: Session,
    last_synced_at: str | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    missing, upcoming = _count_missing(events, parser, now)
    unanswered_count = len(
        session.scalars(
            select(SupplementRequest).where(SupplementRequest.status.in_(("open", "sent")))
        ).all()
    )
    confirmation_count = len(
        session.scalars(
            select(ConfirmationQueueItem).where(ConfirmationQueueItem.status == "pending")
        ).all()
    )
    cutoff = now - timedelta(hours=24)
    errors = session.scalars(
        select(AgentRun).where(
            AgentRun.started_at >= cutoff, AgentRun.status.in_(("caught_error", "failed"))
        )
    ).all()
    recent_runs = session.scalars(select(AgentRun).where(AgentRun.started_at >= cutoff)).all()
    gemini_runs = [
        run
        for run in recent_runs
        if (run.input_summary or {}).get("provider") == "gemini"
        or (run.output_summary or {}).get("provider") == "gemini"
    ]
    gemini_failed = [run for run in gemini_runs if run.status in {"caught_error", "failed"}]
    rate = len(gemini_failed) / len(gemini_runs) if gemini_runs else 0.0
    counts = {
        "upcoming_missing": upcoming,
        "unanswered_supplement": unanswered_count,
        "confirmation_queue": confirmation_count,
        "agent_error": len(errors),
    }
    priority = [key for key in BRIEFING_PRIORITY if counts[key] > 0]
    return {
        "missing_schedule_count": missing,
        "upcoming_missing_count": upcoming,
        "unanswered_supplement_count": unanswered_count,
        "confirmation_queue_count": confirmation_count,
        "caught_error_count_24h": len(errors),
        "last_synced_at": last_synced_at,
        "llm_failure_rate": rate,
        # Kept for older readers (Hermes ops profile); the agents now use GPT.
        "gemini_failure_rate": rate,
        "priority": priority,
        "priority_counts": counts,
    }


def build_briefing(data: dict[str, Any]) -> str:
    labels = {
        "upcoming_missing": "임박 공연 누락",
        "unanswered_supplement": "미응답 보완 요청",
        "confirmation_queue": "확인 필요 큐",
        "agent_error": "에이전트 오류",
    }
    lines = ["OMG 운영 브리핑", "우선순위"]
    rank = 1
    for key in BRIEFING_PRIORITY:
        count = int(data.get(f"{key}_count", data.get("priority_counts", {}).get(key, 0)))
        if count:
            lines.append(f"{rank}. {labels[key]}: {count}건")
            rank += 1
    if rank == 1:
        lines.append("현재 우선 처리 항목이 없습니다.")
    return "\n".join(lines)


def project_run(run: OpsRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "run_type": run.run_type,
        "trigger_type": run.trigger_type,
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "duration_ms": run.duration_ms,
        "failure_reason": run.failure_reason,
        "briefing": run.briefing,
        "alert": run.alert,
        "result": run.result or {},
    }
