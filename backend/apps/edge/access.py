"""Quién consulta la sincronización edge y quién gestiona tokens y conflictos (Sprint 14).

Todo es de la **planta** del nodo: una asignación de planta vale en esa planta y una
corporativa, en todas las de su empresa (``RoleAssignment``). Fuera del alcance un recurso no
existe (404); visible sin el permiso de la acción, 403 auditado como ``edge.denied``.
"""

from dataclasses import dataclass
from typing import Any

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "edge.view_sync"
MANAGE_TOKENS = "edge.manage_tokens"
RESOLVE = "edge.resolve_conflicts"
READERS = (VIEW, MANAGE_TOKENS, RESOLVE)


@dataclass(frozen=True)
class EdgeAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> EdgeAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def visible_q(self, prefix: str = "") -> Q:
        if self.is_superuser:
            return Q()
        query = Q(pk__in=[])
        for perm in READERS:
            query |= self.authz.scope_q(
                perm, company_path=f"{prefix}plant__company_id", plant_path=f"{prefix}plant_id"
            )
        return query

    def can(self, perm: str, plant: Any) -> bool:
        return self.authz.has_perm(perm, plant=plant)

    def capabilities(self, plant: Any) -> dict[str, bool]:
        return {
            "view": any(self.can(perm, plant) for perm in READERS),
            "manage_tokens": self.can(MANAGE_TOKENS, plant),
            "resolve_conflicts": self.can(RESOLVE, plant),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_edge_sync": any(has(perm) for perm in READERS),
            "manage_edge_tokens": has(MANAGE_TOKENS),
            "resolve_edge_conflicts": has(RESOLVE),
        }


def get_access(request: Request) -> EdgeAccess:
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_edge_access", None)
    if access is None or access.user is not request.user:
        access = EdgeAccess.for_user(request.user)
        django_request._edge_access = access
    return access
