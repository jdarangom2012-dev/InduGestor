"""Secuencia ``integrations_message_seq`` para el cursor de salida."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("integrations", "0001_initial")]

    operations = [
        migrations.RunSQL(
            ["CREATE SEQUENCE integrations_message_seq AS bigint START WITH 1 INCREMENT BY 1"],
            ["DROP SEQUENCE integrations_message_seq"],
        )
    ]
