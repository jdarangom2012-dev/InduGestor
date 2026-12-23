"""``Idempotency-Key`` de las acciones mutables de ejecución.

Alcance: usuario + operación + recurso. La clave se guarda como SHA-256; la solicitud, como
SHA-256 del cuerpo JSON canónico. El registro se inserta al empezar la transacción de la acción:

- Una repetición con el mismo cuerpo devuelve la respuesta guardada (cabecera
  ``Idempotent-Replayed: true``); con otro cuerpo responde ``409 idempotency_conflict``.
- Dos solicitudes simultáneas con la misma clave: la segunda espera en el índice único hasta que
  la primera confirma y entonces repite su respuesta. Si la primera falla, su transacción se
  deshace junto con el registro y la segunda se ejecuta normalmente.
- Solo se guardan respuestas exitosas: un error no consume la clave.
- La clave vence a las 24 horas; después puede reutilizarse.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.request import Request
from rest_framework.response import Response

from apps.common.errors import Conflict

from .models import IDEMPOTENCY_HOURS, ExecutionIdempotency

HEADER = "Idempotency-Key"
KEY_MAX = 200


class KeyRequired(APIException):
    status_code = 400
    default_detail = "La acción requiere la cabecera Idempotency-Key."
    default_code = "idempotency_key_required"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def request_hash(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), cls=DjangoJSONEncoder)
    return _sha(text)


def key_of(request: Request) -> str:
    key = (request.headers.get(HEADER) or "").strip()
    if not key or len(key) > KEY_MAX or not key.isprintable():
        raise KeyRequired()
    return key


def run(
    request: Request, operation: str, resource: str, action: Callable[[], Response]
) -> Response:
    key_hash = _sha(key_of(request))
    body_hash = request_hash(request.data if hasattr(request.data, "keys") else {})
    user = request.user
    scope = {"user": user, "operation": operation, "resource": str(resource), "key_hash": key_hash}
    with transaction.atomic():
        now = timezone.now()
        ExecutionIdempotency.objects.filter(**scope, expires_at__lte=now).delete()
        try:
            with transaction.atomic():
                record = ExecutionIdempotency.objects.create(
                    **scope,
                    request_hash=body_hash,
                    expires_at=now + timedelta(hours=IDEMPOTENCY_HOURS),
                )
        except IntegrityError:
            existing = ExecutionIdempotency.objects.select_for_update().filter(**scope).first()
            if existing is None or existing.status_code == 0:
                raise Conflict(
                    "Otra solicitud con la misma clave está en curso. Reintenta.",
                    code="idempotency_in_progress",
                ) from None
            if existing.request_hash != body_hash:
                raise Conflict(
                    "La clave de idempotencia ya se usó con otro contenido.",
                    code="idempotency_conflict",
                ) from None
            return Response(
                existing.response,
                status=existing.status_code,
                headers={"Idempotent-Replayed": "true"},
            )
        response = action()
        record.status_code = response.status_code
        record.response = json.loads(json.dumps(response.data, cls=DjangoJSONEncoder))
        record.save(update_fields=["status_code", "response"])
        return response
