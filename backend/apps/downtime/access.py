"""Quién consulta y quién modifica paros, calendario y OEE (sobre ``RoleAssignment``).

- El catálogo de causas es de la **empresa**: ``downtime.manage_reasons`` con alcance corporativo.
  Lo lee quien tenga cualquier permiso de paros u OEE en alguna planta de la empresa.
- Paros, estados, calendario, velocidades ideales y OEE son de la **planta**: una asignación de
  planta vale en esa planta y una corporativa, en todas las de su empresa.
- Fuera del alcance visible un registro no existe (404); visible sin el permiso, 403.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "downtime.view"
CLASSIFY = "downtime.classify"
CORRECT = "downtime.correct"
MANAGE_REASONS = "downtime.manage_reasons"
MANAGE_CALENDAR = "downtime.manage_calendar"
OEE_VIEW = "oee.view"
RECALCULATE = "oee.recalculate"
MANAGE_RATES = "oee.manage_rates"

READERS = (VIEW, CLASSIFY, CORRECT, MANAGE_CALENDAR)
OEE_READERS = (OEE_VIEW, RECALCULATE)
RATE_READERS = (OEE_VIEW, RECALCULATE, MANAGE_RATES)
ALL = (*READERS, MANAGE_REASONS, *RATE_READERS)


@dataclass(frozen=True)
class DowntimeAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> DowntimeAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def _plant_scope(self, perms: tuple[str, ...], company_path: str, plant_path: str) -> Q:
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in perms:
            query |= self.authz.scope_q(perm, company_path=company_path, plant_path=plant_path)
        return query

    def visible_q(self, prefix: str = "", perms: tuple[str, ...] = READERS) -> Q:
        return self._plant_scope(perms, f"{prefix}company_id", f"{prefix}plant_id")

    def plants_q(self, perms: tuple[str, ...] = READERS) -> Q:
        """Filtro sobre ``organization.Plant``."""
        return self._plant_scope(perms, "company_id", "id")

    def lines_q(self, perms: tuple[str, ...] = READERS) -> Q:
        """Filtro sobre ``organization.ProductionLine``."""
        return self._plant_scope(perms, "plant__company_id", "plant_id")

    def companies(self) -> set[UUID] | None:
        """Empresas cuyo catálogo de causas se lee; ``None`` = todas (superusuario)."""
        if self.is_superuser:
            return None
        return {g.company_id for g in self.authz.grants if any(p in g.perms for p in ALL)}

    def reasons_q(self, prefix: str = "") -> Q:
        companies = self.companies()
        return Q() if companies is None else Q(**{f"{prefix}company_id__in": list(companies)})

    def can(self, perm: str, plant: Any) -> bool:
        """``plant``: una planta o la tupla (plant_id, company_id)."""
        return self.authz.has_perm(perm, plant=plant)

    def can_any(self, perms: tuple[str, ...], plant: Any) -> bool:
        return any(self.can(perm, plant) for perm in perms)

    def can_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def capabilities(self, plant: Any) -> dict[str, bool]:
        return {
            "view": self.can_any(READERS, plant),
            "classify": self.can(CLASSIFY, plant),
            "correct": self.can(CORRECT, plant),
            "manage_calendar": self.can(MANAGE_CALENDAR, plant),
            "view_oee": self.can_any(OEE_READERS, plant),
            "recalculate": self.can(RECALCULATE, plant),
            "manage_rates": self.can(MANAGE_RATES, plant),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_downtime": any(has(perm) for perm in (*READERS, MANAGE_REASONS)),
            "classify_downtime": has(CLASSIFY),
            "correct_downtime": has(CORRECT),
            "manage_downtime_reasons": has(MANAGE_REASONS),
            "manage_calendar": has(MANAGE_CALENDAR),
            "view_oee": any(has(perm) for perm in OEE_READERS),
            "recalculate_oee": has(RECALCULATE),
            "manage_ideal_rates": has(MANAGE_RATES),
        }


def get_access(request: Request) -> DowntimeAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_downtime_access", None)
    if access is None or access.user is not request.user:
        access = DowntimeAccess.for_user(request.user)
        django_request._downtime_access = access
    return access
