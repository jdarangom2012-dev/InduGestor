"""Enlaces con otros módulos: unidades en uso y cambios externos que afectan el borrador."""

from typing import Any

from django.db.models import F, Q, QuerySet
from django.db.models.signals import post_save
from django.utils import timezone


def mark_plants_dirty(plants: QuerySet[Any]) -> None:
    """Aumenta la revisión del borrador de las plantas afectadas (misma transacción)."""
    from .models import PlantConfiguration

    ids = list(
        PlantConfiguration.objects.select_for_update()
        .filter(plant_id__in=plants)
        .order_by("id")
        .values_list("id", flat=True)
    )
    if ids:
        PlantConfiguration.objects.filter(id__in=ids).update(
            draft_revision=F("draft_revision") + 1, dirty=True, updated_at=timezone.now()
        )


def _unit_usage(unit: Any) -> int:
    from .models import EquipmentCapabilityValue, LogicalSignal

    return (
        EquipmentCapabilityValue.objects.filter(uom=unit).count()
        + LogicalSignal.objects.filter(uom=unit).count()
    )


def _location_saved(sender: Any, instance: Any, created: bool, **kwargs: Any) -> None:
    from .models import Equipment

    if created:
        return
    field = "area_id" if sender._meta.model_name == "area" else "line_id"
    mark_plants_dirty(Equipment.objects.filter(**{field: instance.pk}).values("plant_id"))


def _unit_saved(sender: Any, instance: Any, created: bool, **kwargs: Any) -> None:
    from apps.organization.models import Plant

    from .models import EquipmentCapabilityValue, LogicalSignal

    if created:
        return
    mark_plants_dirty(
        Plant.objects.filter(
            Q(pk__in=LogicalSignal.objects.filter(uom=instance).values("plant_id"))
            | Q(
                pk__in=EquipmentCapabilityValue.objects.filter(uom=instance).values(
                    "equipment__plant_id"
                )
            )
        ).values("pk")
    )


def connect() -> None:
    from apps.catalog.dependencies import register_unit_usage
    from apps.catalog.models import UnitOfMeasure
    from apps.organization.models import Area, ProductionLine

    register_unit_usage("assets", _unit_usage)
    post_save.connect(_location_saved, sender=Area, dispatch_uid="assets.area")
    post_save.connect(_location_saved, sender=ProductionLine, dispatch_uid="assets.line")
    post_save.connect(_unit_saved, sender=UnitOfMeasure, dispatch_uid="assets.unit")
