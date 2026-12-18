"""Integridad del catálogo que solo PostgreSQL puede garantizar.

1. FK compuestas (hija, empresa) → (padre, empresa): la categoría padre, la categoría de un
   material o producto y el propietario de un código alterno son de la **misma empresa**.
   Con la columna nula (sin padre o sin categoría) PostgreSQL no las evalúa (MATCH SIMPLE).
2. Disparador de jerarquía en cada árbol de categorías: rechaza ciclos indirectos y
   profundidad mayor que 10, con bloqueo consultivo por empresa para que dos movimientos
   concurrentes no formen un ciclo entre ambos.
3. Códigos alternos: vigencia posterior al inicio (o a la creación) y restricción de exclusión
   (``btree_gist``) que impide vigencias activas solapadas para empresa + tipo + sistema +
   código sin distinguir mayúsculas. Al ser global para el tipo, también impide que un mismo
   propietario repita sistema y código en vigencias solapadas.
"""

from django.contrib.postgres.operations import BtreeGistExtension
from django.db import migrations

MAX_DEPTH = 10

TREE_GUARD = f"""
CREATE FUNCTION catalog_category_tree_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    ancestors integer := 0;
    height integer := 1;
    cycle boolean := false;
    prefix text := TG_ARGV[0];
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id THEN
        RETURN NEW;
    END IF;
    -- Serializa los cambios de jerarquía de la misma empresa en este árbol.
    PERFORM pg_advisory_xact_lock(hashtext(TG_TABLE_NAME), hashtext(NEW.company_id::text));
    IF NEW.parent_id IS NOT NULL THEN
        EXECUTE format($q$
            WITH RECURSIVE up(id, parent_id, lvl, path) AS (
                SELECT id, parent_id, 1, ARRAY[id] FROM %I WHERE id = $1
                UNION ALL
                SELECT c.id, c.parent_id, up.lvl + 1, up.path || c.id
                  FROM %I c JOIN up ON c.id = up.parent_id
                 WHERE NOT c.id = ANY(up.path) AND up.lvl <= {MAX_DEPTH + 1}
            )
            SELECT coalesce(max(lvl), 0), coalesce(bool_or(id = $2), false) FROM up
        $q$, TG_TABLE_NAME, TG_TABLE_NAME)
        INTO ancestors, cycle USING NEW.parent_id, NEW.id;
        IF cycle THEN
            RAISE EXCEPTION 'La categoría no puede quedar dentro de su propia rama.'
                USING ERRCODE = 'check_violation', CONSTRAINT = prefix || '_no_cycle';
        END IF;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        EXECUTE format($q$
            WITH RECURSIVE down(id, lvl, path) AS (
                SELECT id, 1, ARRAY[id] FROM %I WHERE id = $1
                UNION ALL
                SELECT c.id, down.lvl + 1, down.path || c.id
                  FROM %I c JOIN down ON c.parent_id = down.id
                 WHERE NOT c.id = ANY(down.path) AND down.lvl <= {MAX_DEPTH + 1}
            )
            SELECT coalesce(max(lvl), 1) FROM down
        $q$, TG_TABLE_NAME, TG_TABLE_NAME)
        INTO height USING NEW.id;
    END IF;
    IF ancestors + height > {MAX_DEPTH} THEN
        RAISE EXCEPTION 'La jerarquía supera {MAX_DEPTH} niveles.'
            USING ERRCODE = 'check_violation', CONSTRAINT = prefix || '_max_depth';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER cat_mcat_tree_guard
    BEFORE INSERT OR UPDATE OF parent_id, company_id ON catalog_materialcategory
    FOR EACH ROW EXECUTE FUNCTION catalog_category_tree_guard('cat_mcat');
CREATE TRIGGER cat_pcat_tree_guard
    BEFORE INSERT OR UPDATE OF parent_id, company_id ON catalog_productcategory
    FOR EACH ROW EXECUTE FUNCTION catalog_category_tree_guard('cat_pcat');
"""

TREE_GUARD_DROP = """
DROP TRIGGER cat_pcat_tree_guard ON catalog_productcategory;
DROP TRIGGER cat_mcat_tree_guard ON catalog_materialcategory;
DROP FUNCTION catalog_category_tree_guard();
"""

COMPOSITE_KEYS = """
ALTER TABLE catalog_materialcategory
    ADD CONSTRAINT cat_mcat_parent_same_company_fk
    FOREIGN KEY (parent_id, company_id) REFERENCES catalog_materialcategory (id, company_id);
ALTER TABLE catalog_productcategory
    ADD CONSTRAINT cat_pcat_parent_same_company_fk
    FOREIGN KEY (parent_id, company_id) REFERENCES catalog_productcategory (id, company_id);
ALTER TABLE catalog_material
    ADD CONSTRAINT cat_mat_category_same_company_fk
    FOREIGN KEY (category_id, company_id) REFERENCES catalog_materialcategory (id, company_id);
ALTER TABLE catalog_product
    ADD CONSTRAINT cat_prod_category_same_company_fk
    FOREIGN KEY (category_id, company_id) REFERENCES catalog_productcategory (id, company_id);
ALTER TABLE catalog_alternatecode
    ADD CONSTRAINT cat_alt_material_same_company_fk
    FOREIGN KEY (material_id, company_id) REFERENCES catalog_material (id, company_id);
ALTER TABLE catalog_alternatecode
    ADD CONSTRAINT cat_alt_product_same_company_fk
    FOREIGN KEY (product_id, company_id) REFERENCES catalog_product (id, company_id);
"""

COMPOSITE_KEYS_DROP = """
ALTER TABLE catalog_alternatecode DROP CONSTRAINT cat_alt_product_same_company_fk;
ALTER TABLE catalog_alternatecode DROP CONSTRAINT cat_alt_material_same_company_fk;
ALTER TABLE catalog_product DROP CONSTRAINT cat_prod_category_same_company_fk;
ALTER TABLE catalog_material DROP CONSTRAINT cat_mat_category_same_company_fk;
ALTER TABLE catalog_productcategory DROP CONSTRAINT cat_pcat_parent_same_company_fk;
ALTER TABLE catalog_materialcategory DROP CONSTRAINT cat_mcat_parent_same_company_fk;
"""

ALTERNATE_CODES = """
ALTER TABLE catalog_alternatecode
    ADD CONSTRAINT cat_alt_valid_after_start
    CHECK (valid_until IS NULL OR valid_until > coalesce(valid_from, created_at));
ALTER TABLE catalog_alternatecode
    ADD CONSTRAINT cat_alt_no_overlap
    EXCLUDE USING gist (
        company_id WITH =,
        catalog_type WITH =,
        lower(system) WITH =,
        lower(code) WITH =,
        tstzrange(coalesce(valid_from, created_at), valid_until, '[)') WITH &&
    ) WHERE (is_active);
"""

ALTERNATE_CODES_DROP = """
ALTER TABLE catalog_alternatecode DROP CONSTRAINT cat_alt_no_overlap;
ALTER TABLE catalog_alternatecode DROP CONSTRAINT cat_alt_valid_after_start;
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]

    operations = [
        BtreeGistExtension(),
        migrations.RunSQL(COMPOSITE_KEYS, COMPOSITE_KEYS_DROP),
        migrations.RunSQL(TREE_GUARD, TREE_GUARD_DROP),
        migrations.RunSQL(ALTERNATE_CODES, ALTERNATE_CODES_DROP),
    ]
