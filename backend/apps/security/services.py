"""Operaciones de administración de seguridad: transaccionales, autorizadas y auditadas.

Cada operación:

1. Abre una transacción y bloquea (``select_for_update``) al usuario afectado, para que dos
   administradores no tomen decisiones sobre un estado viejo.
2. Vuelve a calcular la autorización del actor dentro de la transacción (``Authorization``
   sin caché) y aplica las reglas de ``authz`` (sin escalamiento).
3. Escribe y audita en la misma transacción. Los rechazos se auditan fuera de ella (en la vista)
   para que no se pierdan con el ``rollback``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.contrib.auth.models import Group, Permission
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import diff, record
from apps.common.errors import Conflict

from . import authz as rules
from . import sessions
from .authz import Authorization, Denied
from .models import Role, RoleAssignment, UserSession

A = AuditEvent.Action


def fresh_authz(actor: Any) -> Authorization:
    Authorization.forget(actor)
    return Authorization.for_user(actor)


def _lock_user(user: User) -> User:
    return User.objects.select_for_update().get(pk=user.pk)


def user_snapshot(user: User) -> dict[str, Any]:
    return {
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "preferred_language": user.preferred_language,
        "timezone": user.timezone,
        "status": user.status,
    }


def assignment_snapshot(row: RoleAssignment) -> dict[str, Any]:
    return {
        "user": str(row.user.public_id),
        "role": row.role.code,
        "scope_type": row.scope_type,
        "company": str(row.company_id),
        "plant": str(row.plant_id) if row.plant_id else None,
        "valid_from": row.valid_from.isoformat(),
        "valid_until": row.valid_until.isoformat() if row.valid_until else None,
        "status": row.status,
    }


def _context(company_id: Any = None, plant_id: Any = None) -> dict[str, Any]:
    return {"company_id": company_id, "plant_id": plant_id}


# --- Asignaciones ---------------------------------------------------------------------------------


def create_assignment(
    request: HttpRequest,
    actor: Any,
    target: User,
    role: Role,
    *,
    company_id: UUID,
    plant_id: UUID | None,
    valid_from: datetime | None,
    valid_until: datetime | None,
    **details: Any,
) -> RoleAssignment:
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_assignment(fresh_authz(actor), target, role, company_id, plant_id)
        row = RoleAssignment(
            user=target,
            role=role,
            scope_type="plant" if plant_id else "company",
            company_id=company_id,
            plant_id=plant_id,
            valid_from=valid_from or timezone.now(),
            valid_until=valid_until,
            created_by=actor,
            updated_by=actor,
        )
        row.save()
        record(
            request,
            A.ASSIGNMENT_CREATED,
            actor=actor,
            entity_type="role_assignment",
            entity_id=row.pk,
            changes=diff({}, assignment_snapshot(row)),
            **_context(row.company_id, row.plant_id),
            **details,
        )
    return row


def update_assignment(
    request: HttpRequest, actor: Any, row: RoleAssignment, *, valid_until: datetime | None
) -> RoleAssignment:
    with transaction.atomic():
        _lock_user(row.user)
        row = (
            RoleAssignment.objects.select_for_update().select_related("user", "role").get(pk=row.pk)
        )
        if row.status != RoleAssignment.Status.ACTIVE:
            raise Denied("revoked", "La asignación ya fue retirada.")
        rules.check_assignment_change(fresh_authz(actor), row)
        before = assignment_snapshot(row)
        row.valid_until = valid_until
        row.updated_by = actor
        row.save(update_fields=["valid_until", "updated_by", "updated_at"])
        record(
            request,
            A.ASSIGNMENT_UPDATED,
            actor=actor,
            entity_type="role_assignment",
            entity_id=row.pk,
            changes=diff(before, assignment_snapshot(row)),
            **_context(row.company_id, row.plant_id),
        )
    return row


def revoke_assignment(
    request: HttpRequest, actor: Any, row: RoleAssignment, *, reason: str
) -> RoleAssignment:
    with transaction.atomic():
        _lock_user(row.user)
        row = (
            RoleAssignment.objects.select_for_update().select_related("user", "role").get(pk=row.pk)
        )
        if row.status != RoleAssignment.Status.ACTIVE:
            raise Denied("revoked", "La asignación ya fue retirada.")
        rules.check_assignment_change(fresh_authz(actor), row)
        before = assignment_snapshot(row)
        row.status = RoleAssignment.Status.REVOKED
        row.revoked_at = timezone.now()
        row.revoked_by = actor
        row.revoke_reason = reason
        row.updated_by = actor
        row.save()
        record(
            request,
            A.ASSIGNMENT_REVOKED,
            actor=actor,
            entity_type="role_assignment",
            entity_id=row.pk,
            reason=reason,
            changes=diff(before, assignment_snapshot(row)),
            **_context(row.company_id, row.plant_id),
        )
    return row


def change_assignment_role(
    request: HttpRequest, actor: Any, row: RoleAssignment, role: Role, *, reason: str
) -> RoleAssignment:
    """Cambia el rol conservando alcance y vencimiento: retira la asignación y crea otra.

    Todo o nada. La asignación anterior queda como historial y las dos partes se auditan, con
    una referencia cruzada. Devuelve la asignación nueva.
    """
    with transaction.atomic():
        _lock_user(row.user)
        row = (
            RoleAssignment.objects.select_for_update()
            .select_related("user", "role__group")
            .get(pk=row.pk)
        )
        rules.check_role_replacement(fresh_authz(actor), row)
        now = timezone.now()
        if row.status != RoleAssignment.Status.ACTIVE:
            raise Conflict("La asignación ya fue retirada.", code="assignment_revoked")
        if row.valid_until is not None and row.valid_until <= now:
            raise Conflict("La asignación ya venció. Asigna el rol de nuevo.", code="expired")
        if role.pk == row.role_id:
            raise Conflict("El usuario ya tiene ese rol en esta asignación.", code="same_role")
        if RoleAssignment.objects.filter(
            user=row.user,
            role=role,
            company_id=row.company_id,
            plant_id=row.plant_id,
            status=RoleAssignment.Status.ACTIVE,
        ).exists():
            raise Conflict(
                "El usuario ya tiene ese rol en el mismo alcance.", code="duplicate_assignment"
            )
        revoke_assignment(request, actor, row, reason=reason)
        return create_assignment(
            request,
            actor,
            row.user,
            role,
            company_id=row.company_id,
            plant_id=row.plant_id,
            valid_from=max(row.valid_from, now),
            valid_until=row.valid_until,
            replaces=str(row.pk),
            previous_role=row.role.code,
            reason=reason,
        )


# --- Usuarios -------------------------------------------------------------------------------------


def invite_user(
    request: HttpRequest, actor: Any, data: dict[str, Any], assignments: list[dict[str, Any]]
) -> User:
    """Crea un usuario invitado (sin contraseña usable) con sus asignaciones iniciales."""
    if not assignments:
        raise Denied("no_scope", "Indica al menos un rol con su empresa o planta.")
    with transaction.atomic():
        authz = fresh_authz(actor)
        user = User(
            username=data["username"],
            email=data["email"],
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            preferred_language=data.get("preferred_language", User.Language.SPANISH),
            timezone=data.get("timezone", "America/Bogota"),
            status=User.Status.INVITED,
            invited_at=timezone.now(),
            invited_by=actor,
        )
        user.set_unusable_password()
        user.save()
        rows = []
        for item in assignments:
            rules.check_assignment(authz, user, item["role"], item["company_id"], item["plant_id"])
            row = RoleAssignment(
                user=user,
                role=item["role"],
                scope_type="plant" if item["plant_id"] else "company",
                company_id=item["company_id"],
                plant_id=item["plant_id"],
                valid_from=item.get("valid_from") or timezone.now(),
                valid_until=item.get("valid_until"),
                created_by=actor,
                updated_by=actor,
            )
            row.save()
            rows.append(row)
        first = rows[0]
        record(
            request,
            A.USER_INVITED,
            actor=actor,
            entity_type="user",
            entity_id=user.public_id,
            changes=diff({}, user_snapshot(user)),
            assignments=[assignment_snapshot(r) for r in rows],
            **_context(first.company_id, first.plant_id),
        )
        for row in rows:
            record(
                request,
                A.ASSIGNMENT_CREATED,
                actor=actor,
                entity_type="role_assignment",
                entity_id=row.pk,
                changes=diff({}, assignment_snapshot(row)),
                **_context(row.company_id, row.plant_id),
            )
        from apps.accounts import invitations

        transaction.on_commit(lambda: invitations.send(user))
    return user


def resend_invitation(request: HttpRequest, actor: Any, target: User) -> None:
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_manage_user(fresh_authz(actor), target)
        if target.status != User.Status.INVITED:
            raise Denied("not_invited", "El usuario ya activó su cuenta.")
        target.invited_at = timezone.now()
        target.save(update_fields=["invited_at"])
        record(
            request,
            A.USER_INVITED,
            actor=actor,
            entity_type="user",
            entity_id=target.public_id,
            resent=True,
        )
        from apps.accounts import invitations

        transaction.on_commit(lambda: invitations.send(target))


EDITABLE_USER_FIELDS = ("email", "first_name", "last_name", "preferred_language", "timezone")


def update_user(request: HttpRequest, actor: Any, target: User, data: dict[str, Any]) -> User:
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_manage_user(fresh_authz(actor), target)
        before = user_snapshot(target)
        for field in EDITABLE_USER_FIELDS:
            if field in data:
                setattr(target, field, data[field])
        target.save()
        changes = diff(before, user_snapshot(target))
        if changes:
            record(
                request,
                A.USER_UPDATED,
                actor=actor,
                entity_type="user",
                entity_id=target.public_id,
                changes=changes,
            )
    return target


def block_user(request: HttpRequest, actor: Any, target: User, *, reason: str) -> int:
    """Bloqueo administrativo y revocación de todas sus sesiones, en una transacción."""
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_manage_user(fresh_authz(actor), target)
        if target.status == User.Status.BLOCKED:
            raise Denied("already_blocked", "El usuario ya está bloqueado.")
        before = user_snapshot(target)
        now = timezone.now()
        target.status = User.Status.BLOCKED
        target.blocked_at = now
        target.blocked_by = actor
        target.block_reason = reason
        target.save()
        revoked = sessions.revoke(
            UserSession.objects.filter(user=target),
            actor=actor,
            reason=f"Bloqueo: {reason}",
            at=now,
        )
        record(
            request,
            A.USER_BLOCKED,
            actor=actor,
            entity_type="user",
            entity_id=target.public_id,
            reason=reason,
            sessions_revoked=revoked,
            changes=diff(before, user_snapshot(target)),
        )
    return revoked


def unblock_user(request: HttpRequest, actor: Any, target: User, *, reason: str) -> User:
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_manage_user(fresh_authz(actor), target)
        if target.status != User.Status.BLOCKED:
            raise Denied("not_blocked", "El usuario no está bloqueado.")
        before = user_snapshot(target)
        # Vuelve a invitado si nunca activó su cuenta; si no, a activo.
        target.status = User.Status.ACTIVE if target.activated_at else User.Status.INVITED
        target.blocked_at = None
        target.blocked_by = None
        target.block_reason = ""
        target.save()
        record(
            request,
            A.USER_UNBLOCKED,
            actor=actor,
            entity_type="user",
            entity_id=target.public_id,
            reason=reason,
            changes=diff(before, user_snapshot(target)),
        )
    return target


def admin_revoke_sessions(
    request: HttpRequest, actor: Any, target: User, *, reason: str, session_id: UUID | None
) -> int:
    with transaction.atomic():
        target = _lock_user(target)
        rules.check_revoke_sessions(fresh_authz(actor), target)
        queryset = UserSession.objects.filter(user=target)
        if session_id is not None:
            queryset = queryset.filter(id=session_id)
        revoked = sessions.revoke(queryset, actor=actor, reason=reason)
        record(
            request,
            A.SESSION_REVOKED,
            actor=actor,
            entity_type="user",
            entity_id=target.public_id,
            reason=reason,
            session=str(session_id) if session_id else "all",
            sessions_revoked=revoked,
        )
    return revoked


# --- Roles ----------------------------------------------------------------------------------------


def permissions_from_labels(labels: list[str]) -> list[Permission]:
    """Permisos del catálogo asignable a partir de ``app.codename``; error si alguno no existe."""
    wanted = set(labels)
    found = []
    for perm in Permission.objects.filter(
        content_type__app_label__in=rules.ASSIGNABLE_APPS
    ).select_related("content_type"):
        label = f"{perm.content_type.app_label}.{perm.codename}"
        if label in wanted:
            found.append(perm)
            wanted.discard(label)
    if wanted:
        raise ValueError(sorted(wanted))
    return found


def create_role(request: HttpRequest, actor: Any, data: dict[str, Any], labels: list[str]) -> Role:
    perms = permissions_from_labels(labels)
    with transaction.atomic():
        rules.check_role_create(fresh_authz(actor), frozenset(labels))
        group = Group.objects.create(name=data["name"])
        group.permissions.set(perms)
        role = Role.objects.create(
            group=group,
            code=data["code"],
            description=data.get("description", ""),
            is_active=data.get("is_active", True),
            created_by=actor,
            updated_by=actor,
        )
        record(
            request,
            A.ROLE_CREATED,
            actor=actor,
            entity_type="role",
            entity_id=role.pk,
            changes=diff({}, role_snapshot(role)),
        )
    return role


def role_snapshot(role: Role) -> dict[str, Any]:
    return {
        "code": role.code,
        "name": role.group.name,
        "description": role.description,
        "is_active": role.is_active,
        "permissions": sorted(rules.role_perms(role)),
    }


def update_role(
    request: HttpRequest,
    actor: Any,
    role: Role,
    data: dict[str, Any],
    labels: list[str] | None,
    reason: str,
) -> Role:
    perms = permissions_from_labels(labels) if labels is not None else None
    with transaction.atomic():
        role = Role.objects.select_for_update().select_related("group").get(pk=role.pk)
        new_perms = frozenset(labels) if labels is not None else None
        rules.check_role_change(fresh_authz(actor), role, new_perms)
        if role.system_role and "code" in data and data["code"] != role.code:
            raise Denied("system_role", "El código de un rol del sistema no cambia.")
        if role.system_role and "name" in data and data["name"] != role.group.name:
            raise Denied("system_role", "El nombre de un rol del sistema no cambia.")
        before = role_snapshot(role)
        for field in ("code", "description", "is_active"):
            if field in data:
                setattr(role, field, data[field])
        if "name" in data:
            role.group.name = data["name"]
            role.group.save(update_fields=["name"])
        role.updated_by = actor
        role.save()
        if perms is not None:
            role.group.permissions.set(perms)
        after = role_snapshot(role)
        changes = diff(before, after)
        if changes:
            action = A.ROLE_PERMISSIONS_CHANGED if "permissions" in changes else A.ROLE_UPDATED
            record(
                request,
                action,
                actor=actor,
                entity_type="role",
                entity_id=role.pk,
                reason=reason,
                changes=changes,
            )
    return role


def delete_role(request: HttpRequest, actor: Any, role: Role, reason: str) -> None:
    with transaction.atomic():
        role = Role.objects.select_for_update().select_related("group").get(pk=role.pk)
        if role.system_role:
            raise Denied("system_role", "Los roles del sistema no se eliminan; desactívalos.")
        rules.check_role_change(fresh_authz(actor), role, None)
        if RoleAssignment.objects.filter(role=role).exists():
            raise Denied(
                "in_use", "El rol tiene asignaciones (vigentes o históricas); desactívalo."
            )
        before = role_snapshot(role)
        group = role.group
        role_id = role.pk
        role.delete()
        group.delete()
        record(
            request,
            A.ROLE_DELETED,
            actor=actor,
            entity_type="role",
            entity_id=role_id,
            reason=reason,
            changes=diff(before, {}),
        )
