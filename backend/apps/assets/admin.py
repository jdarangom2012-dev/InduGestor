"""Administración (Jazzmin) de recursos industriales: solo lectura.

Los cambios se hacen desde la API para aplicar reglas, alcance, motivo y auditoría. La
referencia de perfil de los dispositivos no se muestra.
"""

from django.contrib import admin

from apps.catalog.admin import ReadOnlyCatalogAdmin

from .models import (
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentDeviceAssociation,
    EquipmentStateDefinition,
    EquipmentType,
    LogicalSignal,
    PlantConfigurationVersion,
)


@admin.register(EquipmentType)
class EquipmentTypeAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "company", "is_active")
    list_filter = ("company", "is_active")
    list_select_related = ("company",)


@admin.register(EquipmentStateDefinition)
class StateAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "category")
    list_filter = ("category",)


@admin.register(Equipment)
class EquipmentAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "plant", "equipment_type", "lifecycle_status", "criticality")
    list_filter = ("plant", "lifecycle_status", "criticality")
    list_select_related = ("plant", "equipment_type")


@admin.register(EdgeNodeDefinition)
class EdgeNodeAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "plant", "lifecycle_status")
    list_filter = ("plant", "lifecycle_status")
    list_select_related = ("plant",)


@admin.register(DeviceDefinition)
class DeviceAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "plant", "edge_node", "planned_driver", "lifecycle_status")
    list_filter = ("plant", "planned_driver", "lifecycle_status")
    list_select_related = ("plant", "edge_node")
    exclude = ("connection_profile_ref",)


@admin.register(EquipmentDeviceAssociation)
class AssociationAdmin(ReadOnlyCatalogAdmin):
    list_display = ("equipment", "device", "role", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("equipment__code", "device__code")
    list_select_related = ("equipment", "device")


@admin.register(LogicalSignal)
class SignalAdmin(ReadOnlyCatalogAdmin):
    list_display = ("code", "name", "equipment", "purpose", "data_type", "is_active")
    list_filter = ("purpose", "data_type", "is_active")
    list_select_related = ("equipment",)


@admin.register(PlantConfigurationVersion)
class VersionAdmin(ReadOnlyCatalogAdmin):
    list_display = ("plant", "version_number", "status", "published_by", "published_at")
    list_filter = ("plant", "status")
    search_fields = ("sha256",)
    list_select_related = ("plant", "published_by")
