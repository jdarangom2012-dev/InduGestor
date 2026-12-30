"""API v1 de integraciones (Sprint 15).

Para sistemas externos, con llave de integración (``Authorization: Bearer igk_…``) y firma
HMAC-SHA256 (``X-IG-Timestamp`` + ``X-IG-Signature``), sin sesión ni CSRF:

- ``POST /inbound/v1/orders/``, ``/inbound/v1/materials/``, ``/inbound/v1/products/``.
- ``POST /webhooks/{integration}/receiver/``: eventos del SCADA existente.
- ``GET /outbound/v1/production-results/`` y ``/outbound/v1/consumptions/``: cursor.
- ``POST /outbound/v1/acks/``: el ERP confirma lo recibido (conciliación).

Para las personas, con sesión y ``RoleAssignment``: catálogo y configuración, llaves, mapeos,
archivos con vista previa, monitor de mensajes (reintento, cancelación, contenido completo con
motivo) y traza por ``correlation_id``. Fuera del alcance: 404; sin el permiso: 403 auditado.
Ningún error devuelve secretos, llaves, trazas ni acceso a tablas internas.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.audit.views import safe_cell
from apps.common.correlation import new_correlation_id
from apps.common.errors import Conflict
from apps.downtime.serializers import Strict
from apps.downtime.views import DowntimeViewSet
from apps.organization.models import Company, Plant
from apps.security.serializers import user_ref

from . import access as perms
from . import files, security, services
from .access import IntegrationsAccess, get_access
from .models import (
    CODE_RE,
    INBOUND_TYPES,
    OUTBOUND_TYPES,
    SYSTEM_RE,
    TEXT_MAX,
    URL_MAX,
    DeadLetter,
    Direction,
    IntegrationDefinition,
    IntegrationFile,
    IntegrationKey,
    IntegrationMessage,
    IntegrationType,
    MappingProfile,
    MessageStatus,
    MessageType,
)

PAGE = frozenset({"page", "page_size"})
EXTERNAL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}$")
CORRELATION = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
MAX_BODY = 1024 * 1024
DIRECTION_LABEL = {"inbound": "Entrada", "outbound": "Salida"}


# Sistemas externos --------------------------------------------------------------------------


class Envelope(Strict):
    message_id = serializers.CharField(max_length=100)
    revision = serializers.IntegerField(min_value=1, max_value=2**31 - 1, required=False)
    data = serializers.JSONField()

    def validate_message_id(self, value: str) -> str:
        if not EXTERNAL_ID.match(value):
            raise serializers.ValidationError("Identificador externo no válido.")
        return value

    def validate_data(self, value: Any) -> Any:
        if not isinstance(value, dict):
            raise serializers.ValidationError("El contenido es un objeto JSON.")
        return value


class ScadaEnvelope(Envelope):
    type = serializers.ChoiceField(choices=[MessageType.SCADA_STATE, MessageType.SCADA_ALARM])


class AcksIn(Strict):
    message_ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=services.PULL_MAX
    )


class _Unauthorized(PermissionDenied):
    status_code = 401
    default_code = "not_authenticated"


def _auth_error(exc: services.AuthFailed) -> Response:
    return Response({"code": exc.code, "detail": exc.message}, status=exc.status)


class MachineView(APIView):
    """Base para sistemas externos: llave + firma, sin sesión, límite de tasa propio."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "integrations"

    def body(self, request: Request) -> bytes:
        raw = request._request.body
        if len(raw) > MAX_BODY:
            raise ValidationError({"non_field_errors": ["El mensaje supera 1 MB."]})
        return raw

    def correlation(self, request: Request) -> str:
        incoming = request._request.META.get("HTTP_X_CORRELATION_ID", "")
        if CORRELATION.match(incoming):
            return incoming
        return getattr(request._request, "correlation_id", "") or new_correlation_id()


def _received_body(received: services.Received) -> dict[str, Any]:
    message = received.message
    errors = [e for e in message.errors if e.get("code") != "ignored_field"]
    warnings = [e for e in message.errors if e.get("code") == "ignored_field"]
    return {
        "id": str(message.pk),
        "status": message.status,
        "duplicate": received.duplicate,
        "correlation_id": message.correlation_id,
        "result": (
            {
                "entity_type": message.entity_type_ref,
                "entity_id": str(message.entity_id_ref) if message.entity_id_ref else None,
                "note": message.summary.get("result", ""),
            }
            if message.status == MessageStatus.PROCESSED
            else None
        ),
        "errors": errors,
        "warnings": warnings,
    }


class InboundView(MachineView):
    message_type: str = ""
    envelope = Envelope

    def post(self, request: Request, pk: str | None = None) -> Response:
        # En la ruta del webhook, `pk` es el código de la integración (no su UUID).
        code = pk
        raw = self.body(request)
        try:
            integration = services.authenticate(request._request, raw, code=code)
        except services.AuthFailed as exc:
            return _auth_error(exc)
        serializer = self.envelope(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        message_type = data.get("type", self.message_type)
        received = services.receive(
            request._request,
            integration,
            message_type,
            data["message_id"],
            data["data"],
            source="webhook" if code else "api",
            revision=data.get("revision"),
            correlation_id=self.correlation(request),
        )
        return Response(_received_body(received), status=received.status)


class OrdersInbound(InboundView):
    message_type = MessageType.ORDER


class MaterialsInbound(InboundView):
    message_type = MessageType.MATERIAL


class ProductsInbound(InboundView):
    message_type = MessageType.PRODUCT


class ScadaReceiver(InboundView):
    envelope = ScadaEnvelope


class OutboundPull(MachineView):
    message_type: str = ""

    def get(self, request: Request) -> Response:
        unknown = sorted(set(request.query_params) - {"after", "limit"})
        if unknown:
            raise ValidationError({name[:80]: ["Parámetro no reconocido."] for name in unknown})
        try:
            # En GET se firma la ruta con su consulta (no hay cuerpo).
            integration = services.authenticate(
                request._request,
                request._request.get_full_path().encode("utf-8"),
                purpose=Direction.OUTBOUND,
            )
        except services.AuthFailed as exc:
            return _auth_error(exc)
        try:
            after = int(request.query_params.get("after", "0"))
            limit = int(request.query_params.get("limit", "100"))
        except ValueError:
            raise ValidationError({"after": ["Usa enteros en after y limit."]}) from None
        if after < 0 or not 1 <= limit <= services.PULL_MAX:
            raise ValidationError({"limit": [f"after ≥ 0 y limit de 1 a {services.PULL_MAX}."]})
        if self.message_type not in (integration.outbound_types or []):
            raise ValidationError(
                {"type": ["La integración no tiene suscrito este tipo de salida."]}
            )
        rows, cursor = services.pull(integration, self.message_type, after, limit)
        return Response(
            {
                "contract": integration.contract_version,
                "type": self.message_type,
                "cursor": cursor,
                "items": [
                    {
                        "id": str(row.pk),
                        "seq": row.seq,
                        "status": row.status,
                        "correlation_id": row.correlation_id,
                        "data": services.load_payload(row),
                    }
                    for row in rows
                ],
            }
        )


class ResultsPull(OutboundPull):
    message_type = MessageType.PRODUCTION_RESULT


class ConsumptionsPull(OutboundPull):
    message_type = MessageType.CONSUMPTION


class AcksView(MachineView):
    def post(self, request: Request) -> Response:
        raw = self.body(request)
        try:
            integration = services.authenticate(request._request, raw, purpose=Direction.OUTBOUND)
        except services.AuthFailed as exc:
            return _auth_error(exc)
        serializer = AcksIn(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = [str(value) for value in serializer.validated_data["message_ids"]]
        return Response(services.acknowledge(integration, ids))


# Personas -----------------------------------------------------------------------------------


def _check_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    parts = urlsplit(value)
    if parts.username or parts.password or "@" in parts.netloc:
        raise serializers.ValidationError("La URL no lleva usuario ni contraseña.")
    if not parts.hostname or not parts.path.startswith("/"):
        raise serializers.ValidationError("URL no válida (incluye la ruta, por ejemplo /webhooks).")
    if parts.scheme == "https" or (
        parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")
    ):
        return value
    raise serializers.ValidationError("Usa https (http solo en 127.0.0.1).")


class IntegrationIn(Strict):
    company = serializers.UUIDField()
    plant = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.RegexField(CODE_RE, max_length=40)
    name = serializers.CharField(max_length=200)
    type = serializers.ChoiceField(choices=IntegrationType.choices)
    direction = serializers.ChoiceField(choices=Direction.choices)
    system = serializers.RegexField(SYSTEM_RE, max_length=50)
    endpoint_url = serializers.CharField(
        max_length=URL_MAX, required=False, allow_blank=True, default=""
    )
    auth_ref = serializers.RegexField(
        security.SECRET_REF.pattern, max_length=70, required=False, allow_blank=True, default=""
    )
    outbound_types = serializers.ListField(
        child=serializers.ChoiceField(choices=list(OUTBOUND_TYPES)),
        required=False,
        default=list,
        max_length=2,
    )
    notes = serializers.CharField(max_length=TEXT_MAX, required=False, allow_blank=True, default="")

    def validate_endpoint_url(self, value: str) -> str:
        return _check_url(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs.get("type") == IntegrationType.SQLSERVER:
            raise serializers.ValidationError(
                {"type": ["Una conexión con SQL Server se crea en Jazzmin."]}
            )
        if attrs.get("type") == IntegrationType.BI:
            # BI (Sprint 16): solo lectura con llave; sin secreto, sin webhooks ni tipos de salida.
            if attrs.get("endpoint_url") or attrs.get("outbound_types") or attrs.get("auth_ref"):
                raise serializers.ValidationError(
                    {
                        "type": [
                            "Una integración de BI solo lee: sin URL, secreto ni tipos de salida."
                        ]
                    }
                )
            attrs["direction"] = Direction.OUTBOUND
            return attrs
        if not attrs.get("auth_ref"):
            raise serializers.ValidationError({"auth_ref": ["Este campo es requerido."]})
        if attrs.get("outbound_types") and attrs.get("direction") == Direction.INBOUND:
            raise serializers.ValidationError(
                {"outbound_types": ["Una integración de entrada no tiene salida."]}
            )
        attrs["outbound_types"] = sorted(set(attrs.get("outbound_types") or []))
        return attrs


class IntegrationPatch(Strict):
    plant = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=200, required=False)
    endpoint_url = serializers.CharField(max_length=URL_MAX, required=False, allow_blank=True)
    auth_ref = serializers.RegexField(security.SECRET_REF.pattern, max_length=70, required=False)
    outbound_types = serializers.ListField(
        child=serializers.ChoiceField(choices=list(OUTBOUND_TYPES)), required=False, max_length=2
    )
    notes = serializers.CharField(max_length=TEXT_MAX, required=False, allow_blank=True)

    def validate_endpoint_url(self, value: str) -> str:
        return _check_url(value)


class ReasonIn(Strict):
    reason = serializers.CharField(max_length=TEXT_MAX)

    def validate_reason(self, value: str) -> str:
        if len(value.strip()) < 5:
            raise serializers.ValidationError("Escribe el motivo (mínimo 5 caracteres).")
        return value.strip()


class OptionalReasonIn(Strict):
    reason = serializers.CharField(
        max_length=TEXT_MAX, required=False, allow_blank=True, default=""
    )


class MappingIn(Strict):
    message_type = serializers.ChoiceField(choices=list(INBOUND_TYPES))
    definition = serializers.JSONField()
    change_summary = serializers.CharField(
        max_length=TEXT_MAX, required=False, allow_blank=True, default=""
    )


def key_data(key: IntegrationKey | None) -> dict[str, Any] | None:
    if key is None:
        return None
    return {
        "prefix": key.prefix,
        "created_at": key.created_at.isoformat(),
        "created_by": user_ref(key.created_by),
        "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
    }


def mapping_data(profile: MappingProfile) -> dict[str, Any]:
    return {
        "id": str(profile.pk),
        "message_type": profile.message_type,
        "version_no": profile.version_no,
        "status": profile.status,
        "definition": profile.definition,
        "change_summary": profile.change_summary,
        "created_at": profile.created_at.isoformat(),
        "published_at": profile.published_at.isoformat() if profile.published_at else None,
        "published_by": user_ref(profile.published_by),
        "retired_at": profile.retired_at.isoformat() if profile.retired_at else None,
    }


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def message_data(message: IntegrationMessage) -> dict[str, Any]:
    return {
        "id": str(message.pk),
        "seq": message.seq,
        "integration": {"id": str(message.integration_id), "code": message.integration.code},
        "plant": {"id": str(message.plant_id), "code": message.plant.code}
        if message.plant_id
        else None,
        "direction": message.direction,
        "message_type": message.message_type,
        "source": message.source,
        "system": message.system,
        "external_id": message.external_id,
        "revision": message.revision,
        "status": message.status,
        "summary": message.summary,
        "errors": message.errors,
        "mapping_version": message.mapping.version_no if message.mapping_id else None,
        "entity": (
            {"type": message.entity_type_ref, "id": str(message.entity_id_ref)}
            if message.entity_id_ref
            else None
        ),
        "duplicate_of": str(message.duplicate_of_id) if message.duplicate_of_id else None,
        "correlation_id": message.correlation_id,
        "attempts": message.attempts,
        "next_attempt_at": _iso(message.next_attempt_at),
        "received_at": message.received_at.isoformat(),
        "processed_at": _iso(message.processed_at),
        "confirmed_at": _iso(message.confirmed_at),
        "cancelled_at": _iso(message.cancelled_at),
        "cancel_reason": message.cancel_reason,
        "payload_available": message.payload_ref_id is not None,
    }


class IntegrationsViewSet(DowntimeViewSet):
    entity = "integration"
    gate = "view_integrations"
    denied_action = AuditEvent.Action.INTEGRATION_DENIED

    @property
    def access(self) -> IntegrationsAccess:  # type: ignore[override]
        return get_access(self.request)

    def integrations(self) -> Any:
        return IntegrationDefinition.objects.filter(self.access.integrations_q()).select_related(
            "company", "plant"
        )

    def denied(
        self, company_id: Any, entity_id: str, entity_type: str = "integration"
    ) -> PermissionDenied:
        exc = PermissionDenied()
        exc.company_id = company_id  # type: ignore[attr-defined]
        exc.entity_id = entity_id  # type: ignore[attr-defined]
        exc.entity_type = entity_type  # type: ignore[attr-defined]
        return exc

    def require(
        self, perm: str, company_id: Any, entity_id: str = "", entity_type: str = "integration"
    ) -> None:
        if not self.access.can(perm, company_id):
            raise self.denied(company_id, entity_id, entity_type)


def sql_data(integration: IntegrationDefinition) -> dict[str, Any] | None:
    """Estado de las lecturas de un SQL Server; sin servidor, usuario ni vistas."""
    if integration.type != IntegrationType.SQLSERVER:
        return None
    connection = integration.sqlserver
    return {
        "interval_minutes": connection.interval_minutes,
        "last_run_at": _iso(connection.last_run_at),
        "last_status": connection.last_status,
        "last_error": connection.last_error,
        "next_run_at": _iso(connection.next_run_at) if integration.is_active else None,
    }


def not_sqlserver(integration: IntegrationDefinition) -> None:
    """Llaves, archivos y mapeos no aplican: la conexión se configura en Jazzmin (ADR-0013)."""
    if integration.type == IntegrationType.SQLSERVER:
        raise Conflict(
            "Esta integración lee un SQL Server y se configura en Jazzmin.",
            code="sqlserver_managed_in_admin",
        )


class DefinitionViewSet(IntegrationsViewSet):
    list_params = PAGE | {"company", "type", "active"}
    action_params = {
        name: frozenset()
        for name in (
            "retrieve",
            "create",
            "partial_update",
            "enable",
            "disable",
            "test",
            "key",
            "revoke_key",
        )
    }

    def render(self, integration: IntegrationDefinition) -> dict[str, Any]:
        key = (
            IntegrationKey.objects.filter(integration=integration, revoked_at__isnull=True)
            .select_related("created_by")
            .first()
        )
        since = timezone.now() - timedelta(hours=24)
        counts = dict(
            IntegrationMessage.objects.filter(integration=integration, received_at__gte=since)
            .values_list("status")
            .annotate(n=Count("id"))
        )
        dead = DeadLetter.objects.filter(
            message__integration=integration, resolved_at__isnull=True
        ).count()
        return {
            "id": str(integration.pk),
            "company": {"id": str(integration.company_id), "name": integration.company.trade_name},
            "plant": {"id": str(integration.plant_id), "code": integration.plant.code}
            if integration.plant_id
            else None,
            "code": integration.code,
            "name": integration.name,
            "type": integration.type,
            "direction": integration.direction,
            "contract_version": integration.contract_version,
            "system": integration.system,
            "endpoint_url": integration.endpoint_url,
            "auth_ref": integration.auth_ref,
            "secret_available": security.resolve_secret(integration.auth_ref) is not None,
            "outbound_types": integration.outbound_types,
            "is_active": integration.is_active,
            "notes": integration.notes,
            "key": key_data(key),
            "last_24h": counts,
            "open_dead_letters": dead,
            "sql_reads": sql_data(integration),
            "capabilities": self.access.capabilities(integration.company_id),
            "created_at": integration.created_at.isoformat(),
            "updated_at": integration.updated_at.isoformat(),
        }

    def list(self, request: Request) -> Response:
        queryset = self.integrations().order_by("code")
        company = self.uuid_param("company")
        if company is not None:
            queryset = queryset.filter(company_id=company)
        kind = self.choice_param("type", IntegrationType.values)
        if kind:
            queryset = queryset.filter(type=kind)
        active = self.bool_param("active")
        if active is not None:
            queryset = queryset.filter(is_active=active)
        return self.page(queryset, self.render)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(self.render(self.find(self.integrations(), pk or "")))

    def _plant(self, value: Any, company_id: Any) -> Plant | None:
        return self.ref(Plant, value, "plant", company_id=company_id)

    def create(self, request: Request) -> Response:
        data = self.parse(IntegrationIn)
        company = Company.objects.filter(pk=data["company"]).first()
        visible = company is not None and (
            self.access.is_superuser
            or company.pk in self.access.companies()
            or Plant.objects.filter(
                pk__in=self.access.view_plants(), company_id=company.pk
            ).exists()
        )
        if company is None or not visible:
            raise ValidationError({"company": ["No existe o no tienes acceso."]})
        self.require(perms.MANAGE, company.pk)
        data["company"] = company
        data["plant"] = self._plant(data.get("plant"), company.pk)
        integration = services.create_integration(request._request, data)
        return Response(self.render(integration), status.HTTP_201_CREATED)

    def _managed(self, pk: str, perm: str = perms.MANAGE) -> IntegrationDefinition:
        integration = self.find(self.integrations(), pk)
        self.require(perm, integration.company_id, str(integration.pk))
        return integration  # type: ignore[no-any-return]

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "")
        not_sqlserver(integration)
        data = self.parse(IntegrationPatch)
        if "plant" in data:
            data["plant"] = self._plant(data["plant"], integration.company_id)
        if integration.type == IntegrationType.BI and (
            data.get("endpoint_url") or data.get("outbound_types") or data.get("auth_ref")
        ):
            raise ValidationError(
                {"type": ["Una integración de BI solo lee: sin URL, secreto ni tipos de salida."]}
            )
        if "outbound_types" in data:
            if data["outbound_types"] and integration.direction == Direction.INBOUND:
                raise ValidationError(
                    {"outbound_types": ["Una integración de entrada no tiene salida."]}
                )
            data["outbound_types"] = sorted(set(data["outbound_types"]))
        return Response(
            self.render(services.update_integration(request._request, integration, data))
        )

    def enable(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "")
        data = self.parse(OptionalReasonIn)
        return Response(
            self.render(services.set_active(request._request, integration, True, data["reason"]))
        )

    def disable(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "")
        data = self.parse(ReasonIn)
        return Response(
            self.render(services.set_active(request._request, integration, False, data["reason"]))
        )

    def test(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "", perms.TEST)
        return Response(services.test_integration(request._request, integration))

    def key(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "")
        not_sqlserver(integration)
        created, text = services.issue_key(request._request, integration)
        body = key_data(created) or {}
        body["key"] = text  # única vez que se muestra
        return Response(body, status.HTTP_201_CREATED)

    def revoke_key(self, request: Request, pk: str | None = None) -> Response:
        integration = self._managed(pk or "")
        if services.revoke_key(request._request, integration) is None:
            return Response(
                {"code": "no_active_key", "detail": "La integración no tiene una llave activa."},
                status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class MappingViewSet(IntegrationsViewSet):
    list_params = PAGE | {"message_type"}
    action_params = {name: frozenset() for name in ("create", "publish", "retire", "discard")}

    def list(self, request: Request, pk: str | None = None) -> Response:
        integration = self.find(self.integrations(), pk or "")
        queryset = MappingProfile.objects.filter(integration=integration).select_related(
            "published_by"
        )
        kind = self.choice_param("message_type", list(INBOUND_TYPES))
        if kind:
            queryset = queryset.filter(message_type=kind)
        return self.page(queryset.order_by("message_type", "-version_no"), mapping_data)

    def create(self, request: Request, pk: str | None = None) -> Response:
        integration = self.find(self.integrations(), pk or "")
        self.require(perms.MANAGE, integration.company_id, str(integration.pk))
        not_sqlserver(integration)
        data = self.parse(MappingIn)
        draft = services.save_draft(
            request._request,
            integration,
            data["message_type"],
            data["definition"],
            data["change_summary"],
        )
        return Response(mapping_data(draft), status.HTTP_201_CREATED)

    def _profile(self, pk: str) -> MappingProfile:
        profile = self.find(
            MappingProfile.objects.filter(integration__in=self.integrations()).select_related(
                "integration"
            ),
            pk,
        )
        self.require(perms.MANAGE, profile.company_id, str(profile.pk), "mapping_profile")
        return profile  # type: ignore[no-any-return]

    def publish(self, request: Request, pk: str | None = None) -> Response:
        return Response(
            mapping_data(services.publish_mapping(request._request, self._profile(pk or "")))
        )

    def retire(self, request: Request, pk: str | None = None) -> Response:
        profile = self._profile(pk or "")
        data = self.parse(ReasonIn)
        return Response(
            mapping_data(services.retire_mapping(request._request, profile, data["reason"]))
        )

    def discard(self, request: Request, pk: str | None = None) -> Response:
        services.discard_draft(request._request, self._profile(pk or ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


def file_data(record: IntegrationFile) -> dict[str, Any]:
    return {
        "id": str(record.pk),
        "integration": {"id": str(record.integration_id), "code": record.integration.code},
        "message_type": record.message_type,
        "file_name": record.file_name,
        "file_format": record.file_format,
        "sha256": record.sha256,
        "rows": record.rows,
        "status": record.status,
        "counts": record.counts,
        "warnings": record.warnings,
        "correlation_id": record.correlation_id,
        "created_at": record.created_at.isoformat(),
        "imported_at": _iso(record.imported_at),
        "expires_at": record.expires_at.isoformat(),
    }


class FilesViewSet(IntegrationsViewSet):
    parser_classes = [MultiPartParser, JSONParser]
    action_params = {name: frozenset() for name in ("preview", "retrieve", "import_file")}

    def preview(self, request: Request, pk: str | None = None) -> Response:
        integration = self.find(self.integrations(), pk or "")
        self.require(perms.MANAGE, integration.company_id, str(integration.pk))
        not_sqlserver(integration)
        message_type = request.data.get("message_type", "")
        if message_type not in INBOUND_TYPES:
            raise ValidationError({"message_type": ["Tipo de entrada no válido."]})
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Adjunta el archivo."]})
        if not integration.is_active:
            raise ValidationError(
                {"non_field_errors": ["Activa la integración antes de cargar archivos."]}
            )
        record, detail = files.preview(request._request, integration, message_type, upload)
        return Response({**file_data(record), **detail}, status.HTTP_201_CREATED)

    def _record(self, pk: str) -> IntegrationFile:
        return self.find(  # type: ignore[no-any-return]
            IntegrationFile.objects.filter(integration__in=self.integrations()).select_related(
                "integration"
            ),
            pk,
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(file_data(self._record(pk or "")))

    def import_file(self, request: Request, pk: str | None = None) -> Response:
        record = self._record(pk or "")
        self.require(perms.MANAGE, record.company_id, str(record.pk), "integration_file")
        return Response(file_data(files.import_file(request._request, record)))


class ExportViewSet(IntegrationsViewSet):
    action_params = {"export": frozenset({"type", "format", "status"})}

    def export(self, request: Request, pk: str | None = None) -> HttpResponse:
        integration = self.find(self.integrations(), pk or "")
        # La exportación abarca toda la integración: requiere alcance de empresa.
        if not (self.access.is_superuser or integration.company_id in self.access.companies()):
            raise self.denied(integration.company_id, str(integration.pk))
        kind = self.choice_param("type", list(MessageType.values)) or MessageType.PRODUCTION_RESULT
        fmt = self.choice_param("format", ["csv", "json"]) or "csv"
        rows = IntegrationMessage.objects.filter(
            integration=integration, message_type=kind
        ).order_by("seq")
        state = self.choice_param("status", list(MessageStatus.values))
        if state:
            rows = rows.filter(status=state)
        rows = rows[:10_000]
        fields = list(services.SUMMARY_FIELDS.get(kind, ()))
        records = [
            {
                "seq": row.seq,
                "id": str(row.pk),
                "external_id": row.external_id,
                "status": row.status,
                "correlation_id": row.correlation_id,
                "received_at": row.received_at.isoformat(),
                "processed_at": _iso(row.processed_at),
                "confirmed_at": _iso(row.confirmed_at),
                **{name: row.summary.get(name) for name in fields},
            }
            for row in rows
        ]
        name = f"{integration.code}-{kind}-{timezone.now():%Y%m%d%H%M}"
        if fmt == "json":
            response = HttpResponse(
                json.dumps(records, ensure_ascii=False, indent=1), content_type="application/json"
            )
            response["Content-Disposition"] = f'attachment; filename="{name}.json"'
            return response
        buffer = io.StringIO()
        columns = [
            "seq",
            "id",
            "external_id",
            "status",
            "correlation_id",
            "received_at",
            "processed_at",
            "confirmed_at",
            *fields,
        ]
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for item in records:
            writer.writerow([safe_cell(item.get(column)) for column in columns])
        response = HttpResponse(
            "\ufeff" + buffer.getvalue(), content_type="text/csv; charset=utf-8"
        )
        response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
        return response


class MessageViewSet(IntegrationsViewSet):
    list_params = PAGE | {
        "integration",
        "status",
        "message_type",
        "direction",
        "correlation_id",
        "q",
        "plant",
    }
    action_params = {name: frozenset() for name in ("retrieve", "retry", "cancel", "payload")}

    def base(self) -> Any:
        return IntegrationMessage.objects.filter(self.access.messages_q()).select_related(
            "integration", "plant", "mapping"
        )

    def list(self, request: Request) -> Response:
        queryset = self.base()
        integration = self.uuid_param("integration")
        if integration is not None:
            queryset = queryset.filter(integration_id=integration)
        plant = self.uuid_param("plant")
        if plant is not None:
            queryset = queryset.filter(plant_id=plant)
        state = self.choice_param("status", list(MessageStatus.values))
        if state:
            queryset = queryset.filter(status=state)
        kind = self.choice_param("message_type", list(MessageType.values))
        if kind:
            queryset = queryset.filter(message_type=kind)
        direction = self.choice_param("direction", ["inbound", "outbound"])
        if direction:
            queryset = queryset.filter(direction=direction)
        correlation = request.query_params.get("correlation_id", "").strip()[:64]
        if correlation:
            queryset = queryset.filter(correlation_id=correlation)
        text = request.query_params.get("q", "").strip()[:100]
        if text:
            queryset = queryset.filter(external_id__icontains=text)
        return self.page(queryset.order_by("-seq"), message_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        message = self.find(self.base(), pk or "")
        body = message_data(message)
        body["attempts_detail"] = [
            {
                "number": a.number,
                "outcome": a.outcome,
                "http_status": a.http_status,
                "error_code": a.error_code,
                "error_message": a.error_message,
                "duration_ms": a.duration_ms,
                "mapping_version": a.mapping.version_no if a.mapping_id else None,
                "actor": user_ref(a.actor),
                "started_at": a.started_at.isoformat(),
            }
            for a in message.delivery_attempts.select_related("mapping", "actor").order_by("number")
        ]
        body["dead_letters"] = [
            {
                "reason_code": d.reason_code,
                "reason": d.reason,
                "created_at": d.created_at.isoformat(),
                "resolution": d.resolution,
                "resolved_at": _iso(d.resolved_at),
                "resolved_by": user_ref(d.resolved_by),
                "resolution_reason": d.resolution_reason,
            }
            for d in message.dead_letters.select_related("resolved_by").order_by("created_at")
        ]
        body["capabilities"] = self.access.capabilities(message.company_id)
        return Response(body)

    def _act(self, pk: str, perm: str) -> IntegrationMessage:
        message = self.find(self.base(), pk)
        self.require(perm, message.company_id, str(message.pk), "integration_message")
        return message  # type: ignore[no-any-return]

    def retry(self, request: Request, pk: str | None = None) -> Response:
        message = self._act(pk or "", perms.RETRY)
        data = self.parse(ReasonIn)
        done = services.retry(request._request, message, data["reason"])
        return Response(message_data(self.base().get(pk=done.pk)))

    def cancel(self, request: Request, pk: str | None = None) -> Response:
        message = self._act(pk or "", perms.RETRY)
        data = self.parse(ReasonIn)
        done = services.cancel(request._request, message, data["reason"])
        return Response(message_data(self.base().get(pk=done.pk)))

    def payload(self, request: Request, pk: str | None = None) -> Response:
        message = self._act(pk or "", perms.PAYLOAD)
        data = self.parse(ReasonIn)
        try:
            content = services.view_payload(request._request, message, data["reason"])
        except FileNotFoundError:
            return Response(
                {"code": "payload_purged", "detail": "El contenido ya se eliminó por retención."},
                status.HTTP_410_GONE,
            )
        return Response({"id": str(message.pk), "payload": content})


class TraceViewSet(IntegrationsViewSet):
    list_params = frozenset({"correlation_id"})

    def list(self, request: Request) -> Response:
        correlation = request.query_params.get("correlation_id", "").strip()
        if not CORRELATION.match(correlation):
            raise ValidationError({"correlation_id": ["Indica un correlation_id válido."]})
        from apps.orders.models import OrderStatusHistory, ProductionOrder

        messages = list(
            IntegrationMessage.objects.filter(self.access.messages_q(), correlation_id=correlation)
            .select_related("integration", "plant", "mapping")
            .order_by("seq")
        )
        order_ids = {m.entity_id_ref for m in messages if m.entity_type_ref == "production_order"}
        orders = list(
            ProductionOrder.objects.filter(pk__in=order_ids).select_related("plant", "product")
        )
        history = list(
            OrderStatusHistory.objects.filter(order_id__in=order_ids)
            .select_related("order")
            .order_by("created_at")
        )
        steps: list[dict[str, Any]] = []
        for message in messages:
            steps.append(
                {
                    "at": message.received_at.isoformat(),
                    "kind": "message",
                    "label": f"{DIRECTION_LABEL[message.direction]} · {message.get_message_type_display()}",
                    "status": message.status,
                    "message": message_data(message),
                }
            )
        for event in history:
            steps.append(
                {
                    "at": event.created_at.isoformat(),
                    "kind": "order",
                    "label": f"Orden {event.order.order_no}: {event.action}",
                    "status": event.to_status,
                    "order": {"id": str(event.order_id), "order_no": event.order.order_no},
                }
            )
        steps.sort(key=lambda item: item["at"])
        return Response(
            {
                "correlation_id": correlation,
                "orders": [
                    {
                        "id": str(o.pk),
                        "order_no": o.order_no,
                        "external_no": o.external_no,
                        "status": o.status,
                        "plant": o.plant.code,
                        "product": o.product.code,
                    }
                    for o in orders
                ],
                "steps": steps,
            }
        )
