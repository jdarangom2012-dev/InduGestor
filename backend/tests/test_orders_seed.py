"""Seeds de órdenes: roles idempotentes y demostración que se importa de punta a punta."""

from typing import Any

import pytest
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.imports.models import ImportProfileVersion
from apps.orders.models import OrderNumberSequence, ProductionOrder
from apps.security.models import RoleAssignment

from .orders_support import API, post

pytestmark = pytest.mark.django_db


def perms(group: str, app: str) -> set[str]:
    return set(
        Group.objects.get(name=group)
        .permissions.filter(content_type__app_label=app)
        .values_list("codename", flat=True)
    )


def test_demo_requires_previous_seeds_and_is_blocked_in_production(settings: Any) -> None:
    with pytest.raises(CommandError, match="seed_recipes_demo"):
        call_command("seed_orders_demo", verbosity=0)
    settings.APP_ENV = "production"
    with pytest.raises(CommandError, match="producción"):
        call_command("seed_orders_demo", verbosity=0)


def test_demo_is_idempotent_and_imports_end_to_end(
    monkeypatch: pytest.MonkeyPatch, client: Any
) -> None:
    password = "x" * 16 + "Aa1!"
    monkeypatch.setenv("DEMO_USER_PASSWORD", password)
    for command in ("seed_organization_demo", "seed_catalog_demo", "seed_recipes_demo"):
        call_command(command, verbosity=0)
    for _ in range(2):
        call_command("seed_orders_demo", verbosity=0)
    assert perms("Planificador", "orders") >= {"view", "create", "release"}
    assert "manage_sequences" not in perms("Planificador", "orders")
    assert OrderNumberSequence.objects.filter(status="active").count() == 1
    assignment = RoleAssignment.objects.get(user__username="planificador.a")
    assert assignment.scope_type == "plant"
    version = ImportProfileVersion.objects.get(profile__code="AORD-DEMO")
    assert version.status == "draft"
    # Aprobada (como lo haría un aprobador), el planificador importa los archivos ficticios.
    version.status = "approved"
    version.approved_at = timezone.now()
    version.approved_by = assignment.user
    version.save()
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(assignment.user)
    header = b"HDR;DEMO-1;40001;10;KG\r\n"
    detail = b"DTL;DEMO-1;0010;M1001;6;KG\r\nDTL;DEMO-1;0020;M1002;4;KG\r\n"
    body = {
        "plant": str(assignment.plant_id),
        "profile_version": str(version.pk),
        "header_file": SimpleUploadedFile("HDR_1.txt", header, "text/plain"),
        "detail_file": SimpleUploadedFile("DTL_1.txt", detail, "text/plain"),
    }
    batch = api.post(f"{API}/imports/", body, format="multipart").json()
    assert batch["status"] == "preview", batch
    assert post(api, f"imports/{batch['id']}/confirm/").json()["status"] == "completed"
    order = ProductionOrder.objects.get(external_no="DEMO-1")
    assert order.order_no == "OPM-00001" and order.requirements.count() == 2
