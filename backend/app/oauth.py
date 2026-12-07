"""Shared safe OAuth refresh and token persistence helpers."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Callable


class TokenRefreshError(RuntimeError):
    """Safe, non-sensitive classification for credential failures."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def save_credentials(credentials: Any, path: Path) -> None:
    """Atomically save credentials and enforce owner-only permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = credentials.to_json()
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
        os.chmod(path, 0o600)
    finally:
        temporary_path.unlink(missing_ok=True)


def refresh_if_expired(
    credentials: Any,
    path: Path,
    request_factory: Callable[[], Any],
) -> Any:
    """Refresh expired credentials, persist them, and return the credentials."""
    if not credentials.expired:
        if path.is_file():
            os.chmod(path, 0o600)
        return credentials
    if not credentials.refresh_token:
        raise TokenRefreshError("token_missing")
    try:
        credentials.refresh(request_factory())
    except Exception as exc:
        raise TokenRefreshError("token_refresh_failed") from exc
    save_credentials(credentials, path)
    return credentials
