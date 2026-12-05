"""Small migration entry point used by local SQLite and tests.

The schema is declared once in models.py; this first migration applies it to
an empty database and records the revision for future migrations.
"""
from sqlalchemy import Engine

from .models import Base

REVISION = "0001_initial"


def upgrade(engine: Engine) -> None:
    Base.metadata.create_all(engine)
