from fastapi.testclient import TestClient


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
