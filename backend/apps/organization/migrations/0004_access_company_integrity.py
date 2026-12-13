"""Integridad de OrganizationAccess en PostgreSQL: la planta del acceso pertenece a su empresa.

Antes la regla solo estaba en ``OrganizationAccess.clean()``, que Django no ejecuta en
``objects.create()``, importaciones ni escrituras directas. Ahora:

1. ``Plant.company`` copia ``site.company``; la FK compuesta (site_id, company_id) →
   sede (id, company_id) impide que la copia difiera de la sede.
2. La FK compuesta (plant_id, company_id) de ``OrganizationAccess`` → planta (id, company_id)
   impide un acceso "empresa A + planta de la empresa B". Con ``plant_id`` nulo (acceso a toda
   la empresa) PostgreSQL no la evalúa (MATCH SIMPLE).

Las dos son inmediatas (no diferidas): el padre siempre existe antes que el hijo.
"""

import django.db.models.deletion
from django.db import migrations, models

BACKFILL = """
UPDATE organization_plant AS p
   SET company_id = s.company_id
  FROM organization_site AS s
 WHERE s.id = p.site_id;
"""

FORWARD = """
ALTER TABLE organization_plant
    ADD CONSTRAINT org_plant_site_same_company_fk
    FOREIGN KEY (site_id, company_id) REFERENCES organization_site (id, company_id);
ALTER TABLE organization_organizationaccess
    ADD CONSTRAINT org_access_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
"""

BACKWARD = """
ALTER TABLE organization_organizationaccess DROP CONSTRAINT org_access_plant_same_company_fk;
ALTER TABLE organization_plant DROP CONSTRAINT org_plant_site_same_company_fk;
"""


class Migration(migrations.Migration):
    dependencies = [("organization", "0003_roles")]

    operations = [
        migrations.AddField(
            model_name="plant",
            name="company",
            field=models.ForeignKey(
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="organization.company",
                verbose_name="empresa",
            ),
        ),
        migrations.RunSQL(BACKFILL, migrations.RunSQL.noop),
        migrations.AlterField(
            model_name="plant",
            name="company",
            field=models.ForeignKey(
                editable=False,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="organization.company",
                verbose_name="empresa",
            ),
        ),
        migrations.AddConstraint(
            model_name="site",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="org_site_id_company_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="plant",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="org_plant_id_company_uniq"
            ),
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
