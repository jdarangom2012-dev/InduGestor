"""Expresiones regulares seguras para perfiles de importación.

El motor de Python retrocede; un patrón malicioso puede tardar exponencialmente. Por eso un
patrón de perfil se valida al guardarlo y se rechaza si contiene construcciones que permiten
retroceso catastrófico o que no son necesarias para validar códigos y nombres de archivo:

- referencias hacia atrás, búsquedas hacia delante o atrás, condicionales y grupos atómicos;
- cuantificadores anidados (``(a+)+``, ``(a*)*``) y alternativas dentro de un grupo repetido;
- más de dos repeticiones sin límite en todo el patrón.

Además se limita el largo del patrón y del texto evaluado. Con estas reglas el tiempo de
evaluación es polinómico de grado bajo sobre textos de 1000 caracteres como máximo.
"""

import re
from functools import lru_cache
from typing import Any

try:  # Python 3.11+
    import re._constants as sre_constants  # type: ignore[import-not-found]
    import re._parser as sre_parse  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    import sre_constants  # type: ignore[no-redef]
    import sre_parse  # type: ignore[no-redef]

PATTERN_MAX = 200
INPUT_MAX = 1000
UNBOUNDED_MAX = 2
_MAXREPEAT = sre_constants.MAXREPEAT
_REPEATS = {
    sre_constants.MAX_REPEAT,
    sre_constants.MIN_REPEAT,
    getattr(sre_constants, "POSSESSIVE_REPEAT", sre_constants.MAX_REPEAT),
}
_FORBIDDEN = {
    sre_constants.GROUPREF: "referencias hacia atrás",
    sre_constants.ASSERT: "búsquedas hacia delante o hacia atrás",
    sre_constants.ASSERT_NOT: "búsquedas hacia delante o hacia atrás",
    sre_constants.GROUPREF_EXISTS: "condicionales",
}
_ATOMIC = getattr(sre_constants, "ATOMIC_GROUP", None)


class UnsafePattern(ValueError):
    pass


def _walk(items: Any, counter: list[int]) -> None:
    for op, value in items:
        if op in _FORBIDDEN:
            raise UnsafePattern(f"El patrón no admite {_FORBIDDEN[op]}.")
        if _ATOMIC is not None and op == _ATOMIC:
            raise UnsafePattern("El patrón no admite grupos atómicos.")
        if op in _REPEATS:
            _low, high, sub = value
            if high == _MAXREPEAT:
                counter[0] += 1
            # ``(x+)?`` es seguro; ``(x+)+``, ``(a|b)*`` o ``(a|aa){1,30}`` no.
            if high > 1 and _has_repeat_or_branch(sub):
                raise UnsafePattern(
                    "El patrón no admite repetir un grupo con cuantificadores o alternativas."
                )
            _walk(sub, counter)
        elif op == sre_constants.SUBPATTERN:
            _walk(value[-1], counter)
        elif op == sre_constants.BRANCH:
            for branch in value[1]:
                _walk(branch, counter)


def _has_repeat_or_branch(items: Any) -> bool:
    for op, value in items:
        if op in _REPEATS or op == sre_constants.BRANCH:
            return True
        if op == sre_constants.SUBPATTERN and _has_repeat_or_branch(value[-1]):
            return True
    return False


def check(pattern: object) -> str:
    """Valida un patrón de perfil. Devuelve el patrón o lanza ``UnsafePattern``."""
    if not isinstance(pattern, str) or not pattern:
        raise UnsafePattern("Escribe el patrón como texto.")
    if len(pattern) > PATTERN_MAX:
        raise UnsafePattern(f"El patrón admite hasta {PATTERN_MAX} caracteres.")
    try:
        parsed = sre_parse.parse(pattern)
        re.compile(pattern)
    except (re.error, RecursionError, OverflowError) as error:
        raise UnsafePattern(f"El patrón no es válido: {error}.") from None
    counter = [0]
    _walk(parsed, counter)
    if counter[0] > UNBOUNDED_MAX:
        raise UnsafePattern(
            f"El patrón admite hasta {UNBOUNDED_MAX} repeticiones sin límite (*, + o {{n,}})."
        )
    return pattern


@lru_cache(maxsize=256)
def compiled(pattern: str) -> re.Pattern[str]:
    return re.compile(check(pattern))


def fullmatch(pattern: str, text: str) -> re.Match[str] | None:
    if len(text) > INPUT_MAX:
        return None
    return compiled(pattern).fullmatch(text)
