"""Identidad del usuario: public_id, normalización, unicidad sin mayúsculas y estados."""

import threading
import uuid

import pytest
from django.db import IntegrityError, connection, connections, transaction
from rest_framework.test import APIClient

from apps.accounts.models import User

from .conftest import PASSWORD, client_for, login, make_user


@pytest.mark.django_db
def test_public_id_es_uuid_aleatorio_y_el_pk_sigue_entero() -> None:
    a = make_user("uno")
    b = make_user("dos")
    assert isinstance(a.pk, int) and isinstance(b.pk, int)
    assert isinstance(a.public_id, uuid.UUID) and a.public_id.version == 4
    assert a.public_id != b.public_id
    original = a.public_id
    a.first_name = "Cambio"
    a.save()
    a.refresh_from_db()
    assert a.public_id == original  # inmutable en la práctica (editable=False, sin rutas)


@pytest.mark.django_db
def test_me_y_login_exponen_public_id_y_no_el_pk(api: APIClient) -> None:
    user = make_user("perfil")
    response = login(api, "perfil")
    assert response.status_code == 200
    body = api.get("/api/v1/me/").json()
    assert body["id"] == str(user.public_id)
    assert response.json()["id"] == str(user.public_id)
    assert str(user.pk) not in {str(v) for v in body.values() if not isinstance(v, dict)}


@pytest.mark.django_db
def test_usuario_y_correo_se_normalizan() -> None:
    user = User.objects.create_user(
        username="  Ana.Perez ", email=" Ana@Planta.TEST ", password=PASSWORD
    )
    user.first_name = "  ana   maría "
    user.last_name = "pérez  gómez"
    user.save()
    user.refresh_from_db()
    assert user.username == "ana.perez"
    assert user.email == "ana@planta.test"
    assert user.full_name == "ana maría pérez gómez"


@pytest.mark.django_db
def test_la_base_impide_duplicados_sin_distinguir_mayusculas() -> None:
    make_user("duplicado")
    # bulk_create no pasa por save(): la base de datos es la que decide.
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        User.objects.bulk_create(
            [User(username="DUPLICADO", email="otro@planta.test", status="active")]
        )
    # La base no distingue mayúsculas: también responde la restricción única de la columna.
    assert "dbo.accounts_user'" in str(error.value)
    assert "(DUPLICADO)" in str(error.value)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        User.objects.bulk_create(
            [User(username="otro", email="DUPLICADO@planta.test", status="active")]
        )
    assert "(DUPLICADO@planta.test)" in str(error.value)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_unicidad_concurrente_sin_distinguir_mayusculas() -> None:
    """Dos altas simultáneas con el mismo usuario en distinto caso: solo una gana."""
    barrier = threading.Barrier(2)
    results: list[str] = []

    def create(name: str) -> None:
        try:
            barrier.wait(timeout=10)
            with transaction.atomic():
                User.objects.bulk_create(
                    [User(username=name, email=f"{name}@concurrente.test", status="active")]
                )
            results.append("ok")
        except IntegrityError:
            results.append("integrity")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=create, args=(n,)) for n in ("Concurrente", "concurrente")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["integrity", "ok"]
    assert User.objects.filter(username__iexact="concurrente").count() == 1


@pytest.mark.django_db
def test_estado_e_is_active_no_pueden_contradecirse() -> None:
    user = make_user("estado")
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        User.objects.filter(pk=user.pk).update(is_active=False)
    assert "accounts_user_active_matches_status" in str(error.value)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        User.objects.filter(pk=user.pk).update(status="blocked", is_active=False)
    assert "accounts_user_block_has_reason" in str(error.value)


@pytest.mark.django_db
def test_desactivar_con_is_active_es_un_bloqueo_con_motivo() -> None:
    user = make_user("compat")
    user.is_active = False
    user.save()
    user.refresh_from_db()
    assert user.status == User.Status.BLOCKED
    assert user.blocked_at is not None and user.block_reason


@pytest.mark.django_db
def test_bloqueo_temporal_por_intentos_no_cambia_el_estado(api: APIClient) -> None:
    user = make_user("intentos")
    for _ in range(5):
        login(api, "intentos", "mala")
    assert login(api, "intentos").status_code == 429
    user.refresh_from_db()
    assert user.status == User.Status.ACTIVE  # el bloqueo temporal vive en la caché


@pytest.mark.django_db
def test_invitados_y_bloqueados_no_inician_sesion(api: APIClient) -> None:
    invited = make_user("invitada")
    User.objects.filter(pk=invited.pk).update(status="invited", is_active=False)
    blocked = make_user("bloqueada")
    blocked.is_active = False
    blocked.save()
    assert login(api, "invitada").status_code == 400
    assert login(api, "bloqueada").status_code == 400
    assert login(api, "bloqueada").json()["message"] == "Usuario o contraseña incorrectos."


@pytest.mark.django_db
def test_perfil_propio_solo_cambia_campos_no_privilegiados() -> None:
    user = make_user("propio")
    client = client_for(user)
    response = client.patch(
        "/api/v1/me/",
        {
            "first_name": "Ana",
            "last_name": "Ruiz",
            "timezone": "America/Lima",
            "preferred_language": "en",
            "email": "nuevo@planta.test",
            "is_superuser": True,
            "status": "blocked",
        },
        format="json",
    )
    assert response.status_code == 200
    user.refresh_from_db()
    assert (user.first_name, user.timezone, user.preferred_language) == (
        "Ana",
        "America/Lima",
        "en",
    )
    assert user.email == "propio@planta.test" and not user.is_superuser
    assert user.status == User.Status.ACTIVE
    bad = client.patch("/api/v1/me/", {"timezone": "Marte/Base"}, format="json")
    assert bad.status_code == 400 and "timezone" in bad.json()["fields"]


@pytest.mark.django_db
def test_la_tabla_no_guarda_contrasenas_en_claro() -> None:
    make_user("hash")
    with connection.cursor() as cursor:
        cursor.execute("SELECT password FROM accounts_user WHERE username = 'hash'")
        (stored,) = cursor.fetchone()
    assert PASSWORD not in stored and stored.startswith(("pbkdf2_", "argon2", "scrypt"))
