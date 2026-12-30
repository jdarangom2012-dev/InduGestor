"""Administración (Jazzmin): alta de empresas, sedes y plantas, y logo de la empresa.

Aquí se crean con los mismos serializadores, alcance y auditoría de la API, y solo por el
superusuario. Modificarlas, y todo lo demás de la estructura, se hace en la aplicación; la
excepción es el logo de la empresa (``logos.py``).
El alcance de los usuarios se administra con asignaciones de rol (``apps.security``).
"""

from typing import Any

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.html import format_html

from apps.audit.models import AuditEvent

from . import logos
from .admin_forms import (
    CompanyCreateForm,
    CompanyLogoForm,
    MasterCreateForm,
    PlantCreateForm,
    SiteCreateForm,
)
from .audit import audit, snapshot
from .models import Area, Company, Plant, ProductionLine, Shift, Site
from .scope import Scope


class ReadOnlyMasterAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("code", "__str__", "is_active", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("code",)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        visible = Scope.for_user(request.user).visible(self.model)
        return super().get_queryset(request).filter(pk__in=visible.values("pk"))

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False


class CreatableMasterAdmin(ReadOnlyMasterAdmin):
    """Maestro que el superusuario crea aquí con las reglas y la auditoría de la API; después solo se lee."""

    create_form: type[MasterCreateForm]
    add_fieldsets: Any = ()

    def has_add_permission(self, request: HttpRequest) -> bool:
        return Scope.for_user(request.user).is_global

    def get_form(
        self, request: HttpRequest, obj: Any = None, change: bool = False, **kwargs: Any
    ) -> Any:
        if obj is not None:
            return super().get_form(request, obj, change, **kwargs)
        form = super().get_form(request, obj, change, form=self.create_form, **kwargs)
        form.request = request  # La clase es nueva en cada solicitud.
        return form

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> Any:
        return self.add_fieldsets if obj is None else super().get_fieldsets(request, obj)

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        if not change:
            obj.created_by = obj.updated_by = request.user
            obj.save()
            audit(request, AuditEvent.Action.ORG_CREATED, obj, values=snapshot(obj))


@admin.register(Company)
class CompanyAdmin(CreatableMasterAdmin):
    """El superusuario crea; quien administra la empresa cambia su logo; lo demás solo se lee."""

    form = CompanyLogoForm
    create_form = CompanyCreateForm
    list_display = ("code", "trade_name", "logo_preview", "is_active", "updated_at")
    search_fields = ("code", "trade_name", "legal_name")
    readonly_fields = (
        "code",
        "trade_name",
        "legal_name",
        "tax_id",
        "country",
        "timezone",
        "is_active",
        "logo_preview",
    )
    fieldsets = (
        ("Logo", {"fields": ("logo_preview", "logo", "remove_logo")}),
        (
            "Datos de la empresa",
            {
                "fields": readonly_fields[:-1],
                "description": "Se modifican en la aplicación: Organización › Empresas.",
            },
        ),
    )

    add_fieldsets = (
        (
            "Datos de la empresa",
            {
                "fields": CompanyCreateForm.Meta.fields,
                "description": (
                    "Después de guardar, los datos se modifican en la aplicación: "
                    "Organización › Empresas."
                ),
            },
        ),
        ("Logo (opcional)", {"fields": ("logo",)}),
    )

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> Any:
        return self.readonly_fields if obj else ()

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        scope = Scope.for_user(request.user)
        if isinstance(obj, Company):
            return scope.can_manage_company(obj.pk)
        return scope.has_perm("organization.manage_company")

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> Any:
        if obj is None:
            return self.add_fieldsets
        if self.has_change_permission(request, obj):
            return self.fieldsets
        # En solo lectura Django no resuelve los campos propios del formulario.
        return (("Logo", {"fields": ("logo_preview",)}), self.fieldsets[1])

    @admin.display(description="Logo actual")
    def logo_preview(self, obj: Company) -> str:
        url = logos.logo_url(obj)
        if url is None:
            return "Sin logo"
        return format_html(
            '<img src="{}" alt="Logo de {}" class="ig-company-logo">', url, obj.trade_name
        )

    def save_model(self, request: HttpRequest, obj: Company, form: Any, change: bool) -> None:
        super().save_model(request, obj, form, change)
        if form.cleaned_data.get("logo"):
            logos.set_logo(request, obj, form.cleaned_data["logo"])
        elif form.cleaned_data.get("remove_logo"):
            logos.remove_logo(request, obj)


@admin.register(Site)
class SiteAdmin(CreatableMasterAdmin):
    create_form = SiteCreateForm
    list_display = ("code", "name", "company", "city", "is_active", "updated_at")
    list_filter = ("company", "is_active")
    list_select_related = ("company",)
    search_fields = ("code", "name", "company__code", "company__trade_name")
    add_fieldsets = (
        (
            None,
            {
                "fields": SiteCreateForm.Meta.fields,
                "description": (
                    "Después de guardar, los datos se modifican en la aplicación: "
                    "Organización › Sedes. Lo que sigue es crear el administrador de planta, en "
                    "Usuarios y acceso › Usuarios."
                ),
            },
        ),
    )


@admin.register(Plant)
class PlantAdmin(CreatableMasterAdmin):
    create_form = PlantCreateForm
    list_display = ("code", "name", "site", "company", "is_active", "updated_at")
    list_filter = ("company", "is_active")
    list_select_related = ("site", "company")
    search_fields = ("code", "name", "site__name", "company__code", "company__trade_name")
    add_fieldsets = (
        (
            None,
            {
                "fields": PlantCreateForm.Meta.fields,
                "description": (
                    "Después de guardar, los datos se modifican en la aplicación: "
                    "Organización › Plantas. Lo que sigue es crear su administrador, en "
                    "Usuarios y acceso › Usuarios."
                ),
            },
        ),
    )


for _model in (Area, ProductionLine, Shift):
    admin.site.register(_model, ReadOnlyMasterAdmin)
