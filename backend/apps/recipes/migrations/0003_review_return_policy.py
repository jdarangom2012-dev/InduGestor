"""Revisión arquitectónica del Sprint 05.

1. «Devolver a borrador»: transición en revisión → borrador y decisión ``return`` con motivo.
2. El control dual pasa del tipo de receta a una política única por empresa (``RecipePolicy``).
   Cada empresa con tipos recibe su política: exige control dual si alguno de sus tipos lo exigía
   (lo más estricto). Sin política rige el valor por defecto (activo). Al revertir, cada tipo
   vuelve a tomar el valor de su empresa.
3. ``recipes_version_guard``: en revisión, la política copiada, el hash y la aprobación solo
   cambian en la transición a aprobada.
4. ``recipes_child_guard``: consulta el estado de la versión con ``FOR SHARE`` para no competir
   con un envío o una aprobación en curso.
"""

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def policies_from_types(apps, schema_editor):
    RecipeType = apps.get_model("recipes", "RecipeType")
    RecipePolicy = apps.get_model("recipes", "RecipePolicy")
    strict: dict[object, bool] = {}
    for company_id, dual in RecipeType.objects.values_list("company_id", "require_dual_control"):
        strict[company_id] = strict.get(company_id, False) or dual
    for company_id, dual in strict.items():
        RecipePolicy.objects.get_or_create(
            company_id=company_id, defaults={"require_dual_control": dual}
        )


def types_from_policies(apps, schema_editor):
    RecipeType = apps.get_model("recipes", "RecipeType")
    RecipePolicy = apps.get_model("recipes", "RecipePolicy")
    for company_id, dual in RecipePolicy.objects.values_list("company_id", "require_dual_control"):
        RecipeType.objects.filter(company_id=company_id).update(require_dual_control=dual)


GUARDS = r"""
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

CREATE OR REPLACE FUNCTION recipes_child_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    current_status text;
BEGIN
    -- FOR SHARE: espera a un envío o aprobación en curso y lo bloquea hasta terminar, para leer
    -- el estado confirmado y no el de antes de la transición.
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        SELECT status INTO current_status FROM recipes_recipeversion WHERE id = OLD.version_id
            FOR SHARE;
        IF current_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Solo se modifica el contenido de una versión en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_child_not_draft';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT status INTO current_status FROM recipes_recipeversion WHERE id = NEW.version_id
            FOR SHARE;
        IF current_status IS DISTINCT FROM 'draft' THEN
            RAISE EXCEPTION 'Solo se modifica el contenido de una versión en borrador.'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'rcp_child_not_draft';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END;
$$;
"""

GUARDS_REVERSE = r"""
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

CREATE OR REPLACE FUNCTION recipes_child_guard() RETURNS trigger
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
"""


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0006_line_area_key"),
        ("recipes", "0002_integrity"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RecipePolicy",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
                (
                    "require_dual_control",
                    models.BooleanField(default=True, verbose_name="doble control"),
                ),
                (
                    "company",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="organization.company",
                        verbose_name="empresa",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="creado por",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="modificado por",
                    ),
                ),
            ],
            options={
                "verbose_name": "política de recetas",
                "verbose_name_plural": "políticas de recetas",
                "default_permissions": (),
            },
        ),
        migrations.RunPython(policies_from_types, types_from_policies),
        migrations.RemoveField(model_name="recipetype", name="require_dual_control"),
        migrations.AlterModelOptions(
            name="recipetype",
            options={
                "default_permissions": (),
                "ordering": ["code"],
                "permissions": [
                    ("view", "Consultar recetas y versiones"),
                    ("create", "Crear recetas y versiones"),
                    ("edit_draft", "Editar versiones en borrador"),
                    ("submit", "Enviar versiones a revisión"),
                    ("approve", "Aprobar, devolver a borrador o rechazar versiones"),
                    ("obsolete", "Obsoletar versiones aprobadas"),
                    ("compare", "Comparar versiones"),
                    ("manage_types", "Administrar tipos de receta y su política"),
                    ("manage_policy", "Administrar la política de recetas de la empresa"),
                ],
                "verbose_name": "tipo de receta",
                "verbose_name_plural": "tipos de receta",
            },
        ),
        migrations.RemoveConstraint(model_name="approvaldecision", name="rcp_dec_decision_valid"),
        migrations.RemoveConstraint(model_name="approvaldecision", name="rcp_dec_reason_required"),
        migrations.AlterField(
            model_name="approvaldecision",
            name="decision",
            field=models.CharField(
                choices=[
                    ("submit", "Enviada a revisión"),
                    ("approve", "Aprobada"),
                    ("return", "Devuelta a borrador"),
                    ("reject", "Rechazada"),
                    ("obsolete", "Obsoleta"),
                ],
                max_length=20,
                verbose_name="decisión",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvaldecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("decision__in", ["submit", "approve", "return", "reject", "obsolete"])
                ),
                name="rcp_dec_decision_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvaldecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decision__in", ["return", "reject", "obsolete"]), _negated=True),
                    models.Q(("comment", ""), _negated=True),
                    _connector="OR",
                ),
                name="rcp_dec_reason_required",
            ),
        ),
        migrations.RunSQL(GUARDS, GUARDS_REVERSE),
    ]
