"""Administración (Jazzmin): maestros en solo lectura, logo de la empresa y gestión de accesos.

Los maestros se crean y modifican desde la API para aplicar reglas, alcance y auditoría. La
excepción es el logo de la empresa, que se carga aquí con las mismas garantías (``logos.py``).
El alcance de los usuarios se administra con asignaciones de rol (``apps.security``).
"""

from typing import Any

from django import forms
from django.contrib import admin
from django.core.files.uploadedfile import UploadedFile
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.html import format_html

from . import logos
from .models import Area, Company, Plant, ProductionLine, Shift, Site
from .scope import Scope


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


class CompanyLogoForm(forms.ModelForm):  # type: ignore[type-arg]
    logo = forms.FileField(
        required=False,
        label="Logo nuevo",
        help_text=(
            "PNG o JPG de hasta 2 MB. Se ve en el menú y en el resumen de la aplicación "
            "cuando la empresa está activa. Recomendado: fondo transparente y al menos 256 px."
        ),
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}),
    )
    remove_logo = forms.BooleanField(
        required=False,
        label="Quitar el logo actual",
        help_text="La aplicación vuelve a mostrar solo el nombre de la empresa.",
    )

    class Meta:
        model = Company
        fields: tuple[str, ...] = ()

    def clean_logo(self) -> bytes | None:
        upload: UploadedFile | None = self.cleaned_data.get("logo")
        return logos.validate(upload) if upload else None  # type: ignore[arg-type]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if data.get("logo") and data.get("remove_logo"):
            self.add_error("remove_logo", "Carga un logo nuevo o quita el actual, no ambos.")
        return data


@admin.register(Company)
class CompanyAdmin(ReadOnlyMasterAdmin):
    """Datos en solo lectura; el logo lo cambia quien administra la empresa."""

    form = CompanyLogoForm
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

    def get_queryset(self, request: HttpRequest) -> QuerySet[Company]:
        visible = Scope.for_user(request.user).visible(Company)
        return super().get_queryset(request).filter(pk__in=visible.values("pk"))

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        scope = Scope.for_user(request.user)
        if isinstance(obj, Company):
            return scope.can_manage_company(obj.pk)
        return scope.has_perm("organization.manage_company")

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> Any:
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
        if form.cleaned_data.get("logo"):
            logos.set_logo(request, obj, form.cleaned_data["logo"])
        elif form.cleaned_data.get("remove_logo"):
            logos.remove_logo(request, obj)


for _model in (Site, Plant, Area, ProductionLine, Shift):
    admin.site.register(_model, ReadOnlyMasterAdmin)
