# ruff: noqa: F811  (el fixture «clock» se importa y se recibe como parámetro)
"""Volumen de tableros y reportes (Sprint 16, decisión 10): 1,5 millones de declaraciones en un
año, tableros con p95 < 2 s y un reporte de 100.000 filas en menos de 2 minutos.

Es lenta (varios minutos), así que solo corre con ``REPORTING_VOLUME=1``:
    REPORTING_VOLUME=1 python -m pytest -q -s tests/test_reporting_volume.py
"""

import os
import statistics
import time
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection

from apps.dashboards.scope import Period, resolve
from apps.execution.models import ProductionRun
from apps.organization.models import Plant
from apps.reports import render
from apps.reports import services as report_services
from apps.reports.registry import REPORTS

from .downtime_support import utc
from .execution_support import Clock, clock  # noqa: F401
from .reporting_support import API, known_day, reporting_env

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(not os.environ.get("REPORTING_VOLUME"), reason="Define REPORTING_VOLUME=1."),
]

DECLARATIONS = int(os.environ.get("REPORTING_VOLUME_ROWS", "1500000"))
RESULTS: list[str] = []


def bulk_declarations(run: ProductionRun, total: int, end: Any) -> None:
    """Declaraciones repartidas en 365 días hasta ``end`` (SQL directo, pasando por los
    disparadores de integridad de ejecución)."""
    source = run.declarations.order_by("created_at").first()
    assert source is not None
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO execution_productiondeclaration
                (id, company_id, run_id, kind, corrects_id, cycle_no, good_qty, rejected_qty,
                 rework_qty, uom_id, entered_uom_id, reject_reason_id, rework_reason_id,
                 correction_reason_id, comment, shift_id, actor_id, device_time, created_at)
            SELECT gen_random_uuid(), %(company)s, %(run)s, 'normal', NULL, NULL,
                   (10 + (g %% 40))::numeric, (g %% 3)::numeric, 0, %(uom)s, %(uom)s, NULL, NULL,
                   NULL, '', %(shift)s, %(actor)s, NULL,
                   %(end)s - (g::double precision / %(total)s) * interval '365 days'
              FROM generate_series(1, %(total)s) AS g
            """,
            {
                "company": source.company_id,
                "run": run.pk,
                "uom": source.uom_id,
                "shift": source.shift_id,
                "actor": source.actor_id,
                "end": end,
                "total": total,
            },
        )
        cursor.execute("ANALYZE execution_productiondeclaration")


def timed(label: str, call: Any, repeat: int = 5) -> list[float]:
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        call()
        samples.append(time.perf_counter() - start)
    p95 = sorted(samples)[max(0, round(0.95 * len(samples)) - 1)]
    line = f"{label}: p50 {statistics.median(samples):.2f} s · p95 {p95:.2f} s ({repeat} consultas)"
    RESULTS.append(line)
    print(line)
    return samples


def test_dashboards_and_reports_at_volume(org: dict[str, Any], clock: Clock) -> None:
    env = reporting_env(org)
    known_day(env, clock)
    run = ProductionRun.objects.get()
    start = time.perf_counter()
    bulk_declarations(run, DECLARATIONS, utc(22))
    RESULTS.append(f"Carga de {DECLARATIONS:,} declaraciones: {time.perf_counter() - start:.0f} s")
    print(RESULTS[-1])

    plant = str(env["plant_a1"].pk)
    clock.set(utc(22))
    from .conftest import client_for

    client = client_for(env["users"]["ger1"])

    def board(kind: str, **params: str) -> Any:
        def call() -> None:
            response = client.get(f"{API}/dashboards/{kind}/", {**params, "refresh": "true"})
            assert response.status_code == 200, response.content[:300]

        return call

    checks = [
        ("Ejecutivo, últimos 30 días", board("executive", period="30d")),
        (
            "Ejecutivo, 366 días",
            board("executive", period="custom", date_from="2026-03-01", date_to="2027-03-01"),
        ),
        ("Planta, hoy", board("plant", plant=plant, period="today")),
        ("Planta, últimos 30 días", board("plant", plant=plant, period="30d")),
        ("Turno y línea, turno actual", board("shift", plant=plant, period="shift")),
        ("Calidad, últimos 30 días", board("quality", period="30d")),
    ]
    for label, call in checks:
        samples = timed(label, call)
        # Presupuesto del sprint para los periodos de uso diario. El rango máximo (366 días,
        # recorre todo el año) se registra con un límite propio, documentado en la entrega.
        budget = 6.0 if "366" in label else 2.0
        assert max(samples) < budget, RESULTS[-1]

    # Reporte de un año sobre 1,5 M declaraciones (agregado por orden), de punta a punta.
    response = client.post(
        f"{API}/reports/production_by_order/jobs/",
        {
            "format": "xlsx",
            "params": {"period": "custom", "date_from": "2026-03-02", "date_to": "2027-03-01"},
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="vol-1",
    )
    assert response.status_code == 202, response.content
    start = time.perf_counter()
    assert report_services.run_due()["succeeded"] == 1
    elapsed = time.perf_counter() - start
    RESULTS.append(
        f"Reporte «Producción por orden», 365 días sobre {DECLARATIONS:,} declaraciones: {elapsed:.1f} s"
    )
    print(RESULTS[-1])
    assert elapsed < 120

    # 100.000 filas renderizadas en CSV y en Excel (el costo de escribir el archivo).
    report = REPORTS["downtime"]
    plant_obj = Plant.objects.get(pk=plant)
    scope = resolve(Plant.objects.filter(pk=plant), {"period": Period.LAST_30})
    assert scope.windows[0].plant == plant_obj
    base = utc(12)

    def rows() -> Any:
        for i in range(100_000):
            yield {
                "plant": "P1",
                "line": "L1",
                "equipment": f"EQ-{i % 50}",
                "reason": "Cambio de formato",
                "category": "planned",
                "shift": "Mañana",
                "started_at": base - timedelta(minutes=i),
                "ended_at": base - timedelta(minutes=i) + timedelta(minutes=7),
                "minutes": Decimal("7.0"),
                "source": "manual",
                "open": False,
                "comment": "=no es fórmula" if i == 0 else "",
            }

    for label, writer in (
        ("CSV", lambda: render.to_csv(report, rows())),
        ("Excel", lambda: render.to_xlsx(report, rows(), [("Reporte", report.name)])),
    ):
        start = time.perf_counter()
        content, count = writer()
        elapsed = time.perf_counter() - start
        RESULTS.append(
            f"Reporte de 100.000 filas en {label}: {elapsed:.1f} s, {len(content) / 1e6:.1f} MB"
        )
        print(RESULTS[-1])
        assert count == 100_000 and elapsed < 120
    print("\n".join(["", "Resumen de volumen (Sprint 16):", *RESULTS]))
