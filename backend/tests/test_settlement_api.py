from fastapi.testclient import TestClient


def test_settlement_cors_rejects_unlisted_origin(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "server-only-secret")
    from app.main import app

    with TestClient(app) as client:
        response = client.options(
            "/settlement/auth",
            headers={
                "Origin": "http://127.0.0.1:9999",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_settlement_auth_sets_http_only_cookie_without_echoing_password(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "server-only-secret")
    from app.main import app
    with TestClient(app) as client:
        response = client.post("/settlement/auth", json={"password": "server-only-secret"})
        assert response.status_code == 200
        assert "server-only-secret" not in response.text
        assert response.cookies.get("omg_settlement")
        assert response.headers["set-cookie"].lower().find("httponly") >= 0
        assert client.get("/settlement/2026-11").status_code != 401


def test_settlement_requires_authentication(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "server-only-secret")
    from app.main import app
    with TestClient(app) as client:
        assert client.get("/settlement/2026-11").status_code == 401


def test_settlement_months_api_uses_configured_range(monkeypatch):
    monkeypatch.setenv("OMG_EVENT_RANGE_START", "2026-10-01")
    monkeypatch.setenv("OMG_EVENT_RANGE_END", "2026-12-31")
    from app.main import app

    with TestClient(app) as client:
        months = client.get("/settlement/months").json()
        assert months["months"] == ["2026-10", "2026-11", "2026-12"]
        assert [item["month"] for item in months["overview"]] == months["months"]
        assert all("total_amount_manwon" not in item for item in months["overview"])
        monkeypatch.setenv("OMG_EVENT_RANGE_START", "2027-01-01")
        monkeypatch.setenv("OMG_EVENT_RANGE_END", "2027-02-28")
        assert client.get("/settlement/months").json()["months"] == ["2027-01", "2027-02"]


def test_settlement_december_allowed_and_out_of_range_rejected(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "server-only-secret")
    monkeypatch.setenv("OMG_EVENT_RANGE_END", "2026-12-31")
    from app.main import app

    with TestClient(app) as client:
        client.post("/settlement/auth", json={"password": "server-only-secret"})
        assert client.get("/settlement/2026-12").status_code == 200
        assert client.get("/settlement/2027-01").status_code == 422
