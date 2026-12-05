"""Shared hourly budgets for external side effects.

Keep the limiters process-local for the single-machine MVP. A multi-worker
production deployment must replace this with a shared store before scaling.
"""
from .config import settings
from .rate_limit import RateLimiter


def mail_limiter() -> RateLimiter:
    return RateLimiter(settings().mail_hourly_limit)


def calendar_write_limiter() -> RateLimiter:
    return RateLimiter(settings().calendar_write_hourly_limit)
