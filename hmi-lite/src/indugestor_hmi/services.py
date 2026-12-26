"""Casos de uso de configuración: validan, guardan en una transacción, auditan y recargan."""

from __future__ import annotations

import asyncio
import csv
import io
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from . import drivers
from .domain import (
    CODE_RE,
    MAX_INTERVAL_MS,
    MIN_INTERVAL_MS,
    READ_TIMEOUT_S,
    DeviceError,
    check_profile_secrets,
    merge_profile,
    redact_profile,
)
from .runtime import Runtime
from .store import Conflict, Store, iso, new_id

MAX_BULK = 1000
MAX_TAGS = 20000
MAX_IMPORT = 1000
MAX_IMPORT_BYTES = 1_000_000
# Datos de conexión que el rol Consulta no ve (decisión 9).
CONNECTION_KEYS = frozenset({"host", "endpoint", "username"})
HIDDEN = "•••"


class Invalid(Exception):
    def __init__(self, fields: dict[str, list[str]]) -> None:
        super().__init__("validation_error")
        self.fields = fields


class NotFound(Exception):
    pass


@dataclass
class Ctx:
    store: Store
    runtime: Runtime
    now: datetime
    actor: str
    source: str | None
    correlation_id: str
    role: str = "engineering"

    @property
    def reveal(self) -> bool:
        return self.role == "engineering"

    def audit(self, db, action, entity, entity_id, before=None, after=None, reason=None):
        self.store.audit(
            at=self.now,
            actor=self.actor,
            source=self.source,
            action=action,
            entity=entity,
            entity_id=entity_id,
            result="ok",
            correlation_id=self.correlation_id,
            before=before,
            after=after,
            reason=reason,
            db=db,
        )

    def event(self, db, entity: str, action: str, code: str) -> None:
        self.store.add_event(
            db,
            "config.changed",
            {"entity": entity, "action": action, "code": code, "actor": self.actor},
            self.now,
        )


def _check_code(code: str, errors: dict[str, list[str]]) -> None:
    if not CODE_RE.match(code or ""):
        errors.setdefault("code", []).append(
            "Usa de 1 a 64 caracteres: letras, números, punto, guion o guion bajo."
        )


def _check_name(name: str | None, errors: dict[str, list[str]]) -> None:
    if name is not None and not 1 <= len(name.strip()) <= 120:
        errors.setdefault("name", []).append("El nombre debe tener de 1 a 120 caracteres.")


# Dispositivos -------------------------------------------------------------------------------


def hide_connection(value: Any) -> Any:
    """Oculta IP, endpoint y usuario en cualquier estructura (para el rol Consulta)."""
    if isinstance(value, dict):
        return {
            key: (HIDDEN if key in CONNECTION_KEYS and item else hide_connection(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [hide_connection(item) for item in value]
    return value


def device_out(
    row: dict[str, Any], runtime: Runtime, tag_count: int | None = None, reveal: bool = True
) -> dict:
    profile = row["endpoint_profile"]
    if isinstance(profile, str):
        profile = json.loads(profile)
    profile = redact_profile(profile)
    if not reveal:
        profile = hide_connection(profile)
    live = runtime.engine.devices.get(row["id"])
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "driver": row["driver"],
        "endpoint_profile": profile,
        "enabled": bool(row["enabled"]),
        "state": live.state.value if live else "stopped",
        "last_error": live.last_error if live else None,
        "tag_count": tag_count,
        "row_version": row["row_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_device(data: dict[str, Any], scenario_codes: set[str]) -> dict[str, list[str]]:
    errors: dict[str, list[str]] = {}
    if "code" in data:
        _check_code(data["code"], errors)
    _check_name(data.get("name"), errors)
    driver = data.get("driver", "simulator")
    if driver not in drivers.DRIVERS:
        errors.setdefault("driver", []).append(
            f"Driver desconocido. Usa uno de: {', '.join(drivers.DRIVERS)}."
        )
        return errors
    profile = data.get("endpoint_profile")
    if profile is not None:
        problems = check_profile_secrets(profile) + drivers.validate_profile(driver, profile)
        scenario = profile.get("scenario")
        if (
            driver == "simulator"
            and isinstance(scenario, str)
            and (scenario.lower() not in scenario_codes)
        ):
            problems.append("El escenario no existe.")
        if problems:
            errors["endpoint_profile"] = problems
    return errors


def _scenario_codes(db) -> set[str]:
    return {row[0].lower() for row in db.execute("SELECT code FROM simulator_scenario")}


def create_device(ctx: Ctx, data: dict[str, Any]) -> dict:
    data = {**data, "endpoint_profile": data.get("endpoint_profile") or {}}
    with ctx.store.tx() as db:
        errors = _validate_device(data, _scenario_codes(db))
        if errors:
            raise Invalid(errors)
        if db.execute(
            "SELECT 1 FROM device WHERE lower(code) = lower(?)", (data["code"],)
        ).fetchone():
            raise Conflict("code_taken", "Ya existe un dispositivo con ese código.")
        device_id = new_id()
        stamp = iso(ctx.now)
        db.execute(
            "INSERT INTO device (id, code, name, driver, endpoint_profile, enabled, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                device_id,
                data["code"],
                data["name"].strip(),
                data.get("driver", "simulator"),
                json.dumps(data["endpoint_profile"]),
                1 if data.get("enabled", True) else 0,
                stamp,
                stamp,
            ),
        )
        row = dict(db.execute("SELECT * FROM device WHERE id = ?", (device_id,)).fetchone())
        after = device_out(row, ctx.runtime)
        ctx.audit(db, "device.created", "device", device_id, after=after)
        ctx.event(db, "device", "created", data["code"])
    ctx.runtime.reload()
    return device_out(row, ctx.runtime, 0)


def get_device(store: Store, device_id: str) -> dict[str, Any]:
    row = store.one("SELECT * FROM device WHERE id = ?", (device_id,))
    if row is None:
        raise NotFound()
    return row


def _expect_version(row: dict[str, Any], version: int | None) -> None:
    if version is None or version != row["row_version"]:
        raise Conflict(
            "version_conflict",
            "Alguien cambió este registro mientras lo editabas. Recarga y vuelve a intentarlo.",
        )


def update_device(ctx: Ctx, device_id: str, data: dict[str, Any], version: int | None) -> dict:
    with ctx.store.tx() as db:
        found = db.execute("SELECT * FROM device WHERE id = ?", (device_id,)).fetchone()
        if found is None:
            raise NotFound()
        row = dict(found)
        _expect_version(row, version)
        old_profile = json.loads(row["endpoint_profile"])
        if "endpoint_profile" in data and data["endpoint_profile"] is not None:
            data["endpoint_profile"] = merge_profile(old_profile, data["endpoint_profile"])
        errors = _validate_device({"driver": row["driver"], **data}, _scenario_codes(db))
        if errors:
            raise Invalid(errors)
        before = device_out(row, ctx.runtime)
        changes = {}
        if data.get("name") is not None:
            changes["name"] = data["name"].strip()
        if data.get("endpoint_profile") is not None:
            changes["endpoint_profile"] = json.dumps(data["endpoint_profile"])
        if data.get("enabled") is not None:
            changes["enabled"] = 1 if data["enabled"] else 0
        if changes:
            sets = ", ".join(f"{key} = ?" for key in changes)
            db.execute(
                f"UPDATE device SET {sets}, row_version = row_version + 1, updated_at = ? "
                "WHERE id = ?",
                (*changes.values(), iso(ctx.now), device_id),
            )
        row = dict(db.execute("SELECT * FROM device WHERE id = ?", (device_id,)).fetchone())
        after = device_out(row, ctx.runtime)
        if changes:
            action = "device.updated"
            if set(changes) == {"enabled"}:
                action = "device.enabled" if changes["enabled"] else "device.disabled"
            ctx.audit(db, action, "device", device_id, before=before, after=after)
            ctx.event(db, "device", action.split(".")[1], row["code"])
    if changes:
        ctx.runtime.reload()
    return device_out(row, ctx.runtime, _tag_count(ctx.store, device_id))


def set_device_enabled(ctx: Ctx, device_id: str, enabled: bool) -> dict:
    """Habilitar o deshabilitar es idempotente: repetirlo no cambia nada ni audita de nuevo."""
    row = get_device(ctx.store, device_id)
    if bool(row["enabled"]) == enabled:
        return device_out(row, ctx.runtime, _tag_count(ctx.store, device_id))
    return update_device(ctx, device_id, {"enabled": enabled}, row["row_version"])


def delete_device(ctx: Ctx, device_id: str) -> None:
    with ctx.store.tx() as db:
        found = db.execute("SELECT * FROM device WHERE id = ?", (device_id,)).fetchone()
        if found is None:
            raise NotFound()
        if db.execute("SELECT 1 FROM tag WHERE device_id = ?", (device_id,)).fetchone():
            raise Conflict("device_has_tags", "Primero elimina o mueve los tags del dispositivo.")
        row = dict(found)
        db.execute("DELETE FROM device WHERE id = ?", (device_id,))
        ctx.audit(db, "device.deleted", "device", device_id, before=device_out(row, ctx.runtime))
        ctx.event(db, "device", "deleted", row["code"])
    ctx.runtime.reload()


def _tag_count(store: Store, device_id: str) -> int:
    return int(store.scalar("SELECT count(*) FROM tag WHERE device_id = ?", (device_id,)) or 0)


async def test_device(ctx: Ctx, device_id: str) -> dict:
    row = get_device(ctx.store, device_id)
    from .runtime import device_config

    row["endpoint_profile"] = json.loads(row["endpoint_profile"])
    scenario = None
    code = row["endpoint_profile"].get("scenario")
    if code:
        found = ctx.store.one(
            "SELECT * FROM simulator_scenario WHERE lower(code) = lower(?)", (code,)
        )
        if found:
            found["faults"] = json.loads(found["faults"])
            scenario = found
    result = await ctx.runtime.engine.test_device(device_config(row), scenario)
    ctx.store.audit(
        at=ctx.now,
        actor=ctx.actor,
        source=ctx.source,
        action="device.tested",
        entity="device",
        entity_id=device_id,
        result="ok",
        correlation_id=ctx.correlation_id,
        after={"ok": result["ok"], "detail": result["detail"]},
    )
    return result


# Tags ---------------------------------------------------------------------------------------

TAG_FIELDS = (
    "name",
    "address",
    "data_type",
    "access",
    "scale",
    "offset",
    "unit",
    "poll_interval_ms",
    "deadband",
    "min_value",
    "max_value",
    "enabled",
)


def tag_out(row: dict[str, Any], device_code: str | None = None) -> dict:
    return {
        "id": row["id"],
        "device_id": row["device_id"],
        "device_code": device_code if device_code is not None else row.get("device_code"),
        "code": row["code"],
        "name": row["name"],
        "address": row["address"],
        "data_type": row["data_type"],
        "access": row["access"],
        "scale": row["scale"],
        "offset": row["offset"],
        "unit": row["unit"],
        "poll_interval_ms": row["poll_interval_ms"],
        "deadband": row["deadband"],
        "min_value": row["min_value"],
        "max_value": row["max_value"],
        "enabled": bool(row["enabled"]),
        "row_version": row["row_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _dec(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return format(Decimal(str(value)).normalize(), "f")


def _validate_tag(data: dict[str, Any], driver: str) -> dict[str, list[str]]:
    errors: dict[str, list[str]] = {}
    if "code" in data:
        _check_code(data["code"], errors)
    _check_name(data.get("name"), errors)
    if data.get("address") is not None:
        problem, normalized = drivers.check_address(driver, data["address"], data.get("data_type"))
        if problem:
            errors["address"] = [problem]
        else:
            data["address"] = normalized
    if data.get("access") == "read_write":
        problem = drivers.write_problem(driver, data.get("address"), data.get("data_type"))
        if problem:
            errors["access"] = [problem]
    interval = data.get("poll_interval_ms")
    if interval is not None and not MIN_INTERVAL_MS <= interval <= MAX_INTERVAL_MS:
        errors["poll_interval_ms"] = ["El intervalo debe estar entre 100 ms y 1 hora."]
    if data.get("scale") is not None and Decimal(str(data["scale"])) == 0:
        errors["scale"] = ["La escala no puede ser cero."]
    if data.get("deadband") is not None and Decimal(str(data["deadband"])) < 0:
        errors["deadband"] = ["La banda muerta no puede ser negativa."]
    low, high = data.get("min_value"), data.get("max_value")
    if low is not None and high is not None and Decimal(str(low)) >= Decimal(str(high)):
        errors["max_value"] = ["El máximo debe ser mayor que el mínimo."]
    if data.get("unit") is not None and len(data["unit"]) > 20:
        errors["unit"] = ["La unidad admite hasta 20 caracteres."]
    numeric = data.get("data_type") in ("int", "float")
    if data.get("data_type") is not None and not numeric:
        for key in ("min_value", "max_value"):
            if data.get(key) is not None:
                errors.setdefault(key, []).append("Solo aplica a tags numéricos.")
    return errors


def _insert_tag(db, ctx: Ctx, device: dict, data: dict[str, Any]) -> dict:
    tag_id = new_id()
    stamp = iso(ctx.now)
    db.execute(
        "INSERT INTO tag (id, device_id, code, name, address, data_type, access, scale, offset, "
        "unit, poll_interval_ms, deadband, min_value, max_value, enabled, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tag_id,
            device["id"],
            data["code"],
            data["name"].strip(),
            data["address"].strip(),
            data["data_type"],
            data.get("access") or "read_only",
            _dec(data.get("scale", 1)) or "1",
            _dec(data.get("offset", 0)) or "0",
            data.get("unit"),
            data.get("poll_interval_ms", 1000),
            _dec(data.get("deadband", 0)) or "0",
            _dec(data.get("min_value")),
            _dec(data.get("max_value")),
            1 if data.get("enabled", True) else 0,
            stamp,
            stamp,
        ),
    )
    return dict(db.execute("SELECT * FROM tag WHERE id = ?", (tag_id,)).fetchone())


def _device_for(db, device_id: str) -> dict:
    row = db.execute("SELECT * FROM device WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        # Referencia en el cuerpo: error neutral, sin confirmar si existe.
        raise Invalid({"device_id": ["El dispositivo no es válido."]})
    return dict(row)


def _check_capacity(db, adding: int) -> None:
    total = db.execute("SELECT count(*) FROM tag").fetchone()[0]
    if total + adding > MAX_TAGS:
        raise Conflict("tag_limit", f"El nodo admite hasta {MAX_TAGS} tags.")


def create_tag(ctx: Ctx, data: dict[str, Any]) -> dict:
    with ctx.store.tx() as db:
        device = _device_for(db, data["device_id"])
        errors = _validate_tag(data, device["driver"])
        if errors:
            raise Invalid(errors)
        if db.execute("SELECT 1 FROM tag WHERE lower(code) = lower(?)", (data["code"],)).fetchone():
            raise Conflict("code_taken", "Ya existe un tag con ese código.")
        _check_capacity(db, 1)
        row = _insert_tag(db, ctx, device, data)
        out = tag_out(row, device["code"])
        ctx.audit(db, "tag.created", "tag", row["id"], after=out)
        ctx.event(db, "tag", "created", row["code"])
    ctx.runtime.reload()
    return out


def bulk_create_tags(ctx: Ctx, data: dict[str, Any]) -> list[dict]:
    """Crea varios tags en una sola transacción: o se crean todos o ninguno."""
    data = {"data_type": "float", "poll_interval_ms": 1000, **data}
    count = data["count"]
    if not 1 <= count <= MAX_BULK:
        raise Invalid({"count": [f"Se pueden crear de 1 a {MAX_BULK} tags a la vez."]})
    start = data.get("start", 1)
    width = max(3, len(str(start + count - 1)))
    with ctx.store.tx() as db:
        device = _device_for(db, data["device_id"])
        _check_capacity(db, count)
        created = []
        for n in range(start, start + count):
            number = str(n).zfill(width)
            item = {
                **{key: data.get(key) for key in TAG_FIELDS if key in data},
                "code": f"{data['code_prefix']}{number}",
                "name": f"{data.get('name_prefix') or data['code_prefix']}{number}",
                "address": data["address_template"].replace("{n}", str(n)),
            }
            errors = _validate_tag(item, device["driver"])
            if errors:
                raise Invalid({f"{key} ({item['code']})": value for key, value in errors.items()})
            if db.execute(
                "SELECT 1 FROM tag WHERE lower(code) = lower(?)", (item["code"],)
            ).fetchone():
                raise Conflict("code_taken", f"Ya existe un tag con el código {item['code']}.")
            created.append(tag_out(_insert_tag(db, ctx, device, item), device["code"]))
        ctx.audit(
            db,
            "tag.bulk_created",
            "device",
            device["id"],
            after={"count": count, "first": created[0]["code"], "last": created[-1]["code"]},
        )
        ctx.event(db, "tag", "bulk_created", device["code"])
    ctx.runtime.reload()
    return created


def get_tag(store: Store, tag_id: str) -> dict[str, Any]:
    row = store.one(
        "SELECT t.*, d.code AS device_code, d.driver FROM tag t JOIN device d "
        "ON d.id = t.device_id WHERE t.id = ?",
        (tag_id,),
    )
    if row is None:
        raise NotFound()
    return row


def update_tag(ctx: Ctx, tag_id: str, data: dict[str, Any], version: int | None) -> dict:
    with ctx.store.tx() as db:
        found = db.execute(
            "SELECT t.*, d.code AS device_code, d.driver FROM tag t JOIN device d "
            "ON d.id = t.device_id WHERE t.id = ?",
            (tag_id,),
        ).fetchone()
        if found is None:
            raise NotFound()
        row = dict(found)
        _expect_version(row, version)
        merged = {key: row[key] for key in TAG_FIELDS} | {
            key: value for key, value in data.items() if key in TAG_FIELDS
        }
        errors = _validate_tag(merged, row["driver"])
        if errors:
            raise Invalid(errors)
        if merged["data_type"] != row["data_type"]:
            from .hmi_services import check_tag_change

            check_tag_change(db, tag_id, deleting=False)
        sensitive = ("address", "access", "scale", "offset")
        if (
            any(str(merged[key]) != str(row[key]) for key in sensitive)
            and db.execute(
                "SELECT 1 FROM write_policy WHERE tag_id = ? AND state IN ('draft', 'published')",
                (tag_id,),
            ).fetchone()
        ):
            raise Conflict(
                "tag_has_write_policy",
                "Retira la política de escritura antes de cambiar dirección, acceso o escala.",
            )
        before = tag_out(row)
        changes = {}
        for key in TAG_FIELDS:
            if key not in data:
                continue
            value = data[key]
            if key in ("scale", "offset", "deadband"):
                value = _dec(value) or ("1" if key == "scale" else "0")
            elif key in ("min_value", "max_value"):
                value = _dec(value)
            elif key == "enabled":
                value = 1 if value else 0
            elif isinstance(value, str) and key in ("name", "address"):
                value = value.strip()
            changes[key] = value
        if changes:
            sets = ", ".join(f'"{key}" = ?' for key in changes)
            db.execute(
                f"UPDATE tag SET {sets}, row_version = row_version + 1, updated_at = ? WHERE id = ?",
                (*changes.values(), iso(ctx.now), tag_id),
            )
        row = dict(db.execute("SELECT * FROM tag WHERE id = ?", (tag_id,)).fetchone())
        out = tag_out(row, found["device_code"])
        if changes:
            ctx.audit(db, "tag.updated", "tag", tag_id, before=before, after=out)
            ctx.event(db, "tag", "updated", row["code"])
    if changes:
        ctx.runtime.reload()
    return out


def delete_tag(ctx: Ctx, tag_id: str) -> None:
    with ctx.store.tx() as db:
        found = db.execute("SELECT * FROM tag WHERE id = ?", (tag_id,)).fetchone()
        if found is None:
            raise NotFound()
        row = dict(found)
        from .hmi_services import check_tag_change

        check_tag_change(db, tag_id, deleting=True)
        db.execute("DELETE FROM tag WHERE id = ?", (tag_id,))
        ctx.audit(db, "tag.deleted", "tag", tag_id, before=tag_out(row))
        ctx.event(db, "tag", "deleted", row["code"])
    ctx.runtime.reload()


# Escenarios del simulador ---------------------------------------------------------------------


def scenario_out(row: dict[str, Any]) -> dict:
    faults = row["faults"]
    if isinstance(faults, str):
        faults = json.loads(faults)
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "seed": row["seed"],
        "epoch": row["epoch"],
        "faults": faults,
        "row_version": row["row_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_faults(faults: list[dict[str, Any]], errors: dict[str, list[str]]) -> None:
    if len(faults) > 50:
        errors.setdefault("faults", []).append("Un escenario admite hasta 50 fallas.")
    for index, fault in enumerate(faults, start=1):
        every = fault.get("every")
        if every is not None and every <= fault["duration"]:
            errors.setdefault("faults", []).append(
                f"Falla {index}: la repetición debe ser mayor que la duración."
            )


def create_scenario(ctx: Ctx, data: dict[str, Any]) -> dict:
    errors: dict[str, list[str]] = {}
    _check_code(data["code"], errors)
    _check_name(data["name"], errors)
    _validate_faults(data.get("faults", []), errors)
    if errors:
        raise Invalid(errors)
    with ctx.store.tx() as db:
        if db.execute(
            "SELECT 1 FROM simulator_scenario WHERE lower(code) = lower(?)", (data["code"],)
        ).fetchone():
            raise Conflict("code_taken", "Ya existe un escenario con ese código.")
        scenario_id = new_id()
        stamp = iso(ctx.now)
        db.execute(
            "INSERT INTO simulator_scenario (id, code, name, seed, epoch, faults, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scenario_id,
                data["code"],
                data["name"].strip(),
                data["seed"],
                data["epoch"],
                json.dumps(data.get("faults", [])),
                stamp,
                stamp,
            ),
        )
        row = dict(
            db.execute("SELECT * FROM simulator_scenario WHERE id = ?", (scenario_id,)).fetchone()
        )
        out = scenario_out(row)
        ctx.audit(db, "scenario.created", "simulator_scenario", scenario_id, after=out)
        ctx.event(db, "simulator_scenario", "created", data["code"])
    ctx.runtime.reload()
    return out


def get_scenario(store: Store, scenario_id: str) -> dict[str, Any]:
    row = store.one("SELECT * FROM simulator_scenario WHERE id = ?", (scenario_id,))
    if row is None:
        raise NotFound()
    return row


def update_scenario(ctx: Ctx, scenario_id: str, data: dict[str, Any], version: int | None) -> dict:
    errors: dict[str, list[str]] = {}
    _check_name(data.get("name"), errors)
    if data.get("faults") is not None:
        _validate_faults(data["faults"], errors)
    if errors:
        raise Invalid(errors)
    with ctx.store.tx() as db:
        found = db.execute(
            "SELECT * FROM simulator_scenario WHERE id = ?", (scenario_id,)
        ).fetchone()
        if found is None:
            raise NotFound()
        row = dict(found)
        _expect_version(row, version)
        before = scenario_out(row)
        changes = {}
        for key in ("name", "seed", "epoch"):
            if data.get(key) is not None:
                changes[key] = data[key].strip() if key == "name" else data[key]
        if data.get("faults") is not None:
            changes["faults"] = json.dumps(data["faults"])
        if changes:
            sets = ", ".join(f"{key} = ?" for key in changes)
            db.execute(
                f"UPDATE simulator_scenario SET {sets}, row_version = row_version + 1, "
                "updated_at = ? WHERE id = ?",
                (*changes.values(), iso(ctx.now), scenario_id),
            )
        row = dict(
            db.execute("SELECT * FROM simulator_scenario WHERE id = ?", (scenario_id,)).fetchone()
        )
        out = scenario_out(row)
        if changes:
            ctx.audit(db, "scenario.updated", "simulator_scenario", scenario_id, before, out)
            ctx.event(db, "simulator_scenario", "updated", row["code"])
    if changes:
        ctx.runtime.reload()
    return out


def delete_scenario(ctx: Ctx, scenario_id: str) -> None:
    with ctx.store.tx() as db:
        found = db.execute(
            "SELECT * FROM simulator_scenario WHERE id = ?", (scenario_id,)
        ).fetchone()
        if found is None:
            raise NotFound()
        row = dict(found)
        for device in db.execute("SELECT endpoint_profile FROM device"):
            profile = json.loads(device[0])
            if str(profile.get("scenario", "")).lower() == row["code"].lower():
                raise Conflict("scenario_in_use", "Un dispositivo usa este escenario.")
        db.execute("DELETE FROM simulator_scenario WHERE id = ?", (scenario_id,))
        ctx.audit(db, "scenario.deleted", "simulator_scenario", scenario_id, scenario_out(row))
        ctx.event(db, "simulator_scenario", "deleted", row["code"])
    ctx.runtime.reload()


def rename_node(ctx: Ctx, name: str) -> dict:
    errors: dict[str, list[str]] = {}
    _check_name(name, errors)
    if errors:
        raise Invalid(errors)
    with ctx.store.tx() as db:
        before = dict(db.execute("SELECT name FROM edge_node WHERE id = 1").fetchone())
        db.execute("UPDATE edge_node SET name = ? WHERE id = 1", (name.strip(),))
        ctx.audit(db, "node.renamed", "edge_node", "1", before=before, after={"name": name.strip()})
        ctx.event(db, "edge_node", "renamed", name.strip())
    return ctx.store.one("SELECT * FROM edge_node WHERE id = 1") or {}


# Drivers, conexión, exploración, importación y diagnóstico (Sprint 12) ----------------------


def drivers_out() -> list[dict]:
    return [module.INFO.as_dict() for module in drivers.PLUGINS.values()]


def _scenario_for(store: Store, profile: dict[str, Any]) -> dict | None:
    code = profile.get("scenario")
    if not code:
        return None
    found = store.one("SELECT * FROM simulator_scenario WHERE lower(code) = lower(?)", (code,))
    if found:
        found["faults"] = json.loads(found["faults"])
    return found


def _audit_plain(ctx: Ctx, action: str, entity_id: str | None, after: dict, result="ok") -> None:
    ctx.store.audit(
        at=ctx.now,
        actor=ctx.actor,
        source=ctx.source,
        action=action,
        entity="device",
        entity_id=entity_id,
        result=result,
        correlation_id=ctx.correlation_id,
        after=after,
    )


async def test_connection(ctx: Ctx, data: dict[str, Any]) -> dict:
    """Prueba un perfil antes de guardarlo, con un driver aparte que no toca el ciclo."""
    driver = data.get("driver")
    profile = dict(data.get("endpoint_profile") or {})
    device_id = data.get("device_id")
    if device_id:
        row = ctx.store.one("SELECT * FROM device WHERE id = ?", (device_id,))
        if row is None or row["driver"] != driver:
            raise Invalid({"device_id": ["El dispositivo no es válido."]})
        profile = merge_profile(json.loads(row["endpoint_profile"]), profile)
    errors = _validate_device(
        {"driver": driver, "endpoint_profile": profile}, _scenario_codes_store(ctx.store)
    )
    errors.pop("name", None)
    if errors:
        raise Invalid(errors)
    instance = drivers.build(driver, profile, _scenario_for(ctx.store, profile), ctx.runtime.clock)
    try:
        result = await asyncio.wait_for(instance.test(), READ_TIMEOUT_S)
    except TimeoutError:
        result = {"ok": False, "detail": "connect_timeout", "latency_ms": None}
    finally:
        await instance.disconnect()
    _audit_plain(
        ctx,
        "device.connection_tested",
        device_id,
        {"driver": driver, "ok": result["ok"], "detail": result["detail"]},
    )
    return result


def _scenario_codes_store(store: Store) -> set[str]:
    return {row["code"].lower() for row in store.query("SELECT code FROM simulator_scenario")}


async def browse_device(ctx: Ctx, device_id: str, node_id: str | None) -> dict:
    """Explora un nivel de nodos OPC UA (máximo 500, 10 s) con una sesión aparte."""
    row = get_device(ctx.store, device_id)
    if row["driver"] != "opcua":
        raise Invalid({"driver": ["Solo los equipos OPC UA se pueden explorar."]})
    if node_id is not None:
        problem, node_id = drivers.check_address("opcua", node_id)
        if problem:
            raise Invalid({"node_id": [problem]})
    profile = json.loads(row["endpoint_profile"])
    instance = drivers.build("opcua", profile, None, ctx.runtime.clock)
    try:
        await asyncio.wait_for(instance.connect(), READ_TIMEOUT_S)
        result = await instance.browse(node_id)
    except (DeviceError, TimeoutError) as exc:
        reason = str(exc) or "connect_timeout"
        _audit_plain(
            ctx, "device.browsed", device_id, {"node_id": node_id, "error": reason}, result="failed"
        )
        raise Conflict("device_unavailable", f"No se pudo explorar el equipo ({reason}).") from exc
    finally:
        await instance.disconnect()
    _audit_plain(
        ctx,
        "device.browsed",
        device_id,
        {"node_id": node_id, "items": len(result["items"]), "truncated": result["truncated"]},
    )
    return result


def trust_certificate(ctx: Ctx, device_id: str, sha256: str, version: int) -> dict:
    """Acepta la huella del certificado del servidor OPC UA (decisión 6)."""
    row = get_device(ctx.store, device_id)
    if row["driver"] != "opcua":
        raise Invalid({"driver": ["Solo los equipos OPC UA usan certificado de servidor."]})
    profile = json.loads(row["endpoint_profile"])
    profile["trusted_server_sha256"] = (sha256 or "").strip().lower()
    return update_device(ctx, device_id, {"endpoint_profile": profile}, version)


def validate_address(store: Store, data: dict[str, Any]) -> dict:
    row = store.one("SELECT * FROM device WHERE id = ?", (data["device_id"],))
    if row is None:
        raise Invalid({"device_id": ["El dispositivo no es válido."]})
    problem, normalized = drivers.check_address(
        row["driver"], data["address"], data.get("data_type")
    )
    return {"valid": problem is None, "error": problem, "normalized": normalized}


IMPORT_COLUMNS = (
    "code",
    "name",
    "address",
    *[f for f in TAG_FIELDS if f not in ("name", "address")],
)


def _parse_import(fmt: str, content: str) -> list[dict[str, Any]]:
    if len(content.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise Invalid({"content": ["El archivo supera 1 MB."]})
    if fmt == "json":
        try:
            rows = json.loads(content)
        except json.JSONDecodeError as exc:
            raise Invalid({"content": [f"JSON no válido (línea {exc.lineno})."]}) from exc
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise Invalid({"content": ["El JSON debe ser una lista de objetos."]})
    else:
        # El separador sale del encabezado: una dirección OPC UA lleva «;» en sus datos.
        header = content.lstrip("\ufeff").splitlines()[0] if content.strip() else ""
        delimiter = ";" if header.count(";") > header.count(",") else ","
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")), delimiter=delimiter)
        rows = [
            {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
            for r in reader
        ]
    if not rows:
        raise Invalid({"content": ["El archivo no trae filas."]})
    if len(rows) > MAX_IMPORT:
        raise Invalid({"content": [f"Se pueden importar hasta {MAX_IMPORT} tags por archivo."]})
    return rows


def _import_row(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    problems = [f"Columna desconocida «{key}»." for key in raw if key not in IMPORT_COLUMNS]
    item: dict[str, Any] = {}
    for key in IMPORT_COLUMNS:
        value = raw.get(key)
        if value is None or value == "":
            continue
        if key == "poll_interval_ms":
            try:
                value = int(value)
            except (TypeError, ValueError):
                problems.append("poll_interval_ms debe ser un entero.")
                continue
        elif key == "enabled" and isinstance(value, str):
            value = value.lower() in {"1", "true", "si", "sí", "yes"}
        elif key in ("scale", "offset", "deadband", "min_value", "max_value"):
            try:
                Decimal(str(value))
            except ArithmeticError:
                problems.append(f"{key} debe ser un número.")
                continue
        item[key] = value
    item.setdefault("data_type", "float")
    item.setdefault("poll_interval_ms", 1000)
    item.setdefault("access", "read_only")
    for key in ("code", "name", "address"):
        if not item.get(key):
            problems.append(f"Falta «{key}».")
    if item.get("data_type") not in ("bool", "int", "float", "string"):
        problems.append("data_type debe ser bool, int, float o string.")
    return item, problems


def import_tags(ctx: Ctx, data: dict[str, Any]) -> dict:
    """Valida todas las filas; si se pide importar y no hay errores, crea todo o nada."""
    rows = _parse_import(data.get("format", "csv"), data.get("content") or "")
    with ctx.store.tx() as db:
        device = _device_for(db, data["device_id"])
        existing = {r[0].lower() for r in db.execute("SELECT code FROM tag")}
        seen: set[str] = set()
        report, items = [], []
        for number, raw in enumerate(rows, start=1):
            item, problems = _import_row(raw)
            if not problems:
                errors = _validate_tag(item, device["driver"])
                problems = [f"{key}: {msg}" for key, msgs in errors.items() for msg in msgs]
            code = str(item.get("code") or "").lower()
            if code and code in existing:
                problems.append("Ya existe un tag con ese código.")
            if code and code in seen:
                problems.append("El código se repite en el archivo.")
            seen.add(code)
            if problems:
                report.append({"row": number, "code": item.get("code"), "errors": problems})
            items.append(item)
        total = db.execute("SELECT count(*) FROM tag").fetchone()[0]
        if total + len(items) > MAX_TAGS:
            report.append(
                {"row": None, "code": None, "errors": [f"El nodo admite hasta {MAX_TAGS} tags."]}
            )
        summary = {
            "rows": len(items),
            "valid": not report,
            "errors": report,
            "preview": [
                {k: item.get(k) for k in ("code", "name", "address", "data_type")}
                for item in items[:20]
            ],
        }
        if data.get("dry_run", True) or report:
            return {**summary, "imported": 0}
        for item in items:
            _insert_tag(db, ctx, device, item)
        ctx.audit(
            db,
            "tag.imported",
            "device",
            device["id"],
            after={"count": len(items), "first": items[0]["code"], "last": items[-1]["code"]},
        )
        ctx.event(db, "tag", "imported", device["code"])
    ctx.runtime.reload()
    return {**summary, "imported": len(items)}


def device_diagnostics(ctx: Ctx, device_id: str) -> dict:
    row = get_device(ctx.store, device_id)
    live = ctx.runtime.engine.device_diagnostics(device_id) or {
        "state": "disabled" if not row["enabled"] else "stopped",
        "failures": 0,
        "reconnects": 0,
        "backoff_s": 0,
        "last_error": None,
        "last_ok": None,
        "latency_ms": {"p50": None, "p95": None, "samples": 0},
        "driver": {},
        "groups": [],
        "events": [],
    }
    cache = ctx.runtime.cache
    tag_ids = [
        r["id"] for r in ctx.store.query("SELECT id FROM tag WHERE device_id = ?", (device_id,))
    ]
    qualities: dict[str, int] = {"good": 0, "uncertain": 0, "bad": 0, "stale": 0, "no_data": 0}
    last_read = None
    for tag_id in tag_ids:
        value = cache.values.get(tag_id)
        if value is None:
            qualities["no_data"] += 1
            continue
        qualities[value.quality.value] += 1
        if last_read is None or value.received_ts > last_read:
            last_read = value.received_ts
    info = drivers.info(row["driver"])
    return {
        "device": device_out(row, ctx.runtime, len(tag_ids), reveal=ctx.reveal),
        "driver_info": info.as_dict() if info else None,
        "qualities": qualities,
        "last_read": iso(last_read) if last_read else None,
        **live,
    }
