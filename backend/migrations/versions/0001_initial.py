"""Initial database migration revision."""
from sqlalchemy.engine import Connection

from app.migrations import REVISION, upgrade

__all__ = ["REVISION", "upgrade", "Connection"]
