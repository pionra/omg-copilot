from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.graph import build_graph
from app.m6 import (
    NotificationRouter,
    VoiceInputService,
    VoiceRateLimitError,
    build_change_notification,
)
from app.migrations import upgrade
from app.models import AgentRun, CalendarEvent, CalendarSource, EventVersion, NotificationDelivery


def _db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm6.sqlite'}")
    upgrade(engine)
    return sessionmaker(bind=engine)


def test_change_notification_routes_director_change_to_mangyu_and_cancel_to_everyone():
    assert build_change_notification(
        {"change_type": "director_changed", "event_id": "e1", "title": "공연"},
        ["pm@example.com", "td@example.com", "staff@example.com"],
        director_email="mangyu@example.com",
    ).recipients == ["mangyu@example.com"]
    assert build_change_notification(
        {"change_type": "cancelled", "event_id": "e1", "title": "공연"},
        ["pm@example.com", "td@example.com", "staff@example.com"],
        director_email="mangyu@example.com",
    ).recipients == ["pm@example.com", "td@example.com", "staff@example.com"]


def test_notification_router_records_delivery_targets(tmp_path):
    Session = _db(tmp_path)
    with Session.begin() as session:
        event = CalendarEvent(
            id="event",
            calendar_source_id="source",
            google_event_id="google-event",
            google_etag="etag",
            raw_title="공연",
            raw_start=datetime.now(UTC),
            raw_end=datetime.now(UTC),
        )
        source = CalendarSource(
            id="source", google_calendar_id="cal", display_name="test", source_kind="fixture"
        )
        session.add_all([source, event])
        router = NotificationRouter(session, director_email="mangyu@example.com")
        result = router.notify(
            {"change_type": "cancelled", "event_id": "event", "title": "공연"},
            ["a@example.com", "b@example.com"],
        )
        assert result.recipients == ["a@example.com", "b@example.com"]
        rows = session.scalars(select(NotificationDelivery)).all()
        assert [row.recipient_email for row in rows] == result.recipients


def test_voice_requires_admin_password_and_enforces_hourly_limit(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")
    service = VoiceInputService(limit=2)
    now = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    with pytest.raises(PermissionError):
        service.transcribe("wrong", "audio", now=now)
    assert service.transcribe("admin-secret", "audio", now=now) == "audio"
    assert (
        service.transcribe("admin-secret", "audio-2", now=now + timedelta(minutes=1)) == "audio-2"
    )
    with pytest.raises(VoiceRateLimitError):
        service.transcribe("admin-secret", "audio-3", now=now + timedelta(minutes=2))
    assert service.transcribe("admin-secret", "audio-4", now=now + timedelta(hours=1)) == "audio-4"


def test_agent_log_projection_returns_m3_m4_processing_records(tmp_path):
    Session = _db(tmp_path)
    with Session.begin() as session:
        source = CalendarSource(
            id="source", google_calendar_id="cal", display_name="test", source_kind="fixture"
        )
        event = CalendarEvent(
            id="event",
            calendar_source_id="source",
            google_event_id="google-event",
            google_etag="etag",
            raw_title="공연",
            raw_start=datetime.now(UTC),
            raw_end=datetime.now(UTC),
        )
        version = EventVersion(
            id="version",
            calendar_event_id="event",
            version_number=1,
            raw_snapshot={"summary": "공연"},
            change_source="calendar_sync",
            changed_at=datetime.now(UTC),
        )
        session.add_all([source, event, version])
        session.add_all(
            [
                AgentRun(
                    agent_name="review_supplement",
                    trigger_type="calendar_sync",
                    calendar_event_id="event",
                    event_version_id="version",
                    status="success",
                    started_at=datetime.now(UTC),
                    input_summary={"email": "masked@example.com"},
                    output_summary={"decision": "missing"},
                ),
                AgentRun(
                    agent_name="confirmation_writeback",
                    trigger_type="confirmation_queue",
                    calendar_event_id="event",
                    event_version_id="version",
                    status="success",
                    started_at=datetime.now(UTC),
                    output_summary={"decision": "written"},
                ),
            ]
        )
    with Session() as session:
        rows = session.scalars(
            select(AgentRun)
            .where(AgentRun.calendar_event_id == "event")
            .order_by(AgentRun.started_at)
        ).all()
        assert [row.agent_name for row in rows] == ["review_supplement", "confirmation_writeback"]
        assert rows[0].input_summary["email"] == "masked@example.com"


def test_voice_api_is_disabled_without_feature_flag_and_requires_admin(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")
    monkeypatch.delenv("VOICE_INPUT_ENABLED", raising=False)
    with TestClient(app) as client:
        assert (
            client.post(
                "/input-assistant/voice",
                json={"admin_password": "admin-secret", "audio_text": "공연"},
            ).status_code
            == 404
        )
    monkeypatch.setenv("VOICE_INPUT_ENABLED", "true")
    with TestClient(app) as client:
        assert (
            client.post(
                "/input-assistant/voice", json={"admin_password": "wrong", "audio_text": "공연"}
            ).status_code
            == 403
        )
        response = client.post(
            "/input-assistant/voice", json={"admin_password": "admin-secret", "audio_text": "공연"}
        )
        assert response.status_code == 200
        assert response.json()["transcript"] == "공연"


def test_audio_api_checks_hourly_limit_before_openai_stt(monkeypatch):
    import openai
    from fastapi.testclient import TestClient

    from app.main import _voice_service, app

    class ForbiddenSTT:
        calls = 0

        def __init__(self, *args, **kwargs):
            ForbiddenSTT.calls += 1

        @property
        def audio(self):
            raise AssertionError("STT must not be called when rate limited")

    monkeypatch.setattr(openai, "OpenAI", ForbiddenSTT)
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("VOICE_INPUT_ENABLED", "true")
    monkeypatch.setenv("VOICE_HOURLY_LIMIT", "0")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    _voice_service._requests.clear()
    with TestClient(app) as client:
        response = client.post(
            "/input-assistant/audio",
            data={"admin_password": "admin-secret"},
            files={"audio": ("recording.webm", b"audio", "audio/webm")},
        )
    assert response.status_code == 429
    assert ForbiddenSTT.calls == 0


def test_audio_api_accepts_admin_password_as_multipart_form_field(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import _voice_service, app

    class FakeGemini:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe_and_extract(self, audio, *, filename):
            assert audio == b"fake audio"
            assert filename == "recording.webm"
            return "11월 21일 공연", {}

    monkeypatch.setattr("app.main.GeminiAdapter", FakeGemini)
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("VOICE_INPUT_ENABLED", "true")
    monkeypatch.setenv("VOICE_HOURLY_LIMIT", "10")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    _voice_service._requests.clear()

    with TestClient(app) as client:
        response = client.post(
            "/input-assistant/audio",
            data={"admin_password": "admin-secret"},
            files={"audio": ("recording.webm", b"fake audio", "audio/webm")},
        )

    assert response.status_code == 200
    assert response.json()["transcript"] == "11월 21일 공연"


def test_agent_runs_api_projects_m3_m4_logs(monkeypatch):
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app
    from app.models import AgentRun

    with SessionLocal.begin() as session:
        session.add(
            AgentRun(
                agent_name="review_supplement",
                trigger_type="sync",
                calendar_event_id="api-event",
                status="success",
                started_at=datetime.now(UTC),
                output_summary={"decision": "missing"},
            )
        )
    with TestClient(app) as client:
        response = client.get("/agent-runs", params={"event_id": "api-event"})
    assert response.status_code == 200
    assert response.json()["runs"][0]["agent_name"] == "review_supplement"


def test_graph_change_notification_trigger_persists_delivery_and_agent_run(tmp_path):
    Session = _db(tmp_path)
    with Session.begin() as session:
        result = build_graph().invoke(
            {
                "event": {"id": "change-event", "summary": "공연"},
                "session": session,
                "trigger_type": "change_notification",
                "change_notification": {
                    "change_type": "director_changed",
                    "event_id": "change-event",
                    "title": "공연",
                },
                "notification_everyone": ["pm@example.com", "staff@example.com"],
                "notification_director_email": "mangyu@example.com",
            }
        )
        assert "change_notification" in result["nodes"]
        deliveries = session.scalars(select(NotificationDelivery)).all()
        assert [row.recipient_email for row in deliveries] == ["mangyu@example.com"]
        runs = session.scalars(select(AgentRun)).all()
        assert runs[-1].agent_name == "change_notification"


def test_change_notification_api_triggers_and_reads_back_deliveries(monkeypatch):
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app

    with TestClient(app) as client:
        response = client.post(
            "/notifications/change",
            json={
                "event_id": "api-notification-event-v2",
                "title": "취소 공연",
                "change_type": "cancelled",
                "recipients": ["pm@example.com", "staff@example.com"],
            },
        )
    assert response.status_code == 201
    assert response.json()["recipients"] == ["pm@example.com", "staff@example.com"]
    with SessionLocal() as session:
        rows = session.scalars(
            select(NotificationDelivery).where(
                NotificationDelivery.calendar_event_id == "api-notification-event-v2"
            )
        ).all()
        assert [row.recipient_email for row in rows] == ["pm@example.com", "staff@example.com"]
