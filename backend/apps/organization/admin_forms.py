"""Formularios de la administración (Jazzmin) para crear empresas, sedes y plantas.

Cada alta se valida con el serializador de la API: código único, padre activo y visible para el
usuario, país y zona horaria conocidos. Así no hay dos juegos de reglas.
"""

import unicodedata
from typing import Any

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Model
from django.http import HttpRequest

from . import logos
from .countries import COUNTRY_NAMES
from .models import Company, Plant, Site, available_timezones
from .scope import get_scope
from .serializers import CompanySerializer, PlantSerializer, SiteSerializer

CODE_HELP = "Corto, sin espacios ni tildes; por ejemplo {}. No se repite {}."


def strip_accents(text: str) -> str:
    """Clave para ordenar nombres en español: Órdenes junto a la O, no al final."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def countries() -> list[tuple[str, str]]:
    return sorted(COUNTRY_NAMES.items(), key=lambda item: strip_accents(item[1]))


def timezones() -> list[tuple[str, str]]:
    return [(name, name) for name in sorted(available_timezones())]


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


class MasterCreateForm(forms.ModelForm):  # type: ignore[type-arg]
    """Alta validada por ``serializer``. ``request`` lo pone el ``ModelAdmin``."""

    request: HttpRequest
    serializer: Any

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        # Un opcional vacío no se envía: el serializador lo hereda del padre.
        values = {
            name: value.pk if isinstance(value, Model) else value
            for name in self._meta.fields or ()
            if (value := data.get(name)) not in (None, "")
        }
        serializer = self.serializer(data=values, context={"request": self.request})
        if serializer.is_valid():
            return {**data, **serializer.validated_data}
        for name, errors in serializer.errors.items():
            if name in values:  # Los que faltan ya tienen su error en el formulario.
                self.add_error(name, [str(error) for error in errors])
        return data


class CompanyCreateForm(MasterCreateForm, CompanyLogoForm):
    """El logo es opcional; se puede cargar después."""

    serializer = CompanySerializer
    remove_logo = None  # type: ignore[assignment]
    country = forms.ChoiceField(label="País", initial="CO", choices=countries)
    timezone = forms.ChoiceField(
        label="Zona horaria",
        initial="America/Bogota",
        choices=timezones,
        help_text="Se propone en las sedes y plantas nuevas. Para Colombia: America/Bogota.",
    )

    class Meta:
        model = Company
        fields = ("code", "trade_name", "legal_name", "tax_id", "country", "timezone")
        help_texts = {
            "code": CODE_HELP.format("CUMBRE", "entre empresas, aunque cambien las mayúsculas"),
            "trade_name": "El nombre que se ve en la aplicación.",
            "legal_name": "El nombre legal, como aparece en los documentos.",
            "tax_id": "En Colombia, el NIT.",
        }


class CompanyChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj: Any) -> str:
        return f"{obj.code} · {obj.trade_name}"


class SiteChoiceField(forms.ModelChoiceField):
    """Muestra la empresa: varias empresas pueden tener una sede S1."""

    def label_from_instance(self, obj: Any) -> str:
        return f"{obj.company.code} · {obj.company.trade_name} › {obj.code} · {obj.name}"


class SiteCreateForm(MasterCreateForm):
    serializer = SiteSerializer
    company = CompanyChoiceField(
        label="Empresa",
        queryset=Company.objects.none(),
        empty_label="Elige la empresa",
        help_text="Solo aparecen las empresas activas.",
    )
    country = forms.ChoiceField(
        label="País",
        required=False,
        choices=lambda: [("", "El mismo de la empresa"), *countries()],
    )
    timezone = forms.ChoiceField(
        label="Zona horaria",
        required=False,
        choices=lambda: [("", "La misma de la empresa"), *timezones()],
    )

    class Meta:
        model = Site
        fields = ("company", "code", "name", "city", "address", "country", "timezone")
        help_texts = {
            "code": CODE_HELP.format("S1", "dentro de la empresa"),
            "name": "Por ejemplo, Sede Manizales.",
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        scope = get_scope(self.request)  # type: ignore[arg-type]
        self.fields["company"].queryset = (
            scope.visible(Company).filter(is_active=True).order_by("code")
        )


class PlantCreateForm(MasterCreateForm):
    serializer = PlantSerializer
    site = SiteChoiceField(
        label="Empresa y sede",
        queryset=Site.objects.none(),
        empty_label="Elige la sede",
        help_text="Si la sede no aparece, créala primero en Organización › Sedes.",
    )
    timezone = forms.ChoiceField(
        label="Zona horaria",
        required=False,
        choices=lambda: [("", "La misma de la sede"), *timezones()],
    )

    class Meta:
        model = Plant
        fields = ("site", "code", "name", "description", "timezone")
        help_texts = {
            "code": CODE_HELP.format("P1", "dentro de la sede"),
            "name": "Por ejemplo, Planta Manizales.",
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        scope = get_scope(self.request)  # type: ignore[arg-type]
        self.fields["site"].queryset = (
            scope.visible(Site)
            .filter(is_active=True, company__is_active=True)
            .select_related("company")
            .order_by("company__code", "code")
        )
