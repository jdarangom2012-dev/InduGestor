"""Pantallas HMI: catálogo de widgets y validación del layout (decisiones 3, 4 y 6 del Sprint 13).

El layout es JSON declarativo sobre una cuadrícula. No admite código: cada widget tiene un tipo
del catálogo, una posición en celdas, propiedades acotadas y enlaces solo a tags existentes de un
tipo compatible.
"""

from __future__ import annotations

import re
from typing import Any

LAYOUT_SCHEMA = 1
COLUMNS = 24
MAX_ROWS = 60
MAX_WIDGETS = 200
MAX_TREND_TAGS = 8
MAX_LAYOUT_BYTES = 256_000

NUMERIC = frozenset({"int", "float"})
BOOL = frozenset({"bool"})
ANY = frozenset({"bool", "int", "float", "string"})
STATE = frozenset({"bool", "int"})

# Tonos del sistema visual aprobado: el layout nunca lleva un color libre.
TONES = ("neutral", "info", "success", "warning", "danger", "accent")
SEVERITIES = ("critical", "high", "medium", "low")
# Biblioteca fija de pictogramas incluida en la consola; no se suben imágenes.
PICTOGRAMS = (
    "mezclador",
    "silo",
    "tolva",
    "banda",
    "molino",
    "caldera",
    "ventilador",
    "bascula",
    "intercambiador",
    "filtro",
    "tuberia",
    "planta",
)
WIDGET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _text(max_len: int, required: bool = False) -> dict[str, Any]:
    return {"kind": "text", "max": max_len, "required": required}


def _choice(options: tuple[str, ...], default: str) -> dict[str, Any]:
    return {"kind": "choice", "options": list(options), "default": default}


def _number(minimum: float, maximum: float, default: float | None = None) -> dict[str, Any]:
    return {"kind": "number", "min": minimum, "max": maximum, "default": default}


LABEL = _text(60)

# Catálogo: enlaces (nombre -> tipos aceptados, obligatorio, máximo de tags), propiedades y
# tamaño mínimo en celdas. La consola lo lee de GET /widget-types para armar el editor.
WIDGETS: dict[str, dict[str, Any]] = {
    "text": {
        "label": "Texto",
        "bindings": {},
        "props": {
            "text": _text(200, required=True),
            "size": _choice(("sm", "md", "lg", "xl"), "md"),
            "align": _choice(("start", "center", "end"), "start"),
        },
        "min": (2, 1),
    },
    "value": {
        "label": "Valor",
        "bindings": {"tag": {"types": ANY, "required": True}},
        "props": {"label": LABEL, "decimals": _number(0, 6, 1)},
        "min": (3, 2),
    },
    "indicator": {
        "label": "Indicador",
        "bindings": {"tag": {"types": BOOL, "required": True}},
        "props": {
            "label": LABEL,
            "on_text": _text(30),
            "off_text": _text(30),
            "on_tone": _choice(TONES, "success"),
            "off_tone": _choice(TONES, "neutral"),
        },
        "min": (3, 2),
    },
    "state": {
        "label": "Estado",
        "bindings": {"tag": {"types": STATE, "required": True}},
        "props": {
            "label": LABEL,
            "states": {"kind": "states", "max": 16},
            "default_text": _text(30),
        },
        "min": (3, 2),
    },
    "bar": {
        "label": "Barra",
        "bindings": {"tag": {"types": NUMERIC, "required": True}},
        "props": {
            "label": LABEL,
            "min": _number(-1e12, 1e12, 0),
            "max": _number(-1e12, 1e12, 100),
            "orientation": _choice(("horizontal", "vertical"), "horizontal"),
        },
        "min": (3, 2),
    },
    "tank": {
        "label": "Tanque",
        "bindings": {"level": {"types": NUMERIC, "required": True}},
        "props": {"label": LABEL, "min": _number(-1e12, 1e12, 0), "max": _number(-1e12, 1e12, 100)},
        "min": (3, 4),
    },
    "motor": {
        "label": "Motor",
        "bindings": {
            "running": {"types": BOOL, "required": True},
            "fault": {"types": BOOL, "required": False},
        },
        "props": {"label": LABEL},
        "min": (3, 3),
    },
    "pump": {
        "label": "Bomba",
        "bindings": {
            "running": {"types": BOOL, "required": True},
            "fault": {"types": BOOL, "required": False},
        },
        "props": {"label": LABEL},
        "min": (3, 3),
    },
    "valve": {
        "label": "Válvula",
        "bindings": {
            "open": {"types": BOOL, "required": True},
            "fault": {"types": BOOL, "required": False},
        },
        "props": {"label": LABEL},
        "min": (3, 3),
    },
    "image": {
        "label": "Imagen",
        "bindings": {},
        "props": {"pictogram": _choice(PICTOGRAMS, "planta"), "label": LABEL},
        "min": (2, 2),
    },
    "trend": {
        "label": "Tendencia",
        "bindings": {
            "tags": {"types": NUMERIC, "required": True, "multiple": MAX_TREND_TAGS},
        },
        "props": {"label": LABEL, "window_minutes": _number(1, 1440, 10)},
        "min": (6, 4),
    },
    "alarm": {
        "label": "Alarmas",
        "bindings": {"tags": {"types": ANY, "required": False, "multiple": 50}},
        "props": {"label": LABEL, "min_severity": _choice(SEVERITIES, "low")},
        "min": (6, 3),
    },
    # Sprint 14: widgets de escritura. Solo abren el diálogo de comando; el nodo decide con la
    # política publicada del tag (sin política, el widget queda en solo lectura).
    "setpoint": {
        "label": "Consigna",
        "bindings": {"tag": {"types": NUMERIC, "required": True}},
        "props": {"label": LABEL, "decimals": _number(0, 6, 1)},
        "min": (3, 2),
        "writes": True,
    },
    "button": {
        "label": "Botón",
        "bindings": {"tag": {"types": STATE, "required": True}},
        "props": {
            "label": LABEL,
            "text": _text(30, required=True),
            "action": _choice(("on", "off", "value"), "on"),
            "value": _number(-1e12, 1e12),
        },
        "min": (3, 2),
        "writes": True,
    },
}


def widget_types() -> list[dict[str, Any]]:
    """Catálogo público para la consola: tipos, enlaces, propiedades y tamaño mínimo."""
    result = []
    for name, spec in WIDGETS.items():
        result.append(
            {
                "type": name,
                "label": spec["label"],
                "min_size": {"w": spec["min"][0], "h": spec["min"][1]},
                "bindings": {
                    key: {
                        "types": sorted(binding["types"]),
                        "required": binding["required"],
                        "multiple": binding.get("multiple"),
                    }
                    for key, binding in spec["bindings"].items()
                },
                "props": spec["props"],
                "writes": spec.get("writes", False),
            }
        )
    return result


def empty_layout() -> dict[str, Any]:
    return {"schema": LAYOUT_SCHEMA, "columns": COLUMNS, "rows": 18, "widgets": []}


def bound_tags(layout: dict[str, Any]) -> set[str]:
    """Todos los tags que usa un layout (enlaces y visibilidad)."""
    found: set[str] = set()
    for widget in layout.get("widgets") or []:
        if not isinstance(widget, dict):
            continue
        for value in (widget.get("bindings") or {}).values():
            if isinstance(value, str):
                found.add(value)
            elif isinstance(value, list):
                found.update(v for v in value if isinstance(v, str))
        visibility = widget.get("visibility")
        if isinstance(visibility, dict) and isinstance(visibility.get("tag"), str):
            found.add(visibility["tag"])
    return found


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_prop(name: str, spec: dict[str, Any], value: Any) -> str | None:
    kind = spec["kind"]
    if kind == "text":
        if value is None or value == "":
            return "Es obligatorio." if spec.get("required") else None
        if not isinstance(value, str):
            return "Debe ser texto."
        if len(value) > spec["max"]:
            return f"Máximo {spec['max']} caracteres."
        return None
    if kind == "choice":
        if value is None:
            return None
        return None if value in spec["options"] else f"Usa uno de: {', '.join(spec['options'])}."
    if kind == "number":
        if value is None:
            return None
        if not _is_number(value):
            return "Debe ser un número."
        if not spec["min"] <= value <= spec["max"]:
            return f"Entre {spec['min']:g} y {spec['max']:g}."
        return None
    if kind == "states":
        if value is None:
            return None
        if not isinstance(value, list) or len(value) > spec["max"]:
            return f"Lista de hasta {spec['max']} estados."
        seen = set()
        for item in value:
            if not isinstance(item, dict) or set(item) - {"value", "text", "tone"}:
                return "Cada estado lleva value, text y tone."
            if not isinstance(item.get("value"), int) or isinstance(item.get("value"), bool):
                return "El valor de cada estado es un entero."
            if not isinstance(item.get("text"), str) or not 1 <= len(item["text"]) <= 30:
                return "El texto de cada estado tiene de 1 a 30 caracteres."
            if item.get("tone", "neutral") not in TONES:
                return f"El tono de cada estado es uno de: {', '.join(TONES)}."
            if item["value"] in seen:
                return "Hay valores de estado repetidos."
            seen.add(item["value"])
        return None
    return f"Propiedad {name} desconocida."  # pragma: no cover - catálogo interno


def validate_layout(layout: Any, tags: dict[str, str]) -> dict[str, list[str]]:
    """Errores por ruta (``widgets.3.bindings.tag``); vacío si el layout es válido.

    ``tags`` asocia el id de cada tag existente con su tipo de dato.
    """
    errors: dict[str, list[str]] = {}

    def add(path: str, message: str) -> None:
        errors.setdefault(path, []).append(message)

    if not isinstance(layout, dict):
        return {"layout": ["Debe ser un objeto JSON."]}
    unknown = set(layout) - {"schema", "columns", "rows", "widgets"}
    for key in sorted(unknown):
        add(key, "Campo no admitido.")
    if layout.get("schema") != LAYOUT_SCHEMA:
        add("schema", f"Usa la versión {LAYOUT_SCHEMA} del esquema.")
    if layout.get("columns") != COLUMNS:
        add("columns", f"La cuadrícula tiene {COLUMNS} columnas.")
    rows = layout.get("rows")
    if not isinstance(rows, int) or isinstance(rows, bool) or not 1 <= rows <= MAX_ROWS:
        add("rows", f"Entre 1 y {MAX_ROWS} filas.")
        rows = MAX_ROWS
    widgets = layout.get("widgets")
    if not isinstance(widgets, list):
        add("widgets", "Debe ser una lista.")
        return errors
    if len(widgets) > MAX_WIDGETS:
        add("widgets", f"Máximo {MAX_WIDGETS} widgets por pantalla.")
        return errors
    ids: set[str] = set()
    for index, widget in enumerate(widgets):
        base = f"widgets.{index}"
        if not isinstance(widget, dict):
            add(base, "Cada widget es un objeto.")
            continue
        allowed = {"id", "type", "x", "y", "w", "h", "z", "props", "bindings", "visibility"}
        for key in sorted(set(widget) - allowed):
            add(f"{base}.{key}", "Campo no admitido.")
        widget_id = widget.get("id")
        if not isinstance(widget_id, str) or not WIDGET_ID_RE.match(widget_id):
            add(f"{base}.id", "Identificador de 1 a 40 letras, números, - o _.")
        elif widget_id in ids:
            add(f"{base}.id", "Identificador repetido.")
        else:
            ids.add(widget_id)
        spec = WIDGETS.get(widget.get("type"))
        if spec is None:
            add(f"{base}.type", f"Usa uno de: {', '.join(WIDGETS)}.")
            continue
        # Posición y tamaño en celdas, dentro de la cuadrícula.
        geometry = {key: widget.get(key) for key in ("x", "y", "w", "h")}
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in geometry.values()):
            add(f"{base}.position", "x, y, w y h son enteros.")
        else:
            min_w, min_h = spec["min"]
            if geometry["x"] < 0 or geometry["y"] < 0:
                add(f"{base}.position", "La posición empieza en 0.")
            if geometry["w"] < min_w or geometry["h"] < min_h:
                add(f"{base}.size", f"Tamaño mínimo {min_w}×{min_h} celdas.")
            if geometry["x"] + geometry["w"] > COLUMNS:
                add(f"{base}.position", f"Se sale de las {COLUMNS} columnas.")
            if geometry["y"] + geometry["h"] > rows:
                add(f"{base}.position", f"Se sale de las {rows} filas.")
        z = widget.get("z", 0)
        if not isinstance(z, int) or isinstance(z, bool) or not 0 <= z <= 99:
            add(f"{base}.z", "La capa va de 0 a 99.")
        # Propiedades acotadas por el catálogo.
        props = widget.get("props") or {}
        if not isinstance(props, dict):
            add(f"{base}.props", "Debe ser un objeto.")
            props = {}
        for key in sorted(set(props) - set(spec["props"])):
            add(f"{base}.props.{key}", "Propiedad no admitida.")
        for key, prop_spec in spec["props"].items():
            message = _check_prop(key, prop_spec, props.get(key))
            if message:
                add(f"{base}.props.{key}", message)
        if (
            widget.get("type") == "button"
            and props.get("action") == "value"
            and not _is_number(props.get("value"))
        ):
            add(f"{base}.props.value", "Indica el valor que envía el botón.")
        if (
            "min" in spec["props"]
            and _is_number(props.get("min"))
            and _is_number(props.get("max"))
            and props["min"] >= props["max"]
        ):
            add(f"{base}.props.max", "El máximo debe ser mayor que el mínimo.")
        # Enlaces: solo tags existentes y de tipo compatible.
        bindings = widget.get("bindings") or {}
        if not isinstance(bindings, dict):
            add(f"{base}.bindings", "Debe ser un objeto.")
            bindings = {}
        for key in sorted(set(bindings) - set(spec["bindings"])):
            add(f"{base}.bindings.{key}", "Enlace no admitido para este widget.")
        for key, binding in spec["bindings"].items():
            path = f"{base}.bindings.{key}"
            value = bindings.get(key)
            multiple = binding.get("multiple")
            values = value if multiple else ([value] if value is not None else [])
            if multiple and value is not None and not isinstance(value, list):
                add(path, "Debe ser una lista de tags.")
                continue
            if not values:
                if binding["required"]:
                    add(path, "Elige un tag.")
                continue
            if multiple and len(values) > multiple:
                add(path, f"Máximo {multiple} tags.")
            if multiple and len(set(map(str, values))) != len(values):
                add(path, "Hay tags repetidos.")
            for tag_id in values:
                if not isinstance(tag_id, str) or tag_id not in tags:
                    add(path, "El tag no existe en este nodo.")
                elif tags[tag_id] not in binding["types"]:
                    accepted = ", ".join(sorted(binding["types"]))
                    add(path, f"El tag es {tags[tag_id]}; este enlace acepta {accepted}.")
        # Visibilidad limitada: solo un tag sí/no (decisión 6).
        visibility = widget.get("visibility")
        if visibility is not None:
            path = f"{base}.visibility"
            if not isinstance(visibility, dict) or set(visibility) - {"tag", "equals"}:
                add(path, "Usa {tag, equals}.")
            else:
                tag_id = visibility.get("tag")
                if not isinstance(tag_id, str) or tag_id not in tags:
                    add(path, "El tag no existe en este nodo.")
                elif tags[tag_id] != "bool":
                    add(path, "La visibilidad solo depende de un tag sí/no.")
                if not isinstance(visibility.get("equals", True), bool):
                    add(path, "equals es true o false.")
    return errors
