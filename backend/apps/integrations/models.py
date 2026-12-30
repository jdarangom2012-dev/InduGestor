"""Integraciones con ERP, SCADA y archivos (Sprint 15, ADR-0010).

Un tercero nunca toca tablas internas: entrega o recibe **mensajes** a través de adaptadores
versionados. Cada mensaje entra o sale una sola vez por sistema + identificador externo + tipo, se
traza con su ``correlation_id`` y guarda un resumen redactado; el contenido completo vive cifrado
(``imports.StoredFile``) y se borra a los 90 días.

En la base solo quedan **referencias** a secretos (``env:NOMBRE``) y el **hash** de la llave de
cada integración. Los mapeos son declarativos (sin código) y una versión publicada no cambia.

Reglas que garantiza PostgreSQL además de los servicios (migración 0002): FK compuestas de la
misma empresa; mapeo publicado inmutable y transiciones ``draft → published → retired``; mensaje
con identidad inmutable y estados finales cerrados; intentos y nonces de solo inserción; llave sin
borrado y revocación definitiva; dead-letter resuelto una sola vez.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.imports.models import StoredFile
from apps.organization.models import Company, Plant

PERMISSIONS = [
    ("view", "Consultar integraciones y su monitor"),
    ("manage", "Configurar integraciones, llaves y mapeos"),
    ("test", "Probar la conexión de una integración"),
    ("retry", "Reintentar o cancelar mensajes de integración"),
    ("view_payload_sensitive", "Ver el contenido completo de un mensaje (motivo obligatorio)"),
]
CODE_RE = r"^[A-Z0-9][A-Z0-9_-]{1,39}$"
SYSTEM_RE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$"
SECRET_REF_RE = r"^env:[A-Z][A-Z0-9_]{2,63}$"
HASH_RE = r"^[0-9a-f]{64}$"
CODE_MAX = 40
NAME_MAX = 200
SYSTEM_MAX = 50
EXTERNAL_MAX = 100
TEXT_MAX = 500
URL_MAX = 500
CORRELATION_MAX = 64
RETENTION_DAYS = 90
MAX_ATTEMPTS = 8


def _company() -> models.ForeignKey:
    return models.ForeignKey(
        Company, verbose_name="empresa", on_delete=models.PROTECT, related_name="+"
    )


def _actor(label: str) -> models.ForeignKey:
    return models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=label,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )


def _choices(name: str, field: str, choices: type[models.TextChoices]) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(**{f"{field}__in": choices.values}), name=name)


class IntegrationType(models.TextChoices):
    ERP = "erp", "ERP"
    SCADA = "scada", "SCADA existente"
    FILE = "file", "Archivos"
    # Sprint 16: herramienta de BI de solo lectura (llave sin firma, decisión 10).
    BI = "bi", "BI (solo lectura)"
    # ADR-0013: SQL Server del cliente, solo lectura. Se configura en Jazzmin.
    SQLSERVER = "sqlserver", "SQL Server (solo lectura)"


class Direction(models.TextChoices):
    INBOUND = "inbound", "Entrada"
    OUTBOUND = "outbound", "Salida"
    BOTH = "both", "Entrada y salida"


class MessageType(models.TextChoices):
    ORDER = "order", "Orden de producción"
    MATERIAL = "material", "Material"
    PRODUCT = "product", "Producto"
    SCADA_STATE = "scada_state", "Estado de equipo (SCADA)"
    SCADA_ALARM = "scada_alarm", "Alarma (SCADA)"
    PRODUCTION_RESULT = "production_result", "Resultado de producción"
    CONSUMPTION = "consumption", "Consumo de material"


INBOUND_TYPES = (
    MessageType.ORDER,
    MessageType.MATERIAL,
    MessageType.PRODUCT,
    MessageType.SCADA_STATE,
    MessageType.SCADA_ALARM,
)
OUTBOUND_TYPES = (MessageType.PRODUCTION_RESULT, MessageType.CONSUMPTION)


class IntegrationDefinition(models.Model):
    """Una conexión con un sistema externo. Sin URL de salida, el ERP consulta con cursor."""

    entity_type = "integration"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    plant = models.ForeignKey(
        Plant,
        verbose_name="planta por defecto",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    code = models.CharField("código", max_length=CODE_MAX)
    name = models.CharField("nombre", max_length=NAME_MAX)
    type = models.CharField("tipo", max_length=10, choices=IntegrationType.choices)
    direction = models.CharField("dirección", max_length=10, choices=Direction.choices)
    contract_version = models.CharField("versión de contrato", max_length=10, default="v1")
    # Sistema externo: forma parte de la clave de idempotencia y coincide con el origen de las
    # órdenes que crea (``ProductionOrder.source_system``).
    system = models.CharField("sistema externo", max_length=SYSTEM_MAX)
    endpoint_url = models.CharField("URL de webhooks de salida", max_length=URL_MAX, blank=True)
    # Secreto de firma (entrada y salida): solo la referencia a una variable de entorno.
    auth_ref = models.CharField("referencia del secreto", max_length=70, blank=True)
    outbound_types = models.JSONField("tipos que salen", default=list, blank=True)
    is_active = models.BooleanField("activa", default=False)
    notes = models.CharField("notas", max_length=TEXT_MAX, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    updated_at = models.DateTimeField("modificada", auto_now=True)
    created_by = _actor("creada por")
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "integración"
        verbose_name_plural = "integraciones"
        ordering = ["code"]
        default_permissions = ()
        permissions = PERMISSIONS
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="int_def_code_uniq"),
            models.UniqueConstraint(fields=["company", "system"], name="int_def_system_uniq"),
            models.UniqueConstraint(fields=["id", "company"], name="int_def_id_company_uniq"),
            models.CheckConstraint(condition=Q(code__regex=CODE_RE), name="int_def_code_valid"),
            models.CheckConstraint(
                condition=Q(system__regex=SYSTEM_RE), name="int_def_system_valid"
            ),
            models.CheckConstraint(
                condition=Q(auth_ref__regex=SECRET_REF_RE)
                | Q(type__in=["bi", "sqlserver"], auth_ref=""),
                name="int_def_auth_ref_valid",
            ),
            models.CheckConstraint(
                condition=~Q(type="bi")
                | Q(direction="outbound", endpoint_url="", outbound_types=[]),
                name="int_def_bi_read_only",
            ),
            models.CheckConstraint(
                condition=~Q(type="sqlserver")
                | Q(direction="inbound", endpoint_url="", outbound_types=[]),
                name="int_def_sql_read_only",
            ),
            models.CheckConstraint(
                condition=Q(endpoint_url="")
                | Q(endpoint_url__startswith="https://")
                | Q(endpoint_url__regex=r"^http://(127\.0\.0\.1|localhost)(:[0-9]+)?/"),
                name="int_def_endpoint_https",
            ),
            _choices("int_def_type_valid", "type", IntegrationType),
            _choices("int_def_direction_valid", "direction", Direction),
            models.CheckConstraint(
                condition=Q(contract_version="v1"), name="int_def_contract_valid"
            ),
        ]


class IntegrationKey(models.Model):
    """Llave de una integración: se muestra una vez; aquí solo queda su SHA-256 y un prefijo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="+",
    )
    key_hash = models.CharField("hash de la llave", max_length=64, unique=True)
    prefix = models.CharField("prefijo", max_length=12)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    created_by = _actor("creada por")
    last_used_at = models.DateTimeField("último uso", null=True, blank=True)
    revoked_at = models.DateTimeField("revocada", null=True, blank=True)
    revoked_by = _actor("revocada por")

    class Meta:
        verbose_name = "llave de integración"
        verbose_name_plural = "llaves de integración"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["integration"],
                condition=Q(revoked_at__isnull=True),
                name="int_key_one_active",
            ),
            models.CheckConstraint(condition=Q(key_hash__regex=HASH_RE), name="int_key_hash"),
            models.CheckConstraint(condition=~Q(prefix=""), name="int_key_prefix"),
        ]


class MappingStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    PUBLISHED = "published", "Publicado"
    RETIRED = "retired", "Retirado"


class MappingProfile(models.Model):
    """Mapeo declarativo y versionado de un tipo de mensaje (campos externos → internos)."""

    entity_type = "mapping_profile"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="mappings",
    )
    message_type = models.CharField("tipo de mensaje", max_length=20, choices=MessageType.choices)
    version_no = models.PositiveIntegerField("versión")
    status = models.CharField(
        "estado", max_length=10, choices=MappingStatus.choices, default=MappingStatus.DRAFT
    )
    definition = models.JSONField("definición")
    change_summary = models.CharField("resumen del cambio", max_length=TEXT_MAX, blank=True)
    created_at = models.DateTimeField("creado", auto_now_add=True)
    created_by = _actor("creado por")
    published_at = models.DateTimeField("publicado", null=True, blank=True)
    published_by = _actor("publicado por")
    retired_at = models.DateTimeField("retirado", null=True, blank=True)

    class Meta:
        verbose_name = "perfil de mapeo"
        verbose_name_plural = "perfiles de mapeo"
        ordering = ["integration", "message_type", "-version_no"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "message_type", "version_no"], name="int_map_version_uniq"
            ),
            models.UniqueConstraint(
                fields=["integration", "message_type"],
                condition=Q(status="published"),
                name="int_map_one_published",
            ),
            models.UniqueConstraint(
                fields=["integration", "message_type"],
                condition=Q(status="draft"),
                name="int_map_one_draft",
            ),
            models.UniqueConstraint(fields=["id", "company"], name="int_map_id_company_uniq"),
            _choices("int_map_type_valid", "message_type", MessageType),
            _choices("int_map_status_valid", "status", MappingStatus),
            models.CheckConstraint(condition=Q(version_no__gte=1), name="int_map_version_pos"),
            models.CheckConstraint(
                condition=Q(status="draft", published_at__isnull=True)
                | Q(status__in=["published", "retired"], published_at__isnull=False),
                name="int_map_published_date",
            ),
        ]


class MessageStatus(models.TextChoices):
    # Entrada
    PROCESSED = "processed", "Procesado"
    REJECTED = "rejected", "Rechazado"
    CONFLICT = "conflict", "Conflicto"
    # Salida
    PENDING = "pending", "Pendiente de envío"
    RETRYING = "retrying", "Reintentando"
    AVAILABLE = "available", "Disponible para consulta"
    DELIVERED = "delivered", "Entregado"
    CONFIRMED = "confirmed", "Confirmado por el ERP"
    DEAD_LETTER = "dead_letter", "Dead-letter"
    # Ambos
    CANCELLED = "cancelled", "Cancelado"


FINAL_STATUSES = (
    MessageStatus.PROCESSED,
    MessageStatus.CONFLICT,
    MessageStatus.DELIVERED,
    MessageStatus.CONFIRMED,
    MessageStatus.CANCELLED,
)


class MessageSource(models.TextChoices):
    API = "api", "API"
    WEBHOOK = "webhook", "Webhook"
    FILE = "file", "Archivo"
    MES = "mes", "MES"
    SQLSERVER = "sqlserver", "SQL Server"


class IntegrationMessage(models.Model):
    """Un mensaje que entró o salió. La identidad no cambia; solo avanza su estado."""

    entity_type = "integration_message"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Orden total de salida para el cursor del ERP (no se expone como identificador).
    seq = models.BigIntegerField("secuencia", unique=True)
    company = _company()
    plant = models.ForeignKey(
        Plant,
        verbose_name="planta",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="messages",
    )
    direction = models.CharField("dirección", max_length=10)
    message_type = models.CharField("tipo", max_length=20, choices=MessageType.choices)
    source = models.CharField("canal", max_length=10, choices=MessageSource.choices)
    system = models.CharField("sistema externo", max_length=SYSTEM_MAX)
    external_id = models.CharField("identificador externo", max_length=EXTERNAL_MAX)
    # SHA-256 de sistema + identificador externo + tipo (decisión 6).
    idempotency_key = models.CharField("clave de idempotencia", max_length=64)
    # Orden de procesamiento dentro de una misma orden o equipo (por ejemplo el número externo).
    ordering_key = models.CharField("clave de orden", max_length=EXTERNAL_MAX, blank=True)
    revision = models.PositiveIntegerField("revisión", null=True, blank=True)
    payload_sha256 = models.CharField("SHA-256 del contenido", max_length=64)
    payload_ref = models.ForeignKey(
        StoredFile,
        verbose_name="contenido cifrado",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    summary = models.JSONField("resumen redactado", default=dict)
    mapping = models.ForeignKey(
        MappingProfile,
        verbose_name="versión de mapeo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    status = models.CharField("estado", max_length=12, choices=MessageStatus.choices)
    errors = models.JSONField("errores", default=list, blank=True)
    entity_type_ref = models.CharField("tipo de registro", max_length=40, blank=True)
    entity_id_ref = models.UUIDField("registro", null=True, blank=True)
    duplicate_of = models.ForeignKey(
        "self",
        verbose_name="conflicto con",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    correlation_id = models.CharField("correlación", max_length=CORRELATION_MAX)
    attempts = models.PositiveSmallIntegerField("intentos", default=0)
    next_attempt_at = models.DateTimeField("próximo intento", null=True, blank=True)
    received_at = models.DateTimeField("recibido o creado", auto_now_add=True)
    processed_at = models.DateTimeField("procesado o entregado", null=True, blank=True)
    confirmed_at = models.DateTimeField("confirmado", null=True, blank=True)
    cancelled_at = models.DateTimeField("cancelado", null=True, blank=True)
    cancelled_by = _actor("cancelado por")
    cancel_reason = models.CharField("motivo de cancelación", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "mensaje de integración"
        verbose_name_plural = "mensajes de integración"
        ordering = ["-received_at"]
        default_permissions = ()
        constraints = [
            # Una sola versión válida por sistema + identificador + tipo; los conflictos quedan
            # aparte para revisarlos.
            models.UniqueConstraint(
                fields=["company", "direction", "idempotency_key"],
                condition=~Q(status="conflict"),
                name="int_msg_once",
            ),
            models.UniqueConstraint(
                fields=["company", "direction", "idempotency_key", "payload_sha256"],
                name="int_msg_conflict_once",
            ),
            models.UniqueConstraint(fields=["id", "company"], name="int_msg_id_company_uniq"),
            models.CheckConstraint(
                condition=Q(direction__in=["inbound", "outbound"]), name="int_msg_direction"
            ),
            _choices("int_msg_type_valid", "message_type", MessageType),
            _choices("int_msg_status_valid", "status", MessageStatus),
            _choices("int_msg_source_valid", "source", MessageSource),
            models.CheckConstraint(
                condition=Q(direction="inbound", message_type__in=INBOUND_TYPES)
                | Q(direction="outbound", message_type__in=OUTBOUND_TYPES),
                name="int_msg_type_direction",
            ),
            models.CheckConstraint(
                condition=Q(
                    direction="inbound",
                    status__in=["processed", "rejected", "conflict", "cancelled"],
                )
                | Q(
                    direction="outbound",
                    status__in=[
                        "pending",
                        "retrying",
                        "available",
                        "delivered",
                        "confirmed",
                        "dead_letter",
                        "cancelled",
                    ],
                ),
                name="int_msg_status_direction",
            ),
            models.CheckConstraint(
                condition=Q(idempotency_key__regex=HASH_RE) & Q(payload_sha256__regex=HASH_RE),
                name="int_msg_hashes",
            ),
            models.CheckConstraint(condition=~Q(correlation_id=""), name="int_msg_correlation"),
            models.CheckConstraint(
                condition=Q(attempts__lte=MAX_ATTEMPTS), name="int_msg_attempts_max"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="cancelled") & Q(cancelled_at__isnull=False) & ~Q(cancel_reason="")
                )
                | (~Q(status="cancelled") & Q(cancelled_at__isnull=True)),
                name="int_msg_cancel",
            ),
            models.CheckConstraint(
                condition=~Q(status="conflict") | Q(duplicate_of__isnull=False),
                name="int_msg_conflict_ref",
            ),
        ]
        indexes = [
            models.Index(fields=["company", "received_at"], name="int_msg_company_idx"),
            models.Index(fields=["integration", "status"], name="int_msg_status_idx"),
            models.Index(fields=["correlation_id"], name="int_msg_correlation_idx"),
            models.Index(fields=["integration", "message_type", "seq"], name="int_msg_cursor_idx"),
            models.Index(fields=["status", "next_attempt_at"], name="int_msg_due_idx"),
            models.Index(fields=["entity_id_ref"], name="int_msg_entity_idx"),
        ]


class AttemptOutcome(models.TextChoices):
    SUCCESS = "success", "Correcto"
    RETRYABLE = "retryable", "Error temporal"
    PERMANENT = "permanent", "Error permanente"


class DeliveryAttempt(models.Model):
    """Un intento de procesar (entrada) o entregar (salida) un mensaje. Solo inserción."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    message = models.ForeignKey(
        IntegrationMessage,
        verbose_name="mensaje",
        on_delete=models.CASCADE,
        related_name="delivery_attempts",
    )
    number = models.PositiveSmallIntegerField("número")
    outcome = models.CharField("resultado", max_length=10, choices=AttemptOutcome.choices)
    http_status = models.PositiveSmallIntegerField("código HTTP", null=True, blank=True)
    error_code = models.CharField("código de error", max_length=60, blank=True)
    error_message = models.CharField("detalle", max_length=TEXT_MAX, blank=True)
    duration_ms = models.PositiveIntegerField("duración (ms)", default=0)
    mapping = models.ForeignKey(
        MappingProfile,
        verbose_name="versión de mapeo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    actor = _actor("lanzado por")
    started_at = models.DateTimeField("inicio")
    finished_at = models.DateTimeField("fin")

    class Meta:
        verbose_name = "intento de entrega"
        verbose_name_plural = "intentos de entrega"
        ordering = ["message", "number"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["message", "number"], name="int_att_number_uniq"),
            models.CheckConstraint(condition=Q(number__gte=1), name="int_att_number_pos"),
            _choices("int_att_outcome_valid", "outcome", AttemptOutcome),
            models.CheckConstraint(
                condition=Q(finished_at__gte=F("started_at")), name="int_att_range"
            ),
        ]


class DeadLetterResolution(models.TextChoices):
    RETRIED = "retried", "Reintentado"
    CANCELLED = "cancelled", "Cancelado"


class DeadLetter(models.Model):
    """Mensaje que se dejó de reintentar. Una persona lo reintenta o lo cancela con motivo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    message = models.ForeignKey(
        IntegrationMessage,
        verbose_name="mensaje",
        on_delete=models.CASCADE,
        related_name="dead_letters",
    )
    reason_code = models.CharField("código", max_length=60)
    reason = models.CharField("motivo", max_length=TEXT_MAX)
    created_at = models.DateTimeField("enviado a dead-letter", auto_now_add=True)
    resolution = models.CharField(
        "resolución", max_length=10, choices=DeadLetterResolution.choices, blank=True
    )
    resolved_at = models.DateTimeField("resuelto", null=True, blank=True)
    resolved_by = _actor("resuelto por")
    resolution_reason = models.CharField("motivo de la resolución", max_length=TEXT_MAX, blank=True)

    class Meta:
        verbose_name = "mensaje en dead-letter"
        verbose_name_plural = "mensajes en dead-letter"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["message"], condition=Q(resolved_at__isnull=True), name="int_dl_one_open"
            ),
            models.CheckConstraint(
                condition=(Q(resolution="") & Q(resolved_at__isnull=True) & Q(resolution_reason=""))
                | (
                    Q(resolution__in=DeadLetterResolution.values)
                    & Q(resolved_at__isnull=False)
                    & ~Q(resolution_reason="")
                ),
                name="int_dl_resolution",
            ),
        ]


class WebhookSubscription(models.Model):
    """Tipos de salida que el MES empuja por webhook firmado a la URL de la integración."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="subscriptions",
    )
    message_type = models.CharField("tipo", max_length=20, choices=MessageType.choices)
    is_active = models.BooleanField("activa", default=True)
    # Cursor de generación: los registros del MES posteriores a esta marca aún no son mensajes.
    cursor_at = models.DateTimeField("generado hasta")
    created_at = models.DateTimeField("creada", auto_now_add=True)

    class Meta:
        verbose_name = "suscripción de salida"
        verbose_name_plural = "suscripciones de salida"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "message_type"], name="int_sub_type_uniq"
            ),
            models.CheckConstraint(
                condition=Q(message_type__in=OUTBOUND_TYPES), name="int_sub_type_outbound"
            ),
        ]


class ReplayNonce(models.Model):
    """Firma ya usada: la misma solicitud no se acepta dos veces (decisión 3)."""

    id = models.BigAutoField(primary_key=True)
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.CASCADE,
        related_name="+",
    )
    signature = models.CharField("firma", max_length=64)
    seen_at = models.DateTimeField("vista", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "firma usada"
        verbose_name_plural = "firmas usadas"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(fields=["integration", "signature"], name="int_nonce_once"),
            models.CheckConstraint(condition=Q(signature__regex=HASH_RE), name="int_nonce_hash"),
        ]


class FileStatus(models.TextChoices):
    PREVIEW = "preview", "Vista previa"
    IMPORTED = "imported", "Importado"
    CANCELLED = "cancelled", "Cancelado"


class IntegrationFile(models.Model):
    """Archivo JSON o CSV cargado a mano: primero vista previa, luego importación."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    integration = models.ForeignKey(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="+",
    )
    message_type = models.CharField("tipo", max_length=20, choices=MessageType.choices)
    file_name = models.CharField("nombre", max_length=255)
    file_format = models.CharField("formato", max_length=4)
    stored = models.ForeignKey(
        StoredFile,
        verbose_name="original cifrado",
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    sha256 = models.CharField("SHA-256", max_length=64)
    rows = models.PositiveIntegerField("filas")
    status = models.CharField(
        "estado", max_length=10, choices=FileStatus.choices, default=FileStatus.PREVIEW
    )
    counts = models.JSONField("conteos", default=dict, blank=True)
    warnings = models.JSONField("avisos", default=list, blank=True)
    correlation_id = models.CharField("correlación", max_length=CORRELATION_MAX)
    created_at = models.DateTimeField("cargado", auto_now_add=True)
    created_by = _actor("cargado por")
    imported_at = models.DateTimeField("importado", null=True, blank=True)
    imported_by = _actor("importado por")
    expires_at = models.DateTimeField("vence")

    class Meta:
        verbose_name = "archivo de integración"
        verbose_name_plural = "archivos de integración"
        ordering = ["-created_at"]
        default_permissions = ()
        constraints = [
            _choices("int_file_status_valid", "status", FileStatus),
            models.CheckConstraint(
                condition=Q(file_format__in=["csv", "json"]), name="int_file_format"
            ),
            models.CheckConstraint(condition=Q(sha256__regex=HASH_RE), name="int_file_sha"),
            models.CheckConstraint(
                condition=Q(message_type__in=INBOUND_TYPES), name="int_file_inbound"
            ),
        ]


# SQL Server del cliente (ADR-0013) ---------------------------------------------------------

SQL_HOST_RE = r"^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$"
SQL_NAME_MAX = 128


class SqlRunStatus(models.TextChoices):
    OK = "ok", "Correcta"
    PARTIAL = "partial", "Con observaciones"
    ERROR = "error", "Con error"


class SqlRunTrigger(models.TextChoices):
    SCHEDULE = "schedule", "Automática"
    MANUAL = "manual", "Leer ahora"


class SqlServerConnection(models.Model):
    """Conexión de solo lectura con el SQL Server de una empresa y qué columna es cada dato.

    La identidad, la empresa y si está activa viven en su ``IntegrationDefinition`` (tipo
    ``sqlserver``), para que sus mensajes se vean y reintenten en Integraciones como los demás. La
    contraseña se guarda cifrada y nunca vuelve a mostrarse. Aquí no hay SQL: solo el nombre de
    las vistas autorizadas y sus columnas.
    """

    entity_type = "sqlserver_connection"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = _company()
    integration = models.OneToOneField(
        IntegrationDefinition,
        verbose_name="integración",
        on_delete=models.PROTECT,
        related_name="sqlserver",
    )
    host = models.CharField("servidor", max_length=253)
    port = models.PositiveIntegerField("puerto", default=1433)
    database = models.CharField("base de datos", max_length=SQL_NAME_MAX)
    username = models.CharField("usuario", max_length=SQL_NAME_MAX)
    password_cipher = models.BinaryField("contraseña cifrada")
    password_nonce = models.BinaryField("nonce", max_length=12)
    password_key_id = models.CharField("clave de cifrado", max_length=16)
    timezone = models.CharField("zona horaria de las fechas", max_length=64)
    interval_minutes = models.PositiveIntegerField("leer cada (minutos)", default=5)
    max_rows = models.PositiveIntegerField("máximo de filas por vista", default=5000)
    orders_view = models.CharField("vista de órdenes", max_length=257, blank=True)
    components_view = models.CharField("vista de componentes", max_length=257, blank=True)
    materials_view = models.CharField("vista de materiales", max_length=257, blank=True)
    products_view = models.CharField("vista de productos", max_length=257, blank=True)
    # {"order": {"external_no": "NumOrden"}, "component": {...}, "material": {...}, ...}.
    # Un valor que empieza por «=» es fijo: «=KG».
    columns = models.JSONField("columnas", default=dict)
    next_run_at = models.DateTimeField("próxima lectura", null=True, blank=True)
    requested_by = _actor("lectura pedida por")
    failures = models.PositiveIntegerField("fallos seguidos", default=0)
    last_run_at = models.DateTimeField("última lectura", null=True, blank=True)
    last_status = models.CharField(
        "último resultado", max_length=10, choices=SqlRunStatus.choices, blank=True
    )
    last_error = models.CharField("último error", max_length=TEXT_MAX, blank=True)
    created_at = models.DateTimeField("creada", auto_now_add=True)
    updated_at = models.DateTimeField("modificada", auto_now=True)
    created_by = _actor("creada por")
    updated_by = _actor("modificada por")

    class Meta:
        verbose_name = "conexión SQL Server"
        verbose_name_plural = "conexiones SQL Server"
        ordering = ["company", "integration__code"]
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(host__regex=SQL_HOST_RE), name="int_sql_host_valid"),
            models.CheckConstraint(
                condition=Q(port__gte=1, port__lte=65535), name="int_sql_port_valid"
            ),
            models.CheckConstraint(
                condition=Q(interval_minutes__gte=1, interval_minutes__lte=1440),
                name="int_sql_interval_valid",
            ),
            models.CheckConstraint(
                condition=Q(max_rows__gte=1, max_rows__lte=20000), name="int_sql_rows_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.integration.code} · {self.integration.name}"


class SqlServerRecord(models.Model):
    """Último contenido leído de cada registro: solo lo nuevo o cambiado genera un mensaje."""

    id = models.BigAutoField(primary_key=True)
    connection = models.ForeignKey(
        SqlServerConnection,
        verbose_name="conexión",
        on_delete=models.CASCADE,
        related_name="records",
    )
    message_type = models.CharField("tipo", max_length=20, choices=MessageType.choices)
    key = models.CharField("clave", max_length=EXTERNAL_MAX)
    content_hash = models.CharField("SHA-256 del contenido", max_length=64)
    change_no = models.PositiveIntegerField("cambio", default=1)
    # El mensaje se purga a los 90 días; este registro queda.
    message = models.ForeignKey(
        IntegrationMessage,
        verbose_name="mensaje",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField("modificado", auto_now=True)

    class Meta:
        verbose_name = "registro leído de SQL Server"
        verbose_name_plural = "registros leídos de SQL Server"
        default_permissions = ()
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "message_type", "key"], name="int_sql_record_uniq"
            ),
        ]


class SqlServerRun(models.Model):
    """Una lectura: quién la pidió, cuánto leyó, qué cambió y cómo terminó. Sin datos."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        SqlServerConnection,
        verbose_name="conexión",
        on_delete=models.CASCADE,
        related_name="runs",
    )
    trigger = models.CharField("origen", max_length=10, choices=SqlRunTrigger.choices)
    actor = _actor("pedida por")
    started_at = models.DateTimeField("inicio")
    finished_at = models.DateTimeField("fin")
    status = models.CharField("resultado", max_length=10, choices=SqlRunStatus.choices)
    counts = models.JSONField("conteos", default=dict)
    problems = models.JSONField("observaciones", default=list, blank=True)
    correlation_id = models.CharField("correlación", max_length=CORRELATION_MAX)

    class Meta:
        verbose_name = "lectura de SQL Server"
        verbose_name_plural = "lecturas de SQL Server"
        ordering = ["-started_at"]
        default_permissions = ()
        indexes = [models.Index(fields=["connection", "-started_at"], name="int_sql_run_recent")]
        constraints = [
            _choices("int_sql_run_status", "status", SqlRunStatus),
            _choices("int_sql_run_trigger", "trigger", SqlRunTrigger),
        ]
