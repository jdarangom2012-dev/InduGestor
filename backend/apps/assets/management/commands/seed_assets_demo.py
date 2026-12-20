"""Recursos industriales de demostración (nunca en producción).

Requiere ``seed_organization_demo``. Asigna los permisos (``seed_assets_roles``) y crea en la
Planta Norte de DEMO-A un ejemplo ficticio completo: tipos, capacidades, árbol de equipos,
nodo, dispositivo y señales, sin publicar. En DEMO-B crea un equipo para demostrar el
aislamiento. Es idempotente y no contiene direcciones, credenciales ni contraseñas.

Crea dos usuarios con contraseña tomada de ``DEMO_USER_PASSWORD`` o generada:

- ``ingenieria.a``: solo Operario en la Planta Norte, para que el administrador corporativo lo
  encuentre (un usuario sin roles no es visible para él). El rol «Ingeniero de automatización»
  se asigna desde Seguridad, con el flujo existente (paso 1 de la demostración).
- ``operario.a``: rol Operario en la Planta Norte.
"""

import os
import secrets
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.assets.integration import mark_plants_dirty
from apps.assets.models import (
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentStateDefinition,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    PlantConfiguration,
    SignalStateMapping,
)
from apps.catalog.models import Dimension, UnitOfMeasure
from apps.organization.models import Area, Company, Plant, ProductionLine
from apps.security.models import Role, RoleAssignment

from .seed_assets_roles import seed_assets_roles

TYPES = {
    # código: (nombre, [(código, nombre, tipo, dimensión, obligatoria, mínimo, máximo)])
    "MEZCLADOR": (
        "Mezclador",
        [
            ("VOL-UTIL", "Volumen útil", "decimal", "volume", True, 1, 5000),
            ("MASA-LOTE", "Masa máxima por lote", "decimal", "mass", True, 1, 5000),
            # Velocidad no tiene dimensión en el catálogo de unidades: la unidad va en el nombre.
            ("VEL-RPM", "Velocidad de agitación (rpm)", "decimal", None, False, 0, 3000),
        ],
    ),
    "TRANSPORTADOR": (
        "Transportador",
        [
            ("LONGITUD", "Longitud", "decimal", "length", True, 0, 200),
            ("VEL-MMIN", "Velocidad máxima (m/min)", "decimal", None, False, 0, 120),
        ],
    ),
    "TANQUE": ("Tanque", [("VOL-UTIL", "Volumen útil", "decimal", "volume", True, 1, 50000)]),
    "EMPACADORA": (
        "Empacadora",
        [
            ("CABEZALES", "Número de cabezales", "integer", None, True, 1, 24),
            ("ACERO-INOX", "Acero inoxidable", "boolean", None, False, None, None),
        ],
    ),
}
EQUIPMENT = [
    # código, nombre, tipo, padre, criticidad, {capacidad: (valor, unidad)}
    (
        "MZ-100",
        "Mezclador principal",
        "MEZCLADOR",
        None,
        "critical",
        {"VOL-UTIL": (800, "L"), "MASA-LOTE": (500, "kg"), "VEL-RPM": (120, None)},
    ),
    ("TQ-101", "Tanque de alimentación", "TANQUE", "MZ-100", "high", {"VOL-UTIL": (1200, "L")}),
    (
        "TR-102",
        "Transportador de descarga",
        "TRANSPORTADOR",
        "MZ-100",
        "medium",
        {"LONGITUD": (12, "m"), "VEL-MMIN": ("18.5", None)},
    ),
    ("EM-103", "Empacadora", "EMPACADORA", None, "high", {"CABEZALES": (4, None)}),
]
USERS = [
    ("ingenieria.a", "Ingeniería de Automatización A", "Operario"),
    ("operario.a", "Operación Planta Norte", "Operario"),
]


class Command(BaseCommand):
    help = "Crea recursos industriales de demostración (requiere seed_organization_demo)."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.APP_ENV == "production":
            raise CommandError("Los datos de demostración no se crean en producción.")
        a = Company.objects.filter(code__iexact="DEMO-A").first()
        b = Company.objects.filter(code__iexact="DEMO-B").first()
        if a is None or b is None:
            raise CommandError("Ejecuta primero seed_organization_demo.")
        with transaction.atomic():
            seed_assets_roles()
            north = Plant.objects.get(company=a, code__iexact="PN")
            created = self.seed(north) + self.seed_other(Plant.objects.get(company=b, code="P1"))
            self.users(a, north)
        self.stdout.write(
            self.style.SUCCESS(f"Recursos de demostración listos ({created} registros nuevos).")
        )

    def types(self, company: Company) -> dict[str, EquipmentType]:
        dimensions = {item.code: item for item in Dimension.objects.all()}
        result = {}
        for code, (name, capabilities) in TYPES.items():
            kind, new = EquipmentType.objects.get_or_create(
                company=company, code=code, defaults={"name": name}
            )
            result[code] = kind
            if not new:
                continue
            for order, (key, label, data, dimension, required, low, high) in enumerate(
                capabilities
            ):
                EquipmentTypeCapability.objects.create(
                    equipment_type=kind,
                    code=key,
                    name=label,
                    data_type=data,
                    unit_dimension=dimensions[dimension] if dimension else None,
                    required=required,
                    minimum_value=low,
                    maximum_value=high,
                    sort_order=order,
                )
        return result

    def seed(self, plant: Plant) -> int:
        if Equipment.objects.filter(plant=plant, code="MZ-100").exists():
            return 0
        types = self.types(plant.company)
        units = {item.code: item for item in UnitOfMeasure.objects.all()}
        line = ProductionLine.objects.select_related("area").get(plant=plant, code="L-01")
        PlantConfiguration.objects.get_or_create(plant=plant)
        equipment: dict[str, Equipment] = {}
        for code, name, kind, parent, criticality, values in EQUIPMENT:
            item = Equipment.objects.create(
                plant=plant,
                area=line.area,
                line=line,
                parent=equipment.get(parent or ""),
                equipment_type=types[kind],
                code=code,
                name=name,
                criticality=criticality,
                manufacturer="Fabricante ficticio",
            )
            equipment[code] = item
            definitions = {d.code: d for d in types[kind].capabilities.all()}
            for key, (value, unit) in values.items():  # type: ignore[attr-defined]
                EquipmentCapabilityValue.objects.create(
                    equipment=item,
                    definition=definitions[key],
                    equipment_type=types[kind],
                    value_number=Decimal(str(value)),
                    uom=units[unit] if unit else None,
                )
            if code != "EM-103":  # La empacadora queda en borrador.
                item.lifecycle_status = "active"
                item.save()
        node = EdgeNodeDefinition.objects.create(
            plant=plant,
            code="EDGE-01",
            name="Nodo edge de mezcla",
            location_description="Cuarto eléctrico de la línea 1",
            lifecycle_status="installed",
        )
        device = DeviceDefinition.objects.create(
            plant=plant,
            edge_node=node,
            code="CTRL-MZ",
            name="Controlador del mezclador",
            planned_driver="simulator",
            connection_profile_ref="demo/mezcla-01",
            profile_revision=1,
            lifecycle_status="active",
        )
        mixer = equipment["MZ-100"]
        EquipmentDeviceAssociation.objects.create(
            plant=plant, equipment=mixer, device=device, role="primary"
        )
        signals = [
            ("TEMP", "Temperatura del producto", "measurement", "decimal", "degC", False),
            ("ESTADO", "Estado del mezclador", "state", "integer", None, False),
            ("ARRANQUE", "Solicitud de arranque", "command_request", "boolean", None, True),
        ]
        created: dict[str, LogicalSignal] = {}
        for code, name, purpose, data, unit, writable in signals:
            created[code] = LogicalSignal.objects.create(
                plant=plant,
                equipment=mixer,
                device_definition=device,
                code=code,
                name=name,
                purpose=purpose,
                data_type=data,
                uom=units[unit] if unit else None,
                writable_requested=writable,
            )
        for raw, state in (("0", "stopped"), ("1", "running"), ("2", "fault")):
            SignalStateMapping.objects.create(
                logical_signal=created["ESTADO"],
                raw_value=raw,
                state_definition=EquipmentStateDefinition.objects.get(code=state),
            )
        mark_plants_dirty(Plant.objects.filter(pk=plant.pk).values("pk"))
        return len(types) + len(equipment) + len(created) + 2

    def seed_other(self, plant: Plant) -> int:
        kind, _ = EquipmentType.objects.get_or_create(
            company=plant.company, code="TANQUE", defaults={"name": "Tanque"}
        )
        _, new = Equipment.objects.get_or_create(
            plant=plant,
            code="SECRETO-B",
            defaults={
                "name": "Equipo exclusivo de DEMO-B",
                "equipment_type": kind,
                "area": Area.objects.get(plant=plant, code="PROD"),
            },
        )
        return int(new)

    def users(self, company: Company, plant: Plant) -> None:
        shared = os.environ.get("DEMO_USER_PASSWORD")
        for username, full_name, role_name in USERS:
            user = User.objects.filter(username=username).first()
            if user is None:
                password = shared or secrets.token_urlsafe(12)
                user = User(
                    username=username, email=f"{username}@indugestor.test", full_name=full_name
                )
                user.set_password(password)
                user.save()
                self.stdout.write(f"  usuario: {username}")
                if not shared:
                    self.stdout.write(f"  contraseña (solo se muestra ahora): {password}")
            role = Role.objects.get(group__name=role_name)
            if not RoleAssignment.objects.filter(
                user=user, role=role, plant=plant, status="active"
            ).exists():
                RoleAssignment.objects.create(
                    user=user,
                    role=role,
                    company=company,
                    plant=plant,
                    scope_type="plant",
                    valid_from=timezone.now(),
                )
