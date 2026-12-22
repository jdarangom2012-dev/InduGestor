"""JSON y XML con rutas restringidas (solo nombres; sin funciones, comodines ni ejes).

- JSON: números como texto (nunca ``float``), claves repetidas rechazadas y profundidad limitada.
- XML: expat sin DTD, sin declaraciones de entidades, sin entidades externas ni expansión; las
  rutas se evalúan desde el elemento raíz (sin incluirlo); ``@nombre`` lee un atributo.
"""

import json
from dataclasses import dataclass, field
from typing import Any
from xml.parsers import expat

from .base import RAW_MAX_ITEMS, Deadline, FileError, Record, decode, scalar

# --- JSON ----------------------------------------------------------------------------------------


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise FileError("duplicate_key", f"Clave repetida en el JSON: {key[:40]}.")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise FileError("invalid_json", f"Valor no permitido en el JSON: {name}.")


def _depth(value: Any, limit: int) -> None:
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > limit:
            raise FileError("too_deep", f"El documento supera la profundidad máxima ({limit}).")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)


def load_json(content: bytes, encoding: str, limits: dict[str, int]) -> Any:
    text = decode(content, encoding)
    try:
        document = json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_float=str,
            parse_int=str,
            parse_constant=_reject_constant,
        )
    except RecursionError:
        raise FileError("too_deep", "El documento JSON está demasiado anidado.") from None
    except json.JSONDecodeError as error:
        raise FileError(
            "invalid_json", f"JSON no válido en la línea {error.lineno}: {error.msg}."
        ) from None
    _depth(document, limits["max_depth"])
    return document


def json_select(node: Any, path: str) -> list[Any]:
    """Nodos de una ruta ``a.b.c``. Una lista intermedia se recorre elemento a elemento."""
    current = [node]
    for part in path.split("."):
        found: list[Any] = []
        for item in current:
            if isinstance(item, dict) and part in item:
                value = item[part]
                found.extend(value if isinstance(value, list) else [value])
        current = found
    return current


def json_raw(node: Any) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    raw = {}
    for key, value in list(node.items())[:RAW_MAX_ITEMS]:
        text = scalar(value)
        if text is not None:
            raw[key] = text[:1000]
    return raw


# --- XML -----------------------------------------------------------------------------------------


@dataclass
class Element:
    tag: str
    attrs: dict[str, str]
    children: list[Element] = field(default_factory=list)
    text: list[str] = field(default_factory=list)

    @property
    def value(self) -> str:
        return "".join(self.text)


class _Builder:
    def __init__(self, limits: dict[str, int], deadline: Deadline) -> None:
        self.root: Element | None = None
        self.stack: list[Element] = []
        self.nodes = 0
        self.max_nodes = max(limits["max_rows"] * 50, 1000)
        self.max_depth = limits["max_depth"]
        self.max_text = limits["max_field_length"]
        self.deadline = deadline

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        self.nodes += 1
        if self.nodes > self.max_nodes:
            raise FileError("too_many_nodes", f"El XML supera {self.max_nodes} elementos.")
        if len(self.stack) >= self.max_depth:
            raise FileError("too_deep", f"El XML supera la profundidad máxima ({self.max_depth}).")
        if self.nodes % 1000 == 0:
            self.deadline.check()
        element = Element(tag, dict(attrs))
        if self.stack:
            self.stack[-1].children.append(element)
        else:
            self.root = element
        self.stack.append(element)

    def end(self, tag: str) -> None:
        self.stack.pop()

    def data(self, text: str) -> None:
        if self.stack:
            current = self.stack[-1]
            current.text.append(text)
            if sum(len(part) for part in current.text) > self.max_text:
                raise FileError(
                    "field_too_long", f"Un valor del XML supera {self.max_text} caracteres."
                )


def _forbidden(what: str) -> Any:
    def handler(*args: Any) -> Any:
        raise FileError("unsafe_xml", f"El XML no admite {what}.")

    return handler


def load_xml(content: bytes, encoding: str, limits: dict[str, int], deadline: Deadline) -> Element:
    """Analiza con expat endurecido. Rechaza DTD, entidades e instrucciones externas."""
    decode(content, encoding)  # valida la codificación declarada en el perfil
    builder = _Builder(limits, deadline)
    parser = expat.ParserCreate(encoding=encoding if encoding != "utf-8-sig" else "utf-8")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = _forbidden("DTD (DOCTYPE)")
    parser.EntityDeclHandler = _forbidden("declaraciones de entidades")
    parser.UnparsedEntityDeclHandler = _forbidden("entidades no analizadas")
    parser.ExternalEntityRefHandler = _forbidden("entidades externas")
    parser.NotationDeclHandler = _forbidden("notaciones")
    parser.SkippedEntityHandler = _forbidden("entidades")
    parser.StartElementHandler = builder.start
    parser.EndElementHandler = builder.end
    parser.CharacterDataHandler = builder.data
    parser.buffer_text = True
    try:
        parser.Parse(content.removeprefix(b"\xef\xbb\xbf"), True)
    except expat.ExpatError as error:
        raise FileError(
            "invalid_xml",
            f"XML no válido en la línea {error.lineno}: {expat.ErrorString(error.code)}.",
        ) from None
    if builder.root is None:
        raise FileError("invalid_xml", "El XML no tiene elemento raíz.")
    return builder.root


def xml_select(node: Element, path: str) -> list[Element | str]:
    """Elementos (o el texto de un atributo final) de una ruta ``a/b`` o ``a/@id``."""
    current: list[Element] = [node]
    parts = path.split("/")
    for part in parts:
        if part.startswith("@"):
            name = part[1:]
            return [item.attrs[name] for item in current if name in item.attrs]
        current = [child for item in current for child in item.children if child.tag == part]
    return list(current)


def xml_raw(node: Element) -> dict[str, Any]:
    raw: dict[str, Any] = {f"@{k}": v[:1000] for k, v in list(node.attrs.items())[:20]}
    for child in node.children[:RAW_MAX_ITEMS]:
        if not child.children:
            raw.setdefault(child.tag, child.value.strip()[:1000])
    return raw


# --- Acceso común --------------------------------------------------------------------------------


class StructuredSource:
    def __init__(self, fmt: str) -> None:
        self.fmt = fmt

    def get(self, record: Record, source: dict[str, Any]) -> str | None:
        if self.fmt == "json":
            found = json_select(record.node, source["path"])
            return scalar(found[0]) if len(found) == 1 else None
        found_xml = xml_select(record.node, source["path"])
        if len(found_xml) != 1:
            return None
        item = found_xml[0]
        if isinstance(item, str):
            return item
        return item.value if not item.children else None


def read_structured(
    content: bytes,
    role: str,
    definition: dict[str, Any],
    deadline: Deadline,
) -> tuple[list[Record], StructuredSource]:
    """Registros de cabecera (y sus detalles anidados en ``single``) o de detalle."""
    fmt = definition["format"]
    limits = definition["limits"]
    encoding = definition["read"]["encoding"]
    records_def = definition["records"]
    if fmt == "json":
        root: Any = load_json(content, encoding, limits)
        select: Any = json_select
        raw_of: Any = json_raw
    else:
        root = load_xml(content, encoding, limits, deadline)
        select = xml_select
        raw_of = xml_raw
    records: list[Record] = []
    detail_no = 0
    if role in ("single", "header"):
        headers = select(root, records_def["header_path"])
        for index, node in enumerate(headers, start=1):
            deadline.check()
            if isinstance(node, str):
                raise FileError("invalid_path", "La ruta de cabecera apunta a un atributo.")
            header = Record(role=role, row=index, kind="header", node=node, raw=raw_of(node))
            records.append(header)
            if role == "single":
                for child in select(node, records_def["detail_path"]):
                    detail_no += 1
                    if isinstance(child, str):
                        raise FileError("invalid_path", "La ruta de detalle apunta a un atributo.")
                    records.append(
                        Record(
                            role=role,
                            row=detail_no,
                            kind="detail",
                            node=child,
                            raw=raw_of(child),
                            parent=header,
                        )
                    )
    else:
        for index, node in enumerate(select(root, records_def["detail_path"]), start=1):
            deadline.check()
            if isinstance(node, str):
                raise FileError("invalid_path", "La ruta de detalle apunta a un atributo.")
            records.append(Record(role=role, row=index, kind="detail", node=node, raw=raw_of(node)))
    if len(records) > limits["max_rows"]:
        raise FileError("too_many_rows", f"El archivo supera {limits['max_rows']} registros.")
    return records, StructuredSource(fmt)
