"""Comprobaciones de despliegue propias de la seguridad."""

from typing import Any

from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def redis_required_in_production(app_configs: Any, **kwargs: Any) -> list[Warning]:
    if settings.APP_ENV == "production" and not getattr(settings, "REDIS_CONFIGURED", False):
        return [
            Warning(
                "REDIS_URL no está definido en producción.",
                hint=(
                    "Con varios procesos o instancias de Django, el bloqueo por intentos fallidos "
                    "y la limitación de solicitudes necesitan una caché compartida (Redis)."
                ),
                id="security.W001",
            )
        ]
    return []
