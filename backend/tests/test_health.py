from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app


def test_health_reports_api_and_sqlite() -> None:
    main_module._sync_health = main_module._SyncHealth()
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "sync": {"status": "never_synced", "last_synced_at": None, "last_error": None},
    }


def test_health_exposes_safe_poll_failure_and_logs_it(caplog) -> None:
    main_module._sync_health = main_module._SyncHealth()
    secret = "token=do-not-log Authorization: Bearer credential-value"

    with caplog.at_level("ERROR", logger="omg.sync"):
        main_module._sync_health.failure(RuntimeError(secret))

    body = TestClient(app).get("/health").json()
    assert body["sync"]["status"] == "failure"
    assert body["sync"]["last_error"] == {
        "type": "RuntimeError",
        "message": "sensitive error details redacted",
    }
    assert "do-not-log" not in caplog.text
    assert "credential-value" not in caplog.text


def test_health_clears_last_error_after_success() -> None:
    main_module._sync_health = main_module._SyncHealth()
    main_module._sync_health.failure(RuntimeError("temporary 403"))
    main_module._sync_health.success("2026-12-05T08:00:00+00:00")

    assert TestClient(app).get("/health").json()["sync"] == {
        "status": "success",
        "last_synced_at": "2026-12-05T08:00:00+00:00",
        "last_error": None,
    }
