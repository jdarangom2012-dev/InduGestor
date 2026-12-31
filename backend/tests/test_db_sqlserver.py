"""Motor de SQL Server: reglas de la base que la aplicación da por hechas."""

import threading
import uuid

import pytest
from django.db import (
    DatabaseError,
    IntegrityError,
    NotSupportedError,
    connection,
    connections,
    transaction,
)
from django.db.models import CharField, F, Q, Value
from django.db.models.functions import Cast

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.common.db import locks
from apps.common.db.sqlserver.patterns import predicate
from apps.organization.models import Company


def company(code: str) -> Company:
    return Company.objects.create(
        code=code,
        trade_name="Ñandú",
        legal_name="Ñandú S.A.S.",
        tax_id=code,
        country="CO",
        timezone="America/Bogota",
    )


def constraint(error: pytest.ExceptionInfo[IntegrityError]) -> str:
    return error.value.__cause__.diag.constraint_name  # type: ignore[union-attr]


# --- Expresiones regulares --------------------------------------------------------------------

CASES = [
    (
        r"^[A-Z0-9][A-Z0-9_-]{0,19}$",
        ["A", "A-1_B", "A" * 20],
        ["", "a", "-A", "A B", "Á", "A" * 21],
    ),
    (r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,39}$", ["aB/1.2-x_"], ["_a", "a\\b", "año", "a "]),
    (r"^[0-9a-f]{64}$", ["0f" * 32], ["0F" * 32, "0f" * 31, "0g" * 32]),
    (r"^[A-Z]{2}$", ["CO"], ["co", "C", "COL", "C1"]),
    (r"^[A-Za-z0-9._-][A-Za-z0-9._/-]*$", ["a", ".x/y"], ["", "/a", "a b"]),
    (r"^[[:alnum:]_./-]{1,50}$", ["m³", "año", "kg/m-1"], ["", "a b", "a%", "a" * 51]),
    (r"^[^\s](.{0,98}[^\s])?$", ["a", "a b", "x" * 100], ["", " a", "a ", "\ta", "a\n", "x" * 101]),
    (r"^\S(.{0,98}\S)?$", ["a b"], [" a", "a "]),
    (r"^.{10,}$", ["1234567890"], ["123456789"]),
    (r"^\s*\S.{8,}\S\s*$", ["  1234567890 "], ["  12345678   ", "          "]),
    (
        r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$",
        ["a.b", "a1.b_c.d"],
        ["a", "a.", ".a", "a..b", "A.b", "a.1"],
    ),
    (
        r"^env:[A-Z][A-Z0-9_]{2,63}$",
        ["env:ABC", "env:A_1"],
        ["env:AB", "ENV:ABC", "env:aBC", "env:1BC"],
    ),
    (
        r"^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$",
        ["a", "sql-1.x"],
        ["", "-a", "a-", "a b"],
    ),
    (
        r"^http://(127\.0\.0\.1|localhost)(:[0-9]+)?/",
        ["http://localhost/", "http://127.0.0.1:81/a", "http://localhost:5/"],
        [
            "http://localhost",
            "http://localhost:/",
            "http://localhost:8a/",
            "https://localhost/",
            "http://x/",
        ],
    ),
]


@pytest.mark.django_db
@pytest.mark.parametrize(("pattern", "valid", "invalid"), CASES, ids=[c[0] for c in CASES])
def test_regex_translation(pattern: str, valid: list[str], invalid: list[str]) -> None:
    sql = predicate(pattern).replace("{c}", "@v")
    with connection.cursor() as cursor:
        for expected, values in ((1, valid), (0, invalid)):
            for value in values:
                cursor.execute(
                    "DECLARE @v nvarchar(300) = %s; SELECT CASE WHEN "
                    + sql.replace("%", "%%")
                    + " THEN 1 ELSE 0 END",
                    [value],
                )
                assert cursor.fetchone()[0] == expected, (pattern, value)


def test_unknown_regex_is_never_ignored() -> None:
    with pytest.raises(NotSupportedError):
        predicate(r"^(a|b)+$")


@pytest.mark.django_db
def test_regex_lookup_works_in_queries() -> None:
    company("REG-1")
    assert Company.objects.filter(code__regex=r"^[A-Z0-9][A-Z0-9_-]{0,19}$").count() == 1


# --- Restricciones ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_unique_ignores_case_and_names_the_constraint() -> None:
    company("ACME")
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        company("acme")
    assert constraint(error)
    assert Company.objects.get().trade_name == "Ñandú"


@pytest.mark.django_db
def test_null_values_do_not_collide_in_unique_fields() -> None:
    for name in ("uno", "dos"):
        User.objects.create_user(username=name, email=f"{name}@planta.test", password="x")
    assert User.objects.count() == 2


@pytest.mark.django_db
def test_uuid_is_native_and_round_trips() -> None:
    item = company("UUID")
    assert isinstance(item.pk, uuid.UUID)
    text = Company.objects.annotate(t=Cast("pk", CharField(max_length=36))).get(pk=item.pk).t
    assert text.lower() == str(item.pk)


# --- Disparadores -----------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sql", ["UPDATE audit_auditevent SET action = 'x'", "DELETE audit_auditevent"]
)
def test_audit_cannot_be_changed_even_with_sql(sql: str) -> None:
    item = AuditEvent.objects.create(action="auth.login")
    with (
        pytest.raises(IntegrityError) as error,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql)
    assert constraint(error) == "aud_event_insert_only"
    # La transacción externa sigue viva y el evento quedó igual.
    assert AuditEvent.objects.get(pk=item.pk).action == "auth.login"


@pytest.mark.django_db(transaction=True)
def test_rejected_change_is_not_saved_without_a_transaction() -> None:
    AuditEvent.objects.create(action="auth.login")
    with pytest.raises(IntegrityError), connection.cursor() as cursor:
        cursor.execute("UPDATE audit_auditevent SET action = 'x'")
    assert AuditEvent.objects.get().action == "auth.login"


@pytest.mark.django_db
def test_rejected_change_blocks_the_transaction_if_the_error_is_swallowed() -> None:
    AuditEvent.objects.create(action="auth.login")
    with pytest.raises(transaction.TransactionManagementError), transaction.atomic():
        with connection.cursor() as cursor:
            try:
                cursor.execute("UPDATE audit_auditevent SET action = 'x'")
            except IntegrityError:
                pass
        company("OTRA")
    assert AuditEvent.objects.get().action == "auth.login"


# --- Concurrencia -----------------------------------------------------------------------------


def in_thread(function) -> object:  # type: ignore[no-untyped-def]
    result: list[object] = []

    def run() -> None:
        try:
            result.append(function())
        finally:
            connections.close_all()

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(20)
    return result[0] if result else None


@pytest.mark.django_db(transaction=True)
def test_named_lock_is_exclusive_until_the_transaction_ends() -> None:
    def other() -> bool:
        with transaction.atomic():
            return locks.try_lock("prueba")

    with transaction.atomic():
        locks.lock("prueba")
        assert in_thread(other) is False
    assert in_thread(other) is True


@pytest.mark.django_db(transaction=True)
def test_skip_locked_and_readers_do_not_wait() -> None:
    first, second = company("UNO"), company("DOS")

    def free() -> list[str]:
        with transaction.atomic():
            return [c.code for c in Company.objects.select_for_update(skip_locked=True)]

    with transaction.atomic():
        Company.objects.select_for_update(of=("self",)).get(pk=first.pk)
        Company.objects.filter(pk=first.pk).update(trade_name="Cambiado")
        assert in_thread(free) == ["DOS"]
        # Quien lee ve el último valor confirmado, sin esperar.
        assert in_thread(lambda: Company.objects.get(pk=first.pk).trade_name) == "Ñandú"
    assert second.code == "DOS"


@pytest.mark.django_db(transaction=True)
def test_transaction_undone_by_the_server_is_never_half_saved() -> None:
    """Tras un THROW (o un interbloqueo) no se confirma lo que siga en la transacción externa."""
    with pytest.raises(DatabaseError), transaction.atomic():
        company("ANTES")
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET XACT_ABORT ON; THROW 51000, N'fin', 1;")
        except DatabaseError:
            pass
        company("DESPUES")
    with connection.cursor() as cursor:
        cursor.execute("SET XACT_ABORT OFF")
    assert not Company.objects.exists()


@pytest.mark.django_db
def test_expressions_in_filters() -> None:
    company("FIL")
    assert Company.objects.filter(~Q(trade_name=F("code")), country=Value("CO")).exists()
