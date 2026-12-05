"""Environment-only runtime configuration for public and operations instances."""
from __future__ import annotations

import os
from dataclasses import dataclass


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
    )
