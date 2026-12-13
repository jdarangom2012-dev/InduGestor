"""Acceso a ready/meta en producción detrás de un proxy inverso (TRUSTED_PROXIES)."""

import pytest
from django.test import Client, RequestFactory

from apps.common.network import client_ip

PROXY = "10.0.0.5"


@pytest.fixture
def production(settings: object) -> None:
    settings.APP_ENV = "production"  # type: ignore[attr-defined]
    settings.INTERNAL_NETWORKS = ["192.168.10.0/24"]  # type: ignore[attr-defined]
    settings.TRUSTED_PROXIES = ["10.0.0.5/32"]  # type: ignore[attr-defined]


def get(path: str, remote: str, forwarded: str | None = None):  # type: ignore[no-untyped-def]
    extra = {"HTTP_X_FORWARDED_FOR": forwarded} if forwarded is not None else {}
    return Client(REMOTE_ADDR=remote).get(path, **extra)


@pytest.mark.usefixtures("production")
def test_cliente_interno_detras_del_proxy_accede_a_meta() -> None:
    assert get("/api/v1/meta/", PROXY, "192.168.10.20").status_code == 200


@pytest.mark.usefixtures("production")
def test_cliente_externo_detras_del_proxy_es_rechazado() -> None:
    response = get("/api/v1/meta/", PROXY, "203.0.113.7")
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


@pytest.mark.usefixtures("production")
def test_la_ip_del_proxy_por_si_sola_no_autoriza() -> None:
    # Aunque el proxy esté en una red cualquiera, sin cabecera el origen es el propio proxy.
    assert get("/api/v1/meta/", PROXY).status_code == 403


@pytest.mark.usefixtures("production")
def test_cabecera_falsificada_por_el_cliente_no_autoriza() -> None:
    # El cliente externo envía una IP interna; el proxy añade la IP real al final.
    assert get("/api/v1/meta/", PROXY, "192.168.10.20, 203.0.113.7").status_code == 403


@pytest.mark.usefixtures("production")
def test_x_forwarded_for_se_ignora_si_no_viene_de_un_proxy_confiable() -> None:
    assert get("/api/v1/meta/", "203.0.113.7", "192.168.10.20").status_code == 403


@pytest.mark.usefixtures("production")
def test_cabecera_mal_formada_se_rechaza() -> None:
    assert get("/api/v1/meta/", PROXY, "no-es-ip").status_code == 403


@pytest.mark.django_db
@pytest.mark.usefixtures("production")
def test_ready_detras_del_proxy_desde_la_red_interna() -> None:
    assert get("/api/v1/ready/", PROXY, "192.168.10.20").status_code == 200


def test_varios_proxies_encadenados(settings: object) -> None:
    settings.TRUSTED_PROXIES = ["10.0.0.0/24"]  # type: ignore[attr-defined]
    request = RequestFactory().get(
        "/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="198.51.100.9, 10.0.0.7"
    )
    assert client_ip(request) == "198.51.100.9"


def test_sin_proxies_configurados_se_usa_remote_addr(settings: object) -> None:
    settings.TRUSTED_PROXIES = []  # type: ignore[attr-defined]
    request = RequestFactory().get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(request) == "10.0.0.5"
