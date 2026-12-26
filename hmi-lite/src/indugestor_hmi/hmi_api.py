"""API local del Sprint 13: pantallas, catálogo de widgets, alarmas, tendencias y canal en vivo."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from . import hmi_services as hmi
from . import screens
from .api import Ack, Eng, Strict, View, _bool_param, app_state, page_body, paginate, params
from .errors import ApiError

router = APIRouter(prefix="/api/local/v1")
MAX_LIVE_TAGS = 500


class ScreenIn(Strict):
    code: str = Field(max_length=64)
    name: str = Field(max_length=120)
    description: str | None = Field(default=None, max_length=500)


class ScreenPatch(Strict):
    row_version: int
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class Versioned(Strict):
    row_version: int


class DraftIn(Strict):
    row_version: int
    layout: dict[str, Any]


class LayoutIn(Strict):
    layout: dict[str, Any]


class RollbackIn(Strict):
    row_version: int
    version: int = Field(ge=1)


class CloneIn(Strict):
    code: str = Field(max_length=64)
    name: str = Field(max_length=120)


class RuleIn(Strict):
    code: str = Field(max_length=64)
    tag_id: str = Field(max_length=64)
    kind: Literal["high", "low", "digital"]
    threshold: str | float | int | bool
    hysteresis: str | float | int = 0
    delay_s: int = 0
    severity: Literal["critical", "high", "medium", "low"]
    message: str = Field(max_length=200)
    enabled: bool = True


class RulePatch(Strict):
    row_version: int
    tag_id: str | None = Field(default=None, max_length=64)
    kind: Literal["high", "low", "digital"] | None = None
    threshold: str | float | int | bool | None = None
    hysteresis: str | float | int | None = None
    delay_s: int | None = None
    severity: Literal["critical", "high", "medium", "low"] | None = None
    message: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None


class AckIn(Strict):
    comment: str = Field(max_length=500)


# Catálogo y pantallas ------------------------------------------------------------------------


@router.get("/widget-types")
async def widget_types(ctx: View) -> dict:
    return {
        "schema": screens.LAYOUT_SCHEMA,
        "columns": screens.COLUMNS,
        "max_rows": screens.MAX_ROWS,
        "max_widgets": screens.MAX_WIDGETS,
        "tones": list(screens.TONES),
        "pictograms": list(screens.PICTOGRAMS),
        "results": screens.widget_types(),
    }


@router.get("/screens")
async def list_screens(request: Request, ctx: View) -> dict:
    """Ingeniería ve todas; los demás roles solo las publicadas y sin el borrador."""
    query = params(request, {"q"})
    results = hmi.list_screens(ctx, query.get("q"))
    if ctx.role != "engineering":
        results = [{**s, "draft": None} for s in results if s["published"]]
    return {"count": len(results), "results": results}


@router.post("/screens", status_code=201)
async def create_screen(body: ScreenIn, ctx: Eng) -> dict:
    return hmi.create_screen(ctx, body.model_dump())


@router.post("/screens/validate")
async def validate_layout(body: LayoutIn, ctx: Eng) -> dict:
    return hmi.validate_screen_layout(ctx, body.layout)


@router.get("/screens/{screen_id}")
async def get_screen(screen_id: str, ctx: Eng) -> dict:
    return hmi.get_screen(ctx, screen_id)


@router.get("/screens/{screen_id}/published")
async def published_screen(screen_id: str, ctx: View) -> dict:
    return hmi.published_screen(ctx, screen_id)


@router.patch("/screens/{screen_id}")
async def patch_screen(screen_id: str, body: ScreenPatch, ctx: Eng) -> dict:
    data = body.model_dump(exclude_unset=True)
    version = data.pop("row_version")
    return hmi.update_screen(ctx, screen_id, data, version)


@router.delete("/screens/{screen_id}", status_code=204)
async def delete_screen(screen_id: str, request: Request, ctx: Eng) -> None:
    query = params(request, {"row_version"})
    try:
        version = int(query.get("row_version", ""))
    except ValueError as exc:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"row_version": ["Indica la versión de la fila."]},
        ) from exc
    hmi.delete_screen(ctx, screen_id, version)


@router.put("/screens/{screen_id}/draft")
async def save_draft(screen_id: str, body: DraftIn, ctx: Eng) -> dict:
    return hmi.save_draft(ctx, screen_id, body.layout, body.row_version)


@router.post("/screens/{screen_id}/draft", status_code=201)
async def new_draft(screen_id: str, body: Versioned, ctx: Eng) -> dict:
    return hmi.new_draft(ctx, screen_id, body.row_version)


@router.post("/screens/{screen_id}/draft/discard")
async def discard_draft(screen_id: str, body: Versioned, ctx: Eng) -> dict:
    return hmi.discard_draft(ctx, screen_id, body.row_version)


@router.post("/screens/{screen_id}/publish")
async def publish(screen_id: str, body: Versioned, ctx: Eng) -> dict:
    return hmi.publish(ctx, screen_id, body.row_version)


@router.post("/screens/{screen_id}/rollback")
async def rollback(screen_id: str, body: RollbackIn, ctx: Eng) -> dict:
    return hmi.rollback(ctx, screen_id, body.version, body.row_version)


@router.post("/screens/{screen_id}/retire")
async def retire(screen_id: str, body: Versioned, ctx: Eng) -> dict:
    return hmi.retire(ctx, screen_id, body.row_version)


@router.post("/screens/{screen_id}/clone", status_code=201)
async def clone(screen_id: str, body: CloneIn, ctx: Eng) -> dict:
    return hmi.clone_screen(ctx, screen_id, body.model_dump())


# Alarmas -------------------------------------------------------------------------------------


@router.get("/alarms/rules")
async def list_rules(ctx: View) -> dict:
    results = hmi.list_rules(ctx)
    return {"count": len(results), "results": results}


@router.post("/alarms/rules", status_code=201)
async def create_rule(body: RuleIn, ctx: Eng) -> dict:
    return hmi.create_rule(ctx, body.model_dump())


@router.get("/alarms/rules/{rule_id}")
async def get_rule(rule_id: str, ctx: View) -> dict:
    return hmi.get_rule(ctx, rule_id)


@router.patch("/alarms/rules/{rule_id}")
async def patch_rule(rule_id: str, body: RulePatch, ctx: Eng) -> dict:
    data = body.model_dump(exclude_unset=True)
    version = data.pop("row_version")
    return hmi.update_rule(ctx, rule_id, data, version)


@router.delete("/alarms/rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, ctx: Eng) -> None:
    hmi.delete_rule(ctx, rule_id)


@router.get("/alarms/active")
async def active(ctx: View) -> dict:
    return hmi.active_alarms(ctx)


@router.post("/alarms/{rule_id}/acknowledge")
async def acknowledge(rule_id: str, body: AckIn, ctx: Ack) -> dict:
    return hmi.acknowledge(ctx, rule_id, body.comment)


@router.get("/alarms/events")
async def alarm_events(request: Request, ctx: View) -> dict:
    query = params(request, {"rule", "kind", "severity", "from", "to"})
    page, size = paginate(request)
    filters: dict[str, Any] = {k: query[k] for k in ("rule", "kind", "severity") if k in query}
    if "kind" in filters and filters["kind"] not in (
        "activated",
        "acknowledged",
        "returned",
        "disabled",
    ):
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"kind": ["Usa activated, acknowledged, returned o disabled."]},
        )
    try:
        for key in ("from", "to"):
            if key in query:
                filters[key] = hmi.parse_moment(query[key])
    except ValueError as exc:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"from": ["Usa ISO 8601."]}
        ) from exc
    count, rows = hmi.alarm_history(ctx, filters, page, size)
    return page_body(count, page, size, rows)


# Tendencias ----------------------------------------------------------------------------------


@router.get("/trends")
async def trends(request: Request, ctx: View) -> dict:
    query = params(request, {"tags", "from", "to", "resolution"})
    tag_ids = [t for t in (query.get("tags") or "").split(",") if t]
    if not 1 <= len(tag_ids) <= hmi.TREND_MAX_TAGS or len(set(tag_ids)) != len(tag_ids):
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"tags": [f"Indica de 1 a {hmi.TREND_MAX_TAGS} tags distintos."]},
        )
    cache = ctx.runtime.cache.tags
    for tag_id in tag_ids:
        tag = cache.get(tag_id)
        if tag is None:
            raise ApiError(
                400,
                "validation_error",
                "Revisa los datos enviados.",
                {"tags": ["Un tag no existe en este nodo."]},
            )
        if tag.data_type.value not in ("int", "float"):
            raise ApiError(
                400,
                "validation_error",
                "Revisa los datos enviados.",
                {"tags": [f"{tag.code} no es numérico."]},
            )
    resolution = query.get("resolution", "auto")
    if resolution == "auto":
        seconds = None
    else:
        try:
            seconds = int(resolution)
        except ValueError:
            seconds = 0
        if not 1 <= seconds <= 86400:
            raise ApiError(
                400,
                "validation_error",
                "Revisa los datos enviados.",
                {"resolution": ["Usa auto o de 1 a 86400 segundos."]},
            )
    start, end = hmi.parse_range(
        query.get("from"), query.get("to"), ctx.now, app_state(request).settings.retention_days
    )
    return hmi.trends(ctx, tag_ids, start, end, seconds)


# Canal en vivo -------------------------------------------------------------------------------


@router.get("/live")
async def live(request: Request, ctx: View) -> StreamingResponse:
    """Server-Sent Events con valores y alarmas (decisión 9).

    Al conectar envía todo; luego solo lo que cambia, cada segundo. ``retry`` indica al
    navegador cuándo reintentar si el canal se corta; al reconectar recibe todo de nuevo.
    """
    from .api import value_out

    query = params(request, {"tags", "alarms", "limit"})
    tag_ids = [t for t in (query.get("tags") or "").split(",") if t][: MAX_LIVE_TAGS + 1]
    if len(tag_ids) > MAX_LIVE_TAGS:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"tags": [f"Hasta {MAX_LIVE_TAGS} tags por canal."]},
        )
    with_alarms = _bool_param(query.get("alarms"), "alarms") is not False
    try:
        limit = int(query["limit"]) if "limit" in query else None
    except ValueError:
        limit = -1
    if limit is not None and not 1 <= limit <= 10_000:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"limit": ["Entre 1 y 10000."]}
        )
    clock = app_state(request).clock
    runtime = ctx.runtime

    async def events():
        yield "retry: 3000\n\n"
        seen: dict[str, tuple] = {}
        alarm_version = -1
        sent = 0
        while True:
            ctx.now = clock.now()
            changed = []
            for tag_id in tag_ids:
                if tag_id not in runtime.cache.tags:
                    continue
                value = runtime.cache.values.get(tag_id)
                marker = (value.sequence, value.quality, value.received_ts) if value else None
                if tag_id not in seen or seen[tag_id] != marker:
                    seen[tag_id] = marker
                    changed.append(value_out(ctx, tag_id))
            sent += 1
            yield f"id: {sent}\nevent: values\ndata: {json.dumps(changed, ensure_ascii=False)}\n\n"
            if with_alarms and runtime.alarms.version != alarm_version:
                alarm_version = runtime.alarms.version
                body = {"summary": runtime.alarms.summary(), "results": runtime.alarms.snapshot()}
                yield f"event: alarms\ndata: {json.dumps(body, ensure_ascii=False)}\n\n"
            if limit is not None and sent >= limit:
                return
            if await request.is_disconnected():
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
