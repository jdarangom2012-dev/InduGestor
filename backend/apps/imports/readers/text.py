"""TXT delimitado, TXT de ancho fijo y CSV."""

import csv
import io
from typing import Any

from .base import RAW_MAX_ITEMS, Deadline, FileError, Record, decode


def _lines(content: bytes, read: dict[str, Any], limits: dict[str, int]) -> list[tuple[int, str]]:
    text = decode(content, read["encoding"])
    lines = text.splitlines()
    rows = []
    for number, line in enumerate(lines, start=1):
        if number <= read["skip_lines"]:
            continue
        if not line.strip():
            continue
        rows.append((number, line))
    if len(rows) > limits["max_rows"]:
        raise FileError("too_many_rows", f"El archivo supera {limits['max_rows']} filas.")
    return rows


def _split(line: str, read: dict[str, Any], number: int) -> list[str]:
    delimiter, quote = read["delimiter"], read["quote"]
    if not quote:
        return line.split(delimiter)
    try:
        parsed = next(
            csv.reader(
                io.StringIO(line),
                delimiter=delimiter,
                quotechar=quote,
                doublequote=True,
                strict=True,
            )
        )
    except (csv.Error, StopIteration) as error:
        raise FileError("malformed_row", f"Fila {number} mal formada: {error}.", number) from None
    return parsed


class TextSource:
    """Acceso a un campo de una fila de texto."""

    def __init__(self, fmt: str, names: dict[str, int] | None) -> None:
        self.fmt = fmt
        self.names = names or {}

    def get(self, record: Record, source: dict[str, Any]) -> str | None:
        node = record.node
        if self.fmt == "txt_fixed":
            start = source["start"] - 1
            if start >= len(node):
                return None
            return str(node[start : start + source["length"]])
        if "header" in source:
            index = self.names.get(source["header"])
            if index is None:
                return None
        else:
            index = source["column"] - 1
        return node[index] if index < len(node) else None


def read_text(
    content: bytes,
    role: str,
    definition: dict[str, Any],
    deadline: Deadline,
) -> tuple[list[Record], TextSource]:
    """Lee las filas. El tipo de registro (cabecera o detalle) lo decide el análisis."""
    fmt = definition["format"]
    read = definition["read"]
    limits = definition["limits"]
    records: list[Record] = []
    names: dict[str, int] | None = None
    rows = _lines(content, read, limits)
    for number, line in rows:
        deadline.check()
        if len(line) > limits["max_field_length"] * 100:
            raise FileError("row_too_long", f"La fila {number} es demasiado larga.", number)
        if fmt == "txt_fixed":
            node: Any = line
            raw = {"line": line[:2000]}
        else:
            node = _split(line, read, number)
            if read["has_header"] and names is None:
                names = {}
                for index, name in enumerate(node):
                    names.setdefault(name.strip(), index)
                continue
            raw = {
                "fields": [value[: limits["max_field_length"]] for value in node[:RAW_MAX_ITEMS]]
            }
            for value in node:
                if len(value) > limits["max_field_length"]:
                    raise FileError(
                        "field_too_long",
                        f"Fila {number}: un campo supera {limits['max_field_length']} caracteres.",
                        number,
                    )
        records.append(Record(role=role, row=number, kind="", node=node, raw=raw))
    return records, TextSource(fmt, names)
