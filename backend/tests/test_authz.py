"""Servicio único de autorización: rol + permiso + alcance + vigencia."""

from datetime import timedelta
from typing import Any

import pytest
from django.contrib.auth.models import Group
from django.utils import timezone

from apps.security.authz import Authorization
from apps.security.models import Role

from .conftest import assign, client_for, make_role, make_user


def authz(user: Any) -> Authorization:
    Authorization.forget(user)
    return Authorization.for_user(user)


def test_asignacion_vigente_otorga_permisos_en_su_alcance(org: dict[str, Any]) -> None:
    user = make_user("vigente")
    assign(user, "Administrador de planta", org["a"], org["plant_a1"])
    auth = authz(user)
    assert auth.has_perm("organization.manage_plant", plant=org["plant_a1"])
    assert not auth.has_perm("organization.manage_plant", plant=org["plant_a2"])
    assert not auth.has_perm("organization.manage_plant", plant=org["plant_b"])
    assert user.has_perm("organization.manage_plant")


def test_vigencia_vencida_o_futura_no_otorga_nada(org: dict[str, Any]) -> None:
    now = timezone.now()
    expired = make_user("vencida")
    assign(
        expired,
        "Administrador corporativo",
        org["a"],
        valid_from=now - timedelta(days=10),
        valid_until=now - timedelta(seconds=1),
    )
    future = make_user("futura")
    assign(future, "Administrador corporativo", org["a"], valid_from=now + timedelta(hours=1))
    for user in (expired, future):
        auth = authz(user)
        assert auth.grants == ()
        assert not user.has_perm("organization.view_company")
        assert client_for(user).get("/api/v1/companies/").status_code == 403


def test_rol_inactivo_no_tiene_permisos_efectivos(org: dict[str, Any]) -> None:
    user = make_user("rol.inactivo")
    assign(user, "Supervisor", org["a"])
    assert authz(user).has_perm("organization.view_company", company_id=org["a"].id)
    Role.objects.filter(group__name="Supervisor").update(is_active=False)
    assert not authz(user).has_perm("organization.view_company", company_id=org["a"].id)
    assert client_for(user).get("/api/v1/companies/").status_code == 403


def test_usuario_bloqueado_no_tiene_permisos(org: dict[str, Any]) -> None:
    user = make_user("bloq.permisos")
    assign(user, "Supervisor", org["a"])
    user.is_active = False
    user.save()
    assert authz(user).all_perms() == frozenset()


def test_grupo_directo_o_permiso_individual_no_otorgan_nada(org: dict[str, Any]) -> None:
    from django.contrib.auth.models import Permission

    user = make_user("directo")
    user.groups.add(Group.objects.get(name="Administrador corporativo"))
    user.user_permissions.add(Permission.objects.get(codename="manage_company"))
    assert authz(user).all_perms() == frozenset()
    assert not user.has_perm("organization.manage_company")


def test_alcance_de_planta_no_otorga_permisos_de_nivel_empresa(org: dict[str, Any]) -> None:
    user = make_user("nivel")
    assign(user, "Administrador corporativo", org["a"], org["plant_a1"])
    auth = authz(user)
    assert auth.has_perm("security.manage_users", plant=org["plant_a1"])
    assert not auth.has_perm("security.manage_roles")
    assert not auth.has_perm("security.export_audit")
    assert not auth.has_perm("organization.manage_company", company_id=org["a"].id)


def test_crear_empresas_queda_solo_para_el_superusuario(org: dict[str, Any]) -> None:
    make_role("creador.empresas", "organization.add_company")
    user = make_user("creador.empresas", "creador.empresas", access=((org["a"], None),))
    assert not authz(user).has_perm("organization.add_company")
    root = make_user("root.authz", superuser=True)
    assert authz(root).has_perm("organization.add_company")


def test_retirar_una_asignacion_surte_efecto_en_la_siguiente_solicitud(
    org: dict[str, Any],
) -> None:
    user = make_user("retiro")
    row = assign(user, "Supervisor", org["a"])
    client = client_for(user)
    assert client.get("/api/v1/companies/").status_code == 200
    row.status = "revoked"
    row.revoked_at = timezone.now()
    row.save()
    assert client.get("/api/v1/companies/").status_code == 403


@pytest.mark.django_db
def test_superusuario_tiene_todo() -> None:
    root = make_user("root.todo", superuser=True)
    auth = authz(root)
    assert auth.has_perm("security.manage_roles")
    assert auth.covers("security.manage_users", [])


@pytest.mark.django_db
def test_superuser_context_lists_all_organization_permissions() -> None:
    """El superusuario recibe todos los permisos en /me/context/ (botones de crear empresa)."""
    client = client_for(make_user("raiz.ctx", superuser=True))
    perms = client.get("/api/v1/me/context/").json()["permissions"]
    assert "organization.add_company" in perms and "organization.manage_plant" in perms
