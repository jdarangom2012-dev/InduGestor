import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import User

PASSWORD = "Planta-Segura-2027"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()


@pytest.fixture
def api() -> APIClient:
    return APIClient(enforce_csrf_checks=True)


@pytest.fixture
def user(db: None) -> User:
    return User.objects.create_user(
        username="operario1",
        email="operario1@planta.test",
        password=PASSWORD,
        full_name="Ana Pérez",
    )


def csrf(client: APIClient) -> str:
    client.get("/api/v1/auth/csrf/")
    return client.cookies["csrftoken"].value


def login(client: APIClient, username: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    token = csrf(client)
    return client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )


# --- Estructura organizacional (Sprint 01) -----------------------------------------------------


def make_user(username: str, *groups: str, access: tuple = (), superuser: bool = False) -> User:  # type: ignore[type-arg]
    """Usuario con grupos y accesos ``[(empresa, planta|None), ...]``."""
    from django.contrib.auth.models import Group

    from apps.organization.models import OrganizationAccess

    user = User.objects.create_user(
        username=username,
        email=f"{username}@planta.test",
        password=PASSWORD,
        is_superuser=superuser,
        is_staff=superuser,
    )
    for name in groups:
        user.groups.add(Group.objects.get(name=name))
    for company, plant in access:
        OrganizationAccess.objects.create(user=user, company=company, plant=plant)
    return user


def client_for(user: User) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client


@pytest.fixture
def org(db: None) -> dict[str, object]:
    """Dos empresas con estructura mínima: A (sede, 2 plantas, áreas, línea) y B."""
    from datetime import date, time

    from apps.organization.models import Area, Company, Plant, ProductionLine, Shift, Site

    a = Company.objects.create(
        code="EMP-A",
        legal_name="Empresa A S.A.S.",
        trade_name="Empresa A",
        tax_id="900-A",
        country="CO",
        timezone="America/Bogota",
    )
    b = Company.objects.create(
        code="EMP-B",
        legal_name="Empresa B S.A.",
        trade_name="Empresa B",
        tax_id="900-B",
        country="MX",
        timezone="America/Mexico_City",
    )
    site_a = Site.objects.create(
        company=a,
        code="S1",
        name="Sede Uno",
        city="Ciudad A",
        country="CO",
        timezone="America/Bogota",
    )
    plant_a1 = Plant.objects.create(
        site=site_a, code="P1", name="Planta Uno", timezone="America/Bogota"
    )
    plant_a2 = Plant.objects.create(
        site=site_a, code="P2", name="Planta Dos", timezone="America/Bogota"
    )
    area_a = Area.objects.create(plant=plant_a1, code="PROD", name="Producción")
    line_a = ProductionLine.objects.create(plant=plant_a1, area=area_a, code="L1", name="Línea Uno")
    shift_a = Shift.objects.create(
        plant=plant_a1,
        code="T1",
        name="Mañana",
        start_time=time(6),
        end_time=time(14),
        effective_from=date(2027, 1, 1),
    )
    site_b = Site.objects.create(
        company=b,
        code="S1",
        name="Sede B",
        city="Ciudad B",
        country="MX",
        timezone="America/Mexico_City",
    )
    plant_b = Plant.objects.create(
        site=site_b, code="P1", name="Planta B", timezone="America/Mexico_City"
    )
    area_b = Area.objects.create(plant=plant_b, code="PROD", name="Producción B")
    return {
        "a": a,
        "b": b,
        "site_a": site_a,
        "plant_a1": plant_a1,
        "plant_a2": plant_a2,
        "area_a": area_a,
        "line_a": line_a,
        "shift_a": shift_a,
        "site_b": site_b,
        "plant_b": plant_b,
        "area_b": area_b,
    }


@pytest.fixture
def admin_client(db: None) -> APIClient:
    return client_for(make_user("raiz", superuser=True))


@pytest.fixture
def corp_a(org: dict[str, object]) -> User:
    return make_user("corp.a", "Administrador corporativo", access=((org["a"], None),))


@pytest.fixture
def plant_admin(org: dict[str, object]) -> User:
    return make_user("planta.a1", "Administrador de planta", access=((org["a"], org["plant_a1"]),))


@pytest.fixture
def viewer(org: dict[str, object]) -> User:
    return make_user("consulta", "Supervisor", access=((org["a"], None), (org["b"], None)))
