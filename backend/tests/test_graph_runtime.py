from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.graph import build_graph
from app.migrations import upgrade
from app.models import AgentRun
from app.sync import MemorySyncStore, SyncPoller, SyncService


class FakeMail:
    def __init__(self):
        self.calls = []

    def send(self, **kwargs):
        self.calls.append(kwargs)
        return type("Result", (), {"outcome": "sent", "delivery_id": "delivery-1"})()


def test_langgraph_runs_parse_review_and_supplement_nodes_and_logs(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    raw = {
        "id": "runtime-event-1",
        "summary": "공연-광(업체)",
        "location": "",
        "description": "",
        "start": {"date": "2026-12-05"},
        "end": {"date": "2026-12-05"},
    }
    mail = FakeMail()
    with Session() as session:
        result = build_graph().invoke({
            "event": raw,
            "session": session,
            "mail_service": mail,
            "mail_candidates": [],
            "trigger_type": "calendar_sync",
        })
        logs = session.scalars(select(AgentRun).order_by(AgentRun.started_at)).all()

    assert result["nodes"] == [
        "orchestrator", "collector_parser", "review_supplement", "supplement_request"
    ]
    assert len(logs) >= 3
    assert [log.agent_name for log in logs[:3]] == [
        "orchestrator", "collector_parser", "review_supplement"
    ]
    assert logs[-1].agent_name == "supplement_request"
    assert all(log.calendar_event_id == "runtime-event-1" for log in logs)
    assert all(log.input_summary["event_id"] == "runtime-event-1" for log in logs)
    assert len(mail.calls) == 1


def test_app_marked_event_is_version_only_and_not_reprocessed(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    raw = {
        "id": "app-event-1",
        "summary": "공연-광",
        "extendedProperties": {"private": {"omg_app_version": "v2", "omg_edit_id": "edit-1"}},
    }
    with Session() as session:
        result = build_graph().invoke({"event": raw, "session": session})
        logs = session.scalars(select(AgentRun)).all()

    assert result["nodes"] == ["orchestrator"]
    assert result["skipped"] is True
    assert len(logs) == 1
    assert logs[0].output_summary["decision"] == "version_only"


def test_sync_reinspects_app_marked_event_without_resending_supplement_mail(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'reinspect.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    raw = {
        "id": "app-event-reinspect",
        "summary": "공연-광",
        "start": {"date": "2026-12-01"},
        "end": {"date": "2026-12-02"},
        "extendedProperties": {"private": {"omg_app_version": "v2", "omg_edit_id": "edit-1"}},
    }
    with Session() as session:
        result = build_graph().invoke(
            {
                "event": raw,
                "session": session,
                "reinspect_marked": True,
                "mail_service": None,
            }
        )
        logs = session.scalars(select(AgentRun)).all()
    assert "collector_parser" in result["nodes"]
    assert result.get("mail_outcome") == "suppressed"
    assert logs[-1].output_summary["decision"] == "suppressed_app_marked_change"


def test_sync_poller_can_be_disabled_and_invokes_only_changed_events(monkeypatch):
    class Source:
        def __init__(self):
            self.events = [
                [{"id": "one", "summary": "x", "start": {"date": "2026-10-01"}}],
                [{"id": "one", "summary": "changed", "start": {"date": "2026-10-01"}}],
            ]
            self.i = 0
        def fetch_events(self, calendar_id):
            value = self.events[min(self.i, 1)]
            self.i += 1
            return value

    service = SyncService(Source(), MemorySyncStore())
    seen = []
    poller = SyncPoller(service, lambda event: seen.append(event), enabled=False)
    assert poller.poll() is None
    poller.enabled = True
    poller.poll()
    poller.poll()
    assert [event["id"] for event in seen] == ["one"]
    monkeypatch.setenv("SYNC_POLL_SECONDS", "7")
    assert SyncPoller.interval_seconds() == 7.0
