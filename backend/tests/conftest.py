import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import User

PASSWORD = "Planta-Segura-2027"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()


@pytest.fixture
def api() -> APIClient:
    return APIClient(enforce_csrf_checks=True)


@pytest.fixture
def user(db: None) -> User:
    return User.objects.create_user(
        username="operario1",
        email="operario1@planta.test",
        password=PASSWORD,
        full_name="Ana Pérez",
    )


def csrf(client: APIClient) -> str:
    client.get("/api/v1/auth/csrf/")
    return client.cookies["csrftoken"].value


def login(client: APIClient, username: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    token = csrf(client)
    return client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
