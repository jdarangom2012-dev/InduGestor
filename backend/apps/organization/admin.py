"""Administración (Jazzmin): alta de empresas, su logo y los demás maestros en solo lectura.

Los maestros se crean y modifican desde la API para aplicar reglas, alcance y auditoría. Las
excepciones son la creación de empresas, reservada al superusuario y validada con el mismo
serializador de la API, y el logo de la empresa (``logos.py``).
El alcance de los usuarios se administra con asignaciones de rol (``apps.security``).
"""

import unicodedata
from typing import Any

from django import forms
from django.contrib import admin
from django.core.files.uploadedfile import UploadedFile
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils.html import format_html

from apps.audit.models import AuditEvent

from . import logos
from .audit import audit, snapshot
from .countries import COUNTRY_NAMES
from .models import Area, Company, Plant, ProductionLine, Shift, Site, available_timezones
from .scope import Scope
from .serializers import CompanySerializer


def strip_accents(text: str) -> str:
    """Clave para ordenar nombres en español: Órdenes junto a la O, no al final."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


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


COMPANY_FIELDS = ("code", "trade_name", "legal_name", "tax_id", "country", "timezone")


class CompanyCreateForm(CompanyLogoForm):
    """Alta de una empresa con las reglas de la API; el logo es opcional."""

    remove_logo = None  # type: ignore[assignment]
    country = forms.ChoiceField(
        label="País",
        initial="CO",
        choices=lambda: sorted(COUNTRY_NAMES.items(), key=lambda item: strip_accents(item[1])),
    )
    timezone = forms.ChoiceField(
        label="Zona horaria",
        initial="America/Bogota",
        choices=lambda: [(name, name) for name in sorted(available_timezones())],
        help_text="Se propone en las sedes y plantas nuevas. Para Colombia: America/Bogota.",
    )

    class Meta:
        model = Company
        fields = COMPANY_FIELDS
        help_texts = {
            "code": (
                "Corto, sin espacios ni tildes; por ejemplo CUMBRE. "
                "No se repite entre empresas, aunque cambien las mayúsculas."
            ),
            "trade_name": "El nombre que se ve en la aplicación.",
            "legal_name": "El nombre legal, como aparece en los documentos.",
            "tax_id": "En Colombia, el NIT.",
        }

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        values = {name: data[name] for name in COMPANY_FIELDS if name in data}
        serializer = CompanySerializer(data=values)
        if serializer.is_valid():
            return {**data, **serializer.validated_data}
        for name, errors in serializer.errors.items():
            if name in values:  # Los que faltan ya tienen su error en el formulario.
                self.add_error(name, [str(error) for error in errors])
        return data


@admin.register(Company)
class CompanyAdmin(ReadOnlyMasterAdmin):
    """El superusuario crea; quien administra la empresa cambia su logo; lo demás solo se lee."""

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

    add_fieldsets = (
        (
            "Datos de la empresa",
            {
                "fields": COMPANY_FIELDS,
                "description": (
                    "Después de guardar, los datos se modifican en la aplicación: "
                    "Organización › Empresas."
                ),
            },
        ),
        ("Logo (opcional)", {"fields": ("logo",)}),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return Scope.for_user(request.user).can_create_company()

    def get_form(
        self, request: HttpRequest, obj: Any = None, change: bool = False, **kwargs: Any
    ) -> Any:
        if obj is None:
            kwargs["form"] = CompanyCreateForm
        return super().get_form(request, obj, change, **kwargs)

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> Any:
        return self.readonly_fields if obj else ()

    def get_queryset(self, request: HttpRequest) -> QuerySet[Company]:
        visible = Scope.for_user(request.user).visible(Company)
        return super().get_queryset(request).filter(pk__in=visible.values("pk"))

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
        if not change:
            obj.created_by = obj.updated_by = request.user  # type: ignore[assignment]
            obj.save()
            audit(request, AuditEvent.Action.ORG_CREATED, obj, values=snapshot(obj))
        if form.cleaned_data.get("logo"):
            logos.set_logo(request, obj, form.cleaned_data["logo"])
        elif form.cleaned_data.get("remove_logo"):
            logos.remove_logo(request, obj)


for _model in (Site, Plant, Area, ProductionLine, Shift):
    admin.site.register(_model, ReadOnlyMasterAdmin)
