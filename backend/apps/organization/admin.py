"""Administración (Jazzmin): maestros en solo lectura y gestión de accesos.

Los maestros se crean y modifican desde la API para aplicar reglas, alcance y auditoría.
El alcance de los usuarios se administra con asignaciones de rol (``apps.security``).
"""

from django.contrib import admin
from django.http import HttpRequest

from .models import Area, Company, Plant, ProductionLine, Shift, Site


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
