"""Quién ve y quién opera las órdenes (sobre ``Role``/``RoleAssignment`` del Sprint 02).

- Órdenes, restricciones de planeación y destinos de ejecución son de la **planta**: una
  asignación de planta vale en esa planta y una corporativa, en todas las de su empresa.
- Las secuencias de numeración afectan a la empresa (una corporativa puede cubrir varias
  plantas): ``orders.manage_sequences`` exige alcance corporativo. Se consultan con
  ``orders.view`` en el alcance donde aplican.
- Fuera del alcance visible un registro no existe (404); visible sin el permiso de la acción, 403.
- El superusuario ve y opera todo.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Q
from rest_framework.request import Request

from apps.security.authz import Authorization

VIEW = "orders.view"
CREATE = "orders.create"
EDIT = "orders.edit"
RELEASE = "orders.release"
HOLD = "orders.hold"
CANCEL = "orders.cancel"
RESCHEDULE = "orders.reschedule"
SPLIT = "orders.split"
MANAGE_SEQUENCES = "orders.manage_sequences"
MANAGE_PLANNING = "orders.manage_planning"


@dataclass(frozen=True)
class OrdersAccess:
    user: Any
    authz: Authorization

    @classmethod
    def for_user(cls, user: Any) -> OrdersAccess:
        return cls(user=user, authz=Authorization.for_user(user))

    @property
    def is_superuser(self) -> bool:
        return self.authz.is_superuser

    def can_view_any(self) -> bool:
        return self.authz.has_perm(VIEW)

    def visible_q(self, prefix: str = "") -> Q:
        """Registros de planta (orden, restricción, destino, mensaje) visibles."""
        return self.authz.scope_q(
            VIEW, company_path=f"{prefix}company_id", plant_path=f"{prefix}plant_id"
        )

    def plants_q(self, perm: str = VIEW) -> Q:
        """Filtro sobre ``organization.Plant`` donde aplica ``perm``."""
        return self.authz.scope_q(perm, company_path="company_id", plant_path="id")

    def sequences_q(self) -> Q:
        """Secuencias visibles: las corporativas de empresas donde ve alguna planta y las de
        plantas visibles."""
        if self.is_superuser:
            return Q()
        companies = self.authz.companies_with(VIEW)
        plants = self.authz.plants_with(VIEW)
        plant_companies = {
            g.company_id for g in self.authz.grants if g.plant_id in plants and VIEW in g.perms
        }
        return (
            Q(company_id__in=companies)
            | Q(plant_id__in=plants)
            | Q(company_id__in=plant_companies, scope="company")
        )

    def can(self, perm: str, plant: Any) -> bool:
        """``plant``: una planta o la tupla (plant_id, company_id)."""
        return self.authz.has_perm(perm, plant=plant)

    def can_company(self, perm: str, company_id: UUID) -> bool:
        return self.authz.has_perm(perm, company_id=company_id)

    def capabilities(self) -> dict[str, bool]:
        has = self.authz.has_perm
        return {
            "view_orders": has(VIEW),
            "create_orders": has(CREATE),
            "edit_orders": has(EDIT),
            "release_orders": has(RELEASE),
            "hold_orders": has(HOLD),
            "cancel_orders": has(CANCEL),
            "reschedule_orders": has(RESCHEDULE),
            "split_orders": has(SPLIT),
            "manage_order_sequences": self.is_superuser
            or bool(self.authz.companies_with(MANAGE_SEQUENCES)),
            "manage_planning": has(MANAGE_PLANNING),
        }


def get_access(request: Request) -> OrdersAccess:
    """Calculado una sola vez por solicitud."""
    django_request = getattr(request, "_request", request)
    access = getattr(django_request, "_orders_access", None)
    if access is None or access.user is not request.user:
        access = OrdersAccess.for_user(request.user)
        django_request._orders_access = access
    return access
