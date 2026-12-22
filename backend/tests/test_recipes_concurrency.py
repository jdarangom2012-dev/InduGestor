"""Aprobación y concurrencia en PostgreSQL (revisión arquitectónica del Sprint 05).

- En revisión, la política copiada, el hash y la aprobación solo se escriben al aprobar.
- Escribir un hijo bloquea la versión (``FOR SHARE``): no compite con un envío en curso.
- Clonar bloquea y recarga la fuente: copia lo confirmado por una edición en curso.

Las pruebas concurrentes son deterministas: una transacción toma el bloqueo y espera una señal; la
otra arranca, y la prueba espera a verla bloqueada en PostgreSQL antes de soltar la primera. Sin
las correcciones, la segunda no espera y el resultado cambia.
"""

import threading
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.recipes.models import RecipeComponent, RecipeVersion

from .conftest import make_user
from .recipes_support import line, material, post, recipe, users, version
from .test_recipes_integrity import raises

pytestmark = pytest.mark.django_db


@pytest.fixture
def review(org: dict[str, Any]) -> dict[str, Any]:
    a = org["a"]
    user = make_user("enviador")
    ver = version(recipe(a))
    mats = [material(a, "M1"), material(a, "M2")]
    line(ver, 1, mats[0], "600")
    line(ver, 2, mats[1], "400")
    ver.status = "in_review"
    ver.submitted_by = user
    ver.submitted_at = timezone.now()
    ver.save()
    return {**org, "user": user, "version": ver}


def test_review_cannot_write_approval_fields(review: dict[str, Any]) -> None:
    ver, user = review["version"], review["user"]
    table = "UPDATE recipes_recipeversion SET"
    where = "WHERE id = %s"
    for assignment, params in (
        ("content_hash = %s", ("a" * 64,)),
        ("hash_schema = 1", ()),
        ("policy_snapshot = '{\"require_dual_control\": false}'::jsonb", ()),
        ("approved_by_id = %s", (user.pk,)),
        ("approved_at = now()", ()),
        ("dual_control_applied = false", ()),
    ):
        # Ni sin cambiar de estado, ni al rechazar o devolver a borrador.
        for status in ("in_review", "rejected", "draft"):
            raises(
                "rcp_ver_immutable",
                f"{table} {assignment}, status = '{status}' {where}",
                (*params, ver.pk),
            )
    ver.refresh_from_db()
    assert ver.status == "in_review" and ver.content_hash == "" and ver.approved_by_id is None
    # Solo la transición a aprobada los registra.
    with connection.cursor() as cursor:
        cursor.execute(
            f"{table} status = 'approved', content_hash = %s, hash_schema = 1, "
            "policy_snapshot = '{}'::jsonb, dual_control_applied = true, approved_by_id = %s, "
            "approved_at = now() "
            f"{where}",
            ("b" * 64, user.pk, ver.pk),
        )
    ver.refresh_from_db()
    assert ver.status == "approved" and ver.content_hash == "b" * 64


def test_review_returns_to_draft_by_sql(review: dict[str, Any]) -> None:
    ver = review["version"]
    with connection.cursor() as cursor:
        cursor.execute("UPDATE recipes_recipeversion SET status = 'draft' WHERE id = %s", (ver.pk,))
    ver.refresh_from_db()
    assert ver.status == "draft"
    # El contenido no cambia en la misma transición.
    ver.status = "in_review"
    ver.save()
    raises(
        "rcp_ver_immutable",
        "UPDATE recipes_recipeversion SET status = 'draft', base_quantity = 5 WHERE id = %s",
        (ver.pk,),
    )


# --- Concurrencia -----------------------------------------------------------------------------


def wait_for_lock(timeout: float = 5.0) -> bool:
    """True cuando otra sesión de esta base espera un bloqueo de fila."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0]:
                return True
        time.sleep(0.05)
    return False


def run_pair(
    holder: Callable[[threading.Event, threading.Event], None], contender: Callable[[], Any]
) -> tuple[bool, dict[str, Any]]:
    """``holder`` toma el bloqueo y espera; ``contender`` corre mientras tanto.

    Devuelve si ``contender`` quedó esperando el bloqueo, y su resultado o su error.
    """
    locked, release = threading.Event(), threading.Event()
    outcome: dict[str, Any] = {}

    def hold() -> None:
        try:
            holder(locked, release)
        finally:
            connection.close()

    def contend() -> None:
        try:
            outcome["result"] = contender()
        except Exception as error:  # noqa: BLE001 - se examina en la prueba
            outcome["error"] = error
        finally:
            connection.close()

    first = threading.Thread(target=hold)
    first.start()
    assert locked.wait(10)
    second = threading.Thread(target=contend)
    second.start()
    waited = wait_for_lock()
    release.set()
    first.join(15)
    second.join(15)
    assert not first.is_alive() and not second.is_alive()
    return waited, outcome


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_child_write_waits_for_submit_and_sees_review(org: dict[str, Any]) -> None:
    """Un envío en curso: la línea nueva espera y, al confirmarse el envío, se rechaza."""
    a = org["a"]
    ver = version(recipe(a))
    mats = [material(a, "M1"), material(a, "M2"), material(a, "M3")]
    line(ver, 1, mats[0], "600")
    line(ver, 2, mats[1], "400")
    user = make_user("enviador")

    def submit(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            RecipeVersion.objects.filter(pk=ver.pk).update(
                status="in_review", submitted_by=user, submitted_at=timezone.now()
            )
            locked.set()
            release.wait(10)

    def add_line() -> RecipeComponent:
        with transaction.atomic():
            return line(ver, 3, mats[2], "5")

    waited, outcome = run_pair(submit, add_line)
    assert waited, "la escritura del hijo debió esperar al envío"
    error = outcome.get("error")
    assert isinstance(error, IntegrityError)
    assert error.__cause__.diag.constraint_name == "rcp_child_not_draft"  # type: ignore[union-attr]
    assert RecipeComponent.objects.filter(version=ver).count() == 2
    assert RecipeVersion.objects.get(pk=ver.pk).status == "in_review"


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_submit_waits_for_child_write(org: dict[str, Any]) -> None:
    """Una línea en curso: el envío espera y se confirma con la línea ya incluida."""
    a = org["a"]
    ver = version(recipe(a))
    mats = [material(a, "M1"), material(a, "M2")]
    line(ver, 1, mats[0], "600")
    user = make_user("enviador")

    def add_line(locked: threading.Event, release: threading.Event) -> None:
        with transaction.atomic():
            line(ver, 2, mats[1], "400")
            locked.set()
            release.wait(10)

    def submit() -> int:
        with transaction.atomic():
            RecipeVersion.objects.filter(pk=ver.pk).update(
                status="in_review", submitted_by=user, submitted_at=timezone.now()
            )
            return RecipeComponent.objects.filter(version=ver).count()

    waited, outcome = run_pair(add_line, submit)
    assert waited, "el envío debió esperar a la línea en curso"
    assert outcome == {"result": 2}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_clone_waits_for_edit_and_copies_committed_content(org: dict[str, Any]) -> None:
    ctx = users(org)
    a = org["a"]
    item = recipe(a)
    source = version(item)
    mats = [material(a, "M1"), material(a, "M2")]
    line(source, 1, mats[0], "500")
    line(source, 2, mats[1], "500")

    def edit(locked: threading.Event, release: threading.Event) -> None:
        # Como ``services.replace_components``: bloquea la versión y cambia las líneas.
        with transaction.atomic():
            RecipeVersion.objects.select_for_update().get(pk=source.pk)
            RecipeComponent.objects.filter(version=source, line_no=1).update(quantity=Decimal(600))
            RecipeComponent.objects.filter(version=source, line_no=2).update(quantity=Decimal(400))
            RecipeVersion.objects.filter(pk=source.pk).update(change_summary="Ajuste")
            locked.set()
            release.wait(10)

    def clone() -> Any:
        return post(ctx["form"], f"recipe-versions/{source.pk}/clone/", {})

    waited, outcome = run_pair(edit, clone)
    assert waited, "la clonación debió esperar a la edición en curso"
    response = outcome["result"]
    assert response.status_code == 201, response.json()
    copy = RecipeVersion.objects.get(pk=response.json()["id"])
    quantities = list(copy.components.order_by("line_no").values_list("quantity", flat=True))
    assert quantities == [Decimal(600), Decimal(400)]
    assert copy.cloned_from_id == source.pk and copy.status == "draft"


def test_attachments_total_size_is_limited(org: dict[str, Any], monkeypatch: Any) -> None:
    from apps.recipes import services

    ctx = users(org)
    ver = version(recipe(org["a"]))
    monkeypatch.setattr(services, "ATTACHMENTS_TOTAL_MAX_BYTES", 30)
    path = f"/api/v1/recipe-versions/{ver.pk}/attachments/"

    def upload(name: str, size: int) -> Any:
        from django.core.files.uploadedfile import SimpleUploadedFile

        file = SimpleUploadedFile(name, b"x" * size, content_type="text/plain")
        return ctx["form"].post(path, {"file": file, "document_type": "other"}, format="multipart")

    assert upload("a.txt", 20).status_code == 201
    response = upload("b.txt", 11)
    assert response.status_code == 409 and response.json()["code"] == "attachments_too_large"
    assert upload("c.txt", 10).status_code == 201
