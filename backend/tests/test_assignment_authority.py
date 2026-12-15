"""Autoridad para asignar roles (decisión de arquitectura del 2026-12-15).

La vigencia de una asignación no se limita a la del administrador que la crea: actúa en nombre
de la empresa o planta. La autoridad se valida al crear o modificar; lo autorizado sigue vigente
aunque después venza el administrador. El escalamiento y el alcance superior siguen bloqueados.
"""

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security.authz import Authorization
from apps.security.models import Role, RoleAssignment

from .conftest import assign, client_for, make_role, make_user

ASSIGNMENTS = "/api/v1/security/assignments/"
pytestmark = pytest.mark.django_db


def role_id(name: str) -> str:
    return str(Role.objects.get(group__name=name).pk)


@pytest.fixture
def temp_admin(org: dict[str, Any]) -> User:
    """Administrador de planta con asignación temporal (vence en 2 días)."""
    user = make_user("planta.temporal")
    assign(
        user,
        "Administrador de planta",
        org["a"],
        org["plant_a1"],
        valid_until=timezone.now() + timedelta(days=2),
    )
    return user


@pytest.fixture
def worker(org: dict[str, Any]) -> User:
    """Persona de la planta (visible para el administrador por su asignación de Calidad)."""
    user = make_user("operario.nuevo")
    assign(user, "Calidad", org["a"], org["plant_a1"])
    return user


def expire(user: User) -> None:
    """El administrador deja de estar vigente (su asignación venció hace un minuto)."""
    now = timezone.now()
    RoleAssignment.objects.filter(user=user).update(
        valid_from=now - timedelta(days=10), valid_until=now - timedelta(minutes=1)
    )
    Authorization.forget(user)


def create(client: Any, worker: User, role: str, **scope: Any) -> Any:
    return client.post(
        ASSIGNMENTS, {"user": str(worker.public_id), "role": role_id(role), **scope}, format="json"
    )


def test_admin_temporal_crea_asignaciones_indefinidas_o_mas_largas_que_la_suya(
    temp_admin: User, worker: User, org: dict[str, Any]
) -> None:
    client = client_for(temp_admin)
    plant = str(org["plant_a1"].id)
    indefinite = create(client, worker, "Operario", plant=plant)
    assert indefinite.status_code == 201, indefinite.json()
    assert indefinite.json()["valid_until"] is None
    longer = create(
        client,
        worker,
        "Supervisor",
        plant=plant,
        valid_until=(timezone.now() + timedelta(days=365)).isoformat(),
    )
    assert longer.status_code == 201, longer.json()
    # Y puede extender la vigencia de una asignación más allá de la suya.
    extended = client.patch(
        f"{ASSIGNMENTS}{longer.json()['id']}/",
        {"valid_until": (timezone.now() + timedelta(days=730)).isoformat()},
        format="json",
    )
    assert extended.status_code == 200, extended.json()


def test_admin_vencido_no_crea_modifica_ni_retira_asignaciones(
    temp_admin: User, worker: User, org: dict[str, Any]
) -> None:
    client = client_for(temp_admin)
    plant = str(org["plant_a1"].id)
    created = create(client, worker, "Operario", plant=plant).json()
    expire(temp_admin)

    assert create(client, worker, "Supervisor", plant=plant).status_code == 403
    patch = client.patch(
        f"{ASSIGNMENTS}{created['id']}/",
        {"valid_until": (timezone.now() + timedelta(days=5)).isoformat()},
        format="json",
    )
    assert patch.status_code == 403
    revoke = client.post(f"{ASSIGNMENTS}{created['id']}/revoke/", {"reason": "x"}, format="json")
    assert revoke.status_code == 403
    row = RoleAssignment.objects.get(pk=created["id"])
    assert row.valid_until is None and row.status == RoleAssignment.Status.ACTIVE
    denied = AuditEvent.objects.filter(actor=temp_admin, outcome="denied")
    assert denied.count() >= 1


def test_un_administrador_bloqueado_no_tiene_autoridad(
    temp_admin: User, worker: User, org: dict[str, Any]
) -> None:
    from apps.security import authz as rules

    temp_admin.status = User.Status.BLOCKED
    temp_admin.is_active = False
    temp_admin.block_reason = "Retiro"
    temp_admin.blocked_at = timezone.now()
    temp_admin.save()
    with pytest.raises(rules.Denied) as error:
        rules.check_assignment(
            Authorization.for_user(temp_admin),
            worker,
            Role.objects.get(group__name="Operario"),
            org["a"].id,
            org["plant_a1"].id,
        )
    assert error.value.code == "inactive_actor"


def test_la_asignacion_sobrevive_al_vencimiento_del_administrador(
    temp_admin: User, worker: User, org: dict[str, Any]
) -> None:
    client = client_for(temp_admin)
    created = create(client, worker, "Operario", plant=str(org["plant_a1"].id)).json()
    expire(temp_admin)
    # El administrador ya no tiene permisos, pero la asignación del operario sigue vigente.
    assert not Authorization.for_user(temp_admin).has_perm(
        "security.manage_users", plant=org["plant_a1"]
    )
    Authorization.forget(worker)
    assert Authorization.for_user(worker).has_perm("organization.view_plant", plant=org["plant_a1"])
    # Se conserva cómo se decidió: quién, cuándo, en qué alcance y el evento de auditoría.
    row = RoleAssignment.objects.get(pk=created["id"])
    assert row.created_by == temp_admin and row.created_at and row.plant == org["plant_a1"]
    event = AuditEvent.objects.get(action=AuditEvent.Action.ASSIGNMENT_CREATED, outcome="success")
    assert event.actor == temp_admin
    assert event.plant_id == org["plant_a1"].id and event.company_id == org["a"].id
    # Un administrador vigente sigue pudiendo administrarla.
    corp = make_user("corp.vigente")
    assign(corp, "Administrador corporativo", org["a"])
    revoked = client_for(corp).post(
        f"{ASSIGNMENTS}{created['id']}/revoke/", {"reason": "Cambio de puesto"}, format="json"
    )
    assert revoked.status_code == 200


def test_admin_temporal_sigue_sin_escalar_ni_salir_de_su_alcance(
    temp_admin: User, worker: User, org: dict[str, Any]
) -> None:
    client = client_for(temp_admin)
    plant = str(org["plant_a1"].id)
    # Rol con un permiso que el administrador no tiene en su planta.
    make_role("borrador.lineas", "organization.delete_productionline", name="Borrador de líneas")
    escalated = create(client, worker, "Borrador de líneas", plant=plant)
    assert escalated.status_code == 403
    # Alcance superior (toda la empresa) y otra planta.
    company = create(client, worker, "Operario", company=str(org["a"].id))
    assert company.status_code == 403
    other_plant = create(client, worker, "Operario", plant=str(org["plant_a2"].id))
    assert other_plant.status_code == 403
    # A sí mismo y a un superusuario.
    own = client.post(
        ASSIGNMENTS,
        {"user": str(temp_admin.public_id), "role": role_id("Operario"), "plant": plant},
        format="json",
    )
    assert own.status_code == 403
    root = make_user("raiz.objetivo", superuser=True)
    to_root = client.post(
        ASSIGNMENTS,
        {"user": str(root.public_id), "role": role_id("Operario"), "plant": plant},
        format="json",
    )
    # Un superusuario no es visible para él: se rechaza como usuario inexistente.
    assert to_root.status_code in (400, 403, 404)
    assert not RoleAssignment.objects.filter(user=root).exists()
    codes = set(
        AuditEvent.objects.filter(
            action=AuditEvent.Action.ASSIGNMENT_CREATED, outcome="denied"
        ).values_list("details__reason_code", flat=True)
    )
    assert {"privilege_exceeded", "scope_exceeded", "self"} <= codes
    assert set(RoleAssignment.objects.filter(user=worker).values_list("role__code", flat=True)) == {
        "quality"
    }
