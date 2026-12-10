"""Approval-gated calendar write-back with version and audit history."""

from __future__ import annotations

import hashlib
import hmac
import os
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    AgentRun,
    CalendarEvent,
    ConfirmationQueueItem,
    EventChangeLink,
    EventVersion,
)


class CalendarWriter(Protocol):
    def update(self, event_id: str, changes: dict[str, Any], etag: str) -> dict[str, Any]: ...


class CalendarWriteError(RuntimeError):
    pass


class InMemoryCalendarWriter:
    """Deterministic fixture writer; never contacts an external calendar."""

    def __init__(self, events: dict[str, dict[str, Any]], failures: int = 0) -> None:
        self.events = deepcopy(events)
        self.failures = failures
        self.calls = 0

    def update(self, event_id: str, changes: dict[str, Any], etag: str) -> dict[str, Any]:
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise CalendarWriteError("calendar write failed")
        event = self.events[event_id]
        if event.get("etag") != etag:
            raise CalendarWriteError("calendar event changed; confirmation required again")
        event.update(deepcopy(changes))
        event["etag"] = f"etag-{self.calls + 1}"
        return deepcopy(event)


class GoogleCalendarWriter:
    """Google Calendar update adapter; credentials remain server-side."""

    def __init__(self, service: Any, calendar_id: str) -> None:
        self.service = service
        self.calendar_id = calendar_id

    def update(self, event_id: str, changes: dict[str, Any], etag: str) -> dict[str, Any]:
        request = self.service.events().patch(
            calendarId=self.calendar_id,
            eventId=event_id,
            body=deepcopy(changes),
            sendUpdates="none",
        )
        # google-api-python-client exposes the underlying HTTP request headers.
        request.headers["If-Match"] = etag
        try:
            return request.execute()
        except Exception as exc:
            raise CalendarWriteError("calendar write failed") from exc


@dataclass(frozen=True)
class WritebackResult:
    status: str
    queue_id: str
    version_number: int | None = None
    edit_id: str | None = None
    attempt_count: int = 0
    extended_properties: dict[str, Any] | None = None
    updated: str | None = None
    etag: str | None = None


class ConfirmationQueue:
    def __init__(self, session: Session) -> None:
        self.session = session

    def enqueue(
        self, event_id: str, version_id: str, changes: dict[str, Any], *, reason: str
    ) -> ConfirmationQueueItem:
        key = hashlib.sha256(repr(sorted(changes.items())).encode()).hexdigest()
        existing = self.session.scalar(
            select(ConfirmationQueueItem).where(
                ConfirmationQueueItem.calendar_event_id == event_id,
                ConfirmationQueueItem.proposal_key == key,
            )
        )
        if existing is not None:
            return existing
        item = ConfirmationQueueItem(
            calendar_event_id=event_id,
            source_version_id=version_id,
            proposal_key=key,
            proposed_changes=deepcopy(changes),
            reason=reason,
            status="pending",
        )
        self.session.add(item)
        self.session.flush()
        return item

    def list_all(self, limit: int = 100) -> list[ConfirmationQueueItem]:
        return list(
            self.session.scalars(
                select(ConfirmationQueueItem)
                .order_by(ConfirmationQueueItem.created_at.desc())
                .limit(limit)
            )
        )

    def list_pending(self) -> list[ConfirmationQueueItem]:
        return list(
            self.session.scalars(
                select(ConfirmationQueueItem)
                .where(
                    ConfirmationQueueItem.status.in_(
                        ("pending", "write_failed", "needs_confirmation", "deferred")
                    )
                )
                .order_by(ConfirmationQueueItem.created_at)
            )
        )


def _admin_password_matches(candidate: str) -> bool:
    configured = os.getenv("ADMIN_PASSWORD")
    return bool(configured) and hmac.compare_digest(candidate, str(configured))


def admin_password_matches(candidate: str) -> bool:
    """Public, constant-time gate for non-writing queue decisions."""
    return _admin_password_matches(candidate)


def _diff(before: dict[str, Any], after: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {
        key: {"from": before.get(key), "to": after.get(key)}
        for key in keys
        if before.get(key) != after.get(key)
    }


class CalendarWritebackService:
    def __init__(self, session: Session, writer: CalendarWriter, *, limiter: Any = None) -> None:
        self.session = session
        self.writer = writer
        self.limiter = limiter

    def approve(self, queue_id: str, *, admin_password: str, approved_by: str) -> WritebackResult:
        if not _admin_password_matches(admin_password):
            raise PermissionError("invalid administrator password")
        item = self.session.get(ConfirmationQueueItem, queue_id)
        if item is None:
            raise KeyError("confirmation queue item not found")
        if item.status == "written":
            return self._result(item)
        if item.status not in {"pending", "write_failed"}:
            raise ValueError("confirmation queue item is not approvable")
        return self._write(item, approved_by)

    def approve_automatic(self, queue_id: str, *, approved_by: str) -> WritebackResult:
        """Write an item policy (가) marked safe; money/people items never pass."""
        item = self.session.get(ConfirmationQueueItem, queue_id)
        if item is None:
            raise KeyError("confirmation queue item not found")
        if item.proposed_changes.get("approval_route") != "auto":
            raise PermissionError("item requires administrator approval")
        if item.status == "written":
            return self._result(item)
        if item.status not in {"pending", "write_failed"}:
            raise ValueError("confirmation queue item is not approvable")
        return self._write(item, approved_by)

    def retry(self, queue_id: str, *, admin_password: str, approved_by: str) -> WritebackResult:
        return self.approve(queue_id, admin_password=admin_password, approved_by=approved_by)

    def _write(self, item: ConfirmationQueueItem, approved_by: str) -> WritebackResult:
        event = self.session.get(CalendarEvent, item.calendar_event_id)
        source = self.session.get(EventVersion, item.source_version_id)
        if event is None or source is None:
            raise KeyError("write-back source not found")
        if item.status == "written":
            return self._result(item)
        item.attempt_count += 1
        before = deepcopy(source.raw_snapshot)
        edit_id = item.edit_id or str(uuid4())
        properties = {
            "private": {"omg_app_version": f"v{source.version_number + 1}", "omg_edit_id": edit_id}
        }
        # Supplement proposals carry an audit plan beside the three Calendar
        # fields.  Never send that audit metadata to a provider.
        changes = {
            key: deepcopy(value)
            for key, value in item.proposed_changes.items()
            if key in {"summary", "location", "description", "start", "end"}
        }
        changes["extendedProperties"] = properties
        try:
            if self.limiter is not None and not self.limiter.allow():
                raise CalendarWriteError("calendar write budget exhausted")
            updated = self.writer.update(event.google_event_id, changes, event.google_etag)
        except Exception as exc:
            item.status = "write_failed"
            item.error_message = str(exc)[:2000]
            self._run_graph(item, {"id": item.calendar_event_id}, None, outcome="write_failed")
            self.session.commit()
            return self._result(item)
        after = deepcopy(before)
        after.update({key: value for key, value in changes.items() if key != "extendedProperties"})
        after["extendedProperties"] = properties
        source.is_current = False
        version = EventVersion(
            calendar_event_id=event.id,
            version_number=source.version_number + 1,
            raw_snapshot=after,
            normalized_snapshot=source.normalized_snapshot,
            diff=_diff(before, after, [key for key in changes if key != "extendedProperties"]),
            change_source=(
                "input_assistant"
                if item.proposed_changes.get("input_assistant")
                else (
                    "supplement_input"
                    if "change_plan" in item.proposed_changes
                    else "agent_proposal_approved"
                )
            ),
            changed_at=datetime.now(UTC),
            approved_at=datetime.now(UTC),
            reason=(
                f"{item.reason}; 원문={item.proposed_changes.get('input_original', '')[:1000]}; "
                f"입력자={item.proposed_changes.get('inputter', '알 수 없음')}; "
                f"승인자={approved_by}"
            ),
            google_etag=str(updated.get("etag", "")),
            app_edit_id=edit_id,
            is_current=True,
        )
        self.session.add(version)
        self.session.flush()
        self.session.add(
            EventChangeLink(
                calendar_event_id=event.id,
                from_version_id=source.id,
                to_version_id=version.id,
                change_kind="agent_proposal_approved",
            )
        )
        event.google_etag = str(updated.get("etag", event.google_etag))
        event.raw_title = str(after.get("summary", event.raw_title or ""))
        event.raw_location = str(after.get("location", event.raw_location or ""))
        event.raw_description = str(after.get("description", event.raw_description or ""))
        event.raw_extended_properties = properties
        item.status = "written"
        item.approved_by = approved_by
        item.approved_at = datetime.now(UTC)
        item.edit_id = edit_id
        item.error_message = None
        self._run_graph(
            item,
            {"id": item.calendar_event_id, "extendedProperties": properties},
            version.id,
            outcome="written",
        )
        self.session.commit()
        return WritebackResult(
            "written", item.id, version.version_number, edit_id, item.attempt_count, properties,
            str(updated.get("updated")) if updated.get("updated") else None,
            str(updated.get("etag")) if updated.get("etag") else None,
        )

    def _log(
        self,
        item: ConfirmationQueueItem,
        status: str,
        output: dict[str, Any],
        version_id: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        self.session.add(
            AgentRun(
                agent_name="confirmation_writeback",
                trigger_type="confirmation_queue",
                calendar_event_id=item.calendar_event_id,
                event_version_id=version_id,
                status=status,
                started_at=now,
                finished_at=now,
                input_summary={"queue_id": item.id},
                output_summary=output,
            )
        )

    def _run_graph(
        self,
        item: ConfirmationQueueItem,
        event: dict[str, Any],
        version_id: str | None,
        *,
        outcome: str,
    ) -> None:
        from .graph import build_graph

        self.session.flush()
        build_graph().invoke(
            {
                "event": event,
                "session": self.session,
                "trigger_type": "confirmation_queue",
                "confirmation_request": True,
                "queue_id": item.id,
                "event_version_id": version_id,
                "confirmation_outcome": outcome,
            }
        )

    def _result(self, item: ConfirmationQueueItem) -> WritebackResult:
        version = (
            self.session.scalar(
                select(EventVersion).where(EventVersion.app_edit_id == item.edit_id)
            )
            if item.edit_id
            else None
        )
        properties = (
            {
                "private": {
                    "omg_app_version": f"v{version.version_number}" if version else "",
                    "omg_edit_id": item.edit_id,
                }
            }
            if item.edit_id
            else None
        )
        return WritebackResult(
            item.status,
            item.id,
            version.version_number if version else None,
            item.edit_id,
            item.attempt_count,
            properties,
        )
