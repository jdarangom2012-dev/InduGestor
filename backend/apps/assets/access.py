"""Quién ve y quién administra los recursos (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Equipos, nodos, dispositivos, señales y versiones son de la **planta**: una asignación de
  planta vale en esa planta y una corporativa, en todas las de su empresa.
- Los tipos de equipo son de la **empresa**. ``assets.manage_equipment_types`` exige alcance
  corporativo (``security.authz.COMPANY_LEVEL_PERMS``). Con alcance de planta se ven los tipos
  usados en esas plantas y, si se administran equipos, también los activos para asignarlos.
- Ver un recurso exige ``assets.view_resources`` en su planta. Fuera de ese alcance no existe
  (404); visible sin el permiso de la acción, 403.
- El superusuario ve y administra todo.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

from .models import Equipment

VIEW = "assets.view_resources"
MANAGE_TYPES = "assets.manage_equipment_types"
MANAGE_EQUIPMENT = "assets.manage_equipment"
MANAGE_DEVICES = "assets.manage_devices"
MANAGE_SIGNALS = "assets.manage_signals"
VALIDATE = "assets.validate_configuration"
PUBLISH = "assets.publish_configuration"
VIEW_HISTORY = "assets.view_configuration_history"
VIEW_DIAGNOSTICS = "assets.view_diagnostics"


@dataclass(frozen=True)
class AssetsAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> AssetsAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    # --- Visibilidad --------------------------------------------------------------------------

    def can_view_any(self) -> bool:
        return self.authz.has_perm(VIEW)

    def visible_q(self, plant_path: str = "plant") -> Q:
        return self.authz.scope_q(
            VIEW, company_path=f"{plant_path}__company_id", plant_path=f"{plant_path}_id"
        )

    def plant_q(self) -> Q:
        """Filtro sobre ``organization.Plant``."""
        return self.authz.scope_q(VIEW, company_path="company_id", plant_path="id")

    def types_q(self) -> Q:
        """Filtro sobre ``EquipmentType`` (ver la regla en el encabezado)."""
        if self.is_superuser:
            return Q()
        condition = Q(company_id__in=self.authz.companies_with(VIEW))
        plants = self.authz.plants_with(VIEW)
        if plants:
            condition |= Q(
                pk__in=Equipment.objects.filter(plant_id__in=plants).values("equipment_type_id")
            )
        assignable = {
            grant.company_id
            for grant in self.authz.grants
            if grant.plant_id is not None and {VIEW, MANAGE_EQUIPMENT} <= grant.perms
        }
        if assignable:
            condition |= Q(company_id__in=assignable, is_active=True)
        return condition

    # --- Acciones -----------------------------------------------------------------------------

    def can_in_plant(self, perm: str, plant: Any) -> bool:
        """``plant``: una planta o la tupla (plant_id, company_id)."""
        return self.authz.has_perm(perm, plant=plant)

    def can_in_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def can_view_type_history(self, company_id: UUID) -> bool:
        return self.is_superuser or any(
            grant.company_id == company_id and VIEW_HISTORY in grant.perms
            for grant in self.authz.grants
        )

    # --- Capacidades para la interfaz ---------------------------------------------------------

    def capabilities(self) -> dict[str, bool]:
        has = self.authz.has_perm
        return {
            "view_resources": has(VIEW),
            "manage_equipment_types": has(MANAGE_TYPES),
            "manage_equipment": has(MANAGE_EQUIPMENT),
            "manage_devices": has(MANAGE_DEVICES),
            "manage_signals": has(MANAGE_SIGNALS),
            "validate_configuration": has(VALIDATE),
            "publish_configuration": has(PUBLISH),
            "view_configuration_history": has(VIEW_HISTORY),
            "view_diagnostics": has(VIEW_DIAGNOSTICS),
        }


def get_access(request: Request) -> AssetsAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_assets_access", None)
    if access is None or access.user is not request.user:
        access = AssetsAccess.for_user(request.user)
        django_request._assets_access = access
    return access
