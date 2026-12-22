"""Cambiar el rol de una asignación: solo el administrador corporativo, todo o nada y auditado."""

import threading
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security import services
from apps.security.authz import Denied
from apps.security.models import Role, RoleAssignment

from .conftest import assign, client_for, make_role, make_user

ASSIGNMENTS = "/api/v1/security/assignments/"
REASON = "Cambio de funciones"
pytestmark = pytest.mark.django_db


def role_id(name: str) -> str:
    return str(Role.objects.get(group__name=name).pk)


def change(user: User, row: Any, role: str, reason: str = REASON) -> Any:
    return client_for(user).post(
        f"{ASSIGNMENTS}{row.pk}/change-role/",
        {"role": role_id(role), "reason": reason},
        format="json",
    )


@pytest.fixture
def worker(org: dict[str, Any]) -> User:
    return make_user("trabajador")


@pytest.fixture
def row(worker: User, org: dict[str, Any]) -> Any:
    until = timezone.now() + timedelta(days=30)
    return assign(worker, "Operario", org["a"], org["plant_a1"], valid_until=until)


def active(user: User) -> list[str]:
    rows = RoleAssignment.objects.filter(user=user, status="active")
    return sorted(rows.values_list("role__group__name", flat=True))


def test_corporate_admin_changes_the_role(corp_a: User, worker: User, row: Any) -> None:
    response = change(corp_a, row, "Supervisor")
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["id"] != str(row.pk) and body["role"]["name"] == "Supervisor"
    assert body["effective"] and body["capabilities"] == {"change_role": True}
    # Conserva usuario, alcance y vencimiento; la anterior queda como historial con su motivo.
    new, old = RoleAssignment.objects.get(pk=body["id"]), RoleAssignment.objects.get(pk=row.pk)
    for name in ("user_id", "scope_type", "company_id", "plant_id", "valid_until"):
        assert getattr(new, name) == getattr(row, name)
    assert (old.status, old.revoke_reason, old.revoked_by) == ("revoked", REASON, corp_a)
    assert old.role_id == row.role_id and active(worker) == ["Supervisor"]
    revoked = AuditEvent.objects.get(action="security.assignment_revoked")
    created = AuditEvent.objects.get(action="security.assignment_created")
    assert (revoked.entity_id, created.entity_id) == (str(old.pk), str(new.pk))
    assert created.details["replaces"] == str(old.pk)
    assert created.details["previous_role"] == old.role.code
    for event in (revoked, created):
        assert event.actor == corp_a and event.details["reason"] == REASON
        assert event.company_id == row.company_id and event.plant_id == row.plant_id
        assert event.correlation_id == response["X-Request-ID"]


def test_plant_admin_cannot_change_roles(
    plant_admin: User, corp_a: User, worker: User, row: Any
) -> None:
    """Puede asignar y retirar en su planta, pero no cambiar el rol."""
    for user, expected in ((plant_admin, False), (corp_a, True)):
        detail = client_for(user).get(f"{ASSIGNMENTS}{row.pk}/").json()
        assert detail["capabilities"] == {"change_role": expected}
    response = change(plant_admin, row, "Calidad")
    assert response.status_code == 403
    assert active(worker) == ["Operario"]
    event = AuditEvent.objects.get(outcome="denied")
    assert (event.action, event.entity_id) == ("security.assignment_updated", str(row.pk))
    assert event.details["reason_code"] == "corporate_only"
    assert event.details["change"] == "role"


def test_other_company_is_not_found(row: Any, org: dict[str, Any], worker: User) -> None:
    other = make_user("corp.b", "Administrador corporativo", access=((org["b"], None),))
    assert change(other, row, "Supervisor").status_code == 404
    assert active(worker) == ["Operario"]


def test_nobody_changes_their_own_role(corp_a: User) -> None:
    own = RoleAssignment.objects.get(user=corp_a)
    detail = client_for(corp_a).get(f"{ASSIGNMENTS}{own.pk}/").json()
    assert detail["capabilities"] == {"change_role": False}
    assert change(corp_a, own, "Supervisor").status_code == 403
    assert active(corp_a) == ["Administrador corporativo"]


def test_no_escalation_and_nothing_changes(corp_a: User, worker: User, row: Any) -> None:
    """El rol nuevo otorga algo que el administrador no tiene: la asignación anterior sigue."""
    make_role("ajeno", "organization.manage_company", "auth.add_group", name="Con más permisos")
    response = change(corp_a, row, "Con más permisos")
    assert response.status_code == 403
    assert active(worker) == ["Operario"]
    row.refresh_from_db()
    assert row.status == "active" and row.revoked_at is None
    assert not AuditEvent.objects.filter(
        action__in=["security.assignment_revoked", "security.assignment_created"],
        outcome="success",
    ).exists()


def test_failure_after_revoking_reverts_everything(
    corp_a: User, worker: User, row: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def fail(*_args: Any, **_kwargs: Any) -> None:
        seen.append(RoleAssignment.objects.get(pk=row.pk).status)
        raise Denied("simulado")

    monkeypatch.setattr(services, "create_assignment", fail)
    assert change(corp_a, row, "Supervisor").status_code == 403
    assert seen == ["revoked"] and active(worker) == ["Operario"]
    assert not AuditEvent.objects.filter(action="security.assignment_revoked").exists()


def test_conflicts_and_validation(
    corp_a: User, worker: User, row: Any, org: dict[str, Any]
) -> None:
    def code(response: Any) -> tuple[int, str]:
        return response.status_code, response.json()["code"]

    assert code(change(corp_a, row, "Operario")) == (409, "same_role")
    assign(worker, "Calidad", org["a"], org["plant_a1"])
    assert code(change(corp_a, row, "Calidad")) == (409, "duplicate_assignment")
    assert change(corp_a, row, "Supervisor", reason=" ").status_code == 400
    url = f"{ASSIGNMENTS}{row.pk}/change-role/"
    unknown = client_for(corp_a).post(url, {"role": str(row.pk), "reason": REASON}, format="json")
    assert unknown.status_code == 400 and "role" in unknown.json()["fields"]
    past = timezone.now() - timedelta(minutes=1)
    RoleAssignment.objects.filter(pk=row.pk).update(valid_until=past)
    assert code(change(corp_a, row, "Supervisor")) == (409, "expired")
    RoleAssignment.objects.filter(pk=row.pk).update(valid_until=None)
    assert change(corp_a, row, "Supervisor").status_code == 201
    assert code(change(corp_a, row, "Auditor")) == (409, "assignment_revoked")


def test_future_assignment_keeps_its_start(corp_a: User, worker: User, org: dict[str, Any]) -> None:
    start = timezone.now() + timedelta(days=5)
    future = assign(worker, "Operario", org["a"], org["plant_a1"], valid_from=start)
    body = change(corp_a, future, "Supervisor").json()
    assert RoleAssignment.objects.get(pk=body["id"]).valid_from == start
    assert body["effective"] is False


def test_list_does_not_query_per_row(
    corp_a: User, org: dict[str, Any], django_assert_max_num_queries: Any
) -> None:
    client = client_for(corp_a)
    for index in range(12):
        assign(make_user(f"p{index}"), "Operario", org["a"], org["plant_a1"])
    with django_assert_max_num_queries(12):
        results = client.get(ASSIGNMENTS, {"page_size": 50}).json()["results"]
    assert sum(item["capabilities"]["change_role"] for item in results) == 12


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_changes_at_the_same_time(corp_a: User, worker: User, row: Any) -> None:
    barrier = threading.Barrier(2)
    statuses: list[int] = []

    def run(role: str) -> None:
        try:
            barrier.wait(timeout=20)
            statuses.append(change(corp_a, row, role).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(name,)) for name in ("Supervisor", "Calidad")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(statuses) == [201, 409]
    assert len(active(worker)) == 1
