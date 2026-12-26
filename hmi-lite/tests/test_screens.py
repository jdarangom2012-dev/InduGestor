"""Validación del layout: cuadrícula, catálogo, propiedades, enlaces y visibilidad."""

from __future__ import annotations

from indugestor_hmi import screens

TAGS = {"lvl": "float", "run": "bool", "mode": "int", "name": "string"}


def layout(*widgets, rows=18):
    return {"schema": 1, "columns": 24, "rows": rows, "widgets": list(widgets)}


def w(type_, wid="w1", x=0, y=0, width=6, height=4, **extra):
    return {"id": wid, "type": type_, "x": x, "y": y, "w": width, "h": height, **extra}


def test_catalogo_tiene_los_14_widgets_y_solo_consigna_y_boton_escriben():
    names = [item["type"] for item in screens.widget_types()]
    assert names == [
        "text",
        "value",
        "indicator",
        "state",
        "bar",
        "tank",
        "motor",
        "pump",
        "valve",
        "image",
        "trend",
        "alarm",
        "setpoint",
        "button",
    ]
    writers = {item["type"] for item in screens.widget_types() if item["writes"]}
    assert writers == {"setpoint", "button"}


def test_layout_valido_con_todos_los_widgets():
    valid = layout(
        w("text", "a", props={"text": "Línea 1", "size": "lg"}),
        w("value", "b", x=6, bindings={"tag": "name"}),
        w("indicator", "c", x=12, bindings={"tag": "run"}, props={"on_tone": "danger"}),
        w(
            "state",
            "d",
            x=18,
            bindings={"tag": "mode"},
            props={"states": [{"value": 1, "text": "Auto", "tone": "success"}]},
        ),
        w("bar", "e", y=4, bindings={"tag": "lvl"}, props={"min": 0, "max": 10}),
        w("tank", "f", x=6, y=4, bindings={"level": "lvl"}),
        w("motor", "g", x=12, y=4, bindings={"running": "run", "fault": "run"}),
        w("pump", "h", x=18, y=4, bindings={"running": "run"}),
        w("valve", "i", y=8, bindings={"open": "run"}, visibility={"tag": "run", "equals": True}),
        w("image", "j", x=6, y=8, props={"pictogram": "silo"}),
        w("trend", "k", x=12, y=8, width=12, bindings={"tags": ["lvl", "mode"]}),
        w("alarm", "l", y=12, width=12, props={"min_severity": "high"}),
    )
    assert screens.validate_layout(valid, TAGS) == {}
    assert screens.bound_tags(valid) == {"lvl", "run", "mode", "name"}


def test_rechaza_tipos_incompatibles_tags_inexistentes_y_codigo():
    bad = layout(
        w("indicator", "a", bindings={"tag": "lvl"}),
        w("tank", "b", x=6, bindings={"level": "nope"}),
        w("trend", "c", x=12, width=12, bindings={"tags": ["lvl"] * 2}),
        w("text", "d", y=4, props={"text": "x", "script": "alert(1)"}),
        w("image", "e", y=8, props={"pictogram": "https://x/y.png"}),
        w("indicator", "f", x=6, y=8, bindings={"tag": "run"}, visibility={"tag": "lvl"}),
        w("bar", "g", x=12, y=8, bindings={"tag": "lvl"}, props={"min": 10, "max": 1}),
        w("value", "h", x=18, y=8, bindings={"tag": "run"}, props={"color": "#ff0000"}),
    )
    errors = screens.validate_layout(bad, TAGS)
    assert "acepta bool" in errors["widgets.0.bindings.tag"][0]
    assert errors["widgets.1.bindings.level"] == ["El tag no existe en este nodo."]
    assert errors["widgets.2.bindings.tags"] == ["Hay tags repetidos."]
    assert errors["widgets.3.props.script"] == ["Propiedad no admitida."]
    assert "widgets.4.props.pictogram" in errors
    assert "sí/no" in errors["widgets.5.visibility"][0]
    assert "widgets.6.props.max" in errors
    assert errors["widgets.7.props.color"] == ["Propiedad no admitida."]


def test_cuadricula_tamano_y_limites():
    errors = screens.validate_layout(
        layout(
            w("text", "a", x=20, width=6, props={"text": "x"}),
            w("tank", "a", y=16, width=1, height=4, bindings={"level": "lvl"}),
            w("text", "c", z=200, props={"text": "x"}),
            rows=18,
        ),
        TAGS,
    )
    assert "24 columnas" in errors["widgets.0.position"][0]
    assert errors["widgets.1.id"] == ["Identificador repetido."]
    assert "Tamaño mínimo" in errors["widgets.1.size"][0]
    assert "18 filas" in errors["widgets.1.position"][0]
    assert errors["widgets.2.z"] == ["La capa va de 0 a 99."]
    many = layout(*[w("text", f"w{i}", props={"text": "x"}) for i in range(201)])
    assert "200 widgets" in screens.validate_layout(many, TAGS)["widgets"][0]
    assert "schema" in screens.validate_layout({"schema": 2, "columns": 12}, TAGS)
    assert screens.validate_layout([], TAGS) == {"layout": ["Debe ser un objeto JSON."]}


def test_consigna_y_boton_validan_tag_y_valor():
    good = layout(
        w("setpoint", "a", bindings={"tag": "lvl"}, props={"label": "Consigna"}),
        w("button", "b", x=6, bindings={"tag": "run"}, props={"text": "Arrancar", "action": "on"}),
        w(
            "button",
            "c",
            x=12,
            bindings={"tag": "mode"},
            props={"text": "Auto", "action": "value", "value": 2},
        ),
    )
    assert screens.validate_layout(good, TAGS) == {}
    bad = layout(
        w("setpoint", "a", bindings={"tag": "run"}),
        w("button", "b", x=6, bindings={"tag": "run"}, props={"action": "value"}),
    )
    errors = screens.validate_layout(bad, TAGS)
    assert "widgets.0.bindings.tag" in errors
    assert "widgets.1.props.text" in errors and "widgets.1.props.value" in errors
