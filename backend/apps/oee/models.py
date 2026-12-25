"""Cálculo OEE reproducible (Sprint 10).

- ``IdealRate`` es la velocidad ideal de un producto en una línea (unidades por hora). Cambiarla
  cierra la vigente y crea otra: nunca se reescribe (decisión 6).
- ``OeeSnapshot`` guarda un cálculo de un periodo con la versión de la fórmula, la versión del
  calendario, las entradas completas y su huella. Es de solo inserción; recalcular crea otro que
  reemplaza al anterior y conserva el antes y el después (decisión 7).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.catalog.models import Product, UnitOfMeasure
from apps.common.models import UUIDModel
from apps.organization.models import Company, Plant, ProductionLine

FORMULA_VERSION = "oee-v1"
RATIO_DIGITS = 12
RATIO_PLACES = 6
QTY_DIGITS = 24
QTY_PLACES = 6
TEXT_MAX = 500

PERMISSIONS = [
    ("view", "Consultar OEE, su desglose, fórmula y fuentes"),
    ("recalculate", "Recalcular y guardar snapshots de OEE (motivo obligatorio)"),
    ("manage_rates", "Administrar velocidades ideales por línea y producto"),
]


class Scope(models.TextChoices):
    LINE = "line", "Línea"
    PLANT = "plant", "Planta"


class Granularity(models.TextChoices):
    SHIFT = "shift", "Turno"
    DAY = "day", "Día"
    WEEK = "week", "Semana"
    MONTH = "month", "Mes"


def _fk(model: type[models.Model], label: str, **kwargs: object) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(  # type: ignore[call-overload]
        model, verbose_name=label, on_delete=models.PROTECT, related_name="+", **kwargs
    )


def _actor(label: str) -> models.ForeignKey:  # type: ignore[type-arg]
    return models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=label,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )


def _ratio(label: str) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(
        label, max_digits=RATIO_DIGITS, decimal_places=RATIO_PLACES, null=True, blank=True
    )


def _qty(label: str) -> models.DecimalField:  # type: ignore[type-arg]
    return models.DecimalField(label, max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, default=0)


class IdealRate(UUIDModel):
    entity_type = "ideal_rate"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = _fk(ProductionLine, "línea")
    product = _fk(Product, "producto")
    rate_per_hour = models.DecimalField("unidades por hora", max_digits=18, decimal_places=6)
    uom = _fk(UnitOfMeasure, "unidad")
    effective_from = models.DateTimeField("vigente desde")
    effective_to = models.DateTimeField("vigente hasta", null=True, blank=True)
    reason = models.CharField("motivo", max_length=TEXT_MAX, blank=True)
    created_by = _actor("creada por")
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "velocidad ideal"
        verbose_name_plural = "velocidades ideales"
        ordering = ["line", "product", "-effective_from"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.CheckConstraint(condition=Q(rate_per_hour__gt=0), name="oee_rate_positive"),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True) | Q(effective_to__gt=F("effective_from")),
                name="oee_rate_range",
            ),
            models.UniqueConstraint(
                fields=["line", "product"],
                condition=Q(effective_to__isnull=True),
                name="oee_rate_one_open",
            ),
        ]


class OeeSnapshot(UUIDModel):
    entity_type = "oee_snapshot"

    company = _fk(Company, "empresa")
    plant = _fk(Plant, "planta")
    line = _fk(ProductionLine, "línea", null=True, blank=True)
    scope = models.CharField("alcance", max_length=10, choices=Scope.choices)
    granularity = models.CharField("granularidad", max_length=10, choices=Granularity.choices)
    period_key = models.CharField("periodo", max_length=40)
    period_start = models.DateTimeField("inicio del periodo")
    period_end = models.DateTimeField("fin del periodo")
    formula_version = models.CharField("versión de la fórmula", max_length=20)
    calendar_version = models.PositiveIntegerField("versión del calendario")
    planned_seconds = models.BigIntegerField("tiempo planificado (s)")
    run_seconds = models.BigIntegerField("tiempo en marcha (s)")
    unplanned_seconds = models.BigIntegerField("paros no planificados (s)")
    planned_stop_seconds = models.BigIntegerField("paros planificados (s)")
    ideal_seconds = models.DecimalField("tiempo ideal (s)", max_digits=20, decimal_places=3)
    total_qty = _qty("cantidad total")
    good_qty = _qty("cantidad buena")
    availability = _ratio("disponibilidad")
    performance = _ratio("rendimiento")
    quality = _ratio("calidad")
    oee = _ratio("OEE")
    provisional = models.BooleanField("provisional", default=False)
    inputs = models.JSONField("entradas")
    inputs_hash = models.CharField("huella de las entradas", max_length=64)
    supersedes = models.OneToOneField(
        "self",
        verbose_name="reemplaza a",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="superseded_by",
    )
    reason = models.CharField("motivo", max_length=TEXT_MAX)
    created_by = _actor("calculado por")
    created_at = models.DateTimeField("calculado", auto_now_add=True)

    class Meta:
        verbose_name = "snapshot OEE"
        verbose_name_plural = "snapshots OEE"
        ordering = ["-period_start", "-created_at"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(scope="line", line__isnull=False) | Q(scope="plant", line__isnull=True),
                name="oee_snap_scope",
            ),
            models.CheckConstraint(
                condition=Q(period_end__gt=F("period_start")), name="oee_snap_period"
            ),
            models.CheckConstraint(
                condition=Q(planned_seconds__gte=0, run_seconds__gte=0, unplanned_seconds__gte=0),
                name="oee_snap_times",
            ),
        ]
        indexes = [
            models.Index(
                fields=["plant", "scope", "granularity", "period_key"], name="oee_snap_key_idx"
            )
        ]
