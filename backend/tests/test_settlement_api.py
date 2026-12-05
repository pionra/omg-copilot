from fastapi.testclient import TestClient


def test_settlement_cors_allows_explicit_frontend_origin_with_credentials(monkeypatch):
    monkeypatch.setenv("SETTLEMENT_PASSWORD", "server-only-secret")
    from app.main import app

    with TestClient(app) as client:
        response = client.options(
            "/settlement/auth",
            headers={
                "Origin": "http://127.0.0.1:3002",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:3002"
        assert response.headers["access-control-allow-credentials"] == "true"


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
