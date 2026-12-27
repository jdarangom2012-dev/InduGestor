"""Quién ve tableros, corre reportes y opera el sistema (Sprint 16, decisión 6).

- ``dashboards.view``, ``reports.run`` y ``reports.export`` valen por empresa o por planta: con
  una asignación de planta solo se ve esa planta.
- ``operations.view`` también vale por planta (colas y nodos de su planta); ``operations.manage``
  es de empresa (``COMPANY_LEVEL_PERMS``): solo el administrador corporativo ejecuta mantenimiento.

Los filtros de alcance se aplican dentro de cada consulta y exportación: un reporte nunca trae
filas de plantas que el usuario no ve en los tableros. Fuera del alcance un recurso no existe
(404); visible sin el permiso de la acción, 403 auditado.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.db.models import QuerySet
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from apps.organization.models import Plant
from apps.security.authz import Authorization

VIEW = "dashboards.view"
RUN = "reports.run"
EXPORT = "reports.export"
OPS_VIEW = "operations.view"
OPS_MANAGE = "operations.manage"


class AuditedDenied(PermissionDenied):
    """Rechazo que se audita también en lecturas (descargas, acciones sensibles)."""

    def __init__(
        self,
        entity_type: str = "",
        operation: str = "",
        *,
        entity_id: str = "",
        company_id: Any = None,
        plant_id: Any = None,
    ) -> None:
        super().__init__()
        self.entity_type = entity_type
        self.operation = operation
        self.entity_id = entity_id
        self.company_id = company_id
        self.plant_id = plant_id


@dataclass(frozen=True)
class ReportingAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> ReportingAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def plants(self, *perms: str) -> QuerySet[Plant]:
        """Plantas activas donde tiene **todos** los permisos indicados."""
        queryset = Plant.objects.filter(is_active=True).select_related("company")
        for perm in perms:
            queryset = queryset.filter(
                self.authz.scope_q(perm, company_path="company_id", plant_path="id")
            )
        return queryset.order_by("company__code", "code")

    def plant_ids(self, *perms: str) -> set[Any]:
        return set(self.plants(*perms).values_list("pk", flat=True))

    def has(self, perm: str, plant: Plant | None = None) -> bool:
        if plant is None:
            return self.authz.has_perm(perm)
        return self.authz.has_perm(perm, plant=plant)

    def manages(self, company_id: Any) -> bool:
        return self.authz.has_perm(OPS_MANAGE, company_id=company_id)

    def manage_companies(self) -> set[Any]:
        if self.is_superuser:
            from apps.organization.models import Company

            return set(Company.objects.values_list("pk", flat=True))
        return set(self.authz.companies_with(OPS_MANAGE))

    def user_capabilities(self) -> dict[str, bool]:
        """Para /auth/me: qué pantallas mostrar. Cada vista vuelve a autorizar."""
        has = self.authz.has_perm
        return {
            "view_dashboards": has(VIEW),
            "run_reports": has(RUN),
            "export_reports": has(EXPORT),
            "view_operations": has(OPS_VIEW),
            "manage_operations": bool(self.is_superuser or self.authz.companies_with(OPS_MANAGE)),
        }


def get_access(request: Request) -> ReportingAccess:
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_reporting_access", None)
    if access is None or access.user is not request.user:
        access = ReportingAccess.for_user(request.user)
        django_request._reporting_access = access
    return access
