"""API local del Sprint 14: políticas de escritura, comandos y estado del envío al MES."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import Field

from . import commands
from .api import Eng, Operate, Strict, View, page_body, paginate, params

router = APIRouter(prefix="/api/local/v1")

RoleLit = Literal["operator", "supervisor", "engineering"]
Scalar = bool | int | float | str | None


class PolicyIn(Strict):
    tag_id: str = Field(max_length=64)
    allowed_roles: list[RoleLit] = Field(min_length=1, max_length=3)
    min_value: Scalar = None
    max_value: Scalar = None
    allowed_values: list[bool | int | float] | None = Field(default=None, max_length=20)
    risk: Literal["low", "medium", "high"] = "low"
    cooldown_s: int = 0
    verify_tag_id: str | None = Field(default=None, max_length=64)
    verify_timeout_s: int = 5
    tolerance: Scalar = 0
    note: str | None = Field(default=None, max_length=200)


class PolicyPatch(Strict):
    allowed_roles: list[RoleLit] | None = Field(default=None, min_length=1, max_length=3)
    min_value: Scalar = None
    max_value: Scalar = None
    allowed_values: list[bool | int | float] | None = Field(default=None, max_length=20)
    risk: Literal["low", "medium", "high"] | None = None
    cooldown_s: int | None = None
    verify_tag_id: str | None = Field(default=None, max_length=64)
    verify_timeout_s: int | None = None
    tolerance: Scalar = None
    note: str | None = Field(default=None, max_length=200)


class CommandIn(Strict):
    idempotency_id: str = Field(max_length=64)
    tag_id: str = Field(max_length=64)
    value: bool | int | float
    confirm: bool = False
    confirm_value: bool | int | float | None = None


class CancelIn(Strict):
    reason: str | None = Field(default=None, max_length=200)


class RetryIn(Strict):
    include_failed: bool = False


# Políticas ----------------------------------------------------------------------------------


@router.get("/write-policies")
async def list_policies(request: Request, ctx: View) -> dict[str, Any]:
    query = params(request, {"tag_id", "state"})
    items = commands.list_policies(ctx, query.get("tag_id"), query.get("state"))
    return {"count": len(items), "results": items}


@router.post("/write-policies", status_code=201)
async def create_policy(body: PolicyIn, ctx: Eng) -> dict:
    return commands.create_policy(ctx, body.model_dump())


@router.get("/write-policies/{policy_id}")
async def get_policy(policy_id: str, ctx: View) -> dict:
    return commands.get_policy(ctx, policy_id)


@router.patch("/write-policies/{policy_id}")
async def patch_policy(policy_id: str, body: PolicyPatch, ctx: Eng) -> dict:
    return commands.update_policy(ctx, policy_id, body.model_dump(exclude_unset=True))


@router.delete("/write-policies/{policy_id}", status_code=204)
async def delete_policy(policy_id: str, ctx: Eng) -> Response:
    commands.delete_policy(ctx, policy_id)
    return Response(status_code=204)


@router.post("/write-policies/{policy_id}/publish")
async def publish_policy(policy_id: str, ctx: Eng) -> dict:
    return commands.publish_policy(ctx, policy_id)


@router.post("/write-policies/{policy_id}/retire")
async def retire_policy(policy_id: str, ctx: Eng) -> dict:
    return commands.retire_policy(ctx, policy_id)


@router.get("/writable-tags")
async def writable_tags(ctx: View) -> dict[str, Any]:
    items = commands.writable_tags(ctx)
    return {"count": len(items), "results": items}


# Comandos -----------------------------------------------------------------------------------


@router.post("/commands", status_code=201)
async def request_command(body: CommandIn, ctx: Operate, response: Response) -> dict:
    out, created = commands.request_command(ctx, body.model_dump())
    if not created:
        response.status_code = 200
    return out


@router.get("/commands")
async def list_commands(request: Request, ctx: View) -> dict:
    query = params(request, {"status", "tag_id"})
    page, size = paginate(request)
    count, items = commands.list_commands(ctx, query.get("status"), query.get("tag_id"), page, size)
    return page_body(count, page, size, items)


@router.get("/commands/{command_id}")
async def get_command(command_id: str, ctx: View) -> dict:
    return commands.get_command(ctx, command_id)


@router.post("/commands/{command_id}/approve")
async def approve_command(command_id: str, ctx: Operate) -> dict:
    return commands.approve_command(ctx, command_id)


@router.post("/commands/{command_id}/cancel")
async def cancel_command(command_id: str, body: CancelIn, ctx: Operate) -> dict:
    return commands.cancel_command(ctx, command_id, body.reason)


# Envío al MES -------------------------------------------------------------------------------


@router.get("/sync/outbox")
async def sync_outbox(request: Request, ctx: View) -> dict:
    query = params(request, {"state", "type"})
    page, size = paginate(request)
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
        f"SELECT * FROM outbox WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    body = page_body(
        count,
        page,
        size,
        [
            {
                "sequence": row["id"],
                "idempotency_id": row["idempotency_id"],
                "type": row["type"],
                "payload": json.loads(row["payload"]),
                "state": row["state"],
                "retries": row["retries"],
                "created_at": row["created_at"],
                "delivered_at": row["delivered_at"],
                "last_error": row["last_error"],
            }
            for row in rows
        ],
    )
    body["sync"] = ctx.runtime.sync.state()
    return body


@router.post("/sync/retry")
async def sync_retry(body: RetryIn, ctx: Eng) -> dict:
    reset = ctx.runtime.sync.retry_now(body.include_failed)
    ctx.store.audit(
        at=ctx.now,
        actor=ctx.actor,
        source=ctx.source,
        action="sync.retry",
        entity="sync",
        entity_id=None,
        result="ok",
        correlation_id=ctx.correlation_id,
        after={"include_failed": body.include_failed, "requeued": reset},
    )
    return {"requeued": reset, "sync": ctx.runtime.sync.state()}
