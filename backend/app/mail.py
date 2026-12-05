"""Email channel selection, safety gating, and delivery recording."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from enum import StrEnum
from typing import Any, Protocol, Sequence

from sqlalchemy.orm import Session

from .config import settings
from .contact_mask import mask_text
from .models import NotificationDelivery
from .rate_limit import RateLimiter

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def allowlist_from_environment() -> set[str]:
    """Read the explicitly configured test recipients; empty means block all."""
    return {
        address.strip().lower()
        for address in os.getenv("TEST_EMAIL_ALLOWLIST", "").split(",")
        if address.strip()
    }


class MailAdapter(Protocol):
    def send(self, recipient: str, subject: str, body: str) -> str:
        """Send one message and return the provider message id."""
        ...


class GmailApiMailAdapter:
    """Gmail API adapter. The service is injected to keep tests offline."""

    def __init__(self, gmail_service: Any, sender: str = "me") -> None:
        self._gmail_service = gmail_service
        self._sender = sender

    def send(self, recipient: str, subject: str, body: str) -> str:
        message = EmailMessage()
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        encoded = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        response = (
            self._gmail_service.users()
            .messages()
            .send(userId=self._sender, body={"raw": encoded})
            .execute()
        )
        message_id = response.get("id")
        if not isinstance(message_id, str) or not message_id:
            raise RuntimeError("provider response did not include a message id")
        return message_id


class DeliveryOutcome(StrEnum):
    SENT = "sent"
    BLOCKED = "blocked"
    FAILED = "failed"


@dataclass(frozen=True)
class RecipientCandidate:
    source: str
    email: str | None


@dataclass(frozen=True)
class DeliveryResult:
    outcome: DeliveryOutcome
    recipient: str | None
    delivery_id: str


def mask_email(email: str | None) -> str:
    """Mask a mailbox for durable records while retaining routing context."""
    if not email or "@" not in email:
        return "[unknown]"
    local, domain = email.split("@", 1)
    if len(local) <= 1:
        masked_local = "*"
    elif len(local) == 2:
        masked_local = f"{local[0]}*"
    else:
        masked_local = f"{local[0]}***{local[-1]}"
    return f"{masked_local}@{domain}"


class SupplementMailService:
    """Route a supplement request and persist a non-sensitive delivery record."""

    def __init__(
        self, adapter: MailAdapter, allowlist: set[str], limiter: RateLimiter | None = None
    ) -> None:
        self._adapter = adapter
        self._allowlist = {address.strip().lower() for address in allowlist if address.strip()}
        self._limiter = limiter or RateLimiter(settings().mail_hourly_limit)

    @staticmethod
    def choose_recipient(candidates: Sequence[RecipientCandidate]) -> RecipientCandidate:
        for candidate in candidates:
            if candidate.email and candidate.email.strip():
                return RecipientCandidate(candidate.source, candidate.email.strip())
        return RecipientCandidate("none", None)

    def send(
        self,
        *,
        session: Session,
        subject: str,
        body: str,
        candidates: Sequence[RecipientCandidate],
        supplement_request_id: str | None = None,
        calendar_event_id: str | None = None,
    ) -> DeliveryResult:
        subject = mask_text(subject)
        body = mask_text(body)
        chosen = self.choose_recipient(candidates)
        recipient = chosen.email
        record = NotificationDelivery(
            supplement_request_id=supplement_request_id,
            calendar_event_id=calendar_event_id,
            recipient_email=mask_email(recipient),
            channel="email",
            subject=subject,
            delivery_status="blocked",
        )
        if recipient is None:
            record.error_message = "no_recipient"
            outcome = DeliveryOutcome.BLOCKED
        elif recipient.lower() not in self._allowlist:
            record.error_message = "recipient_not_allowlisted"
            outcome = DeliveryOutcome.BLOCKED
        elif not self._limiter.allow():
            record.error_message = "hourly_rate_limit"
            outcome = DeliveryOutcome.BLOCKED
        else:
            try:
                record.provider_message_id = self._adapter.send(recipient, subject, body)
            except Exception:
                record.delivery_status = "failed"
                record.error_message = "provider_error"
                outcome = DeliveryOutcome.FAILED
            else:
                record.delivery_status = "sent"
                record.sent_at = datetime.now(timezone.utc)
                outcome = DeliveryOutcome.SENT
        session.add(record)
        session.flush()
        return DeliveryResult(outcome, recipient, record.id)
