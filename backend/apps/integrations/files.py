"""Archivos JSON y CSV cargados a mano, con vista previa (decisión 10).

- Hasta 10 MB y 10.000 filas; UTF-8 (con o sin BOM); CSV separado por coma, punto y coma o
  tabulador, con encabezado.
- Cada fila (o cada grupo de filas de una misma orden) se vuelve un mensaje de entrada del canal
  «archivo», con la misma idempotencia, mapeo y procesamiento que la API.
- Columnas que el mapeo no usa: se avisan y se ignoran.
- Celdas que empiezan con ``= + - @``, tabulador o retorno (salvo un número negativo) se
  **neutralizan**: se guardan con un apóstrofo delante y se avisa. Nunca se interpretan.
- La vista previa no escribe nada en el MES: mapea todas las filas y valida contra los maestros
  las primeras 200 dentro de una transacción que se revierte.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import timedelta
from typing import Any

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.common.correlation import new_correlation_id
from apps.common.errors import Conflict
from apps.imports.storage import get_storage

from . import mapping, processors, services
from .models import (
    FileStatus,
    IntegrationDefinition,
    IntegrationFile,
    MessageSource,
    MessageStatus,
    MessageType,
)

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 10_000
PREVIEW_ROWS = 50
VALIDATE_ROWS = 200
FILE_DAYS = 7
FILE_NAME = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,255}$")
FORMULA = re.compile(r"^[=+\-@\t\r]")
NEGATIVE_NUMBER = re.compile(r"^-\d+([.,]\d+)?$")
_BINARY = (b"PK\x03\x04", b"\x1f\x8b", b"%PDF", b"\xd0\xcf\x11\xe0")


class _DryRun(Exception):
    pass


def _neutralize(value: Any, where: str, warnings: list[dict[str, str]]) -> Any:
    if isinstance(value, str) and FORMULA.match(value) and not NEGATIVE_NUMBER.match(value):
        if len(warnings) < 200:
            warnings.append(
                mapping.error(
                    where,
                    "formula_neutralized",
                    "Celda con aspecto de fórmula: se guardó como texto.",
                )
            )
        return "'" + value
    return value


def _clean(value: Any, where: str, warnings: list[dict[str, str]]) -> Any:
    if isinstance(value, dict):
        return {str(k)[:64]: _clean(v, f"{where}.{k}", warnings) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, f"{where}[{i}]", warnings) for i, v in enumerate(value)]
    return _neutralize(value, where, warnings)


def _read(upload: UploadedFile) -> tuple[str, bytes]:
    name = upload.name or ""
    if not FILE_NAME.fullmatch(name):
        raise ValidationError({"file": ["Nombre de archivo no válido."]})
    if upload.size is None or upload.size > MAX_BYTES:
        raise ValidationError({"file": ["El archivo supera 10 MB."]})
    content = upload.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValidationError({"file": ["El archivo supera 10 MB."]})
    if not content:
        raise ValidationError({"file": ["El archivo está vacío."]})
    if content.startswith(_BINARY):
        raise ValidationError({"file": ["El archivo es binario o comprimido; usa CSV o JSON."]})
    lowered = name.lower()
    if lowered.endswith(".json"):
        return "json", content
    if lowered.endswith((".csv", ".txt")):
        return "csv", content
    raise ValidationError({"file": ["Usa un archivo .csv o .json."]})


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError({"file": ["El archivo debe estar en UTF-8."]}) from None


def parse(file_format: str, content: bytes) -> list[dict[str, Any]]:
    text = _decode(content)
    if file_format == "json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValidationError({"file": [f"JSON no válido (línea {exc.lineno})."]}) from None
        if isinstance(data, dict) and isinstance(data.get("messages"), list):
            data = data["messages"]
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise ValidationError(
                {"file": ['El JSON es una lista de objetos (o {"messages": [...]}).']}
            )
        rows = data
    else:
        # El separador es el que más aparece en el encabezado (coma, punto y coma o tabulador).
        header = text.split("\n", 1)[0]
        delimiter = max(",;\t", key=header.count)
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
        if not reader.fieldnames or any(not (name or "").strip() for name in reader.fieldnames):
            raise ValidationError({"file": ["El CSV necesita encabezado sin columnas vacías."]})
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValidationError({"file": ["El CSV tiene columnas repetidas."]})
        rows = []
        try:
            for row in reader:
                if None in row:
                    raise ValidationError(
                        {
                            "file": [
                                f"La fila {reader.line_num} tiene más columnas que el encabezado."
                            ]
                        }
                    )
                rows.append({k.strip(): (v if v != "" else None) for k, v in row.items()})
                if len(rows) > MAX_ROWS:
                    break
        except csv.Error as exc:
            raise ValidationError({"file": [f"CSV no válido: {exc}"]}) from None
    if len(rows) > MAX_ROWS:
        raise ValidationError({"file": [f"El archivo supera {MAX_ROWS} filas."]})
    if not rows:
        raise ValidationError({"file": ["El archivo no tiene filas."]})
    return rows


def _group_orders(
    rows: list[dict[str, Any]], definition: dict[str, Any], file_format: str
) -> list[dict[str, Any]]:
    """CSV de órdenes: una fila por componente; se agrupan por número externo."""
    if file_format == "json":
        return rows
    key_source = definition["fields"].get("external_no", {}).get("source", "external_no")
    lines_source = definition.get("lines", {}).get("source", mapping.LINES_FIELD)
    line_fields = {
        rule.get("source") for rule in definition.get("lines", {}).get("fields", {}).values()
    }
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get(key_source) or "")
        header = {k: v for k, v in row.items() if k not in line_fields}
        component = {k: v for k, v in row.items() if k in line_fields}
        group = groups.setdefault(key, {**header, lines_source: []})
        if any(value not in (None, "") for value in component.values()):
            group[lines_source].append(component)
    return list(groups.values())


def _messages(
    integration: IntegrationDefinition,
    message_type: str,
    file_format: str,
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    profile = services.published_mapping(integration, message_type)
    definition = profile.definition if profile else mapping.identity(message_type)
    items = (
        _group_orders(rows, definition, file_format) if message_type == MessageType.ORDER else rows
    )
    out = []
    for index, data in enumerate(items, start=1):
        message_id = (
            data.pop("message_id", None) if isinstance(data.get("message_id"), str) else None
        )
        external_id = (
            message_id or "row:" + hashlib.sha256(services.canonical_bytes(data)).hexdigest()[:40]
        )[:100]
        out.append({"row": index, "external_id": external_id, "data": data})
    return out


def preview(
    request: HttpRequest,
    integration: IntegrationDefinition,
    message_type: str,
    upload: UploadedFile,
) -> tuple[IntegrationFile, dict[str, Any]]:
    file_format, content = _read(upload)
    warnings: list[dict[str, str]] = []
    rows = [
        _clean(row, f"fila {i}", warnings)
        for i, row in enumerate(parse(file_format, content), start=1)
    ]
    items = _messages(integration, message_type, file_format, rows)
    profile = services.published_mapping(integration, message_type)
    resolver = mapping.Resolver(integration.company_id, integration.system)
    counts = {"rows": len(rows), "messages": len(items), "valid": 0, "invalid": 0, "validated": 0}
    shown: list[dict[str, Any]] = []
    ignored: set[str] = set()
    dry_request = services.context_request(new_correlation_id(), request.user)
    for position, item in enumerate(items):
        mapped, problems, unused = mapping.apply(
            message_type, profile.definition if profile else None, item["data"], resolver
        )
        ignored.update(unused)
        if not problems and position < VALIDATE_ROWS:
            counts["validated"] += 1
            try:
                with transaction.atomic():
                    processors.process(dry_request, integration, message_type, mapped)
                    raise _DryRun
            except _DryRun:
                pass
            except processors.Rejected as exc:
                problems = exc.errors
        counts["invalid" if problems else "valid"] += 1
        if len(shown) < PREVIEW_ROWS:
            shown.append(
                {
                    "row": item["row"],
                    "external_id": item["external_id"],
                    "summary": services.summarize(message_type, mapped),
                    "errors": problems[:10],
                }
            )
    warnings.extend(
        mapping.error(name, "ignored_field", "Columna sin mapeo: se ignorará.")
        for name in sorted(ignored)[:50]
    )
    stored = get_storage().save(integration.company_id, content, FILE_DAYS)
    record = IntegrationFile.objects.create(
        company_id=integration.company_id,
        integration=integration,
        message_type=message_type,
        file_name=(upload.name or "archivo")[:255],
        file_format=file_format,
        stored=stored,
        sha256=stored.sha256,
        rows=len(rows),
        counts=counts,
        warnings=warnings[:200],
        correlation_id=new_correlation_id(),
        created_by=request.user,
        expires_at=timezone.now() + timedelta(days=FILE_DAYS),
    )
    return record, {"rows": shown, "mapping_version": profile.version_no if profile else None}


def import_file(request: HttpRequest, record: IntegrationFile) -> IntegrationFile:
    with transaction.atomic():
        locked = (
            IntegrationFile.objects.select_for_update(of=("self",))
            .select_related("integration", "stored")
            .get(pk=record.pk)
        )
        if locked.status == FileStatus.IMPORTED:
            return locked
        if (
            locked.status != FileStatus.PREVIEW
            or locked.expires_at < timezone.now()
            or locked.stored is None
        ):
            raise Conflict(
                "La vista previa venció o se canceló; carga el archivo otra vez.", code="expired"
            )
        integration = locked.integration
        if not integration.is_active:
            raise Conflict("La integración está desactivada.", code="integration_inactive")
        content = get_storage().load(locked.stored)
        warnings: list[dict[str, str]] = []
        rows = [
            _clean(row, f"fila {i}", warnings)
            for i, row in enumerate(parse(locked.file_format, content), start=1)
        ]
        items = _messages(integration, locked.message_type, locked.file_format, rows)
        counts = {"processed": 0, "rejected": 0, "duplicate": 0, "conflict": 0}
        for item in items:
            received = services.receive(
                services.context_request(locked.correlation_id, request.user),
                integration,
                locked.message_type,
                item["external_id"],
                item["data"],
                source=MessageSource.FILE,
                correlation_id=locked.correlation_id,
            )
            if received.duplicate:
                counts["duplicate"] += 1
            elif received.message.status == MessageStatus.PROCESSED:
                counts["processed"] += 1
            elif received.message.status == MessageStatus.CONFLICT:
                counts["conflict"] += 1
            else:
                counts["rejected"] += 1
        locked.status = FileStatus.IMPORTED
        locked.imported_at = timezone.now()
        locked.imported_by = request.user
        locked.counts = {**locked.counts, "import": counts}
        locked.save(update_fields=["status", "imported_at", "imported_by", "counts"])
        services._audit(
            request,
            services.Action.INTEGRATION_FILE_IMPORTED,
            integration=integration,
            file=locked.file_name,
            sha256=locked.sha256,
            counts=counts,
            correlation=locked.correlation_id,
        )
    return locked
