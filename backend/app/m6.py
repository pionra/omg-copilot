"""M6 notification routing, guarded voice input, and log projections."""

from __future__ import annotations

import hmac
import os
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import NotificationDelivery


@dataclass(frozen=True)
class ChangeNotification:
    event_id: str
    title: str
    change_type: str
    recipients: list[str]
    subject: str


def build_change_notification(
    change: dict[str, Any], everyone: list[str], *, director_email: str
) -> ChangeNotification:
    change_type = str(change.get("change_type", "changed"))
    if change_type == "director_changed":
        recipients = [director_email]
        subject = "감독 변경 알림"
    elif change_type == "cancelled":
        recipients = list(dict.fromkeys(everyone))
        subject = "일정 취소 알림 · 대여 취소 필요"
    else:
        recipients = list(dict.fromkeys(everyone))
        subject = "일정 변경 알림"
    return ChangeNotification(
        event_id=str(change.get("event_id", "")),
        title=str(change.get("title", "(제목 없음)")),
        change_type=change_type,
        recipients=recipients,
        subject=subject,
    )


class NotificationRouter:
    def __init__(self, session: Session, *, director_email: str) -> None:
        self.session = session
        self.director_email = director_email

    def notify(self, change: dict[str, Any], everyone: list[str]) -> ChangeNotification:
        notification = build_change_notification(
            change, everyone, director_email=self.director_email
        )
        for recipient in notification.recipients:
            existing = self.session.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.calendar_event_id == (notification.event_id or None),
                    NotificationDelivery.recipient_email == recipient,
                    NotificationDelivery.subject == notification.subject,
                    NotificationDelivery.delivery_status == "pending",
                )
            )
            if existing is None:
                self.session.add(
                    NotificationDelivery(
                        calendar_event_id=notification.event_id or None,
                        recipient_email=recipient,
                        channel="email",
                        subject=notification.subject,
                        delivery_status="pending",
                    )
                )
        self.session.flush()
        return notification


class VoiceRateLimitError(PermissionError):
    """Raised when the hourly voice-input budget is exhausted."""


class VoiceInputService:
    def __init__(self, *, limit: int = 10) -> None:
        self.limit = limit
        self._requests: dict[str, deque[datetime]] = defaultdict(deque)

    def check_available(self, admin_password: str, *, now: datetime | None = None) -> None:
        """Validate auth and the hourly budget without consuming a request."""
        configured = os.getenv("ADMIN_PASSWORD")
        if not configured or not hmac.compare_digest(admin_password, configured):
            raise PermissionError("invalid administrator password")
        current = now or datetime.now(UTC)
        bucket = self._requests["admin"]
        cutoff = current - timedelta(hours=1)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            raise VoiceRateLimitError("voice input hourly limit exceeded")

    def transcribe(
        self, admin_password: str, audio_text: str, *, now: datetime | None = None
    ) -> str:
        configured = os.getenv("ADMIN_PASSWORD")
        if not configured or not hmac.compare_digest(admin_password, configured):
            raise PermissionError("invalid administrator password")
        current = now or datetime.now(UTC)
        bucket = self._requests["admin"]
        cutoff = current - timedelta(hours=1)
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            raise VoiceRateLimitError("voice input hourly limit exceeded")
        bucket.append(current)
        return audio_text


def project_agent_run(run: Any) -> dict[str, Any]:
    """Return a safe UI projection; summaries already contain masked values."""
    return {
        "id": run.id,
        "agent_name": run.agent_name,
        "trigger_type": run.trigger_type,
        "event_id": run.calendar_event_id,
        "event_version_id": run.event_version_id,
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "input_summary": run.input_summary or {},
        "output_summary": run.output_summary or {},
    }
