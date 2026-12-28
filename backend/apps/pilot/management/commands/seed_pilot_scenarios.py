"""Carga o actualiza el catálogo de escenarios del piloto (idempotente)."""

from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.pilot.models import PilotScenario
from apps.pilot.scenarios import catalog


def seed_pilot_scenarios() -> dict[str, int]:
    items = catalog()
    codes = {item["code"] for item in items}
    created = updated = 0
    with transaction.atomic():
        for item in items:
            code = item.pop("code")
            _, was_created = PilotScenario.objects.update_or_create(
                code=code, defaults={**item, "active": True}
            )
            created += was_created
            updated += not was_created
        retired = PilotScenario.objects.exclude(code__in=codes).update(active=False)
    return {"created": created, "updated": updated, "retired": retired}


class Command(BaseCommand):
    help = "Carga el catálogo de escenarios del piloto por rol."

    def handle(self, *args: Any, **options: Any) -> None:
        result = seed_pilot_scenarios()
        self.stdout.write(
            f"Escenarios: {result['created']} nuevos, {result['updated']} actualizados,"
            f" {result['retired']} retirados."
        )
