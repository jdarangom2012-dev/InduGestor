"""Servicios de integraciones: configuración, recepción, salida, reintentos y retención.

Recepción (decisiones 2, 3, 6 y 7)
    La vista autentica la llave y la firma; aquí se calcula la clave de idempotencia (sistema +
    identificador externo + tipo), se guarda el contenido cifrado con un resumen redactado y se
    procesa con la versión de mapeo publicada. Duplicado exacto: el mismo resultado. Mismo
    identificador con otro contenido: conflicto, que no toca el MES.

Salida (decisiones 4 y 5)
    ``generate`` convierte en mensajes las declaraciones de producción y los consumos de las
    órdenes de ese ERP. Con URL de webhooks se entregan firmados (``deliver_due``); sin URL quedan
    disponibles para el cursor del ERP, que los confirma (conciliación). Errores temporales se
    reintentan hasta 8 veces, de 1 minuto a 6 horas; los permanentes pasan a dead-letter.

Todo cambio sensible queda auditado con actor o integración, empresa, planta, entidad,
resultado, motivo y ``correlation_id``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, connection, transaction
from django.db.models import Max, Q
from django.http import HttpRequest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.common.correlation import new_correlation_id
from apps.common.errors import Conflict
from apps.imports.models import StoredFile
from apps.imports.storage import get_storage

from . import mapping, processors, security
from .models import (
    FINAL_STATUSES,
    MAX_ATTEMPTS,
    OUTBOUND_TYPES,
    RETENTION_DAYS,
    AttemptOutcome,
    DeadLetter,
    DeadLetterResolution,
    DeliveryAttempt,
    Direction,
    IntegrationDefinition,
    IntegrationKey,
    IntegrationMessage,
    IntegrationType,
    MappingProfile,
    MappingStatus,
    MessageSource,
    MessageStatus,
    MessageType,
    ReplayNonce,
    WebhookSubscription,
)

log = logging.getLogger(__name__)
Action = AuditEvent.Action
FIRST_DELAY = 60
MAX_DELAY = 6 * 3600
DELIVERY_TIMEOUT = 10
PULL_MAX = 500
NONCE_KEEP = timedelta(minutes=15)
SUMMARY_FIELDS: dict[str, tuple[str, ...]] = {
    MessageType.ORDER: (
        "external_no",
        "plant_code",
        "product_code",
        "quantity",
        "uom",
        "line_code",
    ),
    MessageType.MATERIAL: ("code", "base_uom", "material_type", "active"),
    MessageType.PRODUCT: ("code", "base_uom", "active"),
    MessageType.SCADA_STATE: ("event_id", "line_code", "equipment_code", "state", "started_at"),
    MessageType.SCADA_ALARM: ("alarm_code", "severity", "line_code", "active", "occurred_at"),
    MessageType.PRODUCTION_RESULT: (
        "order_no",
        "external_no",
        "product_code",
        "good_qty",
        "rejected_qty",
        "uom",
        "kind",
    ),
    MessageType.CONSUMPTION: (
        "order_no",
        "external_no",
        "material_code",
        "lot_code",
        "quantity",
        "uom",
    ),
}


# Utilidades --------------------------------------------------------------------------------


def idempotency_key(system: str, external_id: str, message_type: str) -> str:
    text = f"{system.lower()}\x1f{external_id}\x1f{message_type}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    ).encode("utf-8")


def next_seq() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT NEXT VALUE FOR integrations_message_seq")
        return int(cursor.fetchone()[0])


def context_request(
    correlation_id: str, user: Any = None, meta: dict[str, Any] | None = None
) -> HttpRequest:
    """Solicitud mínima para historial y auditoría fuera de una petición HTTP o en nombre de un
    sistema externo (sin usuario: el actor queda vacío y la integración va en el detalle)."""
    request = HttpRequest()
    if meta:
        request.META = {k: v for k, v in meta.items() if k in ("REMOTE_ADDR", "HTTP_USER_AGENT")}
    request.correlation_id = correlation_id  # type: ignore[attr-defined]
    request.user = user if user is not None else AnonymousUser()
    return request


def summarize(message_type: str, data: Any) -> dict[str, Any]:
    """Resumen sin datos sensibles: solo claves y cantidades de la lista del tipo."""
    if not isinstance(data, dict):
        return {}
    summary = {
        key: data[key]
        for key in SUMMARY_FIELDS.get(message_type, ())
        if key in data and isinstance(data[key], str | int | bool | float)
    }
    components = data.get(mapping.LINES_FIELD)
    if isinstance(components, list):
        summary["components"] = len(components)
    return {
        key: (str(value)[:100] if isinstance(value, str) else value)
        for key, value in summary.items()
    }


def _store(company_id: Any, content: Any) -> StoredFile:
    return get_storage().save(company_id, canonical_bytes(content), RETENTION_DAYS)


def load_payload(message: IntegrationMessage) -> Any:
    if message.payload_ref is None:
        raise FileNotFoundError("El contenido ya se eliminó por retención.")
    return json.loads(get_storage().load(message.payload_ref).decode("utf-8"))


def _audit(
    request: HttpRequest | None,
    action: str,
    *,
    integration: IntegrationDefinition | None = None,
    message: IntegrationMessage | None = None,
    outcome: str = AuditEvent.Outcome.SUCCESS,
    changes: dict[str, Any] | None = None,
    **details: Any,
) -> None:
    target = message or integration
    user = getattr(request, "user", None) if request is not None else None
    record(
        request,
        action,
        actor=user,
        entity_type=target.entity_type if target is not None else "integration",
        entity_id=str(target.pk) if target is not None else "",
        company_id=target.company_id if target is not None else None,
        plant_id=getattr(target, "plant_id", None),
        outcome=outcome,
        changes=changes,
        integration=(
            integration.code if integration else message.integration.code if message else ""
        ),
        **details,
    )


# Configuración -----------------------------------------------------------------------------

EDITABLE = ("name", "plant", "endpoint_url", "auth_ref", "outbound_types", "notes")


def create_integration(request: HttpRequest, data: dict[str, Any]) -> IntegrationDefinition:
    with transaction.atomic():
        try:
            with transaction.atomic():
                integration = IntegrationDefinition.objects.create(
                    created_by=request.user, updated_by=request.user, **data
                )
        except IntegrityError:
            raise Conflict(
                "Ya existe una integración con ese código o ese sistema externo.",
                code="duplicate",
            ) from None
        _sync_subscriptions(integration)
        _audit(
            request,
            Action.INTEGRATION_CREATED,
            integration=integration,
            changes={k: {"after": str(v)} for k, v in data.items() if k != "company"},
        )
    return integration


def update_integration(
    request: HttpRequest, integration: IntegrationDefinition, data: dict[str, Any]
) -> IntegrationDefinition:
    with transaction.atomic():
        locked = IntegrationDefinition.objects.select_for_update().get(pk=integration.pk)
        changes: dict[str, Any] = {}
        for name in EDITABLE:
            if name in data and getattr(locked, name) != data[name]:
                changes[name] = {"before": str(getattr(locked, name)), "after": str(data[name])}
                setattr(locked, name, data[name])
        if not changes:
            return locked
        locked.updated_by = request.user
        locked.save()
        _sync_subscriptions(locked)
        _audit(request, Action.INTEGRATION_UPDATED, integration=locked, changes=changes)
    return locked


def _sync_subscriptions(integration: IntegrationDefinition) -> None:
    """Una suscripción por tipo de salida elegido; las demás se desactivan (no se borran)."""
    wanted = set(integration.outbound_types or [])
    now = timezone.now()
    for message_type in OUTBOUND_TYPES:
        sub = WebhookSubscription.objects.filter(
            integration=integration, message_type=message_type
        ).first()
        if message_type in wanted:
            if sub is None:
                WebhookSubscription.objects.create(
                    company_id=integration.company_id,
                    integration=integration,
                    message_type=message_type,
                    cursor_at=now,
                )
            elif not sub.is_active:
                sub.is_active = True
                sub.cursor_at = now
                sub.save(update_fields=["is_active", "cursor_at"])
        elif sub is not None and sub.is_active:
            sub.is_active = False
            sub.save(update_fields=["is_active"])


def _check_sqlserver(integration: IntegrationDefinition) -> None:
    """Solo se activa una conexión completa que responde y es de solo lectura (ADR-0013)."""
    from . import sqlsync

    connection = sqlsync.SqlServerConnection.objects.select_related("integration").get(
        integration=integration
    )
    if sqlsync.validate_config(connection):
        raise Conflict("Completa la configuración antes de activarla.", code="invalid_config")
    failed = [item["detail"] for item in sqlsync.check(connection) if not item["ok"]]
    if failed:
        raise Conflict(" ".join(failed), code="connection_failed")
    sqlsync.after_enabled(connection)


def set_active(
    request: HttpRequest, integration: IntegrationDefinition, active: bool, reason: str
) -> IntegrationDefinition:
    if active and not integration.is_active and integration.type == IntegrationType.SQLSERVER:
        # Antes de la transacción: habla con otro servidor y no debe retener bloqueos.
        _check_sqlserver(integration)
    with transaction.atomic():
        locked = IntegrationDefinition.objects.select_for_update().get(pk=integration.pk)
        if locked.is_active == active:
            return locked
        if (
            active
            and locked.type not in (IntegrationType.BI, IntegrationType.SQLSERVER)
            and security.resolve_secret(locked.auth_ref) is None
        ):
            raise Conflict(
                "El secreto de firma no está disponible en el servidor "
                f"({locked.auth_ref}, al menos {security.MIN_SECRET_LENGTH} caracteres).",
                code="secret_missing",
            )
        locked.is_active = active
        locked.updated_by = request.user
        locked.save(update_fields=["is_active", "updated_by", "updated_at"])
        _audit(
            request,
            Action.INTEGRATION_ENABLED if active else Action.INTEGRATION_DISABLED,
            integration=locked,
            changes={"is_active": {"before": not active, "after": active}},
            reason=reason,
        )
    return locked


def issue_key(
    request: HttpRequest, integration: IntegrationDefinition
) -> tuple[IntegrationKey, str]:
    text = security.new_key()
    now = timezone.now()
    with transaction.atomic():
        IntegrationDefinition.objects.select_for_update().get(pk=integration.pk)
        previous = IntegrationKey.objects.filter(
            integration=integration, revoked_at__isnull=True
        ).first()
        if previous is not None:
            previous.revoked_at = now
            previous.revoked_by = request.user
            previous.save(update_fields=["revoked_at", "revoked_by"])
        key = IntegrationKey.objects.create(
            company_id=integration.company_id,
            integration=integration,
            key_hash=security.hash_key(text),
            prefix=text[:12],
            created_by=request.user,
        )
        _audit(
            request,
            Action.INTEGRATION_KEY_ISSUED,
            integration=integration,
            prefix=key.prefix,
            rotated=previous is not None,
        )
    return key, text


def revoke_key(request: HttpRequest, integration: IntegrationDefinition) -> IntegrationKey | None:
    with transaction.atomic():
        current = (
            IntegrationKey.objects.select_for_update()
            .filter(integration=integration, revoked_at__isnull=True)
            .first()
        )
        if current is None:
            return None
        current.revoked_at = timezone.now()
        current.revoked_by = request.user
        current.save(update_fields=["revoked_at", "revoked_by"])
        _audit(
            request, Action.INTEGRATION_KEY_REVOKED, integration=integration, prefix=current.prefix
        )
    return current


def test_integration(request: HttpRequest, integration: IntegrationDefinition) -> dict[str, Any]:
    """Comprueba secreto, llave y, si hay URL, que el ERP responda a un ping firmado."""
    checks: list[dict[str, Any]] = []
    if integration.type == IntegrationType.BI:
        has_key = IntegrationKey.objects.filter(
            integration=integration, revoked_at__isnull=True
        ).exists()
        checks.append(
            {
                "check": "key",
                "ok": has_key,
                "detail": "Llave de lectura activa."
                if has_key
                else "Genera la llave para que la herramienta de BI lea.",
            }
        )
        result = {"ok": has_key, "checks": checks}
        _audit(
            request,
            Action.INTEGRATION_TESTED,
            integration=integration,
            outcome=AuditEvent.Outcome.SUCCESS if has_key else AuditEvent.Outcome.FAILURE,
            checks=[{"check": "key", "ok": has_key}],
        )
        return result
    if integration.type == IntegrationType.SQLSERVER:
        from . import sqlsync

        checks = sqlsync.check(
            sqlsync.SqlServerConnection.objects.select_related("integration").get(
                integration=integration
            )
        )
        result = {"ok": all(item["ok"] for item in checks), "checks": checks}
        _audit(
            request,
            Action.INTEGRATION_TESTED,
            integration=integration,
            outcome=AuditEvent.Outcome.SUCCESS if result["ok"] else AuditEvent.Outcome.FAILURE,
            checks=[{"check": c["check"], "ok": c["ok"]} for c in checks],
        )
        return result
    secret = security.resolve_secret(integration.auth_ref)
    checks.append(
        {
            "check": "secret",
            "ok": secret is not None,
            "detail": "Secreto disponible."
            if secret
            else f"Falta {integration.auth_ref} en el servidor.",
        }
    )
    has_key = IntegrationKey.objects.filter(
        integration=integration, revoked_at__isnull=True
    ).exists()
    if integration.direction != Direction.OUTBOUND:
        checks.append(
            {
                "check": "key",
                "ok": has_key,
                "detail": "Llave activa."
                if has_key
                else "Genera la llave para que el sistema externo envíe.",
            }
        )
    if integration.endpoint_url:
        if secret is None:
            checks.append(
                {"check": "endpoint", "ok": False, "detail": "Sin secreto no se firma el ping."}
            )
        else:
            body = canonical_bytes({"type": "ping", "integration": integration.code})
            status_code, problem, elapsed = _post(
                integration, secret, body, "ping", new_correlation_id()
            )
            ok = status_code is not None and 200 <= status_code < 300
            checks.append(
                {
                    "check": "endpoint",
                    "ok": ok,
                    "detail": f"Respondió {status_code} en {elapsed} ms."
                    if status_code
                    else problem,
                }
            )
    result = {"ok": all(item["ok"] for item in checks), "checks": checks}
    _audit(
        request,
        Action.INTEGRATION_TESTED,
        integration=integration,
        outcome=AuditEvent.Outcome.SUCCESS if result["ok"] else AuditEvent.Outcome.FAILURE,
        checks=[{"check": c["check"], "ok": c["ok"]} for c in checks],
    )
    return result


# Mapeos ------------------------------------------------------------------------------------


def save_draft(
    request: HttpRequest,
    integration: IntegrationDefinition,
    message_type: str,
    definition: dict[str, Any],
    summary: str,
) -> MappingProfile:
    problems = mapping.validate_definition(message_type, definition)
    if problems:
        from rest_framework.exceptions import ValidationError

        raise ValidationError({"definition": problems})
    with transaction.atomic():
        IntegrationDefinition.objects.select_for_update().get(pk=integration.pk)
        draft = MappingProfile.objects.filter(
            integration=integration, message_type=message_type, status=MappingStatus.DRAFT
        ).first()
        if draft is None:
            last = (
                MappingProfile.objects.filter(
                    integration=integration, message_type=message_type
                ).aggregate(n=Max("version_no"))["n"]
                or 0
            )
            draft = MappingProfile.objects.create(
                company_id=integration.company_id,
                integration=integration,
                message_type=message_type,
                version_no=last + 1,
                definition=definition,
                change_summary=summary,
                created_by=request.user,
            )
        else:
            draft.definition = definition
            draft.change_summary = summary
            draft.save(update_fields=["definition", "change_summary"])
        _audit(
            request,
            Action.INTEGRATION_MAPPING_CHANGED,
            integration=integration,
            message_type=message_type,
            version_no=draft.version_no,
        )
    return draft


def publish_mapping(request: HttpRequest, profile: MappingProfile) -> MappingProfile:
    with transaction.atomic():
        locked = MappingProfile.objects.select_for_update().get(pk=profile.pk)
        if locked.status != MappingStatus.DRAFT:
            raise Conflict("Solo se publica un borrador.", code="invalid_transition")
        problems = mapping.validate_definition(locked.message_type, locked.definition)
        if problems:
            raise Conflict(
                "La definición tiene errores: " + "; ".join(problems[:3]), code="invalid_definition"
            )
        now = timezone.now()
        previous = MappingProfile.objects.select_for_update().filter(
            integration_id=locked.integration_id,
            message_type=locked.message_type,
            status=MappingStatus.PUBLISHED,
        )
        previous.update(status=MappingStatus.RETIRED, retired_at=now)
        locked.status = MappingStatus.PUBLISHED
        locked.published_at = now
        locked.published_by = request.user
        locked.save(update_fields=["status", "published_at", "published_by"])
        _audit(
            request,
            Action.INTEGRATION_MAPPING_PUBLISHED,
            integration=locked.integration,
            message_type=locked.message_type,
            version_no=locked.version_no,
        )
    return locked


def retire_mapping(request: HttpRequest, profile: MappingProfile, reason: str) -> MappingProfile:
    with transaction.atomic():
        locked = MappingProfile.objects.select_for_update().get(pk=profile.pk)
        if locked.status != MappingStatus.PUBLISHED:
            raise Conflict("Solo se retira la versión publicada.", code="invalid_transition")
        locked.status = MappingStatus.RETIRED
        locked.retired_at = timezone.now()
        locked.save(update_fields=["status", "retired_at"])
        _audit(
            request,
            Action.INTEGRATION_MAPPING_RETIRED,
            integration=locked.integration,
            message_type=locked.message_type,
            version_no=locked.version_no,
            reason=reason,
        )
    return locked


def discard_draft(request: HttpRequest, profile: MappingProfile) -> None:
    with transaction.atomic():
        locked = MappingProfile.objects.select_for_update().get(pk=profile.pk)
        if locked.status != MappingStatus.DRAFT:
            raise Conflict("Solo se descarta un borrador.", code="invalid_transition")
        version = locked.version_no
        locked.delete()
        _audit(
            request,
            Action.INTEGRATION_MAPPING_CHANGED,
            integration=profile.integration,
            message_type=profile.message_type,
            version_no=version,
            discarded=True,
        )


def published_mapping(
    integration: IntegrationDefinition, message_type: str
) -> MappingProfile | None:
    return MappingProfile.objects.filter(
        integration=integration, message_type=message_type, status=MappingStatus.PUBLISHED
    ).first()


# Autenticación de entrada ------------------------------------------------------------------


class AuthFailed(Exception):
    def __init__(self, code: str, message: str, status: int = 401) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def authenticate(
    request: HttpRequest, body: bytes, *, code: str | None = None, purpose: str = Direction.INBOUND
) -> IntegrationDefinition:
    """Llave + firma + anti-replay. Cualquier rechazo queda auditado sin la llave ni la firma."""
    header = request.META.get("HTTP_AUTHORIZATION", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    integration: IntegrationDefinition | None = None
    try:
        if scheme != "Bearer" or not value.startswith(security.KEY_PREFIX) or len(value) > 128:
            raise AuthFailed("invalid_key", "Llave de integración no válida.")
        key = (
            IntegrationKey.objects.select_related("integration")
            .filter(key_hash=security.hash_key(value), revoked_at__isnull=True)
            .first()
        )
        if key is None:
            raise AuthFailed("invalid_key", "Llave de integración no válida.")
        integration = key.integration
        if code is not None and integration.code != code:
            raise AuthFailed("invalid_key", "Llave de integración no válida.")
        if not integration.is_active:
            raise AuthFailed("integration_inactive", "La integración está desactivada.", 403)
        if integration.type == IntegrationType.BI:
            raise AuthFailed("wrong_type", "La llave es de solo lectura para BI.", 403)
        if integration.direction not in (purpose, Direction.BOTH):
            raise AuthFailed("direction", "La integración no admite esta dirección.", 403)
        secret = security.resolve_secret(integration.auth_ref)
        if secret is None:
            raise AuthFailed("secret_missing", "La integración no tiene secreto configurado.", 503)
        try:
            signature = security.verify(secret, request.META, body)
        except security.SignatureError as exc:
            raise AuthFailed(exc.code, exc.message) from None
        try:
            with transaction.atomic():
                ReplayNonce.objects.create(integration=integration, signature=signature)
        except IntegrityError:
            raise AuthFailed("replay", "La solicitud ya se recibió (anti-replay).", 409) from None
        IntegrationKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return integration
    except AuthFailed as exc:
        record(
            request,
            Action.INTEGRATION_AUTH_FAILED,
            entity_type="integration",
            entity_id=str(integration.pk) if integration else "",
            company_id=integration.company_id if integration else None,
            outcome=AuditEvent.Outcome.DENIED,
            reason_code=exc.code,
        )
        raise


def authenticate_bi(request: HttpRequest) -> IntegrationDefinition:
    """Llave de una integración tipo BI (Sprint 16, decisión 10): solo lectura, sin firma.

    La llave identifica la empresa; cada rechazo queda auditado sin la llave.
    """
    header = request.META.get("HTTP_AUTHORIZATION", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    integration: IntegrationDefinition | None = None
    try:
        if scheme != "Bearer" or not value.startswith(security.KEY_PREFIX) or len(value) > 128:
            raise AuthFailed("invalid_key", "Llave de integración no válida.")
        key = (
            IntegrationKey.objects.select_related("integration")
            .filter(key_hash=security.hash_key(value), revoked_at__isnull=True)
            .first()
        )
        if key is None:
            raise AuthFailed("invalid_key", "Llave de integración no válida.")
        integration = key.integration
        if integration.type != IntegrationType.BI:
            raise AuthFailed("wrong_type", "La llave no es de una integración de BI.", 403)
        if not integration.is_active:
            raise AuthFailed("integration_inactive", "La integración está desactivada.", 403)
        IntegrationKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return integration
    except AuthFailed as exc:
        record(
            request,
            Action.INTEGRATION_AUTH_FAILED,
            entity_type="integration",
            entity_id=str(integration.pk) if integration else "",
            company_id=integration.company_id if integration else None,
            outcome=AuditEvent.Outcome.DENIED,
            reason_code=exc.code,
        )
        raise


# Recepción ---------------------------------------------------------------------------------


@dataclass
class Received:
    message: IntegrationMessage
    status: int
    duplicate: bool = False


def _last_revision(integration: IntegrationDefinition, ordering_key: str) -> int | None:
    if not ordering_key:
        return None
    return IntegrationMessage.objects.filter(
        integration=integration,
        direction=Direction.INBOUND,
        message_type=MessageType.ORDER,
        ordering_key=ordering_key,
        status=MessageStatus.PROCESSED,
    ).aggregate(n=Max("revision"))["n"]


def _next_attempt(message: IntegrationMessage) -> int:
    """Número del próximo intento: sigue contando después de un reintento manual."""
    last = DeliveryAttempt.objects.filter(message=message).aggregate(n=Max("number"))["n"]
    return (last or 0) + 1


def _process(
    request: HttpRequest,
    message: IntegrationMessage,
    data: dict[str, Any],
    actor: Any = None,
) -> IntegrationMessage:
    """Mapea y aplica el mensaje en un punto de guardado; registra el intento."""
    integration = message.integration
    profile = published_mapping(integration, message.message_type)
    started = timezone.now()
    clock = time.monotonic()
    resolver = mapping.Resolver(integration.company_id, integration.system)
    outcome = AttemptOutcome.SUCCESS
    error_code = error_message = ""
    mapped, problems, ignored = mapping.apply(
        message.message_type, profile.definition if profile else None, data, resolver
    )
    ordering_key = (
        str(mapped.get("external_no", ""))[:100]
        if message.message_type == MessageType.ORDER
        else ""
    )
    result: processors.Outcome | None = None
    errors = list(problems)
    if not errors:
        try:
            actor_user = getattr(request, "user", None)
            if actor_user is None or not actor_user.is_authenticated:
                # Sistema externo: sin usuario; historial y auditoría llevan la integración.
                request = context_request(message.correlation_id, meta=request.META)
                request.user = None  # type: ignore[assignment]
            with transaction.atomic():
                result = processors.process(
                    request,
                    integration,
                    message.message_type,
                    mapped,
                    message.revision,
                    _last_revision(integration, ordering_key),
                )
        except processors.Rejected as exc:
            errors = exc.errors
        except Exception:
            log.exception("Error inesperado al procesar el mensaje %s", message.pk)
            errors = [mapping.error("", "internal_error", "Error interno al procesar el mensaje.")]
            outcome = AttemptOutcome.RETRYABLE
    if errors:
        if outcome == AttemptOutcome.SUCCESS:
            outcome = AttemptOutcome.PERMANENT
        error_code = errors[0]["code"]
        error_message = errors[0]["message"]
    warnings = [
        mapping.error(name, "ignored_field", "Campo externo sin mapeo: se ignoró.")
        for name in ignored
    ]
    message.mapping = profile
    message.ordering_key = ordering_key or message.ordering_key
    message.summary = summarize(message.message_type, mapped)
    message.errors = (errors + warnings)[:50]
    message.attempts = min(message.attempts + 1, MAX_ATTEMPTS)
    if result is not None:
        message.status = MessageStatus.PROCESSED
        message.processed_at = timezone.now()
        message.entity_type_ref = result.entity_type
        message.entity_id_ref = result.entity_id
        message.plant_id = result.plant_id or message.plant_id
        if result.note:
            message.summary["result"] = result.note[:200]
    else:
        message.status = MessageStatus.REJECTED
    message.save()
    DeliveryAttempt.objects.create(
        company_id=message.company_id,
        message=message,
        number=_next_attempt(message),
        outcome=outcome,
        error_code=error_code[:60],
        error_message=error_message[:500],
        duration_ms=int((time.monotonic() - clock) * 1000),
        mapping=profile,
        actor=actor,
        started_at=started,
        finished_at=timezone.now(),
    )
    return message


def receive(
    request: HttpRequest,
    integration: IntegrationDefinition,
    message_type: str,
    external_id: str,
    data: dict[str, Any],
    *,
    source: str = MessageSource.API,
    revision: int | None = None,
    correlation_id: str | None = None,
) -> Received:
    """Guarda y procesa un mensaje de entrada (idempotente)."""
    key = idempotency_key(integration.system, external_id, message_type)
    digest = hashlib.sha256(canonical_bytes(data)).hexdigest()
    correlation = correlation_id or getattr(request, "correlation_id", "") or new_correlation_id()
    request.correlation_id = correlation  # type: ignore[attr-defined]
    with transaction.atomic():
        IntegrationDefinition.objects.select_for_update().get(pk=integration.pk)
        existing = (
            IntegrationMessage.objects.filter(
                company_id=integration.company_id,
                direction=Direction.INBOUND,
                idempotency_key=key,
            )
            .exclude(status=MessageStatus.CONFLICT)
            .first()
        )
        if existing is not None:
            if existing.payload_sha256 == digest:
                return Received(existing, 200, duplicate=True)
            conflict = IntegrationMessage.objects.filter(
                company_id=integration.company_id,
                direction=Direction.INBOUND,
                idempotency_key=key,
                payload_sha256=digest,
            ).first()
            if conflict is None:
                conflict = IntegrationMessage.objects.create(
                    seq=next_seq(),
                    company_id=integration.company_id,
                    plant_id=existing.plant_id,
                    integration=integration,
                    direction=Direction.INBOUND,
                    message_type=message_type,
                    source=source,
                    system=integration.system,
                    external_id=external_id,
                    idempotency_key=key,
                    revision=revision,
                    payload_sha256=digest,
                    payload_ref=_store(integration.company_id, data),
                    summary=summarize(message_type, data),
                    status=MessageStatus.CONFLICT,
                    errors=[
                        mapping.error(
                            "external_id",
                            "idempotency_conflict",
                            "El mismo identificador llegó antes con otro contenido; no se aplicó.",
                        )
                    ],
                    duplicate_of=existing,
                    correlation_id=correlation,
                )
                _audit(
                    request,
                    Action.INTEGRATION_MESSAGE_RECEIVED,
                    message=conflict,
                    outcome=AuditEvent.Outcome.FAILURE,
                    status="conflict",
                    external_id=external_id,
                )
            return Received(conflict, 409)
        message = IntegrationMessage(
            seq=next_seq(),
            company_id=integration.company_id,
            plant_id=integration.plant_id,
            integration=integration,
            direction=Direction.INBOUND,
            message_type=message_type,
            source=source,
            system=integration.system,
            external_id=external_id,
            idempotency_key=key,
            revision=revision,
            payload_sha256=digest,
            payload_ref=_store(integration.company_id, data),
            status=MessageStatus.REJECTED,
            correlation_id=correlation,
        )
        message.save()
        message = _process(request, message, data)
        _audit(
            request,
            Action.INTEGRATION_MESSAGE_RECEIVED,
            message=message,
            outcome=(
                AuditEvent.Outcome.SUCCESS
                if message.status == MessageStatus.PROCESSED
                else AuditEvent.Outcome.FAILURE
            ),
            status=message.status,
            message_type=message_type,
            external_id=external_id,
        )
    return Received(message, 201 if message.status == MessageStatus.PROCESSED else 422)


# Reintento, cancelación y contenido --------------------------------------------------------


def retry(request: HttpRequest, message: IntegrationMessage, reason: str) -> IntegrationMessage:
    with transaction.atomic():
        locked = (
            IntegrationMessage.objects.select_for_update(of=("self",))
            .select_related("integration")
            .get(pk=message.pk)
        )
        before = locked.status
        if locked.direction == Direction.INBOUND:
            if locked.status != MessageStatus.REJECTED:
                raise Conflict("Solo se reintenta un mensaje rechazado.", code="invalid_transition")
            if locked.attempts >= MAX_ATTEMPTS:
                raise Conflict("El mensaje llegó al máximo de 8 intentos.", code="max_attempts")
            data = load_payload(locked)
            request.correlation_id = locked.correlation_id  # type: ignore[attr-defined]
            actor = request.user if request.user.is_authenticated else None
            locked = _process(request, locked, data, actor=actor)
        else:
            if locked.status != MessageStatus.DEAD_LETTER:
                raise Conflict(
                    "Solo se reintenta un mensaje en dead-letter.", code="invalid_transition"
                )
            DeadLetter.objects.filter(message=locked, resolved_at__isnull=True).update(
                resolution=DeadLetterResolution.RETRIED,
                resolved_at=timezone.now(),
                resolved_by=request.user,
                resolution_reason=reason,
            )
            locked.status = MessageStatus.PENDING
            locked.attempts = 0
            locked.next_attempt_at = timezone.now()
            locked.save(update_fields=["status", "attempts", "next_attempt_at"])
        _audit(
            request,
            Action.INTEGRATION_MESSAGE_RETRIED,
            message=locked,
            changes={"status": {"before": before, "after": locked.status}},
            reason=reason,
        )
    return locked


def cancel(request: HttpRequest, message: IntegrationMessage, reason: str) -> IntegrationMessage:
    with transaction.atomic():
        locked = (
            IntegrationMessage.objects.select_for_update(of=("self",))
            .select_related("integration")
            .get(pk=message.pk)
        )
        allowed = (
            (MessageStatus.REJECTED,)
            if locked.direction == Direction.INBOUND
            else (
                MessageStatus.PENDING,
                MessageStatus.RETRYING,
                MessageStatus.DEAD_LETTER,
                MessageStatus.AVAILABLE,
            )
        )
        if locked.status not in allowed:
            raise Conflict(
                f"Un mensaje «{locked.get_status_display()}» no se cancela.",
                code="invalid_transition",
            )
        before = locked.status
        now = timezone.now()
        DeadLetter.objects.filter(message=locked, resolved_at__isnull=True).update(
            resolution=DeadLetterResolution.CANCELLED,
            resolved_at=now,
            resolved_by=request.user,
            resolution_reason=reason,
        )
        locked.status = MessageStatus.CANCELLED
        locked.cancelled_at = now
        locked.cancelled_by = request.user
        locked.cancel_reason = reason
        locked.next_attempt_at = None
        locked.save(
            update_fields=[
                "status",
                "cancelled_at",
                "cancelled_by",
                "cancel_reason",
                "next_attempt_at",
            ]
        )
        _audit(
            request,
            Action.INTEGRATION_MESSAGE_CANCELLED,
            message=locked,
            changes={"status": {"before": before, "after": "cancelled"}},
            reason=reason,
        )
    return locked


def view_payload(request: HttpRequest, message: IntegrationMessage, reason: str) -> Any:
    content = load_payload(message)
    _audit(request, Action.INTEGRATION_PAYLOAD_VIEWED, message=message, reason=reason)
    return content


# Salida ------------------------------------------------------------------------------------


def _origin_correlation(order_id: Any) -> str:
    found = (
        IntegrationMessage.objects.filter(
            direction=Direction.INBOUND,
            message_type=MessageType.ORDER,
            entity_id_ref=order_id,
            status=MessageStatus.PROCESSED,
        )
        .order_by("received_at")
        .values_list("correlation_id", flat=True)
        .first()
    )
    return found or new_correlation_id()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _qty(value: Any) -> str:
    return format(value.normalize(), "f") if value is not None else "0"


def result_payload(declaration: Any) -> dict[str, Any]:
    run = declaration.run
    order = run.order
    return {
        "declaration_id": str(declaration.pk),
        "order_no": order.order_no,
        "external_no": order.external_no,
        "plant_code": run.plant.code,
        "line_code": run.line.code,
        "product_code": order.product.code,
        "batch_code": run.batch.code if run.batch_id else None,
        "kind": declaration.kind,
        "corrects": str(declaration.corrects_id) if declaration.corrects_id else None,
        "cycle_no": declaration.cycle_no,
        "good_qty": _qty(declaration.good_qty),
        "rejected_qty": _qty(declaration.rejected_qty),
        "rework_qty": _qty(declaration.rework_qty),
        "uom": declaration.uom.code,
        "declared_at": _iso(declaration.created_at),
    }


def consumption_payload(consumption: Any) -> dict[str, Any]:
    order = consumption.run.order if consumption.run_id else None
    return {
        "consumption_id": str(consumption.pk),
        "order_no": order.order_no if order else None,
        "external_no": order.external_no if order else None,
        "plant_code": consumption.plant.code,
        "material_code": consumption.material.code,
        "lot_code": consumption.lot.lot_code if consumption.lot_id else None,
        "quantity": _qty(consumption.quantity),
        "uom": consumption.material.base_uom.code,
        "reverses": str(consumption.reverses_id) if consumption.reverses_id else None,
        "recorded_at": _iso(consumption.recorded_at),
    }


def _outbound(
    integration: IntegrationDefinition,
    message_type: str,
    external_id: str,
    payload: dict,
    plant_id: Any,
    order_id: Any,
    ordering_key: str,
) -> IntegrationMessage | None:
    key = idempotency_key(integration.system, external_id, message_type)
    if IntegrationMessage.objects.filter(
        company_id=integration.company_id, direction=Direction.OUTBOUND, idempotency_key=key
    ).exists():
        return None
    status = MessageStatus.PENDING if integration.endpoint_url else MessageStatus.AVAILABLE
    return IntegrationMessage.objects.create(
        seq=next_seq(),
        company_id=integration.company_id,
        plant_id=plant_id,
        integration=integration,
        direction=Direction.OUTBOUND,
        message_type=message_type,
        source=MessageSource.MES,
        system=integration.system,
        external_id=external_id,
        idempotency_key=key,
        ordering_key=ordering_key,
        payload_sha256=hashlib.sha256(canonical_bytes(payload)).hexdigest(),
        payload_ref=_store(integration.company_id, payload),
        summary=summarize(message_type, payload),
        status=status,
        correlation_id=_origin_correlation(order_id),
        next_attempt_at=timezone.now() if status == MessageStatus.PENDING else None,
        entity_type_ref="production_declaration"
        if message_type == MessageType.PRODUCTION_RESULT
        else "material_consumption",
        entity_id_ref=external_id,
    )


def generate(now: datetime | None = None) -> int:
    """Crea los mensajes de salida pendientes de cada suscripción activa (idempotente)."""
    from apps.execution.models import ProductionDeclaration
    from apps.inventory.models import MaterialConsumption

    now = now or timezone.now()
    created = 0
    subs = WebhookSubscription.objects.filter(
        is_active=True, integration__is_active=True
    ).select_related("integration")
    for sub in subs:
        integration = sub.integration
        # Margen de 5 s: un registro confirmado justo antes del corte entra en la próxima ronda.
        upto = now - timedelta(seconds=5)
        with transaction.atomic():
            locked = WebhookSubscription.objects.select_for_update().get(pk=sub.pk)
            if locked.message_type == MessageType.PRODUCTION_RESULT:
                rows = (
                    ProductionDeclaration.objects.filter(
                        company_id=integration.company_id,
                        run__order__source_system=integration.system,
                        created_at__gte=locked.cursor_at - timedelta(seconds=5),
                        created_at__lt=upto,
                    )
                    .select_related(
                        "run__order__product", "run__plant", "run__line", "run__batch", "uom"
                    )
                    .order_by("created_at")
                )
                for row in rows.iterator(chunk_size=200):
                    if _outbound(
                        integration,
                        MessageType.PRODUCTION_RESULT,
                        str(row.pk),
                        result_payload(row),
                        row.run.plant_id,
                        row.run.order_id,
                        row.run.order.order_no,
                    ):
                        created += 1
            else:
                rows = (
                    MaterialConsumption.objects.filter(
                        company_id=integration.company_id,
                        run__order__source_system=integration.system,
                        recorded_at__gte=locked.cursor_at - timedelta(seconds=5),
                        recorded_at__lt=upto,
                    )
                    .select_related("run__order", "plant", "material__base_uom", "lot")
                    .order_by("recorded_at")
                )
                for row in rows.iterator(chunk_size=200):
                    if _outbound(
                        integration,
                        MessageType.CONSUMPTION,
                        str(row.pk),
                        consumption_payload(row),
                        row.plant_id,
                        row.run.order_id,
                        row.run.order.order_no,
                    ):
                        created += 1
            if upto > locked.cursor_at:
                locked.cursor_at = upto
                locked.save(update_fields=["cursor_at"])
    return created


def backoff(attempt: int) -> int:
    """Espera antes del intento ``attempt + 1``: 1 min, 2, 4… hasta 6 h, con variación de ±20 %."""
    base = min(FIRST_DELAY * 2 ** max(attempt - 1, 0), MAX_DELAY)
    return int(min(base * random.uniform(0.8, 1.2), MAX_DELAY))


def _post(
    integration: IntegrationDefinition,
    secret: bytes,
    body: bytes,
    message_id: str,
    correlation: str,
) -> tuple[int | None, str, int]:
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "InduGestor-Integrations/1",
        "X-IG-Message-Id": message_id,
        "X-Correlation-ID": correlation,
        **security.signature_headers(secret, body),
    }
    request = urllib.request.Request(
        integration.endpoint_url, data=body, headers=headers, method="POST"
    )
    clock = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=DELIVERY_TIMEOUT) as response:
            response.read(1024)
            return response.status, "", int((time.monotonic() - clock) * 1000)
    except urllib.error.HTTPError as exc:
        return exc.code, f"HTTP {exc.code}", int((time.monotonic() - clock) * 1000)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return (
            None,
            f"Sin conexión: {type(reason).__name__}",
            int((time.monotonic() - clock) * 1000),
        )


def _dead(message: IntegrationMessage, code: str, reason: str) -> None:
    message.status = MessageStatus.DEAD_LETTER
    message.next_attempt_at = None
    DeadLetter.objects.create(
        company_id=message.company_id, message=message, reason_code=code[:60], reason=reason[:500]
    )
    _audit(
        context_request(message.correlation_id),
        Action.INTEGRATION_MESSAGE_DEAD,
        message=message,
        outcome=AuditEvent.Outcome.FAILURE,
        reason_code=code,
        attempts=message.attempts,
    )


def deliver(message: IntegrationMessage) -> IntegrationMessage:
    """Un intento de entrega por webhook firmado."""
    integration = message.integration
    started = timezone.now()
    secret = security.resolve_secret(integration.auth_ref)
    number = message.attempts + 1
    attempt_no = _next_attempt(message)
    if secret is None or not integration.endpoint_url:
        status_code, problem, elapsed = None, "Falta el secreto o la URL de la integración.", 0
        outcome = AttemptOutcome.PERMANENT
    else:
        body = canonical_bytes(
            {
                "contract": integration.contract_version,
                "type": message.message_type,
                "message_id": str(message.pk),
                "correlation_id": message.correlation_id,
                "data": load_payload(message),
            }
        )
        status_code, problem, elapsed = _post(
            integration, secret, body, str(message.pk), message.correlation_id
        )
        if status_code is not None and 200 <= status_code < 300:
            outcome = AttemptOutcome.SUCCESS
        elif status_code is None or status_code in (408, 429) or status_code >= 500:
            outcome = AttemptOutcome.RETRYABLE
        else:
            outcome = AttemptOutcome.PERMANENT
    DeliveryAttempt.objects.create(
        company_id=message.company_id,
        message=message,
        number=attempt_no,
        outcome=outcome,
        http_status=status_code,
        error_code=""
        if outcome == AttemptOutcome.SUCCESS
        else (f"http_{status_code}" if status_code else "network_error"),
        error_message=problem[:500],
        duration_ms=elapsed,
        started_at=started,
        finished_at=timezone.now(),
    )
    message.attempts = number
    if outcome == AttemptOutcome.SUCCESS:
        message.status = MessageStatus.DELIVERED
        message.processed_at = timezone.now()
        message.next_attempt_at = None
    elif outcome == AttemptOutcome.PERMANENT:
        _dead(
            message,
            f"http_{status_code}" if status_code else "configuration",
            problem or "Error permanente.",
        )
    elif number >= MAX_ATTEMPTS:
        _dead(message, "max_attempts", f"Se agotaron los {MAX_ATTEMPTS} intentos: {problem}")
    else:
        message.status = MessageStatus.RETRYING
        message.next_attempt_at = timezone.now() + timedelta(seconds=backoff(number))
    message.save(update_fields=["attempts", "status", "processed_at", "next_attempt_at"])
    return message


def deliver_due(now: datetime | None = None, limit: int = 200) -> dict[str, int]:
    """Entrega lo que toca, en orden de secuencia y sin adelantar mensajes de la misma orden."""
    now = now or timezone.now()
    counts = {"delivered": 0, "retrying": 0, "dead_letter": 0, "waiting": 0}
    due = (
        IntegrationMessage.objects.filter(
            direction=Direction.OUTBOUND,
            status__in=[MessageStatus.PENDING, MessageStatus.RETRYING],
            next_attempt_at__lte=now,
            integration__is_active=True,
        )
        .select_related("integration")
        .order_by("seq")[:limit]
    )
    for candidate in due:
        with transaction.atomic():
            message = (
                IntegrationMessage.objects.select_for_update(skip_locked=True, of=("self",))
                .select_related("integration")
                .filter(pk=candidate.pk, status__in=[MessageStatus.PENDING, MessageStatus.RETRYING])
                .first()
            )
            if message is None:
                continue
            if (
                message.ordering_key
                and IntegrationMessage.objects.filter(
                    integration_id=message.integration_id,
                    direction=Direction.OUTBOUND,
                    ordering_key=message.ordering_key,
                    seq__lt=message.seq,
                    status__in=[
                        MessageStatus.PENDING,
                        MessageStatus.RETRYING,
                        MessageStatus.DEAD_LETTER,
                    ],
                ).exists()
            ):
                counts["waiting"] += 1
                continue
            message = deliver(message)
            counts[message.status] = counts.get(message.status, 0) + 1
    return counts


def pull(
    integration: IntegrationDefinition, message_type: str, after: int, limit: int
) -> tuple[list[IntegrationMessage], int]:
    """Mensajes disponibles para el cursor del ERP (secuencia mayor que ``after``)."""
    rows = list(
        IntegrationMessage.objects.filter(
            integration=integration,
            direction=Direction.OUTBOUND,
            message_type=message_type,
            seq__gt=after,
            status__in=[MessageStatus.AVAILABLE, MessageStatus.CONFIRMED, MessageStatus.DELIVERED],
        ).order_by("seq")[: min(limit, PULL_MAX)]
    )
    return rows, (rows[-1].seq if rows else after)


def acknowledge(integration: IntegrationDefinition, message_ids: list[str]) -> dict[str, int]:
    """Conciliación: el ERP confirma lo que recibió por cursor."""
    now = timezone.now()
    with transaction.atomic():
        rows = IntegrationMessage.objects.select_for_update().filter(
            integration=integration, direction=Direction.OUTBOUND, pk__in=message_ids
        )
        confirmed = already = 0
        for row in rows:
            if row.status == MessageStatus.CONFIRMED:
                already += 1
                continue
            if row.status in (MessageStatus.AVAILABLE, MessageStatus.DELIVERED):
                row.status = MessageStatus.CONFIRMED
                row.confirmed_at = now
                row.save(update_fields=["status", "confirmed_at"])
                confirmed += 1
    return {
        "confirmed": confirmed,
        "already_confirmed": already,
        "unknown": len(message_ids) - confirmed - already,
    }


# Retención ---------------------------------------------------------------------------------


def purge(now: datetime | None = None, days: int = RETENTION_DAYS) -> dict[str, int]:
    """Borra mensajes terminados de más de ``days`` días y sus contenidos; los nonces viejos."""
    now = now or timezone.now()
    before = now - timedelta(days=days)
    with transaction.atomic():
        nonces, _ = ReplayNonce.objects.filter(seen_at__lt=now - NONCE_KEEP).delete()
        old = IntegrationMessage.objects.filter(received_at__lt=before).filter(
            Q(status__in=FINAL_STATUSES) | Q(status=MessageStatus.REJECTED)
        )
        # Un mensaje con conflictos aún abiertos se conserva para compararlo.
        old = old.exclude(
            pk__in=IntegrationMessage.objects.filter(
                status=MessageStatus.CONFLICT, received_at__gte=before
            ).values("duplicate_of_id")
        )
        stored_ids = list(
            old.exclude(payload_ref__isnull=True).values_list("payload_ref_id", flat=True)
        )
        conflicts = IntegrationMessage.objects.filter(duplicate_of__in=old)
        stored_ids += list(
            conflicts.exclude(payload_ref__isnull=True).values_list("payload_ref_id", flat=True)
        )
        # delete() suma las filas en cascada (intentos, dead-letter): se cuentan solo los mensajes.
        label = IntegrationMessage._meta.label
        conflict_count = conflicts.delete()[1].get(label, 0)
        messages = old.delete()[1].get(label, 0)
        files = (
            StoredFile.objects.filter(pk__in=stored_ids).delete()[1].get(StoredFile._meta.label, 0)
        )
        if messages or conflict_count:
            record(
                None,
                Action.INTEGRATION_PURGED,
                entity_type="integration_message",
                messages=messages + conflict_count,
                files=files,
                days=days,
            )
    return {"messages": messages + conflict_count, "files": files, "nonces": nonces}
