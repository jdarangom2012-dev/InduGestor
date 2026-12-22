"""Escalado proporcional en ``Decimal``: factor, redondeo por unidad, residuo y línea de balance."""

from decimal import Decimal
from typing import Any

import pytest

from apps.recipes.scaling import ScaleError, line_percent, scale

from .recipes_support import line, material, recipe, unit, version

pytestmark = pytest.mark.django_db


@pytest.fixture
def base(org: dict[str, Any]) -> dict[str, Any]:
    a = org["a"]
    item = recipe(a)
    return {"a": a, "recipe": item, "mats": [material(a, f"M{i}") for i in range(1, 5)]}


def build(
    base: dict[str, Any], quantities: list[str], balance: int | None = None, **extra: Any
) -> Any:
    ver = version(base["recipe"], **extra)
    for index, qty in enumerate(quantities, start=1):
        line(ver, index, base["mats"][index - 1], qty, is_balance=index == balance)
    return ver, list(ver.components.select_related("material__base_uom", "uom").order_by("line_no"))


def test_proportional_example_1000_to_4000(base: dict[str, Any]) -> None:
    ver, items = build(base, ["600", "350", "50"])
    result = scale(ver, items, Decimal(4000), unit("kg"))
    assert result.factor == 4
    assert [line.quantity for line in result.lines] == [
        Decimal(2400),
        Decimal(1400),
        Decimal(200),
    ]
    assert result.total == Decimal(4000) and result.residual == 0
    assert [line_percent(item, ver) for item in items] == [
        Decimal(60),
        Decimal(35),
        Decimal(5),
    ]


def test_unit_conversion_before_scaling(base: dict[str, Any]) -> None:
    ver, items = build(base, ["600", "350", "50"])
    result = scale(ver, items, Decimal("2.5"), unit("t"))
    assert result.quantity == Decimal(2500)
    assert [line.quantity for line in result.lines] == [
        Decimal(1500),
        Decimal(875),
        Decimal(125),
    ]
    with pytest.raises(ScaleError) as error:
        scale(ver, items, Decimal(1), unit("L"))
    assert error.value.code == "uom_not_convertible"


def test_lines_in_other_units_of_the_same_dimension(base: dict[str, Any]) -> None:
    ver = version(base["recipe"])
    line(ver, 1, base["mats"][0], "999.5")
    line(ver, 2, base["mats"][1], "500", uom=unit("g"))
    items = list(ver.components.select_related("material__base_uom", "uom").order_by("line_no"))
    result = scale(ver, items, Decimal(2000), unit("kg"))
    assert [line.quantity for line in result.lines] == [Decimal(1999), Decimal(1000)]
    assert result.total == Decimal(2000)


def test_residual_without_balance_blocks_outside_tolerance(base: dict[str, Any]) -> None:
    # Tres líneas iguales: 1000/3 kg cada una se redondea a 333,333 y queda un residuo de 0,001.
    ver, items = build(base, ["333.333333", "333.333333", "333.333334"])
    with pytest.raises(ScaleError) as error:
        scale(ver, items, Decimal(1000), unit("kg"))
    assert error.value.code == "rounding_residual_out_of_tolerance"
    assert error.value.data["residual"] == Decimal("0.001")


def test_residual_within_policy_tolerance_is_reported(base: dict[str, Any]) -> None:
    kind = base["recipe"].recipe_type
    kind.sum_tolerance_percent = Decimal("0.01")
    kind.save()
    ver, items = build(base, ["333.333333", "333.333333", "333.333334"])
    result = scale(ver, items, Decimal(1000), unit("kg"))
    assert result.residual == Decimal("0.001") and result.residual_tolerance == Decimal("0.1")
    assert result.balance_line is None
    assert sum(line.adjustment for line in result.lines) == 0


def test_residual_goes_only_to_the_balance_line(base: dict[str, Any]) -> None:
    ver, items = build(base, ["333.333333", "333.333333", "333.333334"], balance=3)
    items[2].upper_tolerance = Decimal(1)  # 1 % de la línea escalada
    result = scale(ver, items, Decimal(1000), unit("kg"))
    assert result.balance_line == 3 and result.residual == 0
    assert [line.quantity for line in result.lines] == [
        Decimal("333.333"),
        Decimal("333.333"),
        Decimal("333.334"),
    ]
    assert [line.adjustment for line in result.lines] == [0, 0, Decimal("0.001")]
    assert result.total == Decimal(1000)


def test_balance_line_out_of_tolerance_blocks(base: dict[str, Any]) -> None:
    ver, items = build(base, ["333.333333", "333.333333", "333.333334"], balance=3)
    # Sin tolerancia en la línea de balance, ni siquiera 1 g de ajuste es admisible.
    with pytest.raises(ScaleError) as error:
        scale(ver, items, Decimal(1000), unit("kg"))
    assert error.value.code == "balance_line_out_of_tolerance"
    items[2].tolerance_mode = "absolute"
    items[2].upper_tolerance = Decimal("0.001")
    assert scale(ver, items, Decimal(1000), unit("kg")).residual == 0


def test_expected_yield_does_not_change_scaling(base: dict[str, Any]) -> None:
    ver, items = build(base, ["600", "400"], expected_yield_percent=Decimal(95))
    result = scale(ver, items, Decimal(1000), unit("kg"))
    assert [line.quantity for line in result.lines] == [Decimal(600), Decimal(400)]


def test_scale_range(base: dict[str, Any]) -> None:
    ver, items = build(
        base, ["600", "400"], min_scale_quantity=Decimal(500), max_scale_quantity=Decimal(5000)
    )
    for value in ("499.999", "5000.001"):
        with pytest.raises(ScaleError) as error:
            scale(ver, items, Decimal(value), unit("kg"))
        assert error.value.code == "quantity_out_of_range"
    assert scale(ver, items, Decimal(5000), unit("kg")).total == Decimal(5000)


def test_tolerance_limits_scale_by_mode(base: dict[str, Any]) -> None:
    ver = version(base["recipe"])
    line(
        ver,
        1,
        base["mats"][0],
        "600",
        tolerance_mode="percentage",
        lower_tolerance=Decimal(1),
        upper_tolerance=Decimal(2),
    )
    line(
        ver,
        2,
        base["mats"][1],
        "400",
        tolerance_mode="absolute",
        lower_tolerance=Decimal("0.5"),
        upper_tolerance=Decimal("0.5"),
    )
    items = list(ver.components.select_related("material__base_uom", "uom").order_by("line_no"))
    result = scale(ver, items, Decimal(2000), unit("kg"))
    first, second = result.lines
    assert (first.lower_limit, first.upper_limit) == (Decimal(12), Decimal(24))
    assert (second.lower_limit, second.upper_limit) == (Decimal("0.5"), Decimal("0.5"))


def test_deterministic(base: dict[str, Any]) -> None:
    ver, items = build(base, ["123.456789", "876.543211"], balance=2)
    items[1].upper_tolerance = Decimal(1)
    items[1].lower_tolerance = Decimal(1)
    results = {
        tuple(line.quantity for line in scale(ver, items, Decimal("777.777"), unit("kg")).lines)
        for _ in range(5)
    }
    assert len(results) == 1
