"""Administración (Jazzmin): maestros en solo lectura y gestión de accesos.

Los maestros se crean y modifican desde la API para aplicar reglas, alcance y auditoría.
Los accesos organizacionales se asignan aquí y quedan auditados.
"""

from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from apps.audit.models import AuditEvent

from .audit import audit
from .models import Area, Company, OrganizationAccess, Plant, ProductionLine, Shift, Site


class ReadOnlyMasterAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("code", "__str__", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("code",)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False


for _model in (Company, Site, Plant, Area, ProductionLine, Shift):
    admin.site.register(_model, ReadOnlyMasterAdmin)


@admin.register(OrganizationAccess)
class OrganizationAccessAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("user", "company", "plant", "created_at", "granted_by")
    list_filter = ("company",)
    search_fields = ("user__username", "user__email", "company__trade_name", "plant__name")
    autocomplete_fields = ()
    readonly_fields = ("created_at", "granted_by")

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        if not change:
            obj.granted_by = request.user
        obj.full_clean()
        super().save_model(request, obj, form, change)
        audit(
            request,
            AuditEvent.Action.ACCESS_GRANTED,
            obj.plant or obj.company,
            user=obj.user.get_username(),
            scope="plant" if obj.plant_id else "company",
        )

    def delete_model(self, request: HttpRequest, obj: Any) -> None:
        target = obj.plant or obj.company
        user = obj.user.get_username()
        super().delete_model(request, obj)
        audit(request, AuditEvent.Action.ACCESS_REVOKED, target, user=user)

    def delete_queryset(self, request: HttpRequest, queryset: Any) -> None:
        for obj in queryset:
            self.delete_model(request, obj)
