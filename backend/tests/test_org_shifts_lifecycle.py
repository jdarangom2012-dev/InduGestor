"""Turnos (medianoche, solapes, descansos), activación, desactivación y eliminación física."""

from typing import Any

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.organization.models import Area, Company, ProductionLine, Shift

SHIFTS = "/api/v1/shifts/"


def shift(org: dict[str, Any], code: str, start: str, end: str, **extra: Any) -> dict[str, Any]:
    return {
        "plant": str(org["plant_a1"].id),
        "code": code,
        "name": f"Turno {code}",
        "start_time": start,
        "end_time": end,
        "effective_from": "2027-01-01",
        **extra,
    }


# --- Turnos ------------------------------------------------------------------------------------


def test_turno_diurno_y_turno_que_cruza_medianoche(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    day = admin_client.post(SHIFTS, shift(org, "T2", "14:00", "22:00"), format="json")
    assert day.status_code == 201, day.json()
    assert day.json()["crosses_midnight"] is False
    assert day.json()["duration_minutes"] == 480
    night = admin_client.post(
        SHIFTS,
        shift(
            org,
            "T3",
            "22:00",
            "06:00",
            breaks=[{"name": "Cena", "start_time": "02:00", "end_time": "02:30"}],
        ),
        format="json",
    )
    assert night.status_code == 201, night.json()
    body = night.json()
    assert body["crosses_midnight"] is True
    assert body["duration_minutes"] == 480
    assert body["breaks"] == [{"name": "Cena", "start_time": "02:00", "end_time": "02:30"}]
    assert body["plant_timezone"] == "America/Bogota"


@pytest.mark.parametrize(
    ("start", "end"),
    [("13:00", "15:00"), ("05:00", "07:00"), ("00:00", "23:00"), ("10:00", "11:00")],
)
def test_turnos_solapados_se_rechazan(
    admin_client: APIClient, org: dict[str, Any], start: str, end: str
) -> None:
    response = admin_client.post(SHIFTS, shift(org, "TX", start, end), format="json")
    assert response.status_code == 400
    body = response.json()
    assert "T1" in body["fields"]["start_time"][0]


def test_solape_con_turno_nocturno_en_la_madrugada(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    Shift.objects.filter(code="T1").delete()
    assert (
        admin_client.post(SHIFTS, shift(org, "N", "22:00", "06:00"), format="json").status_code
        == 201
    )
    assert (
        admin_client.post(SHIFTS, shift(org, "M", "05:00", "13:00"), format="json").status_code
        == 400
    )
    assert (
        admin_client.post(SHIFTS, shift(org, "M", "06:00", "14:00"), format="json").status_code
        == 201
    )


def test_vigencias_distintas_no_se_solapan(admin_client: APIClient, org: dict[str, Any]) -> None:
    Shift.objects.filter(code="T1").update(effective_to="2027-06-30")
    response = admin_client.post(
        SHIFTS, shift(org, "T1B", "07:00", "15:00", effective_from="2027-07-01"), format="json"
    )
    assert response.status_code == 201
    response = admin_client.post(
        SHIFTS,
        shift(org, "T1C", "07:00", "15:00", effective_from="2027-06-01", effective_to="2027-06-15"),
        format="json",
    )
    assert response.status_code == 400


def test_turno_de_otra_planta_no_se_solapa(admin_client: APIClient, org: dict[str, Any]) -> None:
    payload = shift(org, "T1", "06:00", "14:00", plant=str(org["plant_a2"].id))
    assert admin_client.post(SHIFTS, payload, format="json").status_code == 201


def test_editar_turno_no_choca_consigo_mismo_y_valida_solape(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    url = f"{SHIFTS}{org['shift_a'].id}/"
    assert admin_client.patch(url, {"end_time": "15:00"}, format="json").status_code == 200
    admin_client.post(SHIFTS, shift(org, "T2", "15:00", "23:00"), format="json")
    assert admin_client.patch(url, {"end_time": "16:00"}, format="json").status_code == 400


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"start_time": "08:00", "end_time": "08:00"}, "end_time"),
        ({"start_time": "8am", "end_time": "09:00"}, "start_time"),
        ({"effective_from": "2027-05-01", "effective_to": "2027-04-01"}, "effective_to"),
        ({"breaks": [{"start_time": "16:00", "end_time": "16:30"}]}, "breaks"),
        (
            {
                "breaks": [
                    {"start_time": "17:00", "end_time": "17:30"},
                    {"start_time": "17:15", "end_time": "17:45"},
                ]
            },
            "breaks",
        ),
    ],
)
def test_validaciones_de_turno(
    admin_client: APIClient, org: dict[str, Any], payload: dict[str, Any], field: str
) -> None:
    base = shift(org, "T2", "14:00", "22:00")
    base.update(payload)
    if field == "breaks" and "start_time" not in payload:
        base["start_time"], base["end_time"] = "14:00", "16:00"
    response = admin_client.post(SHIFTS, base, format="json")
    assert response.status_code == 400
    assert field in response.json()["fields"], response.json()


def test_descansos_se_reemplazan_en_transaccion(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    url = f"{SHIFTS}{org['shift_a'].id}/"
    first = [{"name": "A", "start_time": "09:00", "end_time": "09:15"}]
    assert (
        admin_client.patch(url, {"breaks": first}, format="json").json()["breaks"][0]["name"] == "A"
    )
    invalid = [{"name": "B", "start_time": "20:00", "end_time": "20:15"}]
    assert admin_client.patch(url, {"breaks": invalid}, format="json").status_code == 400
    assert [b.name for b in org["shift_a"].breaks.all()] == ["A"]
    event = AuditEvent.objects.filter(action=AuditEvent.Action.ORG_UPDATED).first()
    assert event is not None and "breaks" in event.details["changes"]


# --- Activación y desactivación ----------------------------------------------------------------


def test_desactivar_exige_motivo_y_conserva_historico(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    area = org["area_a"]
    url = f"/api/v1/areas/{area.id}/"
    response = admin_client.post(f"{url}deactivate/", {}, format="json")
    assert response.status_code == 400
    assert "reason" in response.json()["fields"]
    response = admin_client.post(
        f"{url}deactivate/", {"reason": "Remodelación del área"}, format="json"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_active"] is False
    assert body["deactivation_reason"] == "Remodelación del área"
    assert body["deactivated_by"] == "raiz"
    # El histórico permanece: la línea sigue existiendo y referenciando el área.
    line = admin_client.get(f"/api/v1/lines/{org['line_a'].id}/").json()
    assert line["area"] == str(area.id)
    assert admin_client.get("/api/v1/areas/?is_active=false").json()["count"] == 1
    history = admin_client.get(f"{url}history/").json()["results"]
    assert history[0]["action"] == "organization.deactivated"
    assert history[0]["reason"] == "Remodelación del área"
    assert (
        admin_client.post(f"{url}deactivate/", {"reason": "otra vez"}, format="json").status_code
        == 409
    )


def test_padre_inactivo_no_acepta_configuraciones(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    plant = org["plant_a1"]
    admin_client.post(
        f"/api/v1/plants/{plant.id}/deactivate/", {"reason": "Cierre temporal"}, format="json"
    )
    for url, payload, field in [
        ("/api/v1/areas/", {"plant": str(plant.id), "code": "N", "name": "N"}, "plant"),
        ("/api/v1/lines/", {"area": str(org["area_a"].id), "code": "N", "name": "N"}, "area"),
        ("/api/v1/shifts/", shift(org, "T9", "14:00", "22:00"), "plant"),
    ]:
        response = admin_client.post(url, payload, format="json")
        assert response.status_code == 400, url
        assert "inactiva" in response.json()["fields"][field][0]
    response = admin_client.patch(
        f"/api/v1/lines/{org['line_a'].id}/", {"name": "X"}, format="json"
    )
    assert response.status_code == 400
    # No se reactiva un hijo mientras el padre esté inactivo.
    admin_client.post(
        f"/api/v1/areas/{org['area_a'].id}/deactivate/", {"reason": "Prueba"}, format="json"
    )
    response = admin_client.post(f"/api/v1/areas/{org['area_a'].id}/activate/", {}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "inactive_parent"
    # Reactivada la planta, el área se puede activar.
    assert (
        admin_client.post(f"/api/v1/plants/{plant.id}/activate/", {}, format="json").status_code
        == 200
    )
    assert (
        admin_client.post(
            f"/api/v1/areas/{org['area_a'].id}/activate/", {}, format="json"
        ).status_code
        == 200
    )


def test_activar_turno_valida_solapes(admin_client: APIClient, org: dict[str, Any]) -> None:
    url = f"{SHIFTS}{org['shift_a'].id}/"
    admin_client.post(f"{url}deactivate/", {"reason": "Cambio de horario"}, format="json")
    assert (
        admin_client.post(SHIFTS, shift(org, "T1N", "07:00", "15:00"), format="json").status_code
        == 201
    )
    response = admin_client.post(f"{url}activate/", {}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "shift_overlap"


# --- Eliminación física ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "key"),
    [("companies", "a"), ("sites", "site_a"), ("plants", "plant_a1"), ("areas", "area_a")],
)
def test_no_se_elimina_un_maestro_con_relacionados(
    admin_client: APIClient, org: dict[str, Any], url: str, key: str
) -> None:
    response = admin_client.delete(f"/api/v1/{url}/{org[key].id}/")
    assert response.status_code == 409
    assert response.json()["code"] == "has_dependents"
    assert type(org[key]).objects.filter(pk=org[key].pk).exists()


def test_maestro_sin_uso_se_elimina_y_queda_auditado(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    plant = org["plant_a2"]
    assert admin_client.delete(f"/api/v1/plants/{plant.id}/").status_code == 204
    event = AuditEvent.objects.get(action=AuditEvent.Action.ORG_DELETED)
    assert event.entity_id == str(plant.id)
    assert event.details["values"]["code"] == "P2"


def test_postgresql_protege_la_eliminacion_fisica(org: dict[str, Any]) -> None:
    from django.db.models import ProtectedError

    with pytest.raises(ProtectedError):
        Company.objects.filter(pk=org["a"].pk).delete()


def test_postgresql_exige_misma_planta_entre_linea_y_area(org: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductionLine.objects.create(
            plant=org["plant_a2"], area=org["area_a"], code="MAL", name="Inconsistente"
        )
        # Las FK compuestas son diferidas: se verifican al confirmar.
        from django.db import connection

        connection.check_constraints()
    with pytest.raises(IntegrityError), transaction.atomic():
        Area.objects.create(plant=org["plant_a2"], parent=org["area_a"], code="MAL", name="X")
        from django.db import connection

        connection.check_constraints()


def test_postgresql_unicidad_sin_mayusculas(org: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Company.objects.create(
            code="emp-a", legal_name="X", trade_name="X", tax_id="X", country="CO", timezone="UTC"
        )


def test_postgresql_rechaza_turno_incoherente(org: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Shift.objects.filter(pk=org["shift_a"].pk).update(crosses_midnight=True)
