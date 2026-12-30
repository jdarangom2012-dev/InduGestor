"""Alcance organizacional del usuario: qué puede ver y qué puede modificar.

- Visibilidad: asignaciones de rol efectivas (``apps.security``). Asignación corporativa = toda
  la empresa y sus descendientes. Asignación de planta = esa planta y sus descendientes, más su
  sede y su empresa en solo lectura. El superusuario ve todo.
- Acciones: permisos del rol **en el alcance del objeto** (``organization.manage_company``,
  ``manage_plant``, ``deactivate_structure``), resueltos por ``apps.security.authz``. Crear
  empresas y sedes (``add_company``, ``add_site``) queda reservado al superusuario.

Un objeto fuera del alcance visible se trata como inexistente (404) para no revelar datos de
otras empresas. Un objeto visible sin permiso de modificación responde 403.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import Model, Q, QuerySet
from rest_framework.request import Request

from apps.security.authz import Authorization

from .models import (
    Area,
    Company,
    Plant,
    ProductionLine,
    Shift,
    Site,
)

# Crear empresas y sedes: solo superusuario (ver security.authz).
PERM_ADD_COMPANY = "organization.add_company"
PERM_ADD_SITE = "organization.add_site"
PERM_MANAGE_COMPANY = "organization.manage_company"
PERM_MANAGE_PLANT = "organization.manage_plant"
PERM_DEACTIVATE = "organization.deactivate_structure"


@dataclass(frozen=True)
class Scope:
    user: Any
    is_global: bool
    company_ids: frozenset[UUID] = field(default_factory=frozenset)
    plant_ids: frozenset[UUID] = field(default_factory=frozenset)
    # Ancestros visibles en solo lectura por un acceso a planta.
    plant_site_ids: frozenset[UUID] = field(default_factory=frozenset)
    plant_company_ids: frozenset[UUID] = field(default_factory=frozenset)
    authz: Authorization | None = None

    @classmethod
    def for_user(cls, user: Any) -> Scope:
        if not getattr(user, "is_authenticated", False) or not user.is_active:
            return cls(user=user, is_global=False)
        if user.is_superuser:
            return cls(user=user, is_global=True)
        authz = Authorization.for_user(user)
        company_ids = {g.company_id for g in authz.grants if g.plant_id is None}
        plant_ids = {g.plant_id for g in authz.grants if g.plant_id is not None}
        plant_site_ids: set[UUID] = set()
        plant_company_ids: set[UUID] = set()
        for site_id, company_id in Plant.objects.filter(id__in=plant_ids).values_list(
            "site_id", "company_id"
        ):
            plant_site_ids.add(site_id)
            plant_company_ids.add(company_id)
        return cls(
            user=user,
            is_global=False,
            company_ids=frozenset(company_ids),
            plant_ids=frozenset(plant_ids),  # type: ignore[arg-type]
            plant_site_ids=frozenset(plant_site_ids),
            plant_company_ids=frozenset(plant_company_ids),
            authz=authz,
        )

    # --- Visibilidad -------------------------------------------------------------------------

    def _plant_q(self, plant_path: str, company_path: str) -> Q:
        return Q(**{f"{company_path}__in": self.company_ids}) | Q(
            **{f"{plant_path}__in": self.plant_ids}
        )

    def visible(self, model: type[Model]) -> QuerySet[Any]:
        queryset = model._default_manager.all()
        if self.is_global:
            return queryset
        if model is Company:
            return queryset.filter(id__in=self.company_ids | self.plant_company_ids)
        if model is Site:
            return queryset.filter(
                Q(company_id__in=self.company_ids) | Q(id__in=self.plant_site_ids)
            )
        if model is Plant:
            return queryset.filter(self._plant_q("id", "site__company_id"))
        if model in (Area, Shift, ProductionLine):
            return queryset.filter(self._plant_q("plant_id", "plant__site__company_id"))
        raise ValueError(f"Modelo sin alcance organizacional: {model}")

    # --- Acciones ----------------------------------------------------------------------------

    def has_perm(self, perm: str) -> bool:
        return bool(self.user.has_perm(perm))

    def has_company_access(self, company_id: UUID) -> bool:
        return self.is_global or company_id in self.company_ids

    def has_plant_access(self, plant: Plant) -> bool:
        return (
            self.is_global
            or plant.id in self.plant_ids
            or plant.site.company_id in self.company_ids
        )

    def has_perm_in_company(self, perm: str, company_id: UUID) -> bool:
        if self.is_global:
            return True
        return self.authz is not None and self.authz.has_perm(perm, company_id=company_id)

    def has_perm_in_plant(self, perm: str, plant: Plant) -> bool:
        if self.is_global:
            return True
        return self.authz is not None and self.authz.has_perm(perm, plant=plant)

    def can_create_company(self) -> bool:
        return self.is_global

    def can_create_site(self) -> bool:
        return self.is_global

    def can_manage_company(self, company_id: UUID) -> bool:
        """Editar empresa y sedes, y crear plantas: permiso con alcance corporativo."""
        return self.has_perm_in_company(PERM_MANAGE_COMPANY, company_id)

    def can_manage_plant(self, plant: Plant) -> bool:
        """La planta y sus descendientes: administrador corporativo o de esa planta."""
        if self.can_manage_company(plant.company_id):
            return True
        return self.has_perm_in_plant(PERM_MANAGE_PLANT, plant)

    def _has_status_perm(self, obj: Model) -> bool:
        if isinstance(obj, Company):
            return self.has_perm_in_company(PERM_DEACTIVATE, obj.id)
        if isinstance(obj, Site):
            return self.has_perm_in_company(PERM_DEACTIVATE, obj.company_id)
        if isinstance(obj, Plant):
            return self.has_perm_in_plant(PERM_DEACTIVATE, obj)
        if isinstance(obj, Area | ProductionLine | Shift):
            return self.has_perm_in_plant(PERM_DEACTIVATE, obj.plant)
        return False

    def can_manage(self, obj: Model) -> bool:
        """¿Puede modificar este maestro existente?"""
        if isinstance(obj, Company):
            return self.can_manage_company(obj.id)
        if isinstance(obj, Site):
            return self.can_manage_company(obj.company_id)
        if isinstance(obj, Plant):
            return self.can_manage_plant(obj)
        if isinstance(obj, Area | ProductionLine | Shift):
            return self.can_manage_plant(obj.plant)
        return False

    def can_change_status(self, obj: Model) -> bool:
        """Activar, desactivar o eliminar exige además ``deactivate_structure``."""
        return self.can_manage(obj) and self._has_status_perm(obj)

    def capabilities(self, obj: Model) -> dict[str, bool]:
        manage = self.can_manage(obj)
        status = manage and self._has_status_perm(obj)
        return {"change": manage, "change_status": status, "delete": status}


def get_scope(request: Request) -> Scope:
    """Alcance calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    scope = getattr(django_request, "_organization_scope", None)
    if scope is None or scope.user is not request.user:
        scope = Scope.for_user(request.user)
        django_request._organization_scope = scope
    return scope
