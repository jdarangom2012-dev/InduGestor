"""PostgreSQL rechaza relaciones entre empresas o entre lotes (revisión 1 del PR 14).

Cada relación se intenta romper de cuatro maneras: ``create``, ``bulk_create``, ``update`` (del
QuerySet, sin señales ni validación) y SQL directo. Siempre debe fallar en la base. Cuando el
registro es de solo inserción o tiene identidad inmutable, el disparador correspondiente también
cuenta como rechazo válido para ``update``.
"""

import copy
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import Model
from django.test import RequestFactory

from apps.imports import services as import_services
from apps.imports.access import ImportsAccess
from apps.imports.models import (
    CodeMapping,
    ImportBatch,
    ImportFile,
    ImportMessage,
    ImportProfileVersion,
    StagedOrder,
    StagedOrderLine,
    StoredFile,
)
from apps.orders.models import OrderNumberSequence, ProductionOrder

from .conftest import make_user
from .imports_support import aord_amat_definition, approved_profile, files, masters, sample
from .orders_support import PLANNER, approved_recipe, seed_all, sequence

pytestmark = pytest.mark.django_db


def fake_request(user: Any) -> Any:
    request = RequestFactory().post("/")
    request.user = user
    return request


def upload(company: Any, plant: Any, code: str, suffix: str, confirm: bool = False) -> ImportBatch:
    planner = make_user(f"rel-{code.lower()}-{suffix}", PLANNER, access=((company, plant),))
    version = ImportProfileVersion.objects.filter(profile__code=code).first() or approved_profile(
        company, aord_amat_definition(duplicate_file="allow_with_reason"), code
    )
    access = ImportsAccess.for_user(planner)
    header, detail = sample()
    batch = import_services.upload(
        fake_request(planner),
        access,
        plant=plant,
        version=version,
        files=files(header, detail, suffix),
        duplicate_reason="Carga repetida de prueba",
    )
    if confirm:
        batch = import_services.confirm(fake_request(planner), access, batch)
    return batch


@pytest.fixture
def world(org: dict[str, Any]) -> dict[str, Any]:
    seed_all()
    a, b = org["a"], org["b"]
    masters(a)
    masters(b)
    approved_recipe(a)
    seq_a = sequence(a, org["plant_a1"])
    seq_a2 = sequence(a, org["plant_a2"], "OTR-")
    seq_b = sequence(b, org["plant_b"], "BBB-")
    one = upload(a, org["plant_a1"], "RELA", "1", confirm=True)
    two = upload(a, org["plant_a1"], "RELA", "2")
    other = upload(b, org["plant_b"], "RELB", "1")
    assert one.status == "completed" and two.status == "preview" and other.status == "preview"
    version_a = ImportProfileVersion.objects.get(profile__code="RELA")
    second_profile = approved_profile(a, aord_amat_definition(), "RELA2")
    return {
        "org": org,
        "seq_a": seq_a,
        "seq_a2": seq_a2,
        "seq_b": seq_b,
        "one": one,
        "two": two,
        "other": other,
        "order": ProductionOrder.objects.filter(import_batch_id=one.pk).first(),
        "version_a": version_a,
        "version_other_profile": second_profile,
    }


# (nombre, fila a romper, campo, valor inválido, ajustes para crear una copia, restricciones válidas)
Case = tuple[
    str,
    Callable[[dict[str, Any]], Model],
    str,
    Callable[[dict[str, Any]], Any],
    Callable[[dict[str, Any]], dict[str, Any]],
    set[str],
]


def new_order_fields(w: dict[str, Any]) -> dict[str, Any]:
    tag = uuid.uuid4().hex[:8].upper()
    return {"order_no": f"OPM-{tag}", "external_no": f"X{tag}", "parent": None}


CASES: list[Case] = [
    (
        "orden con secuencia de otra empresa",
        lambda w: w["order"],
        "sequence_id",
        lambda w: w["seq_b"].pk,
        new_order_fields,
        {"ord_order_sequence_same_company_fk", "ord_order_identity", "ord_order_sequence_plant"},
    ),
    (
        "orden con secuencia de otra planta",
        lambda w: w["order"],
        "sequence_id",
        lambda w: w["seq_a2"].pk,
        new_order_fields,
        {"ord_order_sequence_plant", "ord_order_identity"},
    ),
    (
        "orden con lote de otra empresa",
        lambda w: w["order"],
        "import_batch_id",
        lambda w: w["other"].pk,
        new_order_fields,
        {"ord_order_batch_same_company_fk", "ord_order_identity"},
    ),
    (
        "clon de secuencia de otra empresa",
        lambda w: w["seq_a"],
        "cloned_from_id",
        lambda w: w["seq_b"].pk,
        lambda w: {
            "prefix": "CLN-",
            "status": "draft",
            "issued_count": 0,
            "plant": None,
            "scope": "company",
        },
        {"ord_seq_clone_same_company_fk", "ord_seq_immutable"},
    ),
    (
        "archivo con original de otra empresa",
        lambda w: w["one"].files.first(),
        "stored_id",
        lambda w: w["other"].files.first().stored_id,
        lambda w: {"batch": w["two"], "role": "single"},
        {"imp_file_stored_same_company_fk"},
    ),
    (
        "reproceso de un lote de otra empresa",
        lambda w: w["two"],
        "reprocess_of_id",
        lambda w: w["other"].pk,
        lambda w: {},
        {"imp_batch_reprocess_same_company_fk"},
    ),
    (
        "orden en staging con archivo de otro lote",
        lambda w: w["two"].orders.first(),
        "source_file_id",
        lambda w: w["one"].files.first().pk,
        lambda w: {"external_no": f"N{uuid.uuid4().hex[:8]}"},
        {"imp_staged_file_same_batch_fk"},
    ),
    (
        "orden en staging con orden existente de otra empresa",
        lambda w: w["two"].orders.first(),
        "target_order_id",
        lambda w: uuid.uuid4(),
        lambda w: {"external_no": f"N{uuid.uuid4().hex[:8]}"},
        {"imp_staged_target_same_company_fk"},
    ),
    (
        "componente con orden en staging de otro lote",
        lambda w: w["two"].lines.first(),
        "staged_order_id",
        lambda w: w["one"].orders.first().pk,
        lambda w: {},
        {"imp_sline_staged_same_batch_fk"},
    ),
    (
        "componente con archivo de otro lote",
        lambda w: w["two"].lines.first(),
        "source_file_id",
        lambda w: w["one"].files.first().pk,
        lambda w: {},
        {"imp_sline_file_same_batch_fk"},
    ),
    (
        "mensaje con archivo de otro lote",
        lambda w: (
            ImportMessage.objects.filter(batch=w["two"]).first()
            or ImportMessage.objects.create(
                company_id=w["two"].company_id,
                batch=w["two"],
                severity="info",
                code="x",
                message="x",
            )
        ),
        "file_id",
        lambda w: w["one"].files.first().pk,
        lambda w: {},
        {"imp_msg_file_same_batch_fk", "imp_msg_insert_only"},
    ),
    (
        "mensaje con orden en staging de otro lote",
        lambda w: (
            ImportMessage.objects.filter(batch=w["two"]).first()
            or ImportMessage.objects.create(
                company_id=w["two"].company_id,
                batch=w["two"],
                severity="info",
                code="x",
                message="x",
            )
        ),
        "staged_order_id",
        lambda w: w["one"].orders.first().pk,
        lambda w: {},
        {"imp_msg_staged_same_batch_fk", "imp_msg_insert_only"},
    ),
    (
        "clon de versión de otro perfil",
        lambda w: w["version_other_profile"],
        "cloned_from_id",
        lambda w: w["version_a"].pk,
        lambda w: {"version_no": 9, "status": "draft", "approved_by": None, "approved_at": None},
        {"imp_pver_clone_same_profile_fk", "imp_pver_immutable"},
    ),
    (
        "equivalencia con línea de otra empresa",
        lambda w: CodeMapping.objects.filter(company=w["org"]["a"], kind="unit").first(),
        "internal_id",
        lambda w: w["org"]["plant_b"].pk,
        lambda w: {"kind": "plant", "external_code": "PB"},
        {"imp_map_target_company"},
    ),
]


def constraint(error: BaseException) -> str:
    cause = error.__cause__ or error
    return getattr(getattr(cause, "diag", None), "constraint_name", None) or ""


def rejected(action: Callable[[], Any], allowed: set[str]) -> None:
    with pytest.raises(DatabaseError) as caught, transaction.atomic():
        action()
    assert constraint(caught.value) in allowed, (constraint(caught.value), str(caught.value))


def clone(row: Model, field: str, value: Any, extra: dict[str, Any]) -> Model:
    item = copy.copy(row)
    item.pk = uuid.uuid4()
    item._state.adding = True
    for name, new in extra.items():
        setattr(item, name, new)
    setattr(item, field, value)
    return item


@pytest.mark.parametrize("method", ["create", "bulk_create", "update", "sql"])
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_postgresql_rejects_foreign_relations(
    world: dict[str, Any], case: Case, method: str
) -> None:
    _name, get_row, field, bad, extra, allowed = case
    row = get_row(world)
    value = bad(world)
    model = type(row)
    if method == "create":
        rejected(lambda: clone(row, field, value, extra(world)).save(force_insert=True), allowed)
    elif method == "bulk_create":
        rejected(
            lambda: model.objects.bulk_create([clone(row, field, value, extra(world))]), allowed
        )
    elif method == "update":
        rejected(lambda: model.objects.filter(pk=row.pk).update(**{field: value}), allowed)
    else:
        column = model._meta.get_field(field).column

        def run() -> None:
            with connection.cursor() as cursor:
                cursor.execute(
                    f'UPDATE "{model._meta.db_table}" SET "{column}" = %s WHERE id = %s',
                    [value, row.pk],
                )

        rejected(run, allowed)


def test_valid_relations_still_work(world: dict[str, Any]) -> None:
    """Control: los lotes, archivos y órdenes reales cumplen todas las restricciones nuevas."""
    assert StoredFile.objects.count() == ImportFile.objects.count() == 6
    assert StagedOrderLine.objects.filter(batch=world["two"]).exists()
    assert StagedOrder.objects.filter(batch=world["one"], result="created").count() == 2
    assert OrderNumberSequence.objects.get(pk=world["seq_a"].pk).issued_count == 2
