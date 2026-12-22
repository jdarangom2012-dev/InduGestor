"""Quién consulta y quién opera la ejecución (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Ejecuciones, lotes y terminales son de la **planta**: una asignación de planta vale en esa
  planta y una corporativa, en todas las de su empresa. No hay alcance por línea.
- Consultar exige ``view_timeline``, ``operate_line`` o ``supervise`` en la planta.
- ``operate_line`` solo opera ejecuciones a las que el usuario está asignado (al iniciar queda
  asignado). ``supervise`` opera cualquier ejecución de su planta.
- Causas y política son corporativas (``manage_reasons``, ``manage_policy``).
- Fuera del alcance visible un registro no existe (404); visible sin el permiso, 403.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

OPERATE = "execution.operate_line"
SUPERVISE = "execution.supervise"
CORRECT = "execution.correct_declaration"
ABORT = "execution.abort"
VIEW = "execution.view_timeline"
MANAGE_REASONS = "execution.manage_reasons"
ASSIGN = "execution.assign_operators"
MANAGE_POLICY = "execution.manage_policy"
MANAGE_PLANNING = "orders.manage_planning"
READERS = (VIEW, OPERATE, SUPERVISE)


@dataclass(frozen=True)
class ExecutionAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> ExecutionAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def can_view_any(self) -> bool:
        return any(self.authz.has_perm(perm) for perm in READERS)

    def visible_q(self, prefix: str = "") -> Q:
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in READERS:
            query |= self.authz.scope_q(
                perm, company_path=f"{prefix}company_id", plant_path=f"{prefix}plant_id"
            )
        return query

    def plants_q(self) -> Q:
        """Filtro sobre ``organization.Plant`` visible para la ejecución."""
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in READERS:
            query |= self.authz.scope_q(perm, company_path="company_id", plant_path="id")
        return query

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
            "operate_line": self.can(OPERATE, plant),
            "supervise": self.can(SUPERVISE, plant),
            "correct_declaration": self.can(CORRECT, plant),
            "abort": self.can(ABORT, plant),
            "assign_operators": self.can(ASSIGN, plant),
            "view_timeline": self.can_view(plant),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_execution": self.can_view_any(),
            "operate_line": has(OPERATE),
            "supervise_execution": has(SUPERVISE),
            "manage_execution_reasons": has(MANAGE_REASONS),
            "manage_execution_policy": has(MANAGE_POLICY),
        }


def get_access(request: Request) -> ExecutionAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_execution_access", None)
    if access is None or access.user is not request.user:
        access = ExecutionAccess.for_user(request.user)
        django_request._execution_access = access
    return access
