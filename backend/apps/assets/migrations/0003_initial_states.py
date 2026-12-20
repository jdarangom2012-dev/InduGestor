"""Estados normalizados iniciales (catálogo global, idempotente). No modifica roles ni permisos."""

import uuid

from django.db import migrations

STATES = [
    # código, nombre, categoría
    ("unknown", "Desconocido", "unknown"),
    ("idle", "Detenido disponible", "available"),
    ("running", "En operación", "productive"),
    ("stopped", "Detenido", "unavailable"),
    ("fault", "Falla", "fault"),
    ("maintenance", "Mantenimiento", "unavailable"),
    ("cleaning", "Limpieza", "planned"),
]


def forward(apps, schema_editor):
    model = apps.get_model("assets", "EquipmentStateDefinition")
    for order, (code, name, category) in enumerate(STATES, start=1):
        model.objects.get_or_create(
            code=code,
            defaults={
                "id": uuid.uuid4(),
                "name": name,
                "category": category,
                "sort_order": order,
            },
        )


def backward(apps, schema_editor):
    # Revertir borraría los recursos: se detiene si ya hay registros.
    for model in ("EquipmentType", "EdgeNodeDefinition", "DeviceDefinition"):
        if apps.get_model("assets", model).objects.exists():
            raise RuntimeError(
                "No se revierten los recursos industriales: ya hay tipos, equipos, nodos o "
                "dispositivos registrados. Respáldalos y elimínalos antes de revertir."
            )
    apps.get_model("assets", "EquipmentStateDefinition").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("assets", "0002_integrity")]

    operations = [migrations.RunPython(forward, backward)]
