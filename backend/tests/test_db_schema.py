from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError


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


def test_enum_columns_have_check_constraints(tmp_path):
    from sqlalchemy import create_engine

    from app.migrations import upgrade

    engine = create_engine(f"sqlite:///{tmp_path / 'constraints.sqlite'}")
    upgrade(engine)
    with engine.begin() as connection:
        checks = {
            table: [
                constraint["sqltext"]
                for constraint in inspect(engine).get_check_constraints(table)
            ]
            for table in (
                "event_versions", "event_parses", "people", "supplement_requests",
                "notification_deliveries", "settlement_periods", "settlement_lines", "agent_runs",
            )
        }
        assert any("change_source" in sql for sql in checks["event_versions"])
        assert any("parse_status" in sql for sql in checks["event_parses"])
        assert any("person_type" in sql for sql in checks["people"])
        assert any("stage" in sql and "status" not in sql for sql in checks["supplement_requests"])
        assert any("delivery_status" in sql for sql in checks["notification_deliveries"])
        assert any("line_kind" in sql for sql in checks["settlement_lines"])
        assert any("agent_name" in sql for sql in checks["agent_runs"])
        try:
            connection.execute(
                text(
                    "INSERT INTO people (id, display_name, person_type, is_active) "
                    "VALUES ('p', 'P', 'invalid', 1)"
                )
            )
        except IntegrityError:
            pass
        else:
            raise AssertionError("invalid enum value was accepted")


def test_default_database_path_is_backend_omg_db(monkeypatch):
    monkeypatch.delenv("OMG_DB_PATH", raising=False)

    from app import db

    assert db.database_path() == Path(db.__file__).resolve().parents[1] / "omg.db"
