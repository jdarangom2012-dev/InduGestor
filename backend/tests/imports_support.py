"""Apoyo para las pruebas de importación: perfiles y archivos ficticios con la forma de AORD/AMAT.

Los datos son inventados: ningún código, nombre ni cantidad proviene de un cliente.
"""

from decimal import Decimal
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.catalog.models import AlternateCode
from apps.imports.models import CodeMapping

from .orders_support import material, product, unit

SYSTEM = "ERPX"


def aord_amat_definition(**extra: Any) -> dict[str, Any]:
    """Perfil de cabecera y detalle separados, TXT con «;», sin encabezados (forma AORD/AMAT)."""
    trim = [{"op": "trim"}]
    definition: dict[str, Any] = {
        "schema": 1,
        "format": "txt_delimited",
        "layout": "header_detail",
        "read": {"encoding": "ascii", "delimiter": ";"},
        "pairing": {"header": r"^HDR_(\d+)\.txt$", "detail": r"^DTL_(\d+)\.txt$"},
        "records": {"type_field": {"column": 1}, "header": "HDR_1", "detail": "DTL_1"},
        "fields": {
            "header": {
                "external_no": {"source": {"column": 3}, "transforms": trim},
                "product": {"source": {"column": 5}, "transforms": trim},
                "quantity": {"source": {"column": 7}, "transforms": trim},
                "uom": {"source": {"column": 8}, "transforms": trim},
            },
            "detail": {
                "external_no": {"source": {"column": 3}, "transforms": trim},
                "position": {"source": {"column": 4}, "transforms": trim},
                "material": {"source": {"column": 5}, "transforms": trim},
                "description": {"source": {"column": 6}, "transforms": trim},
                "quantity": {"source": {"column": 8}, "transforms": trim},
                "uom": {"source": {"column": 9}, "transforms": trim},
            },
        },
    }
    definition.update(extra)
    return definition


def masters(company: Any, system: str = SYSTEM) -> dict[str, Any]:
    """Producto P-100, materiales Z0001..Z0003 y la unidad KG con sus equivalencias."""
    prod = product(company, "PT-100")
    AlternateCode.objects.create(
        company=company, catalog_type="product", product=prod, system=system, code="10001"
    )
    mats = []
    for index in range(1, 4):
        mat = material(company, f"MP-{index}")
        AlternateCode.objects.create(
            company=company,
            catalog_type="material",
            material=mat,
            system=system,
            code=f"Z000{index}",
        )
        mats.append(mat)
    CodeMapping.objects.create(
        company=company, system=system, kind="unit", external_code="KG", internal_id=unit("kg").pk
    )
    return {"product": prod, "mats": mats}


def hdr_line(number: str, qty: str, product_code: str = "10001") -> str:
    return f"HDR_1;CL01;{number};0100;{product_code};PRODUCTO FICTICIO; {qty};KG;0200;0000000001; 1.000;{product_code};123"


def dtl_line(number: str, position: str, mat: str, qty: str, lot: str = "LOTE-A") -> str:
    return f"DTL_1;CL01;{number};{position};{mat};INSUMO FICTICIO;0010; {qty};KG;0200;{lot};10001"


def files(header: list[str], detail: list[str], suffix: str = "0100202701011200") -> dict[str, Any]:
    body_h = ("\r\n".join(header) + "\r\n").encode("ascii")
    body_d = ("\r\n".join(detail) + "\r\n").encode("ascii")
    return {
        "header_file": SimpleUploadedFile(f"HDR_{suffix}.txt", body_h, "text/plain"),
        "detail_file": SimpleUploadedFile(f"DTL_{suffix}.txt", body_d, "text/plain"),
    }


def sample() -> tuple[list[str], list[str]]:
    """Dos órdenes; la segunda reparte una posición en dos lotes (suma exacta)."""
    header = [hdr_line("000000000001", "10.000"), hdr_line("000000000002", "6.000")]
    detail = [
        dtl_line("000000000001", "0010", "Z0001", "6.000"),
        dtl_line("000000000001", "0020", "Z0002", "4.000"),
        dtl_line("000000000002", "0010", "Z0001", "2.500", "LOTE-A"),
        dtl_line("000000000002", "0010", "Z0001", "1.500", "LOTE-B"),
        dtl_line("000000000002", "0020", "Z0003", "2.000"),
    ]
    return header, detail


__all__ = ["Decimal"]


def approved_profile(
    company: Any, definition: dict[str, Any], code: str = "PERF", system: str = SYSTEM
) -> Any:
    """Perfil con su versión 1 aprobada, creado directamente (sin API)."""
    from django.utils import timezone

    from apps.imports.definition import validate
    from apps.imports.models import ImportProfile, ImportProfileVersion

    from .conftest import make_user

    validate(definition)
    profile = ImportProfile.objects.create(
        company=company, code=code, name=code, source_system=system
    )
    version = ImportProfileVersion.objects.create(
        company=company, profile=profile, version_no=1, definition=definition
    )
    version.status = "approved"
    version.approved_by = make_user(f"apr-{code.lower()}")
    version.approved_at = timezone.now()
    version.save()
    return version
