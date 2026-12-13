"""Alcance organizacional del usuario: qué puede ver y qué puede modificar.

- Visibilidad: ``OrganizationAccess``. Acceso a empresa = toda la empresa y sus descendientes.
  Acceso a planta = esa planta y sus descendientes, más su sede y su empresa en solo lectura.
  El superusuario ve todo.
- Acciones: permisos de Django (``organization.manage_company``, ``manage_plant``,
  ``deactivate_structure`` y ``add_company``) siempre dentro del alcance visible.

Un objeto fuera del alcance visible se trata como inexistente (404) para no revelar datos de
otras empresas. Un objeto visible sin permiso de modificación responde 403.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import Model, Q, QuerySet
from rest_framework.request import Request

from .models import (
    Area,
    Company,
    OrganizationAccess,
    Plant,
    ProductionLine,
    Shift,
    Site,
)

PERM_ADD_COMPANY = "organization.add_company"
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

    @classmethod
    def for_user(cls, user: Any) -> Scope:
        if not getattr(user, "is_authenticated", False) or not user.is_active:
            return cls(user=user, is_global=False)
        if user.is_superuser:
            return cls(user=user, is_global=True)
        company_ids: set[UUID] = set()
        plant_ids: set[UUID] = set()
        plant_site_ids: set[UUID] = set()
        plant_company_ids: set[UUID] = set()
        rows = OrganizationAccess.objects.filter(user=user).values_list(
            "company_id", "plant_id", "plant__site_id"
        )
        for company_id, plant_id, site_id in rows:
            if plant_id is None:
                company_ids.add(company_id)
            else:
                plant_ids.add(plant_id)
                plant_site_ids.add(site_id)
                plant_company_ids.add(company_id)
        return cls(
            user=user,
            is_global=False,
            company_ids=frozenset(company_ids),
            plant_ids=frozenset(plant_ids),
            plant_site_ids=frozenset(plant_site_ids),
            plant_company_ids=frozenset(plant_company_ids),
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

    def can_create_company(self) -> bool:
        return self.has_perm(PERM_ADD_COMPANY)

    def can_manage_company(self, company_id: UUID) -> bool:
        """Empresa, sedes y plantas (creación y edición): administrador corporativo."""
        return self.has_perm(PERM_MANAGE_COMPANY) and self.has_company_access(company_id)

    def can_manage_plant(self, plant: Plant) -> bool:
        """La planta y sus descendientes: administrador corporativo o de planta."""
        if self.can_manage_company(plant.site.company_id):
            return True
        return self.has_perm(PERM_MANAGE_PLANT) and self.has_plant_access(plant)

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
        return self.can_manage(obj) and self.has_perm(PERM_DEACTIVATE)

    def capabilities(self, obj: Model) -> dict[str, bool]:
        manage = self.can_manage(obj)
        status = manage and self.has_perm(PERM_DEACTIVATE)
        return {"change": manage, "change_status": status, "delete": status}


def get_scope(request: Request) -> Scope:
    """Alcance calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    scope = getattr(django_request, "_organization_scope", None)
    if scope is None or scope.user is not request.user:
        scope = Scope.for_user(request.user)
        django_request._organization_scope = scope
    return scope
