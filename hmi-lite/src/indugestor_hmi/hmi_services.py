"""Casos de uso del Sprint 13: pantallas versionadas, reglas y eventos de alarma y tendencias."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from . import screens
from .alarms import KINDS, MAX_RULES, SEVERITIES, state_out
from .services import Ctx, Invalid, NotFound, _check_code, _check_name, _expect_version
from .store import Conflict, iso, new_id

MAX_COMMENT = 500
TREND_MAX_TAGS = 8
TREND_MAX_POINTS = 1000


def _tag_types(db) -> dict[str, str]:
    return {row[0]: row[1] for row in db.execute("SELECT id, data_type FROM tag")}


def tag_usage(db, tag_id: str) -> list[str]:
    """Dónde se usa un tag: reglas de alarma, políticas de escritura y pantallas vigentes."""
    uses = [
        f"alarma {row[0]}"
        for row in db.execute("SELECT code FROM alarm_rule WHERE tag_id = ?", (tag_id,))
    ]
    uses += [
        f"política de escritura de {row[0]}"
        for row in db.execute(
            "SELECT tag_code FROM write_policy WHERE state IN ('draft', 'published') "
            "AND (tag_id = ? OR verify_tag_id = ?)",
            (tag_id, tag_id),
        )
    ]
    for code, state, layout in db.execute(
        "SELECT s.code, v.state, v.layout FROM hmi_screen_version v "
        "JOIN hmi_screen s ON s.id = v.screen_id WHERE v.state IN ('draft', 'published') "
        "AND instr(v.layout, ?) > 0",
        (tag_id,),
    ):
        if tag_id in screens.bound_tags(json.loads(layout)):
            uses.append(f"pantalla {code} ({'borrador' if state == 'draft' else 'publicada'})")
    return uses


def check_tag_change(db, tag_id: str, deleting: bool) -> None:
    uses = tag_usage(db, tag_id)
    if uses:
        action = "borrar" if deleting else "cambiar el tipo de"
        raise Conflict(
            "tag_in_use", f"No se puede {action} este tag: lo usa {', '.join(uses[:5])}."
        )


# Pantallas -----------------------------------------------------------------------------------


def version_out(row: dict[str, Any], with_layout: bool = True) -> dict[str, Any]:
    result = {
        "number": row["number"],
        "state": row["state"],
        "based_on": row["based_on"],
        "created_at": row["created_at"],
        "created_by": row["created_by"],
        "published_at": row["published_at"],
        "published_by": row["published_by"],
        "retired_at": row["retired_at"],
    }
    if with_layout:
        layout = row["layout"]
        result["layout"] = json.loads(layout) if isinstance(layout, str) else layout
    return result


def screen_out(db, row: dict[str, Any]) -> dict[str, Any]:
    versions = [
        dict(v)
        for v in db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? ORDER BY number DESC",
            (row["id"],),
        )
    ]
    draft = next((v for v in versions if v["state"] == "draft"), None)
    published = next((v for v in versions if v["state"] == "published"), None)
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "description": row["description"],
        "row_version": row["row_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "draft": version_out(draft) if draft else None,
        "published": version_out(published) if published else None,
        "versions": [version_out(v, with_layout=False) for v in versions],
    }


def _screen(db, screen_id: str) -> dict[str, Any]:
    row = db.execute("SELECT * FROM hmi_screen WHERE id = ?", (screen_id,)).fetchone()
    if row is None:
        raise NotFound()
    return dict(row)


def _layout_errors(db, layout: Any) -> dict[str, list[str]]:
    if isinstance(layout, dict) and len(json.dumps(layout)) > screens.MAX_LAYOUT_BYTES:
        return {"layout": [f"El layout supera {screens.MAX_LAYOUT_BYTES // 1000} KB."]}
    return screens.validate_layout(layout, _tag_types(db))


def _bump(db, ctx: Ctx, screen_id: str) -> None:
    db.execute(
        "UPDATE hmi_screen SET row_version = row_version + 1, updated_at = ? WHERE id = ?",
        (iso(ctx.now), screen_id),
    )


def list_screens(ctx: Ctx, query: str | None) -> list[dict[str, Any]]:
    with ctx.store.tx() as db:
        where, args = "1 = 1", []
        if query:
            where = "(code LIKE ? OR name LIKE ?)"
            args = [f"%{query}%"] * 2
        rows = [
            dict(r)
            for r in db.execute(
                f"SELECT * FROM hmi_screen WHERE {where} ORDER BY code COLLATE NOCASE", args
            )
        ]
        result = []
        for row in rows:
            out = screen_out(db, row)
            out.pop("versions")
            for key in ("draft", "published"):
                if out[key]:
                    widgets = out[key]["layout"].get("widgets", [])
                    out[key] = {**out[key], "widgets": len(widgets)}
                    out[key].pop("layout")
            result.append(out)
        return result


def get_screen(ctx: Ctx, screen_id: str) -> dict[str, Any]:
    with ctx.store.tx() as db:
        return screen_out(db, _screen(db, screen_id))


def create_screen(ctx: Ctx, data: dict[str, Any], layout: dict | None = None) -> dict:
    errors: dict[str, list[str]] = {}
    _check_code(data.get("code", ""), errors)
    _check_name(data.get("name", ""), errors)
    if errors:
        raise Invalid(errors)
    with ctx.store.tx() as db:
        if db.execute(
            "SELECT 1 FROM hmi_screen WHERE lower(code) = lower(?)", (data["code"],)
        ).fetchone():
            raise Conflict("code_taken", "Ya existe una pantalla con ese código.")
        screen_id = new_id()
        stamp = iso(ctx.now)
        db.execute(
            "INSERT INTO hmi_screen (id, code, name, description, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (screen_id, data["code"], data["name"].strip(), data.get("description"), stamp, stamp),
        )
        db.execute(
            "INSERT INTO hmi_screen_version (id, screen_id, number, state, layout, created_at, "
            "created_by) VALUES (?, ?, 1, 'draft', ?, ?, ?)",
            (new_id(), screen_id, json.dumps(layout or screens.empty_layout()), stamp, ctx.actor),
        )
        out = screen_out(db, _screen(db, screen_id))
        ctx.audit(db, "screen.created", "screen", screen_id, after={"code": data["code"]})
        ctx.event(db, "screen", "created", data["code"])
    return out


def update_screen(ctx: Ctx, screen_id: str, data: dict[str, Any], version: int) -> dict:
    errors: dict[str, list[str]] = {}
    if "name" in data:
        _check_name(data["name"], errors)
    if errors:
        raise Invalid(errors)
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        name = data.get("name", row["name"]).strip()
        description = data.get("description", row["description"])
        db.execute(
            "UPDATE hmi_screen SET name = ?, description = ? WHERE id = ?",
            (name, description, screen_id),
        )
        _bump(db, ctx, screen_id)
        ctx.audit(
            db,
            "screen.updated",
            "screen",
            screen_id,
            before={"name": row["name"], "description": row["description"]},
            after={"name": name, "description": description},
        )
        return screen_out(db, _screen(db, screen_id))


def save_draft(ctx: Ctx, screen_id: str, layout: Any, version: int) -> dict:
    """Guarda el borrador. Un layout inválido se rechaza: el borrador siempre es válido."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        draft = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND state = 'draft'",
            (screen_id,),
        ).fetchone()
        if draft is None:
            raise Conflict(
                "no_draft", "La pantalla no tiene borrador. Crea uno desde la versión publicada."
            )
        errors = _layout_errors(db, layout)
        if errors:
            raise Invalid(errors)
        db.execute(
            "UPDATE hmi_screen_version SET layout = ? WHERE id = ?",
            (json.dumps(layout), draft["id"]),
        )
        _bump(db, ctx, screen_id)
        ctx.audit(
            db,
            "screen.draft_saved",
            "screen",
            screen_id,
            after={"version": draft["number"], "widgets": len(layout["widgets"])},
        )
        return screen_out(db, _screen(db, screen_id))


def validate_screen_layout(ctx: Ctx, layout: Any) -> dict[str, Any]:
    with ctx.store.tx() as db:
        errors = _layout_errors(db, layout)
    return {"valid": not errors, "errors": errors}


def _next_number(db, screen_id: str) -> int:
    return (
        db.execute(
            "SELECT coalesce(max(number), 0) FROM hmi_screen_version WHERE screen_id = ?",
            (screen_id,),
        ).fetchone()[0]
        + 1
    )


def new_draft(ctx: Ctx, screen_id: str, version: int) -> dict:
    """Crea un borrador a partir de la versión publicada (la publicada no se toca)."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        if db.execute(
            "SELECT 1 FROM hmi_screen_version WHERE screen_id = ? AND state = 'draft'",
            (screen_id,),
        ).fetchone():
            raise Conflict("draft_exists", "La pantalla ya tiene un borrador.")
        published = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND state = 'published'",
            (screen_id,),
        ).fetchone()
        layout = published["layout"] if published else json.dumps(screens.empty_layout())
        number = _next_number(db, screen_id)
        db.execute(
            "INSERT INTO hmi_screen_version (id, screen_id, number, state, layout, based_on, "
            "created_at, created_by) VALUES (?, ?, ?, 'draft', ?, ?, ?, ?)",
            (
                new_id(),
                screen_id,
                number,
                layout,
                published["number"] if published else None,
                iso(ctx.now),
                ctx.actor,
            ),
        )
        _bump(db, ctx, screen_id)
        ctx.audit(db, "screen.draft_created", "screen", screen_id, after={"version": number})
        return screen_out(db, _screen(db, screen_id))


def discard_draft(ctx: Ctx, screen_id: str, version: int) -> dict:
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        draft = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND state = 'draft'",
            (screen_id,),
        ).fetchone()
        if draft is None:
            raise Conflict("no_draft", "La pantalla no tiene borrador.")
        if not db.execute(
            "SELECT 1 FROM hmi_screen_version WHERE screen_id = ? AND state <> 'draft'",
            (screen_id,),
        ).fetchone():
            raise Conflict(
                "only_version", "Es la única versión de la pantalla: elimina la pantalla."
            )
        db.execute("DELETE FROM hmi_screen_version WHERE id = ?", (draft["id"],))
        _bump(db, ctx, screen_id)
        ctx.audit(
            db, "screen.draft_discarded", "screen", screen_id, before={"version": draft["number"]}
        )
        return screen_out(db, _screen(db, screen_id))


def _retire_published(db, ctx: Ctx, screen_id: str) -> int | None:
    """Retira la versión publicada, si hay. Devuelve su número."""
    stamp = iso(ctx.now)
    current = db.execute(
        "SELECT number FROM hmi_screen_version WHERE screen_id = ? AND state = 'published'",
        (screen_id,),
    ).fetchone()
    if current is not None:
        db.execute(
            "UPDATE hmi_screen_version SET state = 'retired', retired_at = ? "
            "WHERE screen_id = ? AND state = 'published'",
            (stamp, screen_id),
        )
    return current[0] if current else None


def publish(ctx: Ctx, screen_id: str, version: int) -> dict:
    """El borrador pasa a publicada; la publicada anterior queda retirada."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        draft = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND state = 'draft'",
            (screen_id,),
        ).fetchone()
        if draft is None:
            raise Conflict("no_draft", "No hay un borrador para publicar.")
        layout = json.loads(draft["layout"])
        errors = _layout_errors(db, layout)
        if errors:
            # Un tag pudo cambiar después de guardar el borrador.
            raise Invalid(errors)
        if not layout["widgets"]:
            raise Invalid({"layout": ["Agrega al menos un widget antes de publicar."]})
        previous = _retire_published(db, ctx, screen_id)
        db.execute(
            "UPDATE hmi_screen_version SET state = 'published', published_at = ?, "
            "published_by = ? WHERE id = ?",
            (iso(ctx.now), ctx.actor, draft["id"]),
        )
        _bump(db, ctx, screen_id)
        ctx.audit(
            db,
            "screen.published",
            "screen",
            screen_id,
            before={"published": previous},
            after={"published": draft["number"]},
        )
        ctx.event(db, "screen", "published", row["code"])
        return screen_out(db, _screen(db, screen_id))


def rollback(ctx: Ctx, screen_id: str, target: int, version: int) -> dict:
    """Publica una copia de una versión anterior como versión nueva (decisión 5)."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        source = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND number = ?",
            (screen_id, target),
        ).fetchone()
        if source is None or source["state"] == "draft":
            raise Invalid({"version": ["Elige una versión publicada o retirada."]})
        if source["state"] == "published":
            raise Conflict("already_published", "Esa versión ya es la publicada.")
        layout = json.loads(source["layout"])
        errors = _layout_errors(db, layout)
        if errors:
            raise Invalid({"version": ["Esa versión usa tags que ya no existen o cambiaron."]})
        previous = _retire_published(db, ctx, screen_id)
        number = _next_number(db, screen_id)
        stamp = iso(ctx.now)
        db.execute(
            "INSERT INTO hmi_screen_version (id, screen_id, number, state, layout, based_on, "
            "created_at, created_by, published_at, published_by) "
            "VALUES (?, ?, ?, 'published', ?, ?, ?, ?, ?, ?)",
            (
                new_id(),
                screen_id,
                number,
                source["layout"],
                target,
                stamp,
                ctx.actor,
                stamp,
                ctx.actor,
            ),
        )
        _bump(db, ctx, screen_id)
        ctx.audit(
            db,
            "screen.rolled_back",
            "screen",
            screen_id,
            before={"published": previous},
            after={"published": number, "copy_of": target},
        )
        ctx.event(db, "screen", "rolled_back", row["code"])
        return screen_out(db, _screen(db, screen_id))


def retire(ctx: Ctx, screen_id: str, version: int) -> dict:
    """Retira la versión publicada: la pantalla deja de estar disponible en modo operador."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        previous = _retire_published(db, ctx, screen_id)
        if previous is None:
            raise Conflict("not_published", "La pantalla no tiene una versión publicada.")
        _bump(db, ctx, screen_id)
        ctx.audit(db, "screen.retired", "screen", screen_id, before={"published": previous})
        ctx.event(db, "screen", "retired", row["code"])
        return screen_out(db, _screen(db, screen_id))


def clone_screen(ctx: Ctx, screen_id: str, data: dict[str, Any]) -> dict:
    with ctx.store.tx() as db:
        _screen(db, screen_id)
        source = db.execute(
            "SELECT layout FROM hmi_screen_version WHERE screen_id = ? "
            "ORDER BY CASE state WHEN 'draft' THEN 0 WHEN 'published' THEN 1 ELSE 2 END, "
            "number DESC LIMIT 1",
            (screen_id,),
        ).fetchone()
    return create_screen(ctx, data, json.loads(source["layout"]))


def delete_screen(ctx: Ctx, screen_id: str, version: int) -> None:
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        _expect_version(row, version)
        if db.execute(
            "SELECT 1 FROM hmi_screen_version WHERE screen_id = ? AND state <> 'draft'",
            (screen_id,),
        ).fetchone():
            raise Conflict(
                "screen_published",
                "Una pantalla que ya se publicó no se borra: retírala para guardar su historial.",
            )
        db.execute("DELETE FROM hmi_screen WHERE id = ?", (screen_id,))
        ctx.audit(db, "screen.deleted", "screen", screen_id, before={"code": row["code"]})
        ctx.event(db, "screen", "deleted", row["code"])


def published_screen(ctx: Ctx, screen_id: str) -> dict:
    """Lo que ve el modo operador: solo la versión publicada."""
    with ctx.store.tx() as db:
        row = _screen(db, screen_id)
        published = db.execute(
            "SELECT * FROM hmi_screen_version WHERE screen_id = ? AND state = 'published'",
            (screen_id,),
        ).fetchone()
        if published is None:
            raise Conflict("not_published", "Esta pantalla todavía no tiene versión publicada.")
        return {
            "id": row["id"],
            "code": row["code"],
            "name": row["name"],
            "version": version_out(dict(published)),
        }


# Reglas de alarma ----------------------------------------------------------------------------

RULE_FIELDS = (
    "tag_id",
    "kind",
    "threshold",
    "hysteresis",
    "delay_s",
    "severity",
    "message",
    "enabled",
)


def rule_out(row: dict[str, Any], tag_code: str | None = None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "code": row["code"],
        "tag_id": row["tag_id"],
        "tag_code": tag_code if tag_code is not None else row.get("tag_code"),
        "kind": row["kind"],
        "threshold": row["threshold"],
        "hysteresis": row["hysteresis"],
        "delay_s": row["delay_s"],
        "severity": row["severity"],
        "message": row["message"],
        "enabled": bool(row["enabled"]),
        "row_version": row["row_version"],
        "updated_at": row["updated_at"],
    }


def _dec_text(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return format(number.normalize(), "f")


def _validate_rule(db, data: dict[str, Any]) -> tuple[dict[str, list[str]], dict[str, Any]]:
    errors: dict[str, list[str]] = {}
    clean = dict(data)
    tag = db.execute(
        "SELECT id, code, data_type FROM tag WHERE id = ?", (data.get("tag_id"),)
    ).fetchone()
    if tag is None:
        errors["tag_id"] = ["El tag no existe en este nodo."]
    kind = data.get("kind")
    if kind not in KINDS:
        errors["kind"] = ["Usa high, low o digital."]
    elif tag is not None:
        if kind == "digital" and tag["data_type"] != "bool":
            errors["kind"] = ["Una alarma digital usa un tag sí/no."]
        if kind != "digital" and tag["data_type"] not in ("int", "float"):
            errors["kind"] = ["Una alarma alta o baja usa un tag numérico."]
    if kind == "digital":
        threshold = data.get("threshold")
        if threshold in (True, "true"):
            clean["threshold"] = "true"
        elif threshold in (False, "false"):
            clean["threshold"] = "false"
        else:
            errors["threshold"] = ["En una alarma digital el valor es true o false."]
        if _dec_text(data.get("hysteresis", 0)) not in ("0", None):
            errors["hysteresis"] = ["Una alarma digital no usa histéresis."]
        clean["hysteresis"] = "0"
    elif kind in ("high", "low"):
        threshold = _dec_text(data.get("threshold"))
        if threshold is None:
            errors["threshold"] = ["Escribe un umbral numérico."]
        clean["threshold"] = threshold
        hysteresis = _dec_text(data.get("hysteresis", 0))
        if hysteresis is None or Decimal(hysteresis) < 0:
            errors["hysteresis"] = ["La histéresis es un número mayor o igual a 0."]
        clean["hysteresis"] = hysteresis or "0"
    delay = data.get("delay_s", 0)
    if not isinstance(delay, int) or isinstance(delay, bool) or not 0 <= delay <= 3600:
        errors["delay_s"] = ["El retardo va de 0 a 3.600 segundos."]
    if data.get("severity") not in SEVERITIES:
        errors["severity"] = ["Usa critical, high, medium o low."]
    message = (data.get("message") or "").strip()
    if not 1 <= len(message) <= 200:
        errors["message"] = ["El mensaje tiene de 1 a 200 caracteres."]
    clean["message"] = message
    clean["tag_code"] = tag["code"] if tag is not None else None
    return errors, clean


def list_rules(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.store.query(
        "SELECT r.*, t.code AS tag_code FROM alarm_rule r JOIN tag t ON t.id = r.tag_id "
        "ORDER BY r.code COLLATE NOCASE"
    )
    return [rule_out(row) for row in rows]


def _rule(db, rule_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT r.*, t.code AS tag_code FROM alarm_rule r JOIN tag t ON t.id = r.tag_id "
        "WHERE r.id = ?",
        (rule_id,),
    ).fetchone()
    if row is None:
        raise NotFound()
    return dict(row)


def get_rule(ctx: Ctx, rule_id: str) -> dict[str, Any]:
    with ctx.store.tx() as db:
        return rule_out(_rule(db, rule_id))


def _flush_pending(db, ctx: Ctx) -> None:
    """Guarda los eventos de alarma aún en memoria antes de escribir uno nuevo (orden)."""
    pending = ctx.runtime.alarms.drain()
    if pending:
        ctx.store.insert_alarm_events(db, pending)


def create_rule(ctx: Ctx, data: dict[str, Any]) -> dict:
    errors: dict[str, list[str]] = {}
    _check_code(data.get("code", ""), errors)
    with ctx.store.tx() as db:
        more, clean = _validate_rule(db, data)
        errors |= more
        if errors:
            raise Invalid(errors)
        if db.execute(
            "SELECT 1 FROM alarm_rule WHERE lower(code) = lower(?)", (data["code"],)
        ).fetchone():
            raise Conflict("code_taken", "Ya existe una regla con ese código.")
        if db.execute("SELECT count(*) FROM alarm_rule").fetchone()[0] >= MAX_RULES:
            raise Conflict("rule_limit", f"El nodo admite hasta {MAX_RULES} reglas de alarma.")
        rule_id = new_id()
        stamp = iso(ctx.now)
        db.execute(
            "INSERT INTO alarm_rule (id, code, tag_id, kind, threshold, hysteresis, delay_s, "
            "severity, message, enabled, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rule_id,
                data["code"],
                clean["tag_id"],
                clean["kind"],
                clean["threshold"],
                clean["hysteresis"],
                clean.get("delay_s", 0),
                clean["severity"],
                clean["message"],
                1 if data.get("enabled", True) else 0,
                stamp,
                stamp,
            ),
        )
        out = rule_out(_rule(db, rule_id))
        ctx.audit(db, "alarm_rule.created", "alarm_rule", rule_id, after=out)
        ctx.event(db, "alarm_rule", "created", data["code"])
    ctx.runtime.reload_alarms()
    return out


def _end_alarm(db, ctx: Ctx, rule_id: str) -> None:
    """Al deshabilitar, borrar o cambiar una regla con alarma viva queda un evento ``disabled``."""
    state = ctx.runtime.alarms.states.get(rule_id)
    if state is None or state.state == "normal":
        return
    _flush_pending(db, ctx)
    rule = state.rule
    ctx.store.insert_alarm_events(
        db,
        [
            (
                rule.id,
                rule.code,
                state.tag_code,
                "disabled",
                "normal",
                rule.severity,
                rule.message,
                json.dumps(state.value) if state.value is not None else None,
                ctx.actor,
                None,
                iso(ctx.now),
            )
        ],
    )
    state.state = "normal"
    ctx.runtime.alarms.states.pop(rule_id, None)


def update_rule(ctx: Ctx, rule_id: str, data: dict[str, Any], version: int) -> dict:
    with ctx.store.tx() as db:
        row = _rule(db, rule_id)
        _expect_version(row, version)
        merged = {key: row[key] for key in RULE_FIELDS} | {
            key: value for key, value in data.items() if key in RULE_FIELDS
        }
        merged["enabled"] = bool(merged["enabled"])
        errors, clean = _validate_rule(db, merged)
        if errors:
            raise Invalid(errors)
        before = rule_out(row)
        _end_alarm(db, ctx, rule_id)
        db.execute(
            "UPDATE alarm_rule SET tag_id = ?, kind = ?, threshold = ?, hysteresis = ?, "
            "delay_s = ?, severity = ?, message = ?, enabled = ?, "
            "row_version = row_version + 1, updated_at = ? WHERE id = ?",
            (
                clean["tag_id"],
                clean["kind"],
                clean["threshold"],
                clean["hysteresis"],
                clean["delay_s"],
                clean["severity"],
                clean["message"],
                1 if clean["enabled"] else 0,
                iso(ctx.now),
                rule_id,
            ),
        )
        out = rule_out(_rule(db, rule_id))
        ctx.audit(db, "alarm_rule.updated", "alarm_rule", rule_id, before=before, after=out)
        ctx.event(db, "alarm_rule", "updated", row["code"])
    ctx.runtime.reload_alarms()
    return out


def delete_rule(ctx: Ctx, rule_id: str) -> None:
    with ctx.store.tx() as db:
        row = _rule(db, rule_id)
        _end_alarm(db, ctx, rule_id)
        db.execute("DELETE FROM alarm_rule WHERE id = ?", (rule_id,))
        ctx.audit(db, "alarm_rule.deleted", "alarm_rule", rule_id, before=rule_out(row))
        ctx.event(db, "alarm_rule", "deleted", row["code"])
    ctx.runtime.reload_alarms()


def active_alarms(ctx: Ctx) -> dict[str, Any]:
    engine = ctx.runtime.alarms
    return {"summary": engine.summary(), "results": engine.snapshot()}


def acknowledge(ctx: Ctx, rule_id: str, comment: str) -> dict:
    comment = (comment or "").strip()
    if not 3 <= len(comment) <= MAX_COMMENT:
        raise Invalid({"comment": [f"Escribe un comentario de 3 a {MAX_COMMENT} caracteres."]})
    engine = ctx.runtime.alarms
    with ctx.store.tx() as db:
        _rule(db, rule_id)
        state = engine.states.get(rule_id)
        if state is None or not state.unacknowledged:
            raise Conflict("nothing_to_acknowledge", "Esta alarma no está pendiente de reconocer.")
        _flush_pending(db, ctx)
        event = engine.acknowledge(rule_id, ctx.actor, comment)
        ctx.store.insert_alarm_events(db, [event])
        ctx.audit(
            db,
            "alarm.acknowledged",
            "alarm_rule",
            rule_id,
            after={"state": state.state, "comment": comment},
        )
    return state_out(state)


def alarm_history(
    ctx: Ctx, filters: dict[str, Any], page: int, size: int
) -> tuple[int, list[dict[str, Any]]]:
    where, args = ["1 = 1"], []
    if filters.get("rule"):
        where.append("rule_id = ?")
        args.append(filters["rule"])
    if filters.get("kind"):
        where.append("kind = ?")
        args.append(filters["kind"])
    if filters.get("severity"):
        where.append("severity = ?")
        args.append(filters["severity"])
    if filters.get("from"):
        where.append("at >= ?")
        args.append(iso(filters["from"]))
    if filters.get("to"):
        where.append("at <= ?")
        args.append(iso(filters["to"]))
    clause = " AND ".join(where)
    count = ctx.store.scalar(f"SELECT count(*) FROM alarm_event WHERE {clause}", args)
    rows = ctx.store.query(
        f"SELECT * FROM alarm_event WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*args, size, (page - 1) * size],
    )
    for row in rows:
        row["value"] = json.loads(row["value"]) if row["value"] is not None else None
    return count, rows


# Tendencias ----------------------------------------------------------------------------------


def trends(
    ctx: Ctx, tag_ids: list[str], start: datetime, end: datetime, resolution: int | None
) -> dict[str, Any]:
    """Serie por tag reducida a tramos con mínimo, máximo, promedio y último (decisión 8).

    Las muestras se guardan solo cuando el valor cambia más que la banda muerta, así que el
    valor vigente al inicio del rango es la última muestra anterior (``initial``).
    """
    span = (end - start).total_seconds()
    bucket = max(resolution or 0, math.ceil(span / TREND_MAX_POINTS), 1)
    start_text, end_text = iso(start), iso(end)
    series = []
    with ctx.store.tx() as db:
        for tag_id in tag_ids:
            tag = db.execute(
                "SELECT t.code, t.name, t.unit, t.data_type, k.key FROM tag t "
                "LEFT JOIN sample_key k ON k.tag_id = t.id WHERE t.id = ?",
                (tag_id,),
            ).fetchone()
            points: list[dict[str, Any]] = []
            initial = None
            if tag["key"] is not None:
                before = db.execute(
                    "SELECT value, quality FROM tag_sample WHERE tag_key = ? AND source_ts < ? "
                    "ORDER BY source_ts DESC LIMIT 1",
                    (tag["key"], start_text),
                ).fetchone()
                if before is not None and before["value"] is not None:
                    initial = {"value": json.loads(before["value"]), "quality": before["quality"]}
                rows = db.execute(
                    # julianday tiene error de coma flotante: 1 ms de margen evita que una muestra
                    # justo en el borde caiga en el tramo anterior.
                    "SELECT CAST(((julianday(source_ts) - julianday(?)) * 86400 + 0.001) / ? "
                    "AS INTEGER) "
                    "AS b, min(CAST(value AS REAL)) AS vmin, max(CAST(value AS REAL)) AS vmax, "
                    "avg(CAST(value AS REAL)) AS vavg, count(*) AS n, "
                    "sum(quality NOT IN ('good', 'uncertain')) AS bad, "
                    "max(source_ts) AS last_ts FROM tag_sample "
                    "WHERE tag_key = ? AND source_ts >= ? AND source_ts <= ? "
                    "AND value IS NOT NULL GROUP BY b ORDER BY b",
                    (start_text, bucket, tag["key"], start_text, end_text),
                ).fetchall()
                for row in rows:
                    last = db.execute(
                        "SELECT value FROM tag_sample WHERE tag_key = ? AND source_ts = ? "
                        "ORDER BY id DESC LIMIT 1",
                        (tag["key"], row["last_ts"]),
                    ).fetchone()
                    points.append(
                        {
                            "t": iso(start + timedelta(seconds=row["b"] * bucket)),
                            "min": row["vmin"],
                            "max": row["vmax"],
                            "avg": row["vavg"],
                            "last": json.loads(last["value"]) if last else None,
                            "count": row["n"],
                            "bad": row["bad"],
                        }
                    )
            series.append(
                {
                    "tag_id": tag_id,
                    "tag_code": tag["code"],
                    "tag_name": tag["name"],
                    "unit": tag["unit"],
                    "data_type": tag["data_type"],
                    "initial": initial,
                    "points": points,
                }
            )
    return {
        "from": start_text,
        "to": end_text,
        "bucket_s": bucket,
        "max_points": TREND_MAX_POINTS,
        "series": series,
    }


def parse_moment(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def parse_range(
    raw_from: str | None, raw_to: str | None, now: datetime, max_days: int
) -> tuple[datetime, datetime]:
    try:
        end = parse_moment(raw_to) if raw_to else now
        start = parse_moment(raw_from) if raw_from else end - timedelta(hours=1)
    except ValueError as exc:
        raise Invalid({"from": ["Usa fechas ISO 8601."]}) from exc
    if start >= end:
        raise Invalid({"from": ["El inicio debe ser anterior al fin."]})
    if end - start > timedelta(days=max_days):
        raise Invalid({"from": [f"El rango máximo es de {max_days} días (la retención)."]})
    return start, end
