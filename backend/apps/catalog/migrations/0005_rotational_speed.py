"""Dimensión «Velocidad de rotación» con sus unidades rpm (base) y rps. Global e idempotente.

La base es ``rpm`` para que la conversión sea exacta: 1 rps = 60 rpm. Con ``rps`` como base, el
factor de ``rpm`` sería 1/60, que no tiene representación decimal finita.

No tiene mínimo físico: el signo puede indicar el sentido de giro. Cada capacidad define sus límites.
"""

import uuid
from decimal import Decimal

from django.db import migrations

DIMENSION = ("rotational_speed", "Velocidad de rotación", 7)
UNITS = [
    # código, nombre, factor, decimales, base
    ("rpm", "revolución por minuto", Decimal(1), 2, True),
    ("rps", "revolución por segundo", Decimal(60), 4, False),
]


def forward(apps, schema_editor):
    unit_model = apps.get_model("catalog", "UnitOfMeasure")
    code, name, order = DIMENSION
    dimension, _ = apps.get_model("catalog", "Dimension").objects.get_or_create(
        code=code, defaults={"id": uuid.uuid4(), "name": name, "sort_order": order}
    )
    for unit, label, factor, decimals, base in UNITS:
        current = unit_model.objects.filter(code__iexact=unit).first()
        if current is None:
            unit_model.objects.create(
                id=uuid.uuid4(),
                dimension=dimension,
                code=unit,
                name=label,
                symbol=unit,
                factor=factor,
                offset=Decimal(0),
                display_decimals=decimals,
                is_base=base,
            )
        elif (current.dimension_id, current.factor, current.offset, current.is_base) != (
            dimension.pk,
            factor,
            Decimal(0),
            base,
        ):
            # Corregirla en silencio cambiaría el significado de valores ya registrados.
            raise RuntimeError(
                f"Ya existe la unidad «{current.code}» con otra dimensión o conversión. "
                "Revísala antes de aplicar esta migración."
            )


def _references(cursor, table, pk):
    """Tablas con filas que apuntan a ``pk``, de cualquier aplicación instalada."""
    cursor.execute(
        """
        SELECT c.conrelid::regclass::text, quote_ident(a.attname)
          FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f' AND c.confrelid = %s::regclass AND array_length(c.conkey, 1) = 1
        """,
        [table],
    )
    found = []
    for source, column in cursor.fetchall():
        cursor.execute(f"SELECT 1 FROM {source} WHERE {column} = %s LIMIT 1", [pk])
        if cursor.fetchone():
            found.append(source)
    return found


def backward(apps, schema_editor):
    unit_model = apps.get_model("catalog", "UnitOfMeasure")
    dimension = apps.get_model("catalog", "Dimension").objects.filter(code=DIMENSION[0]).first()
    if dimension is None:
        return
    codes = [unit[0] for unit in UNITS]
    units = list(unit_model.objects.filter(dimension=dimension, code__in=codes))
    with schema_editor.connection.cursor() as cursor:
        used = [
            t for unit in units for t in _references(cursor, unit_model._meta.db_table, unit.pk)
        ]
        used += [
            table
            for table in _references(cursor, dimension._meta.db_table, dimension.pk)
            if table != unit_model._meta.db_table
        ]
        others = unit_model.objects.filter(dimension=dimension).count() - len(units)
        if used or others:
            raise RuntimeError(
                "No se revierte la velocidad de rotación: hay registros que la usan. "
                "Respáldalos y cámbialos antes de revertir."
            )
        # Con SQL: el borrado del ORM consultaría tablas de otras aplicaciones que, en una
        # reversión completa, ya no existen. Las referencias reales se revisaron arriba.
        for unit in units:
            cursor.execute("DELETE FROM catalog_unitofmeasure WHERE id = %s", [unit.pk])
        cursor.execute("DELETE FROM catalog_dimension WHERE id = %s", [dimension.pk])


class Migration(migrations.Migration):
    dependencies = [("catalog", "0004_code_charset")]

    operations = [migrations.RunPython(forward, backward)]
