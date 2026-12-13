"""Convenciones de modelos para los módulos MES (modelos abstractos, sin tablas propias).

- Identificador público UUID: nunca se exponen enteros secuenciales en la API.
- Fechas en UTC (``USE_TZ = True``); se convierten a la zona de la planta al presentar.
"""

import uuid

from django.db import models


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimestampedModel(models.Model):
    created_at = models.DateTimeField("creado", auto_now_add=True)
    updated_at = models.DateTimeField("actualizado", auto_now=True)

    class Meta:
        abstract = True
