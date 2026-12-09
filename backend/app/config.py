"""Environment-only runtime configuration for public and operations instances."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime

from .event_range import EventRange


@dataclass(frozen=True)
class Settings:
    db_path: str
    api_base_url: str
    frontend_url: str
    oauth_redirect_uri: str
    mail_link_base_url: str
    calendar_id: str
    settlement_password: str
    admin_password: str
    test_email_allowlist: str
    sync_poll_seconds: float
    mail_hourly_limit: int
    calendar_write_hourly_limit: int
    mask_contacts: bool
    event_range_start: str
    event_range_end: str
    event_range: EventRange
    admin_email: str
    people_email_overrides: str
    classify_since: datetime | None


def classify_since() -> datetime | None:
    """Return the cutoff, or None to fail closed when it is not configured."""
    value = os.getenv("OMG_CLASSIFY_SINCE", "").strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("OMG_CLASSIFY_SINCE must be a timezone-aware ISO datetime") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("OMG_CLASSIFY_SINCE must be timezone-aware")
    return parsed.astimezone(UTC)


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def settings() -> Settings:
    """Read settings at call time so tests and process managers can override them."""
    return Settings(
        db_path=os.getenv("OMG_DB_PATH", "backend/omg.db"),
        api_base_url=os.getenv("API_BASE_URL", ""),
        frontend_url=os.getenv("FRONTEND_URL", ""),
        oauth_redirect_uri=os.getenv("OAUTH_REDIRECT_URI", ""),
        mail_link_base_url=os.getenv("MAIL_LINK_BASE_URL", ""),
        calendar_id=os.getenv("GOOGLE_CALENDAR_ID", ""),
        settlement_password=os.getenv("SETTLEMENT_PASSWORD", ""),
        admin_password=os.getenv("ADMIN_PASSWORD", ""),
        test_email_allowlist=os.getenv("TEST_EMAIL_ALLOWLIST", ""),
        sync_poll_seconds=_float("SYNC_POLL_SECONDS", 20.0),
        mail_hourly_limit=_int("MAIL_HOURLY_LIMIT", 100),
        calendar_write_hourly_limit=_int("CALENDAR_WRITE_HOURLY_LIMIT", 100),
        mask_contacts=os.getenv("MASK_CONTACTS", "true").strip().lower()
        not in {"0", "false", "no", "off"},
        event_range_start=os.getenv("OMG_EVENT_RANGE_START", "2026-10-01"),
        event_range_end=os.getenv("OMG_EVENT_RANGE_END", "2026-12-31"),
        event_range=EventRange.from_dates(
            os.getenv("OMG_EVENT_RANGE_START", "2026-10-01"),
            os.getenv("OMG_EVENT_RANGE_END", "2026-12-31"),
        ),
        admin_email=os.getenv("ADMIN_EMAIL", ""),
        people_email_overrides=os.getenv("PEOPLE_EMAIL_OVERRIDES", ""),
        classify_since=classify_since(),
    )
