from fastapi.testclient import TestClient

from threadline.app import create_app


def test_local_ui_and_config(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/").status_code == 200
        config = client.get("/api/config").json()
        assert config["source"] == "demo"
        assert "token" not in str(config)
        assert "frame-ancestors 'none'" in client.get("/").headers["Content-Security-Policy"]


def test_cross_origin_and_bad_host_rejected(settings):
    with TestClient(create_app(settings)) as client:
        assert (
            client.post("/api/demo/advance", headers={"Origin": "https://evil.example"}).status_code
            == 403
        )
        assert client.get("/api/config", headers={"Host": "evil.example"}).status_code == 400


def test_memory_api_and_missing_runs(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/memories",
            json={"key": "style", "text": "Brief answers", "session_id": "session-one"},
        )
        assert response.status_code == 201
        mid = response.json()["id"]
        assert len(client.get("/api/memories?session_id=session-two").json()) == 1
        assert client.delete(f"/api/memories/{mid}").status_code == 204
        assert client.get("/api/runs/no-such-run").status_code == 404


def test_invalid_window_rejected(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/ask",
            json={
                "question": "What changed?",
                "session_id": "session-one",
                "since": "2026-12-31",
                "until": "2026-01-01",
            },
        )
        assert response.status_code == 422
