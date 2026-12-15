"""El seed de demostración crea asignaciones de rol (no grupos directos) y es idempotente."""

import pytest
from django.core.management import call_command

from apps.accounts.models import User
from apps.security.authz import Authorization
from apps.security.models import RoleAssignment


@pytest.mark.django_db
def test_seed_creates_scoped_assignments_and_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "x" * 16 + "Aa1!")
    call_command("seed_organization_demo", verbosity=0)
    count = RoleAssignment.objects.count()
    call_command("seed_organization_demo", verbosity=0)
    assert RoleAssignment.objects.count() == count == 5
    plant_admin = User.objects.get(username="planta.a")
    assert not plant_admin.groups.exists()
    assignment = plant_admin.role_assignments.get()
    assert assignment.scope_type == "plant" and assignment.plant is not None
    authz = Authorization.for_user(plant_admin)
    assert authz.has_perm("security.manage_users", plant=assignment.plant)
    assert not authz.has_perm("security.manage_users", company_id=assignment.company_id)
