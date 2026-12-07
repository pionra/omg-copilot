import json
from pathlib import Path

from app.config import settings
from app.sync import MemorySyncStore, SyncService


def test_sync_masks_nested_contacts_before_store(monkeypatch):
    monkeypatch.delenv("MASK_CONTACTS", raising=False)
    source = type(
        "Source",
        (),
        {"fetch_events": lambda self, calendar_id: [{
            "id": "privacy-1",
            "summary": "광 담당자 alice@" + "private.example",
            "description": {"notes": ["전화 010-" + "4124-4220", "금액 60"]},
            "location": "서울 / 02 " + "1234 5678",
            "creator": {"email": "pionra@gmail.com"},
            "organizer": {"email": "staff@" + "private.example"},
            "start": {"date": "2026-10-01"},
            "end": {"date": "2026-10-01"},
        }]},
    )()
    store = MemorySyncStore()

    SyncService(source, store).sync("fixture-calendar")
    event = store.load().events[0]

    assert "alice@" + "private.example" not in json.dumps(event)
    assert "staff@" + "private.example" not in json.dumps(event)
    assert "010-" + "4124-4220" not in json.dumps(event)
    assert "02 " + "1234 5678" not in json.dumps(event)
    assert event["creator"]["email"] == "pionra@gmail.com"
    assert event["description"]["notes"][1] == "금액 60"


def test_mask_contacts_can_be_disabled(monkeypatch):
    monkeypatch.setenv("MASK_CONTACTS", "false")
    assert settings().mask_contacts is False


def test_reset_demo_never_writes_snapshot_copy_into_repository():
    source = Path(__file__).parents[2] / "deploy" / "reset_demo.py"
    text = source.read_text(encoding="utf-8")
    assert "fixtures/calendar_snapshot_restored.json" not in text