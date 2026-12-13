"""URLconf de prueba con una vista que falla, para verificar el manejo de errores 500."""

from django.http import HttpRequest, HttpResponse
from django.urls import path

from config.urls import urlpatterns as base_patterns


def failing_view(_: HttpRequest) -> HttpResponse:
    raise RuntimeError("detalle-interno que no debe salir al cliente")


urlpatterns = [path("api/v1/falla/", failing_view), *base_patterns]
handler404 = "apps.common.errors.handler404"
handler500 = "apps.common.errors.handler500"
