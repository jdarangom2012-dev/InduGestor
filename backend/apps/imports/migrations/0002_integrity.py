"""Integridad de la importación en PostgreSQL (además de los servicios).

1. FK compuestas: perfil, versión, lote, planta, archivo y staging de la misma empresa.
2. Disparadores:
   - versión de perfil: nace en borrador; transiciones borrador → aprobada → retirada; fuera del
     borrador la definición, el perfil y el número no cambian; solo se elimina un borrador.
   - mensajes de importación: solo inserción.
"""

from django.db import migrations

COMPOSITE = """
ALTER TABLE imports_importprofileversion
    ADD CONSTRAINT imp_pver_profile_same_company_fk
    FOREIGN KEY (profile_id, company_id) REFERENCES imports_importprofile (id, company_id);
ALTER TABLE imports_importbatch
    ADD CONSTRAINT imp_batch_pver_same_company_fk
    FOREIGN KEY (profile_version_id, company_id)
    REFERENCES imports_importprofileversion (id, company_id);
ALTER TABLE imports_importbatch
    ADD CONSTRAINT imp_batch_plant_same_company_fk
    FOREIGN KEY (plant_id, company_id) REFERENCES organization_plant (id, company_id);
ALTER TABLE imports_importfile
    ADD CONSTRAINT imp_file_batch_same_company_fk
    FOREIGN KEY (batch_id, company_id) REFERENCES imports_importbatch (id, company_id);
ALTER TABLE imports_stagedorder
    ADD CONSTRAINT imp_staged_batch_same_company_fk
    FOREIGN KEY (batch_id, company_id) REFERENCES imports_importbatch (id, company_id);
ALTER TABLE imports_stagedorderline
    ADD CONSTRAINT imp_sline_batch_same_company_fk
    FOREIGN KEY (batch_id, company_id) REFERENCES imports_importbatch (id, company_id);
ALTER TABLE imports_importmessage
    ADD CONSTRAINT imp_msg_batch_same_company_fk
    FOREIGN KEY (batch_id, company_id) REFERENCES imports_importbatch (id, company_id);
"""

COMPOSITE_REVERSE = """
ALTER TABLE imports_importmessage DROP CONSTRAINT imp_msg_batch_same_company_fk;
ALTER TABLE imports_stagedorderline DROP CONSTRAINT imp_sline_batch_same_company_fk;
ALTER TABLE imports_stagedorder DROP CONSTRAINT imp_staged_batch_same_company_fk;
ALTER TABLE imports_importfile DROP CONSTRAINT imp_file_batch_same_company_fk;
ALTER TABLE imports_importbatch DROP CONSTRAINT imp_batch_plant_same_company_fk;
ALTER TABLE imports_importbatch DROP CONSTRAINT imp_batch_pver_same_company_fk;
ALTER TABLE imports_importprofileversion DROP CONSTRAINT imp_pver_profile_same_company_fk;
"""

GUARDS = r"""
CREATE OR REPLACE FUNCTION imports_profile_version_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'Solo se elimina una versión de perfil en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_pver_immutable';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'Una versión de perfil nueva empieza en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_pver_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'draft' AND NEW.status = 'approved')
        OR (OLD.status = 'approved' AND NEW.status = 'retired')
    ) THEN
        RAISE EXCEPTION 'Transición de versión de perfil no válida: % → %.', OLD.status, NEW.status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_pver_transition';
    END IF;
    IF OLD.status <> 'draft'
       AND ROW(NEW.company_id, NEW.profile_id, NEW.version_no, NEW.definition,
               NEW.change_summary, NEW.cloned_from_id, NEW.approved_by_id, NEW.approved_at)
           IS DISTINCT FROM
           ROW(OLD.company_id, OLD.profile_id, OLD.version_no, OLD.definition,
               OLD.change_summary, OLD.cloned_from_id, OLD.approved_by_id, OLD.approved_at) THEN
        RAISE EXCEPTION 'Una versión de perfil aprobada es inmutable; clónala para cambiarla.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_pver_immutable';
    END IF;
    IF OLD.status = 'retired' AND ROW(NEW.*) IS DISTINCT FROM ROW(OLD.*) THEN
        RAISE EXCEPTION 'Una versión de perfil retirada no cambia.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_pver_immutable';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER imp_pver_guard
    BEFORE INSERT OR UPDATE OR DELETE ON imports_importprofileversion
    FOR EACH ROW EXECUTE FUNCTION imports_profile_version_guard();

CREATE OR REPLACE FUNCTION imports_message_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Los mensajes de importación son de solo inserción.'
        USING ERRCODE = 'check_violation', CONSTRAINT = 'imp_msg_insert_only';
END;
$$;

CREATE TRIGGER imp_msg_guard
    BEFORE UPDATE OR DELETE ON imports_importmessage
    FOR EACH ROW EXECUTE FUNCTION imports_message_guard();
"""

GUARDS_REVERSE = """
DROP TRIGGER IF EXISTS imp_msg_guard ON imports_importmessage;
DROP FUNCTION IF EXISTS imports_message_guard();
DROP TRIGGER IF EXISTS imp_pver_guard ON imports_importprofileversion;
DROP FUNCTION IF EXISTS imports_profile_version_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("imports", "0001_initial")]

    operations = [
        migrations.RunSQL(COMPOSITE, COMPOSITE_REVERSE),
        migrations.RunSQL(GUARDS, GUARDS_REVERSE),
    ]
