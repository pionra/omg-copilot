from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
DEPLOY = ROOT / "deploy" / "mac"


def test_shell_scripts_load_env_and_extend_path() -> None:
    for script in sorted(DEPLOY.glob("*.sh")):
        text = script.read_text()
        assert "set -a" in text
        assert ". ./.env" in text
        assert "/opt/homebrew/bin:/usr/local/bin" in text


def test_minimal_environment_dry_run_does_not_need_live_copy(tmp_path: Path) -> None:
    env = {
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
        "DEPLOY_DRY_RUN": "1",
    }

    for script in sorted(DEPLOY.glob("deploy*.sh")) + [DEPLOY / "reset-demo.sh"]:
        result = subprocess.run(
            ["bash", str(script)],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr
        assert not (tmp_path / "omg-live").exists()


def test_plists_use_live_copy_not_development_tree() -> None:
    for plist in DEPLOY.glob("*.plist"):
        text = plist.read_text()
        assert "/Users/pion/omg-live" in text
        assert "/Users/pion/kmu-agent/last_test/git" not in text


def test_update_live_clones_master_and_runs_frontend_install_and_build(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    log = tmp_path / "npm.log"
    fake_npm = fake_bin / "npm"
    fake_npm.write_text(
        "#!/bin/sh\n"
        f"printf '%s:%s\\n' \"$PWD\" \"$*\" >> {log}\n"
    )
    fake_npm.chmod(0o755)
    live = tmp_path / "omg-live"
    env = os.environ.copy()
    env.update({"OMG_ROOT": str(live), "NPM_BIN": str(fake_npm), "PATH": f"{fake_bin}:{env['PATH']}"})

    result = subprocess.run(
        ["bash", str(DEPLOY / "update-live.sh")],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    assert "live copy updated:" in result.stdout
    assert (live / ".git").is_dir()
    assert (live / ".env").is_file()
    calls = log.read_text().splitlines()
    assert any(line.endswith(":ci --no-audit --no-fund") for line in calls)
    assert any(line.endswith(":run build") for line in calls)
    assert all(str(live / "frontend") in line for line in calls)


def test_linux_update_dry_run_installs_both_demo_units_with_sudo() -> None:
    script = (ROOT / "deploy" / "linux" / "update-live.sh").read_text()
    result = subprocess.run(
        ["bash", str(ROOT / "deploy" / "linux" / "update-live.sh")],
        cwd=ROOT,
        env={"DRY_RUN": "1", "OMG_ROOT": "/tmp/d32-test-live", "PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=True,
    )
    assert "sudo install" in result.stdout
    assert "sudo systemctl daemon-reload" in result.stdout
    assert "omg-reset-demo.service" in result.stdout
    assert "omg-reset-demo.timer" in result.stdout


def test_reset_demo_skips_missing_ics_but_recreates_database(tmp_path: Path) -> None:
    db_path = tmp_path / "demo.sqlite"
    missing_ics = tmp_path / "missing.ics"
    env = os.environ.copy()
    env.update(
        {
            "OMG_DB_PATH": str(db_path),
            "TEST_ICS_ARCHIVE": str(missing_ics),
            "CALENDAR_SNAPSHOT_PATH": str(ROOT / "fixtures/calendar_snapshot_2026-11-21.json"),
            "GOOGLE_CALENDAR_ID": "fixture-calendar",
        }
    )

    result = subprocess.run(
        [sys.executable, str(ROOT / "deploy" / "reset_demo.py"), "--restore-test-calendar"],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    assert "skipped calendar restore" in result.stdout
    assert "imported 2000 fixture events" in result.stdout
    assert db_path.is_file()


def test_reset_preserves_operational_history_and_records_each_run(tmp_path: Path) -> None:
    db_path = tmp_path / "history.sqlite"
    snapshot_path = ROOT / "fixtures/calendar_snapshot_2026-11-21.json"
    first_event = json.loads(snapshot_path.read_text())[0]
    seed = """
from datetime import datetime, timezone
from app.db import engine
from app.migrations import upgrade
from app.models import AgentRun, AgentRunStep, CalendarEvent, CalendarSource, OpsRun
from sqlalchemy.orm import Session
upgrade(engine)
now = datetime.now(timezone.utc)
with Session(engine) as s:
    source = CalendarSource(google_calendar_id='fixture-calendar', display_name='seed', source_kind='fixture', is_write_allowed=False)
    s.add(source); s.flush()
    event = CalendarEvent(calendar_source_id=source.id, google_event_id=EVENT_ID, ical_uid=EVENT_ID, google_etag='seed', raw_start=now, raw_end=now, raw_title='seed event')
    s.add(event); s.flush()
    s.add(OpsRun(id='ops-seed', run_type='ops_briefing', trigger_type='manual', status='success', started_at=now, finished_at=now, briefing='keep me', result={'detail': 'preserve'}))
    s.add(AgentRun(id='agent-seed', agent_name='collector_parser', trigger_type='manual', calendar_event_id=event.id, status='success', started_at=now, finished_at=now, output_summary={'detail': 'keep me'}))
    s.add(AgentRunStep(id='step-seed', agent_run_id='agent-seed', step_name='parse', status='success', started_at=now, finished_at=now, detail={'detail': 'keep me'}))
    s.commit()
""".replace("EVENT_ID", repr(first_event["id"]))
    env = os.environ.copy()
    env.update({"OMG_DB_PATH": str(db_path), "TEST_ICS_ARCHIVE": str(tmp_path / "missing.ics"), "CALENDAR_SNAPSHOT_PATH": str(snapshot_path), "GOOGLE_CALENDAR_ID": "fixture-calendar", "PYTHONPATH": str(ROOT / "backend")})
    subprocess.run([sys.executable, "-c", seed], cwd=ROOT, env=env, check=True)
    command = [sys.executable, str(ROOT / "deploy/reset_demo.py")]
    subprocess.run(command, cwd=ROOT, env=env, check=True, capture_output=True, text=True)
    subprocess.run(command, cwd=ROOT, env=env, check=True, capture_output=True, text=True)

    with sqlite3.connect(db_path) as conn:
        ops = conn.execute("SELECT id, run_type, status, started_at, finished_at, briefing, result FROM ops_runs ORDER BY id").fetchall()
        agent = conn.execute("SELECT id, calendar_event_id, status, output_summary FROM agent_runs WHERE id='agent-seed'").fetchone()
        step = conn.execute("SELECT id, agent_run_id, detail FROM agent_run_steps WHERE id='step-seed'").fetchone()
    assert len(ops) == 3
    by_id = {row[0]: row for row in ops}
    assert by_id['ops-seed'][:3] == ('ops-seed', 'ops_briefing', 'success')
    assert sum(row[1] == 'demo_reset' and row[2] == 'success' for row in ops) == 2
    assert all(by_id[row[0]][3] and by_id[row[0]][4] for row in ops if row[1] == 'demo_reset')
    assert agent and agent[0] == 'agent-seed' and agent[1] and agent[2] == 'success' and 'keep me' in agent[3]
    assert step and step[0] == 'step-seed' and step[1] == 'agent-seed' and 'keep me' in step[2]
