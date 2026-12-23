"""Quién consulta y quién mueve inventario (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Ubicaciones, lotes, saldos, movimientos, consumos y trazabilidad son de la **planta**: una
  asignación de planta vale en esa planta y una corporativa, en todas las de su empresa.
- Consultar inventario exige ``view``, ``move``, ``adjust`` o ``record_consumption`` en la planta.
  La trazabilidad y la conciliación exigen ``view_traceability``.
- Los tipos de estación son de la empresa (``manage_station_types`` con alcance corporativo).
- Fuera del alcance visible un registro no existe (404); visible sin el permiso, 403.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "inventory.view"
MOVE = "inventory.move"
ADJUST = "inventory.adjust"
MANAGE_LOCATIONS = "inventory.manage_locations"
MANAGE_STATION_TYPES = "inventory.manage_station_types"
MANAGE_POLICY = "inventory.manage_policy"
RECORD = "inventory.record_consumption"
APPROVE = "inventory.approve_exception"
TRACE = "inventory.view_traceability"
EXPORT = "inventory.export_traceability"
READERS = (VIEW, MOVE, ADJUST, RECORD, MANAGE_LOCATIONS)


@dataclass(frozen=True)
class InventoryAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> InventoryAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def _scope(self, perms: tuple[str, ...], company_path: str, plant_path: str) -> Q:
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in perms:
            query |= self.authz.scope_q(perm, company_path=company_path, plant_path=plant_path)
        return query

    def visible_q(self, prefix: str = "") -> Q:
        return self._scope(READERS, f"{prefix}company_id", f"{prefix}plant_id")

    def trace_q(self, prefix: str = "") -> Q:
        return self._scope((TRACE,), f"{prefix}company_id", f"{prefix}plant_id")

    def plants_q(self, perms: tuple[str, ...] = READERS) -> Q:
        """Filtro sobre ``organization.Plant``."""
        return self._scope(perms, "company_id", "id")

    def can_view_any(self) -> bool:
        return any(self.authz.has_perm(perm) for perm in (*READERS, TRACE))

    def can(self, perm: str, plant: Any) -> bool:
        """``plant``: una planta o la tupla (plant_id, company_id)."""
        return self.authz.has_perm(perm, plant=plant)

    def can_view(self, plant: Any) -> bool:
        return any(self.can(perm, plant) for perm in READERS)

    def can_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def companies_with(self, perm: str) -> set[UUID]:
        return set(self.authz.companies_with(perm))

    def capabilities(self, plant: Any) -> dict[str, bool]:
        return {
            "view": self.can_view(plant),
            "move": self.can(MOVE, plant),
            "adjust": self.can(ADJUST, plant),
            "manage_locations": self.can(MANAGE_LOCATIONS, plant),
            "manage_policy": self.can(MANAGE_POLICY, plant),
            "record_consumption": self.can(RECORD, plant),
            "approve_exception": self.can(APPROVE, plant),
            "view_traceability": self.can(TRACE, plant),
            "export_traceability": self.can(EXPORT, plant),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_inventory": any(has(perm) for perm in READERS),
            "move_inventory": has(MOVE),
            "adjust_inventory": has(ADJUST),
            "manage_inventory_locations": has(MANAGE_LOCATIONS),
            "manage_station_types": has(MANAGE_STATION_TYPES),
            "record_consumption": has(RECORD),
            "approve_consumption": has(APPROVE),
            "view_traceability": has(TRACE),
        }


def get_access(request: Request) -> InventoryAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_inventory_access", None)
    if access is None or access.user is not request.user:
        access = InventoryAccess.for_user(request.user)
        django_request._inventory_access = access
    return access
