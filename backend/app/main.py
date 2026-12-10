"""FastAPI application boundary."""
# ruff: noqa: E501

import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import or_, select

from .agents.analysis import analyze_event, is_manually_normalized
from .agents.settlement_review import SettlementReviewAgent
from .contact_mask import mask_text
from .db import SessionLocal, database_is_reachable, engine
from .external_limits import calendar_write_limiter
from .graph import build_graph
from .input_assistant import (
    ExtractionAdapter,
    GeminiAdapter,
    GeminiRequestError,
    InputAssistant,
    OpenAIExtractionAdapter,
    provider_from_environment,
    safe_log_payload,
)
from .m6 import VoiceInputService, VoiceRateLimitError, project_agent_run
from .mail import (
    FakeMailAdapter,
    RecipientCandidate,
    SupplementMailService,
    allowlist_from_environment,
    fake_mail_payload,
    gmail_adapter_from_environment,
    mask_email,
    people_email_map,
    supplement_body,
    supplement_link,
)
from .migrations import upgrade
from .models import (
    AgentRun,
    CalendarEvent,
    ConfirmationQueueItem,
    EventVersion,
    NotificationDelivery,
    OpsRun,
    SupplementLink,
    SupplementRequest,
)
from .ops import build_briefing, project_run, schedule_definitions
from .ops import summary as ops_summary
from .parser import CalendarParser
from .scope import event_is_auto_classifiable, raw_event_projection
from .settlement import (
    allowed_settlement_months,
    calculate_settlement_from_events,
    settlement_token,
    validate_settlement_month,
    verify_settlement_password,
)
from .supplements import approve as approve_supplement
from .supplements import create_link, read_link
from .supplements import preview as preview_supplement
from .sync import (
    CALENDAR_ID,
    CalendarWriteService,
    ConnectionRequiredError,
    FakeCalendarSource,
    FixtureCalendarSource,
    GoogleCalendarSource,
    MemorySyncStore,
    SyncPoller,
    SyncService,
)
from .writeback import (
    CalendarWritebackService,
    CalendarWriter,
    ConfirmationQueue,
    GoogleCalendarWriter,
    InMemoryCalendarWriter,
    admin_password_matches,
)


class _UnavailableMailAdapter:
    """Fail closed until the approved Gmail adapter is configured."""

    def send(self, recipient: str, subject: str, body: str) -> str:
        raise RuntimeError("gmail adapter is not configured")


def _mail_service() -> SupplementMailService:
    if os.getenv("MAIL_ADAPTER", "fake").strip().lower() == "gmail":
        return SupplementMailService(
            None,
            allowlist_from_environment(),
            adapter_factory=gmail_adapter_from_environment,
        )
    return SupplementMailService(FakeMailAdapter(), allowlist_from_environment())


def _mail_candidates(event: dict[str, object]) -> list[RecipientCandidate]:
    candidates: list[RecipientCandidate] = []
    people_path = (
        str(_PEOPLE_PATH) if "_PEOPLE_PATH" in globals() else "fixtures/master/people.json"
    )
    people = people_email_map(people_path)
    title = event.get("summary")
    if isinstance(title, str) and "-" in title:
        pm = title.rsplit("-", 1)[1].strip().split("(", 1)[0].split(".", 1)[0].strip()
        if people.get(pm):
            candidates.append(RecipientCandidate("PM", people[pm]))
    creator = event.get("creator")
    if isinstance(creator, dict) and isinstance(creator.get("email"), str):
        candidates.append(RecipientCandidate("creator", creator["email"]))
    attendees = event.get("attendees")
    if isinstance(attendees, list):
        for attendee in attendees:
            if isinstance(attendee, dict) and isinstance(attendee.get("email"), str):
                candidates.append(RecipientCandidate("attendee", attendee["email"]))
    admin_email = os.getenv("ADMIN_EMAIL", "")
    if admin_email:
        candidates.append(RecipientCandidate("admin", admin_email))
    return candidates


_runtime_mail_service = _mail_service()
_voice_service = VoiceInputService()
_poll_task: asyncio.Task[None] | None = None
_sync_logger = logging.getLogger("omg.sync")


class _SyncHealth:
    def __init__(self) -> None:
        self.status = "never_synced"
        self.last_synced_at: str | None = None
        self.last_error: dict[str, str] | None = None

    def success(self, synced_at: str) -> None:
        self.status = "success"
        self.last_synced_at = synced_at
        self.last_error = None

    def failure(self, exc: Exception) -> None:
        self.status = "failure"
        error_type = type(exc).__name__
        message = str(exc)
        sensitive_terms = (
            "authorization",
            "bearer",
            "credential",
            "password",
            "secret",
            "token",
            "api_key",
            "apikey",
        )
        safe_message = (
            "sensitive error details redacted"
            if any(term in message.lower() for term in sensitive_terms)
            else message[:300]
        )
        self.last_error = {"type": error_type, "message": safe_message}
        _sync_logger.error("calendar sync failed: %s: %s", error_type, safe_message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "last_synced_at": self.last_synced_at,
            "last_error": self.last_error,
        }


_sync_health = _SyncHealth()


def _record_sync_success(synced_at: str) -> None:
    _sync_health.success(synced_at)


async def _poll_loop(poller: SyncPoller) -> None:
    while True:
        await asyncio.sleep(poller.interval_seconds())
        try:
            result = poller.poll()
            if result is not None:
                _record_sync_success(result.synced_at)
        except Exception as exc:
            # A transient read/auth error must not kill the application loop.
            _sync_health.failure(exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _poll_task
    enabled = os.getenv("SYNC_POLL_ENABLED", "true").lower() not in {"0", "false", "no"}
    if enabled:
        mode = os.getenv("SYNC_POLL_MODE", "fixture")
        source = _fixture_source() if mode == "fixture" else GoogleCalendarSource()
        sync_service = SyncService(source, _sync_store, mode=mode)
        # Fixture mode must be immediately useful after a clean clone.  Do not
        # trigger OAuth on startup for live mode; that remains an explicit sync.
        if mode == "fixture" and not _sync_store.has_snapshot():
            _record_sync_success(sync_service.sync(CALENDAR_ID).synced_at)
        poller = SyncPoller(
            sync_service,
            _process_changed_event,
            enabled=True,
        )
        _poll_task = asyncio.create_task(_poll_loop(poller))
    try:
        yield
    finally:
        if _poll_task is not None:
            _poll_task.cancel()
            await asyncio.gather(_poll_task, return_exceptions=True)
            _poll_task = None


app = FastAPI(title="OMG 중계 일정·정산 코파일럿", version="0.1.0", lifespan=lifespan)


def _cors_origins_from_environment() -> list[str]:
    """Return only explicitly configured origins; never guess local addresses."""
    configured = os.getenv("CORS_ALLOW_ORIGINS") or os.getenv("FRONTEND_URL") or ""
    return [origin.strip() for origin in configured.split(",") if origin.strip()]


_cors_origins = _cors_origins_from_environment()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

_FIXTURE_PATH = Path(__file__).parents[2] / "fixtures" / "calendar_snapshot_2026-11-21.json"
_PEOPLE_PATH = Path(__file__).parents[2] / "fixtures" / "master" / "people.json"
_sync_store = MemorySyncStore()
_fixture_overrides: dict[str, dict[str, object]] = {}
_normalization_proposals: dict[str, dict[str, object]] = {}

upgrade(engine)
_runtime_graph = build_graph()


def _fixture_source() -> FixtureCalendarSource:
    source = FixtureCalendarSource(_FIXTURE_PATH)
    for event in getattr(source, "_events", []):
        override = _fixture_overrides.get(str(event.get("id")))
        if override:
            event.update(override)
    return source


def _process_changed_event(event: dict[str, object]) -> None:
    """Classify only new/changed events after the configured D-23 cutoff.

    Older events remain raw until an administrator explicitly normalizes one.
    """
    private_properties = {}
    extended_properties = event.get("extendedProperties")
    if isinstance(extended_properties, dict) and isinstance(extended_properties.get("private"), dict):
        private_properties = extended_properties["private"]
    if not event_is_auto_classifiable(event) and private_properties.get("omg_source") != "/try":
        return
    with SessionLocal() as session:
        state: dict[str, object] = {
            "event": event,
            "session": session,
            "trigger_type": "calendar_sync",
            "mail_service": _runtime_mail_service,
            "mail_candidates": _mail_candidates(event),
            "reinspect_marked": bool(private_properties.get("omg_app_version")),
        }
        change_type = event.get("change_type")
        if change_type in {"director_changed", "cancelled", "changed"}:
            state.update(
                {
                    "trigger_type": "change_notification",
                    "change_notification": {
                        "event_id": str(event.get("id", "")),
                        "title": str(event.get("summary", "(제목 없음)")),
                        "change_type": change_type,
                    },
                    "notification_everyone": [
                        candidate.email for candidate in _mail_candidates(event)
                    ],
                    "notification_director_email": os.getenv(
                        "MANGYU_DIRECTOR_EMAIL", "mangyu@example.com"
                    ),
                }
            )
        _runtime_graph.invoke(state)
        session.commit()


class SyncRequest(BaseModel):
    mode: Literal["fixture", "live"] = "fixture"


class SupplementLinkRequest(BaseModel):
    event_id: str
    admin_password: str = ""
    stage: Literal["intake", "td_assignment", "operations", "technical", "change_management"] = (
        "intake"
    )


class SupplementTextRequest(BaseModel):
    raw_text: str
    inputter: str = "보완 입력자"


class SettlementAuthRequest(BaseModel):
    password: str


class SettlementCloseRequest(BaseModel):
    items: list[dict[str, object]] = []


class SettlementReopenRequest(BaseModel):
    admin_password: str
    reason: str
    reopened_by: str = "관리자"


class ConfirmationQueueRequest(BaseModel):
    event_id: str
    version_id: str
    changes: dict[str, object]
    reason: str


class ConfirmationApprovalRequest(BaseModel):
    admin_password: str
    approved_by: str = "demo user"


class ConfirmationDecisionRequest(BaseModel):
    admin_password: str
    decision: Literal["rejected", "deferred", "needs_confirmation"]
    reason: str
    decided_by: str = "demo user"


class VoiceInputRequest(BaseModel):
    admin_password: str
    audio_text: str


class NormalizationRequest(BaseModel):
    admin_password: str


class NormalizationApprovalRequest(BaseModel):
    admin_password: str
    approved: bool = True


class InputAssistantPreviewRequest(BaseModel):
    admin_password: str
    text: str
    target_date: str | None = None
    selected_event_id: str | None = None


class TryPreviewRequest(BaseModel):
    title: str
    date: str
    end_date: str | None = None
    location: str = ""
    description: str = ""


class TryInsertRequest(TryPreviewRequest):
    admin_password: str


class TryStatusResponse(BaseModel):
    event_id: str


class InputAssistantApprovalRequest(BaseModel):
    admin_password: str
    approved_by: str = "관리자"
    event_id: str
    source_version_id: str
    changes: dict[str, object]
    original_text: str


_CALENDAR_CHANGE_FIELDS = ("summary", "location", "description", "start", "end")


def _input_assistant_changes(
    original: dict[str, object], proposed: dict[str, object]
) -> dict[str, object]:
    """Keep only actual Calendar field deltas; never replay the whole preview."""
    return {
        key: proposed[key]
        for key in _CALENDAR_CHANGE_FIELDS
        if key in proposed and key in original and proposed[key] != original[key]
    }


class ChangeNotificationRequest(BaseModel):
    event_id: str
    title: str = "(제목 없음)"
    change_type: Literal["director_changed", "cancelled", "changed"]
    recipients: list[str] = []
    director_email: str | None = None


class OpsRunRequest(BaseModel):
    trigger: Literal["manual", "scheduled", "sync", "reset", "classify"] = "manual"
    status: Literal["success", "failure"] = "success"
    failure_reason: str | None = None


def _settlement_authenticated(request: object) -> bool:
    # Starlette's Request is intentionally duck-typed to keep this helper small.
    cookies = getattr(request, "cookies", {})
    return hmac.compare_digest(str(cookies.get("omg_settlement", "")), settlement_token())


def _ops_authenticated(request: Request) -> bool:
    configured = os.getenv("ADMIN_PASSWORD", "")
    supplied = request.headers.get("X-Admin-Password", "")
    return bool(configured) and hmac.compare_digest(supplied, configured)


def _supplement_event(event_id: str) -> dict[str, object]:
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    event = next((item for item in snapshot.events if item.get("id") == event_id), None)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    return event


def _supplement_event_from_request(token: str) -> dict[str, object]:
    """Resolve a link's event without exposing token storage details in the route."""
    from sqlalchemy import select

    from .models import CalendarEvent, SupplementLink, SupplementRequest
    from .supplements import _hash

    with SessionLocal() as session:
        link = session.scalar(
            select(SupplementLink).where(SupplementLink.token_hash == _hash(token))
        )
        if link is None:
            raise HTTPException(status_code=404, detail="supplement link not found")
        request = session.get(SupplementRequest, link.supplement_request_id)
        if request is None:
            raise HTTPException(status_code=404, detail="supplement request not found")
        event = session.get(CalendarEvent, request.calendar_event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="event not found")
        return {
            "id": event.google_event_id,
            "summary": event.raw_title or "",
            "start": {"dateTime": event.raw_start.isoformat()},
            "location": event.raw_location or "",
            "description": event.raw_description or "",
        }


@app.post("/settlement/auth")
def settlement_auth(request: SettlementAuthRequest, response: Response) -> dict[str, str]:
    try:
        valid = verify_settlement_password(request.password)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="settlement authentication unavailable"
        ) from exc
    if not valid:
        raise HTTPException(status_code=401, detail="invalid settlement password")
    response.set_cookie("omg_settlement", settlement_token(), httponly=True, samesite="strict")
    return {"status": "authenticated"}


@app.get("/settlement/months")
def settlement_months_options() -> dict[str, object]:
    """Month list for the settlement index: status and event counts only, no money."""
    from .models import SettlementPeriod

    months = list(allowed_settlement_months())
    try:
        events = _sync_store.load().events
    except FileNotFoundError:
        events = []
    counts: dict[str, int] = {}
    for event in events:
        start = event.get("start") or {}
        day = str(start.get("date") or start.get("dateTime") or "")[:7]
        if day:
            counts[day] = counts.get(day, 0) + 1
    with SessionLocal() as session:
        periods = {
            period.period_month: period
            for period in session.scalars(select(SettlementPeriod))
        }
    overview = []
    for month in months:
        period = periods.get(month)
        history = ((period.calculation_snapshot or {}).get("close_history") or []) if period else []
        overview.append(
            {
                "month": month,
                "status": period.status if period else "draft",
                "event_count": counts.get(month, 0),
                "closed_at": period.closed_at.isoformat()
                if period and period.closed_at and period.status == "closed"
                else None,
                "reopen_count": len(history),
            }
        )
    return {"months": months, "overview": overview}


@app.get("/settlement/{period_month}")
def settlement_period(period_month: str, request: Request) -> dict[str, object]:
    try:
        validate_settlement_month(period_month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        authenticated = _settlement_authenticated(request)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="settlement authentication unavailable"
        ) from exc
    if not authenticated:
        raise HTTPException(status_code=401, detail="settlement authentication required")
    from sqlalchemy import select

    from .models import SettlementPeriod

    with SessionLocal() as session:
        period = session.scalar(
            select(SettlementPeriod).where(SettlementPeriod.period_month == period_month)
        )
        snapshot = period.calculation_snapshot if period and period.status == "closed" else None
        if snapshot is None:
            try:
                events = _sync_store.load().events
            except FileNotFoundError:
                events = []
            snapshot = calculate_settlement_from_events(period_month, events)
        elif period is not None:
            try:
                current = calculate_settlement_from_events(period_month, _sync_store.load().events)
                old_markers = {
                    (
                        item.get("event_id"),
                        item.get("version"),
                        item.get("etag"),
                        item.get("updated"),
                    )
                    for item in snapshot.get("event_evidence", [])
                }
                new_markers = {
                    (
                        item.get("event_id"),
                        item.get("version"),
                        item.get("etag"),
                        item.get("updated"),
                    )
                    for item in current.get("event_evidence", [])
                }
                if not old_markers:
                    old_markers = {
                        (
                            line.get("event_id"),
                            line.get("evidence", {}).get("version"),
                            line.get("evidence", {}).get("etag"),
                            line.get("evidence", {}).get("updated"),
                        )
                        for line in snapshot.get("lines", [])
                    }
                if old_markers != new_markers:
                    snapshot = {
                        **snapshot,
                        "post_close_changed": True,
                        "needs_review": [
                            *snapshot.get("needs_review", []),
                            {"reason": "마감 후 변경"},
                        ],
                    }
            except FileNotFoundError:
                pass
        review = SettlementReviewAgent().review(
            {key: value for key, value in snapshot.items() if key != "close_history"}
        )
        history = (
            ((period.calculation_snapshot or {}).get("close_history") or []) if period else []
        )
        return {
            "period_month": period_month,
            "close_history": [
                {key: value for key, value in item.items() if key != "snapshot"}
                for item in history
            ],
            "status": period.status if period else "draft",
            "snapshot": snapshot,
            "review_agent": review,
        }


@app.post("/settlement/{period_month}/close")
def close_settlement(
    period_month: str, request: Request, payload: SettlementCloseRequest
) -> dict[str, object]:
    try:
        authenticated = _settlement_authenticated(request)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="settlement authentication unavailable"
        ) from exc
    if not authenticated:
        raise HTTPException(status_code=401, detail="settlement authentication required")
    try:
        validate_settlement_month(period_month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        events = _sync_store.load().events
    except FileNotFoundError:
        events = []
    snapshot = calculate_settlement_from_events(period_month, events)
    if not snapshot["lines"]:
        raise HTTPException(status_code=422, detail="settlement has no calculable events")
    with SessionLocal.begin() as session:
        from .models import SettlementPeriod

        period = session.query(SettlementPeriod).filter_by(period_month=period_month).one_or_none()
        if period is not None and period.status == "closed":
            raise HTTPException(status_code=409, detail="settlement month is already closed")
        history = (
            list((period.calculation_snapshot or {}).get("close_history") or [])
            if period is not None
            else []
        )
        if period is None:
            period = SettlementPeriod(period_month=period_month, status="closed")
            session.add(period)
        else:
            period.status = "closed"
        snapshot = {**snapshot, "close_history": history}
        period.calculation_snapshot = snapshot
        period.closed_at = datetime.now(UTC)
        session.flush()
        return {
            "status": "closed",
            "period_id": period.id,
            "snapshot": snapshot,
            "review_agent": SettlementReviewAgent().review(
                {key: value for key, value in snapshot.items() if key != "close_history"}
            ),
        }


@app.post("/settlement/{period_month}/reopen")
def reopen_settlement(period_month: str, payload: SettlementReopenRequest) -> dict[str, object]:
    """Undo a month close: administrator only, reason required, history kept."""
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="reopen reason is required")
    try:
        validate_settlement_month(period_month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from .models import SettlementPeriod

    with SessionLocal.begin() as session:
        period = session.scalar(
            select(SettlementPeriod).where(SettlementPeriod.period_month == period_month)
        )
        if period is None or period.status != "closed":
            raise HTTPException(status_code=409, detail="settlement month is not closed")
        previous = dict(period.calculation_snapshot or {})
        history = list(previous.pop("close_history", None) or [])
        history.append(
            {
                "closed_at": period.closed_at.isoformat() if period.closed_at else None,
                "reopened_at": datetime.now(UTC).isoformat(),
                "reopened_by": payload.reopened_by[:100],
                "reason": reason[:500],
                "total_amount_manwon": previous.get("total_amount_manwon"),
                "quote_total_manwon": previous.get("quote_total_manwon"),
                "snapshot": previous,
            }
        )
        period.status = "review"
        period.closed_at = None
        # Keep the old close inside history; the live view recalculates while reopened.
        period.calculation_snapshot = {"close_history": history}
        return {
            "status": "review",
            "period_month": period_month,
            "reopen_count": len(history),
        }


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "database": "ok" if database_is_reachable() else "error",
        "sync": _sync_health.as_dict(),
    }


def _queue_payload(item: ConfirmationQueueItem) -> dict[str, object]:
    return {
        "id": item.id,
        "event_id": item.calendar_event_id,
        "version_id": item.source_version_id,
        "changes": item.proposed_changes,
        "reason": item.reason,
        "status": item.status,
        "attempt_count": item.attempt_count,
        "error": item.error_message,
    }


@app.get("/confirmation-queue")
def confirmation_queue(scope: Literal["pending", "all"] = "pending") -> dict[str, object]:
    with SessionLocal() as session:
        queue = ConfirmationQueue(session)
        items = queue.list_pending() if scope == "pending" else queue.list_all()
        payload = []
        for item in items:
            row = _queue_payload(item)
            event = session.get(CalendarEvent, item.calendar_event_id)
            changes = item.proposed_changes or {}
            row.update(
                {
                    "event_title": event.raw_title if event else None,
                    "event_start": event.raw_start.isoformat()
                    if event and event.raw_start
                    else None,
                    "google_event_id": event.google_event_id if event else None,
                    "change_plan": {
                        field: {
                            "before": mask_text(str(plan.get("before", ""))),
                            "after": mask_text(str(plan.get("after", ""))),
                        }
                        for field, plan in (changes.get("change_plan") or {}).items()
                        if isinstance(plan, dict) and plan.get("before") != plan.get("after")
                    },
                    "input_original": mask_text(str(changes.get("input_original", ""))),
                    "inputter": changes.get("inputter"),
                    "approval_route": changes.get("approval_route"),
                    "approval_reasons": changes.get("approval_reasons", []),
                    "source": "입력 비서"
                    if changes.get("input_assistant")
                    else ("보완 링크" if "change_plan" in changes else "에이전트 제안"),
                    "approved_by": item.approved_by,
                    "approved_at": item.approved_at.isoformat() if item.approved_at else None,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
            )
            payload.append(row)
        return {"status": "success", "count": len(payload), "items": payload}


@app.post("/confirmation-queue", status_code=201)
def create_confirmation_queue(payload: ConfirmationQueueRequest) -> dict[str, object]:
    from sqlalchemy import select

    with SessionLocal.begin() as session:
        event = session.get(CalendarEvent, payload.event_id)
        version = session.scalar(
            select(EventVersion).where(
                EventVersion.id == payload.version_id,
                EventVersion.calendar_event_id == payload.event_id,
            )
        )
        if event is None or version is None:
            raise HTTPException(status_code=404, detail="write-back source not found")
        item = ConfirmationQueue(session).enqueue(
            payload.event_id, payload.version_id, payload.changes, reason=payload.reason
        )
        return _queue_payload(item)


@app.post("/confirmation-queue/{queue_id}/approve")
def approve_confirmation_queue(
    queue_id: str, payload: ConfirmationApprovalRequest
) -> dict[str, object]:
    return _write_queue_item(
        queue_id, admin_password=payload.admin_password, approved_by=payload.approved_by
    )


def _write_queue_item(
    queue_id: str, *, admin_password: str | None, approved_by: str
) -> dict[str, object]:
    """Write one queue item; ``admin_password=None`` means policy (가) auto route."""
    with SessionLocal() as session:
        item = session.get(ConfirmationQueueItem, queue_id)
        if item is None:
            raise HTTPException(status_code=404, detail="confirmation queue item not found")
        event = session.get(CalendarEvent, item.calendar_event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="calendar event not found")
        if os.getenv("CALENDAR_WRITE_MODE", "fixture") == "fixture":
            writer: CalendarWriter = InMemoryCalendarWriter(
                {
                    event.google_event_id: {
                        "id": event.google_event_id,
                        "summary": event.raw_title or "",
                        "location": event.raw_location or "",
                        "description": event.raw_description or "",
                        "etag": event.google_etag,
                    }
                }
            )
        else:
            writer = GoogleCalendarWriter(GoogleCalendarSource().service, CALENDAR_ID)
        try:
            service = CalendarWritebackService(
                session, writer, limiter=calendar_write_limiter()
            )
            if admin_password is None:
                result = service.approve_automatic(queue_id, approved_by=approved_by)
            else:
                result = service.approve(
                    queue_id, admin_password=admin_password, approved_by=approved_by
                )
        except PermissionError as exc:
            raise HTTPException(
                status_code=403, detail="administrator authentication failed"
            ) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if result.status == "written":
            supplement = session.scalar(
                select(SupplementRequest).where(
                    SupplementRequest.input_payload["queue_id"].as_string() == queue_id
                )
            )
            if supplement is not None:
                from datetime import UTC, datetime

                supplement.status = "approved"
                supplement.approved_at = datetime.now(UTC)
                session.commit()
            _fixture_overrides[event.google_event_id] = {
                "summary": event.raw_title or "",
                "location": event.raw_location or "",
                "description": event.raw_description or "",
                "etag": event.google_etag,
                "extendedProperties": event.raw_extended_properties or {},
            }
        return {
            "status": result.status,
            "queue_id": result.queue_id,
            "version_number": result.version_number,
            "edit_id": result.edit_id,
            "attempt_count": result.attempt_count,
            "updated": result.updated,
            "etag": result.etag,
            "error": None if result.status == "written" else "write-back failed",
        }


@app.post("/confirmation-queue/{queue_id}/decision")
def decide_confirmation_queue(
    queue_id: str, payload: ConfirmationDecisionRequest
) -> dict[str, object]:
    """Record a non-writing administrator decision with its reason."""
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    with SessionLocal.begin() as session:
        item = session.get(ConfirmationQueueItem, queue_id)
        if item is None:
            raise HTTPException(status_code=404, detail="confirmation queue item not found")
        if item.status == "written":
            raise HTTPException(status_code=409, detail="written queue item cannot be changed")
        item.status = payload.decision
        item.error_message = f"{payload.reason}; 결정자={payload.decided_by}"
        return _queue_payload(item)


@app.post("/supplement/links", status_code=201)
def create_supplement_link(request: SupplementLinkRequest) -> dict[str, object]:
    # Policy (가) lets a link holder write safe fields, so minting links is admin-only.
    if not admin_password_matches(request.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    event = _supplement_event(request.event_id)
    return create_link(event, request.stage)


class TrySupplementLinkRequest(BaseModel):
    admin_password: str


@app.post("/try/calendar/{event_id}/supplement-link")
def try_supplement_link(event_id: str, payload: TrySupplementLinkRequest) -> dict[str, object]:
    """Demo backup: open the same link the mail carries, only for /try test events."""
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    with SessionLocal() as session:
        event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.google_event_id == event_id)
        )
        source = ((event.raw_extended_properties or {}).get("private") or {}).get(
            "omg_source"
        ) if event else None
        if event is None or source != "/try":
            raise HTTPException(status_code=404, detail="try event not found")
        # Reuse the stage the mailed link used so the same token comes back.
        mailed_stage = session.scalar(
            select(SupplementRequest.stage)
            .where(SupplementRequest.calendar_event_id == event.id)
            .order_by(SupplementRequest.created_at.desc())
        )
    link = create_link(_supplement_event(event_id), mailed_stage or "intake")
    return {"event_id": event_id, "token": link["token"], "path": f"/supplement/{link['token']}"}


@app.get("/supplement/{token}")
def get_supplement(token: str) -> dict[str, object]:
    try:
        event = _supplement_event_from_request(token)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        try:
            legacy_event = _supplement_event(token)
            link = create_link(legacy_event, "intake")
        except HTTPException:
            raise exc
        return RedirectResponse(url=f"/supplement/{link['token']}", status_code=307)  # type: ignore[return-value]
    return read_link(token, event)


@app.post("/supplement/{token}/preview")
def preview_supplement_input(token: str, request: SupplementTextRequest) -> dict[str, object]:
    event = _supplement_event_from_request(token)
    return preview_supplement(token, event, request.raw_text)


@app.post("/supplement/{token}/approve")
def approve_supplement_input(token: str, request: SupplementTextRequest) -> dict[str, object]:
    event = _supplement_event_from_request(token)
    result = approve_supplement(token, event, request.raw_text, inputter=request.inputter)
    if result.get("approval_route") == "auto" and result.get("queue_id"):
        written = _write_queue_item(
            str(result["queue_id"]),
            admin_password=None,
            approved_by=f"자동 반영(담당자 확인: {request.inputter})",
        )
        result["auto_write"] = written
        if written.get("status") == "written":
            result["status"] = "approved"
            result["calendar_writeback"] = True
            result["message"] = "캘린더에 반영했습니다"
        else:
            result["message"] = "자동 반영에 실패해 관리자 확인 큐로 넘겼습니다"
    return result


@app.post("/try/preview")
def try_preview(payload: TryPreviewRequest) -> dict[str, object]:
    """Classify (GPT + code checks) and review draft input without touching Calendar."""
    from .agents.analysis import analyze_event

    last_day = payload.end_date or payload.date
    exclusive_end = (datetime.fromisoformat(last_day) + timedelta(days=1)).date().isoformat()
    raw = {
        "id": "try-preview",
        "summary": payload.title,
        "location": payload.location,
        "description": payload.description,
        "start": {"date": payload.date},
        "end": {"date": exclusive_end},
    }
    analyzed = analyze_event(raw)
    normalized = analyzed["normalized"]
    reviewed = normalized.get("review", {})
    return {
        "status": "preview",
        "calendar_write": False,
        "raw": raw,
        "normalized": normalized,
        "review": reviewed,
        "evidence": normalized.get("evidence", {}),
        "source": normalized.get("source", "rules"),
        "confidence": normalized.get("confidence", {}),
        "missing": reviewed.get("missing", normalized.get("missing", [])),
        "checks": normalized.get("checks", []),
        "field_labels": normalized.get("field_labels", {}),
    }


@app.post("/try/calendar")
def try_add_to_calendar(payload: TryInsertRequest) -> dict[str, object]:
    """Insert into the allowlisted test calendar after administrator auth."""
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    end_date = (
        datetime.fromisoformat(payload.end_date or payload.date) + timedelta(days=1)
    ).date().isoformat()
    raw = {
        "summary": payload.title,
        "location": payload.location,
        "description": payload.description,
        "start": {"date": payload.date},
        "end": {"date": end_date},
        "extendedProperties": {"private": {"omg_source": "/try"}},
    }
    source: Any = GoogleCalendarSource() if os.getenv("CALENDAR_WRITE_MODE", "fake") == "live" else FakeCalendarSource()
    try:
        inserted = CalendarWriteService(source).insert(CALENDAR_ID, raw)
        if not inserted or not inserted.get("id"):
            raise RuntimeError("calendar provider returned no event id")
        # Use the provider's read-back as the canonical event for persistence
        # and pipeline processing, not the request body or a local placeholder.
        inserted = source.get_event(CALENDAR_ID, str(inserted["id"]))
    except Exception as exc:
        return {"status": "failed", "calendar_write": False, "source": "/try", "failure_reason": str(exc)[:200]}
    inserted = cast(dict[str, Any], inserted)
    event_id = str(inserted["id"])
    with SessionLocal.begin() as session:
        from .supplements import _event_from_store
        _event_from_store(session, inserted)
    _process_changed_event(inserted)
    return {"status": "동기화 대기 중", "event_id": event_id, "calendar_write": True,
            "source": "/try", "htmlLink": inserted.get("htmlLink"), "created": inserted.get("created")}


@app.get("/try/calendar/{event_id}/status")
def try_calendar_status(event_id: str) -> dict[str, object]:
    with SessionLocal() as session:
        event = session.scalar(select(CalendarEvent).where(CalendarEvent.google_event_id == event_id))
        if event is None:
            raise HTTPException(status_code=404, detail="try event not found")
        runs = session.scalars(
            select(AgentRun)
            .where(or_(AgentRun.calendar_event_id == event.id, AgentRun.calendar_event_id == event.google_event_id))
            .order_by(AgentRun.started_at)
        ).all()
        by_name = {run.agent_name: run for run in runs}
        stages = ["동기화 대기 중", "들어옴", "분류", "검수", "메일"]
        names = [None, "orchestrator", "collector_parser", "review_supplement", "supplement_request"]
        timestamps: dict[str, str | None] = {}
        for stage, name in zip(stages, names):
            finished = by_name[name].finished_at if name and name in by_name else None
            timestamps[stage] = finished.isoformat() if finished is not None else None
        current = "메일" if "supplement_request" in by_name else ("검수" if "review_supplement" in by_name else ("분류" if "collector_parser" in by_name else "들어옴"))
        missing = by_name.get("review_supplement")
        mail_reason = (
            "누락 없음"
            if missing and (missing.output_summary or {}).get("missing_count") == 0
            else ("메일 어댑터가 설정되지 않음" if missing else None)
        )
        inserted_at = cast(datetime | None, event.google_created_at or event.created_at)
        if inserted_at is None:
            raise HTTPException(status_code=500, detail="try event has no insertion timestamp")
        return {"event_id": event_id, "source": "/try", "inserted_at": inserted_at.isoformat(),
                "htmlLink": event.google_html_link, "stages": stages, "status": current, "stage_timestamps": timestamps,
                "mail_unnecessary_reason": mail_reason}


@app.get("/try/calendar/status")
def try_calendar_status_collection() -> dict[str, object]:
    with SessionLocal() as session:
        ids = session.scalars(select(CalendarEvent.google_event_id).where(CalendarEvent.raw_extended_properties["private"]["omg_source"].as_string() == "/try")).all()
    return {"events": [try_calendar_status(event_id) for event_id in ids]}


@app.post("/sync")
def sync_calendar(request: SyncRequest) -> dict[str, object]:
    """Run either the explicit fixture seam or the read-only OAuth source."""
    source = _fixture_source() if request.mode == "fixture" else GoogleCalendarSource()
    service = SyncService(source, _sync_store, mode=request.mode)
    with SessionLocal() as session:
        try_event_ids = set(
            session.scalars(
                select(CalendarEvent.google_event_id).where(
                    CalendarEvent.raw_extended_properties["private"]["omg_source"].as_string() == "/try"
                )
            ).all()
        )
    try:
        result = service.sync(CALENDAR_ID, required_event_ids=try_event_ids if request.mode == "live" else None)
    except ConnectionRequiredError as exc:
        _sync_health.failure(exc)
        detail = (
            "oauth-approval-required"
            if "oauth-approval-required" in str(exc)
            else "connection-required"
        )
        raise HTTPException(status_code=503, detail=detail) from exc
    except Exception as exc:
        _sync_health.failure(exc)
        raise HTTPException(status_code=502, detail="calendar synchronization failed") from exc
    _record_sync_success(result.synced_at)
    for event in result.changed_events or []:
        _process_changed_event(event)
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
        "range_start": snapshot.range_start,
        "range_end": snapshot.range_end,
        "event_ids": sorted(snapshot.event_ids),
        "events": snapshot.events,
        "parser_inputs": snapshot.parser_inputs,
        "limitations": snapshot.limitations,
    }


@app.get("/board/events")
def read_board_events(
    category: Literal["all", "중계", "음향", "송출", "비업무"] = "all",
    status: Literal["all", "확정", "예정", "취소예정", "취소", "초안"] = "all",
    needs_normalization: bool = False,
) -> dict[str, object]:
    """Project the temporary sync snapshot into a read-only board contract."""
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    events: list[dict[str, object]] = []
    for raw in snapshot.events:
        if not event_is_auto_classifiable(raw) and not is_manually_normalized(raw.get("id")):
            normalized = raw_event_projection(raw)
        else:
            normalized = analyze_event(raw)["normalized"]
        if needs_normalization and not (
            normalized.get("source") in {"rules", "rules_fallback"}
            or normalized.get("missing")
            or normalized.get("checks")
            or normalized.get("category") in {None, "미분류"}
            or (
                normalized.get("review_status") == "not_normalized"
                and normalized.get("category") == "중계"
            )
        ):
            continue
        if category != "all" and normalized["category"] != category:
            continue
        if status != "all" and normalized["status"] != status:
            continue
        start = raw.get("start", {})
        date = start.get("date", start.get("dateTime", "")) if isinstance(start, dict) else start
        raw_checks = normalized.get("checks", [])
        evidence_map = normalized.get("evidence", {})
        checks: list[dict[str, object]] = []
        if isinstance(raw_checks, list):
            for item in raw_checks:
                if not isinstance(item, dict):
                    continue
                check = dict(item)
                field = check.get("field")
                evidence = evidence_map.get(field) if isinstance(evidence_map, dict) else None
                if isinstance(evidence, dict):
                    check["evidence"] = evidence.get("evidence") or evidence.get("value")
                elif evidence is not None:
                    check["evidence"] = evidence
                checks.append(check)
        classification_source = normalized.get("source")
        if classification_source not in {"gpt", "rules", "rules_fallback"}:
            classification_source = "rules"
        events.append(
            {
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
                    "missing_count": len(normalized.get("missing", []) or []),
                    "check_count": len(checks),
                    "checks": checks,
                    "review_status": normalized.get("review_status"),
                    "title_status": normalized.get("title_status", normalized.get("status")),
                    "classification_source": classification_source,
                },
                "source": {"event_id": raw["id"], "title": raw.get("summary", ""), "date": date},
            }
        )
    events.sort(key=lambda event: (str(event["date"]), str(event["event_id"])))
    return {
        "status": "success",
        "count": len(events),
        "total_count": snapshot.count,
        "category": category,
        "filter_status": status,
        "needs_normalization": needs_normalization,
        "events": events,
    }


@app.get("/board/new")
def read_new_events() -> dict[str, object]:
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    events = []
    for raw in snapshot.events:
        if not event_is_auto_classifiable(raw):
            continue
        private = (
            raw.get("extendedProperties", {}).get("private", {})
            if isinstance(raw.get("extendedProperties"), dict)
            else {}
        )
        # /try is a write test, not a synchronized incoming-event queue item.
        if isinstance(private, dict) and private.get("omg_source") == "/try":
            continue
        events.append(
            {
                "event_id": raw.get("id"),
                "title": raw.get("summary", "(제목 없음)"),
                "received_at": raw.get("updated") or raw.get("created"),
                "source": "캘린더 직접 입력",
                "stage": "분류",
            }
        )
    events.sort(key=lambda item: str(item["received_at"]), reverse=True)
    events.sort(key=lambda item: str(item["received_at"]), reverse=True)
    return {
        "events": events,
        "last_synced_at": snapshot.synced_at,
    }


@app.get("/board/events/{event_id}", response_model=None)
def read_event_detail(event_id: str) -> dict[str, object] | JSONResponse:
    """Return one immutable raw event plus its parser projection."""
    try:
        snapshot = _sync_store.load()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="no synchronization snapshot") from exc
    raw = next((event for event in snapshot.events if event.get("id") == event_id), None)
    if raw is None:
        return _event_not_found(event_id)
    override = _fixture_overrides.get(event_id)
    if override:
        raw = {**raw, **override}
    parsed = (
        {"raw": raw, "normalized": raw_event_projection(raw)}
        if not event_is_auto_classifiable(raw) and not is_manually_normalized(event_id)
        else analyze_event(raw)
    )
    normalized = parsed["normalized"]
    with SessionLocal() as session:
        runs = session.scalars(
            select(AgentRun).where(AgentRun.calendar_event_id == event_id)
            .order_by(AgentRun.started_at, AgentRun.created_at)
        ).all()
        calendar_event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.google_event_id == event_id)
        )
        event_db_id = calendar_event.id if calendar_event else event_id
        requests = session.scalars(
            select(SupplementRequest).where(SupplementRequest.calendar_event_id == event_db_id)
            .order_by(SupplementRequest.created_at, SupplementRequest.id)
        ).all()
        confirmations = session.scalars(
            select(ConfirmationQueueItem).where(
                ConfirmationQueueItem.calendar_event_id == event_db_id
            ).order_by(ConfirmationQueueItem.created_at, ConfirmationQueueItem.id)
        ).all()
        processing_runs = [project_agent_run(run) for run in runs]
        supplement_records = [
            {
                "id": request.id,
                "stage": request.stage,
                "status": request.status,
                "missing_items": request.missing_items or [],
                "created_at": request.created_at.isoformat() if request.created_at else None,
                "response_at": request.response_at.isoformat() if request.response_at else None,
                "approved_at": request.approved_at.isoformat() if request.approved_at else None,
            }
            for request in requests
        ]
        confirmation_records = [
            {
                "id": item.id,
                "status": item.status,
                "reason": item.reason,
                "created_at": item.created_at.isoformat() if item.created_at else None,
                "approved_at": item.approved_at.isoformat() if item.approved_at else None,
                "approved_by": item.approved_by,
            }
            for item in confirmations
        ]
        timeline = _event_timeline(
            processing_runs, supplement_records, confirmation_records, normalized
        )
    return {
        "source": {
            "event_id": event_id,
            "title": raw.get("summary", ""),
            "date": raw.get("start", {}),
            "end": raw.get("end", {}),
            "html_link": raw.get("htmlLink"),
            "location": raw.get("location", ""),
            "description": raw.get("description", ""),
        },
        "raw": parsed["raw"],
        "normalized": normalized,
        "summary": {
            "status": normalized.get("status"),
            "title_status": normalized.get("title_status", normalized.get("status")),
            "review_status": normalized.get("review_status"),
            "category": normalized.get("category"),
            "missing": normalized.get("missing", []),
            "missing_count": len(normalized.get("missing", []) or []),
            "checks": normalized.get("checks", []),
            "flags": normalized.get("flags", []),
            "classification_source": normalized.get("source"),
        },
        "agent_runs": processing_runs,
        "supplement_requests": supplement_records,
        "confirmation_items": confirmation_records,
        "timeline": timeline,
    }


def _event_timeline(
    runs: list[dict[str, Any]], supplements: list[dict[str, Any]],
    confirmations: list[dict[str, Any]], normalized: dict[str, Any],
) -> list[dict[str, Any]]:
    """Project persisted records into the detail screen's lifecycle timeline."""
    def run_for(*names: str) -> dict[str, Any] | None:
        matches = [
            run for run in runs
            if run.get("agent_name") in names
            or run.get("trigger_type") in names
            or run.get("output_summary", {}).get("execution") in names
        ]
        return matches[-1] if matches else None

    def run_state(run: dict[str, Any] | None, *, started_at: bool = False) -> tuple[str, str | None]:
        if run is None:
            return "pending", None
        status = str(run.get("status") or "success")
        at = run.get("started_at") if started_at else run.get("finished_at") or run.get("started_at")
        return ("completed" if status == "success" else status), at

    sync_run = runs[0] if runs else None
    classification_run = run_for("classification", "collector_parser")
    review_run = run_for("review", "review_supplement")
    supplement = supplements[-1] if supplements else None
    approval = confirmations[-1] if confirmations else None
    stages = [
        ("동기화", "sync", run_state(sync_run, started_at=True)),
        ("분류", "classification", run_state(classification_run)),
        ("검수", "review", run_state(review_run)),
        ("보완 메일", "supplement_mail", ("completed", supplement.get("created_at")) if supplement else ("pending", None)),
        ("사람 승인", "human_approval", ("completed", approval.get("approved_at") or approval.get("created_at")) if approval and approval.get("status") in {"approved", "written"} else ("pending", None)),
        ("캘린더 반영", "calendar_writeback", ("completed", approval.get("approved_at") or approval.get("created_at")) if approval and approval.get("status") == "written" else ("pending", None)),
    ]
    result = []
    for label, key, (status, at) in stages:
        result.append({
            "key": key,
            "label": label,
            "status": status,
            "at": at,
        })
    return result


def _event_not_found(event_id: str) -> JSONResponse:
    content = {"detail": "event not found", "event_id": event_id}
    return JSONResponse(status_code=404, content=content)


@app.post("/board/events/{event_id}/normalize")
def normalize_event(event_id: str, payload: NormalizationRequest) -> dict[str, object]:
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    try:
        raw = next(event for event in _sync_store.load().events if event.get("id") == event_id)
    except (FileNotFoundError, StopIteration) as exc:
        raise HTTPException(status_code=404, detail="event not found") from exc
    from .agents.analysis import analyze_event, mark_manually_normalized

    previous = raw_event_projection(raw) if not is_manually_normalized(event_id) else (
        analyze_event(raw)["normalized"]
    )
    analyzed = analyze_event(raw)["normalized"]
    _record_manual_normalization_runs(event_id, analyzed)
    # The result is stored in the app (not in the Calendar text); the event is
    # treated as normalized from now on.  Calendar text changes still require
    # a separate human-approved write-back.
    mark_manually_normalized(event_id)
    proposal = {
        "event_id": event_id,
        "previous": previous,
        "next": analyzed,
        "missing": analyzed.get("missing", []),
        "checks": analyzed.get("checks", []),
        "source": analyzed.get("source"),
        "calendar_updated": False,
        "saved_in_app": True,
        "status": "pending_approval",
    }
    _normalization_proposals[event_id] = proposal
    return proposal


def _record_manual_normalization_runs(event_id: str, normalized: dict[str, object]) -> None:
    """Persist classification and review records for a manual execution."""
    source = str(normalized.get("source") or "rules")
    provider = "LLM" if source == "gpt" else "규칙 대체"
    caught = normalized.get("caught_errors")
    caught_errors = caught if isinstance(caught, list) else []
    reason = "; ".join(
        str(item.get("detail") or item.get("reason"))
        for item in caught_errors if isinstance(item, dict)
    )[:500]
    review = normalized.get("review")
    missing_count = len(review.get("missing", [])) if isinstance(review, dict) else 0
    check_count = len(review.get("checks", [])) if isinstance(review, dict) else 0
    now = datetime.now(UTC)
    with SessionLocal.begin() as session:
        for agent_name, execution, extra in (
            ("collector_parser", "classification", {"source": source}),
            ("review_supplement", "review", {"missing_count": missing_count, "check_count": check_count}),
        ):
            session.add(AgentRun(
                agent_name=agent_name,
                trigger_type="manual_normalization",
                calendar_event_id=event_id,
                status="caught_error" if caught_errors else "success",
                started_at=now,
                finished_at=now,
                input_summary={"event_id": event_id, "execution": "manual_normalization"},
                output_summary={
                    "event_id": event_id,
                    "execution": execution,
                    "provider": provider,
                    "caught_error": bool(caught_errors),
                    "reason": reason or None,
                    **extra,
                },
                error_message=reason or None,
            ))


@app.get("/board/events/{event_id}/supplements")
def read_event_supplements(event_id: str) -> dict[str, object]:
    """Return masked supplement delivery history and the latest input link."""
    with SessionLocal() as session:
        deliveries = session.scalars(select(NotificationDelivery).where(
            NotificationDelivery.calendar_event_id == event_id
        ).order_by(NotificationDelivery.created_at.desc())).all()
        request = session.scalar(select(SupplementRequest).join(
            CalendarEvent, SupplementRequest.calendar_event_id == CalendarEvent.id
        ).where(CalendarEvent.google_event_id == event_id).order_by(SupplementRequest.created_at.desc()))
        link = session.scalar(select(SupplementLink).where(
            SupplementLink.supplement_request_id == request.id
        ).order_by(SupplementLink.created_at.desc())) if request else None
        items = [{
            "recipient": item.recipient_email,
            "sent_at": item.sent_at.isoformat() if item.sent_at else None,
            "responded_at": item.responded_at.isoformat() if item.responded_at else None,
            "status": item.delivery_status,
            "error": item.error_message,
        } for item in deliveries]
        return {
            "status": "success", "count": len(items), "items": items,
            "request": {
                "status": request.status, "stage": request.stage,
                "link": f"/supplement/{link.token_value}" if link and link.token_value else None,
            } if request else None,
        }


@app.post("/board/events/{event_id}/supplement-request")
def send_event_supplement_request(event_id: str, payload: NormalizationRequest) -> dict[str, object]:
    """Send through the configured guarded adapter after admin authentication."""
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    try:
        raw = next(event for event in _sync_store.load().events if event.get("id") == event_id)
    except (FileNotFoundError, StopIteration) as exc:
        raise HTTPException(status_code=404, detail="event not found") from exc
    analyzed = analyze_event(raw)["normalized"]
    with SessionLocal.begin() as session:
        link = create_link(raw, "intake", db_session=session)
        request = session.get(SupplementRequest, link["request_id"])
        link_base_url = os.getenv("MAIL_LINK_BASE_URL", "").strip().rstrip("/") or "http://localhost:3000"
        body = supplement_body(
            event_title=str(raw.get("summary", "(제목 없음)")),
            start_date=str((raw.get("start") or {}).get("dateTime") or (raw.get("start") or {}).get("date") or "확인 필요"),
            missing=[item for item in analyzed.get("missing", []) if isinstance(item, dict)],
            token=str(link["token"]),
            link_base_url=link_base_url,
        )
        result = _runtime_mail_service.send(
            session=session,
            subject=f"보완 요청: {raw.get('summary', '(제목 없음)')}",
            body=body,
            candidates=_mail_candidates(raw),
            supplement_request_id=request.id if request else None,
            calendar_event_id=event_id,
        )
        return {
            "status": result.outcome.value, "event_id": event_id,
            "request_id": request.id if request else None,
            "delivery_id": result.delivery_id, "recipient": mask_email(result.recipient),
            "link": supplement_link(str(link["token"]), base_url=link_base_url),
            "body": body,
            "mail_payload": fake_mail_payload(result.provider_message_id),
        }


@app.post("/board/events/{event_id}/normalize/approve")
def approve_normalization(
    event_id: str, payload: NormalizationApprovalRequest
) -> dict[str, object]:
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    proposal = _normalization_proposals.get(event_id)
    if proposal is None:
        raise HTTPException(status_code=404, detail="normalization proposal not found")
    if not payload.approved:
        proposal["status"] = "rejected"
        proposal["calendar_updated"] = False
        proposal.pop("calendar_read_back", None)
        return proposal

    next_normalized = proposal["next"]
    if not isinstance(next_normalized, dict):
        raise HTTPException(status_code=500, detail="invalid normalization proposal")
    try:
        current = next(event for event in _sync_store.load().events if event.get("id") == event_id)
    except (FileNotFoundError, StopIteration) as exc:
        raise HTTPException(status_code=404, detail="event not found") from exc
    existing_properties = current.get("extendedProperties")
    extended_properties = dict(existing_properties) if isinstance(existing_properties, dict) else {}
    private_properties = extended_properties.get("private")
    private = dict(private_properties) if isinstance(private_properties, dict) else {}
    private["omg_normalized"] = next_normalized
    private["omg_normalization_status"] = "approved"
    extended_properties["private"] = private
    _fixture_overrides[event_id] = {"extendedProperties": extended_properties}
    read_back = next(
        event
        for event in _fixture_source().fetch_events(CALENDAR_ID)
        if event.get("id") == event_id
    )
    proposal["status"] = "approved"
    # Only the local fixture seam was updated here; never report a Calendar write.
    proposal["calendar_updated"] = False
    proposal["saved_in_app"] = True
    proposal["fixture_read_back"] = read_back
    return proposal


@app.get("/agent-runs")
def read_agent_runs(event_id: str | None = None, status: str | None = None) -> dict[str, object]:
    """Return safe, chronological processing records for the log screen."""
    from sqlalchemy import select

    with SessionLocal() as session:
        query = select(AgentRun).order_by(AgentRun.started_at, AgentRun.created_at)
        if event_id:
            query = query.where(AgentRun.calendar_event_id == event_id)
        rows = session.scalars(query.limit(200)).all()
        projected = [project_agent_run(run) for run in rows]
        if status:
            projected = [
                run
                for run in projected
                if run.get("status") == status
                or (status == "caught_error" and run.get("output_summary", {}).get("caught_error"))
            ]
        return {
            "status": "success",
            "status_filter": status,
            "count": len(projected),
            "runs": projected,
        }


def _require_ops(request: Request) -> None:
    if not _ops_authenticated(request):
        raise HTTPException(status_code=401, detail="admin authentication required")


def _ops_events() -> list[dict[str, object]]:
    try:
        return [event for event in _sync_store.load().events if event_is_auto_classifiable(event)]
    except FileNotFoundError:
        return []


@app.get("/ops/summary")
def read_ops_summary(request: Request) -> dict[str, object]:
    _require_ops(request)
    with SessionLocal() as session:
        return ops_summary(
            events=_ops_events(),
            parser=CalendarParser(),
            session=session,
            last_synced_at=_sync_health.last_synced_at,
        )


@app.get("/ops/schedule")
def read_ops_schedule(request: Request) -> dict[str, object]:
    _require_ops(request)
    return {
        "timezone": "Asia/Seoul",
        "schedules": schedule_definitions(),
        "execution_endpoint": "/ops/schedule/{name}/run",
        "manual_run_available": True,
    }


@app.post("/ops/schedule/{schedule_name}/run", status_code=201)
def run_ops_schedule(schedule_name: str, request: Request) -> dict[str, object]:
    """Execute one configured schedule immediately, using the normal run path."""
    _require_ops(request)
    if schedule_name not in {str(item["name"]) for item in schedule_definitions()}:
        raise HTTPException(status_code=404, detail="unknown operations schedule")
    return create_ops_run(OpsRunRequest(trigger="scheduled"), request)


@app.get("/ops/runs")
def read_ops_runs(request: Request) -> dict[str, object]:
    _require_ops(request)
    with SessionLocal() as session:
        runs = session.scalars(select(OpsRun).order_by(OpsRun.started_at.desc()).limit(200)).all()
        return {"status": "success", "count": len(runs), "runs": [project_run(run) for run in runs]}


@app.post("/ops/runs", status_code=201)
def create_ops_run(payload: OpsRunRequest, request: Request) -> dict[str, object]:
    _require_ops(request)
    started = datetime.now(UTC)
    with SessionLocal.begin() as session:
        data = ops_summary(
            events=_ops_events(),
            parser=CalendarParser(),
            session=session,
            last_synced_at=_sync_health.last_synced_at,
        )
        briefing = build_briefing(data)
        admin_email = os.getenv("ADMIN_EMAIL", "").strip()
        delivery = _mail_service().send(
            session=session,
            subject="OMG 운영 브리핑",
            body=briefing,
            candidates=[RecipientCandidate("admin", admin_email)],
        )
        mail_payload = fake_mail_payload(delivery.provider_message_id)
        previous = session.scalar(
            select(OpsRun)
            .where(OpsRun.trigger_type == payload.trigger)
            .order_by(OpsRun.started_at.desc())
        )
        recovered = (
            payload.status == "success" and previous is not None and previous.status == "failure"
        )
        status = "recovered" if recovered else payload.status
        reason = (
            previous.failure_reason
            if recovered and previous is not None
            else payload.failure_reason
        )
        alert = (
            payload.status == "failure"
            or recovered
            or delivery.outcome != "sent"
            or data["caught_error_count_24h"] > 0
            or data["llm_failure_rate"] > 0.5
        )
        finished = datetime.now(UTC)
        run = OpsRun(
            run_type="ops_briefing",
            trigger_type=payload.trigger,
            status=status,
            started_at=started,
            finished_at=finished,
            duration_ms=max(0, int((finished - started).total_seconds() * 1000)),
            failure_reason=reason[:2000] if reason else None,
            briefing=briefing,
            result={
                "summary": data,
                "mail_adapter": os.getenv("MAIL_ADAPTER", "fake"),
                "source_writes": 0,
                "mail": {
                    "outcome": delivery.outcome.value,
                    "recipient": mask_email(delivery.recipient),
                    "delivery_id": delivery.delivery_id,
                    "payload_recorded": mail_payload is not None,
                },
            },
            alert=alert,
        )
        session.add(run)
        session.flush()
        return {"status": "recorded", "alert": alert, "run": project_run(run)}


@app.post("/notifications/change", status_code=201)
def create_change_notification(payload: ChangeNotificationRequest) -> dict[str, object]:
    """Execute the change-notification graph path and return its queued targets."""
    with SessionLocal.begin() as session:
        result = _runtime_graph.invoke(
            {
                "event": {"id": payload.event_id, "summary": payload.title},
                "session": session,
                "trigger_type": "change_notification",
                "change_notification": payload.model_dump(),
                "notification_everyone": payload.recipients,
                "notification_director_email": payload.director_email
                or os.getenv("MANGYU_DIRECTOR_EMAIL", "mangyu@example.com"),
            }
        )
        notification = result.get("notification_result")
        if notification is None:
            raise HTTPException(status_code=500, detail="notification path did not run")
        return {
            "status": "queued",
            "event_id": notification.event_id,
            "change_type": notification.change_type,
            "recipients": notification.recipients,
            "subject": notification.subject,
        }


@app.post("/input-assistant/voice")
def voice_input(payload: VoiceInputRequest) -> dict[str, object]:
    """Deterministic voice seam; production STT can replace audio_text later."""
    if os.getenv("VOICE_INPUT_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        raise HTTPException(status_code=404, detail="voice input disabled")
    try:
        _voice_service.limit = int(os.getenv("VOICE_HOURLY_LIMIT", "10"))
        transcript = _voice_service.transcribe(payload.admin_password, payload.audio_text)
    except VoiceRateLimitError as exc:
        raise HTTPException(status_code=429, detail="voice input hourly limit exceeded") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="administrator authentication failed") from exc
    return {"status": "preview", "transcript": transcript, "calendar_writeback": False}


@app.post("/input-assistant/audio")
async def input_assistant_audio(
    admin_password: str = Form(...), audio: UploadFile = File(...)
) -> dict[str, object]:
    """Accept a MediaRecorder blob without persisting the binary audio."""
    if not admin_password_matches(admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    if os.getenv("VOICE_INPUT_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        raise HTTPException(status_code=404, detail="voice input disabled; use text input")
    audio_adapter: GeminiAdapter | None = None
    try:
        _voice_service.limit = int(os.getenv("VOICE_HOURLY_LIMIT", "10"))
        _voice_service.check_available(admin_password)
        raw_audio = await audio.read()
        try:
            provider = provider_from_environment()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if provider == "gemini":
            key = os.getenv("GEMINI_API_KEY", "")
            if not key:
                raise RuntimeError("Gemini is not configured; use text input")
            audio_adapter = GeminiAdapter(
                key,
                os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
                os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
            )
            transcript, _change = audio_adapter.transcribe_and_extract(
                raw_audio, filename=audio.filename or "recording.webm"
            )
        else:
            from .llm_openai import openai_configured

            if not openai_configured():
                raise RuntimeError("OpenAI speech recognition is not configured; use text input")
            from .llm_openai import LLMUnavailable
            from .llm_openai import transcribe as openai_transcribe

            try:
                transcript = openai_transcribe(
                    raw_audio, filename=audio.filename or "recording.webm"
                )
            except LLMUnavailable as exc:
                raise RuntimeError("음성 인식에 실패했습니다. 텍스트로 입력해 주세요.") from exc
        _voice_service.transcribe(admin_password, transcript)
        return {
            "status": "transcript",
            "transcript": transcript,
            "calendar_writeback": False,
            "fallback_reason": getattr(audio_adapter, "fallback_reason", None),
        }
    except VoiceRateLimitError as exc:
        raise HTTPException(status_code=429, detail="voice input hourly limit exceeded") from exc
    except GeminiRequestError as exc:
        reason = getattr(audio_adapter, "fallback_reason", None)
        raise HTTPException(status_code=503, detail=reason or str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        await audio.close()


def _assistant_events() -> list[dict[str, object]]:
    try:
        return list(_sync_store.load().events)
    except FileNotFoundError:
        return []


@app.post("/input-assistant/preview")
def input_assistant_preview(payload: InputAssistantPreviewRequest) -> dict[str, object]:
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    from datetime import date

    from sqlalchemy import select

    from .supplements import _event_from_store

    target = date.fromisoformat(payload.target_date) if payload.target_date else None
    try:
        provider = provider_from_environment()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if provider == "gemini":
        key = os.getenv("GEMINI_API_KEY", "")
        extractor: ExtractionAdapter | None = (
            GeminiAdapter(
                key,
                os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
                os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
            )
            if key
            else None
        )
    else:
        from .llm_openai import openai_configured

        key = "configured" if openai_configured() else ""
        extractor = (
            OpenAIExtractionAdapter(key) if key else None
        )
    try:
        result = InputAssistant(openai_key=key, extractor=extractor).preview(
            _assistant_events(),
            payload.text,
            target_date=target,
            selected_event_id=payload.selected_event_id,
        )
    except Exception as exc:
        # Provider errors are a user-confirmation/fallback state, never a 500.
        result = InputAssistant(openai_key="").preview(
            _assistant_events(),
            payload.text,
            target_date=target,
            selected_event_id=payload.selected_event_id,
        )
        result["fallback_reason"] = (
            f"Gemini {exc.status_code} 재시도 후 fallback 모델 실패, 규칙 파서로 전환"
            if isinstance(exc, GeminiRequestError)
            else "Gemini 요청 실패, 규칙 파서로 전환"
        )
        if isinstance(exc, GeminiRequestError):
            logging.getLogger("input_assistant").warning(
                "Gemini HTTP error status=%s body=%s", exc.status_code, exc.body[:300]
            )
        else:
            logging.getLogger("input_assistant").warning(
                "Gemini request failed: %s", str(exc)[:200]
            )
    if result.get("status") == "preview":
        with SessionLocal.begin() as session:
            event = _event_from_store(session, result["event"])
            version = session.scalar(
                select(EventVersion)
                .where(EventVersion.calendar_event_id == event.id)
                .order_by(EventVersion.version_number.desc())
            )
            result["event_id"] = event.id
            result["source_version_id"] = version.id if version else None
            now = datetime.now(UTC)
            session.add(
                AgentRun(
                    agent_name="input_assistant",
                    trigger_type="input_assistant",
                    calendar_event_id=event.id,
                    event_version_id=version.id if version else None,
                    status="success",
                    started_at=now,
                    finished_at=now,
                    input_summary={"text_length": len(payload.text)},
                    output_summary=safe_log_payload(result),
                )
            )
    return result


@app.post("/input-assistant/approve")
def input_assistant_approve(payload: InputAssistantApprovalRequest) -> dict[str, object]:
    if not admin_password_matches(payload.admin_password):
        raise HTTPException(status_code=403, detail="administrator authentication failed")
    if "확인 필요" in repr(payload.changes):
        raise HTTPException(status_code=409, detail="확인 필요 필드를 먼저 수정한 뒤 승인하세요.")
    with SessionLocal() as session:
        source_version = session.get(EventVersion, payload.source_version_id)
        if source_version is None or source_version.calendar_event_id != payload.event_id:
            raise HTTPException(status_code=404, detail="write-back source not found")
        calendar_changes = _input_assistant_changes(source_version.raw_snapshot, payload.changes)
        item = ConfirmationQueue(session).enqueue(
            payload.event_id,
            payload.source_version_id,
            {
                **calendar_changes,
                "input_assistant": True,
                "input_original": payload.original_text,
            },
            reason="입력 비서 승인",
        )
        session.commit()
        queue_id = item.id
    approval = approve_confirmation_queue(
        queue_id,
        ConfirmationApprovalRequest(
            admin_password=payload.admin_password, approved_by=payload.approved_by
        ),
    )
    return {**approval, "source": "입력 비서", "original_text_saved": True}


@app.get("/master/people")
def read_people_master() -> dict[str, object]:
    """Read the synthetic fixture until the approved DB migration exists."""
    import json

    people = json.loads(_PEOPLE_PATH.read_text(encoding="utf-8"))
    return {"status": "success", "source": "fixture", "people": people}
