"""Apoyo común para las pruebas de recetas (Sprint 05)."""

from datetime import date
from decimal import Decimal
from typing import Any

from rest_framework.test import APIClient

from apps.assets.management.commands.seed_assets_roles import seed_assets_roles
from apps.catalog.management.commands.seed_catalog_roles import seed_catalog_roles
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.recipes.management.commands.seed_recipes_roles import (
    APPROVER,
    FORMULATOR,
    seed_recipes_roles,
)
from apps.recipes.models import Recipe, RecipeComponent, RecipeType, RecipeVersion

from .conftest import client_for, make_user

API = "/api/v1"
REASON = "Motivo de prueba suficiente"

__all__ = ["API", "APPROVER", "FORMULATOR", "REASON"]


def seed_roles() -> None:
    seed_catalog_roles()
    seed_assets_roles()
    seed_recipes_roles()


def unit(code: str) -> UnitOfMeasure:
    return UnitOfMeasure.objects.get(code=code)


def material(company: Any, code: str = "MAT-1", **extra: Any) -> Material:
    values = {"name": f"Material {code}", "base_uom": unit("kg"), "material_type": "raw_material"}
    values.update(extra)
    return Material.objects.create(company=company, code=code, **values)


def product(company: Any, code: str = "PROD-1", **extra: Any) -> Product:
    values = {"name": f"Producto {code}", "base_uom": unit("kg")}
    values.update(extra)
    return Product.objects.create(company=company, code=code, **values)


def recipe_type(company: Any, code: str = "MEZCLA", **extra: Any) -> RecipeType:
    return RecipeType.objects.create(company=company, code=code, name=f"Tipo {code}", **extra)


def recipe(company: Any, code: str = "REC-1", **extra: Any) -> Recipe:
    values: dict[str, Any] = {"name": f"Receta {code}"}
    values.update(extra)
    values.setdefault("product", product(company, f"P-{code}"))
    values.setdefault("recipe_type", recipe_type(company, f"T-{code}"))
    return Recipe.objects.create(company=company, code=code, **values)


def version(item: Recipe, number: int = 1, **extra: Any) -> RecipeVersion:
    values: dict[str, Any] = {
        "base_quantity": Decimal(1000),
        "base_uom": unit("kg"),
        "effective_from": date(2027, 1, 1),
    }
    values.update(extra)
    return RecipeVersion.objects.create(
        company_id=item.company_id, recipe=item, version_no=number, **values
    )


def line(
    item: RecipeVersion, number: int, mat: Material, quantity: str, **extra: Any
) -> RecipeComponent:
    values: dict[str, Any] = {"sequence": number, "uom": unit("kg")}
    values.update(extra)
    return RecipeComponent.objects.create(
        company_id=item.company_id,
        version=item,
        line_no=number,
        material=mat,
        quantity=Decimal(quantity),
        **values,
    )


def users(org: dict[str, Any]) -> dict[str, APIClient]:
    """Clientes por rol: corporativos en la empresa A y uno de planta (solo consulta)."""
    seed_roles()
    a, plant = org["a"], org["plant_a1"]
    return {
        "corp": client_for(make_user("r.corp", "Administrador corporativo", access=((a, None),))),
        "form": client_for(make_user("r.form", FORMULATOR, access=((a, None),))),
        "form2": client_for(make_user("r.form2", FORMULATOR, access=((a, None),))),
        "appr": client_for(make_user("r.appr", APPROVER, access=((a, None),))),
        "aud": client_for(make_user("r.aud", "Auditor", access=((a, None),))),
        "sup": client_for(make_user("r.sup", "Supervisor", access=((a, plant),))),
        "op": client_for(make_user("r.op", "Operario", access=((a, plant),))),
        "b": client_for(make_user("r.b", "Administrador corporativo", access=((org["b"], None),))),
    }


def get(client: APIClient, path: str, **params: Any) -> Any:
    return client.get(f"{API}/{path}", params)


def post(client: APIClient, path: str, data: Any = None) -> Any:
    return client.post(f"{API}/{path}", data or {}, format="json")


def patch(client: APIClient, path: str, data: Any) -> Any:
    return client.patch(f"{API}/{path}", data, format="json")


def put(client: APIClient, path: str, data: Any) -> Any:
    return client.put(f"{API}/{path}", data, format="json")


def rows(*items: tuple[Any, str], **extra: Any) -> dict[str, Any]:
    """Cuerpo de PUT /components/ con líneas (material, cantidad) numeradas desde 1."""
    return {
        "components": [
            {
                "line_no": index,
                "material": str(mat.pk),
                "quantity": qty,
                "uom": str(unit("kg").pk),
                **extra,
            }
            for index, (mat, qty) in enumerate(items, start=1)
        ]
    }
