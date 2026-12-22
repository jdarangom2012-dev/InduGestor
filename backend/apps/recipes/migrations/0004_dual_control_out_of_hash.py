"""Segunda revisión del Sprint 05: el control dual sale del hash.

``require_dual_control`` es gobernanza, no fórmula: la política copiada al aprobar
(``policy_snapshot``) queda solo con la política productiva, que es la del hash, y el control dual
aplicado se conserva aparte en ``dual_control_applied`` para auditoría. ``hash_schema`` sigue en 1
(el Sprint 05 aún no se publica).

Las versiones ya aprobadas en bases de desarrollo se trasladan con el disparador de inmutabilidad
desactivado durante el traslado: el valor pasa de ``policy_snapshot`` a ``dual_control_applied``.
Su ``content_hash`` no se recalcula (un hash guardado nunca se reescribe).
"""

from django.db import migrations, models

MOVE = """
ALTER TABLE recipes_recipeversion DISABLE TRIGGER rcp_ver_guard;
UPDATE recipes_recipeversion
   SET dual_control_applied = COALESCE((policy_snapshot ->> 'require_dual_control')::boolean, true),
       policy_snapshot = policy_snapshot - 'require_dual_control'
 WHERE status IN ('approved', 'obsolete');
ALTER TABLE recipes_recipeversion ENABLE TRIGGER rcp_ver_guard;
"""

MOVE_BACK = """
ALTER TABLE recipes_recipeversion DISABLE TRIGGER rcp_ver_guard;
UPDATE recipes_recipeversion
   SET policy_snapshot = policy_snapshot
       || jsonb_build_object('require_dual_control', COALESCE(dual_control_applied, true))
 WHERE status IN ('approved', 'obsolete');
ALTER TABLE recipes_recipeversion ENABLE TRIGGER rcp_ver_guard;
"""

GUARD = r"""
CREATE OR REPLACE FUNCTION recipes_version_guard() RETURNS trigger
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
        OR (OLD.status = 'in_review' AND NEW.status IN ('approved', 'rejected', 'draft'))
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
       AND ROW(NEW.policy_snapshot, NEW.dual_control_applied, NEW.hash_schema, NEW.content_hash,
               NEW.approved_by_id, NEW.approved_at)
           IS DISTINCT FROM
           ROW(OLD.policy_snapshot, OLD.dual_control_applied, OLD.hash_schema, OLD.content_hash,
               OLD.approved_by_id, OLD.approved_at) THEN
        RAISE EXCEPTION 'La aprobación y el hash de una versión aprobada no cambian.'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_ver_immutable';
    END IF;
    -- En revisión, la política copiada, el hash y la aprobación solo se escriben al aprobar.
    IF OLD.status = 'in_review' AND NEW.status <> 'approved'
       AND ROW(NEW.policy_snapshot, NEW.dual_control_applied, NEW.hash_schema, NEW.content_hash,
               NEW.approved_by_id, NEW.approved_at)
           IS DISTINCT FROM
           ROW(OLD.policy_snapshot, OLD.dual_control_applied, OLD.hash_schema, OLD.content_hash,
               OLD.approved_by_id, OLD.approved_at) THEN
        RAISE EXCEPTION 'La política, el hash y la aprobación solo se registran al aprobar.'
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
"""

GUARD_REVERSE = r"""
CREATE OR REPLACE FUNCTION recipes_version_guard() RETURNS trigger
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
        OR (OLD.status = 'in_review' AND NEW.status IN ('approved', 'rejected', 'draft'))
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
    -- En revisión, la política copiada, el hash y la aprobación solo se escriben al aprobar.
    IF OLD.status = 'in_review' AND NEW.status <> 'approved'
       AND ROW(NEW.policy_snapshot, NEW.hash_schema, NEW.content_hash, NEW.approved_by_id,
               NEW.approved_at)
           IS DISTINCT FROM
           ROW(OLD.policy_snapshot, OLD.hash_schema, OLD.content_hash, OLD.approved_by_id,
               OLD.approved_at) THEN
        RAISE EXCEPTION 'La política, el hash y la aprobación solo se registran al aprobar.'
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
"""


class Migration(migrations.Migration):
    dependencies = [("recipes", "0003_review_return_policy")]

    operations = [
        migrations.RemoveConstraint(model_name="recipeversion", name="rcp_ver_approved_has_hash"),
        migrations.AddField(
            model_name="recipeversion",
            name="dual_control_applied",
            field=models.BooleanField(blank=True, null=True, verbose_name="doble control aplicado"),
        ),
        migrations.RunSQL(MOVE, MOVE_BACK),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status__in", ["approved", "obsolete"]), _negated=True),
                    models.Q(
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("content_hash__regex", "^[0-9a-f]{64}$"),
                        ("dual_control_applied__isnull", False),
                        ("hash_schema__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="rcp_ver_approved_has_hash",
            ),
        ),
        migrations.RunSQL(GUARD, GUARD_REVERSE),
    ]
