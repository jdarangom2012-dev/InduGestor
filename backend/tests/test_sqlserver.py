"""SQL Server del cliente (ADR-0013): configuración en Jazzmin, lectura y límites.

Las pruebas usan un lector simulado. Las de ``test_real_*`` hablan con un SQL Server de verdad y
solo corren con ``IG_TEST_SQLSERVER=host:puerto:contraseña_de_sa`` (contenedor desechable).
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product
from apps.integrations import mapping, services, sqlserver, sqlsync
from apps.integrations.models import (
    IntegrationDefinition,
    IntegrationMessage,
    SqlServerConnection,
    SqlServerRecord,
    SqlServerRun,
)
from apps.orders.models import OrderStatus, ProductionOrder

from .integrations_support import API, setup

pytestmark = pytest.mark.django_db
PASSWORD = "Lectura-Ficticia-2027!"
VIEWS = {
    "orders_view": "dbo.vw_IG_Ordenes",
    "components_view": "dbo.vw_IG_Componentes",
    "materials_view": "dbo.vw_IG_Materiales",
    "products_view": "vw_IG_Productos",
}
COLUMNS = {
    "order__external_no": "NumOrden",
    "order__product_code": "CodProducto",
    "order__quantity": "Cantidad",
    "order__uom": "Unidad",
    "order__planned_start": "Inicio",
    "order__planned_end": "Fin",
    "component__external_no": "NumOrden",
    "component__material_code": "CodMaterial",
    "component__quantity": "Cantidad",
    "component__uom": "Unidad",
    "component__position": "Posicion",
    "material__code": "Codigo",
    "material__name": "Nombre",
    "material__base_uom": "=kg",
    "material__material_type": "=Materia prima",
    "material__active": "Activo",
    "product__code": "Código producto",
    "product__name": "Nombre",
    "product__base_uom": "Unidad",
}


def tables() -> dict[str, list[dict[str, Any]]]:
    return {
        "dbo.vw_IG_Ordenes": [
            {
                "NumOrden": "OP-1 ",
                "CodProducto": "PT-01",
                "Cantidad": Decimal("1000.000"),
                "Unidad": "KG",
                "Inicio": datetime(2027, 1, 18, 6, 0),
                "Fin": datetime(2027, 1, 18, 14, 0),
            },
            {
                "NumOrden": "OP-2",
                "CodProducto": "PT-01",
                "Cantidad": Decimal("500.5"),
                "Unidad": "KG",
                "Inicio": None,
                "Fin": None,
            },
        ],
        "dbo.vw_IG_Componentes": [
            {
                "NumOrden": "OP-1",
                "CodMaterial": "MP-02",
                "Cantidad": 400.0,
                "Unidad": "KG",
                "Posicion": 20,
            },
            {
                "NumOrden": "OP-1",
                "CodMaterial": "MP-01",
                "Cantidad": 600.0,
                "Unidad": "KG",
                "Posicion": 10,
            },
            {
                "NumOrden": "OP-2",
                "CodMaterial": "MP-01",
                "Cantidad": 500.5,
                "Unidad": "KG",
                "Posicion": 10,
            },
        ],
        "dbo.vw_IG_Materiales": [
            {"Codigo": "MP-01", "Nombre": "Maíz amarillo", "Activo": True},
            {"Codigo": "MP-02", "Nombre": "Torta de soya", "Activo": True},
        ],
        "vw_IG_Productos": [
            {"Código producto": "PT-01", "Nombre": "Alimento lechero", "Unidad": "KG"}
        ],
    }


class FakeReader(sqlserver.Reader):
    def __init__(self, server: FakeServer) -> None:
        self.server = server

    def can_write(self) -> bool:
        return self.server.writable

    def can_write_view(self, view: str) -> bool:
        return False

    def columns(self, view: str) -> list[str]:
        if view not in self.server.tables:
            raise sqlserver.SqlError("view", f"La vista «{view}» no existe.")
        rows = self.server.tables[view]
        return list(rows[0]) if rows else self.server.empty_columns

    def _all(self, sql: str, params: Any = None) -> list[tuple[Any, ...]]:
        self.server.queries.append(sql)
        for view, rows in self.server.tables.items():
            if sql.endswith(f"FROM {sqlserver.quote_view(view)}"):
                names = sql.split(") ", 1)[1].rsplit(" FROM ", 1)[0]
                columns = [n.strip("[]") for n in names.split(", ")]
                return [tuple(row[c] for c in columns) for row in rows]
        raise AssertionError(sql)


class FakeServer:
    def __init__(self) -> None:
        self.tables = tables()
        self.writable = False
        self.down: sqlserver.SqlError | None = None
        self.queries: list[str] = []
        self.empty_columns: list[str] = []

    @contextmanager
    def connect(self, connection: Any, timeout: int = 30) -> Any:
        assert sqlserver._password(connection) == PASSWORD
        if self.down:
            raise self.down
        yield FakeReader(self)


@pytest.fixture
def server(monkeypatch: Any) -> FakeServer:
    fake = FakeServer()
    monkeypatch.setattr(sqlserver, "connect", fake.connect)
    return fake


@pytest.fixture
def world(org: dict[str, Any], monkeypatch: Any) -> dict[str, Any]:
    data = setup(org, monkeypatch)
    for name in ("int", "sup", "other"):
        user = data["people"][name]
        user.is_staff = True
        user.save(update_fields=["is_staff"])
    return data


def staff(user: Any) -> Client:
    client = Client()
    client.force_login(user)
    return client


ADD = "admin:integrations_sqlserverconnection_add"
CHANGE = "admin:integrations_sqlserverconnection_change"


def form(world: dict[str, Any], **extra: Any) -> dict[str, Any]:
    data = {
        "company": str(world["a"].pk),
        "plant": str(world["plant_a1"].pk),
        "code": "SQL-ERP",
        "name": "ERP ficticio en SQL Server",
        "system": "ERPSQL",
        "host": "192.0.2.10",
        "port": "1433",
        "database": "ERPDEMO",
        "username": "indugestor_lectura",
        "password": PASSWORD,
        "timezone": "America/Bogota",
        "interval_minutes": "5",
        "max_rows": "5000",
        "notes": "",
        **VIEWS,
        **COLUMNS,
        **extra,
    }
    return {k: v for k, v in data.items() if v is not None}


def errors(response: Any) -> dict[str, Any]:
    return dict(response.context["adminform"].form.errors) if response.context else {}


def create(world: dict[str, Any], **extra: Any) -> SqlServerConnection:
    response = staff(world["people"]["int"]).post(reverse(ADD), form(world, **extra))
    assert response.status_code == 302, errors(response)
    return SqlServerConnection.objects.select_related("integration").get(
        integration__code=extra.get("code", "SQL-ERP")
    )


def change(world: dict[str, Any], connection: SqlServerConnection, **extra: Any) -> Any:
    data = form(world, password="", **extra)
    return staff(world["people"]["int"]).post(
        reverse(CHANGE, args=[connection.pk]), data, follow=True
    )


def activate(world: dict[str, Any]) -> SqlServerConnection:
    connection = create(world)
    change(world, connection, is_active="on")
    connection = SqlServerConnection.objects.select_related("integration").get(pk=connection.pk)
    assert connection.integration.is_active
    return connection


def again(connection: SqlServerConnection) -> SqlServerRun:
    SqlServerConnection.objects.filter(pk=connection.pk).update(next_run_at=timezone.now())
    assert sqlsync.run_due()["sql_runs"] == 1
    return SqlServerRun.objects.filter(connection=connection).first()  # type: ignore[return-value]


# Configuración en Jazzmin --------------------------------------------------------------------


def test_create_from_jazzmin_hides_the_password(world: Any, server: Any) -> None:
    connection = create(world)
    integration = connection.integration
    assert (integration.type, integration.direction, integration.is_active) == (
        "sqlserver",
        "inbound",
        False,
    )
    assert PASSWORD.encode() not in bytes(connection.password_cipher)
    assert connection.columns["material"]["base_uom"] == "=kg"
    page = staff(world["people"]["int"]).get(reverse(CHANGE, args=[connection.pk]))
    text = page.content.decode()
    assert PASSWORD not in text
    assert "Probar conexión" in text and "Leer ahora" not in text
    assert PASSWORD not in str(list(AuditEvent.objects.values_list("changes", "details")))
    assert not server.queries  # crear no habla con el servidor


@pytest.mark.parametrize(
    ("extra", "field"),
    [
        ({"host": "tcp://x"}, "host"),
        ({"host": "ERP\\SQLEXPRESS"}, "host"),
        ({"port": "70000"}, "port"),
        ({"interval_minutes": "0"}, "interval_minutes"),
        ({"max_rows": "20001"}, "max_rows"),
        ({"orders_view": "otra.dbo.vista"}, "orders_view"),
        ({"orders_view": "vw; DROP TABLE x"}, "orders_view"),
        ({"order__quantity": "Cantidad] FROM x --"}, "order__quantity"),
        ({"order__quantity": ""}, "order__quantity"),
        ({"order__external_no": "=1"}, "order__external_no"),
        ({"material__base_uom": "="}, "material__base_uom"),
        ({"plant": ""}, "order__plant_code"),
        ({"password": ""}, "password"),
        (dict.fromkeys(VIEWS, ""), "orders_view"),
        ({"orders_view": ""}, "components_view"),
    ],
)
def test_form_rejects(world: Any, extra: dict[str, str], field: str) -> None:
    response = staff(world["people"]["int"]).post(reverse(ADD), form(world, **extra))
    assert response.status_code == 200
    assert field in errors(response)
    assert not SqlServerConnection.objects.exists()


def test_duplicate_system_is_explained(world: Any, server: Any) -> None:
    create(world)
    response = staff(world["people"]["int"]).post(
        reverse(ADD), form(world, code="SQL-2"), follow=True
    )
    assert "Ya existe una integración" in response.content.decode()
    assert SqlServerConnection.objects.count() == 1


def test_only_who_manages_the_company(world: Any, server: Any) -> None:
    connection = create(world)
    url = reverse(CHANGE, args=[connection.pk])
    assert staff(world["people"]["sup"]).get(reverse(ADD)).status_code == 403
    assert staff(world["people"]["other"]).get(url).status_code == 302  # no existe para B
    response = staff(world["people"]["other"]).post(reverse(ADD), form(world))
    assert "company" in errors(response)
    delete = reverse("admin:integrations_sqlserverconnection_delete", args=[connection.pk])
    assert staff(world["people"]["int"]).get(delete).status_code == 403


def test_new_server_asks_for_the_password_again(world: Any, server: Any) -> None:
    connection = create(world)
    response = change(world, connection, host="198.51.100.7")
    assert "password" in errors(response)
    response = change(world, connection, name="Otro nombre", interval_minutes="10")
    connection.refresh_from_db()
    assert (connection.host, connection.interval_minutes) == ("192.0.2.10", 10)
    assert sqlserver._password(connection) == PASSWORD
    # Un cambio directo en la base tampoco sirve para llevarse la contraseña a otro servidor.
    connection.host = "198.51.100.7"
    with pytest.raises(sqlserver.SqlError):
        sqlserver._password(connection)


def test_button_tests_the_connection(world: Any, server: Any) -> None:
    connection = create(world)
    text = change(world, connection, _test="1").content.decode()
    assert "la conexión va cifrada" in text and "solo lectura" in text
    server.tables["dbo.vw_IG_Ordenes"][0].pop("Cantidad")
    text = change(world, connection, _test="1").content.decode()
    assert "falta la columna «Cantidad»" in text
    assert AuditEvent.objects.filter(action="integrations.tested", outcome="failure").count() == 1


def test_activation_needs_a_read_only_user(world: Any, server: Any) -> None:
    connection = create(world)
    server.writable = True
    text = change(world, connection, is_active="on").content.decode()
    assert "sigue inactiva" in text and "puede modificar la base" in text
    assert not IntegrationDefinition.objects.get(pk=connection.integration_id).is_active
    server.writable = False
    change(world, connection, is_active="on")
    assert IntegrationDefinition.objects.get(pk=connection.integration_id).is_active


def test_api_does_not_configure_it(world: Any, server: Any) -> None:
    connection = create(world)
    client, url = world["int"], f"{API}/integrations/{connection.integration_id}/"
    body = {
        "company": str(world["a"].pk),
        "code": "X-1",
        "name": "x",
        "type": "sqlserver",
        "direction": "inbound",
        "system": "X1",
    }
    assert client.post(f"{API}/integrations/", body, format="json").status_code == 400
    assert client.patch(url, {"name": "y"}, format="json").status_code == 409
    assert client.post(f"{url}key/", {}, format="json").status_code == 409
    assert client.post(f"{url}enable/", {}, format="json").status_code == 200
    assert client.post(f"{url}test/", {}, format="json").json()["ok"] is True


# Lectura -------------------------------------------------------------------------------------


def test_reads_masters_and_orders_as_drafts(world: Any, server: Any) -> None:
    connection = activate(world)
    call_command("run_integrations")
    run = SqlServerRun.objects.get()
    assert (run.status, run.trigger) == ("ok", "schedule"), run.problems
    assert run.counts["processed"] == 5
    assert Material.objects.get(code="MP-01").material_type == "raw_material"
    assert Product.objects.get(code="PT-01").name == "Alimento lechero"
    order = ProductionOrder.objects.get(external_no="OP-1")
    assert (order.status, order.source_system, order.origin) == ("draft", "ERPSQL", "integration")
    assert order.planned_quantity == 1000
    assert order.planned_start == datetime(2027, 1, 18, 11, 0, tzinfo=UTC)
    assert [r.material.code for r in order.requirements.order_by("line_no")] == [
        "MP-01",
        "MP-02",
    ]
    assert set(IntegrationMessage.objects.values_list("source", flat=True)) == {"sqlserver"}
    connection.refresh_from_db()
    assert connection.next_run_at == run.started_at + timedelta(minutes=5)
    assert all(q.startswith("SELECT TOP (") for q in server.queries)


def test_unchanged_does_nothing_and_every_change_applies(world: Any, server: Any) -> None:
    connection = activate(world)
    again(connection)
    server.tables["dbo.vw_IG_Componentes"].reverse()  # otro orden no es un cambio
    run = again(connection)
    assert run.counts["unchanged"] == 5 and "processed" not in run.counts
    assert IntegrationMessage.objects.count() == 5
    material = server.tables["dbo.vw_IG_Materiales"][0]
    for name in ("Maíz blanco", "Maíz amarillo"):  # va y vuelve
        material["Nombre"] = name
        assert again(connection).counts["processed"] == 1
        assert Material.objects.get(code="MP-01").name == name
    reads = AuditEvent.objects.filter(action="integrations.sql_read")
    assert reads.count() == 3  # la lectura sin novedad solo queda en su historial


def test_missing_rows_are_kept(world: Any, server: Any) -> None:
    connection = activate(world)
    again(connection)
    server.tables["dbo.vw_IG_Ordenes"].pop()
    again(connection)
    assert ProductionOrder.objects.filter(external_no="OP-2", status="draft").exists()


def test_released_order_is_not_touched(world: Any, server: Any) -> None:
    connection = activate(world)
    again(connection)
    ProductionOrder.objects.filter(external_no="OP-1").update(status=OrderStatus.CANCELLED)
    server.tables["dbo.vw_IG_Ordenes"][0]["Cantidad"] = Decimal(2000)
    run = again(connection)
    assert (run.status, run.counts["rejected"]) == ("partial", 1)
    assert ProductionOrder.objects.get(external_no="OP-1").planned_quantity == 1000
    assert again(connection).counts["unchanged"] == 5  # no insiste


def test_missing_code_is_retried_by_itself(world: Any, server: Any) -> None:
    connection = activate(world)
    products = server.tables["vw_IG_Productos"]
    product = products[0]
    server.tables["vw_IG_Productos"] = []
    server.empty_columns = list(product)
    assert again(connection).counts["rejected"] == 2
    server.tables["vw_IG_Productos"] = [product]
    assert again(connection).counts["processed"] == 1  # el producto; la orden espera su hora
    SqlServerRecord.objects.update(updated_at=timezone.now() - timedelta(hours=2))
    assert again(connection).counts["processed"] == 2
    assert ProductionOrder.objects.count() == 2


def test_old_version_does_not_overwrite(world: Any, server: Any) -> None:
    connection = activate(world)
    row = server.tables["dbo.vw_IG_Ordenes"][0]
    row["CodProducto"] = "NO-EXISTE"
    again(connection)
    old = IntegrationMessage.objects.get(message_type="order", status="rejected")
    row["CodProducto"], row["Cantidad"] = "PT-01", Decimal(700)
    again(connection)
    Product.objects.filter(code="PT-01").update(code="NO-EXISTE")
    request = services.context_request("c-1", world["people"]["int"])
    assert services.retry(request, old, "prueba de versión vieja").status == "rejected"
    assert ProductionOrder.objects.get(external_no="OP-1").planned_quantity == 700


def test_repeated_and_empty_keys_are_reported(world: Any, server: Any) -> None:
    connection = activate(world)
    materials = server.tables["dbo.vw_IG_Materiales"]
    materials += [{**materials[0], "Nombre": "Otro"}, {**materials[1]}, {**materials[1]}]
    materials.append({"Codigo": None, "Nombre": "Sin código", "Activo": True})
    run = again(connection)
    assert (run.status, run.counts["skipped"]) == ("partial", 2)
    assert "«MP-01» viene repetido" in " ".join(run.problems)
    assert not Material.objects.filter(code="MP-01").exists()
    assert Material.objects.filter(code="MP-02").exists()


def test_too_many_rows_reads_nothing(world: Any, server: Any) -> None:
    connection = activate(world)
    SqlServerConnection.objects.filter(pk=connection.pk).update(max_rows=1)
    run = again(connection)
    assert run.status == "error" and "más de 1 filas" in run.problems[0]
    assert not IntegrationMessage.objects.exists()


def test_failure_backs_off_and_spares_the_others(world: Any, server: Any) -> None:
    connection = activate(world)
    server.down = sqlserver.SqlError("unreachable", "No hay respuesta del servidor.")
    waits = []
    for _ in range(6):
        run = again(connection)
        connection.refresh_from_db()
        waits.append((connection.next_run_at - run.started_at).total_seconds() / 60)
    assert waits == [5, 10, 20, 40, 60, 60]
    assert (connection.last_status, connection.failures) == ("error", 6)
    assert AuditEvent.objects.filter(action="integrations.sql_read").count() == 1
    server.down = None
    assert again(connection).status == "ok"
    connection.refresh_from_db()
    assert (connection.failures, connection.last_error) == (0, "")


def test_user_that_became_writer_stops_reading(world: Any, server: Any) -> None:
    connection = activate(world)
    server.writable = True
    assert again(connection).status == "error"
    assert not IntegrationMessage.objects.exists()


def test_read_now_and_inactive(world: Any, server: Any) -> None:
    connection = activate(world)
    again(connection)
    assert sqlsync.run_due()["sql_runs"] == 0  # todavía no toca
    change(world, connection, is_active="on", _read="1")
    assert sqlsync.run_due()["sql_runs"] == 1
    run = SqlServerRun.objects.first()
    assert run is not None and (run.trigger, run.actor) == ("manual", world["people"]["int"])
    page = staff(world["people"]["int"]).get(reverse(CHANGE, args=[connection.pk]))
    assert "Leer ahora (" in page.content.decode()
    change(world, connection)
    SqlServerConnection.objects.update(next_run_at=None)
    assert sqlsync.run_due()["sql_runs"] == 0


def test_budget_continues_next_round(world: Any, server: Any, monkeypatch: Any) -> None:
    connection = activate(world)
    monkeypatch.setattr(sqlsync, "BUDGET_SECONDS", -1)
    assert again(connection).counts["pending"] == 5
    monkeypatch.setattr(sqlsync, "BUDGET_SECONDS", 60)
    assert sqlsync.run_due()["sql_changes"] == 5  # sin esperar el intervalo


def test_old_runs_are_purged(world: Any, server: Any) -> None:
    again(activate(world))
    assert sqlsync.purge(timezone.now() + timedelta(days=91)) == 1


# Conversión ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2027, 1, 18, 6), "2027-01-18T11:00:00+00:00"),
        (date(2027, 1, 18), "2027-01-18T05:00:00+00:00"),
        ("20270118", "2027-01-18T05:00:00+00:00"),
        ("18/01/2027 06:00", "2027-01-18T11:00:00+00:00"),
        ("2027-01-18T06:00:00Z", "2027-01-18T06:00:00+00:00"),
        ("00000000", None),
        (datetime(1900, 1, 1), None),
        ("mañana", "mañana"),
    ],
)
def test_moments(value: Any, expected: str | None) -> None:
    assert sqlsync._moment(value, ZoneInfo("America/Bogota")) == expected


def test_convert_numbers_and_text() -> None:
    rules = {"code": "c", "quantity": "q", "active": "a", "name": "n", "uom": "=KG"}
    row = {"c": Decimal("4500012.00"), "q": 1e-07, "a": False, "n": "  "}

    class Same(mapping.Resolver):
        def _lookup(self, kind: str, external: str) -> str | None:
            return "kg" if external == "KG" else None

    data = sqlsync.convert(row, rules, ZoneInfo("UTC"), Same(uuid.uuid4(), "X"))
    assert data == {"code": "4500012", "quantity": "0.0000001", "active": False, "uom": "kg"}


# SQL Server de verdad ------------------------------------------------------------------------

REAL = os.environ.get("IG_TEST_SQLSERVER", "")
real = pytest.mark.skipif(not REAL, reason="Define IG_TEST_SQLSERVER para usar un SQL Server.")
SETUP = """
CREATE TABLE dbo.Ordenes(NumOrden varchar(20), CodProducto varchar(20), Cantidad decimal(18,3),
  Unidad varchar(5), Inicio datetime, Fin datetime2)
CREATE TABLE dbo.Detalle(NumOrden varchar(20), Posicion int, CodMaterial varchar(20),
  Cantidad float, Unidad varchar(5))
CREATE TABLE dbo.Articulos(Codigo varchar(20), Nombre nvarchar(100), Unidad varchar(5),
  Clase char(2), Activo bit)
INSERT dbo.Ordenes VALUES('OP-1','PT-01',1000,'KG','2027-01-18T06:00:00','2027-01-18T14:00:00'),
  ('OP-2','PT-01',500.5,'KG',NULL,NULL)
INSERT dbo.Detalle VALUES('OP-1',20,'MP-02',400,'KG'),('OP-1',10,'MP-01',600,'KG'),
  ('OP-2',10,'MP-01',500.5,'KG')
INSERT dbo.Articulos VALUES('MP-01',N'Maíz amarillo','KG','MP',1),
  ('MP-02',N'Torta de soya','KG','MP',1),('PT-01',N'Alimento lechero ñ','KG','PT',1)
EXEC('CREATE VIEW dbo.vw_IG_Ordenes AS SELECT * FROM dbo.Ordenes')
EXEC('CREATE VIEW dbo.vw_IG_Componentes AS SELECT * FROM dbo.Detalle')
EXEC('CREATE VIEW dbo.vw_IG_Materiales AS SELECT * FROM dbo.Articulos WHERE Clase=''MP''')
EXEC('CREATE VIEW dbo.vw_IG_Productos AS
  SELECT Codigo AS [Código producto], Nombre, Unidad FROM dbo.Articulos WHERE Clase=''PT''')
"""


@pytest.fixture
def database() -> Any:
    import pymssql

    host, port, secret = REAL.split(":", 2)
    name = f"IG_{uuid.uuid4().hex[:10]}"
    raw = pymssql.connect(server=host, port=port, user="sa", password=secret, autocommit=True)
    cursor = raw.cursor()
    cursor.execute(f"CREATE DATABASE {name}")
    cursor.execute(f"USE {name}")
    cursor.execute(SETUP)
    cursor.execute(f"CREATE LOGIN {name} WITH PASSWORD='{PASSWORD}'")
    cursor.execute(f"CREATE USER {name} FOR LOGIN {name}")
    for view in VIEWS.values():
        cursor.execute(f"GRANT SELECT ON {view} TO {name}")
    yield {"host": host, "port": port, "database": name, "username": name}, cursor
    cursor.execute("USE master")
    cursor.execute(f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
    cursor.execute(f"DROP DATABASE {name}")
    cursor.execute(f"DROP LOGIN {name}")
    raw.close()


@real
def test_real_end_to_end(world: Any, database: Any) -> None:
    target, cursor = database
    connection = create(world, **target)
    change(world, connection, is_active="on", **target)
    run = again(connection)
    assert (run.status, run.counts["processed"]) == ("ok", 5), run.problems
    assert Product.objects.get(code="PT-01").name == "Alimento lechero ñ"
    order = ProductionOrder.objects.get(external_no="OP-1")
    assert order.planned_start == datetime(2027, 1, 18, 11, 0, tzinfo=UTC)
    assert order.requirements.count() == 2
    assert again(connection).counts["unchanged"] == 5
    cursor.execute("UPDATE dbo.Ordenes SET Cantidad = 1200 WHERE NumOrden = 'OP-1'")
    assert again(connection).counts["processed"] == 1
    order.refresh_from_db()
    assert order.planned_quantity == 1200


@real
def test_real_errors_and_encryption(world: Any, database: Any) -> None:
    target, cursor = database
    connection = create(world, **target)

    def failed() -> str:
        return " ".join(c["detail"] for c in sqlsync.check(connection) if not c["ok"])

    assert failed() == ""
    with sqlserver.connect(connection) as reader:
        cursor.execute(
            "SELECT c.encrypt_option FROM sys.dm_exec_connections c JOIN sys.dm_exec_sessions s "
            "ON s.session_id = c.session_id WHERE s.program_name = %s",
            (sqlserver.APP_NAME,),
        )
        assert cursor.fetchall() == [("TRUE",)]
        with pytest.raises(sqlserver.SqlError, match="más de 1 filas"):
            reader.rows("dbo.vw_IG_Ordenes", ["NumOrden"], 1)
        with pytest.raises(sqlserver.SqlError, match="no tiene la columna"):
            reader.rows("dbo.vw_IG_Ordenes", ["Nada"], 10)
    connection.orders_view = "dbo.Ordenes"
    assert "no existe o el usuario no tiene permiso" in failed()
    cursor.execute(f"GRANT SELECT ON dbo.Ordenes TO {target['username']}")
    assert "no es una vista" in failed()
    connection.orders_view = VIEWS["orders_view"]
    cursor.execute(f"GRANT UPDATE ON dbo.vw_IG_Ordenes TO {target['username']}")
    assert "puede modificar «dbo.vw_IG_Ordenes»" in failed()
    cursor.execute(f"ALTER ROLE db_datawriter ADD MEMBER {target['username']}")
    assert "puede modificar la base" in failed()
    sqlserver.set_password(connection, "otra")
    assert "rechazó el usuario" in failed() and "otra" not in failed()
    connection.port = 1
    sqlserver.set_password(connection, PASSWORD)
    assert "No hay respuesta" in failed()
