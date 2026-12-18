"""Validación de textos del catálogo (la API y el importador usan las mismas reglas)."""

import re
import unicodedata

from django.core.exceptions import ValidationError

# Letras Unicode, dígitos decimales, punto, guion, guion bajo y barra; sin espacios.
# Es el mismo juego que el CHECK de PostgreSQL ``[[:alnum:]_./-]`` (models._code_check).
_CODE_SYMBOLS = frozenset("._/-")
_CODE_CATEGORIES = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo", "Nd"})


def is_code_char(char: str) -> bool:
    return char in _CODE_SYMBOLS or unicodedata.category(char) in _CODE_CATEGORIES


_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

CODE_HELP = (
    "Usa letras, números, punto, guion, guion bajo o barra, sin espacios (máximo {max} caracteres)."
)


def clean_code(value: object, max_length: int = 50) -> str:
    """Código recortado; conserva las mayúsculas escritas."""
    text = str(value if value is not None else "").strip()
    if not text:
        raise ValidationError("El código es obligatorio.", code="required")
    if len(text) > max_length or not all(is_code_char(char) for char in text):
        raise ValidationError(CODE_HELP.format(max=max_length), code="invalid_code")
    return text


def clean_text(
    value: object, max_length: int, *, required: bool = True, label: str = "El campo"
) -> str:
    text = str(value if value is not None else "").strip()
    if required and not text:
        raise ValidationError(f"{label} es obligatorio.", code="required")
    if len(text) > max_length:
        raise ValidationError(f"Máximo {max_length} caracteres.", code="max_length")
    if _CONTROL_RE.search(text.replace("\n", "").replace("\r", "").replace("\t", "")):
        raise ValidationError("Contiene caracteres de control no permitidos.", code="invalid")
    return text


def clean_single_line(value: object, max_length: int, *, label: str) -> str:
    text = clean_text(value, max_length, label=label)
    if _CONTROL_RE.search(text):
        raise ValidationError("Debe ser una sola línea.", code="invalid")
    return text


REASON_MIN = 10
REASON_MAX = 500


def clean_reason(value: object) -> str:
    text = str(value if value is not None else "").strip()
    if len(text) < REASON_MIN:
        raise ValidationError(
            f"Indica el motivo (mínimo {REASON_MIN} caracteres).", code="required"
        )
    if len(text) > REASON_MAX:
        raise ValidationError(f"Máximo {REASON_MAX} caracteres.", code="max_length")
    return text
