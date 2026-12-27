"""Llaves, secretos y firmas de las integraciones (decisión 3).

- **Llave** por integración (``Authorization: Bearer igk_…``): se muestra una vez y aquí solo
  queda su SHA-256.
- **Firma** HMAC-SHA256 de ``"<timestamp>.<nonce>.<cuerpo>"`` con el secreto de la integración,
  en ``X-IG-Signature: v1=<hex>`` junto con ``X-IG-Timestamp`` (segundos Unix) y ``X-IG-Nonce``
  (aleatorio, de 16 a 64 caracteres). Se rechaza fuera de una ventana de 5 minutos y la misma
  firma no se acepta dos veces (anti-replay); reenviar un mensaje exige firmarlo de nuevo.
- El **secreto** nunca se guarda: la integración guarda ``env:NOMBRE`` y el valor vive en una
  variable de entorno del servidor. Los mensajes de error nunca incluyen secretos ni llaves.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time

KEY_PREFIX = "igk_"
SIGNATURE_HEADER = "HTTP_X_IG_SIGNATURE"
TIMESTAMP_HEADER = "HTTP_X_IG_TIMESTAMP"
NONCE_HEADER = "HTTP_X_IG_NONCE"
NONCE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
WINDOW_SECONDS = 300
SECRET_REF = re.compile(r"^env:([A-Z][A-Z0-9_]{2,63})$")
MIN_SECRET_LENGTH = 32


class SignatureError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def resolve_secret(ref: str) -> bytes | None:
    """Valor del secreto referido por ``env:NOMBRE``; ``None`` si falta o es muy corto."""
    match = SECRET_REF.match(ref or "")
    if not match:
        return None
    value = os.environ.get(match.group(1), "")
    if len(value) < MIN_SECRET_LENGTH:
        return None
    return value.encode("utf-8")


def sign(secret: bytes, timestamp: int | str, nonce: str, body: bytes) -> str:
    message = f"{timestamp}.{nonce}.".encode("ascii") + body
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def signature_headers(secret: bytes, body: bytes, now: float | None = None) -> dict[str, str]:
    timestamp = int(now if now is not None else time.time())
    nonce = secrets.token_urlsafe(18)
    return {
        "X-IG-Timestamp": str(timestamp),
        "X-IG-Nonce": nonce,
        "X-IG-Signature": f"v1={sign(secret, timestamp, nonce, body)}",
    }


def verify(secret: bytes, meta: dict, body: bytes, now: float | None = None) -> str:
    """Comprueba la firma de una solicitud entrante y devuelve su valor (para anti-replay)."""
    raw_timestamp = str(meta.get(TIMESTAMP_HEADER, "")).strip()
    raw_signature = str(meta.get(SIGNATURE_HEADER, "")).strip()
    nonce = str(meta.get(NONCE_HEADER, "")).strip()
    if not raw_timestamp or not raw_signature or not nonce:
        raise SignatureError(
            "missing_signature", "Faltan X-IG-Timestamp, X-IG-Nonce y X-IG-Signature."
        )
    if not NONCE.match(nonce):
        raise SignatureError("invalid_nonce", "X-IG-Nonce: de 16 a 64 letras, números, - o _.")
    if not raw_timestamp.isdigit() or len(raw_timestamp) > 12:
        raise SignatureError("invalid_timestamp", "X-IG-Timestamp son segundos Unix.")
    current = now if now is not None else time.time()
    if abs(current - int(raw_timestamp)) > WINDOW_SECONDS:
        raise SignatureError("stale_signature", "La firma venció (ventana de 5 minutos).")
    scheme, _, value = raw_signature.partition("=")
    if scheme != "v1" or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise SignatureError("invalid_signature", "La firma no es válida.")
    expected = sign(secret, raw_timestamp, nonce, body)
    if not hmac.compare_digest(expected, value):
        raise SignatureError("invalid_signature", "La firma no es válida.")
    return value
