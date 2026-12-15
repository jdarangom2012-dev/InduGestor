"""Bloqueo por intentos fallidos con contador canónico por cuenta (revisión 2026-12-15).

Usuario, correo y sus variantes de mayúsculas comparten un único contador por cuenta. Un
identificador inexistente tiene su propio contador y la misma respuesta neutral. Las claves de
la caché son HMAC: no contienen usuarios ni correos en texto claro.
"""

import re
from typing import Any

import pytest
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts import lockout
from apps.accounts.models import User

from .conftest import PASSWORD, csrf, login

pytestmark = pytest.mark.django_db
LIMIT = settings.AUTH_LOCKOUT_ATTEMPTS
NEW = "Recuperada-Segura-2027"


def fail(identifier: str) -> Any:
    return login(APIClient(enforce_csrf_checks=True), identifier, "clave-equivocada")


def attempt(identifier: str, password: str = PASSWORD) -> Any:
    return login(APIClient(enforce_csrf_checks=True), identifier, password)


def make(username: str) -> User:
    return User.objects.create_user(
        username=username, email=f"{username}@planta.test", password=PASSWORD
    )


@pytest.fixture
def ana(db: None) -> User:
    return make("ana.lopez")


def test_fallos_alternados_entre_usuario_y_correo_suman_al_mismo_limite(ana: User) -> None:
    identifiers = ["ana.lopez", "ana.lopez@planta.test"]
    codes = [fail(identifiers[i % 2]).status_code for i in range(LIMIT)]
    assert codes == [400] * (LIMIT - 1) + [429]
    assert attempt("ana.lopez").status_code == 429
    assert attempt("ana.lopez@planta.test").status_code == 429


def test_tras_el_limite_por_usuario_el_correo_sigue_bloqueado(ana: User) -> None:
    for _ in range(LIMIT):
        fail("ana.lopez")
    locked = attempt("ana.lopez@planta.test")
    assert locked.status_code == 429 and locked.json()["code"] == "locked"


def test_tras_el_limite_por_correo_el_usuario_sigue_bloqueado(ana: User) -> None:
    for _ in range(LIMIT):
        fail("ana.lopez@planta.test")
    locked = attempt("ana.lopez")
    assert locked.status_code == 429 and locked.json()["code"] == "locked"


def test_las_mayusculas_no_crean_contadores_distintos(ana: User) -> None:
    variants = [
        "ANA.LOPEZ",
        "Ana.Lopez",
        " ana.lopez ",
        "Ana.Lopez@Planta.TEST",
        "ANA.LOPEZ@PLANTA.TEST",
    ]
    keys = {lockout.key_for(v) for v in variants}
    assert keys == {lockout.account_key(ana)}
    for variant in variants[: LIMIT - 1]:
        assert fail(variant).status_code == 400
    assert fail("ana.lopez").status_code == 429
    # Un identificador inexistente también se normaliza: un solo contador.
    assert lockout.key_for("Nadie.Aqui") == lockout.key_for(" nadie.aqui")


def test_dos_usuarios_no_comparten_contador(ana: User) -> None:
    make("bruno.diaz")
    for _ in range(LIMIT):
        fail("ana.lopez")
    assert attempt("ana.lopez").status_code == 429
    assert attempt("bruno.diaz").status_code == 200
    assert lockout.account_key(ana) != lockout.key_for("bruno.diaz")


def test_identificador_inexistente_conserva_la_respuesta_neutral(ana: User) -> None:
    real = [fail("ana.lopez") for _ in range(LIMIT)]
    ghost = [fail("no.existe") for _ in range(LIMIT)]
    assert [r.status_code for r in real] == [r.status_code for r in ghost]
    assert [r.json()["code"] for r in real] == [r.json()["code"] for r in ghost]
    assert [r.json()["message"] for r in real] == [r.json()["message"] for r in ghost]
    # Bloqueado igual que una cuenta real, con o sin contraseña "correcta".
    after = attempt("no.existe")
    assert after.status_code == 429 and after.json() == {
        **after.json(),
        "code": "locked",
        "message": attempt("ana.lopez").json()["message"],
    }
    # El contador del identificador inexistente es distinto del de la cuenta.
    assert lockout.key_for("no.existe") != lockout.account_key(ana)


def test_las_claves_de_la_cache_no_contienen_identificadores_en_claro(ana: User) -> None:
    fail("ana.lopez")
    fail("Ana.Lopez@Planta.test")
    fail("no.existe@planta.test")
    stored = " ".join(str(k) for k in cache._cache)  # type: ignore[attr-defined]
    fails = [k for k in re.findall(r"auth:fails:\S+", stored)]
    assert len(fails) == 2  # uno por la cuenta y uno por el inexistente
    lowered = stored.lower()
    for clear in ("ana.lopez", "planta.test", "no.existe", str(ana.public_id), str(ana.pk) + ":"):
        assert clear not in lowered
    assert all(re.fullmatch(r"auth:fails:(acct|id):[0-9a-f]{64}", k) for k in fails)


def test_login_correcto_limpia_el_contador_de_la_cuenta(ana: User) -> None:
    for _ in range(LIMIT - 1):
        fail("ana.lopez@planta.test")
    assert attempt("ANA.LOPEZ").status_code == 200
    assert cache.get(lockout.account_key(ana)) is None
    # Tras limpiar, vuelve a tener todos los intentos.
    assert [fail("ana.lopez").status_code for _ in range(LIMIT - 1)] == [400] * (LIMIT - 1)


def test_restablecer_la_contrasena_elimina_el_bloqueo(ana: User) -> None:
    for _ in range(LIMIT):
        fail("ana.lopez")
    assert attempt("ana.lopez@planta.test").status_code == 429
    api = APIClient(enforce_csrf_checks=True)
    api.post(
        "/api/v1/auth/password-reset/",
        {"email": "ana.lopez@planta.test"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(api),
    )
    match = re.search(r"uid=([^&\s]+)&token=(\S+)", mail.outbox[-1].body)
    assert match is not None
    done = api.post(
        "/api/v1/auth/password-reset/confirm/",
        {"uid": match.group(1), "token": match.group(2), "new_password": NEW},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(api),
    )
    assert done.status_code == 200, done.json()
    assert cache.get(lockout.account_key(ana)) is None
    assert attempt("ana.lopez", NEW).status_code == 200


def test_mismo_trabajo_de_hash_exista_o_no_la_cuenta(
    ana: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El tiempo de respuesta no distingue cuentas: mismo número de hashes en cada fase."""
    from django.contrib.auth import hashers

    calls: list[str] = []
    for hasher in hashers.get_hashers():
        original = type(hasher).encode

        def encode(self: Any, *args: Any, _original: Any = original, **kwargs: Any) -> Any:
            calls.append("hash")
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(type(hasher), "encode", encode)

    def hashes(identifier: str) -> list[int]:
        counts = []
        for _ in range(LIMIT + 1):  # antes del límite y ya bloqueado
            calls.clear()
            fail(identifier)
            counts.append(len(calls))
        return counts

    real, ghost = hashes("ana.lopez"), hashes("no.existe")
    assert real == ghost
    assert real[0] >= 1 and real[-1] == 0  # bloqueado: ninguno hace hash
