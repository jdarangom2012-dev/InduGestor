"""Armado de los tableros fijos (Sprint 16, decisión 1).

Cada tablero es una lista de bloques con sus KPIs y el estado de sus fuentes. El resultado se
guarda 60 segundos en caché con una llave que incluye el usuario, sus plantas visibles y los
filtros: dos usuarios con alcances distintos nunca comparten una respuesta.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from django.core.cache import cache
from django.utils import timezone

from . import kpis
from .models import DashboardType
from .scope import Scope
from .sources import REFRESH_SECONDS, sources

CACHE_PREFIX = "dash:v1:"


def cache_key(kind: str, user_id: Any, plant_ids: set[Any], filters: dict[str, Any]) -> str:
    raw = json.dumps(
        {"k": kind, "u": str(user_id), "p": sorted(map(str, plant_ids)), "f": filters},
        sort_keys=True,
    )
    return CACHE_PREFIX + hashlib.sha256(raw.encode()).hexdigest()


def _company_ids(scope: Scope) -> list[Any]:
    return sorted({w.plant.company_id for w in scope.windows}, key=str)


def _plant_ids(scope: Scope) -> list[Any]:
    return [w.plant.pk for w in scope.windows]


def executive(scope: Scope, now: datetime) -> list[dict[str, Any]]:
    _, production = kpis.production_kpis(scope)
    oee_items, oee_detail = kpis.oee(scope, now)
    stops = kpis.downtime(scope, now)
    return [
        {
            "code": "kpis",
            "title": "Indicadores del periodo",
            "kpis": [
                *production,
                oee_items[0],
                kpis.first_quality(scope),
                *kpis.compliance(scope, now),
                stops["kpi"],
            ],
        },
        {"code": "production_series", "title": "Producción buena", **kpis.production_series(scope)},
        {"code": "by_plant", "title": "Por planta", "rows": kpis.production_by_plant(scope)},
        {"code": "oee", "title": "OEE por línea", "kpis": oee_items, **oee_detail},
        {"code": "downtime", "title": "Paros principales", **stops},
    ]


def plant(scope: Scope, now: datetime) -> list[dict[str, Any]]:
    _, production = kpis.production_kpis(scope)
    oee_items, oee_detail = kpis.oee(scope, now)
    stops = kpis.downtime(scope, now)
    consumption = kpis.consumption_deviation(scope)
    return [
        {
            "code": "kpis",
            "title": "Indicadores de la planta",
            "kpis": [*production, *oee_items, stops["kpi"], consumption["kpi"]],
        },
        {"code": "production_series", "title": "Producción buena", **kpis.production_series(scope)},
        {"code": "oee", "title": "OEE por línea", "kpis": oee_items, **oee_detail},
        {"code": "downtime", "title": "Paros", **stops},
        {"code": "consumption", "title": "Consumo real contra teórico", **consumption},
        {
            "code": "compliance",
            "title": "Cumplimiento del plan",
            "kpis": kpis.compliance(scope, now),
        },
    ]


def shift(scope: Scope, now: datetime) -> list[dict[str, Any]]:
    _, production = kpis.production_kpis(scope)
    oee_items, _ = kpis.oee(scope, now)
    stops = kpis.downtime(scope, now)
    panel = kpis.shift_panel(scope, now)
    consumption = kpis.consumption_deviation(scope, limit=20)
    return [
        {
            "code": "kpis",
            "title": "Indicadores del turno",
            "kpis": [*production, oee_items[0], stops["kpi"]],
        },
        {"code": "runs", "title": "Ejecuciones abiertas", "rows": panel["runs"]},
        {
            "code": "deviations",
            "title": "Desviaciones",
            "open_stops": panel["open_stops"],
            "unclassified_stops": panel["unclassified_stops"],
            "handover_pending": panel["handover_pending"],
            "consumption": consumption["deviations"],
        },
        {"code": "priorities", "title": "Prioridades", "rows": panel["priorities"]},
        {
            "code": "production_series",
            "title": "Producción por hora",
            **kpis.production_series(scope),
        },
    ]


def quality(scope: Scope, now: datetime) -> list[dict[str, Any]]:
    _, production = kpis.production_kpis(scope)
    oee_items, _ = kpis.oee(scope, now)
    status = kpis.quality_status(scope)
    return [
        {
            "code": "kpis",
            "title": "Indicadores de calidad",
            "kpis": [kpis.first_quality(scope), production[1], oee_items[3]],
        },
        {
            "code": "status",
            "title": "Bloqueos y no conformidades",
            **{k: v for k, v in status.items() if k not in ("blocked", "nonconformances")},
        },
        {"code": "blocked", "title": "Lotes bloqueados", "rows": status["blocked"]},
        {
            "code": "nonconformances",
            "title": "No conformidades abiertas",
            "rows": status["nonconformances"],
        },
        {"code": "rejects", "title": "Rechazo por causa", "rows": kpis.rejects_by_reason(scope)},
    ]


def operations(scope: Scope, now: datetime, user: Any) -> list[dict[str, Any]]:
    from apps.operations.health import summary

    return [{"code": "health", "title": "Salud del sistema", **summary(user, now=now)}]


BUILDERS = {
    DashboardType.EXECUTIVE: executive,
    DashboardType.PLANT: plant,
    DashboardType.SHIFT: shift,
    DashboardType.QUALITY: quality,
}


def build(
    kind: str,
    scope: Scope,
    *,
    user: Any,
    visible_plants: set[Any],
    now: datetime | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    now = now or timezone.now()
    key = cache_key(kind, user.pk, visible_plants, scope.filters)
    if use_cache:
        cached = cache.get(key)
        if cached is not None:
            return {**cached, "cached": True}
    if kind == DashboardType.OPERATIONS:
        blocks = operations(scope, now, user)
    else:
        blocks = BUILDERS[kind](scope, now)  # type: ignore[index]
    body = {
        "type": kind,
        "label": DashboardType(kind).label,
        "scope": scope.describe(),
        "sources": sources(_plant_ids(scope), _company_ids(scope), now),
        "blocks": blocks,
        "generated_at": now.isoformat(),
        "cached": False,
    }
    if use_cache:
        cache.set(key, body, REFRESH_SECONDS)
    return body
