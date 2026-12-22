"""Integridad de recetas en PostgreSQL (además de los servicios).

1. FK compuestas: producto, tipo, versión, material y tipo de equipo de la misma empresa.
2. Restricción de exclusión (``btree_gist``): dos versiones aprobadas de una receta no tienen
   vigencias solapadas (límites inclusivos; sin fecha final = abierta).
3. Disparadores:
   - versión: se inserta en borrador; transiciones válidas (borrador → en revisión → aprobada o
     rechazada; aprobada → obsoleta); fuera del borrador el contenido no cambia; la aprobada solo
     cambia a obsoleta (con su actor y fecha); rechazada y obsoleta no cambian; solo se elimina un
     borrador.
   - componentes, parámetros y adjuntos: solo se insertan, cambian o eliminan en un borrador.
   - decisiones: solo inserción.
   - tipo y receta: empresa, código, producto y tipo no cambian.
"""

from django.db import migrations

COMPOSITE = """
ALTER TABLE recipes_recipe
    ADD CONSTRAINT rcp_recipe_product_same_company_fk
    FOREIGN KEY (product_id, company_id) REFERENCES catalog_product (id, company_id);
ALTER TABLE recipes_recipe
    ADD CONSTRAINT rcp_recipe_type_same_company_fk
    FOREIGN KEY (recipe_type_id, company_id) REFERENCES recipes_recipetype (id, company_id);
ALTER TABLE recipes_recipeversion
    ADD CONSTRAINT rcp_ver_recipe_same_company_fk
    FOREIGN KEY (recipe_id, company_id) REFERENCES recipes_recipe (id, company_id);
ALTER TABLE recipes_recipecomponent
    ADD CONSTRAINT rcp_comp_version_same_company_fk
    FOREIGN KEY (version_id, company_id) REFERENCES recipes_recipeversion (id, company_id);
ALTER TABLE recipes_recipecomponent
    ADD CONSTRAINT rcp_comp_material_same_company_fk
    FOREIGN KEY (material_id, company_id) REFERENCES catalog_material (id, company_id);
ALTER TABLE recipes_processparameter
    ADD CONSTRAINT rcp_param_version_same_company_fk
    FOREIGN KEY (version_id, company_id) REFERENCES recipes_recipeversion (id, company_id);
ALTER TABLE recipes_processparameter
    ADD CONSTRAINT rcp_param_type_same_company_fk
    FOREIGN KEY (equipment_type_id, company_id) REFERENCES assets_equipmenttype (id, company_id);
ALTER TABLE recipes_recipeattachment
    ADD CONSTRAINT rcp_att_version_same_company_fk
    FOREIGN KEY (version_id, company_id) REFERENCES recipes_recipeversion (id, company_id);
ALTER TABLE recipes_approvaldecision
    ADD CONSTRAINT rcp_dec_version_same_company_fk
    FOREIGN KEY (version_id, company_id) REFERENCES recipes_recipeversion (id, company_id);
ALTER TABLE recipes_recipeversion
    ADD CONSTRAINT rcp_ver_no_overlap
    EXCLUDE USING gist (
        recipe_id WITH =,
        daterange(effective_from, effective_to, '[]') WITH &&
    ) WHERE (status = 'approved');
"""

COMPOSITE_DROP = """
ALTER TABLE recipes_recipeversion DROP CONSTRAINT rcp_ver_no_overlap;
ALTER TABLE recipes_approvaldecision DROP CONSTRAINT rcp_dec_version_same_company_fk;
ALTER TABLE recipes_recipeattachment DROP CONSTRAINT rcp_att_version_same_company_fk;
ALTER TABLE recipes_processparameter DROP CONSTRAINT rcp_param_type_same_company_fk;
ALTER TABLE recipes_processparameter DROP CONSTRAINT rcp_param_version_same_company_fk;
ALTER TABLE recipes_recipecomponent DROP CONSTRAINT rcp_comp_material_same_company_fk;
ALTER TABLE recipes_recipecomponent DROP CONSTRAINT rcp_comp_version_same_company_fk;
ALTER TABLE recipes_recipeversion DROP CONSTRAINT rcp_ver_recipe_same_company_fk;
ALTER TABLE recipes_recipe DROP CONSTRAINT rcp_recipe_type_same_company_fk;
ALTER TABLE recipes_recipe DROP CONSTRAINT rcp_recipe_product_same_company_fk;
"""

TRIGGERS = r"""
CREATE FUNCTION recipes_version_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'Una versión nueva empieza en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'Solo se elimina una versión en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_immutable';
        END IF;
        RETURN OLD;
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status AND NOT (
           (OLD.status = 'draft' AND NEW.status = 'in_review')
        OR (OLD.status = 'in_review' AND NEW.status IN ('approved', 'rejected'))
        OR (OLD.status = 'approved' AND NEW.status = 'obsolete')
    ) THEN
        RAISE EXCEPTION 'Transición de estado no válida: % → %.', OLD.status, NEW.status
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_transition';
    END IF;
    IF OLD.status = 'draft' THEN
        RETURN NEW;
    END IF;
    -- Fuera del borrador, el contenido y la identidad de la versión no cambian.
    IF ROW(NEW.company_id, NEW.recipe_id, NEW.version_no, NEW.base_quantity, NEW.base_uom_id,
           NEW.expected_yield_percent, NEW.min_scale_quantity, NEW.max_scale_quantity,
           NEW.effective_from, NEW.effective_to, NEW.change_summary, NEW.cloned_from_id,
           NEW.editor_ids, NEW.created_at, NEW.created_by_id, NEW.submitted_by_id,
           NEW.submitted_at)
       IS DISTINCT FROM
       ROW(OLD.company_id, OLD.recipe_id, OLD.version_no, OLD.base_quantity, OLD.base_uom_id,
           OLD.expected_yield_percent, OLD.min_scale_quantity, OLD.max_scale_quantity,
           OLD.effective_from, OLD.effective_to, OLD.change_summary, OLD.cloned_from_id,
           OLD.editor_ids, OLD.created_at, OLD.created_by_id, OLD.submitted_by_id,
           OLD.submitted_at) THEN
        RAISE EXCEPTION 'La versión ya no es un borrador: su contenido es inmutable.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_immutable';
    END IF;
    IF OLD.status IN ('rejected', 'obsolete')
       OR (OLD.status = 'approved' AND NEW.status = 'approved') THEN
        IF ROW(NEW.*) IS DISTINCT FROM ROW(OLD.*) THEN
            RAISE EXCEPTION 'La versión % no se modifica.', OLD.status
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_immutable';
        END IF;
    END IF;
    IF OLD.status = 'approved'
       AND ROW(NEW.policy_snapshot, NEW.hash_schema, NEW.content_hash, NEW.approved_by_id,
               NEW.approved_at)
           IS DISTINCT FROM
           ROW(OLD.policy_snapshot, OLD.hash_schema, OLD.content_hash, OLD.approved_by_id,
               OLD.approved_at) THEN
        RAISE EXCEPTION 'La aprobación y el hash de una versión aprobada no cambian.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_immutable';
    END IF;
    IF OLD.status = 'in_review'
       AND (NEW.obsoleted_by_id IS NOT NULL OR NEW.obsoleted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Una versión en revisión no se obsoleta.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_transition';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rcp_ver_guard BEFORE INSERT OR UPDATE OR DELETE ON recipes_recipeversion
    FOR EACH ROW EXECUTE FUNCTION recipes_version_guard();

CREATE FUNCTION recipes_child_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    current_status text;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        SELECT status INTO current_status FROM recipes_recipeversion WHERE id = OLD.version_id;
        IF current_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Solo se modifica el contenido de una versión en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_child_not_draft';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT status INTO current_status FROM recipes_recipeversion WHERE id = NEW.version_id;
        IF current_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Solo se modifica el contenido de una versión en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_child_not_draft';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER rcp_comp_guard BEFORE INSERT OR UPDATE OR DELETE ON recipes_recipecomponent
    FOR EACH ROW EXECUTE FUNCTION recipes_child_guard();
CREATE TRIGGER rcp_param_guard BEFORE INSERT OR UPDATE OR DELETE ON recipes_processparameter
    FOR EACH ROW EXECUTE FUNCTION recipes_child_guard();
CREATE TRIGGER rcp_att_guard BEFORE INSERT OR UPDATE OR DELETE ON recipes_recipeattachment
    FOR EACH ROW EXECUTE FUNCTION recipes_child_guard();

CREATE FUNCTION recipes_decision_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Las decisiones de aprobación son de solo inserción.'
        USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_decision_immutable';
END;
$$;
CREATE TRIGGER rcp_dec_guard BEFORE UPDATE OR DELETE ON recipes_approvaldecision
    FOR EACH ROW EXECUTE FUNCTION recipes_decision_guard();

CREATE FUNCTION recipes_identity_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.company_id IS DISTINCT FROM OLD.company_id OR NEW.code IS DISTINCT FROM OLD.code
       OR (TG_TABLE_NAME = 'recipes_recipe' AND (
              to_jsonb(NEW) -> 'product_id' IS DISTINCT FROM to_jsonb(OLD) -> 'product_id'
           OR to_jsonb(NEW) -> 'recipe_type_id' IS DISTINCT FROM to_jsonb(OLD) -> 'recipe_type_id'
       )) THEN
        RAISE EXCEPTION 'La empresa, el código, el producto y el tipo no cambian.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_identity_immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER rcp_type_identity BEFORE UPDATE ON recipes_recipetype
    FOR EACH ROW EXECUTE FUNCTION recipes_identity_guard();
CREATE TRIGGER rcp_recipe_identity BEFORE UPDATE ON recipes_recipe
    FOR EACH ROW EXECUTE FUNCTION recipes_identity_guard();
"""

TRIGGERS_DROP = """
DROP TRIGGER rcp_recipe_identity ON recipes_recipe;
DROP TRIGGER rcp_type_identity ON recipes_recipetype;
DROP FUNCTION recipes_identity_guard();
DROP TRIGGER rcp_dec_guard ON recipes_approvaldecision;
DROP FUNCTION recipes_decision_guard();
DROP TRIGGER rcp_att_guard ON recipes_recipeattachment;
DROP TRIGGER rcp_param_guard ON recipes_processparameter;
DROP TRIGGER rcp_comp_guard ON recipes_recipecomponent;
DROP FUNCTION recipes_child_guard();
DROP TRIGGER rcp_ver_guard ON recipes_recipeversion;
DROP FUNCTION recipes_version_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("recipes", "0001_initial"),
        ("catalog", "0002_integrity"),
        ("assets", "0002_integrity"),
    ]

    operations = [
        migrations.RunSQL(COMPOSITE, COMPOSITE_DROP),
        migrations.RunSQL(TRIGGERS, TRIGGERS_DROP),
    ]
