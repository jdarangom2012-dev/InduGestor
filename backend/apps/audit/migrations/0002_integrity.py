"""Reglas de integridad en SQL Server.

- ``dbo.ig_reject``: lo que llaman los disparadores para rechazar un cambio (ver
  ``apps.common.db.sqlserver.guards``).
- La auditoría solo admite inserciones, también desde fuera de la aplicación.
"""

from django.db import migrations

from apps.common.db.sqlserver.guards import CREATE_REJECT, DROP_REJECT, GUARD_HEAD

AUDIT_GUARD = f"""
CREATE TRIGGER aud_event_insert_only ON audit_auditevent AFTER UPDATE, DELETE
AS
BEGIN
    {GUARD_HEAD}
    IF EXISTS (SELECT 1 FROM deleted)
    BEGIN
        EXEC dbo.ig_reject N'aud_event_insert_only',
            N'Los eventos de auditoría no se modifican ni se eliminan.';
        RETURN;
    END
END
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [
        migrations.RunSQL([CREATE_REJECT], [DROP_REJECT]),
        migrations.RunSQL([AUDIT_GUARD], ["DROP TRIGGER IF EXISTS aud_event_insert_only"]),
    ]
