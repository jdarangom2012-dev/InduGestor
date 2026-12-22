"""Cargas simultáneas y frecuencia de carga (revisión 1 del PR 14).

- Sin cupo de análisis en la empresa, la carga responde 409 ``import_in_progress`` al instante.
- Cada empresa tiene sus cupos.
- El cupo se libera al terminar la transacción, también si el análisis falla.
- Cada usuario tiene un límite de cargas por minuto (429).
"""

import threading
import time
from typing import Any

import pytest
from django.db import connection, transaction
from rest_framework.throttling import ScopedRateThrottle

from apps.common.errors import Conflict
from apps.imports import services as import_services
from apps.imports.access import ImportsAccess
from apps.imports.models import ImportBatch

from .conftest import client_for, make_user
from .imports_support import aord_amat_definition, approved_profile, files, masters, sample
from .orders_support import PLANNER, seed_all
from .test_orders_concurrency import fake_request

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def setup_company(company: Any, plant: Any, code: str) -> dict[str, Any]:
    masters(company)
    planner = make_user(f"lim-{code.lower()}", PLANNER, access=((company, plant),))
    version = approved_profile(
        company, aord_amat_definition(duplicate_file="allow_with_reason"), code
    )
    return {"planner": planner, "version": version, "plant": plant, "company": company}


def do_upload(ctx: dict[str, Any], suffix: str) -> ImportBatch:
    header, detail = sample()
    return import_services.upload(
        fake_request(ctx["planner"]),
        ImportsAccess.for_user(ctx["planner"]),
        plant=ctx["plant"],
        version=ctx["version"],
        files=files(header, detail, suffix),
        duplicate_reason="Carga repetida de prueba",
    )


def hold_slots(company_id: Any, count: int, taken: threading.Event, done: threading.Event) -> None:
    """Otra conexión ocupa ``count`` cupos de la empresa hasta que ``done`` se marque."""
    try:
        with transaction.atomic():
            # Los bloqueos consultivos son reentrantes en una misma sesión: se toman por cupo.
            with connection.cursor() as cursor:
                for slot in range(count):
                    cursor.execute(
                        "SELECT pg_advisory_xact_lock(%s, %s)",
                        [
                            import_services._ANALYSIS_LOCK_SPACE,
                            import_services._analysis_slot_key(company_id, slot),
                        ],
                    )
            taken.set()
            done.wait(15)
    finally:
        connection.close()


def test_no_slot_answers_409_at_once_and_other_company_is_isolated(
    org: dict[str, Any], settings: Any
) -> None:
    settings.ORDER_IMPORT_MAX_CONCURRENT = 2
    seed_all()
    a = setup_company(org["a"], org["plant_a1"], "LIMA")
    b = setup_company(org["b"], org["plant_b"], "LIMB")
    taken, done = threading.Event(), threading.Event()
    holder = threading.Thread(target=hold_slots, args=(org["a"].pk, 2, taken, done))
    holder.start()
    try:
        assert taken.wait(10)
        started = time.monotonic()
        with pytest.raises(Conflict) as caught:
            do_upload(a, "1")
        assert caught.value.get_codes() == "import_in_progress"
        assert time.monotonic() - started < 5, "no debe esperar a que se libere un cupo"
        assert not ImportBatch.objects.filter(company=org["a"]).exists()
        # La otra empresa no comparte cupos.
        assert do_upload(b, "1").status == "preview"
    finally:
        done.set()
        holder.join(15)
    # Liberados los cupos, la empresa A vuelve a cargar.
    assert do_upload(a, "2").status == "preview"


def test_one_free_slot_is_enough(org: dict[str, Any], settings: Any) -> None:
    settings.ORDER_IMPORT_MAX_CONCURRENT = 2
    seed_all()
    a = setup_company(org["a"], org["plant_a1"], "LIMC")
    taken, done = threading.Event(), threading.Event()
    holder = threading.Thread(target=hold_slots, args=(org["a"].pk, 1, taken, done))
    holder.start()
    try:
        assert taken.wait(10)
        assert do_upload(a, "1").status == "preview"
    finally:
        done.set()
        holder.join(15)


def test_slot_is_released_after_a_failed_analysis(
    org: dict[str, Any], settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.ORDER_IMPORT_MAX_CONCURRENT = 1
    seed_all()
    a = setup_company(org["a"], org["plant_a1"], "LIMD")

    def broken(*args: Any) -> None:
        raise RuntimeError("fallo simulado del análisis")

    monkeypatch.setattr(import_services, "analyze", broken)
    with pytest.raises(RuntimeError):
        do_upload(a, "1")
    monkeypatch.undo()
    assert not ImportBatch.objects.exists()
    assert do_upload(a, "2").status == "preview"


def test_uploads_per_user_are_rate_limited(
    org: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "import_upload", "2/min")
    seed_all()
    a = setup_company(org["a"], org["plant_a1"], "LIME")
    api = client_for(a["planner"])
    other = client_for(make_user("lim-otro", PLANNER, access=((org["a"], org["plant_a1"]),)))
    header, detail = sample()

    def post(client: Any, suffix: str) -> int:
        body = {
            "plant": str(a["plant"].pk),
            "profile_version": str(a["version"].pk),
            **files(header, detail, suffix),
            "duplicate_reason": "Carga repetida de prueba",
        }
        return client.post("/api/v1/imports/", body, format="multipart").status_code

    assert [post(api, "1"), post(api, "2"), post(api, "3")] == [201, 201, 429]
    # El límite es por usuario: otro planificador sigue pudiendo cargar.
    assert post(other, "4") == 201
    # Consultar lotes no cuenta para el límite de carga.
    assert api.get("/api/v1/imports/").status_code == 200
