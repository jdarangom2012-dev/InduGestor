"""Tableros por rol (Sprint 16, decisión 1).

Los tableros no tienen datos propios: consultan las tablas del MES con los filtros de alcance
dentro de cada consulta. Aquí solo vive la preferencia de cada usuario (filtros y orden de los
bloques), que nunca amplía lo que puede ver.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

PERMISSIONS = [("view", "Consultar tableros de su alcance")]


class DashboardType(models.TextChoices):
    EXECUTIVE = "executive", "Ejecutivo"
    PLANT = "plant", "Planta"
    SHIFT = "shift", "Turno y línea"
    QUALITY = "quality", "Calidad"
    OPERATIONS = "operations", "Operación"


class DashboardPreference(models.Model):
    """Filtros y orden de bloques que un usuario guardó para un tablero."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.CASCADE,
        related_name="+",
    )
    dashboard = models.CharField("tablero", max_length=20, choices=DashboardType.choices)
    filters = models.JSONField("filtros", default=dict, blank=True)
    layout = models.JSONField("orden de bloques", default=list, blank=True)
    updated_at = models.DateTimeField("modificada", auto_now=True)

    class Meta:
        verbose_name = "preferencia de tablero"
        verbose_name_plural = "preferencias de tablero"
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(fields=["user", "dashboard"], name="dash_pref_user_uniq"),
            models.CheckConstraint(
                condition=Q(dashboard__in=DashboardType.values), name="dash_pref_type_valid"
            ),
        ]
