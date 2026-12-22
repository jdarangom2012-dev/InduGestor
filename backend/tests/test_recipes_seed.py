"""Seeds de recetas: roles explícitos e idempotentes y demostración reproducible sin aprobaciones."""

import pytest
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.recipes.models import Recipe, RecipeType, RecipeVersion
from apps.recipes.validation import issues
from apps.security.models import Role, RoleAssignment

pytestmark = pytest.mark.django_db


def perms(group: str) -> set[str]:
    return set(
        Group.objects.get(name=group)
        .permissions.filter(content_type__app_label="recipes")
        .values_list("codename", flat=True)
    )


def test_roles_seed_is_explicit_and_idempotent() -> None:
    assert perms("Administrador corporativo") == set()
    for _ in range(2):
        call_command("seed_recipes_roles", verbosity=0)
    admin = perms("Administrador corporativo")
    assert len(admin) == 9 and "manage_policy" in admin  # solo el corporativo la administra
    assert perms("Formulador") == {"view", "compare", "create", "edit_draft", "submit"}
    assert perms("Aprobador de recetas") == {"view", "compare", "approve", "obsolete"}
    assert perms("Supervisor") == {"view"}
    assert perms("Operario") == set()
    assert (
        Role.objects.filter(code__in=["formulator", "recipe-approver"], system_role=True).count()
        == 2
    )


def test_demo_requires_previous_seeds_and_is_blocked_in_production(settings) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(CommandError, match="seed_catalog_demo"):
        call_command("seed_recipes_demo", verbosity=0)
    settings.APP_ENV = "production"
    with pytest.raises(CommandError, match="producción"):
        call_command("seed_recipes_demo", verbosity=0)


def test_demo_is_idempotent_and_leaves_a_valid_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "x" * 16 + "Aa1!")
    call_command("seed_organization_demo", verbosity=0)
    call_command("seed_catalog_demo", verbosity=0)
    for _ in range(2):
        call_command("seed_recipes_demo", verbosity=0)
    assert (RecipeType.objects.count(), Recipe.objects.count()) == (2, 1)
    assignments = RoleAssignment.objects.filter(user__username__in=["formulador.a", "aprobador.a"])
    assert sorted((a.role.group.name, a.scope_type) for a in assignments) == [
        ("Aprobador de recetas", "company"),
        ("Formulador", "company"),
    ]
    version = RecipeVersion.objects.get()
    assert version.status == "draft"
    assert version.components.count() == 4
    assert (
        issues(version, list(version.components.all()), version.recipe.recipe_type.policy()) == []
    )
