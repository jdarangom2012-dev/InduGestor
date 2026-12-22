"""Importación de órdenes de punta a punta: perfil, carga, vista previa, confirmación y reproceso."""

from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.audit.models import AuditEvent
from apps.imports.models import ImportBatch, StoredFile
from apps.imports.storage import get_storage
from apps.orders.models import OrderRequirement, ProductionOrder

from .imports_support import aord_amat_definition, dtl_line, files, hdr_line, masters, sample
from .orders_support import API, REASON, get, post, sequence, users


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    data = masters(org["a"])
    sequence(org["a"], org["plant_a1"])
    response = post(
        clients["corp"],
        "import-profiles/",
        {
            "company": str(org["a"].pk),
            "code": "ERP-ORD",
            "name": "Órdenes del ERP",
            "source_system": "ERPX",
            "definition": aord_amat_definition(),
        },
    )
    assert response.status_code == 201, response.json()
    profile = response.json()
    version = profile["versions"][0]["id"]
    approved = post(
        clients["corp"], f"import-profile-versions/{version}/approve/", {"reason": REASON}
    )
    assert approved.status_code == 200, approved.json()
    return {**org, **clients, **data, "version": version, "profile": profile["id"]}


def upload(env: dict[str, Any], payload: dict[str, Any], client: str = "plan", **extra: Any) -> Any:
    body = {"plant": str(env["plant_a1"].pk), "profile_version": env["version"], **payload, **extra}
    return env[client].post(f"{API}/imports/", body, format="multipart")


def test_upload_preview_confirm_and_reprocess(env: dict[str, Any]) -> None:
    header, detail = sample()
    response = upload(env, files(header, detail))
    assert response.status_code == 201, response.json()
    batch = response.json()
    assert batch["status"] == "preview", batch
    assert batch["counts"]["new"] == 2
    assert ProductionOrder.objects.count() == 0  # la vista previa no escribe órdenes
    staged = get(env["plan"], f"imports/{batch['id']}/orders/").json()["results"]
    assert [s["comparison"] for s in staged] == ["new", "new"]
    assert staged[1]["data"]["lines"][0]["position"] == "0010"
    confirmed = post(env["plan"], f"imports/{batch['id']}/confirm/")
    assert confirmed.status_code == 200, confirmed.json()
    assert confirmed.json()["status"] == "completed"
    assert confirmed.json()["counts"]["confirm"]["created"] == 2
    orders = ProductionOrder.objects.order_by("external_no")
    assert [o.order_no for o in orders] == ["OPM-00001", "OPM-00002"]
    assert all(o.origin == "file_import" and o.status == "draft" for o in orders)
    assert OrderRequirement.objects.filter(order=orders[1]).count() == 3
    # Confirmar de nuevo es idempotente.
    again = post(env["plan"], f"imports/{batch['id']}/confirm/")
    assert again.status_code == 200
    assert ProductionOrder.objects.count() == 2
    # El mismo archivo se bloquea; reprocesar no duplica.
    blocked = upload(env, files(header, detail))
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "duplicate_file"
    reprocess = upload(
        env, files(header, detail), reprocess_of=batch["id"], duplicate_reason="Reproceso de prueba"
    )
    assert reprocess.status_code == 201, reprocess.json()
    assert reprocess.json()["counts"]["unchanged"] == 2
    post(env["plan"], f"imports/{reprocess.json()['id']}/confirm/")
    assert ProductionOrder.objects.count() == 2
    report = env["plan"].get(f"{API}/imports/{batch['id']}/report.csv")
    assert report.status_code == 200
    assert b"OPM-00001" in report.content
    assert AuditEvent.objects.filter(action="imports.batch_confirmed").count() == 2


def test_errors_block_atomic_batch(env: dict[str, Any]) -> None:
    header = [hdr_line("000000000003", "10.000"), hdr_line("000000000004", "5.000", "99999")]
    detail = [
        dtl_line("000000000003", "0010", "Z0001", "9.000"),  # suma 9 ≠ 10
        dtl_line("000000000004", "0010", "Z0009", "5.000"),  # material sin equivalencia
        dtl_line("000000000005", "0010", "Z0001", "1.000"),  # huérfano
    ]
    response = upload(env, files(header, detail))
    assert response.status_code == 201, response.json()
    batch = response.json()
    assert batch["status"] == "with_errors"
    codes = {
        m["code"] for m in get(env["plan"], f"imports/{batch['id']}/messages/").json()["results"]
    }
    assert {"sum_mismatch", "unknown_product", "unknown_material", "orphan_detail"} <= codes
    assert post(env["plan"], f"imports/{batch['id']}/confirm/").status_code == 409


def test_pairing_and_permissions(env: dict[str, Any]) -> None:
    header, detail = sample()
    payload = files(header, detail)
    payload["detail_file"] = SimpleUploadedFile(
        "DTL_999.txt", payload["detail_file"].read(), "text/plain"
    )
    response = upload(env, payload)
    assert response.status_code == 400
    assert "detail_file" in response.json()["fields"]
    assert upload(env, files(header, detail), client="op").status_code == 403
    assert upload(env, files(header, detail), client="b").status_code == 400


def test_originals_are_encrypted(env: dict[str, Any]) -> None:
    header, detail = sample()
    batch = upload(env, files(header, detail)).json()
    stored = StoredFile.objects.filter(
        pk__in=ImportBatch.objects.get(pk=batch["id"]).files.values("stored")
    )
    for item in stored:
        assert b"HDR_1" not in bytes(item.ciphertext) and b"DTL_1" not in bytes(item.ciphertext)
        assert get_storage().load(item).startswith((b"HDR_1", b"DTL_1"))
