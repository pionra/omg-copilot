from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.migrations import upgrade
from app.models import CalendarEvent, EventVersion, Person, SettlementLine, SettlementPeriod
from app.settlement import (
    calculate_settlement,
    calculate_settlement_from_events,
    close_period,
    verify_settlement_password,
)


def test_calculation_uses_original_amount_without_tax():
    result = calculate_settlement(
        "2026-11",
        [
            {"event_id": "e1", "version_id": "v1", "version_number": 3,
             "person": "선겸", "amount": 300, "kind": "인건비"},
            {"event_id": "e1", "version_id": "v1", "version_number": 3,
             "person": "선겸", "amount": 300, "kind": "인건비"},
            {"event_id": "e2", "version_id": "v4", "version_number": 1,
             "person": "추", "amount": 200, "kind": "td_fee"},
        ],
    )
    assert result["total_amount_manwon"] == 500
    assert result["by_person"]["선겸"] == 300
    assert result["tax_manwon"] == 0
    assert len(result["lines"]) == 2


def test_event_settlement_keeps_all_event_evidence_and_quote_ratios(monkeypatch):
    monkeypatch.setenv("OMG_EVENT_RANGE_START", "2026-10-01")
    monkeypatch.setenv("OMG_EVENT_RANGE_END", "2026-12-31")
    events = [
        {
            "id": "kbs",
            "version": 3,
            "summary": "KBS 연말가요축제-선겸",
            "location": "선겸(TD-300)-소연(30) 재윤(40) 하늘(110) TK3대(515)-규",
            "description": "총 견적\n2000",
            "start": {"date": "2026-11-20"},
            "end": {"date": "2026-11-21"},
            "htmlLink": "https://calendar.google.test/kbs",
        },
    ]
    result = calculate_settlement_from_events("2026-11", events)
    assert result["quote_total_manwon"] == 2000
    assert result["labor_ratio_percent"] == 24
    assert result["equipment_ratio_percent"] == 25.75
    assert result["event_evidence"][0]["event_id"] == "kbs"
    assert result["event_evidence"][0]["version"] == 3
    assert result["equipment"][0]["amount_manwon"] == 515
    assert any("미지급 감독: 규" in item["reason"] for item in result["needs_review"])


def test_event_settlement_marks_missing_quote_for_ratio_without_division(monkeypatch):
    monkeypatch.setenv("OMG_EVENT_RANGE_START", "2026-10-01")
    monkeypatch.setenv("OMG_EVENT_RANGE_END", "2026-12-31")
    result = calculate_settlement_from_events("2026-11", [{
        "id": "no-quote", "summary": "중계-추", "location": "추(30)",
        "start": {"date": "2026-11-01"}, "end": {"date": "2026-11-01"},
    }])
    assert result["labor_ratio_percent"] is None
    assert result["equipment_ratio_percent"] is None
    assert any(item["reason"] == "총 견적 없음" for item in result["needs_review"])


def test_close_period_persists_snapshot_and_event_versions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'settlement.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    with Session.begin() as session:
        session.add_all([
            CalendarEvent(id="ce1", calendar_source_id="source", google_event_id="e1",
                          google_etag="etag", raw_start=datetime(2026, 11, 2, tzinfo=UTC),
                          raw_end=datetime(2026, 11, 2, 1, tzinfo=UTC)),
            Person(id="p1", display_name="선겸", person_type="freelancer"),
        ])
    with Session.begin() as session:
        session.add(EventVersion(id="v1", calendar_event_id="ce1", version_number=3,
                                 raw_snapshot={"summary": "demo"}, change_source="calendar_sync",
                                 changed_at=datetime(2026, 11, 2, tzinfo=UTC)))
    with Session.begin() as session:
        result = close_period(session, "2026-11", [{
            "event_id": "ce1", "version_id": "v1", "version_number": 3,
            "person_id": "p1", "amount": 300, "kind": "freelance_labor",
        }])
        assert result["status"] == "closed"
        assert result["snapshot"]["lines"][0]["amount_manwon"] == 300
    with Session() as session:
        period = session.scalar(select(SettlementPeriod))
        line = session.scalar(select(SettlementLine))
        assert period.status == "closed"
        assert line.event_version_id == "v1"
        assert line.amount_manwon == 300


def test_vendor_only_settlement_preserves_vendor_and_original_amount(tmp_path):
    result = calculate_settlement(
        "2026-11",
        [{
            "event_id": "ce1", "version_id": "v1", "version_number": 1,
            "vendor_id": "vnd1", "amount": 100, "kind": "vendor_cost",
        }],
    )
    assert result["total_amount_manwon"] == 100
    assert result["tax_manwon"] == 0
    assert result["lines"][0]["vendor_id"] == "vnd1"


def test_close_period_persists_vendor_only_line(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'settlement.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    with Session.begin() as session:
        session.add_all([
            CalendarEvent(id="ce1", calendar_source_id="source", google_event_id="e1",
                          google_etag="etag", raw_start=datetime(2026, 11, 2, tzinfo=UTC),
                          raw_end=datetime(2026, 11, 2, 1, tzinfo=UTC)),
        ])
    with Session.begin() as session:
        session.add(EventVersion(id="v1", calendar_event_id="ce1", version_number=1,
                                 raw_snapshot={"summary": "vendor"}, change_source="calendar_sync",
                                 changed_at=datetime(2026, 11, 2, tzinfo=UTC)))
    with Session.begin() as session:
        result = close_period(session, "2026-11", [{
            "event_id": "ce1", "version_id": "v1", "version_number": 1,
            "vendor_id": "vnd1", "amount": 100, "kind": "vendor_cost",
        }])
        assert result["snapshot"]["total_amount_manwon"] == 100
    with Session() as session:
        line = session.scalar(select(SettlementLine))
        assert line.vendor_id == "vnd1"
        assert line.person_id is None
        assert line.amount_manwon == 100
        assert line.line_kind == "vendor"


def test_close_period_rejects_display_name_without_payee_id(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'settlement.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    with pytest.raises(ValueError, match="person_id or vendor_id"):
        with Session.begin() as session:
            close_period(session, "2026-11", [{
                "event_id": "ce1", "version_id": "v1", "person": "선겸",
                "amount": 300, "kind": "freelance_labor",
            }])


def test_settlement_password_is_server_side(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "correct")
    assert verify_settlement_password("correct") is True
    assert verify_settlement_password("wrong") is False
    monkeypatch.delenv("SETTLEMENT_PASSWORD")
    with pytest.raises(RuntimeError):
        verify_settlement_password("correct")
