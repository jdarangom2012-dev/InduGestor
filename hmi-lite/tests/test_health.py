from fastapi.testclient import TestClient

from indugestor_hmi.main import create_app


def test_health_responde_ok(settings, clock) -> None:
    with TestClient(create_app(settings, clock=clock), client=("127.0.0.1", 1)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert client.get("/ready").json() == {
            "status": "ready",
            "checks": {"database": True, "config_loaded": True, "scheduler_running": True},
        }
        assert "hmi_up 1" in client.get("/metrics").text


def test_red_no_permitida_recibe_403_neutral(settings, clock) -> None:
    with TestClient(create_app(settings, clock=clock), client=("10.20.30.40", 1)) as client:
        for path in ("/health", "/ready", "/metrics", "/api/local/v1/devices"):
            response = client.get(path)
            assert response.status_code == 403
            assert response.json()["code"] == "permission_denied"


def test_red_configurada_si_entra(tmp_path, clock) -> None:
    from indugestor_hmi.config import Settings, parse_networks

    settings = Settings(db_path=tmp_path / "x.db", allowed_networks=parse_networks("10.20.0.0/16"))
    with TestClient(create_app(settings, clock=clock), client=("10.20.30.40", 1)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/local/v1/devices").status_code == 401
