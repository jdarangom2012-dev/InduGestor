"""Sincronización de nodos HMI Lite con el MES (Sprint 14, ADR-0009).

El MES recibe eventos de los nodos (alarmas, resultados de comandos, salud de equipos y cambios
de configuración); nunca recibe muestras ni envía comandos al PLC. Guarda cada evento una sola vez
por nodo e identificador idempotente. Un mismo identificador con otra huella, o una secuencia ya
usada por otro evento, es un conflicto que una persona resuelve a mano.

El único dato de acceso que vive aquí es el **hash** del token de cada nodo. Ninguna IP, puerto,
dirección de PLC ni NodeId se guarda en el MES.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.assets.models import EdgeNodeDefinition
from apps.organization.models import Plant

PERMISSIONS = [
    ("view_sync", "Consultar la sincronización de los nodos edge"),
    ("manage_tokens", "Generar, rotar y revocar el token de un nodo edge"),
    ("resolve_conflicts", "Resolver conflictos de sincronización edge (motivo obligatorio)"),
]
HASH_RE = r"^[0-9a-f]{64}$"
TYPE_RE = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"
TYPE_MAX = 64
REASON_MAX = 500


class EdgeNodeToken(models.Model):
    """Token de un nodo. Se muestra una sola vez; aquí solo queda su SHA-256 y un prefijo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    node = models.ForeignKey(
        EdgeNodeDefinition, verbose_name="nodo", on_delete=models.PROTECT, related_name="+"
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    token_hash = models.CharField("hash del token", max_length=64, unique=True)
    prefix = models.CharField("prefijo", max_length=12)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="creado por",
        on_delete=models.SET_NULL,
        null=True,
        related_name="+",
    )
    last_used_at = models.DateTimeField("último uso", null=True, blank=True)
    revoked_at = models.DateTimeField("revocado", null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="revocado por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "token de nodo edge"
        verbose_name_plural = "tokens de nodos edge"
        ordering = ["-created_at"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(
                fields=["node"], condition=Q(revoked_at__isnull=True), name="edge_token_one_active"
            ),
            models.CheckConstraint(condition=Q(token_hash__regex=HASH_RE), name="edge_token_hash"),
            models.CheckConstraint(condition=~Q(prefix=""), name="edge_token_prefix"),
        ]


class EdgeSyncCursor(models.Model):
    """Estado de recepción por nodo: secuencia más alta recibida sin huecos y contadores."""

    node = models.OneToOneField(
        EdgeNodeDefinition,
        verbose_name="nodo",
        primary_key=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    acked_sequence = models.BigIntegerField("acuse", default=0)
    max_sequence = models.BigIntegerField("secuencia más alta recibida", default=0)
    events_received = models.BigIntegerField("eventos recibidos", default=0)
    duplicates_received = models.BigIntegerField("duplicados recibidos", default=0)
    batches_received = models.BigIntegerField("lotes recibidos", default=0)
    last_batch_at = models.DateTimeField("último lote", null=True, blank=True)
    node_version = models.CharField("versión del nodo", max_length=40, blank=True)

    class Meta:
        verbose_name = "cursor de sincronización"
        verbose_name_plural = "cursores de sincronización"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(acked_sequence__gte=0)
                & Q(max_sequence__gte=models.F("acked_sequence"))
                & Q(events_received__gte=0)
                & Q(duplicates_received__gte=0)
                & Q(batches_received__gte=0),
                name="edge_cursor_counts",
            ),
        ]


class EdgeEvent(models.Model):
    """Evento recibido de un nodo. Solo inserción; la retención borra los de más de 90 días."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    node = models.ForeignKey(
        EdgeNodeDefinition, verbose_name="nodo", on_delete=models.PROTECT, related_name="+"
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    sequence = models.BigIntegerField("secuencia del nodo")
    idempotency_id = models.UUIDField("identificador idempotente")
    type = models.CharField("tipo", max_length=TYPE_MAX)
    payload = models.JSONField("contenido")
    checksum = models.CharField("huella SHA-256", max_length=64)
    occurred_at = models.DateTimeField("ocurrido en el nodo")
    received_at = models.DateTimeField("recibido", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "evento edge"
        verbose_name_plural = "eventos edge"
        ordering = ["node", "-sequence"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["node", "idempotency_id"], name="edge_event_once"),
            models.UniqueConstraint(fields=["node", "sequence"], name="edge_event_sequence"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="edge_event_sequence_pos"),
            models.CheckConstraint(condition=Q(checksum__regex=HASH_RE), name="edge_event_hash"),
            models.CheckConstraint(condition=Q(type__regex=TYPE_RE), name="edge_event_type"),
        ]
        indexes = [
            models.Index(fields=["plant", "received_at"], name="edge_event_plant_idx"),
            models.Index(fields=["node", "type", "sequence"], name="edge_event_type_idx"),
        ]


class ConflictKind(models.TextChoices):
    CHECKSUM = "checksum_mismatch", "Mismo identificador con otro contenido"
    SEQUENCE = "sequence_reused", "Secuencia ya usada por otro evento"


class ConflictStatus(models.TextChoices):
    OPEN = "open", "Abierto"
    ACCEPTED = "accepted", "Aceptado"
    DISCARDED = "discarded", "Descartado"


class EdgeConflict(models.Model):
    """Versión recibida que choca con un evento guardado. Nunca se resuelve sola."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    node = models.ForeignKey(
        EdgeNodeDefinition, verbose_name="nodo", on_delete=models.PROTECT, related_name="+"
    )
    plant = models.ForeignKey(
        Plant, verbose_name="planta", on_delete=models.PROTECT, related_name="+"
    )
    kind = models.CharField("tipo de conflicto", max_length=20, choices=ConflictKind.choices)
    sequence = models.BigIntegerField("secuencia recibida")
    idempotency_id = models.UUIDField("identificador recibido")
    type = models.CharField("tipo de evento", max_length=TYPE_MAX)
    payload = models.JSONField("contenido recibido")
    checksum = models.CharField("huella recibida", max_length=64)
    occurred_at = models.DateTimeField("ocurrido en el nodo")
    existing_event = models.ForeignKey(
        EdgeEvent,
        verbose_name="evento guardado",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    status = models.CharField(
        "estado", max_length=10, choices=ConflictStatus.choices, default=ConflictStatus.OPEN
    )
    reason = models.CharField("motivo", max_length=REASON_MAX, blank=True)
    resolved_at = models.DateTimeField("resuelto", null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="resuelto por",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField("detectado", auto_now_add=True)

    class Meta:
        verbose_name = "conflicto de sincronización"
        verbose_name_plural = "conflictos de sincronización"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["node", "idempotency_id", "checksum"], name="edge_conflict_once"
            ),
            models.CheckConstraint(condition=Q(checksum__regex=HASH_RE), name="edge_conflict_hash"),
            models.CheckConstraint(
                condition=Q(kind__in=ConflictKind.values), name="edge_conflict_kind"
            ),
            models.CheckConstraint(
                condition=(Q(status="open") & Q(resolved_at__isnull=True) & Q(reason=""))
                | (
                    Q(status__in=["accepted", "discarded"])
                    & Q(resolved_at__isnull=False)
                    & ~Q(reason="")
                ),
                name="edge_conflict_resolution",
            ),
        ]
        indexes = [models.Index(fields=["plant", "status"], name="edge_conflict_status_idx")]
