"""Configuración y lectura periódica del SQL Server de un cliente (ADR-0013).

``run_due`` corre en el programador (``run_integrations``), nunca en una petición HTTP: reclama
las conexiones activas que tocan, lee las vistas autorizadas y convierte cada fila nueva o
distinta en un mensaje de entrada, con el mismo procesamiento que la API y los archivos. Así las
órdenes nacen en **borrador**, un registro repetido no hace nada y todo queda en el monitor.

- Primero materiales y productos; después las órdenes que los usan.
- ``SqlServerRecord`` guarda la huella del último contenido de cada registro. Lo que no cambió no
  genera mensajes; lo que cambia, y también lo que vuelve a un valor anterior, sí.
- Un registro que deja de aparecer en la vista no se borra ni se cancela en el MES.
- Un rechazo por un código que faltaba se reintenta solo, como máximo una vez por hora.
"""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.catalog.models import MaterialType
from apps.common.correlation import new_correlation_id
from apps.common.errors import Conflict

from . import mapping, services, sqlserver
from .models import (
    MAX_ATTEMPTS,
    Direction,
    IntegrationType,
    MessageSource,
    MessageStatus,
    MessageType,
    SqlRunStatus,
    SqlRunTrigger,
    SqlServerConnection,
    SqlServerRecord,
    SqlServerRun,
)

log = logging.getLogger(__name__)
Action = AuditEvent.Action
COMPONENT = "component"
FIXED = "="
FIXED_MAX = 100
# Tiempo máximo de proceso por conexión y vuelta; lo que falte sigue en la siguiente.
BUDGET_SECONDS = 40
COMPONENTS_PER_ORDER = 20
# «Probar conexión» sí corre en la petición: tiene su propio tope, más corto.
CHECK_SECONDS = 15
MAX_BACKOFF = timedelta(hours=1)
RETRY_AFTER = timedelta(hours=1)
RUN_DAYS = 90
PROBLEMS_MAX = 20

# Sección → (campo de la vista, campos del contrato y si son obligatorios).
SECTIONS: dict[str, tuple[str, dict[str, bool]]] = {
    MessageType.ORDER: (
        "orders_view",
        {**mapping.CONTRACTS[MessageType.ORDER], "plant_code": False},
    ),
    COMPONENT: ("components_view", {"external_no": True, **mapping.LINE_CONTRACT}),
    MessageType.MATERIAL: ("materials_view", mapping.CONTRACTS[MessageType.MATERIAL]),
    MessageType.PRODUCT: ("products_view", mapping.CONTRACTS[MessageType.PRODUCT]),
}
VIEW_LABELS = {
    MessageType.ORDER: "Órdenes",
    COMPONENT: "Componentes",
    MessageType.MATERIAL: "Materiales",
    MessageType.PRODUCT: "Productos",
}
# Lo que se puede dejar como valor fijo («=KG»): nunca la clave de un registro.
KEYS = {"external_no", "code", "material_code"}
CODE_KINDS = {
    "plant_code": "plant",
    "line_code": "line",
    "uom": "unit",
    "base_uom": "unit",
    "external_type": "order_type",
}
MOMENTS = {"planned_start", "planned_end"}
NUMBERS = {"quantity", "priority", "position"}
DATE_FORMATS = (
    "%Y%m%d",
    "%Y%m%d%H%M%S",
    "%d/%m/%Y",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
)
# Fechas que un ERP usa como «sin fecha».
NO_DATE = {"00000000", "00000000000000"}


# Validación de la configuración --------------------------------------------------------------


def validate_config(
    connection: SqlServerConnection, has_plant: bool | None = None
) -> dict[str, list[str]]:
    """Problemas por campo del formulario (vacío si la configuración sirve)."""
    if has_plant is None:
        has_plant = connection.integration.plant_id is not None
    problems: dict[str, list[str]] = {}
    for section, (view_field, contract) in SECTIONS.items():
        view = getattr(connection, view_field)
        rules = connection.columns.get(section, {})
        if not view:
            continue
        try:
            sqlserver.split_view(view)
        except sqlserver.SqlError as exc:
            problems.setdefault(view_field, []).append(exc.message)
        for name, required in contract.items():
            path = f"{section}__{name}"
            value = rules.get(name, "")
            if not value:
                if required:
                    problems.setdefault(path, []).append(
                        "Escribe la columna de la vista"
                        + ("." if name in KEYS else " (o =valor para un valor fijo).")
                    )
                continue
            if value.startswith(FIXED):
                if name in KEYS:
                    problems.setdefault(path, []).append(
                        "Este dato identifica al registro: tiene que venir de una columna."
                    )
                elif not 1 <= len(value[1:].strip()) <= FIXED_MAX:
                    problems.setdefault(path, []).append("Escribe el valor fijo después del =.")
            else:
                try:
                    sqlserver.quote(value)
                except sqlserver.SqlError as exc:
                    problems.setdefault(path, []).append(exc.message)
    if connection.components_view and not connection.orders_view:
        problems.setdefault("components_view", []).append(
            "Los componentes necesitan la vista de órdenes."
        )
    if not (connection.orders_view or connection.materials_view or connection.products_view):
        problems.setdefault("orders_view", []).append(
            "Indica al menos una vista: órdenes, materiales o productos."
        )
    order = connection.columns.get(MessageType.ORDER, {})
    if connection.orders_view and not order.get("plant_code") and not has_plant:
        problems.setdefault(f"{MessageType.ORDER}__plant_code", []).append(
            "Escribe la columna de la planta o elige la planta por defecto."
        )
    return problems


# Configuración -------------------------------------------------------------------------------

CONNECTION_FIELDS = (
    "host",
    "port",
    "database",
    "username",
    "timezone",
    "interval_minutes",
    "max_rows",
    "orders_view",
    "components_view",
    "materials_view",
    "products_view",
    "columns",
)


def create(
    request: HttpRequest,
    connection: SqlServerConnection,
    identity: dict[str, Any],
    password: str,
) -> SqlServerConnection:
    """Crea la integración y su conexión, inactivas."""
    with transaction.atomic():
        connection.integration = services.create_integration(
            request,
            {
                **identity,
                "type": IntegrationType.SQLSERVER,
                "direction": Direction.INBOUND,
            },
        )
        connection.company = identity["company"]
        connection.created_by = connection.updated_by = request.user  # type: ignore[assignment]
        sqlserver.set_password(connection, password)
        connection.save(force_insert=True)
        services._audit(
            request,
            Action.INTEGRATION_UPDATED,
            integration=connection.integration,
            changes={
                name: {"before": "", "after": str(getattr(connection, name))}
                for name in CONNECTION_FIELDS
            },
        )
    return connection


def update(
    request: HttpRequest,
    connection: SqlServerConnection,
    identity: dict[str, Any],
    password: str,
) -> SqlServerConnection:
    """Guarda los cambios. Con otro servidor, puerto o usuario la contraseña se pide de nuevo."""
    with transaction.atomic():
        services.update_integration(request, connection.integration, identity)
        saved = SqlServerConnection.objects.select_for_update().get(pk=connection.pk)
        changes = {
            name: {"before": str(getattr(saved, name)), "after": str(getattr(connection, name))}
            for name in CONNECTION_FIELDS
            if getattr(saved, name) != getattr(connection, name)
        }
        if password:
            sqlserver.set_password(connection, password)
            changes["password"] = {"before": "***", "after": "*** (cambiada)"}
        elif {"host", "port", "username"} & set(changes):
            raise Conflict(
                "Escribe la contraseña otra vez: cambió el servidor, el puerto o el usuario.",
                code="password_required",
            )
        if not changes:
            return connection
        connection.updated_by = request.user  # type: ignore[assignment]
        connection.failures = 0
        connection.save(
            update_fields=[
                *CONNECTION_FIELDS,
                "password_cipher",
                "password_nonce",
                "password_key_id",
                "failures",
                "updated_by",
                "updated_at",
            ]
        )
        services._audit(
            request,
            Action.INTEGRATION_UPDATED,
            integration=connection.integration,
            changes=changes,
        )
    return connection


def after_enabled(connection: SqlServerConnection) -> None:
    SqlServerConnection.objects.filter(pk=connection.pk).update(
        next_run_at=timezone.now(), failures=0
    )


def request_run(request: HttpRequest, connection: SqlServerConnection) -> None:
    """«Leer ahora»: el programador la toma en su próxima vuelta (menos de un minuto)."""
    if not connection.integration.is_active:
        raise Conflict("Activa la conexión antes de leer.", code="integration_inactive")
    SqlServerConnection.objects.filter(pk=connection.pk).update(
        next_run_at=timezone.now(), requested_by=request.user
    )


# Probar conexión -----------------------------------------------------------------------------


def check(connection: SqlServerConnection) -> list[dict[str, Any]]:
    """Comprobación corta: acceso, solo lectura, vistas y columnas. No trae datos."""
    checks: list[dict[str, Any]] = []
    deadline = time.monotonic() + CHECK_SECONDS

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    try:
        with sqlserver.connect(connection, timeout=sqlserver.TEST_TIMEOUT) as reader:
            add("connection", True, "SQL Server respondió y la conexión va cifrada.")
            if reader.can_write():
                add(
                    "read_only",
                    False,
                    "El usuario puede modificar la base de datos. Usa uno que solo tenga permiso "
                    "de lectura (SELECT) sobre las vistas.",
                )
            else:
                add("read_only", True, "El usuario es de solo lectura.")
            for section, (view_field, _) in SECTIONS.items():
                view = getattr(connection, view_field)
                if not view:
                    continue
                label = VIEW_LABELS[section]
                if time.monotonic() > deadline:
                    add(section, False, f"{label}: SQL Server responde muy lento; no se probó.")
                    continue
                try:
                    available = {name.lower() for name in reader.columns(view)}
                    missing = [
                        n for n in _columns(connection, section) if n.lower() not in available
                    ]
                    if missing:
                        add(section, False, f"{label}: falta la columna «{'», «'.join(missing)}».")
                    elif reader.can_write_view(view):
                        add(section, False, f"{label}: el usuario puede modificar «{view}».")
                    else:
                        reader.rows_probe(view, _columns(connection, section))
                        add(section, True, f"{label}: la vista «{view}» se lee bien.")
                except sqlserver.SqlError as exc:
                    add(section, False, f"{label}: {exc.message}")
    except sqlserver.SqlError as exc:
        add("connection", False, exc.message)
    return checks


# Lectura -------------------------------------------------------------------------------------


@dataclass
class Tally:
    counts: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    pending: bool = False

    def add(self, name: str, amount: int = 1) -> None:
        self.counts[name] = self.counts.get(name, 0) + amount

    def note(self, text: str) -> None:
        self.add("skipped")
        if len(self.problems) < PROBLEMS_MAX:
            self.problems.append(text[:300])


def _rules(connection: SqlServerConnection, section: str) -> dict[str, str]:
    contract = SECTIONS[section][1]
    return {
        name: value
        for name, value in connection.columns.get(section, {}).items()
        if value and name in contract
    }


def _columns(connection: SqlServerConnection, section: str) -> list[str]:
    return [v for v in _rules(connection, section).values() if not v.startswith(FIXED)]


def _number(value: Any) -> str:
    try:
        number = Decimal(str(value).strip())
    except ArithmeticError:
        return str(value).strip()
    if not number.is_finite():
        return str(value)
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _moment(value: Any, zone: ZoneInfo) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if not text or text in NO_DATE:
            return None
        parsed: datetime | None = None
        for pattern in DATE_FORMATS:
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
        if parsed is None:
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError:
                return text  # el procesador lo rechaza con su motivo
        value = parsed
    elif isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    if not isinstance(value, datetime):
        return str(value)
    if value.year <= 1900:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=zone)
    return value.astimezone(UTC).isoformat()


def _material_type(text: str) -> str:
    for value, label in MaterialType.choices:
        if text.casefold() in (value, str(label).casefold()):
            return value
    return text


def convert(
    row: dict[str, Any], rules: dict[str, str], zone: ZoneInfo, resolver: mapping.Resolver
) -> dict[str, Any]:
    """Una fila de la vista en los nombres y formatos del contrato interno."""
    data: dict[str, Any] = {}
    for name, rule in rules.items():
        value = rule[1:].strip() if rule.startswith(FIXED) else row.get(rule)
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            continue
        if name in MOMENTS:
            value = _moment(value, zone)
            if value is None:
                continue
        elif name in NUMBERS:
            value = _number(value)
        elif not isinstance(value, bool):
            # Un código numérico (int o decimal) llega sin ceros ni punto sobrantes.
            value = _number(value) if isinstance(value, int | float | Decimal) else str(value)
        if name in CODE_KINDS:
            value = resolver.code(CODE_KINDS[name], str(value)) or value
        elif name == "material_type":
            value = _material_type(str(value))
        data[name] = value
    return data


def _collect(
    rows: list[dict[str, Any]], key_name: str, label: str, tally: Tally
) -> dict[str, dict[str, Any]]:
    """Registros por clave. Una clave repetida con otro contenido no se aplica: es ambigua."""
    found: dict[str, dict[str, Any]] = {}
    ambiguous: set[str] = set()
    for number, data in enumerate(rows, start=1):
        key = str(data.get(key_name, ""))
        if not key or len(key) > 100:
            tally.note(f"{label}: la fila {number} no tiene un código válido.")
            continue
        if key in found and found[key] != data and key not in ambiguous:
            ambiguous.add(key)
            tally.note(f"{label}: «{key}» viene repetido con datos distintos; no se aplicó.")
        found.setdefault(key, data)
    for key in ambiguous:
        found.pop(key)
    return found


def read(
    connection: SqlServerConnection, reader: sqlserver.Reader, tally: Tally
) -> list[tuple[str, dict[str, dict[str, Any]]]]:
    """Trae las vistas configuradas y arma los registros, sin escribir en el MES."""
    zone = ZoneInfo(connection.timezone)
    resolver = mapping.Resolver(connection.company_id, connection.integration.system)

    def section(name: str, limit: int) -> list[dict[str, Any]]:
        view = getattr(connection, SECTIONS[name][0])
        rules = _rules(connection, name)
        rows = reader.rows(view, _columns(connection, name), limit)
        tally.add(f"read_{name}", len(rows))
        return [convert(row, rules, zone, resolver) for row in rows]

    batches: list[tuple[str, dict[str, dict[str, Any]]]] = []
    limit = connection.max_rows
    for kind in (MessageType.MATERIAL, MessageType.PRODUCT):
        if getattr(connection, SECTIONS[kind][0]):
            label = VIEW_LABELS[kind]
            batches.append((kind, _collect(section(kind, limit), "code", label, tally)))
    if connection.orders_view:
        plant = connection.integration.plant
        rows = section(MessageType.ORDER, limit)
        if plant is not None:
            for data in rows:
                data.setdefault("plant_code", plant.code)
        orders = _collect(rows, "external_no", "Órdenes", tally)
        for data in orders.values():
            data[mapping.LINES_FIELD] = []
        if connection.components_view:
            for component in section(COMPONENT, limit * COMPONENTS_PER_ORDER):
                order = orders.get(str(component.pop("external_no", "")))
                # Una orden sin componentes puede traer una fila vacía (LEFT JOIN).
                if order is not None and {"material_code", "quantity"} & set(component):
                    order[mapping.LINES_FIELD].append(component)
            for data in orders.values():
                # La vista no garantiza el orden: se fija para que no parezca un cambio.
                data[mapping.LINES_FIELD].sort(key=_line_order)
        batches.append((MessageType.ORDER, orders))
    return batches


def _line_order(line: dict[str, Any]) -> tuple[int, Decimal, str, str]:
    position = str(line.get("position", ""))
    try:
        number = Decimal(position)
    except ArithmeticError:
        number = Decimal(0)
    if not number.is_finite():
        number = Decimal(0)
    return (
        0 if position else 1,
        number,
        str(line.get("material_code", "")),
        str(line.get("quantity", "")),
    )


def _tally_message(tally: Tally, status: str) -> None:
    tally.add("processed" if status == MessageStatus.PROCESSED else "rejected")


def apply_batch(
    connection: SqlServerConnection,
    kind: str,
    items: dict[str, dict[str, Any]],
    correlation: str,
    tally: Tally,
    deadline: float,
) -> None:
    known = {
        record.key: record
        for record in SqlServerRecord.objects.filter(
            connection=connection, message_type=kind
        ).select_related("message")
    }
    retry_before = timezone.now() - RETRY_AFTER
    for key, data in items.items():
        digest = hashlib.sha256(services.canonical_bytes(data)).hexdigest()
        record = known.get(key)
        same = record is not None and record.content_hash == digest
        if same and not _should_retry(record, retry_before):
            tally.add("unchanged")
            continue
        if time.monotonic() > deadline:
            tally.pending = True
            tally.add("pending")
            continue
        if same:
            assert record is not None and record.message is not None
            message = services.retry(
                services.context_request(correlation),
                record.message,
                "Reintento automático: pudo crearse el código que faltaba.",
            )
            record.save(update_fields=["updated_at"])
            _tally_message(tally, message.status)
            continue
        change_no = record.change_no + 1 if record is not None else 1
        # Registro y mensaje van juntos: un corte no deja un cambio marcado y sin aplicar.
        with transaction.atomic():
            received = services.receive(
                services.context_request(correlation),
                connection.integration,
                kind,
                f"{key[:60]}#{change_no}-{digest[:16]}",
                data,
                source=MessageSource.SQLSERVER,
                # Reintentar a mano una versión vieja no pisa una orden ya actualizada.
                revision=change_no if kind == MessageType.ORDER else None,
                correlation_id=correlation,
            )
            SqlServerRecord.objects.update_or_create(
                connection=connection,
                message_type=kind,
                key=key,
                defaults={
                    "content_hash": digest,
                    "change_no": change_no,
                    "message": received.message,
                },
            )
        _tally_message(tally, received.message.status)


def _should_retry(record: SqlServerRecord | None, before: datetime) -> bool:
    message = record.message if record is not None else None
    return (
        record is not None
        and message is not None
        and message.status == MessageStatus.REJECTED
        and message.attempts < MAX_ATTEMPTS
        and message.payload_ref_id is not None
        and record.updated_at < before
        and any(item.get("code") in ("unknown_code", "internal_error") for item in message.errors)
    )


def run(connection: SqlServerConnection, actor: Any = None) -> SqlServerRun:
    """Una lectura completa. Un fallo queda escrito en la lectura; no se propaga."""
    started = timezone.now()
    correlation = new_correlation_id()
    tally = Tally()
    error = ""
    try:
        problems = validate_config(connection)
        if problems:
            raise sqlserver.SqlError(
                "invalid_config", "La configuración está incompleta; revísala en Jazzmin."
            )
        with sqlserver.connect(connection) as reader:
            if reader.can_write():
                raise sqlserver.SqlError(
                    "not_read_only", "El usuario de SQL Server dejó de ser de solo lectura."
                )
            batches = read(connection, reader, tally)
        deadline = time.monotonic() + BUDGET_SECONDS
        for kind, items in batches:
            apply_batch(connection, kind, items, correlation, tally, deadline)
    except sqlserver.SqlError as exc:
        error = exc.message
    except Exception:
        log.exception("Error inesperado al leer la conexión SQL Server %s", connection.pk)
        error = "Error interno al leer; revisa el registro del servidor."
    if error:
        status = SqlRunStatus.ERROR
    elif tally.problems or tally.counts.get("rejected"):
        status = SqlRunStatus.PARTIAL
    else:
        status = SqlRunStatus.OK
    return _finish(connection, actor, started, correlation, tally, status, error)


def _finish(
    connection: SqlServerConnection,
    actor: Any,
    started: datetime,
    correlation: str,
    tally: Tally,
    status: str,
    error: str,
) -> SqlServerRun:
    now = timezone.now()
    with transaction.atomic():
        locked = SqlServerConnection.objects.select_for_update().get(pk=connection.pk)
        record = SqlServerRun.objects.create(
            connection=locked,
            trigger=SqlRunTrigger.MANUAL if actor is not None else SqlRunTrigger.SCHEDULE,
            actor=actor,
            started_at=started,
            finished_at=now,
            status=status,
            counts=tally.counts,
            problems=[error, *tally.problems] if error else tally.problems,
            correlation_id=correlation,
        )
        changed_state = locked.last_status != status or locked.last_error != error
        locked.last_run_at = now
        locked.last_status = status
        locked.last_error = error[:500]
        locked.failures = locked.failures + 1 if error else 0
        # Con «Leer ahora» pedido durante la lectura, ``requested_by`` sigue puesto: no se pisa.
        if locked.requested_by_id is None:
            wait = timedelta(minutes=locked.interval_minutes)
            if tally.pending:
                wait = timedelta(0)
            elif error:
                wait = max(wait, min(wait * 2 ** min(locked.failures - 1, 10), MAX_BACKOFF))
            locked.next_run_at = started + wait
        locked.save(
            update_fields=["last_run_at", "last_status", "last_error", "failures", "next_run_at"]
        )
        # Las lecturas sin novedad quedan en su historial; la auditoría recibe lo demás.
        moved = tally.counts.get("processed") or tally.counts.get("rejected")
        if moved or changed_state or actor is not None:
            services._audit(
                services.context_request(correlation, actor),
                Action.INTEGRATION_SQL_READ,
                integration=locked.integration,
                outcome=(
                    AuditEvent.Outcome.FAILURE
                    if status == SqlRunStatus.ERROR
                    else AuditEvent.Outcome.SUCCESS
                ),
                status=status,
                counts=tally.counts,
                error=error,
            )
    return record


def _claim(now: datetime) -> tuple[SqlServerConnection, Any] | None:
    """Reserva la siguiente conexión vencida; otro proceso en paralelo no la repite."""
    with transaction.atomic():
        connection = (
            SqlServerConnection.objects.select_for_update(of=("self",), skip_locked=True)
            .select_related("integration__plant", "requested_by")
            .filter(integration__is_active=True)
            .filter(Q(next_run_at__isnull=True) | Q(next_run_at__lte=now))
            .order_by("next_run_at")
            .first()
        )
        if connection is None:
            return None
        actor = connection.requested_by
        connection.requested_by = None
        connection.next_run_at = now + timedelta(minutes=max(connection.interval_minutes, 5))
        connection.save(update_fields=["requested_by", "next_run_at"])
    return connection, actor


def run_due(now: datetime | None = None) -> dict[str, int]:
    """Lee las conexiones que tocan. Una caída o lenta no impide leer las demás."""
    now = now or timezone.now()
    totals = {"sql_runs": 0, "sql_errors": 0, "sql_changes": 0}
    seen: set[Any] = set()
    while (claimed := _claim(now)) is not None:
        connection, actor = claimed
        if connection.pk in seen:  # pragma: no cover - el reclamo ya la movió al futuro
            break
        seen.add(connection.pk)
        record = run(connection, actor)
        totals["sql_runs"] += 1
        totals["sql_errors"] += record.status == SqlRunStatus.ERROR
        totals["sql_changes"] += record.counts.get("processed", 0)
    return totals


def purge(now: datetime | None = None) -> int:
    before = (now or timezone.now()) - timedelta(days=RUN_DAYS)
    return SqlServerRun.objects.filter(started_at__lt=before).delete()[0]
