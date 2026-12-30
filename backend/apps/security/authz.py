"""Servicio único de autorización: rol + permiso + alcance + vigencia.

Toda decisión de permisos del MES pasa por aquí (las vistas no combinan reglas por su cuenta):

- Un usuario no superusuario solo tiene los permisos de sus **asignaciones efectivas**:
  asignación activa, dentro de su vigencia, con rol activo y usuario activo.
- Una asignación **corporativa** (empresa) otorga los permisos del rol en toda la empresa:
  sus sedes, plantas y lo que cuelga de ellas.
- Una asignación de **planta** otorga los permisos del rol solo en esa planta; para lectura,
  además permite ver la sede y la empresa de la planta (como en el Sprint 01).
- Los permisos que actúan sobre la empresa completa (``COMPANY_LEVEL_PERMS``) solo valen con
  alcance corporativo, aunque el rol los incluya.
- Pertenecer directamente a un grupo o tener permisos individuales no otorga nada: sin
  alcance no hay forma segura de aplicarlos (``ScopedPermissionBackend``).
- El superusuario tiene todos los permisos en todo el alcance.

El cálculo se hace una vez por solicitud y por usuario (se guarda en el objeto ``user`` de la
solicitud). No hay caché entre solicitudes: retirar una asignación, desactivar un rol o
cambiar sus permisos surte efecto en la siguiente solicitud.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from django.contrib.auth.models import Permission
from django.db.models import Q, QuerySet
from django.utils import timezone

from .models import RoleAssignment

# Permisos que se ejercen sobre la empresa completa: sin alcance corporativo no aplican.
COMPANY_LEVEL_PERMS = frozenset(
    {
        "organization.manage_company",
        "organization.add_company",
        # Sprint 16: el mantenimiento seguro actúa sobre todo el sistema; solo corporativo.
        "operations.manage",
        # Sprint 17: problemas conocidos de la liberación y firma del go/no-go; solo corporativo.
        "release.manage",
        "pilot.approve",
        "security.manage_roles",
        "security.export_audit",
        # Sprint 03: el catálogo pertenece a la empresa; se administra con alcance corporativo.
        "catalog.manage_materials",
        "catalog.manage_products",
        # Sprint 08: los terceros son de la empresa.
        "catalog.manage_third_parties",
        "catalog.manage_categories",
        "catalog.manage_units",
        "catalog.import_catalog",
        "catalog.export_catalog",
        # Sprint 04: los tipos de equipo son de la empresa; lo demás se aplica también por planta.
        "assets.manage_equipment_types",
        # Sprint 05: las recetas son de la empresa; solo la consulta y la comparación valen por planta.
        "recipes.create",
        "recipes.edit_draft",
        "recipes.submit",
        "recipes.approve",
        "recipes.obsolete",
        "recipes.manage_types",
        "recipes.manage_policy",
        # Sprint 06: la numeración puede ser corporativa; perfiles, equivalencias y política de
        # importación son de la empresa. Órdenes, planeación y lotes se aplican por planta.
        "orders.manage_sequences",
        "imports.manage_profiles",
        "imports.approve_profiles",
        "imports.manage_code_mappings",
        "imports.manage_policy",
        # Sprint 07: causas y política de ejecución son corporativas; operar, supervisar,
        # corregir, abortar y asignar operadores se aplican por planta.
        "execution.manage_reasons",
        "execution.manage_policy",
        # Sprint 08: los tipos de estación son de la empresa; ubicaciones, política, movimientos,
        # consumos y trazabilidad se aplican por planta.
        "inventory.manage_station_types",
        # Sprint 09: los planes y las reglas de secuencia son de la empresa; inspecciones,
        # decisiones, no conformidades, política y limpiezas se aplican por planta.
        "quality.design_plan",
        "quality.approve_plan",
        "quality.manage_sequence_rules",
        # Sprint 10: el catálogo de causas de paro es de la empresa; paros, calendario, velocidades
        # ideales y OEE se aplican por planta.
        "downtime.manage_reasons",
        # Sprint 15: las integraciones son de la empresa; la consulta del monitor vale por planta.
        "integrations.manage",
        "integrations.test",
        "integrations.retry",
        "integrations.view_payload_sensitive",
    }
)
# Crear empresas y sedes: reservado al superusuario.
SUPERUSER_ONLY_PERMS = frozenset({"organization.add_company", "organization.add_site"})
# Roles que solo asigna el superusuario; retirarlos lo puede hacer quien administra el alcance.
SUPERUSER_ASSIGNED_ROLES = frozenset({"plant-admin"})

_CACHE_ATTR = "_indugestor_authz"


def effective_assignments(user: Any, at: datetime | None = None) -> QuerySet[RoleAssignment]:
    """Asignaciones que hoy otorgan algo: activas, vigentes, con rol y usuario activos."""
    now = at or timezone.now()
    return RoleAssignment.objects.filter(
        user=user,
        user__status="active",
        status=RoleAssignment.Status.ACTIVE,
        role__is_active=True,
        valid_from__lte=now,
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))


@dataclass(frozen=True)
class Grant:
    scope_type: str
    company_id: UUID
    plant_id: UUID | None
    perms: frozenset[str]
    role_name: str


@dataclass
class Authorization:
    user: Any
    is_superuser: bool
    grants: tuple[Grant, ...] = ()
    _plant_company: dict[UUID, UUID] = field(default_factory=dict)

    # --- Construcción ---------------------------------------------------------------------------

    @classmethod
    def for_user(cls, user: Any, at: datetime | None = None) -> Authorization:
        if user is None or not getattr(user, "is_authenticated", False) or not user.is_active:
            return cls(user=user, is_superuser=False)
        if at is None:
            cached = getattr(user, _CACHE_ATTR, None)
            if cached is not None:
                return cached  # type: ignore[no-any-return]
        if user.is_superuser:
            result = cls(user=user, is_superuser=True)
        else:
            result = cls._build(user, at)
        if at is None:
            setattr(user, _CACHE_ATTR, result)
        return result

    @classmethod
    def _build(cls, user: Any, at: datetime | None) -> Authorization:
        rows = list(
            effective_assignments(user, at).values_list(
                "role_id", "role__group__name", "scope_type", "company_id", "plant_id"
            )
        )
        role_ids = {row[0] for row in rows}
        perms_by_role: dict[UUID, set[str]] = {role_id: set() for role_id in role_ids}
        for role_id, app_label, codename in Permission.objects.filter(
            group__role__id__in=role_ids
        ).values_list("group__role__id", "content_type__app_label", "codename"):
            perms_by_role[role_id].add(f"{app_label}.{codename}")
        grants = []
        plant_company: dict[UUID, UUID] = {}
        for role_id, role_name, scope_type, company_id, plant_id in rows:
            perms = perms_by_role[role_id] - SUPERUSER_ONLY_PERMS
            if scope_type == RoleAssignment.ScopeType.PLANT:
                perms -= COMPANY_LEVEL_PERMS
                plant_company[plant_id] = company_id
            grants.append(Grant(scope_type, company_id, plant_id, frozenset(perms), role_name))
        return cls(
            user=user, is_superuser=False, grants=tuple(grants), _plant_company=plant_company
        )

    @staticmethod
    def forget(user: Any) -> None:
        """Descarta el cálculo guardado en el objeto (tras cambiar asignaciones en la solicitud)."""
        if hasattr(user, _CACHE_ATTR):
            delattr(user, _CACHE_ATTR)
        for attr in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
            if hasattr(user, attr):
                delattr(user, attr)

    # --- Consultas -----------------------------------------------------------------------------

    def all_perms(self) -> frozenset[str]:
        """Permisos en algún alcance (para decidir si una pantalla o lista aplica)."""
        result: set[str] = set()
        for grant in self.grants:
            result |= grant.perms
        return frozenset(result)

    def role_names(self) -> list[str]:
        return sorted({grant.role_name for grant in self.grants})

    def company_perms(self, company_id: UUID) -> frozenset[str]:
        """Permisos con alcance corporativo en la empresa."""
        result: set[str] = set()
        for grant in self.grants:
            if (
                grant.scope_type == RoleAssignment.ScopeType.COMPANY
                and grant.company_id == company_id
            ):
                result |= grant.perms
        return frozenset(result)

    def plant_perms(self, plant_id: UUID, company_id: UUID) -> frozenset[str]:
        """Permisos efectivos en una planta: corporativos de su empresa más los de la planta."""
        result = set(self.company_perms(company_id))
        for grant in self.grants:
            if grant.plant_id == plant_id:
                result |= grant.perms
        return frozenset(result)

    def has_perm(self, perm: str, *, company_id: UUID | None = None, plant: Any = None) -> bool:
        """¿Tiene ``perm`` en ese alcance? Sin alcance: ¿lo tiene en alguno?"""
        if self.is_superuser:
            return True
        if plant is not None:
            plant_id, plant_company = _plant_ids(plant)
            if perm in COMPANY_LEVEL_PERMS:
                return perm in self.company_perms(plant_company)
            return perm in self.plant_perms(plant_id, plant_company)
        if company_id is not None:
            return perm in self.company_perms(company_id)
        return perm in self.all_perms()

    def companies_with(self, perm: str) -> frozenset[UUID]:
        """Empresas donde tiene ``perm`` con alcance corporativo."""
        return frozenset(
            g.company_id
            for g in self.grants
            if g.scope_type == RoleAssignment.ScopeType.COMPANY and perm in g.perms
        )

    def plants_with(self, perm: str) -> frozenset[UUID]:
        """Plantas donde tiene ``perm`` por una asignación de planta (sin contar las corporativas)."""
        return frozenset(
            g.plant_id  # type: ignore[misc]
            for g in self.grants
            if g.scope_type == RoleAssignment.ScopeType.PLANT and perm in g.perms
        )

    def scope_q(self, perm: str, *, company_path: str, plant_path: str | None) -> Q:
        """Filtro de registros donde aplica ``perm`` (empresa completa o planta concreta).

        Superusuario: sin filtro. Sin alcance: un filtro que no devuelve nada.
        """
        if self.is_superuser:
            return Q()
        condition = Q(**{f"{company_path}__in": self.companies_with(perm)})
        plants = self.plants_with(perm)
        if plant_path and plants:
            condition |= Q(**{f"{plant_path}__in": plants})
        return condition

    def covers(self, perm: str, scopes: Iterable[tuple[UUID, UUID | None]]) -> bool:
        """¿Tiene ``perm`` en cada alcance (empresa, planta o None) de la lista?"""
        if self.is_superuser:
            return True
        for company_id, plant_id in scopes:
            if plant_id is None:
                if perm not in self.company_perms(company_id):
                    return False
            elif not self.has_perm(perm, plant=(plant_id, company_id)):
                return False
        return True


def _plant_ids(plant: Any) -> tuple[UUID, UUID]:
    """Acepta una planta o una tupla (plant_id, company_id)."""
    if isinstance(plant, tuple):
        return plant[0], plant[1]
    return plant.pk, plant.company_id


def authz_for(user: Any) -> Authorization:
    return Authorization.for_user(user)


def effective_role_names(user: Any) -> list[str]:
    return Authorization.for_user(user).role_names()


# --- Reglas de administración de seguridad ------------------------------------------------------
#
# Todas las decisiones de usuarios, roles, asignaciones, sesiones y auditoría se toman aquí. Las
# vistas solo traducen ``Denied`` a 403 (y lo auditan) o a 404 cuando el objeto no es visible.

PERM_MANAGE_USERS = "security.manage_users"
PERM_MANAGE_ROLES = "security.manage_roles"
PERM_VIEW_AUDIT = "security.view_audit"
PERM_EXPORT_AUDIT = "security.export_audit"
PERM_REVOKE_SESSIONS = "security.revoke_sessions"
SECURITY_PERMS = (
    PERM_MANAGE_USERS,
    PERM_MANAGE_ROLES,
    PERM_VIEW_AUDIT,
    PERM_EXPORT_AUDIT,
    PERM_REVOKE_SESSIONS,
)
# Aplicaciones cuyos permisos se pueden incluir en un rol (catálogo de la matriz).
ASSIGNABLE_APPS = (
    "organization",
    "security",
    "catalog",
    "assets",
    "recipes",
    "orders",
    "imports",
    "execution",
    "inventory",
    "quality",
    "downtime",
    "oee",
    "edge",
    "integrations",
    "dashboards",
    "reports",
    "operations",
    "release",
    "pilot",
)


class Denied(Exception):
    """La acción no está permitida. ``code`` explica el motivo (se audita, no se muestra)."""

    def __init__(self, code: str, message: str = "No tienes permiso para realizar esta acción."):
        super().__init__(message)
        self.code = code
        self.message = message


def user_scopes(user: Any) -> list[tuple[UUID, UUID | None]]:
    """Alcances (empresa, planta) de las asignaciones no retiradas del usuario."""
    return list(
        RoleAssignment.objects.filter(user=user, status=RoleAssignment.Status.ACTIVE)
        .values_list("company_id", "plant_id")
        .distinct()
    )


def users_in_scope_q(authz: Authorization, perm: str) -> Q:
    """Usuarios con alguna asignación no retirada donde ``authz`` tiene ``perm``."""
    if authz.is_superuser:
        return Q()
    assignment_q = Q(status=RoleAssignment.Status.ACTIVE) & authz.scope_q(
        perm, company_path="company_id", plant_path="plant_id"
    )
    user_ids = RoleAssignment.objects.filter(assignment_q).values("user_id")
    return Q(pk__in=user_ids) & Q(is_superuser=False)


def _check_target(authz: Authorization, target: Any, perm: str) -> None:
    if target.pk == authz.user.pk:
        raise Denied("self", "No puedes administrar tu propia cuenta desde aquí; usa «Mi perfil».")
    if authz.is_superuser:
        return
    if target.is_superuser:
        raise Denied("superuser_target")
    scopes = user_scopes(target)
    if not scopes or not authz.covers(perm, scopes):
        # Administrar a alguien con alcance fuera del propio daría poder sobre otra empresa
        # o planta: se exige cubrir todas sus asignaciones.
        raise Denied("scope_exceeded")


def check_manage_user(authz: Authorization, target: Any) -> None:
    _check_target(authz, target, PERM_MANAGE_USERS)


def check_revoke_sessions(authz: Authorization, target: Any) -> None:
    _check_target(authz, target, PERM_REVOKE_SESSIONS)


def can(check: Any, authz: Authorization, target: Any) -> bool:
    try:
        check(authz, target)
    except Denied:
        return False
    return True


def role_perms(role: Any) -> frozenset[str]:
    return frozenset(
        f"{app}.{codename}"
        for app, codename in role.group.permissions.values_list(
            "content_type__app_label", "codename"
        )
    )


def perms_in_scope(authz: Authorization, company_id: UUID, plant_id: UUID | None) -> frozenset[str]:
    if plant_id is None:
        return authz.company_perms(company_id)
    return authz.plant_perms(plant_id, company_id)


def effective_role_perms(perms: frozenset[str], plant_id: UUID | None) -> frozenset[str]:
    """Lo que un rol otorga realmente en ese tipo de alcance."""
    result = perms - SUPERUSER_ONLY_PERMS
    if plant_id is not None:
        result -= COMPANY_LEVEL_PERMS
    return result


def check_assignment(
    authz: Authorization, target: Any, role: Any, company_id: UUID, plant_id: UUID | None
) -> None:
    """¿Puede ``authz`` asignar ``role`` a ``target`` en ese alcance? (sin escalamiento).

    La autoridad se evalúa **en el momento** de crear, modificar o retirar la asignación, con
    las asignaciones vigentes del administrador (un administrador vencido no tiene ninguna).
    La vigencia de la asignación no se limita a la del administrador: actúa en nombre de la
    empresa o planta, no delega su asignación personal. Lo que ya se autorizó sigue vigente
    aunque después venza o se retire el acceso de quien lo creó (``created_by`` y la auditoría
    permiten reconstruir la decisión). Decisión de arquitectura del 2026-12-15.
    """
    if not authz.user.is_active:
        raise Denied("inactive_actor", "Tu usuario no está activo.")
    if target.pk == authz.user.pk:
        raise Denied("self", "No puedes asignarte roles a ti mismo.")
    if not role.is_active:
        raise Denied("inactive_role", "El rol está inactivo.")
    if target.is_superuser and not authz.is_superuser:
        raise Denied("superuser_target")
    if authz.is_superuser:
        return
    if getattr(role, "code", None) in SUPERUSER_ASSIGNED_ROLES:
        raise Denied("superuser_role", "Este rol solo lo asigna el superusuario.")
    if plant_id is None:
        if PERM_MANAGE_USERS not in authz.company_perms(company_id):
            raise Denied("scope_exceeded", "No puedes asignar roles con alcance de empresa.")
    elif not authz.has_perm(PERM_MANAGE_USERS, plant=(plant_id, company_id)):
        raise Denied("scope_exceeded", "No puedes asignar roles en esa planta.")
    granted = effective_role_perms(role_perms(role), plant_id)
    missing = granted - perms_in_scope(authz, company_id, plant_id)
    if missing:
        raise Denied(
            "privilege_exceeded",
            "El rol otorga permisos que tú no tienes en ese alcance.",
        )


def check_assignment_change(authz: Authorization, assignment: Any) -> None:
    """Modificar o retirar una asignación existente."""
    check_assignment(
        authz,
        assignment.user,
        _AnyActiveRole(assignment.role),
        assignment.company_id,
        assignment.plant_id,
    )


class _AnyActiveRole:
    """Envoltura para retirar asignaciones de roles ya inactivos con las mismas reglas."""

    def __init__(self, role: Any) -> None:
        self._role = role
        self.is_active = True
        self.group = role.group


def role_scopes(role: Any) -> list[tuple[UUID, UUID | None]]:
    return list(
        RoleAssignment.objects.filter(role=role, status=RoleAssignment.Status.ACTIVE)
        .values_list("company_id", "plant_id")
        .distinct()
    )


def check_role_create(authz: Authorization, perms: frozenset[str]) -> None:
    if authz.is_superuser:
        return
    companies = authz.companies_with(PERM_MANAGE_ROLES)
    if not companies:
        raise Denied("no_permission")
    available: set[str] = set()
    for company_id in companies:
        available |= authz.company_perms(company_id)
    if perms - available:
        raise Denied("privilege_exceeded", "El rol incluiría permisos que tú no tienes.")


def check_role_change(authz: Authorization, role: Any, new_perms: frozenset[str] | None) -> None:
    """Editar datos o permisos de un rol, o eliminarlo (``new_perms`` vacío)."""
    if authz.is_superuser:
        return
    if not authz.companies_with(PERM_MANAGE_ROLES):
        raise Denied("no_permission")
    if role.system_role and new_perms is not None and new_perms != role_perms(role):
        raise Denied(
            "system_role", "Solo un superusuario cambia los permisos de un rol del sistema."
        )
    scopes = role_scopes(role)
    # El rol es global: quien lo cambia debe poder administrar roles en cada alcance donde se usa.
    if not authz.covers(PERM_MANAGE_ROLES, scopes):
        raise Denied("scope_exceeded", "El rol se usa fuera de tu alcance.")
    if new_perms is not None:
        added = new_perms - role_perms(role)
        for company_id, plant_id in scopes or []:
            if effective_role_perms(frozenset(added), plant_id) - perms_in_scope(
                authz, company_id, plant_id
            ):
                raise Denied("privilege_exceeded", "El rol incluiría permisos que tú no tienes.")
        if not scopes:
            check_role_create(authz, frozenset(added))


def audit_scope_q(authz: Authorization) -> Q:
    """Eventos de auditoría visibles: los de su empresa o planta y los de usuarios de su alcance.

    Eventos sin empresa ni planta (inicio de sesión, cambios de perfil, acciones sobre usuarios)
    se ven si el actor o el usuario afectado tiene asignaciones en el alcance de consulta. Los
    demás (p. ej. intentos con usuarios inexistentes) solo los ve el superusuario.
    """
    if authz.is_superuser:
        return Q()
    from apps.organization.models import Plant  # Evita importación circular.

    companies = authz.companies_with(PERM_VIEW_AUDIT)
    plants = set(authz.plants_with(PERM_VIEW_AUDIT))
    plants |= set(Plant.objects.filter(company_id__in=companies).values_list("id", flat=True))
    in_scope_users = RoleAssignment.objects.filter(
        Q(status=RoleAssignment.Status.ACTIVE)
        & (Q(company_id__in=companies) | Q(plant_id__in=authz.plants_with(PERM_VIEW_AUDIT)))
    )
    from django.contrib.auth import get_user_model

    public_ids = (
        get_user_model()
        .objects.filter(pk__in=in_scope_users.values("user_id"), is_superuser=False)
        .values_list("public_id", flat=True)
    )
    no_context = Q(company_id__isnull=True, plant_id__isnull=True)
    return (
        Q(company_id__in=companies)
        | Q(plant_id__in=plants)
        | (
            no_context
            & (
                Q(actor_id__in=in_scope_users.values("user_id"))
                | Q(entity_type="user", entity_id__in=[str(p) for p in public_ids])
            )
        )
    )
