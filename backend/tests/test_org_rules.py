"""Reglas puras de horarios (sin base de datos)."""

from datetime import time

import pytest

from apps.organization.rules import validate_breaks, window, windows_overlap


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (time(6), time(14), (360, 840)),
        (time(22), time(6), (1320, 1800)),
        (time(0), time(8), (0, 480)),
        (time(18), time(0), (1080, 1440)),
    ],
)
def test_ventana_de_turno_normal_y_nocturno(
    start: time, end: time, expected: tuple[int, int]
) -> None:
    assert window(start, end) == expected


@pytest.mark.parametrize(
    ("a", "b", "overlap"),
    [
        ((time(6), time(14)), (time(14), time(22)), False),  # contiguos
        ((time(6), time(14)), (time(13), time(21)), True),
        ((time(22), time(6)), (time(6), time(14)), False),  # noche y mañana contiguos
        ((time(22), time(6)), (time(5), time(13)), True),  # cruza en la madrugada
        ((time(22), time(6)), (time(21), time(23)), True),
        ((time(23), time(3)), (time(1), time(2)), True),  # contenido después de medianoche
        ((time(0), time(8)), (time(22), time(1)), True),
        ((time(14), time(22)), (time(22), time(6)), False),
    ],
)
def test_solapamiento_en_ciclo_diario(
    a: tuple[time, time], b: tuple[time, time], overlap: bool
) -> None:
    assert windows_overlap(window(*a), window(*b)) is overlap
    assert windows_overlap(window(*b), window(*a)) is overlap


def brk(start: time, end: time) -> dict[str, time]:
    return {"start_time": start, "end_time": end}


def test_descansos_validos_en_turno_nocturno() -> None:
    assert (
        validate_breaks(
            time(22), time(6), [brk(time(23, 30), time(0, 15)), brk(time(2), time(2, 30))]
        )
        == []
    )


def test_descanso_fuera_del_turno() -> None:
    errors = validate_breaks(time(6), time(14), [brk(time(5), time(5, 30))])
    assert [e.index for e in errors] == [0]


def test_descansos_que_se_cruzan() -> None:
    errors = validate_breaks(
        time(6), time(14), [brk(time(10), time(10, 30)), brk(time(10, 15), time(10, 45))]
    )
    assert [e.index for e in errors] == [1]
    assert "descanso 1" in errors[0].message


def test_descanso_sin_duracion() -> None:
    assert validate_breaks(time(6), time(14), [brk(time(9), time(9))])[0].index == 0
