"""Apoyo común para las pruebas de órdenes e importación (Sprint 06)."""

from datetime import UTC, datetime
from typing import Any

from django.utils import timezone
from rest_framework.test import APIClient

from apps.orders.management.commands.seed_orders_roles import PLANNER, seed_orders_roles
from apps.orders.models import OrderNumberSequence
from apps.recipes.hashing import content_hash
from apps.recipes.models import RecipeVersion

from .conftest import client_for, make_user
from .recipes_support import (
    API,
    REASON,
    get,
    line,
    material,
    patch,
    post,
    product,
    recipe,
    seed_roles,
    unit,
    version,
)

__all__ = [
    "API",
    "PLANNER",
    "REASON",
    "get",
    "line",
    "material",
    "patch",
    "post",
    "product",
    "recipe",
    "unit",
    "version",
]

START = datetime(2027, 3, 1, 6, tzinfo=UTC)
END = datetime(2027, 3, 1, 14, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def approve_raw(ver: RecipeVersion, user: Any) -> RecipeVersion:
    """Aprueba como lo hace el servicio de recetas, sin pasar por la API."""
    ver.status = "in_review"
    ver.submitted_by = user
    ver.submitted_at = timezone.now()
    ver.save()
    policy = ver.recipe.recipe_type.policy()
    ver.policy_snapshot = policy
    ver.dual_control_applied = True
    ver.hash_schema = 1
    ver.content_hash = content_hash(ver, policy)
    ver.status = "approved"
    ver.approved_by = user
    ver.approved_at = timezone.now()
    ver.save()
    return ver


def approved_recipe(company: Any, code: str = "REC-1") -> dict[str, Any]:
    """Receta aprobada de 1000 kg: M1 600 kg + M2 400 kg."""
    item = recipe(company, code)
    ver = version(item)
    mats = [material(company, f"{code}-M1"), material(company, f"{code}-M2")]
    line(ver, 1, mats[0], "600")
    line(ver, 2, mats[1], "400")
    approve_raw(ver, make_user(f"apr-{code.lower()}"))
    return {"recipe": item, "version": ver, "product": item.product, "mats": mats}


def sequence(
    company: Any,
    plant: Any = None,
    prefix: str = "OPM-",
    *,
    active: bool = True,
    **extra: Any,
) -> OrderNumberSequence:
    seq = OrderNumberSequence.objects.create(
        company=company,
        plant=plant,
        scope="plant" if plant else "company",
        prefix=prefix,
        **extra,
    )
    if active:
        seq.status = "active"
        seq.activated_at = timezone.now()
        seq.save()
    return seq


def seed_all() -> None:
    seed_roles()
    seed_orders_roles()


def users(org: dict[str, Any]) -> dict[str, APIClient]:
    seed_all()
    a, p1 = org["a"], org["plant_a1"]
    return {
        "corp": client_for(make_user("o.corp", "Administrador corporativo", access=((a, None),))),
        "plan": client_for(make_user("o.plan", PLANNER, access=((a, p1),))),
        "plan2": client_for(make_user("o.plan2", PLANNER, access=((a, org["plant_a2"]),))),
        "op": client_for(make_user("o.op", "Operario", access=((a, p1),))),
        "aud": client_for(make_user("o.aud", "Auditor", access=((a, None),))),
        "b": client_for(make_user("o.b", "Administrador corporativo", access=((org["b"], None),))),
    }


def order_body(org: dict[str, Any], prod: Any, **extra: Any) -> dict[str, Any]:
    body = {
        "plant": str(org["plant_a1"].pk),
        "product": str(prod.pk),
        "planned_quantity": "2000",
        "uom": str(unit("kg").pk),
    }
    body.update(extra)
    return body
