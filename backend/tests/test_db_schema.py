from pathlib import Path

from sqlalchemy import inspect


def test_database_path_uses_environment_variable(monkeypatch, tmp_path):
    db_path = tmp_path / "custom.sqlite"
    monkeypatch.setenv("OMG_DB_PATH", str(db_path))

    from app import db

    configured = db.database_path()

    assert configured == db_path
    assert db.database_url() == f"sqlite:///{db_path}"


def test_initial_migration_creates_approved_tables(tmp_path):
    from sqlalchemy import create_engine

    from app.migrations import upgrade

    db_path = tmp_path / "empty.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    upgrade(engine)

    tables = set(inspect(engine).get_table_names())
    assert {
        "calendar_sources",
        "calendar_sync_states",
        "calendar_events",
        "event_versions",
        "event_parses",
        "event_change_links",
        "people",
        "person_aliases",
        "director_rates",
        "equipment_items",
        "equipment_aliases",
        "equipment_vendors",
        "vehicles",
        "supplement_requests",
        "notification_deliveries",
        "settlement_periods",
        "settlement_lines",
        "settlement_adjustments",
        "agent_runs",
        "agent_run_steps",
    } <= tables


def test_default_database_path_is_backend_omg_db(monkeypatch):
    monkeypatch.delenv("OMG_DB_PATH", raising=False)

    from app import db

    assert db.database_path() == Path(db.__file__).resolve().parents[1] / "omg.db"
