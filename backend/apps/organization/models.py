"""Maestros organizacionales: Empresa > Sede > Planta > Área > Línea de producción, y Turnos.

Reglas que también garantiza PostgreSQL (no solo la API):

- Códigos únicos dentro de su padre sin distinguir mayúsculas (índices únicos sobre ``Lower``).
- Una línea pertenece a una sola área y a la misma planta del área; el área padre pertenece a
  la misma planta que la hija (claves foráneas compuestas, migración 0002).
- Horarios, vigencias y capacidades coherentes (restricciones CHECK).
- Ningún maestro con dependientes se elimina físicamente (``on_delete=PROTECT``).

Fechas en UTC (``USE_TZ``); la zona horaria de cada planta se usa al presentar.
"""

import zoneinfo
from functools import cache

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.common.models import TimestampedModel, UUIDModel

from .countries import COUNTRY_CODES

code_validator = RegexValidator(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$",
    "Usa de 1 a 32 caracteres: letras sin tildes, números, punto, guion o guion bajo; "
    "debe empezar por letra o número.",
    code="invalid_code",
)


@cache
def available_timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def validate_timezone(value: str) -> None:
    if value not in available_timezones():
        raise ValidationError(
            "Zona horaria desconocida. Usa un nombre IANA, p. ej. America/Bogota."
        )


def validate_country(value: str) -> None:
    if value not in COUNTRY_CODES:
        raise ValidationError("País desconocido. Usa el código ISO 3166-1 de dos letras.")


def code_field() -> models.CharField:
    return models.CharField("código", max_length=32, validators=[code_validator])


def timezone_field(label: str = "zona horaria") -> models.CharField:
    return models.CharField(label, max_length=64, validators=[validate_timezone])


class OrganizationalModel(UUIDModel, TimestampedModel):
    """Campos comunes de los maestros: estado, responsables y baja lógica."""

    is_active = models.BooleanField("activo", default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="modificado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    deactivated_at = models.DateTimeField("desactivado el", null=True, blank=True)
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="desactivado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    deactivation_reason = models.CharField("motivo de desactivación", max_length=500, blank=True)

    # Nombre estable usado en auditoría y en la API.
    entity_type: str = ""

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.code} · {self.display_name}"  # type: ignore[attr-defined]

    @property
    def display_name(self) -> str:
        return str(getattr(self, "name", ""))


class Company(OrganizationalModel):
    entity_type = "company"

    code = code_field()
    legal_name = models.CharField("razón social", max_length=200)
    trade_name = models.CharField("nombre comercial", max_length=200)
    tax_id = models.CharField("identificación tributaria", max_length=40)
    country = models.CharField("país", max_length=2, validators=[validate_country])
    timezone = timezone_field("zona horaria predeterminada")

    class Meta:
        verbose_name = "empresa"
        verbose_name_plural = "empresas"
        ordering = ["trade_name"]
        permissions = [
            ("manage_company", "Administrar empresas, sedes, plantas y su estructura"),
            ("manage_plant", "Administrar su planta: áreas, líneas y turnos"),
            ("deactivate_structure", "Activar, desactivar o eliminar estructura organizacional"),
        ]
        constraints = [
            models.UniqueConstraint(Lower("code"), name="org_company_code_ci_uniq"),
        ]
        indexes = [
            models.Index(fields=["trade_name"], name="org_company_name_idx"),
            models.Index(fields=["is_active"], name="org_company_active_idx"),
        ]

    @property
    def display_name(self) -> str:
        return self.trade_name


class Site(OrganizationalModel):
    entity_type = "site"

    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="sites"
    )
    code = code_field()
    name = models.CharField("nombre", max_length=150)
    address = models.CharField("dirección", max_length=250, blank=True)
    city = models.CharField("ciudad", max_length=120)
    country = models.CharField("país", max_length=2, validators=[validate_country])
    timezone = timezone_field()

    class Meta:
        verbose_name = "sede"
        verbose_name_plural = "sedes"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint("company", Lower("code"), name="org_site_code_ci_uniq"),
            # Destino de la FK compuesta de Plant (site, company).
            models.UniqueConstraint(fields=["id", "company"], name="org_site_id_company_uniq"),
        ]
        indexes = [
            models.Index(fields=["company", "is_active"], name="org_site_company_active_idx"),
            models.Index(fields=["name"], name="org_site_name_idx"),
        ]


class Plant(OrganizationalModel):
    entity_type = "plant"

    site = models.ForeignKey(
        Site, verbose_name="sede", on_delete=models.PROTECT, related_name="plants"
    )
    # Copia de site.company que PostgreSQL verifica con la FK compuesta (site, company) →
    # sede (id, company). Permite que OrganizationAccess exija en la base de datos que la
    # planta pertenezca a la empresa del acceso. Se asigna siempre desde la sede.
    company = models.ForeignKey(
        Company,
        verbose_name="empresa",
        on_delete=models.PROTECT,
        related_name="+",
        editable=False,
    )
    code = code_field()
    name = models.CharField("nombre", max_length=150)
    description = models.TextField("descripción", max_length=1000, blank=True)
    timezone = timezone_field("zona horaria local")

    class Meta:
        verbose_name = "planta"
        verbose_name_plural = "plantas"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint("site", Lower("code"), name="org_plant_code_ci_uniq"),
            # Destino de la FK compuesta de OrganizationAccess (plant, company).
            models.UniqueConstraint(fields=["id", "company"], name="org_plant_id_company_uniq"),
        ]
        indexes = [
            models.Index(fields=["site", "is_active"], name="org_plant_site_active_idx"),
            models.Index(fields=["name"], name="org_plant_name_idx"),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        if self.site_id:
            self.company_id = self.site.company_id
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class Area(OrganizationalModel):
    entity_type = "area"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="areas"
    )
    parent = models.ForeignKey(
        "self",
        verbose_name="área superior",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    code = code_field()
    name = models.CharField("nombre", max_length=150)
    sort_order = models.PositiveIntegerField("orden de visualización", default=0)

    class Meta:
        verbose_name = "área"
        verbose_name_plural = "áreas"
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="org_area_code_ci_uniq"),
            # Destino de las FK compuestas (área padre y línea en la misma planta).
            models.UniqueConstraint(fields=["id", "plant"], name="org_area_id_plant_uniq"),
            models.CheckConstraint(
                condition=Q(parent__isnull=True) | ~Q(parent=F("id")),
                name="org_area_not_own_parent",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "is_active"], name="org_area_plant_active_idx"),
            models.Index(fields=["plant", "sort_order"], name="org_area_plant_order_idx"),
            models.Index(fields=["name"], name="org_area_name_idx"),
        ]


class ProductionLine(OrganizationalModel):
    entity_type = "line"

    area = models.ForeignKey(
        Area, verbose_name="área", on_delete=models.PROTECT, related_name="lines"
    )
    # Copia de area.plant (la FK compuesta lo garantiza): permite el código único por planta.
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="lines"
    )
    code = code_field()
    name = models.CharField("nombre", max_length=150)
    description = models.TextField("descripción", max_length=1000, blank=True)
    nominal_capacity = models.DecimalField(
        "capacidad nominal", max_digits=14, decimal_places=4, null=True, blank=True
    )
    capacity_unit = models.CharField("unidad de capacidad", max_length=20, blank=True)
    sort_order = models.PositiveIntegerField("orden de visualización", default=0)

    class Meta:
        verbose_name = "línea de producción"
        verbose_name_plural = "líneas de producción"
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="org_line_code_ci_uniq"),
            models.CheckConstraint(
                condition=Q(nominal_capacity__isnull=True) | Q(nominal_capacity__gt=0),
                name="org_line_capacity_positive",
            ),
            models.CheckConstraint(
                condition=Q(nominal_capacity__isnull=True) | ~Q(capacity_unit=""),
                name="org_line_capacity_has_unit",
            ),
        ]
        indexes = [
            models.Index(fields=["area", "is_active"], name="org_line_area_active_idx"),
            models.Index(fields=["plant", "is_active"], name="org_line_plant_active_idx"),
            models.Index(fields=["name"], name="org_line_name_idx"),
        ]


class Shift(OrganizationalModel):
    """Turno diario de una planta. Aplica todos los días de su vigencia (sin calendario)."""

    entity_type = "shift"

    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="shifts"
    )
    code = code_field()
    name = models.CharField("nombre", max_length=150)
    start_time = models.TimeField("hora de inicio")
    end_time = models.TimeField("hora de finalización")
    # Calculado: el turno termina al día siguiente (fin <= inicio).
    crosses_midnight = models.BooleanField("cruza medianoche", default=False, editable=False)
    effective_from = models.DateField("vigente desde")
    effective_to = models.DateField("vigente hasta", null=True, blank=True)

    class Meta:
        verbose_name = "turno"
        verbose_name_plural = "turnos"
        ordering = ["start_time", "name"]
        constraints = [
            models.UniqueConstraint("plant", Lower("code"), name="org_shift_code_ci_uniq"),
            models.CheckConstraint(
                condition=~Q(start_time=F("end_time")), name="org_shift_not_zero_length"
            ),
            models.CheckConstraint(
                condition=(
                    Q(crosses_midnight=True, end_time__lt=F("start_time"))
                    | Q(crosses_midnight=False, end_time__gt=F("start_time"))
                ),
                name="org_shift_crosses_midnight_consistent",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True) | Q(effective_to__gte=F("effective_from")),
                name="org_shift_validity_range",
            ),
        ]
        indexes = [
            models.Index(fields=["plant", "is_active"], name="org_shift_plant_active_idx"),
            models.Index(
                fields=["plant", "effective_from", "effective_to"], name="org_shift_validity_idx"
            ),
            models.Index(fields=["name"], name="org_shift_name_idx"),
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        self.crosses_midnight = self.end_time < self.start_time
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class ShiftBreak(models.Model):
    """Descanso dentro de un turno. Forma parte del turno: se reemplaza al editarlo."""

    shift = models.ForeignKey(
        Shift, verbose_name="turno", on_delete=models.CASCADE, related_name="breaks"
    )
    name = models.CharField("nombre", max_length=80, blank=True)
    start_time = models.TimeField("inicio")
    end_time = models.TimeField("fin")

    class Meta:
        verbose_name = "descanso"
        verbose_name_plural = "descansos"
        ordering = ["shift", "id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(start_time=F("end_time")), name="org_break_not_zero_length"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.start_time:%H:%M}-{self.end_time:%H:%M}"


class OrganizationAccess(models.Model):
    """Alcance de un usuario: una empresa completa (plant vacío) o una planta concreta.

    La visibilidad depende de este alcance; las acciones, de los permisos del usuario.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="organization_access",
    )
    company = models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.CASCADE, related_name="access"
    )
    plant = models.ForeignKey(
        Plant,
        verbose_name="planta",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="access",
        help_text="Vacío: acceso a toda la empresa.",
    )
    created_at = models.DateTimeField("otorgado el", auto_now_add=True)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="otorgado por",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    class Meta:
        verbose_name = "acceso organizacional"
        verbose_name_plural = "accesos organizacionales"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "company"],
                condition=Q(plant__isnull=True),
                name="org_access_company_uniq",
            ),
            models.UniqueConstraint(
                fields=["user", "plant"],
                condition=Q(plant__isnull=False),
                name="org_access_plant_uniq",
            ),
        ]

    def __str__(self) -> str:
        scope = self.plant.name if self.plant_id else "toda la empresa"  # type: ignore[union-attr]
        return f"{self.user} → {self.company.trade_name} ({scope})"

    def clean(self) -> None:
        # Mensaje amable para el formulario; la regla la hace cumplir PostgreSQL con la FK
        # compuesta org_access_plant_same_company_fk (migración 0004).
        if self.plant_id and self.plant.company_id != self.company_id:  # type: ignore[union-attr]
            raise ValidationError({"plant": "La planta no pertenece a la empresa indicada."})


class UserContext(models.Model):
    """Empresa y planta activas del usuario (preferencia de interfaz, no autorización)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="organization_context",
    )
    company = models.ForeignKey(
        Company, verbose_name="empresa", null=True, blank=True, on_delete=models.SET_NULL
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", null=True, blank=True, on_delete=models.SET_NULL
    )
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        verbose_name = "contexto activo"
        verbose_name_plural = "contextos activos"
