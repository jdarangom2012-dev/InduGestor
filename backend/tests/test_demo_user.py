from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def test_crea_usuario_demo_sin_privilegios(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "Demo-Local-2027-x")
    out = StringIO()
    call_command("create_demo_user", stdout=out)
    user = User.objects.get(username="demo")
    assert user.check_password("Demo-Local-2027-x")
    assert not user.is_staff and not user.is_superuser
    assert "Demo-Local-2027-x" not in out.getvalue()


def test_no_cambia_la_clave_sin_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "Primera-Clave-2027")
    call_command("create_demo_user", stdout=StringIO())
    monkeypatch.setenv("DEMO_USER_PASSWORD", "Segunda-Clave-2027")
    call_command("create_demo_user", stdout=StringIO())
    assert User.objects.get(username="demo").check_password("Primera-Clave-2027")


def test_no_se_crea_en_produccion(settings: object) -> None:
    settings.APP_ENV = "production"  # type: ignore[attr-defined]
    with pytest.raises(CommandError):
        call_command("create_demo_user", stdout=StringIO())
    assert not User.objects.filter(username="demo").exists()
