from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.graph import build_graph
from app.migrations import upgrade
from app.models import AgentRun


def test_settlement_graph_node_records_event_and_version(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'graph-settlement.sqlite'}")
    upgrade(engine)
    Session = sessionmaker(bind=engine)
    with Session() as session:
        result = build_graph().invoke({
            "event": {"id": "event-1"}, "session": session,
            "trigger_type": "settlement_close", "settlement_request": True,
            "settlement_month": "2026-11", "settlement_items": [
                {"event_id": "event-1", "version_id": "version-7", "version_number": 7,
                 "person": "선겸", "amount": 300, "kind": "freelance_labor"},
            ],
        })
        logs = session.scalars(select(AgentRun)).all()
    assert result["nodes"] == ["orchestrator", "settlement"]
    assert result["settlement_result"]["total_amount_manwon"] == 300
    assert logs[-1].agent_name == "settlement"
    assert logs[-1].calendar_event_id == "event-1"
    assert logs[-1].event_version_id == "version-7"
    assert logs[-1].output_summary["tax_calculated"] is False
