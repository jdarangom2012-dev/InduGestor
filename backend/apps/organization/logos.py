"""Logo de la empresa: validación y guardado.

La imagen no se decodifica en el servidor: se comprueban su firma, sus medidas y que esté completa.
Se entrega siempre con el tipo que indica la firma, así el navegador nunca la trata como otra cosa.
"""

import hashlib
import struct
import zlib
from typing import BinaryIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpRequest

from apps.audit.models import AuditEvent

from .audit import audit
from .models import Company, CompanyLogo

MAX_BYTES = 2 * 1024 * 1024
MIN_SIDE = 32
MAX_SIDE = 5000

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
JPEG_END = b"\xff\xd9"
# Marcadores JPEG que traen las medidas (SOF0 a SOF15, sin DHT, JPG ni DAC).
JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def _png_size(raw: bytes) -> tuple[int, int]:
    """Recorre los bloques y su CRC hasta IEND, que debe cerrar el archivo."""
    position = len(PNG_SIGNATURE)
    size: tuple[int, int] | None = None
    has_pixels = False
    while True:
        length, kind = struct.unpack_from(">I4s", raw, position)
        end = position + 8 + length
        (crc,) = struct.unpack_from(">I", raw, end)
        if crc != zlib.crc32(raw[position + 4 : end]):
            raise ValueError("bloque PNG dañado")
        if size is None:
            if kind != b"IHDR":
                raise ValueError("PNG sin cabecera")
            width, height = struct.unpack_from(">II", raw, position + 8)
            size = (width, height)
        has_pixels = has_pixels or kind == b"IDAT"
        position = end + 4
        if kind == b"IEND":
            if not has_pixels or position != len(raw):
                raise ValueError("PNG incompleto o con contenido añadido")
            return size


def _jpeg_size(raw: bytes) -> tuple[int, int]:
    """Medidas del primer marcador SOF. El archivo debe terminar en el marcador de cierre."""
    if not raw.endswith(JPEG_END):
        raise ValueError("JPEG incompleto")
    position = 2
    while True:
        prefix, marker, length = struct.unpack_from(">BBH", raw, position)
        if prefix != 0xFF:
            raise ValueError("JPEG dañado")
        if marker == 0xFF:  # Relleno permitido antes de un marcador.
            position += 1
            continue
        if marker in JPEG_FRAMES:
            height, width = struct.unpack_from(">HH", raw, position + 5)
            return width, height
        if marker == 0xDA or length < 2:
            raise ValueError("JPEG sin medidas")
        position += 2 + length


def content_type(content: bytes) -> str:
    return "image/png" if content.startswith(PNG_SIGNATURE) else "image/jpeg"


def validate(upload: BinaryIO) -> bytes:
    """Contenido listo para guardar, o ``ValidationError`` con el motivo."""
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValidationError("El logo no puede pesar más de 2 MB.")
    try:
        if raw.startswith(PNG_SIGNATURE):
            size = _png_size(raw)
        elif raw.startswith(JPEG_SIGNATURE):
            size = _jpeg_size(raw)
        else:
            raise ValueError("formato no admitido")
    except (ValueError, struct.error) as error:
        raise ValidationError("El archivo no es una imagen PNG o JPG válida.") from error
    if max(size) > MAX_SIDE:
        raise ValidationError(f"El logo no puede medir más de {MAX_SIDE} px por lado.")
    if min(size) < MIN_SIDE:
        raise ValidationError(f"El logo debe medir al menos {MIN_SIDE} px por lado.")
    return raw


def _save_version(request: HttpRequest, company: Company, version: str) -> None:
    previous = company.logo_version
    company.logo_version = version
    company.updated_by = request.user  # type: ignore[assignment]
    company.save(update_fields=["logo_version", "updated_by", "updated_at"])
    audit(
        request,
        AuditEvent.Action.ORG_UPDATED,
        company,
        changes={"logo_version": [previous, version]},
    )


@transaction.atomic
def set_logo(request: HttpRequest, company: Company, content: bytes) -> None:
    """Guarda ``content`` (ya validado) como logo vigente."""
    version = hashlib.sha256(content).hexdigest()[:16]
    if version == company.logo_version:
        return
    CompanyLogo.objects.update_or_create(company=company, defaults={"content": content})
    _save_version(request, company, version)


@transaction.atomic
def remove_logo(request: HttpRequest, company: Company) -> None:
    if not company.logo_version:
        return
    CompanyLogo.objects.filter(company=company).delete()
    _save_version(request, company, "")


def logo_url(company: Company) -> str | None:
    """Ruta de la imagen. Cambia con cada logo, así el navegador puede guardarla en caché."""
    if not company.logo_version:
        return None
    return f"/api/v1/companies/{company.pk}/logo/?v={company.logo_version}"
