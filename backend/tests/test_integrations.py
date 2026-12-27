"""Integraciones ERP, SCADA y archivos (Sprint 15).

Datos ficticios. El ERP y el SCADA se simulan con el cliente HTTP de pruebas y un servidor local
en 127.0.0.1: nadie se conecta a sistemas reales.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product
from apps.downtime.models import DowntimeEvent, EquipmentStateEvent
from apps.imports.models import CodeMapping
from apps.integrations import mapping, security, services
from apps.integrations.models import (
    DeadLetter,
    DeliveryAttempt,
    IntegrationDefinition,
    IntegrationKey,
    IntegrationMessage,
    MappingProfile,
)
from apps.orders.models import OrderStatusHistory, ProductionOrder

from .catalog_support import unit
from .execution_support import clock  # noqa: F401
from .integrations_support import (
    API,
    SECRET,
    FakeErp,
    create,
    ready,
    setup,
    signed_get,
    signed_post,
)
from .orders_support import approved_recipe

GOLDEN = Path(__file__).parent / "golden" / "integrations"


@pytest.fixture
def env(org: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    data = setup(org, monkeypatch)
    rec = approved_recipe(org["a"])
    return {**data, **rec}


def golden(name: str, env: dict[str, Any]) -> dict[str, Any]:
    text = (GOLDEN / name).read_text(encoding="utf-8")
    text = text.replace("{product}", env["product"].code)
    text = text.replace("{m1}", env["mats"][0].code).replace("{m2}", env["mats"][1].code)
    return json.loads(text)


def order_message(env: dict[str, Any], message_id: str = "OF-1", **data: Any) -> dict[str, Any]:
    body = golden("order-inbound-v1.json", env)
    body["message_id"] = message_id
    body.pop("revision")
    body["data"].update(data)
    return body


# Firmas, llaves y replay --------------------------------------------------------------------


def test_firma_hmac_ventana_y_formato() -> None:
    secret = b"x" * 40
    body = b'{"a":1}'
    headers = security.signature_headers(secret, body, now=1_800_000_000)
    meta = {
        "HTTP_X_IG_TIMESTAMP": headers["X-IG-Timestamp"],
        "HTTP_X_IG_NONCE": headers["X-IG-Nonce"],
        "HTTP_X_IG_SIGNATURE": headers["X-IG-Signature"],
    }
    assert security.verify(secret, meta, body, now=1_800_000_100)
    for change, code in (
        ({"HTTP_X_IG_SIGNATURE": ""}, "missing_signature"),
        ({"HTTP_X_IG_TIMESTAMP": "abc"}, "invalid_timestamp"),
        ({"HTTP_X_IG_NONCE": "corto"}, "invalid_nonce"),
        ({"HTTP_X_IG_SIGNATURE": "v1=" + "0" * 64}, "invalid_signature"),
        ({"HTTP_X_IG_SIGNATURE": "v2=" + "0" * 64}, "invalid_signature"),
    ):
        with pytest.raises(security.SignatureError) as exc:
            security.verify(secret, {**meta, **change}, body, now=1_800_000_100)
        assert exc.value.code == code
    with pytest.raises(security.SignatureError) as stale:
        security.verify(secret, meta, body, now=1_800_000_000 + 301)
    assert stale.value.code == "stale_signature"
    with pytest.raises(security.SignatureError):
        security.verify(secret, meta, b'{"a":2}', now=1_800_000_100)
    assert security.resolve_secret("env:NO_EXISTE_ESTA") is None
    assert security.resolve_secret("texto plano") is None


def test_llave_credenciales_invalidas_replay_y_auditoria(env: dict[str, Any]) -> None:
    item = create(env["int"], env["a"])
    assert item["secret_available"] is True and item["is_active"] is False
    assert "auth_ref" in item and SECRET not in json.dumps(item)
    # Sin activar no recibe; activar exige el secreto en el servidor.
    key_response = env["int"].post(f"{API}/integrations/{item['id']}/key/", format="json")
    key = key_response.json()["key"]
    assert key.startswith("igk_")
    stored = IntegrationKey.objects.get(integration_id=item["id"])
    assert key not in stored.key_hash + stored.prefix
    body = order_message(env)
    inactive = signed_post("inbound/v1/orders/", body, key)
    assert inactive.status_code == 403 and inactive.json()["code"] == "integration_inactive"
    assert (
        env["int"].post(f"{API}/integrations/{item['id']}/enable/", {}, format="json").status_code
        == 200
    )
    # Llave inexistente, firma con otro secreto, sin firma, firma vencida.
    assert signed_post("inbound/v1/orders/", body, "igk_falsa").status_code == 401
    wrong = signed_post("inbound/v1/orders/", body, key, secret="otro" * 10)
    assert wrong.status_code == 401 and wrong.json()["code"] == "invalid_signature"
    old = signed_post("inbound/v1/orders/", body, key, timestamp=time.time() - 600)
    assert old.json()["code"] == "stale_signature"
    from rest_framework.test import APIClient

    unsigned = APIClient().post(
        f"{API}/inbound/v1/orders/", body, format="json", HTTP_AUTHORIZATION=f"Bearer {key}"
    )
    assert unsigned.status_code == 401
    # Replay: la misma solicitud firmada no se acepta dos veces.
    content = json.dumps(body).encode()
    headers = security.signature_headers(SECRET.encode(), content)
    first = APIClient().post(
        f"{API}/inbound/v1/orders/",
        data=content,
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_X_IG_TIMESTAMP=headers["X-IG-Timestamp"],
        HTTP_X_IG_NONCE=headers["X-IG-Nonce"],
        HTTP_X_IG_SIGNATURE=headers["X-IG-Signature"],
    )
    assert first.status_code == 201, first.content
    replay = APIClient().post(
        f"{API}/inbound/v1/orders/",
        data=content,
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {key}",
        HTTP_X_IG_TIMESTAMP=headers["X-IG-Timestamp"],
        HTTP_X_IG_NONCE=headers["X-IG-Nonce"],
        HTTP_X_IG_SIGNATURE=headers["X-IG-Signature"],
    )
    assert replay.status_code == 409 and replay.json()["code"] == "replay"
    failures = AuditEvent.objects.filter(action="integrations.auth_failed")
    assert failures.count() == 6
    assert all(
        key not in json.dumps(e.details) and SECRET not in json.dumps(e.details) for e in failures
    )
    # Rotar revoca la anterior; revocar deja sin llave.
    rotated = env["int"].post(f"{API}/integrations/{item['id']}/key/", format="json").json()["key"]
    assert signed_post("inbound/v1/orders/", order_message(env, "OF-2"), key).status_code == 401
    assert signed_post("inbound/v1/orders/", order_message(env, "OF-2"), rotated).status_code == 201
    assert env["int"].post(f"{API}/integrations/{item['id']}/key/revoke/").status_code == 204
    assert signed_post("inbound/v1/orders/", order_message(env, "OF-3"), rotated).status_code == 401


def test_configuracion_valida_url_y_secreto(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    base = {
        "company": str(env["a"].pk),
        "code": "ERP-X",
        "name": "x",
        "type": "erp",
        "direction": "both",
        "system": "ERPX",
        "auth_ref": "env:IG_TEST_ERP_SECRET",
    }
    for change, field in (
        ({"endpoint_url": "http://erp.ejemplo.test/hook"}, "endpoint_url"),
        ({"endpoint_url": "https://user:clave@erp.ejemplo.test/hook"}, "endpoint_url"),
        ({"auth_ref": "mi-secreto-en-texto"}, "auth_ref"),
        ({"code": "erp minúsculas"}, "code"),
        ({"direction": "inbound", "outbound_types": ["consumption"]}, "outbound_types"),
        ({"company": str(env["b"].pk)}, "company"),
    ):
        response = env["int"].post(f"{API}/integrations/", {**base, **change}, format="json")
        assert response.status_code == 400 and field in response.json()["fields"], (
            change,
            response.json(),
        )
    ok = env["int"].post(
        f"{API}/integrations/",
        {**base, "endpoint_url": "https://erp.ejemplo.test/hook"},
        format="json",
    )
    assert ok.status_code == 201
    duplicate = env["int"].post(f"{API}/integrations/", {**base, "code": "ERP-Y"}, format="json")
    assert duplicate.status_code == 409  # mismo sistema externo
    monkeypatch.delenv("IG_TEST_ERP_SECRET")
    blocked = env["int"].post(f"{API}/integrations/{ok.json()['id']}/enable/", {}, format="json")
    assert blocked.status_code == 409 and blocked.json()["code"] == "secret_missing"


# Órdenes: borrador, idempotencia, orden y conflicto ----------------------------------------


def test_orden_entra_en_borrador_idempotente_y_con_conflicto(env: dict[str, Any]) -> None:
    _item, key = ready(env["int"], env["a"])
    body = golden("order-inbound-v1.json", env)
    response = signed_post("inbound/v1/orders/", body, key, HTTP_X_CORRELATION_ID="corr-erp-0001")
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["status"] == "processed" and data["correlation_id"] == "corr-erp-0001"
    order = ProductionOrder.objects.get(pk=data["result"]["entity_id"])
    assert (order.status, order.origin, order.source_system, order.external_no) == (
        "draft",
        "integration",
        "ERPDEMO",
        "OF-1001",
    )
    assert order.requirements.count() == 2
    assert OrderStatusHistory.objects.filter(order=order, correlation_id="corr-erp-0001").exists()
    # Duplicado exacto (el acuse se perdió): mismo resultado, no crea otra orden.
    again = signed_post("inbound/v1/orders/", body, key)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert again.json()["id"] == data["id"]
    # Mismo identificador con otro contenido: conflicto, la orden no cambia.
    changed = json.loads(json.dumps(body))
    changed["data"]["quantity"] = "999"
    conflict = signed_post("inbound/v1/orders/", changed, key)
    assert conflict.status_code == 409 and conflict.json()["status"] == "conflict"
    order.refresh_from_db()
    assert str(order.planned_quantity) in ("1000", "1000.000000")
    assert IntegrationMessage.objects.filter(status="conflict").count() == 1
    # Revisión 2 con otro mensaje: actualiza el borrador; revisión 1 tardía: fuera de orden.
    second = {**body, "message_id": "ERPDEMO-OF-1001-r2", "revision": 2}
    second["data"] = {**body["data"], "quantity": "1200"}
    updated = signed_post("inbound/v1/orders/", second, key)
    assert updated.status_code == 201 and "actualizada" in updated.json()["result"]["note"]
    late = {**body, "message_id": "ERPDEMO-OF-1001-r1-bis", "revision": 1}
    stale = signed_post("inbound/v1/orders/", late, key)
    assert stale.status_code == 422 and stale.json()["errors"][0]["code"] == "out_of_order"
    # Liberada o planeada: el ERP ya no la cambia.
    ProductionOrder.objects.filter(pk=order.pk).update(status="planned")
    third = {**body, "message_id": "ERPDEMO-OF-1001-r3", "revision": 3}
    third["data"] = {**body["data"], "quantity": "1300"}
    locked = signed_post("inbound/v1/orders/", third, key)
    assert locked.status_code == 422 and locked.json()["errors"][0]["code"] == "order_not_draft"


def test_codigos_desconocidos_y_datos_invalidos_se_rechazan(env: dict[str, Any]) -> None:
    _item, key = ready(env["int"], env["a"])
    bad = order_message(env, "OF-BAD", product_code="NO-EXISTE", uom="litros", plant_code="PX")
    bad["data"]["components"].append(
        {"material_code": env["mats"][0].code, "quantity": "-1", "uom": "kg"}
    )
    response = signed_post("inbound/v1/orders/", bad, key)
    assert response.status_code == 422
    codes = {(e["field"], e["code"]) for e in response.json()["errors"]}
    assert ("product_code", "unknown_code") in codes
    assert ("uom", "unknown_code") in codes
    assert ("plant_code", "unknown_code") in codes
    assert ("components[2].quantity", "out_of_range") in codes
    assert not ProductionOrder.objects.exists()
    # Unidad incompatible y fechas sin zona.
    wrong = order_message(env, "OF-BAD2", uom="ea", planned_start="2027-03-01 06:00")
    codes = {e["code"] for e in signed_post("inbound/v1/orders/", wrong, key).json()["errors"]}
    assert {"incompatible_unit", "invalid_date"} <= codes
    # Sobre inválido: 400 sin guardar.
    assert (
        signed_post("inbound/v1/orders/", {"message_id": "x y", "data": {}}, key).status_code == 400
    )
    assert (
        signed_post("inbound/v1/orders/", {"message_id": "A1", "data": [1]}, key).status_code == 400
    )


# Mapeos declarativos -------------------------------------------------------------------------


def test_mapeo_unidades_fechas_y_reintento_tras_equivalencia(env: dict[str, Any]) -> None:
    item, key = ready(env["int"], env["a"])
    definition = golden("mapping-erp-order-v1.json", env)
    # Una definición con código o campos desconocidos no se guarda.
    bad = {"fields": {"external_no": {"source": "A", "transforms": [{"python": "eval()"}]}}}
    rejected = env["int"].post(
        f"{API}/integrations/{item['id']}/mappings/",
        {"message_type": "order", "definition": bad},
        format="json",
    )
    assert rejected.status_code == 400
    draft = env["int"].post(
        f"{API}/integrations/{item['id']}/mappings/",
        {"message_type": "order", "definition": definition, "change_summary": "Formato del ERP"},
        format="json",
    )
    assert draft.status_code == 201, draft.content
    publish = env["int"].post(f"{API}/mapping-profiles/{draft.json()['id']}/publish/")
    assert publish.status_code == 200 and publish.json()["status"] == "published"
    CodeMapping.objects.create(
        company=env["a"],
        system="ERPDEMO",
        kind="plant",
        external_code="PLANTA-1",
        internal_id=env["plant_a1"].pk,
    )
    message = golden("order-erp-format-v1.json", env)
    first = signed_post("inbound/v1/orders/", message, key)
    assert first.status_code == 422
    assert first.json()["errors"][0]["code"] == "unknown_code"  # KGM sin equivalencia
    warnings = {w["field"] for w in first.json()["warnings"]}
    assert "STATUS_TXT" in warnings  # columna inesperada: se avisa y se ignora
    CodeMapping.objects.create(
        company=env["a"],
        system="ERPDEMO",
        kind="unit",
        external_code="KGM",
        internal_id=unit("kg").pk,
    )
    message_id = first.json()["id"]
    retried = env["int"].post(
        f"{API}/integration-messages/{message_id}/retry/",
        {"reason": "Se creó la equivalencia KGM"},
        format="json",
    )
    assert retried.status_code == 200 and retried.json()["status"] == "processed", retried.content
    order = ProductionOrder.objects.get(external_no="000004711")
    assert str(order.planned_quantity).startswith("1250.5")
    assert order.planned_start.isoformat() == "2027-03-01T11:00:00+00:00"  # 06:00 Bogotá
    assert sorted(str(r.quantity).rstrip("0") for r in order.requirements.all()) == [
        "500.2",
        "750.3",
    ]
    stored = IntegrationMessage.objects.get(pk=message_id)
    assert stored.mapping.version_no == 1 and stored.attempts == 2
    # Una versión nueva no altera el histórico.
    definition["fields"]["external_no"]["transforms"] = ["trim", "upper"]
    v2 = (
        env["int"]
        .post(
            f"{API}/integrations/{item['id']}/mappings/",
            {"message_type": "order", "definition": definition},
            format="json",
        )
        .json()
    )
    env["int"].post(f"{API}/mapping-profiles/{v2['id']}/publish/")
    stored.refresh_from_db()
    assert stored.mapping.version_no == 1
    assert MappingProfile.objects.get(version_no=1).status == "retired"
    # Publicado no se edita (PostgreSQL).
    with pytest.raises(DatabaseError), transaction.atomic():
        MappingProfile.objects.filter(version_no=2).update(definition={"fields": {}})


def test_mapeo_tabla_de_valores_y_transformaciones() -> None:
    resolver = mapping.Resolver(None, "X")
    definition = {
        "fields": {
            "event_id": {"source": "id"},
            "line_code": {"source": "linea", "transforms": ["trim", "upper"]},
            "state": {"source": "st", "transforms": [{"map": {"M": "running", "P": "stopped"}}]},
            "started_at": {"source": "t", "transforms": [{"date": "%Y%m%d%H%M%S"}]},
        }
    }
    assert mapping.validate_definition("scada_state", definition) == []
    mapped, problems, ignored = mapping.apply(
        "scada_state",
        definition,
        {"id": "1", "linea": " l1 ", "st": "P", "t": "20270301120000", "x": 1},
        resolver,
    )
    assert problems == [] and ignored == ["x"]
    assert mapped == {
        "event_id": "1",
        "line_code": "L1",
        "state": "stopped",
        "started_at": "2027-03-01T12:00:00+00:00",
    }
    _m, problems, _i = mapping.apply(
        "scada_state", definition, {"id": "1", "linea": "L1", "st": "Z", "t": "x"}, resolver
    )
    assert {p["code"] for p in problems} == {"unknown_code", "invalid_date"}
    assert mapping.validate_definition(
        "scada_state", {"fields": {"state": {"source": "__import__('os')"}}}
    )


# Maestros y SCADA ----------------------------------------------------------------------------


def test_maestros_alta_y_cambio(env: dict[str, Any]) -> None:
    _item, key = ready(env["int"], env["a"])
    body = {
        "message_id": "MAT-NEW-1",
        "data": {
            "code": "MP-900",
            "name": "Harina",
            "base_uom": "kg",
            "material_type": "raw_material",
        },
    }
    assert signed_post("inbound/v1/materials/", body, key).status_code == 201
    material = Material.objects.get(code="MP-900")
    assert material.company_id == env["a"].pk and material.created_by is None
    change = {
        "message_id": "MAT-NEW-2",
        "data": {**body["data"], "name": "Harina fina", "active": "no"},
    }
    assert signed_post("inbound/v1/materials/", change, key).status_code == 201
    material.refresh_from_db()
    assert (material.name, material.is_active) == ("Harina fina", False)
    wrong = {"message_id": "MAT-NEW-3", "data": {**body["data"], "material_type": "joya"}}
    assert (
        signed_post("inbound/v1/materials/", wrong, key).json()["errors"][0]["code"]
        == "unknown_code"
    )
    product = {"message_id": "PRD-1", "data": {"code": "PT-1", "name": "Pan", "base_uom": "ea"}}
    assert signed_post("inbound/v1/products/", product, key).status_code == 201
    assert Product.objects.filter(company=env["a"], code="PT-1").exists()
    assert AuditEvent.objects.filter(
        action__startswith="catalog.", details__integration="ERP-DEMO"
    ).exists()


def test_scada_estado_abre_paro_y_alarma_queda_como_evento(env: dict[str, Any]) -> None:
    _item, key = ready(
        env["int"],
        env["a"],
        code="SCADA-1",
        system="SCADA1",
        type="scada",
        direction="inbound",
        plant=str(env["plant_a1"].pk),
    )
    start = (timezone.now() - timedelta(minutes=30)).isoformat()
    state = {
        "message_id": "EV-1",
        "type": "scada_state",
        "data": {"event_id": "EV-1", "line_code": "L1", "state": "fault", "started_at": start},
    }
    response = signed_post("webhooks/SCADA-1/receiver/", state, key)
    assert response.status_code == 201, response.content
    event = EquipmentStateEvent.objects.get(external_id="EV-1")
    assert event.source == "existing_scada" and event.line == env["line_a"]
    assert DowntimeEvent.objects.filter(state_event=event).exists()
    alarm = {
        "message_id": "AL-1",
        "type": "scada_alarm",
        "data": {
            "alarm_code": "TQ1-ALTO",
            "text": "Nivel alto",
            "severity": "high",
            "line_code": "L1",
            "active": True,
            "occurred_at": start,
        },
    }
    assert signed_post("webhooks/SCADA-1/receiver/", alarm, key).status_code == 201
    message = IntegrationMessage.objects.get(external_id="AL-1")
    assert message.status == "processed" and message.plant_id == env["plant_a1"].pk
    unknown = {
        "message_id": "EV-2",
        "type": "scada_state",
        "data": {"event_id": "EV-2", "line_code": "L1", "state": "explotó", "started_at": start},
    }
    assert signed_post("webhooks/SCADA-1/receiver/", unknown, key).status_code == 422
    # La llave de una integración no sirve en la ruta de otra.
    assert signed_post("webhooks/OTRA/receiver/", state, key).status_code == 401
    # Una integración solo de entrada no expone salida.
    assert signed_get("outbound/v1/production-results/", key).status_code == 403


# Salida: webhooks, reintentos, dead-letter, cursor y conciliación ---------------------------


def _outbound(
    integration: IntegrationDefinition, n: int = 1, ordering: str = "OF-1"
) -> list[IntegrationMessage]:
    return [
        services._outbound(
            integration,
            "production_result",
            str(uuid.uuid4()),
            {"order_no": ordering, "good_qty": str(i + 1)},
            None,
            None,
            ordering,
        )
        for i in range(n)
    ]


def test_webhook_firmado_reintento_y_dead_letter(env: dict[str, Any]) -> None:
    with FakeErp([503, 200]) as erp:
        item, _key = ready(
            env["int"], env["a"], endpoint_url=erp.url, outbound_types=["production_result"]
        )
        integration = IntegrationDefinition.objects.get(pk=item["id"])
        first, second = _outbound(integration, 2)
        counts = services.deliver_due()
        # El primero falla (503) y queda reintentando; el segundo espera (misma orden).
        first.refresh_from_db()
        assert first.status == "retrying" and first.next_attempt_at > timezone.now()
        assert counts["waiting"] == 1
        later = timezone.now() + timedelta(hours=1)
        services.deliver_due(now=later)
        services.deliver_due(now=later)
        first.refresh_from_db()
        second.refresh_from_db()
        assert (first.status, second.status) == ("delivered", "delivered")
        received = erp.received[-1]
        body = received["body"]
        headers = {k.lower(): v for k, v in received["headers"].items()}
        assert (
            headers["x-ig-signature"]
            == f"v1={security.sign(SECRET.encode(), headers['x-ig-timestamp'], headers['x-ig-nonce'], body)}"
        )
        assert json.loads(body)["type"] == "production_result"
        assert headers["x-correlation-id"] == second.correlation_id
        assert DeliveryAttempt.objects.filter(message=first).count() == 2
    # 400: error permanente, directo a dead-letter; reintento manual y cancelación.
    with FakeErp([400]) as erp:
        IntegrationDefinition.objects.filter(pk=integration.pk).update(endpoint_url=erp.url)
        (bad,) = _outbound(integration, 1, "OF-2")
        services.deliver_due()
        bad.refresh_from_db()
        assert bad.status == "dead_letter"
        assert DeadLetter.objects.get(message=bad).reason_code == "http_400"
        assert AuditEvent.objects.filter(action="integrations.message_dead").exists()
        assert env["sup"].post(
            f"{API}/integration-messages/{bad.pk}/retry/", {"reason": "intento sup"}, format="json"
        ).status_code in (403, 404)
        retry = env["int"].post(
            f"{API}/integration-messages/{bad.pk}/retry/",
            {"reason": "Se corrigió el ERP"},
            format="json",
        )
        assert retry.status_code == 200 and retry.json()["status"] == "pending"
        services.deliver_due()
        cancel = env["int"].post(
            f"{API}/integration-messages/{bad.pk}/cancel/",
            {"reason": "El ERP no lo necesita"},
            format="json",
        )
        assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"
        assert DeadLetter.objects.filter(message=bad, resolved_at__isnull=True).count() == 0
    # Sin conexión: 8 intentos y dead-letter por máximo.
    IntegrationDefinition.objects.filter(pk=integration.pk).update(
        endpoint_url="http://127.0.0.1:1/x"
    )
    (lost,) = _outbound(integration, 1, "OF-3")
    moment = timezone.now()
    for _ in range(8):
        services.deliver_due(now=moment)
        moment += timedelta(hours=7)
    lost.refresh_from_db()
    assert lost.status == "dead_letter" and lost.attempts == 8
    assert DeadLetter.objects.get(message=lost).reason_code == "max_attempts"
    assert services.backoff(1) <= 72 and services.backoff(20) <= 6 * 3600


def test_cursor_de_salida_y_conciliacion(env: dict[str, Any]) -> None:
    item, key = ready(env["int"], env["a"], outbound_types=["production_result", "consumption"])
    integration = IntegrationDefinition.objects.get(pk=item["id"])
    messages = _outbound(integration, 3)
    assert all(m.status == "available" for m in messages)
    page = signed_get("outbound/v1/production-results/?after=0&limit=2", key)
    assert page.status_code == 200, page.content
    data = page.json()
    assert [i["id"] for i in data["items"]] == [str(m.pk) for m in messages[:2]]
    nxt = signed_get(f"outbound/v1/production-results/?after={data['cursor']}&limit=2", key).json()
    assert [i["id"] for i in nxt["items"]] == [str(messages[2].pk)]
    acks = signed_post("outbound/v1/acks/", {"message_ids": [str(m.pk) for m in messages[:2]]}, key)
    assert acks.json() == {"confirmed": 2, "already_confirmed": 0, "unknown": 0}
    again = signed_post(
        "outbound/v1/acks/", {"message_ids": [str(messages[0].pk), str(uuid.uuid4())]}, key
    )
    assert again.json() == {"confirmed": 0, "already_confirmed": 1, "unknown": 1}
    assert IntegrationMessage.objects.filter(status="confirmed").count() == 2
    # Exportar la conciliación en CSV.
    export = env["int"].get(
        f"{API}/integrations/{item['id']}/export/", {"type": "production_result"}
    )
    assert export.status_code == 200
    text = export.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("seq,id,external_id,status")
    assert text.count(",confirmed,") == 2


@pytest.mark.usefixtures("clock")
def test_generacion_desde_produccion_real_y_traza(env: dict[str, Any]) -> None:
    """Orden del ERP → liberada → ejecutada → resultado de salida con la misma correlación."""
    _item, key = ready(env["int"], env["a"], outbound_types=["production_result"])
    body = golden("order-inbound-v1.json", env)
    created = signed_post("inbound/v1/orders/", body, key, HTTP_X_CORRELATION_ID="corr-trace-0001")
    assert created.status_code == 201, created.content
    order = ProductionOrder.objects.get(pk=created.json()["result"]["entity_id"])
    # Producción ficticia: una declaración de la orden del ERP.
    from apps.execution.models import ProductionDeclaration

    declaration = _declaration(env, order)
    services.generate(now=timezone.now() + timedelta(minutes=1))
    outbound = IntegrationMessage.objects.get(direction="outbound", external_id=str(declaration.pk))
    assert outbound.correlation_id == "corr-trace-0001"
    payload = services.load_payload(outbound)
    expected = json.loads(
        (GOLDEN / "production-result-outbound-v1.json").read_text(encoding="utf-8")
    )
    assert sorted(payload) == expected["data_keys"]
    assert payload["external_no"] == "OF-1001" and payload["order_no"] == order.order_no
    # Generar otra vez no duplica.
    assert services.generate(now=timezone.now() + timedelta(minutes=2)) == 0
    trace = (
        env["int"].get(f"{API}/integration-trace/", {"correlation_id": "corr-trace-0001"}).json()
    )
    kinds = [step["kind"] for step in trace["steps"]]
    assert kinds.count("message") == 2 and "order" in kinds
    assert trace["orders"][0]["external_no"] == "OF-1001"
    assert ProductionDeclaration.objects.filter(pk=declaration.pk).exists()


def _declaration(env: dict[str, Any], order: ProductionOrder) -> Any:
    """Corre la orden del ERP con los servicios de ejecución y declara 500 kg."""
    from apps.execution.management.commands.seed_execution_roles import seed_execution_roles
    from apps.orders.models import OrderStatus

    from .conftest import client_for, make_user
    from .execution_support import act, reasons
    from .orders_support import PLANNER

    reasons(env["a"])
    seed_execution_roles()
    planner = client_for(make_user("i.plan", PLANNER, access=((env["a"], env["plant_a1"]),)))
    operator = client_for(make_user("i.op", "Operario", access=((env["a"], env["plant_a1"]),)))
    patched = planner.patch(
        f"{API}/production-orders/{order.pk}/",
        {"recipe_version": str(env["version"].pk), "line": str(env["line_a"].pk)},
        format="json",
    )
    assert patched.status_code == 200, patched.content
    order.refresh_from_db()
    if order.deviation_status == "pending":
        accepted = planner.post(
            f"{API}/production-orders/{order.pk}/accept-deviation/",
            {"reason": "Componentes del ERP aceptados"},
            format="json",
        )
        assert accepted.status_code == 200, accepted.content
    for step in ("validate", "release"):
        response = planner.post(f"{API}/production-orders/{order.pk}/{step}/", {}, format="json")
        assert response.status_code == 200, (step, response.content)
    run = act(operator, f"production-orders/{order.pk}/start-run/", {"line": str(env["line_a"].pk)})
    assert run.status_code == 201, run.content
    declared = act(
        operator,
        f"production-runs/{run.json()['id']}/declare/",
        {"good_qty": "500", "rejected_qty": "0"},
    )
    assert declared.status_code in (200, 201), declared.content
    order.refresh_from_db()
    assert order.status in (OrderStatus.IN_PROGRESS, OrderStatus.RELEASED)
    from apps.execution.models import ProductionDeclaration

    return ProductionDeclaration.objects.get(pk=declared.json()["declaration"]["id"])


# Archivos ------------------------------------------------------------------------------------


def _upload(
    client: Any, item: dict[str, Any], name: str, content: bytes, message_type: str = "material"
) -> Any:
    return client.post(
        f"{API}/integrations/{item['id']}/files/preview/",
        {
            "message_type": message_type,
            "file": SimpleUploadedFile(name, content, content_type="text/csv"),
        },
        format="multipart",
    )


def test_csv_malicioso_columnas_inesperadas_y_limites(env: dict[str, Any]) -> None:
    item, _key = ready(env["int"], env["a"])
    csv_text = (
        "code;name;base_uom;material_type;color\n"
        'MP-1;=HYPERLINK("http://x");kg;raw_material;rojo\n'
        "MP-2;Azúcar;kg;raw_material;blanco\n"
        "MP-3;Sal;litros;raw_material;\n"
    )
    preview = _upload(env["int"], item, "maestros.csv", csv_text.encode("utf-8"))
    assert preview.status_code == 201, preview.content
    data = preview.json()
    assert data["counts"] == {"rows": 3, "messages": 3, "valid": 2, "invalid": 1, "validated": 3}
    codes = {w["code"] for w in data["warnings"]}
    assert {"formula_neutralized", "ignored_field"} <= codes
    assert not Material.objects.filter(code="MP-1").exists()  # la vista previa no escribe
    imported = env["int"].post(f"{API}/integration-files/{data['id']}/import/")
    assert imported.status_code == 200, imported.content
    assert imported.json()["counts"]["import"] == {
        "processed": 2,
        "rejected": 1,
        "duplicate": 0,
        "conflict": 0,
    }
    assert Material.objects.get(code="MP-1").name == '\'=HYPERLINK("http://x")'
    assert (
        IntegrationMessage.objects.filter(
            source="file", correlation_id=data["correlation_id"]
        ).count()
        == 3
    )
    # Importar dos veces es idempotente.
    again = env["int"].post(f"{API}/integration-files/{data['id']}/import/")
    assert again.json()["status"] == "imported"
    # Límites: binario, sin encabezado, demasiadas filas, JSON roto.
    assert _upload(env["int"], item, "x.csv", b"PK\x03\x04zip").status_code == 400
    assert _upload(env["int"], item, "x.csv", b";;\n1;2").status_code == 400
    many = "code,name,base_uom,material_type\n" + "".join(
        f"M{i},N,kg,other\n" for i in range(10_001)
    )
    assert _upload(env["int"], item, "x.csv", many.encode()).status_code == 400
    assert _upload(env["int"], item, "x.json", b"{roto").status_code == 400
    assert _upload(env["int"], item, "x.exe", b"a").status_code == 400
    big = SimpleUploadedFile("big.csv", b"a" * (10 * 1024 * 1024 + 1), content_type="text/csv")
    response = env["int"].post(
        f"{API}/integrations/{item['id']}/files/preview/",
        {"message_type": "material", "file": big},
        format="multipart",
    )
    assert response.status_code == 400


def test_orden_en_csv_agrupa_componentes(env: dict[str, Any]) -> None:
    item, _key = ready(env["int"], env["a"])
    m1, m2 = env["mats"][0].code, env["mats"][1].code
    product = env["product"].code
    csv_text = (
        "external_no,plant_code,product_code,quantity,uom,material_code,quantity_c,uom_c\n"
        f"OF-7,P1,{product},1000,kg,{m1},600,kg\n"
        f"OF-7,P1,{product},1000,kg,{m2},400,kg\n"
    )
    definition = mapping.identity("order")
    definition["lines"] = {
        "source": "components",
        "fields": {
            "material_code": {"source": "material_code"},
            "quantity": {"source": "quantity_c"},
            "uom": {"source": "uom_c"},
        },
    }
    draft = env["int"].post(
        f"{API}/integrations/{item['id']}/mappings/",
        {"message_type": "order", "definition": definition},
        format="json",
    )
    assert draft.status_code == 201, draft.content
    env["int"].post(f"{API}/mapping-profiles/{draft.json()['id']}/publish/")
    preview = _upload(env["int"], item, "ordenes.csv", csv_text.encode(), "order").json()
    assert preview["counts"]["messages"] == 1 and preview["counts"]["valid"] == 1, preview
    env["int"].post(f"{API}/integration-files/{preview['id']}/import/")
    assert ProductionOrder.objects.get(external_no="OF-7").requirements.count() == 2


# Permisos, contenido sensible e integridad -----------------------------------------------------


def test_permisos_alcance_y_contenido_sensible(env: dict[str, Any]) -> None:
    item, key = ready(env["int"], env["a"], plant=str(env["plant_a1"].pk))
    signed_post("inbound/v1/orders/", order_message(env, "OF-P"), key)
    message = IntegrationMessage.objects.get(external_id="OF-P")
    assert message.plant_id == env["plant_a1"].pk
    # Supervisor de la planta consulta; no configura (403 auditado); otra planta no ve el mensaje.
    assert env["sup"].get(f"{API}/integration-messages/").json()["count"] == 1
    assert env["sup2"].get(f"{API}/integration-messages/").json()["count"] == 0
    assert env["sup2"].get(f"{API}/integration-messages/{message.pk}/").status_code == 404
    denied = env["sup"].patch(f"{API}/integrations/{item['id']}/", {"name": "x"}, format="json")
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action="integrations.denied").exists()
    assert env["other"].get(f"{API}/integrations/{item['id']}/").status_code == 404
    assert env["nobody"].get(f"{API}/integrations/").status_code == 403
    # Resumen redactado; el contenido completo pide permiso y motivo y queda auditado.
    detail = env["aud"].get(f"{API}/integration-messages/{message.pk}/").json()
    assert "components" in detail["summary"] and "planned_start" not in detail["summary"]
    assert (
        env["aud"]
        .post(
            f"{API}/integration-messages/{message.pk}/payload/",
            {"reason": "revisión"},
            format="json",
        )
        .status_code
        == 403
    )
    no_reason = env["int"].post(
        f"{API}/integration-messages/{message.pk}/payload/", {}, format="json"
    )
    assert no_reason.status_code == 400
    full = env["int"].post(
        f"{API}/integration-messages/{message.pk}/payload/",
        {"reason": "Soporte revisa la orden"},
        format="json",
    )
    assert full.status_code == 200 and full.json()["payload"]["external_no"] == "OF-1001"
    viewed = AuditEvent.objects.get(action="integrations.payload_viewed")
    assert viewed.details["reason"] == "Soporte revisa la orden"
    # El contenido se guarda cifrado.
    assert b"OF-1001" not in bytes(message.payload_ref.ciphertext)
    me = env["int"].get(f"{API}/auth/me/").json()
    assert me["capabilities"]["manage_integrations"] is True
    assert env["sup"].get(f"{API}/auth/me/").json()["capabilities"]["manage_integrations"] is False


def test_integridad_en_postgresql(env: dict[str, Any]) -> None:
    item, key = ready(env["int"], env["a"])
    signed_post("inbound/v1/orders/", order_message(env, "OF-I"), key)
    message = IntegrationMessage.objects.get(external_id="OF-I")
    for change in ({"external_id": "otro"}, {"payload_sha256": "0" * 64}, {"status": "rejected"}):
        with pytest.raises(DatabaseError), transaction.atomic():
            IntegrationMessage.objects.filter(pk=message.pk).update(**change)
    attempt = DeliveryAttempt.objects.filter(message=message).first()
    with pytest.raises(DatabaseError), transaction.atomic():
        DeliveryAttempt.objects.filter(pk=attempt.pk).update(error_code="x")
    with pytest.raises(DatabaseError), transaction.atomic():
        IntegrationKey.objects.filter(integration_id=item["id"]).delete()
    # Mensaje de otra empresa con la integración de A: FK compuesta.
    with pytest.raises(DatabaseError), transaction.atomic():
        IntegrationMessage.objects.filter(pk=message.pk).update(company=env["b"])


def test_retencion_purga_mensajes_y_nonces(env: dict[str, Any]) -> None:
    _item, key = ready(env["int"], env["a"])
    signed_post("inbound/v1/orders/", order_message(env, "OF-R"), key)
    message = IntegrationMessage.objects.get(external_id="OF-R")
    stored_id = message.payload_ref_id
    result = services.purge(now=timezone.now() + timedelta(days=91))
    assert result["messages"] == 1 and result["nonces"] >= 1
    assert not IntegrationMessage.objects.filter(pk=message.pk).exists()
    from apps.imports.models import StoredFile

    assert not StoredFile.objects.filter(pk=stored_id).exists()
    assert ProductionOrder.objects.filter(external_no="OF-1001").exists()  # el MES no se borra


def test_contrato_golden_de_entrada() -> None:
    body = json.loads((GOLDEN / "order-inbound-v1.json").read_text(encoding="utf-8"))
    mapped, problems, ignored = mapping.apply(
        "order", None, body["data"], mapping.Resolver(None, "X")
    )
    assert problems == [] and ignored == []
    assert set(mapped) == set(mapping.CONTRACTS["order"]) | {"components"}
    assert set(mapped["components"][0]) == set(mapping.LINE_CONTRACT)
    assert (
        mapping.validate_definition(
            "order", json.loads((GOLDEN / "mapping-erp-order-v1.json").read_text(encoding="utf-8"))
        )
        == []
    )
