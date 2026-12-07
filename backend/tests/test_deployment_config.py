from pathlib import Path

from app.config import settings
from app.external_limits import calendar_write_limiter
from app.mail import RateLimiter
from app.main import _cors_origins_from_environment
from app.sync import CalendarWriteService


def test_settings_are_loaded_from_environment(monkeypatch):
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "calendar-from-env")
    monkeypatch.setenv("API_BASE_URL", "https://api.example.test")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://app.example.test/oauth/callback")
    monkeypatch.setenv("MAIL_LINK_BASE_URL", "https://app.example.test/supplement")
    monkeypatch.setenv("SYNC_POLL_SECONDS", "9")
    assert settings().calendar_id == "calendar-from-env"
    assert settings().api_base_url == "https://api.example.test"
    assert settings().frontend_url == "https://app.example.test"
    assert settings().oauth_redirect_uri == "https://app.example.test/oauth/callback"
    assert settings().mail_link_base_url == "https://app.example.test/supplement"
    assert settings().sync_poll_seconds == 9.0


def test_rate_limiter_allows_only_configured_hourly_budget(monkeypatch):
    clock = iter([100.0, 100.0, 100.0, 3701.0])
    monkeypatch.setattr("app.rate_limit.time.monotonic", lambda: next(clock))
    limiter = RateLimiter(2)
    assert limiter.allow() is True
    assert limiter.allow() is True
    assert limiter.allow() is False
    assert limiter.allow() is True


def test_calendar_write_service_blocks_provider_after_shared_hourly_budget(monkeypatch):
    monkeypatch.setenv("CALENDAR_WRITE_HOURLY_LIMIT", "1")
    limiter = calendar_write_limiter(reset=True)
    calls = []

    class Provider:
        def insert_event(self, calendar_id, event):
            calls.append((calendar_id, event))
            return {"id": "created"}

    service = CalendarWriteService(Provider(), limiter=limiter)
    assert service.insert("test-calendar", {"summary": "one"})["id"] == "created"
    assert service.insert("test-calendar", {"summary": "two"}) is None
    assert len(calls) == 1


def test_env_example_has_names_without_values():
    content = Path(__file__).parents[2].joinpath(".env.example").read_text()
    expected = {
        "OMG_DB_PATH", "API_BASE_URL", "FRONTEND_URL", "OAUTH_REDIRECT_URI",
        "MAIL_LINK_BASE_URL", "GOOGLE_CALENDAR_ID", "SETTLEMENT_PASSWORD",
        "ADMIN_PASSWORD", "TEST_EMAIL_ALLOWLIST", "SYNC_POLL_SECONDS",
    }
    names = {
        line.split("=", 1)[0]
        for line in content.splitlines()
        if "=" in line and not line.startswith("#")
    }
    assert expected <= names
    configured_defaults = {
        "OMG_EVENT_RANGE_START=2026-10-01",
        "OMG_EVENT_RANGE_END=2026-11-30",
        "MAIL_ADAPTER=fake",
    }
    assert all(
        line.endswith("=") or line in configured_defaults
        for line in content.splitlines()
        if "=" in line and not line.startswith("#")
    )


def test_cors_origins_are_disabled_without_explicit_environment(monkeypatch):
    monkeypatch.delenv("CORS_ALLOW_ORIGINS", raising=False)
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    assert _cors_origins_from_environment() == []


def test_cors_origins_accept_only_explicit_environment(monkeypatch):
    monkeypatch.setenv("CORS_ALLOW_ORIGINS", "https://app.example.test, https://admin.example.test")
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    assert _cors_origins_from_environment() == [
        "https://app.example.test",
        "https://admin.example.test",
    ]
