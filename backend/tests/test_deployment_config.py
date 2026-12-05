from pathlib import Path

from app.config import settings
from app.mail import RateLimiter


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
    assert all(
        line.endswith("=")
        for line in content.splitlines()
        if "=" in line and not line.startswith("#")
    )
