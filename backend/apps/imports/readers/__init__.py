"""Lectores de archivos de órdenes: TXT delimitado, TXT de ancho fijo, CSV, JSON y XML."""

from typing import Any

from .base import Deadline, FileError, Record
from .structured import read_structured
from .text import read_text

__all__ = ["Deadline", "FileError", "Record", "read"]


def read(content: bytes, role: str, definition: dict[str, Any], deadline: Deadline) -> Any:
    if len(content) > definition["limits"]["max_file_bytes"]:
        raise FileError(
            "file_too_large",
            f"El archivo supera {definition['limits']['max_file_bytes']} bytes.",
        )
    if definition["format"] in ("json", "xml"):
        return read_structured(content, role, definition, deadline)
    return read_text(content, role, definition, deadline)
