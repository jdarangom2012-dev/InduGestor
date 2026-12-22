"""Almacenamiento de los originales detrás de una interfaz intercambiable.

El backend actual (``database``) guarda el contenido cifrado con AES-256-GCM en ``StoredFile``.
Otro backend (disco u objetos) puede implementarse sin cambiar el modelo: el lote solo conoce la
referencia y el SHA-256. La clave viene de ``IMPORT_FILES_KEY`` (obligatoria en producción); en
desarrollo y pruebas, sin valor, se deriva de ``SECRET_KEY``. La clave nunca se guarda: solo su
identificador (``key_id``), para saber con cuál se cifró.
"""

import base64
import hashlib
import os
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from .models import StoredFile


def _key() -> bytes:
    configured = settings.IMPORT_FILES_KEY
    if configured:
        try:
            key = base64.b64decode(configured, validate=True)
        except ValueError:
            raise ImproperlyConfigured("IMPORT_FILES_KEY debe estar en base64.") from None
        if len(key) != 32:
            raise ImproperlyConfigured("IMPORT_FILES_KEY debe tener 32 bytes.")
        return key
    return hashlib.sha256(b"indugestor.imports.v1:" + settings.SECRET_KEY.encode()).digest()


def key_id(key: bytes) -> str:
    return hashlib.sha256(b"key-id:" + key).hexdigest()[:16]


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class Storage(Protocol):
    def save(self, company_id: UUID, content: bytes, retention_days: int) -> StoredFile: ...

    def load(self, stored: StoredFile) -> bytes: ...

    def purge(self, stored: StoredFile) -> None: ...


class DatabaseStorage:
    name = "database"

    def save(self, company_id: UUID, content: bytes, retention_days: int) -> StoredFile:
        key = _key()
        nonce = os.urandom(12)
        digest = sha256(content)
        # El SHA-256 y la empresa van como datos asociados: un contenido movido de fila no descifra.
        ciphertext = AESGCM(key).encrypt(nonce, content, f"{company_id}:{digest}".encode())
        return StoredFile.objects.create(
            company_id=company_id,
            backend=self.name,
            key_id=key_id(key),
            nonce=nonce,
            ciphertext=ciphertext,
            size=len(content),
            sha256=digest,
            retain_until=timezone.now() + timedelta(days=retention_days),
        )

    def load(self, stored: StoredFile) -> bytes:
        if stored.ciphertext is None:
            raise FileNotFoundError("El original fue eliminado al vencer su retención.")
        key = _key()
        if key_id(key) != stored.key_id:
            raise ImproperlyConfigured("El original se cifró con otra clave de importación.")
        content = AESGCM(key).decrypt(
            bytes(stored.nonce),
            bytes(stored.ciphertext),
            f"{stored.company_id}:{stored.sha256}".encode(),
        )
        if sha256(content) != stored.sha256:
            raise ValueError("El original no coincide con su SHA-256.")
        return content

    def purge(self, stored: StoredFile) -> None:
        stored.ciphertext = None
        stored.purged_at = timezone.now()
        stored.save(update_fields=["ciphertext", "purged_at"])


def get_storage() -> Storage:
    return DatabaseStorage()
