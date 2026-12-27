"""Escritura de reportes en CSV y Excel (Sprint 16, decisión 4).

- **CSV:** UTF-8 con BOM (Excel lo abre con tildes), separador punto y coma, decimales con coma,
  fechas ``AAAA-MM-DD`` y horas ``AAAA-MM-DD HH:MM:SS`` en la zona horaria de la planta.
- **Excel:** hoja «Datos» con números y fechas reales y hoja «Información» con el reporte, los
  filtros, la hora de generación y la fórmula de cada columna calculada.

Ningún texto empieza como fórmula (``= + - @``): se antepone un apóstrofo, igual que en la
exportación de auditoría.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from apps.audit.views import safe_cell

from .models import MAX_ROWS
from .registry import Report


class TooManyRows(Exception):
    pass


def _limited(rows: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for count, row in enumerate(rows, start=1):
        if count > MAX_ROWS:
            raise TooManyRows
        yield row


def csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, Decimal):
        return format(value, "f").replace(".", ",")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return safe_cell(value)


def to_csv(report: Report, rows: Iterable[dict[str, Any]]) -> tuple[bytes, int]:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([label for _, label in report.columns])
    count = 0
    keys = [key for key, _ in report.columns]
    for row in _limited(rows):
        writer.writerow([csv_value(row.get(key)) for key in keys])
        count += 1
    return ("\ufeff" + buffer.getvalue()).encode("utf-8"), count


def xlsx_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, (Decimal, int)):
        return value
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return value
    return safe_cell(value)


def to_xlsx(
    report: Report, rows: Iterable[dict[str, Any]], info: list[tuple[str, str]]
) -> tuple[bytes, int]:
    from openpyxl import Workbook

    book = Workbook(write_only=True)
    data = book.create_sheet("Datos")
    data.append([label for _, label in report.columns])
    keys = [key for key, _ in report.columns]
    count = 0
    for row in _limited(rows):
        data.append([xlsx_value(row.get(key)) for key in keys])
        count += 1
    sheet = book.create_sheet("Información")
    for label, value in info:
        sheet.append([safe_cell(label), safe_cell(value)])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue(), count
