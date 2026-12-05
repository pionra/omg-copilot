"""Shared hourly budgets for external side effects.

Keep the limiters process-local for the single-machine MVP. A multi-worker
production deployment must replace this with a shared store before scaling.
"""
from .config import settings
from .rate_limit import RateLimiter

_mail_budget: RateLimiter | None = None
_calendar_budget: RateLimiter | None = None


def mail_limiter(*, reset: bool = False) -> RateLimiter:
    global _mail_budget
    if _mail_budget is None or reset:
        _mail_budget = RateLimiter(settings().mail_hourly_limit)
    return _mail_budget


def calendar_write_limiter(*, reset: bool = False) -> RateLimiter:
    """Return the process-lifetime budget shared by every calendar writer."""
    global _calendar_budget
    if _calendar_budget is None or reset:
        _calendar_budget = RateLimiter(settings().calendar_write_hourly_limit)
    return _calendar_budget
