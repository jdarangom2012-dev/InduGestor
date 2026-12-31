"""Dimensiones y unidades iniciales (globales, idempotente).

Fórmula oficial, pasando por la unidad base de la dimensión::

    valor_base = valor_origen * factor + offset
    valor_destino = (valor_base - offset_destino) / factor_destino

°F usa factor 5/9 y offset -160/9 redondeados a 12 decimales (precisión del modelo). El
resultado se redondea a los decimales de presentación de la unidad destino, con lo que
32 °F = 0,00 °C y 212 °F = 100,00 °C exactamente.

La migración no modifica roles ni otorga permisos (ver ``seed_catalog_roles``).
"""

import uuid
from decimal import Decimal

from django.db import migrations

DIMENSIONS = [
    # código, nombre, orden, mínimo físico en la unidad base
    ("mass", "Masa", 1, None),
    ("volume", "Volumen", 2, None),
    ("length", "Longitud", 3, None),
    ("time", "Tiempo", 4, None),
    ("temperature", "Temperatura", 5, Decimal("-273.15")),
    ("count", "Conteo discreto", 6, None),
    # Base rpm: así 1 rps = 60 rpm es exacto. Sin mínimo: el signo puede indicar el sentido de giro.
    ("rotational_speed", "Velocidad de rotación", 7, None),
]

UNITS = [
    # dimensión, código, nombre, símbolo, factor, offset, decimales, base
    ("mass", "kg", "kilogramo", "kg", "1", "0", 3, True),
    ("mass", "g", "gramo", "g", "0.001", "0", 3, False),
    ("mass", "t", "tonelada", "t", "1000", "0", 3, False),
    ("volume", "L", "litro", "L", "1", "0", 3, True),
    ("volume", "mL", "mililitro", "mL", "0.001", "0", 3, False),
    ("length", "m", "metro", "m", "1", "0", 3, True),
    ("length", "cm", "centímetro", "cm", "0.01", "0", 3, False),
    ("length", "mm", "milímetro", "mm", "0.001", "0", 3, False),
    ("time", "s", "segundo", "s", "1", "0", 3, True),
    ("time", "min", "minuto", "min", "60", "0", 3, False),
    ("time", "h", "hora", "h", "3600", "0", 3, False),
    ("temperature", "degC", "grado Celsius", "°C", "1", "0", 2, True),
    ("temperature", "K", "kelvin", "K", "1", "-273.15", 2, False),
    (
        "temperature",
        "degF",
        "grado Fahrenheit",
        "°F",
        "0.555555555556",
        "-17.777777777778",
        2,
        False,
    ),
    ("count", "ea", "unidad", "ud", "1", "0", 0, True),
    ("rotational_speed", "rpm", "revolución por minuto", "rpm", "1", "0", 2, True),
    ("rotational_speed", "rps", "revolución por segundo", "rps", "60", "0", 4, False),
]


def forward(apps, schema_editor):
    dimension_model = apps.get_model("catalog", "Dimension")
    unit_model = apps.get_model("catalog", "UnitOfMeasure")
    dimensions = {}
    for code, name, order, minimum in DIMENSIONS:
        dimensions[code], _ = dimension_model.objects.get_or_create(
            code=code,
            defaults={
                "id": uuid.uuid4(),
                "name": name,
                "sort_order": order,
                "minimum_base_value": minimum,
            },
        )
    for dim, code, name, symbol, factor, offset, decimals, base in UNITS:
        if unit_model.objects.filter(code__iexact=code).exists():
            continue
        unit_model.objects.create(
            id=uuid.uuid4(),
            dimension=dimensions[dim],
            code=code,
            name=name,
            symbol=symbol,
            factor=Decimal(factor),
            offset=Decimal(offset),
            display_decimals=decimals,
            is_base=base,
        )


def backward(apps, schema_editor):
    # Revertir borraría el catálogo: se detiene si ya hay materiales o productos.
    for model in ("Material", "Product"):
        if apps.get_model("catalog", model).objects.exists():
            raise RuntimeError(
                "No se revierte el catálogo: ya hay materiales o productos registrados. "
                "Respáldalos y elimínalos antes de revertir."
            )
    codes = [unit[1] for unit in UNITS]
    apps.get_model("catalog", "UnitOfMeasure").objects.filter(code__in=codes).delete()
    apps.get_model("catalog", "Dimension").objects.filter(
        code__in=[dimension[0] for dimension in DIMENSIONS], units__isnull=True
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]

    operations = [migrations.RunPython(forward, backward)]
