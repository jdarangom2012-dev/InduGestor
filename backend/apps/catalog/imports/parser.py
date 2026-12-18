"""Lectura segura de CSV de catálogo (sin tocar la base de datos).

- Solo CSV UTF-8 (con o sin BOM), separado por coma, con encabezado obligatorio.
- Máximo 5 MiB, 10.000 filas de datos y 32 KiB por línea.
- Se rechaza un archivo vacío, binario, comprimido, con NUL o con codificación inválida, sin
  confiar en la extensión ni en el ``Content-Type``.
- Columnas: nombres exactos, en cualquier orden; desconocidas, ausentes o repetidas se
  rechazan.
- Los valores son texto: nunca se evalúan fórmulas ni formatos regionales.
"""

import csv
import io
import re
from dataclasses import dataclass, field

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_LINE_BYTES = 32 * 1024

# Firmas de formatos binarios o comprimidos frecuentes.
_MAGIC = (
    b"PK\x03\x04",  # zip, xlsx, docx
    b"PK\x05\x06",
    b"\x1f\x8b",  # gzip
    b"BZh",  # bzip2
    b"\xfd7zXZ\x00",  # xz
    b"7z\xbc\xaf\x27\x1c",  # 7z
    b"Rar!\x1a\x07",  # rar
    b"\x28\xb5\x2f\xfd",  # zstd
    b"%PDF",
    b"\xd0\xcf\x11\xe0",  # OLE (xls, doc)
    b"\x89PNG",
    b"\xff\xd8\xff",  # jpeg
    b"GIF8",
    b"MZ",  # ejecutable Windows
    b"\x7fELF",
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class FileRejected(Exception):
    """El archivo completo no se puede analizar (no genera filas)."""

    def __init__(
        self, status: int, code: str, message: str, fields: dict[str, list[str]] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or {}


@dataclass
class ParsedRow:
    number: int  # número de registro en el archivo: el encabezado es la fila 1
    values: dict[str, str]
    error: str = ""


@dataclass
class ParsedFile:
    header: list[str]
    rows: list[ParsedRow] = field(default_factory=list)


def sanitize_filename(name: str) -> str:
    """Solo para mostrar y auditar: nunca se usa como ruta."""
    base = re.split(r"[\\/]", name or "")[-1]
    clean = re.sub(r"[^\w.\- ]", "_", base, flags=re.UNICODE).strip(" .")
    return (clean or "archivo.csv")[:120]


def check_bytes(content: bytes) -> None:
    if not content:
        raise FileRejected(
            400, "empty_file", "El archivo está vacío.", {"file": ["Archivo vacío."]}
        )
    if len(content) > MAX_BYTES:
        raise FileRejected(413, "file_too_large", "El archivo supera 5 MiB.")
    if any(content.startswith(magic) for magic in _MAGIC):
        raise FileRejected(
            415,
            "unsupported_format",
            "El archivo no es un CSV de texto (parece binario o comprimido).",
        )
    if b"\x00" in content:
        raise FileRejected(415, "unsupported_format", "El archivo contiene caracteres NUL.")
    for line in content.split(b"\n"):
        if len(line) > MAX_LINE_BYTES:
            raise FileRejected(413, "line_too_long", "Una línea supera 32 KiB.")


def decode(content: bytes) -> str:
    try:
        text = content.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        raise FileRejected(
            415, "invalid_encoding", "El archivo no está codificado en UTF-8."
        ) from None
    if _CONTROL.search(text):
        raise FileRejected(
            415, "unsupported_format", "El archivo contiene caracteres de control (parece binario)."
        )
    return text


def parse(content: bytes, required: tuple[str, ...], optional: tuple[str, ...]) -> ParsedFile:
    check_bytes(content)
    text = decode(content)
    if not text.strip():
        raise FileRejected(
            400, "empty_file", "El archivo está vacío.", {"file": ["Archivo vacío."]}
        )
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=",", quotechar='"', strict=True)
    try:
        header = next(reader)
    except StopIteration, csv.Error:
        raise FileRejected(400, "invalid_header", "No se pudo leer el encabezado.") from None
    check_header(header, required, optional)
    parsed = ParsedFile(header=header)
    expected = len(header)
    number = 1
    try:
        for record in reader:
            number += 1
            if not record or all(not cell.strip() for cell in record):
                continue  # línea en blanco: no es un registro
            if len(parsed.rows) >= MAX_ROWS:
                raise FileRejected(413, "too_many_rows", f"El archivo supera {MAX_ROWS} filas.")
            if len(record) != expected:
                parsed.rows.append(
                    ParsedRow(
                        number,
                        {},
                        f"La fila tiene {len(record)} columnas; el encabezado tiene {expected}.",
                    )
                )
                continue
            parsed.rows.append(ParsedRow(number, dict(zip(header, record, strict=True))))
    except csv.Error:
        raise FileRejected(
            400, "malformed_csv", f"El CSV está mal formado cerca de la fila {number}."
        ) from None
    if not parsed.rows:
        raise FileRejected(
            400, "empty_file", "El archivo no tiene filas de datos.", {"file": ["Sin filas."]}
        )
    return parsed


def check_header(header: list[str], required: tuple[str, ...], optional: tuple[str, ...]) -> None:
    allowed = set(required) | set(optional)
    problems: list[str] = []
    seen: set[str] = set()
    for name in header:
        if name in seen:
            problems.append(f"Columna repetida: {name or '(vacía)'}.")
        seen.add(name)
        if name not in allowed:
            problems.append(f"Columna desconocida: {name or '(vacía)'}.")
    for name in required:
        if name not in seen:
            problems.append(f"Falta la columna obligatoria: {name}.")
    if problems:
        raise FileRejected(
            400, "invalid_header", "El encabezado no es válido.", {"header": problems}
        )
