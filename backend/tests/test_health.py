from django.test import Client


def test_health_responde_ok() -> None:
    response = Client().get("/api/v1/health/")
    assert response.status_code == 200
    assert response.json() == {"service": "indugestor-mes", "status": "ok"}


def test_admin_redirige_al_login() -> None:
    response = Client().get("/admin/")
    assert response.status_code == 302
    assert "/admin/login/" in response["Location"]
