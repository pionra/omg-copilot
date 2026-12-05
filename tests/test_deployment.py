from __future__ import annotations

import os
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
