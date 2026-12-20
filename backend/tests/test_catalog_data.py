"""Integridad del catálogo en PostgreSQL (sin pasar por la API) y conversiones decimales."""

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.catalog.conversion import ConversionError, convert, parse_quantity
from apps.catalog.models import AlternateCode, Material, MaterialCategory, Product, UnitOfMeasure

from .catalog_support import material, mcat, pcat, product, unit

pytestmark = pytest.mark.django_db


def violates(constraint: str):  # type: ignore[no-untyped-def]
    class Expect:
        def __enter__(self) -> None:
            self.atomic = transaction.atomic()
            self.atomic.__enter__()

        def __exit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            self.atomic.__exit__(exc_type, exc, tb)
            assert exc_type is not None and issubclass(exc_type, IntegrityError), "no falló"
            diag = getattr(exc.__cause__, "diag", None)
            name = getattr(diag, "constraint_name", None) or ""
            assert constraint in name or constraint in str(exc), (name, str(exc))
            return True

    return Expect()


# --- Unidades y conversiones ------------------------------------------------------------------


def test_initial_units() -> None:
    assert UnitOfMeasure.objects.filter(is_base=True).count() == 7
    assert set(UnitOfMeasure.objects.values_list("code", flat=True)) == {
        "kg",
        "g",
        "t",
        "L",
        "mL",
        "m",
        "cm",
        "mm",
        "s",
        "min",
        "h",
        "degC",
        "K",
        "degF",
        "ea",
        "rpm",
        "rps",
    }


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        ("1", "kg", "g", "1000.000"),
        ("1", "t", "kg", "1000.000"),
        ("2500", "g", "kg", "2.500"),
        ("1", "L", "mL", "1000.000"),
        ("1", "m", "mm", "1000.000"),
        ("90", "min", "h", "1.500"),
        ("0", "degC", "K", "273.15"),
        ("32", "degF", "degC", "0.00"),
        ("1", "rps", "rpm", "60.00"),
        ("90", "rpm", "rps", "1.5000"),
        ("100", "rpm", "rps", "1.6667"),
        ("-30", "rpm", "rps", "-0.5000"),  # el signo puede indicar el sentido de giro
        ("100", "degC", "degF", "212.00"),
        ("-40", "degC", "degF", "-40.00"),
        ("0.0005", "kg", "g", "0.500"),
        ("0.0015", "g", "kg", "0.000"),
        ("1.0005", "kg", "kg", "1.001"),  # ROUND_HALF_UP
    ],
)
def test_conversions(value: str, source: str, target: str, expected: str) -> None:
    result = convert(parse_quantity(value), unit(source), unit(target))
    assert str(result.value) == expected


def test_conversion_rejections() -> None:
    with pytest.raises(ConversionError) as error:
        convert(Decimal(1), unit("kg"), unit("L"))
    assert error.value.code == "incompatible_units"
    with pytest.raises(ConversionError):
        convert(Decimal("-273.16"), unit("degC"), unit("K"))
    with pytest.raises(ConversionError):
        convert(Decimal(-1), unit("K"), unit("degC"))
    UnitOfMeasure.objects.filter(code="g").update(is_active=False)
    with pytest.raises(ConversionError):
        convert(Decimal(1), unit("kg"), unit("g"))
    for raw in (1.5, True, "1e3x", "abc", "1" * 13, "0." + "1" * 13, ""):
        with pytest.raises(ConversionError):
            parse_quantity(raw)
    assert parse_quantity("1e3") == Decimal(1000)
    assert parse_quantity(5) == Decimal(5)


def test_unit_constraints() -> None:
    mass = unit("kg").dimension
    with violates("cat_unit_code_ci_uniq"):
        UnitOfMeasure.objects.create(code="KG", name="x", symbol="x", dimension=mass, factor=1)
    with violates("cat_unit_one_base_per_dim"):
        UnitOfMeasure.objects.create(
            code="kg2", name="x", symbol="x", dimension=mass, factor=1, is_base=True
        )
    with violates("cat_unit_factor_positive"):
        UnitOfMeasure.objects.create(code="z", name="x", symbol="x", dimension=mass, factor=0)
    with violates("cat_unit_base_is_identity"):
        UnitOfMeasure.objects.filter(code="kg").update(factor=2)
    with violates("cat_unit_base_active"):
        UnitOfMeasure.objects.filter(code="kg").update(is_active=False)
    with violates("cat_unit_code_valid"):
        UnitOfMeasure.objects.create(code="k g", name="x", symbol="x", dimension=mass, factor=1)


# --- Categorías ---------------------------------------------------------------------------------


def test_category_cycle_and_depth_in_database(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    root = mcat(a, "R")
    child = mcat(a, "C", parent=root)
    with violates("cat_mcat_no_cycle"):
        MaterialCategory.objects.filter(pk=root.pk).update(parent=child)
    with violates("cat_mcat_no"):  # el disparador lo rechaza antes que el CHECK
        MaterialCategory.objects.filter(pk=root.pk).update(parent=root)
    parent = child
    for level in range(8):  # profundidad 10
        parent = mcat(a, f"N{level}", parent=parent)
    with violates("cat_mcat_max_depth"):
        mcat(a, "DEMASIADO", parent=parent)
    # Mover un subárbol que exceda la profundidad también se rechaza.
    other = mcat(a, "OTRO")
    mcat(a, "OTRO-H", parent=other)
    with violates("cat_mcat_max_depth"):
        MaterialCategory.objects.filter(pk=other.pk).update(parent=parent)


def test_category_cross_company_parent(org) -> None:  # type: ignore[no-untyped-def]
    root_b = pcat(org["b"], "RB")
    with violates("cat_pcat_parent_same_company_fk"):
        pcat(org["a"], "HIJO", parent=root_b)


def test_category_codes_case_insensitive_per_company(org) -> None:  # type: ignore[no-untyped-def]
    mcat(org["a"], "MP")
    mcat(org["b"], "mp")  # otra empresa: permitido
    pcat(org["a"], "mp")  # otro árbol: permitido
    with violates("cat_mcat_code_ci_uniq"):
        mcat(org["a"], "mP")


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_cycle_is_prevented(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    first = mcat(a, "X")
    second = mcat(a, "Y")
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def move(child: MaterialCategory, parent: MaterialCategory) -> None:
        try:
            with transaction.atomic():
                barrier.wait(timeout=5)
                MaterialCategory.objects.filter(pk=child.pk).update(parent=parent)
            outcomes.append("ok")
        except IntegrityError:
            outcomes.append("rechazado")
        finally:
            connection.close()

    threads = [
        threading.Thread(target=move, args=(first, second)),
        threading.Thread(target=move, args=(second, first)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["ok", "rechazado"]


# --- Materiales, productos y códigos ------------------------------------------------------------


def test_item_constraints(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    material(a, "Ñandú/01")
    with violates("cat_mat_code_ci_uniq"):
        material(a, "ñandú/01")
    material(org["b"], "ñandú/01")
    with violates("cat_mat_shelf_life_matches_expiry"):
        material(a, "V1", expiry_control=True)
    with violates("cat_mat_shelf_life_matches_expiry"):
        material(a, "V2", shelf_life_days=10)
    with violates("cat_mat_shelf_life_range"):
        material(a, "V3", expiry_control=True, shelf_life_days=36501)
    with violates("cat_mat_type_valid"):
        material(a, "V4", material_type="otro")
    with violates("cat_mat_code_valid"):
        material(a, "CON ESPACIO")
    with violates("cat_prod_presentation_complete"):
        product(a, "P1", presentation_quantity=Decimal(2))
    with violates("cat_mat_category_same_company_fk"):
        material(a, "V5", category=mcat(org["b"], "MB"))


def test_bulk_create_respects_constraints(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    with violates("cat_mat_code_ci_uniq"):
        Material.objects.bulk_create(
            [
                Material(
                    company=a, code="DUP", name="1", base_uom=unit("kg"), material_type="other"
                ),
                Material(
                    company=a, code="dup", name="2", base_uom=unit("kg"), material_type="other"
                ),
            ]
        )


def test_alternate_code_constraints(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    mat = material(a, "M")
    prod = product(a, "P")
    now = timezone.now()
    AlternateCode.objects.create(
        company=a, catalog_type="material", material=mat, system="ERP", code="A1"
    )
    with violates("cat_alt_no_overlap"):
        AlternateCode.objects.create(
            company=a, catalog_type="material", material=material(a, "M2"), system="erp", code="a1"
        )
    # Mismo código en productos: otro espacio.
    AlternateCode.objects.create(
        company=a, catalog_type="product", product=prod, system="ERP", code="A1"
    )
    with violates("cat_alt_single_owner"):
        AlternateCode.objects.create(
            company=a, catalog_type="material", material=mat, product=prod, system="S", code="X"
        )
    with violates("cat_alt_single_owner"):
        AlternateCode.objects.create(
            company=a, catalog_type="product", material=mat, system="S", code="Y"
        )
    with violates("cat_alt_material_same_company_fk"):
        AlternateCode.objects.create(
            company=org["b"], catalog_type="material", material=mat, system="S", code="Z"
        )
    with violates("cat_alt_valid"):
        AlternateCode.objects.create(
            company=a,
            catalog_type="material",
            material=mat,
            system="S",
            code="W",
            valid_from=now,
            valid_until=now - timedelta(days=1),
        )
    # Vigencias sin solapamiento: permitidas. Inactivo: no bloquea.
    AlternateCode.objects.create(
        company=a,
        catalog_type="material",
        material=mat,
        system="H",
        code="1",
        valid_from=now - timedelta(days=10),
        valid_until=now - timedelta(days=5),
    )
    AlternateCode.objects.create(
        company=a,
        catalog_type="material",
        material=mat,
        system="H",
        code="1",
        valid_from=now - timedelta(days=5),
    )
    AlternateCode.objects.create(
        company=a,
        catalog_type="material",
        material=mat,
        system="H",
        code="1",
        is_active=False,
    )
    with violates("cat_alt_no_overlap"):
        AlternateCode.objects.create(
            company=a,
            catalog_type="material",
            material=mat,
            system="H",
            code="1",
            valid_from=now - timedelta(days=6),
            valid_until=now - timedelta(days=4),
        )


def test_raw_sql_cannot_bypass(org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    material(a, "SQL-1")
    with violates("cat_mat_code_ci_uniq"), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO catalog_material (id, company_id, code, name, description, base_uom_id,"
            " lot_control, expiry_control, material_type, is_active, created_at, updated_at)"
            " VALUES (gen_random_uuid(), %s, 'sql-1', 'x', '', %s, false, false, 'other', true,"
            " now(), now())",
            [a.pk, unit("kg").pk],
        )


def test_products_and_materials_are_separate(org) -> None:  # type: ignore[no-untyped-def]
    material(org["a"], "MISMO")
    product(org["a"], "MISMO")
    assert Product.objects.filter(code="MISMO").exists()


# --- Juego de caracteres de los códigos en PostgreSQL (igual que la API) -----------------------

BAD_CODES = ["A$B", "A B", "A,B", "A;B", "=CMD", "A'B", "A\tB", "A²", "A#1", "A+B", "A@B"]
GOOD_CODES = ["AZÚCAR-1", "ÑAME_2", "MP.01/A", "har-001", "Çé9"]


@pytest.mark.parametrize("code", BAD_CODES)
def test_database_rejects_code_symbols_with_bulk_create(org, code: str) -> None:  # type: ignore[no-untyped-def]
    from django.core.exceptions import ValidationError

    from apps.catalog.validators import clean_code

    with pytest.raises(ValidationError):
        clean_code(code)  # la API rechaza lo mismo que la base
    kg = unit("kg")
    with violates("cat_mat_code_valid"):
        Material.objects.bulk_create(
            [Material(company=org["a"], code=code, name="x", base_uom=kg, material_type="other")]
        )
    with violates("cat_prod_code_valid"):
        Product.objects.bulk_create(
            [Product(company=org["a"], code=code, name="x", base_uom=unit("ea"))]
        )
    with violates("cat_mcat_code_valid"):
        MaterialCategory.objects.bulk_create(
            [MaterialCategory(company=org["a"], code=code, name="x")]
        )


@pytest.mark.parametrize(
    ("table", "constraint"),
    [
        ("catalog_materialcategory", "cat_mcat_code_valid"),
        ("catalog_productcategory", "cat_pcat_code_valid"),
    ],
)
def test_database_rejects_code_symbols_with_raw_sql(org, table: str, constraint: str) -> None:  # type: ignore[no-untyped-def]
    with violates(constraint), connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (id, company_id, code, name, description, sort_order,"
            " is_active, created_at, updated_at)"
            " VALUES (gen_random_uuid(), %s, 'MP$1', 'x', '', 0, true, now(), now())",
            [org["a"].pk],
        )
    with violates("cat_mat_code_valid"), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO catalog_material (id, company_id, code, name, description, base_uom_id,"
            " lot_control, expiry_control, material_type, is_active, created_at, updated_at)"
            " VALUES (gen_random_uuid(), %s, 'MAT=1', 'x', '', %s, false, false, 'other', true,"
            " now(), now())",
            [org["a"].pk, unit("kg").pk],
        )
    with violates("cat_unit_code_valid"), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO catalog_unitofmeasure (id, code, name, symbol, dimension_id, factor,"
            ' "offset", display_decimals, is_base, is_active, created_at, updated_at)'
            " SELECT gen_random_uuid(), 'u%%', 'x', 'x', dimension_id, 2, 0, 0, false, true,"
            " now(), now() FROM catalog_unitofmeasure WHERE code = 'kg'"
        )


def test_database_accepts_unicode_letters_and_allowed_symbols(org) -> None:  # type: ignore[no-untyped-def]
    from apps.catalog.validators import clean_code

    kg = unit("kg")
    Material.objects.bulk_create(
        [
            Material(company=org["a"], code=code, name="x", base_uom=kg, material_type="other")
            for code in GOOD_CODES
        ]
    )
    assert [clean_code(code) for code in GOOD_CODES] == GOOD_CODES
    assert Material.objects.filter(code__in=GOOD_CODES).count() == len(GOOD_CODES)
