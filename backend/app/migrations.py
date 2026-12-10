"""Small migration entry point used by local SQLite and tests.

The schema is declared once in models.py; this first migration applies it to
an empty database and records the revision for future migrations.
"""
from sqlalchemy import Engine, inspect, text

from .models import Base, ConfirmationQueueItem

REVISION = "0001_initial"


def upgrade(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    Base.metadata.tables[ConfirmationQueueItem.__tablename__].create(engine, checkfirst=True)
    # create_all does not alter an existing SQLite database. Keep the local
    # demo DB usable when a new approved snapshot column is introduced.
    columns = {column["name"] for column in inspect(engine).get_columns("settlement_periods")}
    if "calculation_snapshot" not in columns:
        with engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE settlement_periods ADD COLUMN calculation_snapshot JSON")
            )
    event_columns = {column["name"] for column in inspect(engine).get_columns("calendar_events")}
    with engine.begin() as connection:
        if "google_html_link" not in event_columns:
            connection.execute(
                text("ALTER TABLE calendar_events ADD COLUMN google_html_link VARCHAR(2000)")
            )
        if "google_created_at" not in event_columns:
            connection.execute(
                text("ALTER TABLE calendar_events ADD COLUMN google_created_at DATETIME")
            )
        link_columns = {
            column["name"] for column in inspect(engine).get_columns("supplement_links")
        }
        if "token_value" not in link_columns:
            connection.execute(
                text("ALTER TABLE supplement_links ADD COLUMN token_value VARCHAR(255)")
            )
