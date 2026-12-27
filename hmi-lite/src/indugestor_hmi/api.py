"""API local de HMI Lite bajo ``/api/local/v1``."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import security, services
from .drivers import simulator
from .errors import ApiError
from .services import Ctx
from .store import iso

router = APIRouter(prefix="/api/local/v1")
SESSION_COOKIE = "hmi_session"
UNSAFE = {"POST", "PATCH", "PUT", "DELETE"}
PAGE_SIZE_MAX = 200


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(Strict):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class DeviceIn(Strict):
    code: str = Field(max_length=64)
    name: str = Field(max_length=120)
    driver: Literal["simulator", "modbus_tcp", "opcua"] = "simulator"
    endpoint_profile: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class DevicePatch(Strict):
    row_version: int
    name: str | None = Field(default=None, max_length=120)
    endpoint_profile: dict[str, Any] | None = None
    enabled: bool | None = None


DataTypeLit = Literal["bool", "int", "float", "string"]


class TagIn(Strict):
    device_id: str = Field(max_length=64)
    code: str = Field(max_length=64)
    name: str = Field(max_length=120)
    address: str = Field(max_length=200)
    data_type: DataTypeLit
    access: Literal["read_only", "read_write"] = "read_only"
    scale: Decimal = Decimal(1)
    offset: Decimal = Decimal(0)
    unit: str | None = Field(default=None, max_length=20)
    poll_interval_ms: int = 1000
    deadband: Decimal = Decimal(0)
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    enabled: bool = True


class TagPatch(Strict):
    row_version: int
    name: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=200)
    data_type: DataTypeLit | None = None
    access: Literal["read_only", "read_write"] | None = None
    scale: Decimal | None = None
    offset: Decimal | None = None
    unit: str | None = Field(default=None, max_length=20)
    poll_interval_ms: int | None = None
    deadband: Decimal | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    enabled: bool | None = None


class TagBulkIn(Strict):
    device_id: str = Field(max_length=64)
    code_prefix: str = Field(min_length=1, max_length=50)
    name_prefix: str | None = Field(default=None, max_length=100)
    count: int
    start: int = Field(default=1, ge=0, le=999_999)
    address_template: str = Field(max_length=200)
    data_type: DataTypeLit = "float"
    unit: str | None = Field(default=None, max_length=20)
    poll_interval_ms: int = 1000
    deadband: Decimal = Decimal(0)
    min_value: Decimal | None = None
    max_value: Decimal | None = None


class FaultIn(Strict):
    target: str = Field(min_length=1, max_length=64)
    start: float = Field(ge=0, le=10_000_000)
    duration: float = Field(gt=0, le=10_000_000)
    every: float | None = Field(default=None, gt=0, le=10_000_000)


class ScenarioIn(Strict):
    code: str = Field(max_length=64)
    name: str = Field(max_length=120)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    epoch: datetime | None = None
    faults: list[FaultIn] = Field(default_factory=list)


class ScenarioPatch(Strict):
    row_version: int
    name: str | None = Field(default=None, max_length=120)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    epoch: datetime | None = None
    faults: list[FaultIn] | None = None


class PreviewIn(Strict):
    address: str = Field(max_length=200)
    scenario_id: str | None = Field(default=None, max_length=64)
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    tag_code: str = Field(default="PREVIEW", max_length=64)
    start: float = Field(default=0, ge=0, le=10_000_000)
    step: float = Field(default=1, ge=0.1, le=3600)
    count: int = Field(default=60, ge=1, le=600)


class ConnectionTestIn(Strict):
    driver: Literal["simulator", "modbus_tcp", "opcua"]
    endpoint_profile: dict[str, Any] = Field(default_factory=dict)
    device_id: str | None = Field(default=None, max_length=64)


class BrowseIn(Strict):
    node_id: str | None = Field(default=None, max_length=200)


class TrustIn(Strict):
    row_version: int
    sha256: str = Field(max_length=64)


class AddressCheckIn(Strict):
    device_id: str = Field(max_length=64)
    address: str = Field(max_length=200)
    data_type: DataTypeLit | None = None


class ImportIn(Strict):
    device_id: str = Field(max_length=64)
    format: Literal["csv", "json"] = "csv"
    content: str = Field(max_length=1_100_000)
    dry_run: bool = True


class NodePatch(Strict):
    name: str = Field(max_length=120)


# Contexto, sesión y permisos -----------------------------------------------------------------


def app_state(request: Request):
    return request.app.state.hmi


def current_user(request: Request) -> dict[str, Any]:
    state = app_state(request)
    user = security.session_user(
        state.store, request.cookies.get(SESSION_COOKIE), state.clock.now()
    )
    if user is None:
        raise ApiError(401, "not_authenticated", "Inicia sesión para continuar.")
    if request.method in UNSAFE:
        header = request.headers.get("x-csrf-token", "")
        if not header or header != user["csrf_token"]:
            raise ApiError(
                403,
                "csrf_failed",
                "La sesión de seguridad venció. Recarga la página e inténtalo de nuevo.",
            )
    return user


def make_ctx(request: Request, user: dict[str, Any] | None, actor: str | None = None) -> Ctx:
    state = app_state(request)
    return Ctx(
        store=state.store,
        runtime=state.runtime,
        now=state.clock.now(),
        actor=actor or (user["username"] if user else "anonymous"),
        source=request.client.host if request.client else None,
        correlation_id=request.state.correlation_id,
        role=user["role"] if user else "viewer",
    )


def _deny(request: Request, ctx: Ctx, role: str) -> ApiError:
    ctx.store.audit(
        at=ctx.now,
        actor=ctx.actor,
        source=ctx.source,
        action=f"{request.method} {request.url.path}",
        entity="api",
        entity_id=None,
        result="denied",
        reason=f"role_{role}",
        correlation_id=ctx.correlation_id,
    )
    return ApiError(403, "permission_denied", "No tienes permiso para realizar esta acción.")


def engineering(request: Request, user: Annotated[dict, Depends(current_user)]) -> Ctx:
    """Solo el rol Ingeniería cambia la configuración; un intento denegado queda auditado."""
    ctx = make_ctx(request, user)
    if user["role"] != "engineering":
        raise _deny(request, ctx, user["role"])
    return ctx


def acknowledger(request: Request, user: Annotated[dict, Depends(current_user)]) -> Ctx:
    """Reconocer alarmas: Ingeniería y Supervisor (decisión 2 del Sprint 13)."""
    ctx = make_ctx(request, user)
    if user["role"] not in ("engineering", "supervisor"):
        raise _deny(request, ctx, user["role"])
    return ctx


def operator(request: Request, user: Annotated[dict, Depends(current_user)]) -> Ctx:
    """Pedir comandos: cualquier rol menos Consulta; la política del tag decide (Sprint 14)."""
    ctx = make_ctx(request, user)
    if user["role"] == "viewer":
        raise _deny(request, ctx, user["role"])
    return ctx


def viewer(request: Request, user: Annotated[dict, Depends(current_user)]) -> Ctx:
    return make_ctx(request, user)


Eng = Annotated[Ctx, Depends(engineering)]
Ack = Annotated[Ctx, Depends(acknowledger)]
Operate = Annotated[Ctx, Depends(operator)]
View = Annotated[Ctx, Depends(viewer)]


def params(request: Request, allowed: set[str]) -> dict[str, str]:
    """Parámetros estrictos: uno desconocido responde 400 en lugar de ignorarse."""
    unknown = set(request.query_params) - allowed - {"page", "page_size", "ordering"}
    if unknown:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {name: ["Parámetro no admitido."] for name in sorted(unknown)},
        )
    return dict(request.query_params)


def paginate(request: Request) -> tuple[int, int]:
    try:
        page = int(request.query_params.get("page", "1"))
        size = int(request.query_params.get("page_size", "50"))
    except ValueError as exc:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"page": ["Debe ser un número."]}
        ) from exc
    if page < 1 or not 1 <= size <= PAGE_SIZE_MAX:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"page_size": [f"Entre 1 y {PAGE_SIZE_MAX}."]},
        )
    return page, size


def ordering(request: Request, allowed: dict[str, str], default: str) -> str:
    raw = request.query_params.get("ordering", default)
    key = raw.lstrip("-")
    if key not in allowed:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"ordering": [f"Usa uno de: {', '.join(sorted(allowed))}."]},
        )
    return f"{allowed[key]} {'DESC' if raw.startswith('-') else 'ASC'}"


def page_body(count: int, page: int, size: int, results: list) -> dict:
    return {"count": count, "page": page, "page_size": size, "results": results}


def _bool_param(value: str | None, name: str) -> bool | None:
    if value is None:
        return None
    if value not in ("true", "false"):
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {name: ["Usa true o false."]}
        )
    return value == "true"


# Autenticación -------------------------------------------------------------------------------


@router.post("/auth/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict:
    state = app_state(request)
    ctx = make_ctx(request, None, actor=body.username[:64] or "anonymous")
    keys = [f"user:{body.username.lower()}", f"ip:{ctx.source}"]
    mono = state.clock.monotonic()
    if state.throttle.blocked(keys, mono):
        raise ApiError(429, "too_many_attempts", "Demasiados intentos. Espera unos minutos.")
    user = security.authenticate(state.store, body.username, body.password)
    if user is None:
        state.throttle.fail(keys, mono)
        state.store.audit(
            at=ctx.now,
            actor=ctx.actor,
            source=ctx.source,
            action="auth.login",
            entity="session",
            entity_id=None,
            result="denied",
            reason="invalid_credentials",
            correlation_id=ctx.correlation_id,
        )
        raise ApiError(400, "invalid_credentials", "Usuario o contraseña incorrectos.")
    state.throttle.reset(keys)
    token, csrf = security.open_session(
        state.store, user["id"], ctx.now, state.settings.session_hours
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="strict",
        secure=state.settings.secure_cookie,
        max_age=state.settings.session_hours * 3600,
        path="/",
    )
    state.store.audit(
        at=ctx.now,
        actor=user["username"],
        source=ctx.source,
        action="auth.login",
        entity="session",
        entity_id=user["id"],
        result="ok",
        correlation_id=ctx.correlation_id,
    )
    return _me(user, csrf)


def _me(user: dict, csrf: str) -> dict:
    return {
        "username": user["username"],
        "role": user["role"],
        "role_label": security.ROLE_LABELS[user["role"]],
        "can_configure": user["role"] == "engineering",
        "can_acknowledge": user["role"] in ("engineering", "supervisor"),
        "can_command": user["role"] != "viewer",
        "can_approve": user["role"] in ("engineering", "supervisor"),
        "csrf_token": csrf,
    }


@router.post("/auth/logout", status_code=204)
async def logout(
    request: Request, response: Response, user: Annotated[dict, Depends(current_user)]
):
    state = app_state(request)
    security.close_session(state.store, request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.status_code = 204


@router.get("/auth/me")
async def me(user: Annotated[dict, Depends(current_user)]) -> dict:
    return _me(user, user["csrf_token"])


# Nodo y diagnóstico --------------------------------------------------------------------------


def node_out(row: dict) -> dict:
    return {
        "public_id": row["public_id"],
        "installation_id": row["installation_id"],
        "name": row["name"],
        "version": row["version"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "start_count": row["start_count"],
    }


@router.get("/node")
async def node(ctx: View) -> dict:
    return node_out(ctx.store.one("SELECT * FROM edge_node WHERE id = 1") or {})


@router.patch("/node")
async def patch_node(body: NodePatch, ctx: Eng) -> dict:
    return node_out(services.rename_node(ctx, body.name))


@router.get("/diagnostics")
async def diagnostics(ctx: View) -> dict:
    data = ctx.runtime.diagnostics()
    data["node"] = node_out(ctx.store.one("SELECT * FROM edge_node WHERE id = 1") or {})
    return data


# Dispositivos --------------------------------------------------------------------------------

DEVICE_ORDER = {
    "code": "d.code COLLATE NOCASE",
    "name": "d.name COLLATE NOCASE",
    "updated_at": "d.updated_at",
}


@router.get("/devices")
async def list_devices(request: Request, ctx: View) -> dict:
    query = params(request, {"q", "driver", "enabled"})
    page, size = paginate(request)
    order = ordering(request, DEVICE_ORDER, "code")
    where, args = ["1 = 1"], []
    if query.get("q"):
        where.append("(d.code LIKE ? OR d.name LIKE ?)")
        args += [f"%{query['q']}%"] * 2
    if query.get("driver"):
        where.append("d.driver = ?")
        args.append(query["driver"])
    enabled = _bool_param(query.get("enabled"), "enabled")
    if enabled is not None:
        where.append("d.enabled = ?")
        args.append(1 if enabled else 0)
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM device d WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT d.*, (SELECT count(*) FROM tag t WHERE t.device_id = d.id) AS tag_count "
        f"FROM device d WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    results = [
        services.device_out(row, ctx.runtime, row["tag_count"], reveal=ctx.reveal) for row in rows
    ]
    return page_body(count, page, size, results)


@router.post("/devices", status_code=201)
async def create_device(body: DeviceIn, ctx: Eng) -> dict:
    return services.create_device(ctx, body.model_dump())


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "El recurso solicitado no existe.")


@router.get("/devices/{device_id}")
async def get_device(device_id: str, ctx: View) -> dict:
    try:
        row = services.get_device(ctx.store, device_id)
    except services.NotFound:
        raise _not_found() from None
    return services.device_out(
        row, ctx.runtime, services._tag_count(ctx.store, device_id), reveal=ctx.reveal
    )


@router.patch("/devices/{device_id}")
async def patch_device(device_id: str, body: DevicePatch, ctx: Eng) -> dict:
    data = body.model_dump(exclude_unset=True)
    version = data.pop("row_version")
    try:
        return services.update_device(ctx, device_id, data, version)
    except services.NotFound:
        raise _not_found() from None


@router.delete("/devices/{device_id}", status_code=204)
async def delete_device(device_id: str, ctx: Eng) -> Response:
    try:
        services.delete_device(ctx, device_id)
    except services.NotFound:
        raise _not_found() from None
    return Response(status_code=204)


@router.post("/devices/{device_id}/enable")
async def enable_device(device_id: str, ctx: Eng) -> dict:
    try:
        return services.set_device_enabled(ctx, device_id, True)
    except services.NotFound:
        raise _not_found() from None


@router.post("/devices/{device_id}/disable")
async def disable_device(device_id: str, ctx: Eng) -> dict:
    try:
        return services.set_device_enabled(ctx, device_id, False)
    except services.NotFound:
        raise _not_found() from None


@router.post("/devices/{device_id}/test")
async def test_device(device_id: str, ctx: Eng) -> dict:
    try:
        return await services.test_device(ctx, device_id)
    except services.NotFound:
        raise _not_found() from None


@router.post("/devices/test-connection")
async def test_connection(body: ConnectionTestIn, ctx: Eng) -> dict:
    return await services.test_connection(ctx, body.model_dump())


@router.post("/devices/{device_id}/browse")
async def browse_device(device_id: str, body: BrowseIn, ctx: Eng) -> dict:
    try:
        return await services.browse_device(ctx, device_id, body.node_id)
    except services.NotFound:
        raise _not_found() from None


@router.post("/devices/{device_id}/trust-certificate")
async def trust_certificate(device_id: str, body: TrustIn, ctx: Eng) -> dict:
    try:
        return services.trust_certificate(ctx, device_id, body.sha256, body.row_version)
    except services.NotFound:
        raise _not_found() from None


@router.get("/devices/{device_id}/diagnostics")
async def device_diagnostics(device_id: str, ctx: View) -> dict:
    try:
        return services.device_diagnostics(ctx, device_id)
    except services.NotFound:
        raise _not_found() from None


# Drivers -------------------------------------------------------------------------------------


@router.get("/drivers")
async def list_drivers(ctx: View) -> dict:
    return {"results": services.drivers_out()}


@router.get("/drivers/{driver_id}")
async def get_driver(driver_id: str, ctx: View) -> dict:
    for item in services.drivers_out():
        if item["id"] == driver_id:
            return item
    raise _not_found()


# Tags ----------------------------------------------------------------------------------------

TAG_ORDER = {
    "code": "t.code COLLATE NOCASE",
    "name": "t.name COLLATE NOCASE",
    "poll_interval_ms": "t.poll_interval_ms",
    "updated_at": "t.updated_at",
}


@router.get("/tags")
async def list_tags(request: Request, ctx: View) -> dict:
    query = params(request, {"q", "device", "enabled", "data_type"})
    page, size = paginate(request)
    order = ordering(request, TAG_ORDER, "code")
    where, args = ["1 = 1"], []
    if query.get("q"):
        where.append("(t.code LIKE ? OR t.name LIKE ? OR t.address LIKE ?)")
        args += [f"%{query['q']}%"] * 3
    if query.get("device"):
        where.append("t.device_id = ?")
        args.append(query["device"])
    if query.get("data_type"):
        where.append("t.data_type = ?")
        args.append(query["data_type"])
    enabled = _bool_param(query.get("enabled"), "enabled")
    if enabled is not None:
        where.append("t.enabled = ?")
        args.append(1 if enabled else 0)
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM tag t WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT t.*, d.code AS device_code FROM tag t JOIN device d ON d.id = t.device_id "
        f"WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    return page_body(count, page, size, [services.tag_out(row) for row in rows])


@router.post("/tags", status_code=201)
async def create_tag(body: TagIn, ctx: Eng) -> dict:
    return services.create_tag(ctx, body.model_dump())


@router.post("/tags/bulk", status_code=201)
async def bulk_tags(body: TagBulkIn, ctx: Eng) -> dict:
    created = services.bulk_create_tags(ctx, body.model_dump())
    return {"count": len(created), "results": created}


@router.post("/tags/validate-address")
async def validate_address(body: AddressCheckIn, ctx: Eng) -> dict:
    return services.validate_address(ctx.store, body.model_dump())


@router.post("/tags/import")
async def import_tags(body: ImportIn, ctx: Eng, response: Response) -> dict:
    result = services.import_tags(ctx, body.model_dump())
    if result["imported"]:
        response.status_code = 201
    return result


@router.get("/tags/{tag_id}")
async def get_tag(tag_id: str, ctx: View) -> dict:
    try:
        return services.tag_out(services.get_tag(ctx.store, tag_id))
    except services.NotFound:
        raise _not_found() from None


@router.patch("/tags/{tag_id}")
async def patch_tag(tag_id: str, body: TagPatch, ctx: Eng) -> dict:
    data = body.model_dump(exclude_unset=True)
    version = data.pop("row_version")
    try:
        return services.update_tag(ctx, tag_id, data, version)
    except services.NotFound:
        raise _not_found() from None


@router.delete("/tags/{tag_id}", status_code=204)
async def delete_tag(tag_id: str, ctx: Eng) -> Response:
    try:
        services.delete_tag(ctx, tag_id)
    except services.NotFound:
        raise _not_found() from None
    return Response(status_code=204)


# Valores -------------------------------------------------------------------------------------


def value_out(ctx: Ctx, tag_id: str) -> dict:
    cache = ctx.runtime.cache
    tag = cache.tags[tag_id]
    value = cache.values.get(tag_id)
    now = ctx.now
    return {
        "tag_id": tag_id,
        "tag_code": tag.code,
        "tag_name": tag.name,
        "device_id": tag.device_id,
        "device_code": cache.device_codes.get(tag.device_id),
        "unit": tag.unit,
        "value": value.value if value else None,
        "quality": value.quality.value if value else "no_data",
        "reason": value.reason if value else None,
        "source_ts": iso(value.source_ts) if value else None,
        "received_ts": iso(value.received_ts) if value else None,
        "age_ms": round((now - value.received_ts).total_seconds() * 1000) if value else None,
        "sequence": value.sequence if value else None,
    }


def _filter_values(ctx: Ctx, query: dict[str, str]) -> list[str]:
    cache = ctx.runtime.cache
    ids = sorted(cache.tags, key=lambda tag_id: cache.tags[tag_id].code.lower())
    if query.get("device"):
        ids = [i for i in ids if cache.tags[i].device_id == query["device"]]
    if query.get("tags"):
        wanted = set(query["tags"].split(","))
        ids = [i for i in ids if i in wanted or cache.tags[i].code in wanted]
    if query.get("q"):
        needle = query["q"].lower()
        ids = [
            i
            for i in ids
            if needle in cache.tags[i].code.lower() or needle in cache.tags[i].name.lower()
        ]
    if query.get("quality"):
        allowed = {"good", "uncertain", "bad", "stale", "no_data"}
        if query["quality"] not in allowed:
            raise ApiError(
                400,
                "validation_error",
                "Revisa los datos enviados.",
                {"quality": ["Usa good, uncertain, bad, stale o no_data."]},
            )
        ids = [
            i
            for i in ids
            if (cache.values[i].quality.value if i in cache.values else "no_data")
            == query["quality"]
        ]
    return ids


@router.get("/values/latest")
async def latest(request: Request, ctx: View) -> dict:
    query = params(request, {"device", "quality", "q", "tags"})
    page, size = paginate(request)
    ids = _filter_values(ctx, query)
    window = ids[(page - 1) * size : page * size]
    return page_body(len(ids), page, size, [value_out(ctx, tag_id) for tag_id in window])


@router.get("/values/stream")
async def stream(request: Request, ctx: View) -> StreamingResponse:
    """Server-Sent Events: primero todos los valores pedidos y luego solo los que cambian."""
    query = params(request, {"device", "tags", "limit"})
    try:
        limit = int(query["limit"]) if "limit" in query else None
    except ValueError:
        limit = -1
    if limit is not None and not 1 <= limit <= 10_000:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"limit": ["Entre 1 y 10000."]}
        )
    ids = _filter_values(ctx, query)[:500]
    clock = app_state(request).clock

    async def events():
        seen: dict[str, tuple] = {}
        sent = 0
        while True:
            ctx.now = clock.now()
            changed = []
            for tag_id in ids:
                if tag_id not in ctx.runtime.cache.tags:
                    continue
                value = ctx.runtime.cache.values.get(tag_id)
                marker = (value.sequence, value.quality, value.received_ts) if value else None
                if tag_id not in seen or seen[tag_id] != marker:
                    seen[tag_id] = marker
                    changed.append(value_out(ctx, tag_id))
            yield f"event: values\ndata: {json.dumps(changed, ensure_ascii=False)}\n\n"
            sent += 1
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


@router.get("/samples")
async def samples(request: Request, ctx: View) -> dict:
    query = params(request, {"tag", "from", "to", "limit"})
    if not query.get("tag"):
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"tag": ["Indica el tag."]}
        )
    try:
        limit = int(query.get("limit", "1000"))
        start = datetime.fromisoformat(query["from"]) if "from" in query else None
        end = datetime.fromisoformat(query["to"]) if "to" in query else None
    except ValueError as exc:
        raise ApiError(
            400,
            "validation_error",
            "Revisa los datos enviados.",
            {"from": ["Usa fechas ISO 8601."]},
        ) from exc
    if not 1 <= limit <= 5000:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"limit": ["Entre 1 y 5000."]}
        )
    where, args = ["tag_key = (SELECT key FROM sample_key WHERE tag_id = ?)"], [query["tag"]]
    if start:
        where.append("source_ts >= ?")
        args.append(iso(start))
    if end:
        where.append("source_ts <= ?")
        args.append(iso(end))
    rows = ctx.store.query(
        f"SELECT * FROM (SELECT * FROM tag_sample WHERE {' AND '.join(where)} "
        "ORDER BY sequence DESC LIMIT ?) ORDER BY sequence ASC",
        [*args, limit],
    )
    return {
        "tag_id": query["tag"],
        "results": [
            {
                "value": json.loads(row["value"]) if row["value"] is not None else None,
                "quality": row["quality"],
                "reason": row["reason"],
                "source_ts": row["source_ts"],
                "received_ts": row["received_ts"],
                "sequence": row["sequence"],
            }
            for row in rows
        ],
    }


# Simulador -----------------------------------------------------------------------------------

SCENARIO_ORDER = {"code": "code COLLATE NOCASE", "name": "name COLLATE NOCASE"}


@router.get("/simulator/scenarios")
async def list_scenarios(request: Request, ctx: View) -> dict:
    params(request, set())
    page, size = paginate(request)
    order = ordering(request, SCENARIO_ORDER, "code")
    count = ctx.store.scalar("SELECT count(*) FROM simulator_scenario")
    rows = ctx.store.query(
        f"SELECT * FROM simulator_scenario ORDER BY {order} LIMIT ? OFFSET ?",
        [size, (page - 1) * size],
    )
    return page_body(count, page, size, [services.scenario_out(row) for row in rows])


@router.post("/simulator/scenarios", status_code=201)
async def create_scenario(body: ScenarioIn, ctx: Eng) -> dict:
    data = body.model_dump()
    data["epoch"] = iso(body.epoch or simulator.DEFAULT_EPOCH)
    return services.create_scenario(ctx, data)


@router.get("/simulator/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str, ctx: View) -> dict:
    try:
        return services.scenario_out(services.get_scenario(ctx.store, scenario_id))
    except services.NotFound:
        raise _not_found() from None


@router.patch("/simulator/scenarios/{scenario_id}")
async def patch_scenario(scenario_id: str, body: ScenarioPatch, ctx: Eng) -> dict:
    data = body.model_dump(exclude_unset=True)
    version = data.pop("row_version")
    if data.get("epoch") is not None:
        data["epoch"] = iso(data["epoch"])
    try:
        return services.update_scenario(ctx, scenario_id, data, version)
    except services.NotFound:
        raise _not_found() from None


@router.delete("/simulator/scenarios/{scenario_id}", status_code=204)
async def delete_scenario(scenario_id: str, ctx: Eng) -> Response:
    try:
        services.delete_scenario(ctx, scenario_id)
    except services.NotFound:
        raise _not_found() from None
    return Response(status_code=204)


@router.post("/simulator/preview")
async def preview(body: PreviewIn, ctx: View) -> dict:
    """Vista previa de un patrón sin crear tags. No cambia nada, por eso Consulta también puede."""
    scenario = simulator.Scenario(seed=body.seed)
    if body.scenario_id:
        row = ctx.store.one("SELECT * FROM simulator_scenario WHERE id = ?", (body.scenario_id,))
        if row is None:
            raise ApiError(
                400,
                "validation_error",
                "Revisa los datos enviados.",
                {"scenario_id": ["El escenario no es válido."]},
            )
        row["faults"] = json.loads(row["faults"])
        scenario = simulator.scenario_from_row(row)
    try:
        points = simulator.preview(
            body.address, scenario, body.tag_code, body.start, body.step, body.count
        )
    except simulator.AddressError as exc:
        raise ApiError(
            400, "validation_error", "Revisa los datos enviados.", {"address": [str(exc)]}
        ) from None
    return {"address": body.address, "points": points}


# Cola local y auditoría ------------------------------------------------------------------------


@router.get("/events")
async def events(request: Request, ctx: View) -> dict:
    query = params(request, {"state", "type"})
    page, size = paginate(request)
    order = ordering(request, {"id": "id", "created_at": "id"}, "-id")
    where, args = ["1 = 1"], []
    if query.get("state"):
        where.append("state = ?")
        args.append(query["state"])
    if query.get("type"):
        where.append("type = ?")
        args.append(query["type"])
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM outbox WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT * FROM outbox WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    pending = ctx.store.scalar("SELECT count(*) FROM outbox WHERE state = 'pending'")
    body = page_body(
        count,
        page,
        size,
        [
            {
                "idempotency_id": row["idempotency_id"],
                "type": row["type"],
                "payload": json.loads(row["payload"]),
                "state": row["state"],
                "retries": row["retries"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
    )
    body["pending"] = pending
    return body


@router.get("/audit")
async def audit(request: Request, ctx: View) -> dict:
    query = params(request, {"action", "entity", "result"})
    page, size = paginate(request)
    where, args = ["1 = 1"], []
    for key in ("action", "entity", "result"):
        if query.get(key):
            where.append(f"{key} = ?")
            args.append(query[key])
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM audit_log WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT * FROM audit_log WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    for row in rows:
        row.pop("id")
        for key in ("before", "after"):
            row[key] = json.loads(row[key]) if row[key] else None
            if not ctx.reveal:
                row[key] = services.hide_connection(row[key])
    return page_body(count, page, size, rows)
