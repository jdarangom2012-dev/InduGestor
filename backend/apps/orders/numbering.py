"""Consecutivos de órdenes: secuencia efectiva por planta, emisión y transición segura.

- Cada planta usa exactamente una secuencia efectiva: su secuencia de planta activa o, si no
  tiene, la corporativa activa de su empresa. Nunca consume ambas.
- Emitir un número bloquea la fila de la secuencia, comprueba que sigue siendo la efectiva y
  avanza el contador en la misma transacción que crea la orden.
- Activar, reemplazar o retirar una secuencia bloquea las secuencias activas de la empresa (y un
  candado consultivo por empresa), comprueba que los próximos números no colisionen con órdenes
  existentes de las plantas afectadas y deja una sola secuencia efectiva por planta. Si hay
  colisión responde 409 sin cambiar nada.
- Retirar nunca renumera órdenes: conservan el número con el que nacieron.
"""

import re
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from django.db import connection
from django.utils import timezone

from apps.common.errors import Conflict
from apps.organization.models import Plant

from .models import (
    OrderNumberSequence,
    ProductionOrder,
    SequenceReset,
    SequenceScope,
    SequenceStatus,
)

NO_SEQUENCE = (
    "no_sequence",
    "La planta no tiene una secuencia de numeración activa (propia ni corporativa).",
)


def lock_company(company_id: UUID) -> None:
    """Candado consultivo de la transacción: serializa los cambios de secuencias de la empresa."""
    key = zlib.crc32(f"orders.sequences.{company_id}".encode())
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [4242, key - (1 << 31)])


def current_year() -> int:
    return timezone.now().year


def effective_sequence(plant: Plant) -> OrderNumberSequence | None:
    own = OrderNumberSequence.objects.filter(
        plant_id=plant.pk, scope=SequenceScope.PLANT, status=SequenceStatus.ACTIVE
    ).first()
    if own is not None:
        return own
    return OrderNumberSequence.objects.filter(
        company_id=plant.company_id, scope=SequenceScope.COMPANY, status=SequenceStatus.ACTIVE
    ).first()


def issue_number(plant: Plant) -> tuple[str, OrderNumberSequence]:
    """Emite el siguiente número de la secuencia efectiva (dentro de la transacción en curso)."""
    for _attempt in range(3):
        found = effective_sequence(plant)
        if found is None:
            raise Conflict(NO_SEQUENCE[1], code=NO_SEQUENCE[0])
        sequence = OrderNumberSequence.objects.select_for_update(of=("self",)).get(pk=found.pk)
        if sequence.status != SequenceStatus.ACTIVE or (
            sequence.scope == SequenceScope.COMPANY and _has_own(plant)
        ):
            continue  # cambió mientras esperaba el bloqueo: se vuelve a resolver
        year = current_year()
        if sequence.reset == SequenceReset.YEARLY and year > (sequence.period_year or 0):
            sequence.period_year = year
            sequence.next_value = 1
        number = sequence.format(sequence.next_value)
        sequence.next_value += 1
        sequence.issued_count += 1
        sequence.save(update_fields=["next_value", "issued_count", "period_year", "updated_at"])
        return number, sequence
    raise Conflict("La numeración cambió mientras se emitía. Reintenta.", code="sequence_changed")


def _has_own(plant: Plant) -> bool:
    return OrderNumberSequence.objects.filter(
        plant_id=plant.pk, scope=SequenceScope.PLANT, status=SequenceStatus.ACTIVE
    ).exists()


# --- Colisiones -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Collision:
    plant_id: UUID
    order_no: str


def _pattern(sequence: OrderNumberSequence) -> re.Pattern[str]:
    prefix = re.escape(sequence.prefix)
    if sequence.reset == SequenceReset.YEARLY:
        return re.compile(rf"^{prefix}(\d{{4}})-(\d+)$")
    return re.compile(rf"^{prefix}()(\d+)$")


def collisions(
    sequence: OrderNumberSequence, plant_ids: Iterable[UUID], limit: int = 5
) -> list[Collision]:
    """Órdenes existentes con un número que la secuencia emitiría desde ``next_value``."""
    plants = list(plant_ids)
    if not plants:
        return []
    pattern = _pattern(sequence)
    year = sequence.period_year
    found: list[Collision] = []
    rows = ProductionOrder.objects.filter(
        company_id=sequence.company_id,
        plant_id__in=plants,
        order_no__startswith=sequence.prefix,
    ).values_list("plant_id", "order_no")
    for plant_id, order_no in rows.iterator():
        match = pattern.match(order_no)
        if match is None:
            continue
        number = match.group(2)
        if str(int(number)).zfill(sequence.padding) != number:
            continue  # otro relleno: la secuencia nunca escribiría ese texto
        if sequence.reset == SequenceReset.YEARLY:
            order_year = int(match.group(1))
            if order_year < (year or 0):
                continue
            if order_year > (year or 0):
                found.append(Collision(plant_id, order_no))  # año futuro: colisionará
                continue
        if int(number) >= sequence.next_value:
            found.append(Collision(plant_id, order_no))
        if len(found) >= limit:
            break
    return found


def plants_using(sequence: OrderNumberSequence) -> list[UUID]:
    """Plantas para las que ``sequence`` sería la efectiva si estuviera activa."""
    if sequence.scope == SequenceScope.PLANT:
        return [sequence.plant_id] if sequence.plant_id else []
    own = OrderNumberSequence.objects.filter(
        company_id=sequence.company_id, scope=SequenceScope.PLANT, status=SequenceStatus.ACTIVE
    ).values("plant_id")
    return list(
        Plant.objects.filter(company_id=sequence.company_id)
        .exclude(pk__in=own)
        .values_list("pk", flat=True)
    )


def ensure_no_collision(sequence: OrderNumberSequence, plant_ids: Iterable[UUID]) -> None:
    found = collisions(sequence, plant_ids)
    if found:
        raise Conflict(
            "Los próximos números de la secuencia coinciden con órdenes existentes "
            f"(por ejemplo {found[0].order_no}). Cambia el prefijo, el siguiente valor o la "
            "configuración.",
            code="sequence_collision",
            fields={"next_value": [c.order_no for c in found]},
        )
