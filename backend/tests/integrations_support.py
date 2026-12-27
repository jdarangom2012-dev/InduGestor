"""Apoyo para las pruebas de integraciones (Sprint 15). Datos ficticios; ERP y SCADA simulados."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Self

from rest_framework.test import APIClient

from apps.integrations import security
from apps.integrations.management.commands.seed_integrations_roles import (
    ADMIN,
    seed_integrations_roles,
)

from .conftest import client_for, make_user
from .orders_support import seed_all, sequence

API = "/api/v1"
SECRET_ENV = "IG_TEST_ERP_SECRET"
SECRET = "s3creto-de-prueba-para-firmar-mensajes-0123456789"


def setup(org: dict[str, Any], monkeypatch: Any) -> dict[str, Any]:
    seed_all()
    seed_integrations_roles()
    monkeypatch.setenv(SECRET_ENV, SECRET)
    a, p1 = org["a"], org["plant_a1"]
    sequence(a, p1)
    people = {
        "int": make_user("i.int", ADMIN, access=((a, None),)),
        "sup": make_user("i.sup", "Supervisor", access=((a, p1),)),
        "sup2": make_user("i.sup2", "Supervisor", access=((a, org["plant_a2"]),)),
        "aud": make_user("i.aud", "Auditor", access=((a, None),)),
        "corp": make_user("i.corp", "Administrador corporativo", access=((a, None),)),
        "other": make_user("i.b", ADMIN, access=((org["b"], None),)),
        "nobody": make_user("i.nadie"),
    }
    return {**org, "people": people, **{k: client_for(u) for k, u in people.items()}}


def create(client: APIClient, company: Any, **extra: Any) -> dict[str, Any]:
    body = {
        "company": str(company.pk),
        "code": "ERP-DEMO",
        "name": "ERP ficticio",
        "type": "erp",
        "direction": "both",
        "system": "ERPDEMO",
        "auth_ref": f"env:{SECRET_ENV}",
        **extra,
    }
    response = client.post(f"{API}/integrations/", body, format="json")
    assert response.status_code == 201, response.content
    return response.json()


def ready(client: APIClient, company: Any, **extra: Any) -> tuple[dict[str, Any], str]:
    """Integración activa con llave. Devuelve (integración, llave)."""
    item = create(client, company, **extra)
    enabled = client.post(f"{API}/integrations/{item['id']}/enable/", {}, format="json")
    assert enabled.status_code == 200, enabled.content
    key = client.post(f"{API}/integrations/{item['id']}/key/", {}, format="json")
    assert key.status_code == 201, key.content
    return enabled.json(), key.json()["key"]


def signed_post(
    path: str,
    body: Any,
    key: str,
    *,
    secret: str = SECRET,
    timestamp: float | None = None,
    raw: bytes | None = None,
    **headers: Any,
) -> Any:
    content = raw if raw is not None else json.dumps(body).encode("utf-8")
    sig = security.signature_headers(secret.encode(), content, now=timestamp)
    return APIClient().post(
        f"{API}/{path}",
        data=content,
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_X_IG_TIMESTAMP=sig["X-IG-Timestamp"],
        HTTP_X_IG_NONCE=sig["X-IG-Nonce"],
        HTTP_X_IG_SIGNATURE=sig["X-IG-Signature"],
        **headers,
    )


def signed_get(path: str, key: str, *, secret: str = SECRET) -> Any:
    full = f"{API}/{path}"
    sig = security.signature_headers(secret.encode(), full.encode("utf-8"))
    return APIClient().get(
        full,
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_X_IG_TIMESTAMP=sig["X-IG-Timestamp"],
        HTTP_X_IG_NONCE=sig["X-IG-Nonce"],
        HTTP_X_IG_SIGNATURE=sig["X-IG-Signature"],
    )


class FakeErp:
    """Servidor HTTP en 127.0.0.1 que responde con los códigos de ``plan`` y guarda lo recibido."""

    def __init__(self, plan: list[int] | None = None) -> None:
        self.plan = list(plan or [200])
        self.received: list[dict[str, Any]] = []
        erp = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                erp.received.append({"headers": dict(self.headers), "body": body})
                code = erp.plan.pop(0) if len(erp.plan) > 1 else erp.plan[0]
                self.send_response(code)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args: Any) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/webhooks/mes"

    def __enter__(self) -> Self:
        self.thread.start()
        time.sleep(0.05)
        return self

    def __exit__(self, *args: object) -> None:
        self.server.shutdown()
        self.server.server_close()
