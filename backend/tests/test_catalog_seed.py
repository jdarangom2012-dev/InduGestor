"""Seeds del catálogo: roles explícitos e idempotentes y demostración reproducible."""

from pathlib import Path

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.catalog.imports.service import build_plans, parse_file
from apps.catalog.management.commands.seed_catalog_demo import csv_rows
from apps.catalog.models import AlternateCode, Material, Product
from apps.organization.models import Company

pytestmark = pytest.mark.django_db


def perms(group: str) -> set[str]:
    return set(
        Group.objects.get(name=group)
        .permissions.filter(content_type__app_label="catalog")
        .values_list("codename", flat=True)
    )


def test_roles_are_not_granted_by_migration_and_seed_is_idempotent() -> None:
    assert perms("Administrador corporativo") == set()
    call_command("seed_catalog_roles", verbosity=0)
    call_command("seed_catalog_roles", verbosity=0)
    assert len(perms("Administrador corporativo")) == 8
    assert perms("Administrador de planta") == {"view_catalog", "view_history"}
    assert perms("Operario") == {"view_catalog"}
    # No quita permisos de otras aplicaciones.
    assert (
        Group.objects.get(name="Supervisor")
        .permissions.exclude(content_type__app_label="catalog")
        .exists()
    )


def test_demo_requires_organization_seed() -> None:
    with pytest.raises(CommandError):
        call_command("seed_catalog_demo", verbosity=0)


def test_demo_is_idempotent_and_writes_csv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "x" * 16 + "Aa1!")
    call_command("seed_organization_demo", verbosity=0)
    call_command("seed_catalog_demo", csv_dir=str(tmp_path), verbosity=0)
    counts = (Material.objects.count(), Product.objects.count(), AlternateCode.objects.count())
    call_command("seed_catalog_demo", verbosity=0)
    assert (
        counts
        == (
            Material.objects.count(),
            Product.objects.count(),
            AlternateCode.objects.count(),
        )
        == (4, 1, 1)
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "materiales-100-con-errores.csv",
        "materiales-100-corregido.csv",
    ]
    company = Company.objects.get(code="DEMO-A")
    for errors, expected in ((True, 5), (False, 0)):
        parsed = parse_file("materials", csv_rows(errors).encode())
        plans, _ = build_plans(company.pk, "materials", parsed)
        assert len(plans) == 100
        assert sum(1 for plan in plans if not plan.valid) == expected
