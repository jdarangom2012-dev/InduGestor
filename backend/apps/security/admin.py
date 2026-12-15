"""Administración de Django en solo lectura: la gestión se hace por la API, que valida y audita."""

from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from .models import Role, RoleAssignment, UserSession


class ReadOnlyAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


@admin.register(Role)
class RoleAdmin(ReadOnlyAdmin):
    list_display = ("code", "group", "system_role", "is_active")
    search_fields = ("code", "group__name")


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(ReadOnlyAdmin):
    list_display = (
        "user",
        "role",
        "scope_type",
        "company",
        "plant",
        "valid_from",
        "valid_until",
        "status",
    )
    list_filter = ("status", "scope_type")
    search_fields = ("user__username", "role__code")


@admin.register(UserSession)
class UserSessionAdmin(ReadOnlyAdmin):
    list_display = ("user", "created_at", "last_seen_at", "ip_address", "revoked_at")
    exclude = ("key_hash",)
    search_fields = ("user__username",)
