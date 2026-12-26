"""Driver OPC UA contra el servidor simulado local."""

import asyncio

import pytest

from indugestor_hmi.clock import SystemClock
from indugestor_hmi.domain import DataType, DeviceError, TagConfig
from indugestor_hmi.drivers import check_address, validate_profile
from indugestor_hmi.drivers.opcua import OpcUaDriver
from indugestor_hmi.simservers import OPCUA_NAMESPACE, OpcUaSimServer, make_certificate


def tag(code, address, data_type=DataType.FLOAT, interval=200):
    return TagConfig(code, "DEV", code, code, address, data_type, poll_interval_ms=interval)


@pytest.fixture
async def server():
    srv = await OpcUaSimServer(tick_s=0.2).start()
    yield srv
    await srv.stop()


def driver_for(srv, **profile):
    return OpcUaDriver({"endpoint": srv.endpoint, **profile}, SystemClock())


def line_tags(ns):
    return [
        tag("TEMP", f"ns={ns};s=Linea1.Temperatura"),
        tag("ON", f"ns={ns};s=Linea1.Encendido", DataType.BOOL),
        tag("CNT", f"ns={ns};s=Linea1.Contador", DataType.INT),
        tag("LOTE", f"ns={ns};s=Linea1.Lote", DataType.STRING),
        tag("PRES", f"ns={ns};s=Linea1.Presion"),
        tag("MAT", f"ns={ns};s=Linea1.Matriz", DataType.INT),
        tag("FECHA", f"ns={ns};s=Linea1.Fecha"),
        tag("NADA", f"ns={ns};s=Linea1.NoExiste"),
        tag("URI", f"nsu={OPCUA_NAMESPACE};s=Linea1.Temperatura"),
        tag("URIX", "nsu=urn:otra;s=Linea1.Temperatura"),
    ]


def test_direcciones_y_perfil():
    assert check_address("opcua", "ns=2;s=Linea1.Temp", "float") == (None, "ns=2;s=Linea1.Temp")
    assert check_address("opcua", "ns=2;i=1001", None)[0] is None
    assert check_address("opcua", "nsu=urn:planta;s=Temp", None)[0] is None
    assert check_address("opcua", "Linea1.Temp", None)[0]
    assert check_address("opcua", "ns=x;s=a", None)[0]
    assert validate_profile("opcua", {"endpoint": "opc.tcp://plc:4840/x"}) == []
    problems = validate_profile(
        "opcua",
        {
            "endpoint": "http://plc",
            "security_policy": "Basic256Sha256",
            "security_mode": "None",
            "password": "env:OPC_PASS",
            "trusted_server_sha256": "abc",
            "read_mode": "push",
        },
    )
    assert len(problems) == 6


@pytest.mark.parametrize("mode", ["polling", "subscription"])
async def test_lee_tipos_calidad_y_espacio_de_nombres(server, mode):
    driver = driver_for(server, read_mode=mode)
    await driver.connect()
    results = {r.tag_id: (r.value, r.error) for r in await driver.read_batch(line_tags(server.ns))}
    assert results["TEMP"] == (21.5, None)
    assert results["ON"] == (True, None)
    assert isinstance(results["CNT"][0], int)
    assert results["LOTE"] == ("LOTE-01", None)
    assert results["PRES"] == (2.5, None)
    assert results["MAT"] == (None, "type_mismatch")
    assert results["FECHA"] == (None, "type_mismatch")
    assert results["NADA"][1] == "opcua_BadNodeIdUnknown"
    assert results["URI"] == (21.5, None)
    assert results["URIX"] == (None, "namespace_unknown")
    await driver.disconnect()


async def test_suscripcion_recibe_cambios_sin_releer(server):
    driver = driver_for(server)
    await driver.connect()
    counter = [tag("CNT", f"ns={server.ns};s=Linea1.Contador", DataType.INT, interval=100)]
    first = (await driver.read_batch(counter))[0].value
    requests = driver.stats.requests
    await asyncio.sleep(1.0)
    later = (await driver.read_batch(counter))[0].value
    assert later > first
    # Las lecturas siguientes salen de la suscripción, sin peticiones nuevas al servidor.
    assert driver.stats.requests == requests
    assert driver.health()["plan"]["monitored_items"] == 1
    await driver.disconnect()


async def test_exploracion_un_nivel_con_tipos_sugeridos(server):
    driver = driver_for(server)
    await driver.connect()
    root = await driver.browse(None)
    names = {item["browse_name"] for item in root["items"]}
    assert f"{server.ns}:Linea1" in names
    line = await driver.browse(f"ns={server.ns};s=Linea1")
    by_name = {item["display_name"]: item for item in line["items"]}
    assert by_name["Temperatura"]["suggested_type"] == "float"
    assert by_name["Encendido"]["suggested_type"] == "bool"
    assert by_name["Lote"]["suggested_type"] == "string"
    assert by_name["Contador"]["node_class"] == "Variable"
    assert line["truncated"] is False and line["limit"] == 500
    await driver.disconnect()


async def test_servidor_apagado_y_reconexion():
    srv = await OpcUaSimServer().start()
    driver = OpcUaDriver(
        {"endpoint": srv.endpoint, "read_mode": "polling", "timeout_ms": 1000}, SystemClock()
    )
    await driver.connect()
    tags = [tag("TEMP", f"ns={srv.ns};s=Linea1.Temperatura")]
    assert (await driver.read_batch(tags))[0].value == 21.5
    port = srv.port
    await srv.stop()
    with pytest.raises(DeviceError):
        for _ in range(30):
            await driver.read_batch(tags)
            await asyncio.sleep(0.1)
    await driver.disconnect()
    srv = await OpcUaSimServer(port=port).start()
    await driver.connect()
    assert (await driver.read_batch(tags))[0].value == 21.5
    await driver.disconnect()
    await srv.stop()
    with pytest.raises(DeviceError, match="connect_failed"):
        await driver.connect()


async def test_usuario_y_contrasena_por_referencia(monkeypatch):
    srv = await OpcUaSimServer(users={"lector": "clave-de-prueba"}).start()
    monkeypatch.setenv("HMI_TEST_OPC_PASS", "clave-de-prueba")
    good = OpcUaDriver(
        {"endpoint": srv.endpoint, "username": "lector", "password": "env:HMI_TEST_OPC_PASS"},
        SystemClock(),
    )
    await good.connect()
    await good.disconnect()
    monkeypatch.setenv("HMI_TEST_OPC_PASS", "otra")
    with pytest.raises(DeviceError, match="auth_failed|connect_failed"):
        await good.connect()
    missing = OpcUaDriver(
        {"endpoint": srv.endpoint, "username": "lector", "password": "env:HMI_TEST_NO_EXISTE"},
        SystemClock(),
    )
    with pytest.raises(DeviceError, match="secret_env_missing"):
        await missing.connect()
    await srv.stop()


async def test_seguridad_certificado_aceptado_una_vez(tmp_path, monkeypatch):
    server_cert, server_key = await make_certificate(tmp_path, "servidor")
    client_cert, client_key = await make_certificate(tmp_path, "cliente")
    srv = await OpcUaSimServer(certificate=server_cert, private_key=server_key).start()
    monkeypatch.setenv("HMI_TEST_CERT", str(client_cert))
    monkeypatch.setenv("HMI_TEST_KEY", str(client_key))
    profile = {
        "endpoint": srv.endpoint,
        "security_policy": "Basic256Sha256",
        "security_mode": "SignAndEncrypt",
        "client_certificate": "env:HMI_TEST_CERT",
        "client_private_key": "env:HMI_TEST_KEY",
        "read_mode": "polling",
    }
    # Sin huella aceptada no conecta, pero la prueba muestra la huella para aceptarla.
    result = await OpcUaDriver(profile, SystemClock()).test()
    assert result["ok"] is False and result["detail"] == "server_certificate_untrusted"
    thumbprint = result["server_certificate_sha256"]
    assert len(thumbprint) == 64
    trusted = OpcUaDriver({**profile, "trusted_server_sha256": thumbprint}, SystemClock())
    await trusted.connect()
    values = await trusted.read_batch([tag("TEMP", f"ns={srv.ns};s=Linea1.Temperatura")])
    assert values[0].value == 21.5
    await trusted.disconnect()
    # Si el servidor cambia de certificado, la conexión se bloquea.
    changed = OpcUaDriver({**profile, "trusted_server_sha256": "0" * 64}, SystemClock())
    with pytest.raises(DeviceError, match="server_certificate_changed"):
        await changed.connect()
    await srv.stop()
