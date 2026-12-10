"""Email channel selection, safety gating, and delivery recording."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, Sequence
from urllib.parse import quote

from sqlalchemy.orm import Session

from .config import settings
from .contact_mask import mask_text
from .models import NotificationDelivery
from .oauth import TokenRefreshError, refresh_if_expired
from .rate_limit import RateLimiter

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def people_email_map(path: str = "fixtures/master/people.json") -> dict[str, str]:
    """Load synthetic people mailboxes, with explicit environment overrides."""
    try:
        payload = json.loads(open(path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError):
        payload = []
    result = {
        str(item.get("alias", item.get("name", ""))): str(item["email"])
        for item in payload
        if isinstance(item, dict) and isinstance(item.get("email"), str)
    }
    try:
        overrides = json.loads(os.getenv("PEOPLE_EMAIL_OVERRIDES", "{}"))
    except json.JSONDecodeError:
        overrides = {}
    if isinstance(overrides, dict):
        result.update(
            {str(key): str(value) for key, value in overrides.items() if isinstance(value, str)}
        )
    return result


def supplement_link(token: str, *, base_url: str | None = None) -> str:
    configured = base_url if base_url is not None else os.getenv("MAIL_LINK_BASE_URL", "")
    base = configured.strip().rstrip("/")
    if not base:
        raise ValueError("MAIL_LINK_BASE_URL is required to build supplement links")
    encoded = quote(token, safe="")
    return f"{base}/supplement/{encoded}"


def supplement_body(
    *, event_title: str, start_date: str, missing: Sequence[dict[str, Any]],
    token: str, link_base_url: str | None = None
) -> str:
    stage_labels = {
        "intake": "1단계(작성자·PM)",
        "td_assignment": "2단계(TD 배정)",
        "operations": "3단계(TD)",
        "technical": "3단계(TD)",
        "change_management": "5단계(TD)",
        "1": "1단계(작성자·PM)",
        "3": "3단계(TD)",
    }
    grouped: dict[str, list[str]] = {}
    for item in missing:
        grouped.setdefault(str(item.get("stage", "")), []).append(str(item.get("item", "")))
    lines = [f"일정: {event_title}", f"시작일(Asia/Seoul): {start_date}", "", "단계별 누락 항목:"]
    for stage, items in grouped.items():
        lines.append(f"- {stage_labels.get(stage, stage)}: {', '.join(dict.fromkeys(items))}")
    lines.extend([
        "",
        "입력 예시: 장소: 올림픽홀 / 공연일: 12/25 / 카메라: 4대 / 견적: 확인 필요",
        "장소·날짜는 담당자 확인 후 즉시 반영하고, "
        "카메라·견적은 관리자 확인 필요 큐에서 검토합니다.",
        "",
        f"보완 입력 링크: {supplement_link(token, base_url=link_base_url)}",
    ])
    return "\n".join(lines)


def recipient_for_missing(
    *, owner_email: str | None, creator_email: str | None, admin_email: str | None
) -> str | None:
    """Apply the SPEC priority for one missing item."""
    for address in (owner_email, creator_email, admin_email):
        if address and address.strip():
            return address.strip().lower()
    return None


def group_missing_by_recipient(
    missing: Sequence[dict[str, Any]],
    *,
    owner_emails: dict[str, str],
    creator_email: str | None,
    admin_email: str | None,
) -> dict[str, list[dict[str, Any]]]:
    """Route each stage's items and merge duplicate recipients."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in missing:
        address = recipient_for_missing(
            owner_email=owner_emails.get(str(item.get("owner", ""))),
            creator_email=creator_email,
            admin_email=admin_email,
        )
        if address:
            grouped.setdefault(address, []).append(item)
    return grouped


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


_fake_mail_outbox: list[dict[str, str]] = []


class FakeMailAdapter:
    """Offline adapter that records synthetic payloads without network writes."""

    def send(self, recipient: str, subject: str, body: str) -> str:
        message_id = f"fake-{len(_fake_mail_outbox) + 1}"
        _fake_mail_outbox.append(
            {"message_id": message_id, "recipient": recipient, "subject": subject, "body": body}
        )
        return message_id


def fake_mail_payload(message_id: str | None) -> dict[str, str] | None:
    """Return a copy of a recorded fake payload for an operations read-back."""
    if not message_id:
        return None
    for payload in reversed(_fake_mail_outbox):
        if payload["message_id"] == message_id:
            return dict(payload)
    return None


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


def gmail_adapter_from_environment() -> GmailApiMailAdapter:
    """Build the real Gmail adapter from the existing gmail.send token."""
    token_path = os.getenv("GOOGLE_CALENDAR_TOKEN_PATH", "backend/token.json")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build  # type: ignore[import-untyped]
        credentials = Credentials.from_authorized_user_file(token_path, [GMAIL_SEND_SCOPE])
        credentials = refresh_if_expired(credentials, Path(token_path), Request)
        if not credentials.valid:
            raise TokenRefreshError("token_expired")
        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        return GmailApiMailAdapter(service)
    except TokenRefreshError:
        raise
    except (OSError, ValueError) as exc:
        raise TokenRefreshError("token_missing") from exc
    except ImportError as exc:
        raise TokenRefreshError("gmail_connection_failed") from exc


class DeliveryOutcome(StrEnum):
    SENT = "sent"
    BLOCKED = "blocked"
    FAILED = "failed"


@dataclass(frozen=True)
class RecipientCandidate:
    source: str
    email: str | None
    stage: int | None = None


@dataclass(frozen=True)
class DeliveryResult:
    outcome: DeliveryOutcome
    recipient: str | None
    delivery_id: str
    provider_message_id: str | None = None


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
        self,
        adapter: MailAdapter | None,
        allowlist: set[str],
        limiter: RateLimiter | None = None,
        adapter_factory: Callable[[], MailAdapter] | None = None,
    ) -> None:
        self._adapter = adapter
        self._adapter_factory = adapter_factory
        self._allowlist = {address.strip().lower() for address in allowlist if address.strip()}
        self._limiter = limiter or RateLimiter(settings().mail_hourly_limit)

    @staticmethod
    def choose_recipient(candidates: Sequence[RecipientCandidate]) -> RecipientCandidate:
        for candidate in candidates:
            if candidate.email and candidate.email.strip():
                return RecipientCandidate(candidate.source, candidate.email.strip())
        return RecipientCandidate("none", None)

    @staticmethod
    def group_recipients(candidates: Sequence[RecipientCandidate]) -> dict[str, list[str]]:
        """Group stage labels by the highest-priority unique recipient."""
        groups: dict[str, list[str]] = {}
        for candidate in candidates:
            if candidate.email and candidate.email.strip():
                address = candidate.email.strip().lower()
                groups.setdefault(address, []).append(candidate.source)
        return {address: list(dict.fromkeys(sources)) for address, sources in groups.items()}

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
                adapter = self._adapter
                if adapter is None and self._adapter_factory is not None:
                    adapter = self._adapter_factory()
                    self._adapter = adapter
                if adapter is None:
                    raise RuntimeError("mail adapter unavailable")
                record.provider_message_id = adapter.send(recipient, subject, body)
            except TokenRefreshError as exc:
                record.delivery_status = "failed"
                record.error_message = exc.reason
                outcome = DeliveryOutcome.FAILED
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
        return DeliveryResult(outcome, recipient, record.id, record.provider_message_id)
