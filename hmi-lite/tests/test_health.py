from fastapi.testclient import TestClient

from indugestor_hmi.main import app


def test_health_responde_ok() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"service": "indugestor-hmi-lite", "status": "ok"}
