"""Quién ve y quién opera las integraciones (decisión 9, Sprint 15).

- Configurar, probar, reintentar y ver el contenido completo valen solo con **alcance de
  empresa** (``COMPANY_LEVEL_PERMS``): las integraciones son de la empresa.
- Consultar (``integrations.view``) vale también por planta: con una asignación de planta se ven
  las integraciones de su empresa y los mensajes de esa planta (no los maestros, que son de la
  empresa).

Fuera del alcance un recurso no existe (404); visible sin el permiso de la acción, 403 auditado
como ``integrations.denied``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "integrations.view"
MANAGE = "integrations.manage"
TEST = "integrations.test"
RETRY = "integrations.retry"
PAYLOAD = "integrations.view_payload_sensitive"
ALL = (VIEW, MANAGE, TEST, RETRY, PAYLOAD)


@dataclass(frozen=True)
class IntegrationsAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> IntegrationsAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def companies(self) -> set[Any]:
        found: set[Any] = set()
        for perm in ALL:
            found |= set(self.authz.companies_with(perm))
        return found

    def view_plants(self) -> set[Any]:
        return set(self.authz.plants_with(VIEW))

    def integrations_q(self, prefix: str = "") -> Q:
        if self.is_superuser:
            return Q()
        from apps.organization.models import Plant

        plant_companies = set(
            Plant.objects.filter(pk__in=self.view_plants()).values_list("company_id", flat=True)
        )
        return Q(**{f"{prefix}company_id__in": self.companies() | plant_companies})

    def messages_q(self, prefix: str = "") -> Q:
        if self.is_superuser:
            return Q()
        return Q(**{f"{prefix}company_id__in": self.companies()}) | Q(
            **{f"{prefix}plant_id__in": self.view_plants()}
        )

    def can(self, perm: str, company_id: Any) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def capabilities(self, company_id: Any) -> dict[str, bool]:
        return {
            "manage": self.can(MANAGE, company_id),
            "test": self.can(TEST, company_id),
            "retry": self.can(RETRY, company_id),
            "view_payload": self.can(PAYLOAD, company_id),
        }

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_integrations": any(has(perm) for perm in ALL),
            "manage_integrations": bool(self.is_superuser or self.authz.companies_with(MANAGE)),
            "retry_integration_messages": bool(
                self.is_superuser or self.authz.companies_with(RETRY)
            ),
            "view_integration_payload": bool(
                self.is_superuser or self.authz.companies_with(PAYLOAD)
            ),
        }


def get_access(request: Request) -> IntegrationsAccess:
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_integrations_access", None)
    if access is None or access.user is not request.user:
        access = IntegrationsAccess.for_user(request.user)
        django_request._integrations_access = access
    return access
