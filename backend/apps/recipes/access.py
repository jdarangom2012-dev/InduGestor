"""Quién ve y quién administra las recetas (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Tipos, recetas, versiones y la política son de la **empresa**. Crear, editar, enviar, aprobar,
  devolver, obsoletar y administrar tipos o la política exige el permiso con alcance corporativo (``COMPANY_LEVEL_PERMS``): con una
  asignación de planta no tiene efecto aunque el rol lo incluya.
- ``recipes.view`` corporativo: ve todos los tipos, recetas y versiones de la empresa.
- ``recipes.view`` de planta: ve los tipos y recetas **activos** de la empresa de la planta y solo
  sus versiones **aprobadas u obsoletas** (nunca borradores ni revisiones).
- ``recipes.compare`` vale en el alcance donde se ven ambas versiones.
- El superusuario ve y administra todo.

Un registro fuera del alcance visible es inexistente (404); visible sin permiso, 403.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "recipes.view"
CREATE = "recipes.create"
EDIT_DRAFT = "recipes.edit_draft"
SUBMIT = "recipes.submit"
APPROVE = "recipes.approve"
OBSOLETE = "recipes.obsolete"
COMPARE = "recipes.compare"
MANAGE_TYPES = "recipes.manage_types"
MANAGE_POLICY = "recipes.manage_policy"

COMPANY_PERMS = (CREATE, EDIT_DRAFT, SUBMIT, APPROVE, OBSOLETE, MANAGE_TYPES, MANAGE_POLICY)
PUBLISHED = ("approved", "obsolete")


@dataclass(frozen=True)
class RecipesAccess:
    user: Any
    authz: Authorization
    full_companies: frozenset[UUID] = field(default_factory=frozenset)
    limited_companies: frozenset[UUID] = field(default_factory=frozenset)

    @classmethod
    def for_user(cls, user: Any) -> RecipesAccess:
        authz = Authorization.for_user(user)
        full: set[UUID] = set()
        limited: set[UUID] = set()
        for grant in authz.grants:
            if VIEW in grant.perms:
                (limited if grant.plant_id is not None else full).add(grant.company_id)
        return cls(
            user=user,
            authz=authz,
            full_companies=frozenset(full),
            limited_companies=frozenset(limited - full),
        )

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    # --- Visibilidad --------------------------------------------------------------------------

    def can_view_any(self) -> bool:
        return self.is_superuser or bool(self.full_companies or self.limited_companies)

    def visible_companies(self) -> frozenset[UUID] | None:
        if self.is_superuser:
            return None
        return self.full_companies | self.limited_companies

    def sees_all(self, company_id: UUID) -> bool:
        """Ve inactivos, borradores y revisiones de la empresa."""
        return self.is_superuser or company_id in self.full_companies

    def types_q(self) -> Q:
        if self.is_superuser:
            return Q()
        return Q(company_id__in=self.full_companies) | Q(
            company_id__in=self.limited_companies, is_active=True
        )

    def recipes_q(self, prefix: str = "") -> Q:
        if self.is_superuser:
            return Q()
        return Q(**{f"{prefix}company_id__in": self.full_companies}) | Q(
            **{f"{prefix}company_id__in": self.limited_companies, f"{prefix}is_active": True}
        )

    def versions_q(self) -> Q:
        if self.is_superuser:
            return Q()
        return Q(company_id__in=self.full_companies) | Q(
            company_id__in=self.limited_companies,
            recipe__is_active=True,
            status__in=PUBLISHED,
        )

    # --- Acciones -----------------------------------------------------------------------------

    def can(self, perm: str, company_id: UUID) -> bool:
        """Permisos de escritura: solo con alcance corporativo en la empresa."""
        return self.authz.has_perm(perm, company_id=company_id)

    def can_compare(self, company_id: UUID) -> bool:
        if self.is_superuser:
            return True
        return any(
            COMPARE in grant.perms and grant.company_id == company_id for grant in self.authz.grants
        )

    def any_company_with(self, perm: str) -> bool:
        return self.is_superuser or bool(self.authz.companies_with(perm))

    # --- Capacidades para la interfaz ---------------------------------------------------------

    def capabilities(self) -> dict[str, bool]:
        return {
            "view_recipes": self.can_view_any(),
            "create_recipes": self.any_company_with(CREATE),
            "edit_recipe_drafts": self.any_company_with(EDIT_DRAFT),
            "submit_recipes": self.any_company_with(SUBMIT),
            "approve_recipes": self.any_company_with(APPROVE),
            "obsolete_recipes": self.any_company_with(OBSOLETE),
            "compare_recipes": self.is_superuser or COMPARE in self.authz.all_perms(),
            "manage_recipe_types": self.any_company_with(MANAGE_TYPES),
            "manage_recipe_policy": self.any_company_with(MANAGE_POLICY),
        }


def get_access(request: Request) -> RecipesAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_recipes_access", None)
    if access is None or access.user is not request.user:
        access = RecipesAccess.for_user(request.user)
        django_request._recipes_access = access
    return access
