"""Eventos de ejecución: esquema versionado y lista cerrada de claves por tipo.

El servidor construye cada payload; React nunca envía JSON para guardarlo como evento. Una clave
fuera de la lista del tipo es un error de programación (``ValueError``), no un dato aceptado.
"""

import json
from typing import Any

from django.utils import timezone

from apps.common.correlation import get_correlation_id

from .models import PAYLOAD_SCHEMA, EventType, ExecutionEvent, ProductionRun

SCHEMAS: dict[str, frozenset[str]] = {
    EventType.RUN_STARTED: frozenset(
        {
            "order_no",
            "batch_code",
            "assigned_quantity",
            "uom",
            "shift",
            "shift_date",
            "shift_explicit",
            "line_mode",
            "planned_cycles",
            "operators",
            "start_checks",
        }
    ),
    EventType.RUN_PAUSED: frozenset({"reason", "comment", "handover_pending"}),
    EventType.RUN_RESUMED: frozenset({"pause_seconds"}),
    EventType.QUANTITY_DECLARED: frozenset(
        {"declaration", "good", "rejected", "rework", "uom", "entered_uom", "cycle_no", "comment"}
    ),
    EventType.DECLARATION_CORRECTED: frozenset(
        {
            "declaration",
            "corrects",
            "good",
            "rejected",
            "rework",
            "uom",
            "entered_uom",
            "cycle_no",
            "reason",
            "comment",
        }
    ),
    EventType.OPERATOR_ASSIGNED: frozenset({"user", "reason"}),
    EventType.OPERATOR_RELEASED: frozenset({"user", "reason"}),
    EventType.SHIFT_CHANGED: frozenset({"from_shift", "from_date", "to_shift", "to_date"}),
    EventType.HANDOVER_COMPLETED: frozenset({"shift", "shift_date", "operators", "reason"}),
    EventType.RUN_COMPLETED: frozenset(
        {"good", "rejected", "rework", "uom", "short_closed", "deviation", "reason", "cycles"}
    ),
    EventType.RUN_ABORTED: frozenset({"reason", "comment", "handover_pending", "order_status"}),
}


def payload(event_type: str, **data: Any) -> dict[str, Any]:
    allowed = SCHEMAS[event_type]
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"Claves no permitidas en {event_type}: {sorted(unknown)}")
    return json.loads(json.dumps(data, default=str))


def emit(
    request: Any,
    run: ProductionRun,
    event_type: str,
    *,
    device_time: Any = None,
    **data: Any,
) -> ExecutionEvent:
    """Agrega el evento con la siguiente secuencia. La ejecución ya está bloqueada por el
    servicio; ``next_event_seq`` se guarda junto con el resto de cambios de la ejecución."""
    seq = run.next_event_seq
    run.next_event_seq = seq + 1
    ProductionRun.objects.filter(pk=run.pk).update(next_event_seq=run.next_event_seq)
    return ExecutionEvent.objects.create(
        company_id=run.company_id,
        run=run,
        seq=seq,
        event_type=event_type,
        occurred_at=timezone.now(),
        device_time=device_time,
        actor=getattr(request, "user", None) if request else None,
        schema_version=PAYLOAD_SCHEMA,
        payload=payload(event_type, **data),
        correlation_id=get_correlation_id(request) if request else "",
    )
