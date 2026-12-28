from django.contrib.auth import password_validation
from rest_framework import serializers

from .models import User


class LoginSerializer(serializers.Serializer[None]):
    username = serializers.CharField(max_length=254, trim_whitespace=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class UserSerializer(serializers.ModelSerializer[User]):
    """Usuario de la sesión. ``id`` es el ``public_id`` (UUID); el PK entero no se expone."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    display_name = serializers.CharField(read_only=True)
    initials = serializers.CharField(read_only=True)
    roles = serializers.ListField(child=serializers.CharField(), read_only=True)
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
            "initials",
            "roles",
            "preferred_language",
            "timezone",
            "status",
            "is_staff",
            "is_superuser",
            "must_change_password",
            "last_login",
            "capabilities",
        ]
        read_only_fields = fields

    def get_capabilities(self, user: User) -> dict[str, bool]:
        """Qué pantallas de seguridad mostrar. La autorización real se repite en cada vista."""
        from apps.assets.access import AssetsAccess
        from apps.catalog.access import CatalogAccess
        from apps.dashboards.access import ReportingAccess
        from apps.downtime.access import DowntimeAccess
        from apps.edge.access import EdgeAccess
        from apps.execution.access import ExecutionAccess
        from apps.imports.access import ImportsAccess
        from apps.integrations.access import IntegrationsAccess
        from apps.inventory.access import InventoryAccess
        from apps.orders.access import OrdersAccess
        from apps.quality.access import QualityAccess
        from apps.recipes.access import RecipesAccess
        from apps.release.access import ReleaseAccess
        from apps.security import authz as rules

        authz = rules.Authorization.for_user(user)
        has = authz.has_perm
        return {
            "manage_users": has(rules.PERM_MANAGE_USERS),
            "manage_roles": has(rules.PERM_MANAGE_ROLES),
            "view_audit": has(rules.PERM_VIEW_AUDIT),
            "export_audit": has(rules.PERM_EXPORT_AUDIT),
            "revoke_sessions": has(rules.PERM_REVOKE_SESSIONS),
            "view_organization": has("organization.view_company") or has("organization.view_plant"),
            # Catálogo (Sprint 03): qué secciones y acciones mostrar.
            **CatalogAccess.for_user(user).capabilities(),
            # Recursos industriales (Sprint 04).
            **AssetsAccess.for_user(user).capabilities(),
            # Recetas (Sprint 05).
            **RecipesAccess.for_user(user).capabilities(),
            # Órdenes e importación (Sprint 06).
            **OrdersAccess.for_user(user).capabilities(),
            **ImportsAccess.for_user(user).capabilities(),
            # Ejecución manual y terminal (Sprint 07).
            **ExecutionAccess.for_user(user).user_capabilities(),
            # Inventario operativo y trazabilidad (Sprint 08).
            **InventoryAccess.for_user(user).user_capabilities(),
            # Calidad en proceso y liberación (Sprint 09).
            **QualityAccess.for_user(user).user_capabilities(),
            # Paros, calendario y OEE (Sprint 10).
            **DowntimeAccess.for_user(user).user_capabilities(),
            # Sincronización edge (Sprint 14).
            **EdgeAccess.for_user(user).user_capabilities(),
            **IntegrationsAccess.for_user(user).user_capabilities(),
            # Tableros, reportes y operación (Sprint 16).
            **ReportingAccess.for_user(user).user_capabilities(),
            # Liberación, diagnóstico y piloto (Sprint 17).
            **ReleaseAccess.for_user(user).user_capabilities(),
        }


class PasswordChangeSerializer(serializers.Serializer[None]):
    current_password = serializers.CharField(trim_whitespace=False)
    new_password = serializers.CharField(trim_whitespace=False)

    def validate_current_password(self, value: str) -> str:
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("La contraseña actual no es correcta.")
        return value

    def validate_new_password(self, value: str) -> str:
        password_validation.validate_password(value, self.context["request"].user)
        return value


class PasswordResetRequestSerializer(serializers.Serializer[None]):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer[None]):
    uid = serializers.CharField(max_length=100)
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(trim_whitespace=False, max_length=128)


class InvitationAcceptSerializer(serializers.Serializer[None]):
    token = serializers.CharField(max_length=500)
    new_password = serializers.CharField(trim_whitespace=False, max_length=128)
