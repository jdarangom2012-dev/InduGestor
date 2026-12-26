"""Utilidades de prueba: base temporal, reloj manual y clientes con sesión."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from indugestor_hmi.clock import ManualClock
from indugestor_hmi.config import Settings
from indugestor_hmi.main import create_app
from indugestor_hmi.security import create_user
from indugestor_hmi.store import Store

# Contraseñas solo de prueba, generadas por ejecución; nunca son de un sistema real.
PASSWORD = "prueba-" + os.urandom(6).hex()
LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=tmp_path / "hmi.db", console_dir=None)


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


def make_users(settings: Settings, clock: ManualClock) -> None:
    store = Store(settings.db_path)
    create_user(store, "ingenieria", PASSWORD, "engineering", clock.now())
    create_user(store, "consulta", PASSWORD, "viewer", clock.now())
    create_user(store, "supervisor", PASSWORD, "supervisor", clock.now())
    create_user(store, "operador", PASSWORD, "operator", clock.now())
    create_user(store, "jefe2", PASSWORD, "supervisor", clock.now())
    store.close()


def login(client: TestClient, username: str) -> TestClient:
    response = client.post(
        "/api/local/v1/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    return client


@pytest.fixture
def app(settings, clock):
    make_users(settings, clock)
    return create_app(settings, clock=clock)


@pytest.fixture
def anon(app) -> Iterator[TestClient]:
    with TestClient(app, client=LOCAL) as client:
        yield client


@pytest.fixture
def eng(app) -> Iterator[TestClient]:
    with TestClient(app, client=LOCAL) as client:
        yield login(client, "ingenieria")


@pytest.fixture
def view(app, eng) -> TestClient:
    # Sin «with»: la app ya está en marcha por ``eng``; este cliente solo tiene otra sesión.
    return login(TestClient(app, client=LOCAL), "consulta")


@pytest.fixture
def sup(app, eng) -> TestClient:
    return login(TestClient(app, client=LOCAL), "supervisor")


@pytest.fixture
def op(app, eng) -> TestClient:
    return login(TestClient(app, client=LOCAL), "operador")


@pytest.fixture
def sup2(app, eng) -> TestClient:
    return login(TestClient(app, client=LOCAL), "jefe2")
