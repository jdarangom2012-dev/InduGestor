"""Esquema de la definición de un perfil de importación (versión 1) y su validación.

Un perfil es **declarativo**: no ejecuta código, SQL, plantillas ni expresiones libres, y no
accede a red ni a disco. La validación es estricta: una clave desconocida es un error, igual
que una transformación o validación fuera de la lista cerrada. Ningún límite del perfil puede
superar los topes globales (``settings.ORDER_IMPORT_*``).

Estructura (``schema`` = 1)::

    {
      "schema": 1,
      "format": "txt_delimited" | "txt_fixed" | "csv" | "json" | "xml",
      "layout": "single" | "header_detail",
      "read": {"encoding": "utf-8", "delimiter": ";", "quote": "", "has_header": false,
               "skip_lines": 0},
      "pairing": {"header": "^AORD_(\\d+)\\.txt$", "detail": "^AMAT_(\\d+)\\.txt$"},
      "records": {"type_field": {"column": 1}, "header": "AORD_1", "detail": "AMAT_1"},
      "fields": {"header": {<destino>: <campo>}, "detail": {<destino>: <campo>}},
      "numbers": {"decimal_separator": ".", "thousands_separator": ""},
      "dates": {"format": "%Y-%m-%d %H:%M", "timezone": "America/Bogota"},
      "sum_check": {"enabled": true, "tolerance_percent": "0", "severity": "error"},
      "mode": "atomic" | "partial",
      "duplicate_file": "block" | "allow_with_reason",
      "duplicate_line": "error" | "warning",
      "preview_hours": 24,
      "limits": {"max_file_bytes": ..., "max_rows": ..., "max_field_length": ...,
                 "max_depth": ..., "max_seconds": ...}
    }

Un campo es ``{"source": ..., "transforms": [...], "validations": [...], "lookup": ...}``:

- ``source`` según el formato: ``{"column": n}`` (1 en adelante) o ``{"header": "nombre"}`` en
  TXT delimitado y CSV; ``{"start": n, "length": m}`` en TXT de ancho fijo; ``{"path": "a.b"}``
  en JSON (solo nombres de propiedad separados por punto) y ``{"path": "a/b"}`` o
  ``{"path": "a/@atributo"}`` en XML (solo nombres de elemento, sin funciones ni ejes).
  Con la transformación ``constant`` la fuente puede omitirse.
- ``transforms`` (en orden): ``trim``, ``upper``, ``lower``, ``strip_zeros``,
  ``pad_zeros`` {length}, ``decimal``, ``date`` {format}, ``constant`` {value},
  ``concat`` {sources, separator}, ``substring`` {start, length}.
- ``validations``: ``required``, ``length`` {min, max}, ``pattern`` {regex}, ``range`` {min, max}.
- ``lookup`` (equivalencia): ``alternate_code`` o ``code`` para producto y material;
  ``mapping`` o ``code`` para unidad, planta, línea, receta y ubicación; ``mapping`` para el
  tipo de orden.

Destinos opcionales (Sprint 08): en el encabezado ``erp_batch_code`` (lote del ERP),
``planned_cycles`` (baches del ERP), ``recipe`` (receta que elige la versión que se compara) y
``storage_location`` (destino); en el detalle ``lot`` (lote previsto, no es reserva), ``phase``
y ``storage_location`` (origen). Cada empresa decide en su perfil si los asigna; sin asignar se
ignoran y la importación se comporta como en el Sprint 06.

En ``single`` con TXT o CSV, ``records`` separa cabeceras y detalles por un campo de tipo; sin
``records`` cada fila es un componente que repite los campos de su cabecera (deben coincidir).
En JSON y XML, ``records`` = ``{"header_path": ..., "detail_path": ...}``: en ``single`` la
ruta del detalle es relativa a cada cabecera; en ``header_detail`` cada ruta se aplica a la raíz
de su archivo y la relación es el número externo.
"""

import zoneinfo
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings

from . import safe_regex

SCHEMA_VERSION = 1
FORMATS = ("txt_delimited", "txt_fixed", "csv", "json", "xml")
TEXT_FORMATS = ("txt_delimited", "txt_fixed", "csv")
LAYOUTS = ("single", "header_detail")
ENCODINGS = ("utf-8", "utf-8-sig", "ascii", "latin-1", "cp1252", "utf-16")
HEADER_TARGETS = {
    "external_no": "text",
    "external_type": "text",
    "product": "product",
    "quantity": "decimal",
    "uom": "unit",
    "plant": "plant",
    "line": "line",
    "planned_start": "datetime",
    "planned_end": "datetime",
    "priority": "integer",
    # Sprint 08: destinos opcionales. Sin asignar se ignoran.
    "erp_batch_code": "text",
    "planned_cycles": "integer",
    "recipe": "recipe",
    "storage_location": "storage_location",
}
DETAIL_TARGETS = {
    "external_no": "text",
    "position": "text",
    "material": "material",
    "description": "text",
    "quantity": "decimal",
    "uom": "unit",
    # Sprint 08: lote previsto (no es reserva), fase y ubicación de origen.
    "lot": "text",
    "phase": "text",
    "storage_location": "storage_location",
}
REQUIRED_HEADER = ("external_no", "product", "quantity", "uom")
REQUIRED_DETAIL = ("material", "quantity", "uom")
LOOKUPS = {
    "product": ("alternate_code", "code"),
    "material": ("alternate_code", "code"),
    "unit": ("mapping", "code"),
    "plant": ("mapping", "code"),
    "line": ("mapping", "code"),
    "recipe": ("mapping", "code"),
    "storage_location": ("mapping", "code"),
}
DEFAULT_LOOKUP = {
    "product": "alternate_code",
    "material": "alternate_code",
    "unit": "mapping",
    "plant": "mapping",
    "line": "mapping",
    "recipe": "mapping",
    "storage_location": "mapping",
}
TRANSFORMS = {
    "trim": set(),
    "upper": set(),
    "lower": set(),
    "strip_zeros": set(),
    "pad_zeros": {"length"},
    "decimal": set(),
    "date": {"format"},
    "constant": {"value"},
    "concat": {"sources", "separator"},
    "substring": {"start", "length"},
}
VALIDATIONS = {
    "required": set(),
    "length": {"min", "max"},
    "pattern": {"regex"},
    "range": {"min", "max"},
}
DATE_DIRECTIVES = set("YmdHMSyb")
FIELD_LENGTH_MAX = 1000
DEPTH_MAX = 32
PREVIEW_HOURS_MAX = 168
NAME_MAX = 80


def hard_limits() -> dict[str, int]:
    return {
        "max_file_bytes": settings.ORDER_IMPORT_MAX_FILE_BYTES,
        "max_rows": settings.ORDER_IMPORT_MAX_ROWS,
        "max_field_length": FIELD_LENGTH_MAX,
        "max_depth": DEPTH_MAX,
        "max_seconds": settings.ORDER_IMPORT_MAX_SECONDS,
    }


class DefinitionErrors(Exception):
    def __init__(self, errors: dict[str, list[str]]) -> None:
        super().__init__("La definición del perfil no es válida.")
        self.errors = errors


class _Checker:
    def __init__(self) -> None:
        self.errors: dict[str, list[str]] = {}

    def add(self, path: str, message: str) -> None:
        self.errors.setdefault(path[:120], []).append(message)

    def keys(
        self,
        value: Any,
        path: str,
        allowed: set[str],
        required: frozenset[str] | set[str] = frozenset(),
    ) -> bool:
        if not isinstance(value, dict):
            self.add(path, "Debe ser un objeto.")
            return False
        for key in value:
            if key not in allowed:
                self.add(f"{path}.{str(key)[:40]}", "Clave no reconocida.")
        for key in sorted(required - set(value)):
            self.add(f"{path}.{key}", "Obligatorio.")
        return True

    def choice(self, value: Any, path: str, options: tuple[str, ...]) -> None:
        if value not in options:
            self.add(path, f"Usa: {', '.join(options)}.")

    def integer(self, value: Any, path: str, low: int, high: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            self.add(path, f"Entero de {low} a {high}.")

    def text(self, value: Any, path: str, maximum: int = 200, allow_empty: bool = False) -> None:
        if not isinstance(value, str) or (not value and not allow_empty) or len(value) > maximum:
            self.add(path, f"Texto de {0 if allow_empty else 1} a {maximum} caracteres.")
        elif any(ord(ch) < 32 and ch not in "\t" for ch in value):
            self.add(path, "No admite caracteres de control.")

    def decimal(self, value: Any, path: str) -> Decimal | None:
        if isinstance(value, bool) or not isinstance(value, str | int):
            self.add(path, "Escribe el número como texto o entero.")
            return None
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            self.add(path, "Número no válido.")
            return None
        if not number.is_finite():
            self.add(path, "Número no válido.")
            return None
        return number

    def regex(self, value: Any, path: str) -> None:
        try:
            safe_regex.check(value)
        except safe_regex.UnsafePattern as error:
            self.add(path, str(error))

    def date_format(self, value: Any, path: str) -> None:
        self.text(value, path, 40)
        if not isinstance(value, str):
            return
        index = 0
        while index < len(value):
            if value[index] == "%":
                if index + 1 >= len(value) or value[index + 1] not in DATE_DIRECTIVES | {"%"}:
                    self.add(path, "Usa solo %Y %m %d %H %M %S %y %b.")
                    return
                index += 2
            else:
                index += 1
        try:
            datetime.now().strftime(value)
        except ValueError:
            self.add(path, "Formato de fecha no válido.")


def _source(c: _Checker, value: Any, path: str, fmt: str, limits: dict[str, int]) -> None:
    if fmt in ("txt_delimited", "csv"):
        if not c.keys(value, path, {"column", "header"}):
            return
        if ("column" in value) == ("header" in value):
            c.add(path, "Indica column o header.")
        if "column" in value:
            c.integer(value["column"], f"{path}.column", 1, 500)
        if "header" in value:
            c.text(value["header"], f"{path}.header", NAME_MAX)
    elif fmt == "txt_fixed":
        if c.keys(value, path, {"start", "length"}, {"start", "length"}):
            c.integer(value.get("start"), f"{path}.start", 1, 10_000)
            c.integer(value.get("length"), f"{path}.length", 1, limits["max_field_length"])
    else:
        if c.keys(value, path, {"path"}, {"path"}):
            _path(c, value.get("path"), f"{path}.path", fmt, limits)


def _path(c: _Checker, value: Any, path: str, fmt: str, limits: dict[str, int]) -> None:
    c.text(value, path, 300)
    if not isinstance(value, str):
        return
    separator = "." if fmt == "json" else "/"
    parts = value.split(separator)
    if len(parts) > limits["max_depth"]:
        c.add(path, "La ruta supera la profundidad máxima.")
    for index, part in enumerate(parts):
        name = part
        if fmt == "xml" and part.startswith("@"):
            if index != len(parts) - 1:
                c.add(path, "Un atributo (@) solo va al final de la ruta.")
            name = part[1:]
        if not safe_regex.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-]{0,79}", name):
            c.add(path, "Solo nombres simples; sin funciones, comodines, índices ni ejes.")
            return


def _field(
    c: _Checker,
    value: Any,
    path: str,
    kind: str,
    fmt: str,
    limits: dict[str, int],
) -> None:
    if not c.keys(value, path, {"source", "transforms", "validations", "lookup"}):
        return
    transforms = value.get("transforms", [])
    if not isinstance(transforms, list) or len(transforms) > 20:
        c.add(f"{path}.transforms", "Lista de hasta 20 transformaciones.")
        transforms = []
    has_constant = any(isinstance(t, dict) and t.get("op") == "constant" for t in transforms)
    if "source" in value:
        _source(c, value["source"], f"{path}.source", fmt, limits)
    elif not has_constant:
        c.add(f"{path}.source", "Obligatorio (salvo con la transformación constant).")
    for index, item in enumerate(transforms):
        where = f"{path}.transforms[{index}]"
        if not isinstance(item, dict) or item.get("op") not in TRANSFORMS:
            c.add(where, f"Transformación no permitida. Usa: {', '.join(TRANSFORMS)}.")
            continue
        op = item["op"]
        c.keys(item, where, {"op", *TRANSFORMS[op]}, set(TRANSFORMS[op]) - {"separator"})
        if op == "pad_zeros":
            c.integer(item.get("length"), f"{where}.length", 1, 100)
        elif op == "date":
            c.date_format(item.get("format"), f"{where}.format")
        elif op == "constant":
            c.text(item.get("value"), f"{where}.value", 200, allow_empty=True)
        elif op == "substring":
            c.integer(item.get("start"), f"{where}.start", 1, 10_000)
            c.integer(item.get("length"), f"{where}.length", 1, limits["max_field_length"])
        elif op == "concat":
            sources = item.get("sources")
            if not isinstance(sources, list) or not 1 <= len(sources) <= 5:
                c.add(f"{where}.sources", "Lista de 1 a 5 fuentes.")
            else:
                for number, source in enumerate(sources):
                    _source(c, source, f"{where}.sources[{number}]", fmt, limits)
            if "separator" in item:
                c.text(item["separator"], f"{where}.separator", 5, allow_empty=True)
    validations = value.get("validations", [])
    if not isinstance(validations, list) or len(validations) > 10:
        c.add(f"{path}.validations", "Lista de hasta 10 validaciones.")
        validations = []
    for index, item in enumerate(validations):
        where = f"{path}.validations[{index}]"
        if not isinstance(item, dict) or item.get("rule") not in VALIDATIONS:
            c.add(where, f"Validación no permitida. Usa: {', '.join(VALIDATIONS)}.")
            continue
        rule = item["rule"]
        c.keys(item, where, {"rule", "severity", *VALIDATIONS[rule]})
        if "severity" in item:
            c.choice(item["severity"], f"{where}.severity", ("error", "warning"))
        if rule == "length":
            low, high = item.get("min", 0), item.get("max", limits["max_field_length"])
            c.integer(low, f"{where}.min", 0, limits["max_field_length"])
            c.integer(high, f"{where}.max", 1, limits["max_field_length"])
        elif rule == "pattern":
            c.regex(item.get("regex"), f"{where}.regex")
        elif rule == "range":
            if "min" not in item and "max" not in item:
                c.add(where, "Indica min, max o ambos.")
            for bound in ("min", "max"):
                if bound in item:
                    c.decimal(item[bound], f"{where}.{bound}")
    if "lookup" in value:
        options = LOOKUPS.get(kind, ("mapping",) if path.endswith("external_type") else ())
        if not options:
            c.add(f"{path}.lookup", "Este destino no usa equivalencias.")
        else:
            c.choice(value["lookup"], f"{path}.lookup", options)


def validate(definition: Any) -> dict[str, Any]:
    """Valida la definición. Devuelve una copia con los valores por omisión aplicados."""
    c = _Checker()
    top = {
        "schema",
        "format",
        "layout",
        "read",
        "pairing",
        "records",
        "fields",
        "numbers",
        "dates",
        "sum_check",
        "mode",
        "duplicate_file",
        "duplicate_line",
        "preview_hours",
        "limits",
    }
    if not c.keys(definition, "definition", top, {"schema", "format", "layout", "fields"}):
        raise DefinitionErrors(c.errors)
    if definition.get("schema") != SCHEMA_VERSION:
        c.add("definition.schema", f"Usa {SCHEMA_VERSION}.")
    fmt = definition.get("format")
    c.choice(fmt, "definition.format", FORMATS)
    layout = definition.get("layout")
    c.choice(layout, "definition.layout", LAYOUTS)
    hard = hard_limits()
    limits = dict(hard)
    if "limits" in definition and c.keys(definition["limits"], "definition.limits", set(hard)):
        for name, value in definition["limits"].items():
            if name in hard:
                c.integer(value, f"definition.limits.{name}", 1, hard[name])
                if isinstance(value, int) and not isinstance(value, bool):
                    limits[name] = min(value, hard[name])
    read = definition.get("read", {})
    if c.keys(
        read, "definition.read", {"encoding", "delimiter", "quote", "has_header", "skip_lines"}
    ):
        c.choice(read.get("encoding", "utf-8"), "definition.read.encoding", ENCODINGS)
        if fmt in ("txt_delimited", "csv"):
            delimiter = read.get("delimiter", "," if fmt == "csv" else ";")
            if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n":
                c.add("definition.read.delimiter", "Un solo carácter.")
            quote = read.get("quote", '"' if fmt == "csv" else "")
            if not isinstance(quote, str) or len(quote) > 1 or quote in "\r\n" and quote:
                c.add("definition.read.quote", "Vacío o un solo carácter.")
        elif "delimiter" in read or "quote" in read:
            c.add("definition.read", "delimiter y quote solo aplican a TXT delimitado y CSV.")
        if "has_header" in read and not isinstance(read["has_header"], bool):
            c.add("definition.read.has_header", "Usa true o false.")
        if fmt not in TEXT_FORMATS and ("has_header" in read or "skip_lines" in read):
            c.add("definition.read", "has_header y skip_lines solo aplican a TXT y CSV.")
        if "skip_lines" in read:
            c.integer(read["skip_lines"], "definition.read.skip_lines", 0, 100)
    if "pairing" in definition:
        pairing = definition["pairing"]
        if layout != "header_detail":
            c.add("definition.pairing", "Solo aplica a cabecera y detalle separados.")
        elif c.keys(pairing, "definition.pairing", {"header", "detail"}, {"header", "detail"}):
            for role in ("header", "detail"):
                c.regex(pairing.get(role), f"definition.pairing.{role}")
    records = definition.get("records")
    if fmt in TEXT_FORMATS:
        if records is not None and c.keys(
            records, "definition.records", {"type_field", "header", "detail"}, {"type_field"}
        ):
            _source(c, records.get("type_field"), "definition.records.type_field", fmt, limits)
            for role in ("header", "detail"):
                if role in records:
                    c.text(records[role], f"definition.records.{role}", 50)
            if layout == "single" and not {"header", "detail"} <= set(records):
                c.add("definition.records", "En archivo único indica header y detail.")
    elif fmt in ("json", "xml") and c.keys(
        records,
        "definition.records",
        {"header_path", "detail_path"},
        {"header_path", "detail_path"},
    ):
        for name in ("header_path", "detail_path"):
            _path(c, records.get(name), f"definition.records.{name}", fmt, limits)
    fields = definition.get("fields")
    if c.keys(fields, "definition.fields", {"header", "detail"}, {"header", "detail"}):
        flat = fmt in TEXT_FORMATS and layout == "single" and records is None
        for role, targets, required in (
            ("header", HEADER_TARGETS, REQUIRED_HEADER),
            ("detail", DETAIL_TARGETS, REQUIRED_DETAIL),
        ):
            group = fields.get(role)
            path = f"definition.fields.{role}"
            if not c.keys(group, path, set(targets), set(required)):
                continue
            for target, item in group.items():
                if target in targets:
                    _field(c, item, f"{path}.{target}", targets[target], str(fmt), limits)
            if role == "detail" and not flat and "external_no" not in group:
                needs = layout == "header_detail" or fmt in TEXT_FORMATS
                if needs:
                    c.add(f"{path}.external_no", "Obligatorio para relacionar con la cabecera.")
    numbers = definition.get("numbers", {})
    if c.keys(numbers, "definition.numbers", {"decimal_separator", "thousands_separator"}):
        decimal = numbers.get("decimal_separator", ".")
        thousands = numbers.get("thousands_separator", "")
        c.choice(decimal, "definition.numbers.decimal_separator", (".", ","))
        c.choice(thousands, "definition.numbers.thousands_separator", ("", ".", ",", " "))
        if decimal == thousands:
            c.add("definition.numbers", "Los separadores decimal y de miles deben ser distintos.")
    dates = definition.get("dates", {})
    if c.keys(dates, "definition.dates", {"format", "timezone"}):
        if "format" in dates:
            c.date_format(dates["format"], "definition.dates.format")
        if "timezone" in dates:
            try:
                zoneinfo.ZoneInfo(str(dates["timezone"]))
            except zoneinfo.ZoneInfoNotFoundError, ValueError:
                c.add("definition.dates.timezone", "Zona horaria IANA no válida.")
    sum_check = definition.get("sum_check", {})
    if c.keys(sum_check, "definition.sum_check", {"enabled", "tolerance_percent", "severity"}):
        if "enabled" in sum_check and not isinstance(sum_check["enabled"], bool):
            c.add("definition.sum_check.enabled", "Usa true o false.")
        if "tolerance_percent" in sum_check:
            number = c.decimal(sum_check["tolerance_percent"], "definition.sum_check.tolerance")
            if number is not None and not Decimal(0) <= number <= Decimal(100):
                c.add("definition.sum_check.tolerance_percent", "De 0 a 100.")
        if "severity" in sum_check:
            c.choice(sum_check["severity"], "definition.sum_check.severity", ("error", "warning"))
    c.choice(definition.get("mode", "atomic"), "definition.mode", ("atomic", "partial"))
    c.choice(
        definition.get("duplicate_file", "block"),
        "definition.duplicate_file",
        ("block", "allow_with_reason"),
    )
    c.choice(
        definition.get("duplicate_line", "error"), "definition.duplicate_line", ("error", "warning")
    )
    if "preview_hours" in definition:
        c.integer(definition["preview_hours"], "definition.preview_hours", 1, PREVIEW_HOURS_MAX)
    if c.errors:
        raise DefinitionErrors(c.errors)
    return normalized(definition, limits)


def normalized(definition: dict[str, Any], limits: dict[str, int]) -> dict[str, Any]:
    fmt = definition["format"]
    read = {
        "encoding": "utf-8",
        "delimiter": "," if fmt == "csv" else ";",
        "quote": '"' if fmt == "csv" else "",
        "has_header": False,
        "skip_lines": 0,
        **definition.get("read", {}),
    }
    return {
        **definition,
        "read": read,
        "numbers": {
            "decimal_separator": ".",
            "thousands_separator": "",
            **definition.get("numbers", {}),
        },
        "dates": {"format": "%Y-%m-%dT%H:%M", "timezone": "UTC", **definition.get("dates", {})},
        "sum_check": {
            "enabled": True,
            "tolerance_percent": "0",
            "severity": "error",
            **definition.get("sum_check", {}),
        },
        "mode": definition.get("mode", "atomic"),
        "duplicate_file": definition.get("duplicate_file", "block"),
        "duplicate_line": definition.get("duplicate_line", "error"),
        "preview_hours": definition.get("preview_hours", 24),
        "limits": limits,
    }


def effective(definition: dict[str, Any]) -> dict[str, Any]:
    """Definición guardada con los topes globales vigentes (que pueden haber bajado)."""
    hard = hard_limits()
    limits = {
        name: min(int(definition.get("limits", {}).get(name, value)), value)
        for name, value in hard.items()
    }
    return normalized(definition, limits)
