"""Serializadores de la API de seguridad. Nunca exponen el PK entero del usuario."""

from __future__ import annotations

from typing import Any

from django.contrib.auth.models import Permission
from rest_framework import serializers

from apps.accounts.models import User, normalize_email, normalize_login
from apps.organization.models import Company, Plant

from . import authz as rules
from .models import Role, RoleAssignment, UserSession

REASON_MAX = 500


def reason_field() -> serializers.CharField:
    return serializers.CharField(max_length=REASON_MAX, trim_whitespace=True, allow_blank=False)


class ReasonSerializer(serializers.Serializer[None]):
    reason = reason_field()


class UserRefSerializer(serializers.Serializer[None]):
    """Referencia mínima a un usuario (actor, invitado por…)."""

    id = serializers.UUIDField(source="public_id")
    username = serializers.CharField()
    display_name = serializers.CharField()


def user_ref(user: User | None) -> dict[str, Any] | None:
    return UserRefSerializer(user).data if user is not None else None  # type: ignore[return-value]


class ScopeRefMixin:
    @staticmethod
    def scope_label(row: RoleAssignment) -> str:
        if row.plant_id:
            return f"{row.company.trade_name} · {row.plant.name}"  # type: ignore[union-attr]
        return f"{row.company.trade_name} (toda la empresa)"


class AssignmentSerializer(serializers.ModelSerializer[RoleAssignment], ScopeRefMixin):
    user = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    company = serializers.UUIDField(source="company_id")
    company_name = serializers.CharField(source="company.trade_name")
    plant = serializers.UUIDField(source="plant_id", allow_null=True)
    plant_name = serializers.SerializerMethodField()
    scope_label = serializers.SerializerMethodField()
    effective = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    revoked_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = RoleAssignment
        fields = [
            "id",
            "user",
            "role",
            "scope_type",
            "company",
            "company_name",
            "plant",
            "plant_name",
            "scope_label",
            "valid_from",
            "valid_until",
            "status",
            "effective",
            "revoked_at",
            "revoked_by",
            "revoke_reason",
            "created_at",
            "created_by",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = fields

    def get_capabilities(self, row: RoleAssignment) -> dict[str, bool]:
        """Sin consultas por fila: el rol nuevo se valida al cambiarlo."""
        open_row = row.status == RoleAssignment.Status.ACTIVE and (
            row.valid_until is None or row.valid_until > self.context["now"]
        )
        return {
            "change_role": open_row
            and rules.can(rules.check_role_replacement, self.context["authz"], row)
        }

    def get_user(self, row: RoleAssignment) -> Any:
        return user_ref(row.user)

    def get_role(self, row: RoleAssignment) -> dict[str, Any]:
        return {"id": str(row.role_id), "code": row.role.code, "name": row.role.group.name}

    def get_plant_name(self, row: RoleAssignment) -> str | None:
        return row.plant.name if row.plant_id else None  # type: ignore[union-attr]

    def get_scope_label(self, row: RoleAssignment) -> str:
        return self.scope_label(row)

    def get_effective(self, row: RoleAssignment) -> bool:
        now = self.context.get("now")
        return bool(
            row.status == RoleAssignment.Status.ACTIVE
            and row.role.is_active
            and row.user.status == User.Status.ACTIVE
            and row.valid_from <= now
            and (row.valid_until is None or row.valid_until > now)
        )

    def get_created_by(self, row: RoleAssignment) -> Any:
        return user_ref(row.created_by)

    def get_revoked_by(self, row: RoleAssignment) -> Any:
        return user_ref(row.revoked_by)


class AssignmentInputSerializer(serializers.Serializer[None]):
    """Rol con alcance y vigencia. Con ``plant`` el alcance es la planta; sin ella, la empresa."""

    role = serializers.UUIDField()
    company = serializers.UUIDField(required=False, allow_null=True)
    plant = serializers.UUIDField(required=False, allow_null=True)
    valid_from = serializers.DateTimeField(required=False, allow_null=True)
    valid_until = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        role = Role.objects.select_related("group").filter(pk=data["role"]).first()
        if role is None:
            raise serializers.ValidationError({"role": ["El rol no existe."]})
        plant = None
        if data.get("plant"):
            plant = Plant.objects.filter(pk=data["plant"]).first()
            if plant is None:
                raise serializers.ValidationError({"plant": ["La planta no existe."]})
            if data.get("company") and data["company"] != plant.company_id:
                raise serializers.ValidationError(
                    {"plant": ["La planta no pertenece a la empresa indicada."]}
                )
            company_id = plant.company_id
        elif data.get("company"):
            if not Company.objects.filter(pk=data["company"]).exists():
                raise serializers.ValidationError({"company": ["La empresa no existe."]})
            company_id = data["company"]
        else:
            raise serializers.ValidationError(
                {"company": ["Indica la empresa (alcance corporativo) o la planta."]}
            )
        valid_from, valid_until = data.get("valid_from"), data.get("valid_until")
        if valid_from and valid_until and valid_until <= valid_from:
            raise serializers.ValidationError(
                {"valid_until": ["La vigencia debe terminar después de empezar."]}
            )
        return {
            "role": role,
            "company_id": company_id,
            "plant_id": plant.pk if plant else None,
            "valid_from": valid_from,
            "valid_until": valid_until,
        }


class NewAssignmentSerializer(AssignmentInputSerializer):
    user = serializers.UUIDField()


class AssignmentRoleSerializer(ReasonSerializer):
    role = serializers.UUIDField()

    def validate_role(self, value: Any) -> Role:
        role = Role.objects.select_related("group").filter(pk=value).first()
        if role is None:
            raise serializers.ValidationError("El rol no existe.")
        return role


class AssignmentUpdateSerializer(serializers.Serializer[None]):
    valid_until = serializers.DateTimeField(allow_null=True)


class AdminUserSerializer(serializers.ModelSerializer[User]):
    id = serializers.UUIDField(source="public_id", read_only=True)
    display_name = serializers.CharField(read_only=True)
    roles = serializers.SerializerMethodField()
    invited_by = serializers.SerializerMethodField()
    blocked_by = serializers.SerializerMethodField()
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "display_name",
            "preferred_language",
            "timezone",
            "status",
            "roles",
            "invited_at",
            "invited_by",
            "activated_at",
            "blocked_at",
            "blocked_by",
            "block_reason",
            "last_login",
            "date_joined",
            "capabilities",
        ]
        read_only_fields = fields

    def get_roles(self, user: User) -> list[str]:
        rows = getattr(user, "active_assignments", None)
        if rows is None:
            rows = user.role_assignments.filter(status="active").select_related("role__group")
        return sorted({row.role.group.name for row in rows})

    def get_invited_by(self, user: User) -> Any:
        return user_ref(user.invited_by)

    def get_blocked_by(self, user: User) -> Any:
        return user_ref(user.blocked_by)

    def get_capabilities(self, user: User) -> dict[str, bool]:
        authz = self.context["authz"]
        manage = rules.can(rules.check_manage_user, authz, user)
        return {
            "change": manage,
            "block": manage and user.status != User.Status.BLOCKED,
            "unblock": manage and user.status == User.Status.BLOCKED,
            "resend_invitation": manage and user.status == User.Status.INVITED,
            "revoke_sessions": rules.can(rules.check_revoke_sessions, authz, user),
        }


class UserCreateSerializer(serializers.Serializer[None]):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    preferred_language = serializers.ChoiceField(
        choices=User.Language.choices, required=False, default=User.Language.SPANISH
    )
    timezone = serializers.CharField(max_length=64, required=False, default="America/Bogota")
    assignments = AssignmentInputSerializer(many=True)

    def validate_username(self, value: str) -> str:
        value = normalize_login(value)
        from django.contrib.auth.validators import UnicodeUsernameValidator

        try:
            UnicodeUsernameValidator()(value)
        except Exception as error:  # noqa: BLE001
            raise serializers.ValidationError(getattr(error, "messages", [str(error)])) from None
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Ya existe un usuario con ese nombre.")
        return value

    def validate_email(self, value: str) -> str:
        value = normalize_email(value)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Ya existe un usuario con ese correo.")
        return value

    def validate_timezone(self, value: str) -> str:
        return validate_tz(value)

    def validate_assignments(self, value: list[Any]) -> list[Any]:
        if not value:
            raise serializers.ValidationError("Indica al menos un rol con su empresa o planta.")
        return value


def validate_tz(value: str) -> str:
    from django.core.exceptions import ValidationError

    from apps.common.validators import validate_timezone

    try:
        validate_timezone(value)
    except ValidationError as error:
        raise serializers.ValidationError(error.messages) from None
    return value


class UserUpdateSerializer(serializers.Serializer[None]):
    email = serializers.EmailField(max_length=254, required=False)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    preferred_language = serializers.ChoiceField(choices=User.Language.choices, required=False)
    timezone = serializers.CharField(max_length=64, required=False)

    def validate_email(self, value: str) -> str:
        value = normalize_email(value)
        target = self.context["target"]
        if User.objects.filter(email__iexact=value).exclude(pk=target.pk).exists():
            raise serializers.ValidationError("Ya existe un usuario con ese correo.")
        return value

    def validate_timezone(self, value: str) -> str:
        return validate_tz(value)


class ProfileSerializer(serializers.Serializer[None]):
    """Campos no privilegiados que el propio usuario puede cambiar."""

    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    preferred_language = serializers.ChoiceField(choices=User.Language.choices, required=False)
    timezone = serializers.CharField(max_length=64, required=False)

    def validate_timezone(self, value: str) -> str:
        return validate_tz(value)


class BlockSerializer(ReasonSerializer):
    pass


class RevokeSessionsSerializer(ReasonSerializer):
    session = serializers.UUIDField(required=False, allow_null=True)


class SessionSerializer(serializers.ModelSerializer[UserSession]):
    user = serializers.SerializerMethodField()
    current = serializers.SerializerMethodField()
    active = serializers.SerializerMethodField()
    revoked_by = serializers.SerializerMethodField()

    class Meta:
        model = UserSession
        fields = [
            "id",
            "user",
            "created_at",
            "last_seen_at",
            "ip_address",
            "user_agent",
            "active",
            "current",
            "revoked_at",
            "revoked_by",
            "revoke_reason",
        ]
        read_only_fields = fields

    def get_user(self, row: UserSession) -> Any:
        return user_ref(row.user)

    def get_current(self, row: UserSession) -> bool:
        return bool(self.context.get("current_id") == row.id)

    def get_active(self, row: UserSession) -> bool:
        from datetime import timedelta

        from django.conf import settings

        cutoff = self.context["now"] - timedelta(seconds=settings.SESSION_COOKIE_AGE)
        return row.revoked_at is None and row.last_seen_at > cutoff

    def get_revoked_by(self, row: UserSession) -> Any:
        return user_ref(row.revoked_by)


class PermissionSerializer(serializers.Serializer[None]):
    code = serializers.SerializerMethodField()
    app = serializers.CharField(source="content_type.app_label")
    name = serializers.CharField()
    scope_level = serializers.SerializerMethodField()

    def get_code(self, perm: Permission) -> str:
        return f"{perm.content_type.app_label}.{perm.codename}"

    def get_scope_level(self, perm: Permission) -> str:
        label = self.get_code(perm)
        if label in rules.SUPERUSER_ONLY_PERMS:
            return "superuser"
        if label in rules.COMPANY_LEVEL_PERMS:
            return "company"
        return "plant"


class RoleSerializer(serializers.ModelSerializer[Role]):
    name = serializers.CharField(source="group.name", read_only=True)
    permissions = serializers.SerializerMethodField()
    assignments_count = serializers.IntegerField(read_only=True, default=0)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = [
            "id",
            "code",
            "name",
            "description",
            "system_role",
            "is_active",
            "permissions",
            "assignments_count",
            "created_at",
            "updated_at",
            "capabilities",
        ]
        read_only_fields = fields

    def get_permissions(self, role: Role) -> list[str]:
        return sorted(
            f"{p.content_type.app_label}.{p.codename}" for p in role.group.permissions.all()
        )

    def get_capabilities(self, role: Role) -> dict[str, bool]:
        authz = self.context["authz"]
        try:
            rules.check_role_change(authz, role, None)
            change = True
        except rules.Denied:
            change = False
        perms = change and (not role.system_role or authz.is_superuser)
        return {
            "change": change,
            "change_permissions": perms,
            "delete": change and not role.system_role and not getattr(role, "assignments_count", 0),
        }


class RoleWriteSerializer(serializers.Serializer[None]):
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$", required=False)
    name = serializers.CharField(max_length=150, required=False)
    description = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    permissions = serializers.ListField(
        child=serializers.CharField(max_length=200), required=False, max_length=500
    )
    reason = serializers.CharField(max_length=REASON_MAX, required=False, allow_blank=True)

    def validate_code(self, value: str) -> str:
        role = self.context.get("role")
        queryset = Role.objects.filter(code__iexact=value)
        if role is not None:
            queryset = queryset.exclude(pk=role.pk)
        if queryset.exists():
            raise serializers.ValidationError("Ya existe un rol con ese código.")
        return value

    def validate_name(self, value: str) -> str:
        from django.contrib.auth.models import Group

        value = " ".join(value.split())
        role = self.context.get("role")
        queryset = Group.objects.filter(name__iexact=value)
        if role is not None:
            queryset = queryset.exclude(pk=role.group_id)
        if queryset.exists():
            raise serializers.ValidationError("Ya existe un rol con ese nombre.")
        return value

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        role = self.context.get("role")
        if role is None:
            missing = {f: ["Este campo es requerido."] for f in ("code", "name") if f not in data}
            if missing:
                raise serializers.ValidationError(missing)
        elif "permissions" in data and not data.get("reason", "").strip():
            raise serializers.ValidationError(
                {"reason": ["Indica el motivo del cambio de permisos."]}
            )
        return data
