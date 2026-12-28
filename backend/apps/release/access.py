"""Quién ve la versión, el diagnóstico y el piloto, y quién firma (Sprint 17, decisión 6).

- ``release.view``: versión, compatibilidad y respaldos (información del sistema, sin datos de
  empresas). Vale con cualquier alcance.
- ``release.view_diagnostics``: diagnóstico; colas, nodos y errores se filtran por las plantas
  donde se tiene el permiso.
- ``release.manage`` y ``pilot.approve`` son de empresa (``COMPANY_LEVEL_PERMS``): solo el
  administrador corporativo gestiona los problemas conocidos y firma el go/no-go.
- ``pilot.record``: registrar resultados e incidencias en las rondas de su planta.

Fuera del alcance una ronda no existe (404); visible sin el permiso de la acción, 403 auditado.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import Q, QuerySet

from apps.organization.models import Company, Plant
from apps.security.authz import Authorization

VIEW = "release.view"
MANAGE = "release.manage"
DIAGNOSTICS = "release.view_diagnostics"
RECORD = "pilot.record"
APPROVE = "pilot.approve"


@dataclass(frozen=True)
class ReleaseAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> ReleaseAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def has(self, perm: str) -> bool:
        return self.authz.has_perm(perm)

    def plants(self, perm: str) -> QuerySet[Plant]:
        return Plant.objects.filter(
            self.authz.scope_q(perm, company_path="company_id", plant_path="id"), is_active=True
        )

    def companies(self, perm: str) -> set[Any]:
        """Empresas con alcance corporativo para ``perm`` (los de empresa: manage y approve)."""
        if self.is_superuser:
            return set(Company.objects.values_list("pk", flat=True))
        return set(self.authz.companies_with(perm))

    def can_record(self, plant: Plant) -> bool:
        return self.authz.has_perm(RECORD, plant=plant)

    def can_approve(self, company_id: Any) -> bool:
        return self.authz.has_perm(APPROVE, company_id=company_id)

    def pilot_plants_q(self, prefix: str = "") -> Q:
        """Rondas visibles: planta con ``pilot.record`` o empresa con ``pilot.approve``, o
        cualquier ronda con ``release.view`` en su planta (auditoría)."""
        if self.is_superuser:
            return Q()
        q = Q(pk__in=[])
        for perm in (RECORD, VIEW):
            q |= self.authz.scope_q(
                perm, company_path=f"{prefix}company_id", plant_path=f"{prefix}plant_id"
            )
        approve = self.companies(APPROVE)
        if approve:
            q |= Q(**{f"{prefix}company_id__in": approve})
        return q

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_release": has(VIEW),
            "manage_release": bool(self.companies(MANAGE)),
            "view_system_diagnostics": has(DIAGNOSTICS),
            "view_pilot": has(RECORD) or has(VIEW) or bool(self.companies(APPROVE)),
            "record_pilot": has(RECORD),
            "approve_pilot": bool(self.companies(APPROVE)),
        }


def get_access(request: Any) -> ReleaseAccess:
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_release_access", None)
    if access is None or access.user is not request.user:
        access = ReleaseAccess.for_user(request.user)
        django_request._release_access = access
    return access
