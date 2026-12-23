"""Quién ve y quién administra el catálogo (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Materiales, productos y categorías son de la **empresa**.
- Asignación corporativa con ``catalog.view_catalog``: ve todo el catálogo de esa empresa,
  incluidos los inactivos (con el filtro de estado).
- Asignación de planta con ``catalog.view_catalog``: ve solo los registros **activos** de la
  empresa de esa planta.
- Administrar (``manage_*``, ``import_catalog``, ``export_catalog``, ``manage_units``) exige el
  permiso con alcance corporativo: con una asignación de planta no tiene efecto aunque el rol
  lo incluya (``security.authz.COMPANY_LEVEL_PERMS``).
- ``catalog.view_history`` vale con alcance de empresa o de planta.
- Unidades: globales. Las consulta quien tenga ``view_catalog`` en algún alcance (inactivas
  solo con alcance corporativo); las administra el superusuario o quien tenga
  ``catalog.manage_units`` con alcance corporativo.
- El superusuario ve y administra todo.

Un registro fuera del alcance visible es inexistente (404); visible sin permiso, 403.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "catalog.view_catalog"
VIEW_HISTORY = "catalog.view_history"
MANAGE_MATERIALS = "catalog.manage_materials"
MANAGE_PRODUCTS = "catalog.manage_products"
MANAGE_CATEGORIES = "catalog.manage_categories"
MANAGE_UNITS = "catalog.manage_units"
IMPORT = "catalog.import_catalog"
EXPORT = "catalog.export_catalog"
MANAGE_THIRD_PARTIES = "catalog.manage_third_parties"

CATALOG_PERMS = (
    VIEW,
    MANAGE_MATERIALS,
    MANAGE_PRODUCTS,
    MANAGE_CATEGORIES,
    MANAGE_UNITS,
    IMPORT,
    EXPORT,
    VIEW_HISTORY,
    MANAGE_THIRD_PARTIES,
)


@dataclass(frozen=True)
class CatalogAccess:
    user: Any
    is_superuser: bool
    authz: Authorization | None = None
    # Empresas con consulta corporativa (activos e inactivos) y solo por planta (activos).
    full_companies: frozenset[UUID] = field(default_factory=frozenset)
    active_companies: frozenset[UUID] = field(default_factory=frozenset)
    history_companies: frozenset[UUID] = field(default_factory=frozenset)

    @classmethod
    def for_user(cls, user: Any) -> CatalogAccess:
        if not getattr(user, "is_authenticated", False) or not user.is_active:
            return cls(user=user, is_superuser=False)
        if user.is_superuser:
            return cls(user=user, is_superuser=True)
        authz = Authorization.for_user(user)
        full: set[UUID] = set()
        active: set[UUID] = set()
        history: set[UUID] = set()
        for grant in authz.grants:
            if VIEW in grant.perms:
                (active if grant.plant_id is not None else full).add(grant.company_id)
            if VIEW_HISTORY in grant.perms:
                history.add(grant.company_id)
        return cls(
            user=user,
            is_superuser=False,
            authz=authz,
            full_companies=frozenset(full),
            active_companies=frozenset(active - full),
            history_companies=frozenset(history),
        )

    # --- Visibilidad --------------------------------------------------------------------------

    def visible_q(self, company_path: str = "company_id", active_path: str = "is_active") -> Q:
        if self.is_superuser:
            return Q()
        return Q(**{f"{company_path}__in": self.full_companies}) | Q(
            **{f"{company_path}__in": self.active_companies, active_path: True}
        )

    def visible_companies(self) -> frozenset[UUID] | None:
        """Empresas con algo visible; ``None`` = todas (superusuario)."""
        if self.is_superuser:
            return None
        return self.full_companies | self.active_companies

    def can_view_company(self, company_id: UUID) -> bool:
        return self.is_superuser or company_id in self.full_companies | self.active_companies

    def sees_inactive(self, company_id: UUID) -> bool:
        return self.is_superuser or company_id in self.full_companies

    def can_view_history(self, company_id: UUID | None) -> bool:
        if self.is_superuser:
            return True
        if company_id is None:  # unidades globales
            return bool(self.history_companies)
        return company_id in self.history_companies

    # --- Administración -----------------------------------------------------------------------

    def can(self, perm: str, company_id: UUID) -> bool:
        """Permiso con alcance corporativo en la empresa (todos los ``manage_*``)."""
        if self.is_superuser:
            return True
        return self.authz is not None and perm in self.authz.company_perms(company_id)

    def companies_with(self, perm: str) -> frozenset[UUID] | None:
        if self.is_superuser:
            return None
        return self.authz.companies_with(perm) if self.authz else frozenset()

    # --- Unidades globales --------------------------------------------------------------------

    def can_view_units(self) -> bool:
        return self.is_superuser or bool(self.full_companies | self.active_companies)

    def sees_inactive_units(self) -> bool:
        return self.is_superuser or bool(self.full_companies)

    def can_manage_units(self) -> bool:
        if self.is_superuser:
            return True
        return bool(self.authz and self.authz.companies_with(MANAGE_UNITS))

    # --- Capacidades para la interfaz ---------------------------------------------------------

    def any_company_with(self, perm: str) -> bool:
        companies = self.companies_with(perm)
        return companies is None or bool(companies)

    def capabilities(self) -> dict[str, bool]:
        return {
            "view_catalog": self.can_view_units(),
            "manage_units": self.can_manage_units(),
            "manage_categories": self.any_company_with(MANAGE_CATEGORIES),
            "manage_materials": self.any_company_with(MANAGE_MATERIALS),
            "manage_products": self.any_company_with(MANAGE_PRODUCTS),
            "manage_third_parties": self.any_company_with(MANAGE_THIRD_PARTIES),
            "import_catalog": self.any_company_with(IMPORT),
            "export_catalog": self.any_company_with(EXPORT),
            "view_catalog_history": self.is_superuser or bool(self.history_companies),
        }


def get_access(request: Request) -> CatalogAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_catalog_access", None)
    if access is None or access.user is not request.user:
        access = CatalogAccess.for_user(request.user)
        django_request._catalog_access = access
    return access
