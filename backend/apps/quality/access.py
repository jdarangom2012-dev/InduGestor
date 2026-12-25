"""Quién consulta y quién decide en calidad (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Planes y reglas de secuencia son de la **empresa**: ``design_plan``, ``approve_plan`` y
  ``manage_sequence_rules`` con alcance corporativo.
- Inspecciones, decisiones, no conformidades, política y limpiezas son de la **planta**: una
  asignación de planta vale en esa planta y una corporativa, en todas las de su empresa.
- Consultar exige ``view`` o cualquier permiso que modifique en la planta. Producción consulta;
  calidad modifica.
- Fuera del alcance visible un registro no existe (404); visible sin el permiso, 403.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "quality.view"
DESIGN = "quality.design_plan"
APPROVE = "quality.approve_plan"
INSPECT = "quality.inspect"
DECIDE = "quality.decide"
OVERRIDE = "quality.override_block"
MANAGE_POLICY = "quality.manage_policy"
MANAGE_RULES = "quality.manage_sequence_rules"
RECORD_CLEANING = "quality.record_cleaning"
READERS = (VIEW, INSPECT, DECIDE, OVERRIDE, RECORD_CLEANING, MANAGE_POLICY)
PLAN_READERS = (VIEW, DESIGN, APPROVE, INSPECT, DECIDE)


@dataclass(frozen=True)
class QualityAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> QualityAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def _scope(self, perms: tuple[str, ...], company_path: str, plant_path: str | None) -> Q:
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in perms:
            if plant_path is None:
                # Cualquier asignación (corporativa o de planta) con el permiso abre su empresa.
                companies = {g.company_id for g in self.authz.grants if perm in g.perms}
                query |= Q(**{f"{company_path}__in": list(companies)})
            else:
                query |= self.authz.scope_q(perm, company_path=company_path, plant_path=plant_path)
        return query

    def visible_q(self, prefix: str = "") -> Q:
        """Registros de planta: inspecciones, decisiones, no conformidades, limpiezas."""
        return self._scope(READERS, f"{prefix}company_id", f"{prefix}plant_id")

    def plans_q(self, prefix: str = "") -> Q:
        """Planes y reglas: de la empresa; los lee quien tenga cualquier permiso de calidad en
        alguna planta o sobre la empresa."""
        return self._scope((*PLAN_READERS, MANAGE_RULES), f"{prefix}company_id", None)

    def companies_q(self) -> Q:
        """Filtro sobre ``organization.Company``: empresas cuyos planes o reglas se leen."""
        return self._scope((*PLAN_READERS, MANAGE_RULES), "id", None)

    def plants_q(self, perms: tuple[str, ...] = READERS) -> Q:
        """Filtro sobre ``organization.Plant``."""
        return self._scope(perms, "company_id", "id")

    def can(self, perm: str, plant: Any) -> bool:
        """``plant``: una planta o la tupla (plant_id, company_id)."""
        return self.authz.has_perm(perm, plant=plant)

    def can_view(self, plant: Any) -> bool:
        return any(self.can(perm, plant) for perm in READERS)

    def can_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def can_read_plans(self, company_id: UUID) -> bool:
        if self.is_superuser:
            return True
        wanted = (*PLAN_READERS, MANAGE_RULES)
        return any(
            g.company_id == company_id and any(p in g.perms for p in wanted)
            for g in self.authz.grants
        )

    def capabilities(self, plant: Any) -> dict[str, bool]:
        return {
            "view": self.can_view(plant),
            "inspect": self.can(INSPECT, plant),
            "decide": self.can(DECIDE, plant),
            "override_block": self.can(OVERRIDE, plant),
            "manage_policy": self.can(MANAGE_POLICY, plant),
            "record_cleaning": self.can(RECORD_CLEANING, plant),
        }

    def plan_capabilities(self, company_id: UUID) -> dict[str, bool]:
        return {
            "design": self.can_company(DESIGN, company_id),
            "approve": self.can_company(APPROVE, company_id),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_quality": any(has(perm) for perm in (*READERS, *PLAN_READERS, MANAGE_RULES)),
            "design_quality_plan": has(DESIGN),
            "approve_quality_plan": has(APPROVE),
            "inspect_quality": has(INSPECT),
            "decide_quality": has(DECIDE),
            "override_quality_block": has(OVERRIDE),
            "manage_sequence_rules": has(MANAGE_RULES),
            "record_cleaning": has(RECORD_CLEANING),
        }


def get_access(request: Request) -> QualityAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_quality_access", None)
    if access is None or access.user is not request.user:
        access = QualityAccess.for_user(request.user)
        django_request._quality_access = access
    return access
