"""Auditoría: redacción central, consulta con alcance, exportación CSV acotada y segura."""

import csv
import io
from datetime import date, timedelta
from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.audit.redaction import REDACTED, redact
from apps.audit.services import record
from apps.audit.views import safe_cell

from .conftest import PASSWORD, client_for, login, make_user

EVENTS = "/api/v1/audit/events/"
EXPORT = "/api/v1/audit/events/export/"


# --- Redacción ------------------------------------------------------------------------------------


def test_redaccion_recursiva_sin_importar_mayusculas_ni_separadores() -> None:
    data = {
        "Password": "a",
        "new_password": "b",
        "nested": {
            "Authorization": "Bearer x",
            "list": [{"sessionid": "s", "CSRF-Token": "c"}, {"ok": 1}],
            "deeper": {"api_key": "k", "Cookie": "sessionid=abc", "refresh_token": "r"},
        },
        "tuple": ({"x-csrftoken": "c"},),
        "texto": "Bearer abc.def",
        "cookie_header": "sessionid=abc; csrftoken=def",
        "harmless": "valor",
        "Contraseña": "ñ",
    }
    result = redact(data)
    flat = str(result)
    for secret in ("'a'", "'b'", "Bearer x", "'s'", "'c'", "'k'", "abc", "'r'", "'ñ'"):
        assert secret not in flat
    assert result["harmless"] == "valor"
    assert result["nested"]["list"][1] == {"ok": 1}
    assert result["Password"] == REDACTED and result["texto"] == REDACTED
    assert data["Password"] == "a"  # el original no cambia


def test_record_siempre_redacta(db: None) -> None:
    event = record(
        None,
        AuditEvent.Action.USER_UPDATED,
        changes={"password": {"before": "x", "after": "y"}, "email": {"before": "a", "after": "b"}},
        payload={"Token": "t", "inner": [{"PASSWORD": "p"}]},
    )
    event.refresh_from_db()
    assert event.changes["password"] == REDACTED
    assert event.details["payload"]["Token"] == REDACTED
    assert event.details["payload"]["inner"][0]["PASSWORD"] == REDACTED


def test_ningun_evento_de_autenticacion_guarda_la_contrasena(api: APIClient, db: None) -> None:
    make_user("secreto")
    login(api, "secreto", "Clave-Equivocada-123")
    login(api, "secreto")
    for event in AuditEvent.objects.all():
        assert PASSWORD not in str(event.details) and "Clave-Equivocada-123" not in str(
            event.details
        )


# --- Consulta -------------------------------------------------------------------------------------


@pytest.fixture
def auditor(org: dict[str, Any]) -> Any:
    return make_user("auditora.a", "Auditor", access=((org["a"], None),))


def test_auditor_ve_su_empresa_y_no_la_otra(auditor: Any, org: dict[str, Any]) -> None:
    record(None, AuditEvent.Action.ORG_UPDATED, company_id=org["a"].id, entity_id="a")
    record(None, AuditEvent.Action.ORG_UPDATED, company_id=org["b"].id, entity_id="b")
    record(None, AuditEvent.Action.ORG_UPDATED, plant_id=org["plant_a1"].id, entity_id="p")
    client = client_for(auditor)
    ids = {
        e["entity_id"]
        for e in client.get(EVENTS, {"action": "organization.updated"}).json()["results"]
    }
    assert ids == {"a", "p"}
    other = AuditEvent.objects.get(entity_id="b")
    assert client.get(f"{EVENTS}{other.public_id}/").status_code == 404


def test_consulta_se_audita_y_sin_permiso_se_rechaza(auditor: Any, org: dict[str, Any]) -> None:
    client_for(auditor).get(EVENTS, {"outcome": "success"})
    viewed = AuditEvent.objects.get(action=AuditEvent.Action.AUDIT_VIEWED)
    assert viewed.details["filters"] == {"outcome": "success"}
    operator = make_user("op.audit", "Operario", access=((org["a"], org["plant_a1"]),))
    assert client_for(operator).get(EVENTS).status_code == 403
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.AUDIT_VIEWED, outcome="denied"
    ).exists()


def test_filtros_validados(auditor: Any) -> None:
    client = client_for(auditor)
    assert client.get(EVENTS, {"action": "inventada"}).status_code == 400
    assert client.get(EVENTS, {"date_from": "13/12/2026"}).status_code == 400
    assert client.get(EVENTS, {"actor": "x"}).status_code == 400
    assert client.get(EVENTS, {"correlation_id": "abc"}).status_code == 200


def test_sin_rutas_de_edicion_ni_borrado(auditor: Any) -> None:
    event = record(None, AuditEvent.Action.LOGIN_SUCCESS)
    client = client_for(auditor)
    url = f"{EVENTS}{event.public_id}/"
    assert client.patch(url, {"action": "x"}, format="json").status_code == 405
    assert client.put(url, {"action": "x"}, format="json").status_code == 405
    assert client.delete(url).status_code == 405
    assert client.post(EVENTS, {"action": "x"}, format="json").status_code == 405


def test_correlation_id_consultable(auditor: Any, org: dict[str, Any]) -> None:
    client = client_for(auditor)
    response = client.get(EVENTS, HTTP_X_REQUEST_ID="consulta-auditoria-1")
    assert response.status_code == 200
    event = AuditEvent.objects.get(correlation_id="consulta-auditoria-1")
    assert event.action == AuditEvent.Action.AUDIT_VIEWED
    found = client.get(EVENTS, {"correlation_id": "consulta-auditoria-1"}).json()["results"]
    assert [e["id"] for e in found] == [str(event.public_id)]


# --- Exportación ----------------------------------------------------------------------------------


def test_celdas_sin_formulas() -> None:
    for value in ("=1+1", "+cmd", "-2", "@SUM(A1)", "\t=x", "\r=y"):
        assert safe_cell(value).startswith("'")
    assert safe_cell("normal") == "normal" and safe_cell(None) == ""


def test_exportacion_exige_rango_y_limite(auditor: Any, settings: Any) -> None:
    client = client_for(auditor)
    assert client.get(EXPORT).status_code == 400
    assert client.get(EXPORT, {"date_from": "2027-01-01"}).status_code == 400
    too_long = client.get(EXPORT, {"date_from": "2027-01-01", "date_to": "2027-03-01"})
    assert too_long.status_code == 400 and "date_to" in too_long.json()["fields"]
    reversed_range = client.get(EXPORT, {"date_from": "2027-01-05", "date_to": "2027-01-01"})
    assert reversed_range.status_code == 400
    assert (
        AuditEvent.objects.filter(
            action=AuditEvent.Action.AUDIT_EXPORTED, outcome="failure"
        ).count()
        == 4
    )


def test_exportacion_csv_segura_y_auditada(auditor: Any, org: dict[str, Any]) -> None:
    record(
        None,
        AuditEvent.Action.ORG_UPDATED,
        company_id=org["a"].id,
        username='=HYPERLINK("http://x")',
        entity_id="+SUM(1)",
        note="@ataque",
    )
    today = date.today()
    response = client_for(auditor).get(
        EXPORT, {"date_from": str(today - timedelta(days=1)), "date_to": str(today)}
    )
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0][0] == "id"
    data = [r for r in rows[1:] if r[2] == "organization.updated"]
    assert data[0][6].startswith("'=") and data[0][8].startswith("'+")
    for row in rows[1:]:
        for cell in row:
            assert not cell.startswith(("=", "+", "-", "@"))
    exported = AuditEvent.objects.get(action=AuditEvent.Action.AUDIT_EXPORTED, outcome="success")
    assert exported.details["rows"] == len(rows) - 1


def test_exportacion_supera_el_limite_responde_400(
    auditor: Any, org: dict[str, Any], settings: Any
) -> None:
    settings.AUDIT_EXPORT_MAX_ROWS = 2
    for i in range(3):
        record(None, AuditEvent.Action.ORG_UPDATED, company_id=org["a"].id, entity_id=str(i))
    today = date.today()
    response = client_for(auditor).get(EXPORT, {"date_from": str(today), "date_to": str(today)})
    assert response.status_code == 400


def test_admin_de_planta_no_exporta(plant_admin: Any) -> None:
    today = str(date.today())
    response = client_for(plant_admin).get(EXPORT, {"date_from": today, "date_to": today})
    assert response.status_code == 403
    assert client_for(plant_admin).get(EVENTS).status_code == 200


def test_auditoria_es_inmutable(db: None) -> None:
    event = record(None, AuditEvent.Action.LOGIN_SUCCESS)
    with pytest.raises(PermissionError):
        event.save()
    with pytest.raises(PermissionError):
        AuditEvent.objects.filter(pk=event.pk).update(action="x")
    with pytest.raises(PermissionError):
        AuditEvent.objects.filter(pk=event.pk).delete()


@pytest.mark.django_db
def test_eventos_sin_contexto_solo_los_ve_el_superusuario(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    record(None, AuditEvent.Action.LOGIN_FAILED, username="desconocido", outcome="failure")
    auditor = make_user("aud.global", "Auditor", access=((org["a"], None),))
    names = {e["username"] for e in client_for(auditor).get(EVENTS).json()["results"]}
    assert "desconocido" not in names
    names_root = {e["username"] for e in admin_client.get(EVENTS).json()["results"]}
    assert "desconocido" in names_root
