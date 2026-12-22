"""Quién ve y opera importaciones de órdenes (sobre ``RoleAssignment``).

- Lotes, archivos, staging y mensajes son de la **planta** del lote: se ven con
  ``imports.view`` y se cargan o confirman con ``imports.upload``/``imports.confirm`` en ella.
- Perfiles y equivalencias son de la **empresa**: se consultan con ``imports.view_profiles``
  (también desde una asignación de planta de esa empresa) y se administran con alcance
  corporativo (``manage_profiles``, ``approve_profiles``, ``manage_code_mappings``).
- La política de importación de la empresa se administra con ``imports.manage_policy``.
- Fuera del alcance: 404. Visible sin el permiso de la acción: 403.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "imports.view"
UPLOAD = "imports.upload"
CONFIRM = "imports.confirm"
VIEW_PROFILES = "imports.view_profiles"
MANAGE_PROFILES = "imports.manage_profiles"
APPROVE_PROFILES = "imports.approve_profiles"
MANAGE_MAPPINGS = "imports.manage_code_mappings"
MANAGE_POLICY = "imports.manage_policy"


@dataclass(frozen=True)
class ImportsAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> ImportsAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def can_use(self) -> bool:
        has = self.authz.has_perm
        return any(
            has(p)
            for p in (
                VIEW,
                UPLOAD,
                CONFIRM,
                VIEW_PROFILES,
                MANAGE_PROFILES,
                APPROVE_PROFILES,
                MANAGE_MAPPINGS,
                MANAGE_POLICY,
            )
        )

    def batches_q(self) -> Q:
        return self.authz.scope_q(VIEW, company_path="company_id", plant_path="plant_id")

    def plants_q(self, perm: str) -> Q:
        return self.authz.scope_q(perm, company_path="company_id", plant_path="id")

    def companies(self, *perms: str) -> set[UUID] | None:
        """Empresas donde vale alguno de ``perms`` (por asignación corporativa o de planta)."""
        if self.is_superuser:
            return None
        found: set[UUID] = set()
        for grant in self.authz.grants:
            if set(perms) & grant.perms:
                found.add(grant.company_id)
        return found

    def profiles_q(self, prefix: str = "") -> Q:
        companies = self.companies(VIEW_PROFILES, MANAGE_PROFILES, APPROVE_PROFILES, UPLOAD)
        return Q() if companies is None else Q(**{f"{prefix}company_id__in": companies})

    def mappings_q(self) -> Q:
        companies = self.companies(VIEW_PROFILES, MANAGE_MAPPINGS)
        return Q() if companies is None else Q(company_id__in=companies)

    def can(self, perm: str, plant: Any) -> bool:
        return self.authz.has_perm(perm, plant=plant)

    def can_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def capabilities(self) -> dict[str, bool]:
        has = self.authz.has_perm
        corporate = self.authz.companies_with
        return {
            "view_imports": has(VIEW),
            "upload_imports": has(UPLOAD),
            "confirm_imports": has(CONFIRM),
            "view_import_profiles": has(VIEW_PROFILES),
            "manage_import_profiles": self.is_superuser or bool(corporate(MANAGE_PROFILES)),
            "approve_import_profiles": self.is_superuser or bool(corporate(APPROVE_PROFILES)),
            "manage_code_mappings": self.is_superuser or bool(corporate(MANAGE_MAPPINGS)),
            "manage_import_policy": self.is_superuser or bool(corporate(MANAGE_POLICY)),
        }


def get_access(request: Request) -> ImportsAccess:
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_imports_access", None)
    if access is None or access.user is not request.user:
        access = ImportsAccess.for_user(request.user)
        django_request._imports_access = access
    return access
