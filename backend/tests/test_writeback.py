from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.migrations import upgrade
from app.models import AgentRun, CalendarEvent, CalendarSource, EventChangeLink, EventVersion
from app.writeback import CalendarWritebackService, ConfirmationQueue, InMemoryCalendarWriter


def _db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'writeback.sqlite'}")
    upgrade(engine)
    return sessionmaker(bind=engine)


def _event(session):
    source = CalendarSource(
        id="source",
        google_calendar_id="calendar",
        display_name="test",
        source_kind="fixture",
        is_write_allowed=True,
    )
    session.add(source)
    event = CalendarEvent(
        id="event",
        calendar_source_id="source",
        google_event_id="google-event",
        google_etag="etag-1",
        raw_title="공연-광",
        raw_location="서울",
        raw_description="설명",
        raw_start=datetime(2026, 12, 5, tzinfo=UTC),
        raw_end=datetime(2026, 12, 5, 1, tzinfo=UTC),
    )
    session.add(event)
    session.flush()
    version = EventVersion(
        id="version-1",
        calendar_event_id="event",
        version_number=1,
        raw_snapshot={"summary": "공연-광", "location": "서울"},
        change_source="calendar_sync",
        changed_at=datetime.now(UTC),
        google_etag="etag-1",
        is_current=True,
    )
    session.add(version)
    session.commit()
    return event


def test_only_approved_queue_item_writes_and_records_version_history(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "server-secret")
    Session = _db(tmp_path)
    writer = InMemoryCalendarWriter(
        {
            "google-event": {
                "id": "google-event",
                "summary": "공연-광",
                "location": "서울",
                "etag": "etag-1",
            }
        }
    )
    with Session() as session:
        _event(session)
        queue = ConfirmationQueue(session)
        item = queue.enqueue("event", "version-1", {"location": "상암"}, reason="오타 수정")
        assert queue.list_pending()[0].id == item.id
        service = CalendarWritebackService(session, writer)
        with pytest.raises(PermissionError):
            service.approve(item.id, admin_password="wrong", approved_by="demo")
        result = service.approve(item.id, admin_password="server-secret", approved_by="demo")
        assert result.status == "written"
        assert result.version_number == 2
        assert writer.events["google-event"]["location"] == "상암"
        version = session.scalar(select(EventVersion).where(EventVersion.version_number == 2))
        assert version is not None
        assert version.app_edit_id == result.edit_id
        assert version.diff == {"location": {"from": "서울", "to": "상암"}}
        link = session.scalar(
            select(EventChangeLink).where(EventChangeLink.to_version_id == version.id)
        )
        assert link is not None
        assert link.from_version_id == "version-1"
        assert link.change_kind == "agent_proposal_approved"
        assert session.scalars(select(AgentRun)).all()[-1].agent_name == "confirmation_writeback"


def test_writeback_failure_is_retryable_and_duplicate_approval_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "server-secret")
    Session = _db(tmp_path)
    writer = InMemoryCalendarWriter(
        {
            "google-event": {
                "id": "google-event",
                "summary": "공연-광",
                "location": "서울",
                "etag": "etag-1",
            }
        },
        failures=1,
    )
    with Session() as session:
        _event(session)
        queue = ConfirmationQueue(session)
        item = queue.enqueue("event", "version-1", {"location": "상암"}, reason="오타 수정")
        service = CalendarWritebackService(session, writer)
        first = service.approve(item.id, admin_password="server-secret", approved_by="demo")
        assert first.status == "write_failed"
        assert first.attempt_count == 1
        failed_run = session.scalars(select(AgentRun)).all()[-1]
        assert failed_run.agent_name == "confirmation_writeback"
        assert failed_run.output_summary == {"decision": "write_failed"}
        second = service.retry(item.id, admin_password="server-secret", approved_by="demo")
        assert second.status == "written"
        again = service.retry(item.id, admin_password="server-secret", approved_by="demo")
        assert again.edit_id == second.edit_id
        assert len(session.scalars(select(EventVersion)).all()) == 2


def test_app_marker_is_written_for_sync_deduplication(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "server-secret")
    Session = _db(tmp_path)
    writer = InMemoryCalendarWriter(
        {
            "google-event": {
                "id": "google-event",
                "summary": "공연-광",
                "location": "서울",
                "etag": "etag-1",
            }
        }
    )
    with Session() as session:
        _event(session)
        item = ConfirmationQueue(session).enqueue(
            "event", "version-1", {"location": "상암"}, reason="수정"
        )
        result = CalendarWritebackService(session, writer).approve(
            item.id, admin_password="server-secret", approved_by="demo"
        )
        assert result.extended_properties["private"]["omg_app_version"] == "v2"
        assert result.extended_properties["private"]["omg_edit_id"] == result.edit_id


def test_supplement_proposal_writes_only_calendar_fields_and_audits_inputter(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "server-secret")
    Session = _db(tmp_path)
    writer = InMemoryCalendarWriter(
        {
            "google-event": {
                "id": "google-event",
                "summary": "공연-광",
                "location": "서울",
                "etag": "etag-1",
            }
        }
    )
    proposal = {
        "location": "소연(30).재윤(장비40)",
        "summary": "공연-광",
        "description": "세팅일: 12/18",
        "change_plan": {"location": {"before": "", "after": "소연(30).재윤(장비40)"}},
        "input_original": "소연 30만, 재윤 장비 포함 40만",
        "inputter": "pm@example.test",
        "status": "pending",
    }
    with Session() as session:
        _event(session)
        item = ConfirmationQueue(session).enqueue(
            "event", "version-1", proposal, reason="보완 입력"
        )
        result = CalendarWritebackService(session, writer).approve(
            item.id, admin_password="server-secret", approved_by="admin@example.test"
        )
        assert result.status == "written"
        assert writer.events["google-event"]["location"] == "소연(30).재윤(장비40)"
        assert "change_plan" not in writer.events["google-event"]
        version = session.scalar(select(EventVersion).where(EventVersion.version_number == 2))
        assert version is not None
        assert version.change_source == "supplement_input"
        assert "입력자=pm@example.test" in (version.reason or "")
        assert "승인자=admin@example.test" in (version.reason or "")
