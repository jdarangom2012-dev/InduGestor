"""Driver OPC UA: suscripción por defecto o lectura periódica (Sprint 12) y escritura del atributo
Value con política publicada (Sprint 14, ADR-0009)."""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any

from ..clock import Clock
from ..domain import DeviceError, ReadResult, TagConfig
from .base import (
    ERR_CLOSED,
    ERR_CONNECT,
    ERR_INVALID_VALUE,
    ERR_TIMEOUT,
    DriverInfo,
    DriverStats,
    WriteRejected,
    coerce,
    resolve_secret,
)

POLICIES = {
    "None": "SecurityPolicyNone",
    "Basic256Sha256": "SecurityPolicyBasic256Sha256",
    "Aes128_Sha256_RsaOaep": "SecurityPolicyAes128Sha256RsaOaep",
    "Aes256_Sha256_RsaPss": "SecurityPolicyAes256Sha256RsaPss",
}
MODES = ("None", "Sign", "SignAndEncrypt")
READ_MODES = ("subscription", "polling")
BROWSE_LIMIT = 500
BROWSE_TIMEOUT_S = 10.0
READ_CHUNK = 1000
RETRY_BAD_NODE_S = 30.0
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ENDPOINT_RE = re.compile(r"^opc\.tcp://[^\s/:]+(:\d{1,5})?(/[^\s]*)?$")
NODE_RE = re.compile(
    r"^(ns=\d{1,5};|nsu=[^;\s]{1,200};)?(i=\d{1,10}|s=.{1,180}|g=[0-9a-fA-F\-]{36}|b=[A-Za-z0-9+/=]{1,180})$"
)

ERR_UNTRUSTED = "server_certificate_untrusted"
ERR_CHANGED = "server_certificate_changed"
ERR_SECURITY = "security_not_offered"
ERR_AUTH = "auth_failed"

DEFAULTS = {
    "security_policy": "None",
    "security_mode": "None",
    "read_mode": "subscription",
    "timeout_ms": 4000,
}

INFO = DriverInfo(
    id="opcua",
    label="OPC UA",
    version="1.0.0",
    library="asyncua 3",
    capabilities=(
        "read",
        "batch_read",
        "write",
        "subscription",
        "polling",
        "browse",
        "security_sign_encrypt",
        "username_auth",
        "namespace_uri",
    ),
    data_types=("Boolean", "SByte..UInt64", "Float", "Double", "String"),
    address_help=(
        "NodeId: ns=2;s=Linea1.Temperatura, ns=2;i=1001 o nsu=urn:planta;s=Temp "
        "(el índice se resuelve con la URI del espacio de nombres al conectar)."
    ),
    profile_fields=(
        {"key": "endpoint", "label": "Endpoint", "type": "string", "required": True},
        {
            "key": "security_policy",
            "label": "Política de seguridad",
            "type": "choice",
            "choices": list(POLICIES),
            "default": "None",
        },
        {
            "key": "security_mode",
            "label": "Modo de seguridad",
            "type": "choice",
            "choices": list(MODES),
            "default": "None",
        },
        {"key": "username", "label": "Usuario", "type": "string"},
        {"key": "password", "label": "Contraseña (env:NOMBRE)", "type": "secret"},
        {
            "key": "client_certificate",
            "label": "Certificado del cliente (env:NOMBRE con la ruta)",
            "type": "secret",
        },
        {
            "key": "client_private_key",
            "label": "Clave del cliente (env:NOMBRE con la ruta)",
            "type": "secret",
        },
        {
            "key": "trusted_server_sha256",
            "label": "Huella aceptada del servidor",
            "type": "readonly",
        },
        {
            "key": "read_mode",
            "label": "Forma de lectura",
            "type": "choice",
            "choices": list(READ_MODES),
            "default": "subscription",
        },
        {
            "key": "timeout_ms",
            "label": "Tiempo máximo (ms)",
            "type": "int",
            "default": 4000,
            "min": 1000,
            "max": 30000,
        },
    ),
    tested_against=(
        (
            "Servidor simulado asyncua 3.0 en el propio equipo: sin seguridad y "
            "Basic256Sha256 con SignAndEncrypt, anónimo y con usuario"
        ),
    ),
    limits={
        "browse_nodes": BROWSE_LIMIT,
        "browse_timeout_s": BROWSE_TIMEOUT_S,
        "read_chunk": READ_CHUNK,
        "write": "atributo Value; requiere política publicada",
    },
)


class AddressError(ValueError):
    pass


def check_address(address: str, data_type: str | None) -> tuple[str | None, str | None]:
    text = (address or "").strip()
    if not NODE_RE.match(text):
        return (
            "Usa un NodeId como ns=2;s=Linea1.Temperatura, ns=2;i=1001 o nsu=urn:planta;s=Temp.",
            None,
        )
    return None, text


def validate_profile(profile: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    allowed = {
        "endpoint",
        *DEFAULTS,
        "username",
        "password",
        "client_certificate",
        "client_private_key",
        "trusted_server_sha256",
    }
    for key in profile:
        if key not in allowed:
            errors.append(f"OPC UA no usa «{key}».")
    endpoint = profile.get("endpoint")
    if not isinstance(endpoint, str) or not ENDPOINT_RE.match(endpoint):
        errors.append("El endpoint debe ser opc.tcp://equipo:puerto/ruta.")
    policy = profile.get("security_policy", "None")
    mode = profile.get("security_mode", "None")
    if policy not in POLICIES:
        errors.append(f"La política debe ser una de: {', '.join(POLICIES)}.")
    if mode not in MODES:
        errors.append(f"El modo debe ser uno de: {', '.join(MODES)}.")
    if (policy == "None") != (mode == "None"):
        errors.append(
            "Sin política de seguridad el modo es None, y con política es Sign o SignAndEncrypt."
        )
    if policy != "None" and not (
        profile.get("client_certificate") and profile.get("client_private_key")
    ):
        errors.append("Con seguridad hay que indicar el certificado y la clave del cliente.")
    if profile.get("password") and not profile.get("username"):
        errors.append("La contraseña necesita un usuario.")
    username = profile.get("username")
    if username is not None and (not isinstance(username, str) or not 1 <= len(username) <= 64):
        errors.append("El usuario debe tener de 1 a 64 caracteres.")
    trusted = profile.get("trusted_server_sha256")
    if trusted is not None and not (isinstance(trusted, str) and SHA256_RE.match(trusted)):
        errors.append("La huella del servidor debe ser un SHA-256 en hexadecimal.")
    if profile.get("read_mode", "subscription") not in READ_MODES:
        errors.append("La forma de lectura debe ser subscription o polling.")
    timeout = profile.get("timeout_ms", 4000)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1000 <= timeout <= 30000:
        errors.append("«timeout_ms» debe ser un entero de 1000 a 30000.")
    return errors


def suggest_type(type_name: str) -> str | None:
    if type_name == "Boolean":
        return "bool"
    if type_name in {"SByte", "Byte", "Int16", "UInt16", "Int32", "UInt32", "Int64", "UInt64"}:
        return "int"
    if type_name in {"Float", "Double"}:
        return "float"
    if type_name == "String":
        return "string"
    return None


INT_VARIANTS = frozenset({"SByte", "Byte", "Int16", "UInt16", "Int32", "UInt32", "Int64", "UInt64"})


def _as_variant_value(raw: Any, variant_type: Any) -> Any:
    name = getattr(variant_type, "name", "")
    if name == "Boolean":
        if not isinstance(raw, bool):
            raise WriteRejected(ERR_INVALID_VALUE)
        return raw
    if isinstance(raw, bool):
        raise WriteRejected(ERR_INVALID_VALUE)
    if name in INT_VARIANTS:
        if isinstance(raw, float) and not raw.is_integer():
            raise WriteRejected(ERR_INVALID_VALUE)
        return int(raw)
    if name in ("Float", "Double"):
        return float(raw)
    raise WriteRejected("type_not_writable")


def _status_reason(status: Any) -> str:
    name = getattr(status, "name", None) or "bad_status"
    return f"opcua_{name}"


class _Handler:
    """Recibe los cambios de la suscripción y guarda el último DataValue por nodo."""

    def __init__(self, driver: OpcUaDriver) -> None:
        self.driver = driver

    def datachange_notification(self, node: Any, val: Any, data: Any) -> None:
        self.driver._latest[node.nodeid] = data.monitored_item.Value

    def status_change_notification(self, status: Any) -> None:
        self.driver._lost = True


class OpcUaDriver:
    name = "opcua"

    def __init__(self, profile: dict[str, Any], clock: Clock) -> None:
        self.profile = {**DEFAULTS, **profile}
        self.clock = clock
        self.client: Any = None
        self.stats = DriverStats()
        self.server_sha256: str | None = None
        self._ns: list[str] = []
        self._nodes: dict[str, Any] = {}
        self._variant_types: dict[str, Any] = {}
        self._sub: Any = None
        self._handles: dict[Any, int] = {}
        self._seen: dict[Any, float] = {}
        self._latest: dict[Any, Any] = {}
        self._retry: dict[Any, float] = {}
        self._lost = False

    # Conexión -------------------------------------------------------------------------------

    async def _server_certificate(self, policy_uri: str, mode: Any) -> bytes:
        from asyncua import Client

        probe = Client(self.profile["endpoint"], timeout=self.profile["timeout_ms"] / 1000)
        try:
            endpoints = await probe.connect_and_get_server_endpoints()
        except Exception as exc:
            raise DeviceError(ERR_CONNECT) from exc
        for endpoint in endpoints:
            if endpoint.SecurityPolicyUri == policy_uri and endpoint.SecurityMode == mode:
                return endpoint.ServerCertificate
        raise DeviceError(ERR_SECURITY)

    async def connect(self) -> None:
        from asyncua import Client, ua
        from asyncua.crypto import security_policies

        await self.disconnect()
        timeout = self.profile["timeout_ms"] / 1000
        client = Client(self.profile["endpoint"], timeout=timeout, watchdog_intervall=1.0)
        if self.profile.get("username"):
            client.set_user(self.profile["username"])
            password = resolve_secret(self.profile, "password")
            if password is not None:
                client.set_password(password)
        policy = self.profile["security_policy"]
        if policy != "None":
            policy_cls = getattr(security_policies, POLICIES[policy])
            mode = getattr(ua.MessageSecurityMode, self.profile["security_mode"])
            certificate = await self._server_certificate(policy_cls.URI, mode)
            self.server_sha256 = hashlib.sha256(certificate).hexdigest()
            trusted = self.profile.get("trusted_server_sha256")
            if not trusted:
                raise DeviceError(ERR_UNTRUSTED)
            if trusted != self.server_sha256:
                raise DeviceError(ERR_CHANGED)
            cert_path = resolve_secret(self.profile, "client_certificate")
            key_path = resolve_secret(self.profile, "client_private_key")
            try:
                await client.set_security(
                    policy_cls, cert_path, key_path, server_certificate=certificate, mode=mode
                )
            except Exception as exc:
                raise DeviceError("client_certificate_invalid") from exc
        try:
            await client.connect()
        except ua.UaStatusCodeError as exc:
            name = type(exc).__name__
            reason = ERR_AUTH if ("Identity" in name or "UserAccess" in name) else ERR_CONNECT
            raise DeviceError(reason) from exc
        except Exception as exc:
            raise DeviceError(ERR_CONNECT) from exc
        self.client = client
        self._lost = False
        try:
            self._ns = list(await client.get_namespace_array())
        except Exception as exc:
            await self.disconnect()
            raise DeviceError(ERR_CONNECT) from exc

    async def disconnect(self) -> None:
        client, self.client = self.client, None
        self._sub = None
        self._handles.clear()
        self._seen.clear()
        self._latest.clear()
        self._retry.clear()
        self._nodes.clear()
        self._variant_types.clear()
        if client is not None:
            try:
                await asyncio.wait_for(client.disconnect(), 3)
            except Exception:  # noqa: BLE001, S110 - cerrar una sesión caída no debe fallar
                pass

    def _alive(self) -> bool:
        if self.client is None or self._lost:
            return False
        state = getattr(getattr(self.client, "uaclient", None), "state", None)
        return state is None or getattr(state, "name", "CONNECTED") == "CONNECTED"

    # Lectura --------------------------------------------------------------------------------

    def _node(self, address: str) -> Any:
        node = self._nodes.get(address)
        if node is not None:
            return node
        from asyncua import ua

        text = address.strip()
        if text.startswith("nsu="):
            uri, _, rest = text[4:].partition(";")
            if uri not in self._ns:
                raise ValueError("namespace_unknown")
            text = f"ns={self._ns.index(uri)};{rest}"
        try:
            node_id = ua.NodeId.from_string(text)
        except Exception as exc:
            raise ValueError("invalid_address") from exc
        node = self._nodes[address] = self.client.get_node(node_id)
        return node

    async def write(self, tag: TagConfig, raw: Any) -> None:
        """Escribe el atributo Value con el tipo que declara el servidor para el nodo."""
        from asyncua import ua

        if not self._alive():
            raise DeviceError(ERR_CLOSED)
        try:
            node = self._node(tag.address)
        except ValueError as exc:
            raise WriteRejected(str(exc)) from exc
        self.stats.requests += 1
        try:
            variant_type = self._variant_types.get(tag.address)
            if variant_type is None:
                variant_type = await node.read_data_type_as_variant_type()
                self._variant_types[tag.address] = variant_type
            value = _as_variant_value(raw, variant_type)
            await node.write_attribute(
                ua.AttributeIds.Value, ua.DataValue(ua.Variant(value, variant_type))
            )
        except WriteRejected:
            raise
        except TimeoutError as exc:
            self.stats.request_errors += 1
            raise DeviceError(ERR_TIMEOUT) from exc
        except ua.UaStatusCodeError as exc:
            # El servidor respondió y rechazó: acceso denegado, no escribible, tipo o rango.
            self.stats.request_errors += 1
            raise WriteRejected(_status_reason(ua.StatusCode(exc.code))) from exc
        except Exception as exc:
            self.stats.request_errors += 1
            raise DeviceError(ERR_CLOSED) from exc

    def _result(self, tag: TagConfig, data_value: Any) -> ReadResult:
        status = data_value.StatusCode
        if status is not None and not status.is_good():
            return ReadResult(tag.id, error=_status_reason(status))
        raw = data_value.Value.Value if data_value.Value is not None else None
        if raw is None:
            return ReadResult(tag.id, error="no_value")
        try:
            return ReadResult(tag.id, coerce(raw, tag.data_type))
        except ValueError as exc:
            return ReadResult(tag.id, error=str(exc))

    async def _read_values(self, nodes: list[Any]) -> list[Any]:
        from asyncua import ua

        values: list[Any] = []
        for start in range(0, len(nodes), READ_CHUNK):
            chunk = nodes[start : start + READ_CHUNK]
            self.stats.requests += 1
            try:
                values.extend(await self.client.read_attributes(chunk))
            except TimeoutError as exc:
                self.stats.request_errors += 1
                raise DeviceError(ERR_TIMEOUT) from exc
            except ua.UaStatusCodeError as exc:
                self.stats.request_errors += 1
                raise DeviceError("opcua_service_error") from exc
            except Exception as exc:
                self.stats.request_errors += 1
                raise DeviceError(ERR_CLOSED) from exc
        return values

    def _resolve(self, tags: list[TagConfig]) -> tuple[list[tuple[TagConfig, Any]], list]:
        ok, bad = [], []
        for tag in tags:
            try:
                ok.append((tag, self._node(tag.address)))
            except ValueError as exc:
                bad.append(ReadResult(tag.id, error=str(exc)))
        return ok, bad

    async def read_batch(self, tags: list[TagConfig]) -> list[ReadResult]:
        if not self._alive():
            raise DeviceError(ERR_CLOSED)
        started = time.perf_counter()
        pairs, results = self._resolve(tags)
        if self.profile["read_mode"] == "polling":
            values = await self._read_values([node for _, node in pairs])
            results.extend(
                self._result(tag, value) for (tag, _), value in zip(pairs, values, strict=True)
            )
        else:
            await self._ensure_subscribed(pairs)
            for tag, node in pairs:
                value = self._latest.get(node.nodeid)
                results.append(
                    self._result(tag, value)
                    if value is not None
                    else ReadResult(tag.id, error="no_value")
                )
        self.stats.last_request_ms = round((time.perf_counter() - started) * 1000, 2)
        self.stats.last_plan = {
            "mode": self.profile["read_mode"],
            "monitored_items": len(self._handles),
        }
        return results

    async def _ensure_subscribed(self, pairs: list[tuple[TagConfig, Any]]) -> None:
        now = self.clock.monotonic()
        if self._sub is None and pairs:
            period = min(tag.poll_interval_ms for tag, _ in pairs)
            try:
                self._sub = await self.client.create_subscription(period, _Handler(self))
            except Exception as exc:
                raise DeviceError("subscription_failed") from exc
        missing: dict[Any, tuple[Any, int]] = {}
        for tag, node in pairs:
            key = node.nodeid
            self._seen[key] = now + 3 * tag.poll_interval_ms / 1000
            if key in self._handles or key in missing:
                continue
            if self._retry.get(key, 0) > now:
                continue
            missing[key] = (node, tag.poll_interval_ms)
        if missing:
            nodes = [node for node, _ in missing.values()]
            # Primer valor por lectura directa; luego llegan los cambios de la suscripción.
            by_interval: dict[int, list[tuple[Any, Any]]] = {}
            for (key, (node, interval)), value in zip(
                missing.items(), await self._read_values(nodes), strict=True
            ):
                self._latest[key] = value
                if value.StatusCode is not None and not value.StatusCode.is_good():
                    # Nodo inexistente o sin acceso: error del tag y nuevo intento más tarde.
                    self._retry[key] = now + RETRY_BAD_NODE_S
                    continue
                by_interval.setdefault(interval, []).append((key, node))
            for interval, members in by_interval.items():
                try:
                    handles = await self._sub.subscribe_data_change_many(
                        [node for _, node in members], sampling_interval=float(interval)
                    )
                except (ConnectionError, TimeoutError) as exc:
                    raise DeviceError(ERR_CLOSED) from exc
                except Exception as exc:
                    raise DeviceError("subscription_failed") from exc
                self.stats.requests += 1
                for (key, _), handle in zip(members, handles, strict=True):
                    if isinstance(handle, int):
                        self._handles[key] = handle
                        self._retry.pop(key, None)
                    else:
                        self._retry[key] = now + RETRY_BAD_NODE_S
        # Los nodos que ningún grupo pidió en un buen rato se dan de baja.
        expired = [key for key, until in self._seen.items() if until < now]
        for key in expired:
            handle = self._handles.pop(key, None)
            self._seen.pop(key, None)
            self._latest.pop(key, None)
            self._retry.pop(key, None)
            if handle is not None:
                try:
                    await self._sub.unsubscribe(handle)
                except Exception:  # noqa: BLE001, S110 - darse de baja es una limpieza
                    pass

    # Exploración ----------------------------------------------------------------------------

    async def browse(self, node_id: str | None) -> dict[str, Any]:
        from asyncua import ua

        if not self._alive():
            raise DeviceError(ERR_CLOSED)
        try:
            node = self._node(node_id) if node_id else self.client.nodes.objects
        except ValueError as exc:
            raise DeviceError(str(exc)) from exc

        async def run() -> dict[str, Any]:
            refs = await node.get_children_descriptions()
            truncated = len(refs) > BROWSE_LIMIT
            refs = refs[:BROWSE_LIMIT]
            variables = [ref for ref in refs if ref.NodeClass == ua.NodeClass.Variable]
            types: dict[str, str | None] = {}
            if variables:
                nodes = [self.client.get_node(ref.NodeId) for ref in variables]
                values = await self.client.read_attributes(nodes, ua.AttributeIds.DataType)
                for ref, value in zip(variables, values, strict=True):
                    type_id = value.Value.Value if value.Value is not None else None
                    name = None
                    if isinstance(type_id, ua.NodeId) and type_id.NamespaceIndex == 0:
                        name = ua.ObjectIdNames.get(type_id.Identifier)
                    types[ref.NodeId.to_string()] = name
            items = []
            for ref in refs:
                key = ref.NodeId.to_string()
                type_name = types.get(key)
                items.append(
                    {
                        "node_id": key,
                        "browse_name": ref.BrowseName.to_string(),
                        "display_name": ref.DisplayName.Text,
                        "node_class": ref.NodeClass.name,
                        "data_type": type_name,
                        "suggested_type": suggest_type(type_name) if type_name else None,
                    }
                )
            return {"items": items, "truncated": truncated, "limit": BROWSE_LIMIT}

        try:
            return await asyncio.wait_for(run(), BROWSE_TIMEOUT_S)
        except TimeoutError as exc:
            raise DeviceError("browse_timeout") from exc
        except ua.UaStatusCodeError as exc:
            raise DeviceError("opcua_service_error") from exc

    # Salud ----------------------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        return {"connected": self._alive(), **self.stats.as_dict()}

    async def test(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            await self.connect()
        except DeviceError as exc:
            out: dict[str, Any] = {"ok": False, "detail": str(exc), "latency_ms": None}
        else:
            out = {
                "ok": True,
                "detail": "connected",
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        if self.server_sha256:
            out["server_certificate_sha256"] = self.server_sha256
        return out
