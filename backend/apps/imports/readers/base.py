"""Tipos comunes de los lectores: registros con su origen exacto, límites y errores de archivo."""

import time
from dataclasses import dataclass, field
from typing import Any

RAW_MAX_ITEMS = 100


class FileError(Exception):
    """Error que impide leer el archivo completo (bloqueante para el lote)."""

    def __init__(self, code: str, message: str, row: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.row = row


class Deadline:
    """Tiempo máximo de análisis. Se comprueba entre filas o nodos."""

    def __init__(self, seconds: int) -> None:
        self.limit = time.monotonic() + seconds
        self.seconds = seconds

    def check(self) -> None:
        if time.monotonic() > self.limit:
            raise FileError(
                "time_limit", f"El análisis superó el tiempo máximo de {self.seconds} s."
            )


@dataclass
class Record:
    """Un registro leído: fila de texto, objeto JSON o elemento XML."""

    role: str  # papel del archivo: single, header o detail
    row: int  # fila física (texto) o posición del registro (JSON/XML), desde 1
    kind: str  # header, detail o flat (fila con cabecera y detalle)
    node: Any
    raw: dict[str, Any] = field(default_factory=dict)
    parent: Record | None = None


def decode(content: bytes, encoding: str) -> str:
    if b"\x00" in content and not encoding.startswith("utf-16"):
        raise FileError("binary_file", "El archivo contiene bytes nulos: no es texto.")
    try:
        text = content.decode(encoding)
    except UnicodeDecodeError as error:
        raise FileError(
            "encoding_error",
            f"El archivo no es {encoding} válido (byte {error.start + 1}).",
        ) from None
    return text.removeprefix("\ufeff")


def scalar(value: Any) -> str | None:
    """Valor de origen como texto (nunca ``float``). ``None`` si no existe o no es escalar."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    return None
