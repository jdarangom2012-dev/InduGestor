"""Escritura segura (Sprint 14, ADR-0009): políticas de escritura por tag y comandos verificados.

Reglas que este módulo hace cumplir:

- Un tag solo se escribe si es de escritura y tiene una política publicada. La política dice qué
  roles piden el comando, el rango o la lista de valores, el riesgo, la espera entre comandos y
  cómo se verifica.
- Un comando nunca se da por bueno sin leer el valor después de escribir. Si el plazo vence sin
  una lectura válida, queda «desconocido»; si se lee otro valor, «valor distinto».
- El identificador del navegador hace idempotente la solicitud: un doble clic no duplica nada.
- Un solo comando en curso por tag (índice único en SQLite).
- Riesgo alto: lo aprueba otra persona (Supervisor o Ingeniería) dentro de 5 minutos.
- El PLC conserva sus enclavamientos: si rechaza la orden, el comando queda «rechazado por el
  PLC» con el motivo que dio el equipo.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from . import drivers
from .domain import DeviceError, TagConfig, scale_value
from .drivers.base import WriteRejected, unscale
from .engine import DeviceState
from .errors import ApiError
from .services import Ctx, Invalid, NotFound
from .store import Conflict, iso, new_id

logger = logging.getLogger("indugestor_hmi.commands")

RISKS = ("low", "medium", "high")
REQUESTER_ROLES = ("operator", "supervisor", "engineering")
APPROVER_ROLES = ("supervisor", "engineering")
APPROVAL_WINDOW = timedelta(minutes=5)
IN_FLIGHT = ("pending_approval", "queued", "sent")
FINAL = ("verified", "rejected", "mismatch", "unknown", "denied", "expired")
MAX_COOLDOWN_S = 3600
MAX_ENUM = 20
MAX_NOTE = 200
WRITE_TIMEOUT_S = 5.0
VERIFY_READ_TIMEOUT_S = 2.0
VERIFY_POLL_S = 0.25


def parse_ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _number(value: Any) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _text(number: Decimal | None) -> str | None:
    return None if number is None else format(number.normalize(), "f")


# Políticas -----------------------------------------------------------------------------------


def policy_out(row: dict[str, Any]) -> dict[str, Any]:
    allowed = row["allowed_values"]
    return {
        "id": row["id"],
        "tag_id": row["tag_id"],
        "tag_code": row["tag_code"],
        "number": row["number"],
        "state": row["state"],
        "allowed_roles": json.loads(row["allowed_roles"]),
        "min_value": row["min_value"],
        "max_value": row["max_value"],
        "allowed_values": json.loads(allowed) if allowed else None,
        "risk": row["risk"],
        "cooldown_s": row["cooldown_s"],
        "verify_tag_id": row["verify_tag_id"],
        "verify_timeout_s": row["verify_timeout_s"],
        "tolerance": row["tolerance"],
        "note": row["note"],
        "created_at": row["created_at"],
        "created_by": row["created_by"],
        "published_at": row["published_at"],
        "published_by": row["published_by"],
        "retired_at": row["retired_at"],
    }


def _tag_with_device(db, tag_id: str) -> dict[str, Any] | None:
    found = db.execute(
        "SELECT t.*, d.driver, d.enabled AS device_enabled, d.code AS device_code "
        "FROM tag t JOIN device d ON d.id = t.device_id WHERE t.id = ?",
        (tag_id,),
    ).fetchone()
    return dict(found) if found else None


def _policy(db, policy_id: str) -> dict[str, Any]:
    found = db.execute("SELECT * FROM write_policy WHERE id = ?", (policy_id,)).fetchone()
    if found is None:
        raise NotFound()
    return dict(found)


def _validate_policy(db, tag: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Comprueba los campos y devuelve la fila a guardar. ``Invalid`` con los errores por campo."""
    errors: dict[str, list[str]] = {}
    numeric = tag["data_type"] in ("int", "float")

    roles = data.get("allowed_roles") or []
    if not roles or not isinstance(roles, list) or len(set(roles)) != len(roles):
        errors["allowed_roles"] = ["Elige al menos un rol, sin repetir."]
    elif any(role not in REQUESTER_ROLES for role in roles):
        errors["allowed_roles"] = ["Los roles válidos son operator, supervisor y engineering."]

    low, high = _number(data.get("min_value")), _number(data.get("max_value"))
    for key, raw, parsed in (
        ("min_value", data.get("min_value"), low),
        ("max_value", data.get("max_value"), high),
    ):
        if raw not in (None, "") and parsed is None:
            errors[key] = ["Debe ser un número."]
    allowed = data.get("allowed_values")
    values: list[Any] | None = None
    if not numeric:
        if low is not None or high is not None:
            errors["min_value"] = ["El rango solo aplica a tags numéricos."]
        if allowed is not None:
            if (
                not isinstance(allowed, list)
                or not allowed
                or any(not isinstance(item, bool) for item in allowed)
                or len(set(allowed)) != len(allowed)
            ):
                errors["allowed_values"] = ["En un tag sí/no usa [true], [false] o ambos."]
            else:
                values = list(allowed)
    elif allowed is not None:
        if low is not None or high is not None:
            errors["allowed_values"] = ["Usa un rango o una lista de valores, no ambos."]
        parsed = [_number(item) for item in allowed] if isinstance(allowed, list) else [None]
        if not parsed or None in parsed or not 1 <= len(parsed) <= MAX_ENUM:
            errors["allowed_values"] = [f"Lista de 1 a {MAX_ENUM} números."]
        elif len(set(parsed)) != len(parsed):
            errors["allowed_values"] = ["Los valores no se repiten."]
        elif tag["data_type"] == "int" and any(p != p.to_integral_value() for p in parsed):
            errors["allowed_values"] = ["El tag es entero: los valores no llevan decimales."]
        else:
            values = [int(p) if tag["data_type"] == "int" else float(p) for p in parsed]
    elif low is None or high is None:
        errors["min_value"] = ["Un tag numérico necesita mínimo y máximo, o una lista de valores."]
    elif low > high:
        errors["max_value"] = ["El máximo no puede ser menor que el mínimo."]
    if numeric and "min_value" not in errors and "allowed_values" not in errors:
        tag_low, tag_high = _number(tag["min_value"]), _number(tag["max_value"])
        bounds = [p for p in (low, high) if p is not None] + [
            Decimal(str(v)) for v in (values or [])
        ]
        if tag_low is not None and any(p < tag_low for p in bounds):
            errors.setdefault("min_value", []).append(
                f"Queda por debajo del mínimo del tag ({tag['min_value']})."
            )
        if tag_high is not None and any(p > tag_high for p in bounds):
            errors.setdefault("max_value", []).append(
                f"Queda por encima del máximo del tag ({tag['max_value']})."
            )

    risk = data.get("risk", "low")
    if risk not in RISKS:
        errors["risk"] = ["El riesgo es low, medium o high."]
    cooldown = data.get("cooldown_s", 0)
    if not isinstance(cooldown, int) or isinstance(cooldown, bool):
        errors["cooldown_s"] = ["Debe ser un número entero de segundos."]
    elif not 0 <= cooldown <= MAX_COOLDOWN_S:
        errors["cooldown_s"] = [f"Entre 0 y {MAX_COOLDOWN_S} segundos."]
    timeout = data.get("verify_timeout_s", 5)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 60:
        errors["verify_timeout_s"] = ["Entre 1 y 60 segundos."]
    tolerance = _number(data.get("tolerance", 0))
    if tolerance is None or tolerance < 0:
        errors["tolerance"] = ["Debe ser un número mayor o igual a cero."]
    elif not numeric and tolerance != 0:
        errors["tolerance"] = ["Un tag sí/no se verifica sin tolerancia."]

    verify_id = data.get("verify_tag_id") or tag["id"]
    if verify_id != tag["id"]:
        verify = _tag_with_device(db, verify_id)
        if verify is None:
            errors["verify_tag_id"] = ["El tag de verificación no existe."]
        elif (verify["data_type"] in ("int", "float")) != numeric or verify["data_type"] == (
            "string"
        ):
            errors["verify_tag_id"] = ["El tag de verificación debe ser del mismo tipo."]
    note = data.get("note")
    if note is not None and len(note) > MAX_NOTE:
        errors["note"] = [f"Hasta {MAX_NOTE} caracteres."]
    if errors:
        raise Invalid(errors)
    return {
        "allowed_roles": json.dumps(roles),
        "min_value": _text(low),
        "max_value": _text(high),
        "allowed_values": json.dumps(values) if values is not None else None,
        "risk": risk,
        "cooldown_s": cooldown,
        "verify_tag_id": verify_id,
        "verify_timeout_s": timeout,
        "tolerance": _text(tolerance) or "0",
        "note": note.strip() if note else None,
    }


def _writable_tag(db, tag_id: str) -> dict[str, Any]:
    tag = _tag_with_device(db, tag_id)
    if tag is None:
        raise Invalid({"tag_id": ["El tag no existe."]})
    if tag["access"] != "read_write":
        raise Invalid({"tag_id": ["Marca primero el tag como de escritura (read_write)."]})
    problem = drivers.write_problem(tag["driver"], tag["address"], tag["data_type"])
    if problem:
        raise Invalid({"tag_id": [problem]})
    return tag


def list_policies(ctx: Ctx, tag_id: str | None = None, state: str | None = None) -> list[dict]:
    where, args = ["1 = 1"], []
    if tag_id:
        where.append("tag_id = ?")
        args.append(tag_id)
    if state:
        where.append("state = ?")
        args.append(state)
    rows = ctx.store.query(
        f"SELECT * FROM write_policy WHERE {' AND '.join(where)} ORDER BY tag_code, number DESC",
        args,
    )
    return [policy_out(row) for row in rows]


def get_policy(ctx: Ctx, policy_id: str) -> dict:
    with ctx.store.tx() as db:
        return policy_out(_policy(db, policy_id))


def create_policy(ctx: Ctx, data: dict[str, Any]) -> dict:
    with ctx.store.tx() as db:
        tag = _writable_tag(db, data.get("tag_id") or "")
        if db.execute(
            "SELECT 1 FROM write_policy WHERE tag_id = ? AND state = 'draft'", (tag["id"],)
        ).fetchone():
            raise Conflict("draft_exists", "Este tag ya tiene una política en borrador.")
        fields = _validate_policy(db, tag, data)
        number = (
            db.execute(
                "SELECT coalesce(max(number), 0) FROM write_policy WHERE tag_id = ?", (tag["id"],)
            ).fetchone()[0]
            + 1
        )
        policy_id = new_id()
        db.execute(
            "INSERT INTO write_policy (id, tag_id, tag_code, number, state, allowed_roles, "
            "min_value, max_value, allowed_values, risk, cooldown_s, verify_tag_id, "
            "verify_timeout_s, tolerance, note, created_at, created_by) "
            "VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                policy_id,
                tag["id"],
                tag["code"],
                number,
                *fields.values(),
                iso(ctx.now),
                ctx.actor,
            ),
        )
        out = policy_out(_policy(db, policy_id))
        ctx.audit(db, "write_policy.created", "write_policy", policy_id, after=out)
    return out


def update_policy(ctx: Ctx, policy_id: str, data: dict[str, Any]) -> dict:
    with ctx.store.tx() as db:
        row = _policy(db, policy_id)
        if row["state"] != "draft":
            raise Conflict("policy_published", "Una política publicada no se edita: crea otra.")
        tag = _writable_tag(db, row["tag_id"])
        before = policy_out(row)
        merged = {key: before[key] for key in before} | data
        fields = _validate_policy(db, tag, merged)
        sets = ", ".join(f"{key} = ?" for key in fields)
        db.execute(f"UPDATE write_policy SET {sets} WHERE id = ?", (*fields.values(), policy_id))
        out = policy_out(_policy(db, policy_id))
        ctx.audit(db, "write_policy.updated", "write_policy", policy_id, before=before, after=out)
    return out


def delete_policy(ctx: Ctx, policy_id: str) -> None:
    with ctx.store.tx() as db:
        row = _policy(db, policy_id)
        if row["state"] != "draft":
            raise Conflict("policy_published", "Solo se descartan borradores.")
        db.execute("DELETE FROM write_policy WHERE id = ?", (policy_id,))
        ctx.audit(db, "write_policy.discarded", "write_policy", policy_id, before=policy_out(row))


def publish_policy(ctx: Ctx, policy_id: str) -> dict:
    with ctx.store.tx() as db:
        row = _policy(db, policy_id)
        if row["state"] != "draft":
            raise Conflict("not_draft", "Solo se publica un borrador.")
        tag = _writable_tag(db, row["tag_id"])
        _validate_policy(db, tag, policy_out(row))  # el tag pudo cambiar desde el borrador
        stamp = iso(ctx.now)
        previous = db.execute(
            "SELECT * FROM write_policy WHERE tag_id = ? AND state = 'published'", (tag["id"],)
        ).fetchone()
        if previous is not None:
            db.execute(
                "UPDATE write_policy SET state = 'retired', retired_at = ? WHERE id = ?",
                (stamp, previous["id"]),
            )
        db.execute(
            "UPDATE write_policy SET state = 'published', published_at = ?, published_by = ? "
            "WHERE id = ?",
            (stamp, ctx.actor, policy_id),
        )
        _close_pending(db, ctx, tag["id"], "policy_replaced")
        out = policy_out(_policy(db, policy_id))
        ctx.audit(db, "write_policy.published", "write_policy", policy_id, after=out)
        ctx.event(db, "write_policy", "published", f"{tag['code']} v{row['number']}")
    return out


def retire_policy(ctx: Ctx, policy_id: str) -> dict:
    with ctx.store.tx() as db:
        row = _policy(db, policy_id)
        if row["state"] != "published":
            raise Conflict("not_published", "Solo se retira la política publicada.")
        db.execute(
            "UPDATE write_policy SET state = 'retired', retired_at = ? WHERE id = ?",
            (iso(ctx.now), policy_id),
        )
        _close_pending(db, ctx, row["tag_id"], "policy_retired")
        out = policy_out(_policy(db, policy_id))
        ctx.audit(db, "write_policy.retired", "write_policy", policy_id, after=out)
        ctx.event(db, "write_policy", "retired", f"{row['tag_code']} v{row['number']}")
    return out


def _close_pending(db, ctx: Ctx, tag_id: str, reason: str) -> None:
    """Los comandos que esperan aprobación con la política anterior quedan denegados."""
    for row in db.execute(
        "SELECT * FROM command WHERE tag_id = ? AND status = 'pending_approval'", (tag_id,)
    ).fetchall():
        _finish_row(db, ctx.store, dict(row), "denied", reason, ctx.now, actor=ctx.actor)


# Valores ------------------------------------------------------------------------------------


def check_value(policy: dict[str, Any], data_type: str, value: Any) -> Any:
    """Valida el valor pedido contra la política y lo devuelve con su tipo. ``Invalid`` si no."""
    if data_type == "bool":
        if not isinstance(value, bool):
            raise Invalid({"value": ["El valor debe ser sí o no."]})
        allowed = json.loads(policy["allowed_values"]) if policy["allowed_values"] else None
        if allowed is not None and value not in allowed:
            raise Invalid({"value": ["Ese valor no está permitido por la política."]})
        return value
    number = _number(value)
    if number is None:
        raise Invalid({"value": ["El valor debe ser un número."]})
    if data_type == "int" and number != number.to_integral_value():
        raise Invalid({"value": ["El valor debe ser entero."]})
    if policy["allowed_values"]:
        allowed = [Decimal(str(item)) for item in json.loads(policy["allowed_values"])]
        if number not in allowed:
            raise Invalid({"value": ["Ese valor no está en la lista permitida."]})
    else:
        low, high = Decimal(policy["min_value"]), Decimal(policy["max_value"])
        if not low <= number <= high:
            raise Invalid(
                {"value": [f"Fuera de rango: debe estar entre {_text(low)} y {_text(high)}."]}
            )
    return int(number) if data_type == "int" else float(number)


def _same_value(expected: Any, read: Any, tolerance: Decimal) -> bool:
    if isinstance(expected, bool) or isinstance(read, bool):
        return bool(expected) == bool(read) and isinstance(read, bool)
    return abs(Decimal(str(read)) - Decimal(str(expected))) <= tolerance


# Comandos -----------------------------------------------------------------------------------


def command_out(row: dict[str, Any], ctx: Ctx | None = None) -> dict[str, Any]:
    out = {
        "id": row["id"],
        "idempotency_id": row["idempotency_id"],
        "tag_id": row["tag_id"],
        "tag_code": row["tag_code"],
        "policy_number": row["policy_number"],
        "risk": row["risk"],
        "value": json.loads(row["value"]),
        "unit": row["unit"],
        "status": row["status"],
        "reason": row["reason"],
        "requested_by": row["requested_by"],
        "requested_role": row["requested_role"],
        "requested_at": row["requested_at"],
        "expires_at": row["expires_at"],
        "approved_by": row["approved_by"],
        "approved_at": row["approved_at"],
        "sent_at": row["sent_at"],
        "finished_at": row["finished_at"],
        "read_back": json.loads(row["read_back"]) if row["read_back"] is not None else None,
    }
    if ctx is not None:
        out["can_approve"] = (
            row["status"] == "pending_approval"
            and ctx.role in APPROVER_ROLES
            and ctx.actor != row["requested_by"]
        )
        out["can_cancel"] = row["status"] == "pending_approval" and (
            ctx.actor == row["requested_by"] or ctx.role in APPROVER_ROLES
        )
    return out


def _command(db, command_id: str) -> dict[str, Any]:
    found = db.execute("SELECT * FROM command WHERE id = ?", (command_id,)).fetchone()
    if found is None:
        raise NotFound()
    return dict(found)


def _deny(ctx: Ctx, action: str, entity_id: str | None, reason: str) -> ApiError:
    ctx.store.audit(
        at=ctx.now,
        actor=ctx.actor,
        source=ctx.source,
        action=action,
        entity="command",
        entity_id=entity_id,
        result="denied",
        reason=reason,
        correlation_id=ctx.correlation_id,
    )
    return ApiError(403, "permission_denied", "No tienes permiso para realizar esta acción.")


def _cooldown_left(db, tag_id: str, cooldown_s: int, now: datetime) -> int:
    if not cooldown_s:
        return 0
    last = db.execute(
        "SELECT max(sent_at) FROM command WHERE tag_id = ? AND sent_at IS NOT NULL", (tag_id,)
    ).fetchone()[0]
    if last is None:
        return 0
    left = (parse_ts(last) + timedelta(seconds=cooldown_s) - now).total_seconds()
    return max(0, int(left + 0.999))


def writable_tags(ctx: Ctx) -> list[dict[str, Any]]:
    """Tags con política publicada, con lo que la interfaz necesita para el diálogo."""
    rows = ctx.store.query(
        "SELECT p.*, t.data_type, t.unit, t.name AS tag_name, t.access, d.enabled AS "
        "device_enabled FROM write_policy p JOIN tag t ON t.id = p.tag_id "
        "JOIN device d ON d.id = t.device_id WHERE p.state = 'published' ORDER BY p.tag_code"
    )
    in_flight = {
        row["tag_id"]: row["id"]
        for row in ctx.store.query(
            "SELECT tag_id, id FROM command WHERE status IN ('pending_approval', 'queued', 'sent')"
        )
    }
    out = []
    with ctx.store.tx() as db:
        for row in rows:
            roles = json.loads(row["allowed_roles"])
            item = policy_out(row)
            item.update(
                {
                    "tag_name": row["tag_name"],
                    "data_type": row["data_type"],
                    "unit": row["unit"],
                    "can_request": ctx.role in roles
                    and row["access"] == "read_write"
                    and bool(row["device_enabled"]),
                    "cooldown_left_s": _cooldown_left(
                        db, row["tag_id"], row["cooldown_s"], ctx.now
                    ),
                    "in_flight": in_flight.get(row["tag_id"]),
                }
            )
            out.append(item)
    return out


def request_command(ctx: Ctx, data: dict[str, Any]) -> tuple[dict, bool]:
    """Crea el comando. Devuelve (comando, creado); repetir el identificador devuelve el mismo."""
    idempotency_id = str(data["idempotency_id"])
    try:
        uuid.UUID(idempotency_id)
    except ValueError:
        raise Invalid({"idempotency_id": ["Debe ser un UUID."]}) from None
    tag_id = data.get("tag_id") or ""
    denial: str | None = None
    with ctx.store.tx() as db:
        existing = db.execute(
            "SELECT * FROM command WHERE idempotency_id = ?", (idempotency_id,)
        ).fetchone()
        if existing is not None:
            existing = dict(existing)
            same = (
                existing["tag_id"] == tag_id
                and existing["requested_by"] == ctx.actor
                and json.loads(existing["value"]) == data.get("value")
            )
            if not same:
                raise Conflict(
                    "idempotency_conflict", "Ese identificador ya se usó para otro comando."
                )
            return command_out(existing, ctx), False
        tag = _tag_with_device(db, tag_id)
        if tag is None:
            raise Invalid({"tag_id": ["El tag no existe."]})
        policy = db.execute(
            "SELECT * FROM write_policy WHERE tag_id = ? AND state = 'published'", (tag_id,)
        ).fetchone()
        if policy is None or tag["access"] != "read_write":
            raise Conflict("not_writable", "Este tag no tiene una política de escritura publicada.")
        policy = dict(policy)
        if ctx.role not in json.loads(policy["allowed_roles"]):
            denial = f"role_{ctx.role}_not_in_policy"
        else:
            value = check_value(policy, tag["data_type"], data.get("value"))
            if policy["risk"] == "low":
                if data.get("confirm") is not True:
                    raise Invalid({"confirm": ["Confirma el comando."]})
            else:
                confirm = data.get("confirm_value")
                try:
                    repeated = check_value(policy, tag["data_type"], confirm)
                except Invalid:
                    repeated = None
                if repeated is None or repeated != value:
                    raise Invalid(
                        {"confirm_value": ["Escribe de nuevo el mismo valor para confirmar."]}
                    )
            if not tag["device_enabled"] or not tag["enabled"]:
                raise Conflict("device_disabled", "El dispositivo o el tag están deshabilitados.")
            if db.execute(
                "SELECT 1 FROM command WHERE tag_id = ? AND status IN "
                "('pending_approval', 'queued', 'sent')",
                (tag_id,),
            ).fetchone():
                raise Conflict("command_in_flight", "Ya hay un comando en curso para este tag.")
            left = _cooldown_left(db, tag_id, policy["cooldown_s"], ctx.now)
            if left:
                raise Conflict(
                    "cooldown", f"Espera {left} s antes de enviar otro comando a este tag."
                )
            command_id = new_id()
            high = policy["risk"] == "high"
            db.execute(
                "INSERT INTO command (id, idempotency_id, tag_id, tag_code, policy_id, "
                "policy_number, risk, value, unit, status, requested_by, requested_role, "
                "requested_at, expires_at, correlation_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    command_id,
                    idempotency_id,
                    tag_id,
                    tag["code"],
                    policy["id"],
                    policy["number"],
                    policy["risk"],
                    json.dumps(value),
                    tag["unit"],
                    "pending_approval" if high else "queued",
                    ctx.actor,
                    ctx.role,
                    iso(ctx.now),
                    iso(ctx.now + APPROVAL_WINDOW) if high else None,
                    ctx.correlation_id,
                ),
            )
            out = command_out(_command(db, command_id), ctx)
            ctx.audit(db, "command.requested", "command", command_id, after=out)
    if denial:
        raise _deny(ctx, "command.requested", None, denial)
    if out["status"] == "queued":
        ctx.runtime.commands.submit(out["id"])
    return out, True


def approve_command(ctx: Ctx, command_id: str) -> dict:
    if ctx.role not in APPROVER_ROLES:
        raise _deny(ctx, "command.approved", command_id, f"role_{ctx.role}")
    with ctx.store.tx() as db:
        row = _command(db, command_id)
        if row["status"] != "pending_approval":
            raise Conflict("not_pending", "Este comando ya no espera aprobación.")
        if row["requested_by"] == ctx.actor:
            raise Conflict("same_person", "Otra persona debe aprobar el comando.")
        if parse_ts(row["expires_at"]) <= ctx.now:
            _finish_row(db, ctx.store, row, "expired", "approval_timeout", ctx.now)
            expired = True
        else:
            expired = False
            db.execute(
                "UPDATE command SET status = 'queued', approved_by = ?, approved_at = ? "
                "WHERE id = ?",
                (ctx.actor, iso(ctx.now), command_id),
            )
            out = command_out(_command(db, command_id), ctx)
            ctx.audit(db, "command.approved", "command", command_id, after=out)
    if expired:
        raise Conflict("expired", "Venció el plazo de aprobación.")
    ctx.runtime.commands.submit(command_id)
    return out


def cancel_command(ctx: Ctx, command_id: str, reason: str | None) -> dict:
    """Rechaza (aprobador) o retira (quien pidió) un comando que espera aprobación."""
    with ctx.store.tx() as db:
        row = _command(db, command_id)
        own = row["requested_by"] == ctx.actor
        if not own and ctx.role not in APPROVER_ROLES:
            denied = True
        else:
            denied = False
            if row["status"] != "pending_approval":
                raise Conflict("not_pending", "Este comando ya no espera aprobación.")
            code = "cancelled_by_requester" if own else "rejected_by_approver"
            note = (reason or "").strip()[:200]
            _finish_row(
                db,
                ctx.store,
                row,
                "denied",
                code,
                ctx.now,
                actor=ctx.actor,
                comment=note or None,
            )
            out = command_out(_command(db, command_id), ctx)
    if denied:
        raise _deny(ctx, "command.denied", command_id, f"role_{ctx.role}")
    return out


def list_commands(
    ctx: Ctx, status: str | None, tag_id: str | None, page: int, size: int
) -> tuple[int, list]:
    where, args = ["1 = 1"], []
    if status == "active":
        where.append("status IN ('pending_approval', 'queued', 'sent')")
    elif status:
        where.append("status = ?")
        args.append(status)
    if tag_id:
        where.append("tag_id = ?")
        args.append(tag_id)
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM command WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT * FROM command WHERE {clause} ORDER BY requested_at DESC, id LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    return count, [command_out(row, ctx) for row in rows]


def get_command(ctx: Ctx, command_id: str) -> dict:
    with ctx.store.tx() as db:
        return command_out(_command(db, command_id), ctx)


def _finish_row(
    db,
    store,
    row: dict[str, Any],
    status: str,
    reason: str | None,
    now: datetime,
    *,
    read_back: Any = None,
    actor: str = "system",
    comment: str | None = None,
) -> None:
    """Cierra el comando, lo audita y deja el resultado en la cola para el MES."""
    db.execute(
        "UPDATE command SET status = ?, reason = ?, finished_at = ?, read_back = ? WHERE id = ?",
        (
            status,
            reason,
            iso(now),
            json.dumps(read_back) if read_back is not None else None,
            row["id"],
        ),
    )
    final = dict(db.execute("SELECT * FROM command WHERE id = ?", (row["id"],)).fetchone())
    out = command_out(final)
    store.audit(
        at=now,
        actor=actor,
        source=None,
        action=f"command.{status}",
        entity="command",
        entity_id=row["id"],
        result="ok",
        correlation_id=row["correlation_id"],
        after=out,
        reason=comment or reason,
        db=db,
    )
    store.add_event(
        db,
        "command.result",
        {
            "command_id": out["id"],
            "tag_code": out["tag_code"],
            "policy_number": out["policy_number"],
            "risk": out["risk"],
            "value": out["value"],
            "unit": out["unit"],
            "status": status,
            "reason": reason,
            "read_back": out["read_back"],
            "requested_by": out["requested_by"],
            "approved_by": out["approved_by"],
            "requested_at": out["requested_at"],
            "sent_at": out["sent_at"],
            "finished_at": out["finished_at"],
        },
        now,
    )


# Ejecución ----------------------------------------------------------------------------------


class CommandRunner:
    """Ejecuta los comandos en cola dentro del proceso del nodo: escribe, verifica y cierra."""

    def __init__(self, runtime: Any) -> None:
        self.runtime = runtime
        self.loop: asyncio.AbstractEventLoop | None = None
        self._tasks: set[asyncio.Task] = set()

    @property
    def store(self):
        return self.runtime.store

    @property
    def clock(self):
        return self.runtime.clock

    def submit(self, command_id: str) -> None:
        """Programa la ejecución en el ciclo del nodo, aunque la llamada venga de otro ciclo."""
        loop = self.loop
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if loop is None or loop is current:
            self._spawn(command_id)
        else:
            loop.call_soon_threadsafe(self._spawn, command_id)

    def _spawn(self, command_id: str) -> None:
        task = asyncio.ensure_future(self._run(command_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def recover(self) -> int:
        """Al arrancar: nada en cola se reenvía y lo enviado sin cierre queda desconocido."""
        self.loop = asyncio.get_running_loop()
        now = self.clock.now()
        closed = 0
        with self.store.tx() as db:
            for row in db.execute(
                "SELECT * FROM command WHERE status IN ('queued', 'sent')"
            ).fetchall():
                row = dict(row)
                if row["status"] == "queued":
                    _finish_row(db, self.store, row, "denied", "restart_before_send", now)
                else:
                    _finish_row(db, self.store, row, "unknown", "restart_during_command", now)
                closed += 1
        return closed

    def expire(self) -> int:
        now = self.clock.now()
        expired = 0
        with self.store.tx() as db:
            for row in db.execute(
                "SELECT * FROM command WHERE status = 'pending_approval' AND expires_at <= ?",
                (iso(now),),
            ).fetchall():
                _finish_row(db, self.store, dict(row), "expired", "approval_timeout", now)
                expired += 1
        return expired

    def _finish(self, row: dict, status: str, reason: str | None, read_back: Any = None) -> None:
        with self.store.tx() as db:
            _finish_row(db, self.store, row, status, reason, self.clock.now(), read_back=read_back)

    async def _run(self, command_id: str) -> None:
        try:
            await self._execute(command_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - un fallo inesperado no deja el comando colgado
            logger.exception("Falló la ejecución del comando %s", command_id)
            with contextlib.suppress(Exception):
                row = self.store.one("SELECT * FROM command WHERE id = ?", (command_id,))
                if row and row["status"] in ("queued", "sent"):
                    status = "unknown" if row["status"] == "sent" else "denied"
                    self._finish(row, status, "internal_error")

    async def _execute(self, command_id: str) -> None:
        row = self.store.one("SELECT * FROM command WHERE id = ?", (command_id,))
        if row is None or row["status"] != "queued":
            return
        policy = self.store.one("SELECT * FROM write_policy WHERE id = ?", (row["policy_id"],))
        if policy is None or policy["state"] != "published":
            self._finish(row, "denied", "policy_retired")
            return
        engine = self.runtime.engine
        tag: TagConfig | None = self.runtime.cache.tags.get(row["tag_id"])
        device = engine.devices.get(tag.device_id) if tag else None
        if tag is None or device is None or not device.config.enabled:
            self._finish(row, "denied", "device_unavailable")
            return
        if device.state != DeviceState.CONNECTED and not await engine._connect(device):
            self._finish(row, "denied", "device_offline")
            return
        value = json.loads(row["value"])
        try:
            raw = unscale(value, tag)
        except ValueError as exc:
            self._finish(row, "denied", str(exc))
            return
        with self.store.tx() as db:
            db.execute(
                "UPDATE command SET status = 'sent', sent_at = ? WHERE id = ?",
                (iso(self.clock.now()), command_id),
            )
        row = self.store.one("SELECT * FROM command WHERE id = ?", (command_id,))
        try:
            await asyncio.wait_for(device.driver.write(tag, raw), WRITE_TIMEOUT_S)
        except WriteRejected as exc:
            self._finish(row, "rejected", str(exc) or "rejected")
            return
        except TimeoutError:
            # No se sabe si el equipo aplicó la orden: nunca se supone éxito.
            self._finish(row, "unknown", "write_timeout")
            return
        except DeviceError as exc:
            self._finish(row, "unknown", str(exc) or "connection_lost")
            return
        await self._verify(row, policy, value)

    async def _verify(self, row: dict, policy: dict, expected: Any) -> None:
        engine = self.runtime.engine
        verify_tag: TagConfig | None = self.runtime.cache.tags.get(policy["verify_tag_id"])
        device = engine.devices.get(verify_tag.device_id) if verify_tag else None
        if verify_tag is None or device is None:
            self._finish(row, "unknown", "verify_tag_unavailable")
            return
        tolerance = Decimal(policy["tolerance"])
        deadline = self.clock.monotonic() + policy["verify_timeout_s"]
        last: Any = None
        while True:
            try:
                results = await asyncio.wait_for(
                    device.driver.read_batch([verify_tag]), VERIFY_READ_TIMEOUT_S
                )
            except (DeviceError, TimeoutError):
                results = []
            for result in results:
                if result.error is None and result.value is not None:
                    try:
                        last = scale_value(result.value, verify_tag)
                    except (ValueError, ArithmeticError):
                        continue
                    if _same_value(expected, last, tolerance):
                        self._finish(row, "verified", None, read_back=last)
                        return
            if self.clock.monotonic() >= deadline:
                break
            await self.clock.sleep(VERIFY_POLL_S)
        if last is None:
            self._finish(row, "unknown", "verify_timeout")
        else:
            self._finish(row, "mismatch", "value_differs", read_back=last)
