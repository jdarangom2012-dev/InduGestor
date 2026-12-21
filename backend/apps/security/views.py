"""API de seguridad: usuarios, roles, asignaciones, sesiones y perfil propio.

- Autenticación por sesión (401 sin sesión), CSRF en escrituras, paginación del servidor y
  filtros de lista blanca.
- Un objeto fuera del alcance visible responde 404; uno visible sin permiso, 403 auditado.
- Todas las reglas viven en ``authz``; las operaciones, en ``services`` (transaccionales).
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from django.db.models import Count, Prefetch, Q, QuerySet
from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import diff, record
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination

from . import authz as rules
from . import services, sessions
from .authz import Authorization, Denied
from .models import Role, RoleAssignment, UserSession
from .serializers import (
    AdminUserSerializer,
    AssignmentRoleSerializer,
    AssignmentSerializer,
    AssignmentUpdateSerializer,
    BlockSerializer,
    NewAssignmentSerializer,
    PermissionSerializer,
    ProfileSerializer,
    ReasonSerializer,
    RevokeSessionsSerializer,
    RoleSerializer,
    RoleWriteSerializer,
    SessionSerializer,
    UserCreateSerializer,
    UserUpdateSerializer,
)

TRUE_VALUES = {"true", "1", "yes", "si", "sí"}
FALSE_VALUES = {"false", "0", "no"}


def parse_uuid(name: str, value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationError({name: ["Identificador no válido."]}) from None


def parse_bool(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in TRUE_VALUES:
        return True
    if lowered in FALSE_VALUES:
        return False
    raise ValidationError({name: ["Usa true o false."]})


def parse_choice(name: str, value: str, choices: Any) -> str:
    allowed = {str(c) for c in choices}
    if value not in allowed:
        raise ValidationError({name: [f"Valor no permitido. Usa: {', '.join(sorted(allowed))}."]})
    return value


def ordering_from(value: str, allowed: dict[str, str], default: list[str]) -> list[str]:
    if not value:
        return default
    result = []
    for raw in value.split(","):
        item = raw.strip()
        key = item.removeprefix("-")
        if key not in allowed:
            names = ", ".join(sorted(allowed))
            raise ValidationError({"ordering": [f"Orden no permitido: {key}. Usa: {names}."]})
        result.append(("-" if item.startswith("-") else "") + allowed[key])
    return result


class SecurityDenied(PermissionDenied):
    def __init__(self, denied: Denied, action: str, **context: Any) -> None:
        super().__init__(denied.message)
        self.denied = denied
        self.action = action
        self.context = context


class SecurityAPIView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    # Permiso necesario en algún alcance para usar la vista.
    required_perm: ClassVar[str | None] = None

    @property
    def authz(self) -> Authorization:
        return Authorization.for_user(self.request.user)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if self.required_perm and not self.authz.has_perm(self.required_perm):
            raise PermissionDenied()

    def paginate(self, queryset: Any, serializer: Any, **context: Any) -> Response:
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, self.request, view=self)
        data = serializer(page, many=True, context=self.serializer_context(**context)).data
        return paginator.get_paginated_response(data)

    def serializer_context(self, **extra: Any) -> dict[str, Any]:
        return {"request": self.request, "authz": self.authz, "now": timezone.now(), **extra}

    def run(self, action: str, operation: Any, **audit_context: Any) -> Any:
        """Ejecuta una operación de ``services``; un rechazo se audita y responde 403."""
        try:
            return operation()
        except Denied as denied:
            raise SecurityDenied(denied, action, **audit_context) from None

    def handle_exception(self, exc: Exception) -> Response:
        if isinstance(exc, SecurityDenied):
            # Fuera de la transacción de la operación: el registro no se revierte.
            record(
                self.request._request,
                exc.action,
                actor=self.request.user,
                outcome=AuditEvent.Outcome.DENIED,
                reason_code=exc.denied.code,
                **exc.context,
            )
        elif (
            isinstance(exc, PermissionDenied)
            and self.request.method not in ("GET", "HEAD", "OPTIONS")
            and self.request.user.is_authenticated
        ):
            record(
                self.request._request,
                getattr(self, "denied_action", AuditEvent.Action.USER_UPDATED),
                actor=self.request.user,
                outcome=AuditEvent.Outcome.DENIED,
                reason_code="no_permission",
                path=self.request.path,
            )
        return super().handle_exception(exc)


# --- Usuarios -------------------------------------------------------------------------------------


class UserQuerysetMixin(SecurityAPIView):
    required_perm = rules.PERM_MANAGE_USERS

    def visible_users(self) -> QuerySet[User]:
        authz = self.authz
        queryset = User.objects.all()
        if not authz.is_superuser:
            # Quien puede revocar sesiones también ve a esos usuarios (pantalla de sesiones).
            queryset = queryset.filter(
                rules.users_in_scope_q(authz, rules.PERM_MANAGE_USERS)
                | rules.users_in_scope_q(authz, rules.PERM_REVOKE_SESSIONS)
            )
        return queryset.select_related("invited_by", "blocked_by").prefetch_related(
            Prefetch(
                "role_assignments",
                queryset=RoleAssignment.objects.filter(status="active").select_related(
                    "role__group"
                ),
                to_attr="active_assignments",
            )
        )

    def get_user(self, public_id: str) -> User:
        user = self.visible_users().filter(public_id=parse_uuid("id", public_id)).first()
        if user is None:
            raise Http404
        return user


class UserListView(UserQuerysetMixin):
    denied_action = AuditEvent.Action.USER_INVITED
    ordering_fields: ClassVar[dict[str, str]] = {
        "username": "username",
        "email": "email",
        "name": "full_name",
        "status": "status",
        "last_login": "last_login",
        "invited_at": "invited_at",
        "created_at": "date_joined",
    }

    def get(self, request: Request) -> Response:
        params = request.query_params
        queryset = self.visible_users()
        term = params.get("search", "").strip()
        if term:
            queryset = queryset.filter(
                Q(username__icontains=term)
                | Q(email__icontains=term)
                | Q(full_name__icontains=term)
                | Q(first_name__icontains=term)
                | Q(last_name__icontains=term)
            )
        if params.get("status"):
            queryset = queryset.filter(
                status=parse_choice("status", params["status"], User.Status.values)
            )
        assignment_filter = Q(role_assignments__status="active")
        filtered = False
        if params.get("role"):
            assignment_filter &= Q(role_assignments__role_id=parse_uuid("role", params["role"]))
            filtered = True
        if params.get("company"):
            assignment_filter &= Q(
                role_assignments__company_id=parse_uuid("company", params["company"])
            )
            filtered = True
        if params.get("plant"):
            assignment_filter &= Q(role_assignments__plant_id=parse_uuid("plant", params["plant"]))
            filtered = True
        if filtered:
            queryset = queryset.filter(assignment_filter).distinct()
        order = ordering_from(params.get("ordering", ""), self.ordering_fields, ["username"])
        return self.paginate(queryset.order_by(*order, "pk"), AdminUserSerializer)

    def post(self, request: Request) -> Response:
        data = UserCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        assignments = values.pop("assignments")
        first = assignments[0]
        user = self.run(
            AuditEvent.Action.USER_INVITED,
            lambda: services.invite_user(request._request, request.user, values, assignments),
            entity_type="user",
            username=values["username"],
            company_id=first["company_id"],
            plant_id=first["plant_id"],
        )
        user = self.visible_users().get(pk=user.pk) if not self.authz.is_superuser else user
        return Response(
            AdminUserSerializer(user, context=self.serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class UserDetailView(UserQuerysetMixin):
    denied_action = AuditEvent.Action.USER_UPDATED

    def get(self, request: Request, public_id: str) -> Response:
        user = self.get_user(public_id)
        return Response(AdminUserSerializer(user, context=self.serializer_context()).data)

    def patch(self, request: Request, public_id: str) -> Response:
        user = self.get_user(public_id)
        data = UserUpdateSerializer(data=request.data, partial=True, context={"target": user})
        data.is_valid(raise_exception=True)
        self.run(
            AuditEvent.Action.USER_UPDATED,
            lambda: services.update_user(request._request, request.user, user, data.validated_data),
            entity_type="user",
            entity_id=user.public_id,
        )
        return Response(
            AdminUserSerializer(self.get_user(public_id), context=self.serializer_context()).data
        )


class UserActionView(UserQuerysetMixin):
    """Bloquear, desbloquear y reenviar invitación."""

    action: ClassVar[str] = ""

    def post(self, request: Request, public_id: str) -> Response:
        user = self.get_user(public_id)
        audit = {"entity_type": "user", "entity_id": user.public_id}
        if self.action == "block":
            data = BlockSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            reason = data.validated_data["reason"]
            self.run(
                AuditEvent.Action.USER_BLOCKED,
                lambda: services.block_user(request._request, request.user, user, reason=reason),
                **audit,
            )
        elif self.action == "unblock":
            data = ReasonSerializer(data=request.data)
            data.is_valid(raise_exception=True)
            reason = data.validated_data["reason"]
            self.run(
                AuditEvent.Action.USER_UNBLOCKED,
                lambda: services.unblock_user(request._request, request.user, user, reason=reason),
                **audit,
            )
        else:
            self.run(
                AuditEvent.Action.USER_INVITED,
                lambda: services.resend_invitation(request._request, request.user, user),
                **audit,
            )
        return Response(
            AdminUserSerializer(self.get_user(public_id), context=self.serializer_context()).data
        )


class UserSessionsView(UserQuerysetMixin):
    required_perm = rules.PERM_REVOKE_SESSIONS

    def get(self, request: Request, public_id: str) -> Response:
        user = self.get_user(public_id)
        rows = UserSession.objects.filter(user=user).select_related("user", "revoked_by")
        if request.query_params.get("active"):
            if parse_bool("active", request.query_params["active"]):
                rows = rows.filter(pk__in=sessions.active_sessions(user).values("pk"))
            else:
                rows = rows.exclude(pk__in=sessions.active_sessions(user).values("pk"))
        return self.paginate(rows.order_by("-last_seen_at", "id"), SessionSerializer)

    def post(self, request: Request, public_id: str) -> Response:
        user = self.get_user(public_id)
        data = RevokeSessionsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        count = self.run(
            AuditEvent.Action.SESSION_REVOKED,
            lambda: services.admin_revoke_sessions(
                request._request,
                request.user,
                user,
                reason=data.validated_data["reason"],
                session_id=data.validated_data.get("session"),
            ),
            entity_type="user",
            entity_id=user.public_id,
        )
        return Response({"revoked": count})


# --- Roles y permisos -----------------------------------------------------------------------------


class PermissionCatalogView(SecurityAPIView):
    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        authz = self.authz
        if not (authz.has_perm(rules.PERM_MANAGE_ROLES) or authz.has_perm(rules.PERM_MANAGE_USERS)):
            raise PermissionDenied()

    def get(self, request: Request) -> Response:
        from django.contrib.auth.models import Permission

        perms = (
            Permission.objects.filter(content_type__app_label__in=rules.ASSIGNABLE_APPS)
            .select_related("content_type")
            .order_by("content_type__app_label", "codename")
        )
        return Response({"results": PermissionSerializer(perms, many=True).data})


class RoleQuerysetMixin(SecurityAPIView):
    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        authz = self.authz
        # Administrar usuarios exige elegir roles; administrar roles, verlos y cambiarlos.
        if not (authz.has_perm(rules.PERM_MANAGE_ROLES) or authz.has_perm(rules.PERM_MANAGE_USERS)):
            raise PermissionDenied()

    def roles(self) -> QuerySet[Role]:
        return (
            Role.objects.select_related("group")
            .prefetch_related("group__permissions__content_type")
            .annotate(
                assignments_count=Count("assignments", filter=Q(assignments__status="active"))
            )
        )

    def get_role(self, pk: str) -> Role:
        role = self.roles().filter(pk=parse_uuid("id", pk)).first()
        if role is None:
            raise Http404
        return role


class RoleListView(RoleQuerysetMixin):
    denied_action = AuditEvent.Action.ROLE_CREATED
    ordering_fields: ClassVar[dict[str, str]] = {
        "code": "code",
        "name": "group__name",
        "is_active": "is_active",
        "created_at": "created_at",
    }

    def get(self, request: Request) -> Response:
        params = request.query_params
        queryset = self.roles()
        term = params.get("search", "").strip()
        if term:
            queryset = queryset.filter(
                Q(code__icontains=term)
                | Q(group__name__icontains=term)
                | Q(description__icontains=term)
            )
        if params.get("is_active"):
            queryset = queryset.filter(is_active=parse_bool("is_active", params["is_active"]))
        if params.get("system_role"):
            queryset = queryset.filter(system_role=parse_bool("system_role", params["system_role"]))
        order = ordering_from(params.get("ordering", ""), self.ordering_fields, ["group__name"])
        return self.paginate(queryset.order_by(*order, "id"), RoleSerializer)

    def post(self, request: Request) -> Response:
        if not self.authz.has_perm(rules.PERM_MANAGE_ROLES):
            raise PermissionDenied()
        data = RoleWriteSerializer(data=request.data, context={})
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        labels = values.pop("permissions", [])
        try:
            services.permissions_from_labels(labels)
        except ValueError as error:
            raise ValidationError({"permissions": [f"Permisos desconocidos: {error.args[0]}"]})
        role = self.run(
            AuditEvent.Action.ROLE_CREATED,
            lambda: services.create_role(request._request, request.user, values, labels),
            entity_type="role",
        )
        return Response(
            RoleSerializer(self.get_role(str(role.pk)), context=self.serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class RoleDetailView(RoleQuerysetMixin):
    denied_action = AuditEvent.Action.ROLE_UPDATED

    def get(self, request: Request, pk: str) -> Response:
        return Response(RoleSerializer(self.get_role(pk), context=self.serializer_context()).data)

    def patch(self, request: Request, pk: str) -> Response:
        role = self.get_role(pk)
        if not self.authz.has_perm(rules.PERM_MANAGE_ROLES):
            raise PermissionDenied()
        data = RoleWriteSerializer(data=request.data, partial=True, context={"role": role})
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        labels = values.pop("permissions", None)
        reason = values.pop("reason", "")
        if labels is not None:
            try:
                services.permissions_from_labels(labels)
            except ValueError as error:
                raise ValidationError({"permissions": [f"Permisos desconocidos: {error.args[0]}"]})
        action = (
            AuditEvent.Action.ROLE_PERMISSIONS_CHANGED
            if labels is not None
            else AuditEvent.Action.ROLE_UPDATED
        )
        self.run(
            action,
            lambda: services.update_role(
                request._request, request.user, role, values, labels, reason
            ),
            entity_type="role",
            entity_id=role.pk,
        )
        return Response(RoleSerializer(self.get_role(pk), context=self.serializer_context()).data)

    def delete(self, request: Request, pk: str) -> Response:
        role = self.get_role(pk)
        if not self.authz.has_perm(rules.PERM_MANAGE_ROLES):
            raise PermissionDenied()
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        self.run(
            AuditEvent.Action.ROLE_DELETED,
            lambda: services.delete_role(
                request._request, request.user, role, data.validated_data["reason"]
            ),
            entity_type="role",
            entity_id=role.pk,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Asignaciones ---------------------------------------------------------------------------------


class AssignmentQuerysetMixin(SecurityAPIView):
    required_perm = rules.PERM_MANAGE_USERS

    def visible(self) -> QuerySet[RoleAssignment]:
        authz = self.authz
        queryset = RoleAssignment.objects.select_related(
            "user", "role__group", "company", "plant", "created_by", "revoked_by"
        )
        if not authz.is_superuser:
            queryset = queryset.filter(
                authz.scope_q(
                    rules.PERM_MANAGE_USERS, company_path="company_id", plant_path="plant_id"
                )
            )
        return queryset

    def get_assignment(self, pk: str) -> RoleAssignment:
        row = self.visible().filter(pk=parse_uuid("id", pk)).first()
        if row is None:
            raise Http404
        return row


class AssignmentListView(AssignmentQuerysetMixin):
    denied_action = AuditEvent.Action.ASSIGNMENT_CREATED
    ordering_fields: ClassVar[dict[str, str]] = {
        "created_at": "created_at",
        "valid_from": "valid_from",
        "valid_until": "valid_until",
        "user": "user__username",
        "role": "role__group__name",
        "status": "status",
    }

    def get(self, request: Request) -> Response:
        params = request.query_params
        queryset = self.visible()
        if params.get("user"):
            queryset = queryset.filter(user__public_id=parse_uuid("user", params["user"]))
        if params.get("role"):
            queryset = queryset.filter(role_id=parse_uuid("role", params["role"]))
        if params.get("company"):
            queryset = queryset.filter(company_id=parse_uuid("company", params["company"]))
        if params.get("plant"):
            queryset = queryset.filter(plant_id=parse_uuid("plant", params["plant"]))
        if params.get("scope_type"):
            queryset = queryset.filter(
                scope_type=parse_choice(
                    "scope_type", params["scope_type"], RoleAssignment.ScopeType.values
                )
            )
        if params.get("status"):
            queryset = queryset.filter(
                status=parse_choice("status", params["status"], RoleAssignment.Status.values)
            )
        if params.get("effective"):
            now = timezone.now()
            effective = Q(
                status="active", role__is_active=True, user__status="active", valid_from__lte=now
            ) & (Q(valid_until__isnull=True) | Q(valid_until__gt=now))
            if parse_bool("effective", params["effective"]):
                queryset = queryset.filter(effective)
            else:
                queryset = queryset.exclude(effective)
        term = params.get("search", "").strip()
        if term:
            queryset = queryset.filter(
                Q(user__username__icontains=term)
                | Q(user__full_name__icontains=term)
                | Q(role__group__name__icontains=term)
            )
        order = ordering_from(params.get("ordering", ""), self.ordering_fields, ["-created_at"])
        return self.paginate(queryset.order_by(*order, "id"), AssignmentSerializer)

    def post(self, request: Request) -> Response:
        data = NewAssignmentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        target = (
            User.objects.filter(public_id=request.data.get("user")).first()
            if isinstance(request.data, dict)
            else None
        )
        if target is None:
            raise ValidationError({"user": ["El usuario no existe."]})
        visible = UserQuerysetMixin.visible_users(self).filter(pk=target.pk).exists()
        if not visible and not self.authz.is_superuser:
            # Asignar a alguien sin alcance visible: se trata como inexistente.
            raise ValidationError({"user": ["El usuario no existe."]})
        row = self.run(
            AuditEvent.Action.ASSIGNMENT_CREATED,
            lambda: services.create_assignment(
                request._request,
                request.user,
                target,
                values["role"],
                company_id=values["company_id"],
                plant_id=values["plant_id"],
                valid_from=values["valid_from"],
                valid_until=values["valid_until"],
            ),
            entity_type="role_assignment",
            company_id=values["company_id"],
            plant_id=values["plant_id"],
            user=str(target.public_id),
            role=values["role"].code,
        )
        return Response(
            AssignmentSerializer(
                self.get_assignment(str(row.pk)), context=self.serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )


class AssignmentDetailView(AssignmentQuerysetMixin):
    denied_action = AuditEvent.Action.ASSIGNMENT_UPDATED

    def get(self, request: Request, pk: str) -> Response:
        return Response(
            AssignmentSerializer(self.get_assignment(pk), context=self.serializer_context()).data
        )

    def patch(self, request: Request, pk: str) -> Response:
        row = self.get_assignment(pk)
        data = AssignmentUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        valid_until = data.validated_data["valid_until"]
        if valid_until is not None and valid_until <= row.valid_from:
            raise ValidationError(
                {"valid_until": ["La vigencia debe terminar después de empezar."]}
            )
        self.run(
            AuditEvent.Action.ASSIGNMENT_UPDATED,
            lambda: services.update_assignment(
                request._request, request.user, row, valid_until=valid_until
            ),
            entity_type="role_assignment",
            entity_id=row.pk,
            company_id=row.company_id,
            plant_id=row.plant_id,
        )
        return Response(
            AssignmentSerializer(self.get_assignment(pk), context=self.serializer_context()).data
        )


class AssignmentRevokeView(AssignmentQuerysetMixin):
    denied_action = AuditEvent.Action.ASSIGNMENT_REVOKED

    def post(self, request: Request, pk: str) -> Response:
        row = self.get_assignment(pk)
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        self.run(
            AuditEvent.Action.ASSIGNMENT_REVOKED,
            lambda: services.revoke_assignment(
                request._request, request.user, row, reason=data.validated_data["reason"]
            ),
            entity_type="role_assignment",
            entity_id=row.pk,
            company_id=row.company_id,
            plant_id=row.plant_id,
        )
        return Response(
            AssignmentSerializer(self.get_assignment(pk), context=self.serializer_context()).data
        )


class AssignmentRoleView(AssignmentQuerysetMixin):
    denied_action = AuditEvent.Action.ASSIGNMENT_UPDATED

    def post(self, request: Request, pk: str) -> Response:
        row = self.get_assignment(pk)
        data = AssignmentRoleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        role = data.validated_data["role"]
        new = self.run(
            AuditEvent.Action.ASSIGNMENT_UPDATED,
            lambda: services.change_assignment_role(
                request._request, request.user, row, role, reason=data.validated_data["reason"]
            ),
            entity_type="role_assignment",
            entity_id=row.pk,
            company_id=row.company_id,
            plant_id=row.plant_id,
            change="role",
            role=role.code,
        )
        return Response(
            AssignmentSerializer(
                self.get_assignment(str(new.pk)), context=self.serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )


# --- Sesiones (administración) --------------------------------------------------------------------


class AdminSessionListView(UserQuerysetMixin):
    required_perm = rules.PERM_REVOKE_SESSIONS
    denied_action = AuditEvent.Action.SESSION_REVOKED

    def get(self, request: Request) -> Response:
        params = request.query_params
        users = self.visible_users().filter(
            rules.users_in_scope_q(self.authz, rules.PERM_REVOKE_SESSIONS)
        )
        rows = UserSession.objects.filter(user__in=users.values("pk")).select_related(
            "user", "revoked_by"
        )
        if params.get("user"):
            rows = rows.filter(user__public_id=parse_uuid("user", params["user"]))
        if params.get("active"):
            from datetime import timedelta

            from django.conf import settings

            cutoff = timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)
            active = Q(revoked_at__isnull=True, last_seen_at__gt=cutoff)
            rows = (
                rows.filter(active)
                if parse_bool("active", params["active"])
                else rows.exclude(active)
            )
        term = params.get("search", "").strip()
        if term:
            rows = rows.filter(
                Q(user__username__icontains=term) | Q(user__full_name__icontains=term)
            )
        return self.paginate(rows.order_by("-last_seen_at", "id"), SessionSerializer)


class AdminSessionRevokeView(UserQuerysetMixin):
    required_perm = rules.PERM_REVOKE_SESSIONS
    denied_action = AuditEvent.Action.SESSION_REVOKED

    def post(self, request: Request, pk: str) -> Response:
        row = UserSession.objects.select_related("user").filter(pk=parse_uuid("id", pk)).first()
        if row is None or not self.visible_users().filter(pk=row.user_id).exists():
            raise Http404
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        count = self.run(
            AuditEvent.Action.SESSION_REVOKED,
            lambda: services.admin_revoke_sessions(
                request._request,
                request.user,
                row.user,
                reason=data.validated_data["reason"],
                session_id=row.pk,
            ),
            entity_type="user",
            entity_id=row.user.public_id,
        )
        return Response({"revoked": count})


# --- Perfil y sesiones propias --------------------------------------------------------------------


def me_payload(request: Request) -> dict[str, Any]:
    from apps.accounts.serializers import UserSerializer

    return UserSerializer(request.user).data  # type: ignore[return-value]


class MeView(SecurityAPIView):
    def get(self, request: Request) -> Response:
        return Response(me_payload(request))

    def patch(self, request: Request) -> Response:
        data = ProfileSerializer(data=request.data, partial=True)
        if not data.is_valid():
            record(
                request._request,
                AuditEvent.Action.PROFILE_UPDATED,
                actor=request.user,
                outcome=AuditEvent.Outcome.FAILURE,
                fields=sorted(data.errors),
            )
            raise ValidationError(data.errors)
        user: User = request.user  # type: ignore[assignment]
        before = services.user_snapshot(user)
        for field, value in data.validated_data.items():
            setattr(user, field, value)
        user.save()
        changes = diff(before, services.user_snapshot(user))
        if changes:
            record(
                request._request,
                AuditEvent.Action.PROFILE_UPDATED,
                actor=user,
                entity_type="user",
                entity_id=user.public_id,
                changes=changes,
            )
        return Response(me_payload(request))


class MySessionsView(SecurityAPIView):
    def get(self, request: Request) -> Response:
        current = sessions.current_session(request._request)
        rows = UserSession.objects.filter(user=request.user).select_related("user", "revoked_by")
        if request.query_params.get("active"):
            active_ids = sessions.active_sessions(request.user).values("pk")
            if parse_bool("active", request.query_params["active"]):
                rows = rows.filter(pk__in=active_ids)
            else:
                rows = rows.exclude(pk__in=active_ids)
        return self.paginate(
            rows.order_by("-last_seen_at", "id"),
            SessionSerializer,
            current_id=current.id if current else None,
        )


class MySessionDetailView(SecurityAPIView):
    """Cerrar una sesión propia (la actual equivale a cerrar sesión)."""

    def delete(self, request: Request, pk: str) -> Response:
        row = UserSession.objects.filter(pk=parse_uuid("id", pk), user=request.user).first()
        if row is None:
            raise Http404
        current = sessions.current_session(request._request)
        sessions.revoke(
            UserSession.objects.filter(pk=row.pk),
            actor=request.user,
            reason="Cerrada por el usuario",
        )
        record(
            request._request,
            AuditEvent.Action.SESSION_REVOKED,
            actor=request.user,
            entity_type="user",
            entity_id=request.user.public_id,  # type: ignore[union-attr]
            session=str(row.pk),
            own=True,
        )
        if current is not None and current.pk == row.pk:
            from django.contrib.auth import logout

            logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyOtherSessionsRevokeView(SecurityAPIView):
    def post(self, request: Request) -> Response:
        current = sessions.current_session(request._request)
        count = sessions.revoke_all(
            request.user,
            actor=request.user,
            reason="Cerradas por el usuario (otras sesiones)",
            except_id=current.pk if current else None,
        )
        record(
            request._request,
            AuditEvent.Action.SESSION_REVOKED,
            actor=request.user,
            entity_type="user",
            entity_id=request.user.public_id,  # type: ignore[union-attr]
            session="others",
            sessions_revoked=count,
            own=True,
        )
        return Response({"revoked": count})
