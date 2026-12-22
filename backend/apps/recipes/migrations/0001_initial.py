# Sprint 05: recetas, versiones, componentes, parámetros, decisiones y adjuntos.

import uuid

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("assets", "0006_capability_delete_guard"),
        ("catalog", "0004_code_charset"),  # 0005 solo agrega datos de unidades
        ("organization", "0006_line_area_key"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RecipeType",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
                ("code", models.CharField(max_length=50, verbose_name="código")),
                ("name", models.CharField(max_length=200, verbose_name="nombre")),
                (
                    "description",
                    models.TextField(blank=True, max_length=2000, verbose_name="descripción"),
                ),
                ("is_active", models.BooleanField(default=True, verbose_name="activo")),
                (
                    "sum_rule",
                    models.CharField(
                        choices=[
                            ("none", "Sin regla de suma"),
                            ("equal_base", "Suma igual a la cantidad base"),
                        ],
                        default="equal_base",
                        max_length=20,
                        verbose_name="regla de suma",
                    ),
                ),
                (
                    "sum_tolerance_percent",
                    models.DecimalField(
                        decimal_places=6,
                        default=0,
                        max_digits=9,
                        verbose_name="tolerancia de suma (%)",
                    ),
                ),
                (
                    "allow_repeated_materials",
                    models.BooleanField(default=False, verbose_name="materiales repetidos"),
                ),
                (
                    "require_dual_control",
                    models.BooleanField(default=True, verbose_name="doble control"),
                ),
                (
                    "company",
                    models.ForeignKey(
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
                "verbose_name": "tipo de receta",
                "verbose_name_plural": "tipos de receta",
                "ordering": ["code"],
                "permissions": [
                    ("view", "Consultar recetas y versiones"),
                    ("create", "Crear recetas y versiones"),
                    ("edit_draft", "Editar versiones en borrador"),
                    ("submit", "Enviar versiones a revisión"),
                    ("approve", "Aprobar o rechazar versiones"),
                    ("obsolete", "Obsoletar versiones aprobadas"),
                    ("compare", "Comparar versiones"),
                    ("manage_types", "Administrar tipos de receta y su política"),
                ],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="Recipe",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
                ("code", models.CharField(max_length=50, verbose_name="código")),
                ("name", models.CharField(max_length=200, verbose_name="nombre")),
                (
                    "description",
                    models.TextField(blank=True, max_length=2000, verbose_name="descripción"),
                ),
                ("is_active", models.BooleanField(default=True, verbose_name="activa")),
                (
                    "company",
                    models.ForeignKey(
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
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recipes",
                        to="catalog.product",
                        verbose_name="producto",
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
                (
                    "recipe_type",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recipes",
                        to="recipes.recipetype",
                        verbose_name="tipo de receta",
                    ),
                ),
            ],
            options={
                "verbose_name": "receta",
                "verbose_name_plural": "recetas",
                "ordering": ["code"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="RecipeVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="creado")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="actualizado")),
                ("version_no", models.PositiveIntegerField(verbose_name="número de versión")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("draft", "Borrador"),
                            ("in_review", "En revisión"),
                            ("approved", "Aprobada"),
                            ("rejected", "Rechazada"),
                            ("obsolete", "Obsoleta"),
                        ],
                        default="draft",
                        max_length=20,
                        verbose_name="estado",
                    ),
                ),
                (
                    "base_quantity",
                    models.DecimalField(
                        decimal_places=6, max_digits=24, verbose_name="cantidad base"
                    ),
                ),
                (
                    "expected_yield_percent",
                    models.DecimalField(
                        blank=True,
                        decimal_places=6,
                        max_digits=9,
                        null=True,
                        verbose_name="rendimiento esperado (%)",
                    ),
                ),
                (
                    "min_scale_quantity",
                    models.DecimalField(
                        blank=True,
                        decimal_places=6,
                        max_digits=24,
                        null=True,
                        verbose_name="cantidad mínima a escalar",
                    ),
                ),
                (
                    "max_scale_quantity",
                    models.DecimalField(
                        blank=True,
                        decimal_places=6,
                        max_digits=24,
                        null=True,
                        verbose_name="cantidad máxima a escalar",
                    ),
                ),
                ("effective_from", models.DateField(verbose_name="vigente desde")),
                (
                    "effective_to",
                    models.DateField(blank=True, null=True, verbose_name="vigente hasta"),
                ),
                (
                    "change_summary",
                    models.TextField(
                        blank=True, max_length=2000, verbose_name="resumen del cambio"
                    ),
                ),
                ("editor_ids", models.JSONField(blank=True, default=list, verbose_name="editores")),
                (
                    "policy_snapshot",
                    models.JSONField(blank=True, default=dict, verbose_name="política aprobada"),
                ),
                (
                    "hash_schema",
                    models.PositiveSmallIntegerField(
                        blank=True, null=True, verbose_name="esquema del hash"
                    ),
                ),
                (
                    "content_hash",
                    models.CharField(blank=True, max_length=64, verbose_name="hash de contenido"),
                ),
                (
                    "submitted_at",
                    models.DateTimeField(blank=True, null=True, verbose_name="enviada"),
                ),
                (
                    "approved_at",
                    models.DateTimeField(blank=True, null=True, verbose_name="aprobada"),
                ),
                (
                    "obsoleted_at",
                    models.DateTimeField(blank=True, null=True, verbose_name="obsoletada"),
                ),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="aprobada por",
                    ),
                ),
                (
                    "base_uom",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="catalog.unitofmeasure",
                        verbose_name="unidad base",
                    ),
                ),
                (
                    "cloned_from",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="recipes.recipeversion",
                        verbose_name="clonada de",
                    ),
                ),
                (
                    "company",
                    models.ForeignKey(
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
                    "obsoleted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="obsoletada por",
                    ),
                ),
                (
                    "recipe",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="recipes.recipe",
                        verbose_name="receta",
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="enviada por",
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
                "verbose_name": "versión de receta",
                "verbose_name_plural": "versiones de receta",
                "ordering": ["recipe", "-version_no"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="RecipeComponent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("line_no", models.PositiveIntegerField(verbose_name="número de línea")),
                ("sequence", models.PositiveIntegerField(verbose_name="secuencia")),
                ("phase", models.CharField(blank=True, max_length=50, verbose_name="fase")),
                (
                    "quantity",
                    models.DecimalField(decimal_places=6, max_digits=24, verbose_name="cantidad"),
                ),
                (
                    "tolerance_mode",
                    models.CharField(
                        choices=[("percentage", "Porcentaje"), ("absolute", "Absoluta")],
                        default="percentage",
                        max_length=20,
                        verbose_name="modo de tolerancia",
                    ),
                ),
                (
                    "lower_tolerance",
                    models.DecimalField(
                        decimal_places=6,
                        default=0,
                        max_digits=24,
                        verbose_name="tolerancia inferior",
                    ),
                ),
                (
                    "upper_tolerance",
                    models.DecimalField(
                        decimal_places=6,
                        default=0,
                        max_digits=24,
                        verbose_name="tolerancia superior",
                    ),
                ),
                ("optional", models.BooleanField(default=False, verbose_name="opcional")),
                ("is_balance", models.BooleanField(default=False, verbose_name="línea de balance")),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="organization.company",
                        verbose_name="empresa",
                    ),
                ),
                (
                    "material",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="catalog.material",
                        verbose_name="material",
                    ),
                ),
                (
                    "uom",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="catalog.unitofmeasure",
                        verbose_name="unidad",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="components",
                        to="recipes.recipeversion",
                        verbose_name="versión",
                    ),
                ),
            ],
            options={
                "verbose_name": "componente de receta",
                "verbose_name_plural": "componentes de receta",
                "ordering": ["version", "line_no"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="RecipeAttachment",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("file_name", models.CharField(max_length=200, verbose_name="nombre")),
                (
                    "document_type",
                    models.CharField(
                        choices=[
                            ("specification", "Especificación"),
                            ("procedure", "Procedimiento"),
                            ("safety", "Hoja de seguridad"),
                            ("quality", "Calidad"),
                            ("other", "Otro"),
                        ],
                        max_length=20,
                        verbose_name="tipo de documento",
                    ),
                ),
                (
                    "content_type",
                    models.CharField(max_length=100, verbose_name="tipo de contenido"),
                ),
                ("size", models.PositiveIntegerField(verbose_name="tamaño")),
                ("sha256", models.CharField(max_length=64, verbose_name="SHA-256")),
                ("is_binding", models.BooleanField(default=False, verbose_name="vinculante")),
                ("content", models.BinaryField(verbose_name="contenido")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="cargado")),
                (
                    "company",
                    models.ForeignKey(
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
                        verbose_name="cargado por",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="attachments",
                        to="recipes.recipeversion",
                        verbose_name="versión",
                    ),
                ),
            ],
            options={
                "verbose_name": "adjunto de receta",
                "verbose_name_plural": "adjuntos de receta",
                "ordering": ["version", "file_name"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="ProcessParameter",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("code", models.CharField(max_length=50, verbose_name="código")),
                ("name", models.CharField(max_length=200, verbose_name="nombre")),
                (
                    "target",
                    models.DecimalField(decimal_places=6, max_digits=24, verbose_name="objetivo"),
                ),
                (
                    "min_value",
                    models.DecimalField(decimal_places=6, max_digits=24, verbose_name="mínimo"),
                ),
                (
                    "max_value",
                    models.DecimalField(decimal_places=6, max_digits=24, verbose_name="máximo"),
                ),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="organization.company",
                        verbose_name="empresa",
                    ),
                ),
                (
                    "equipment_type",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="assets.equipmenttype",
                        verbose_name="tipo de equipo",
                    ),
                ),
                (
                    "uom",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="catalog.unitofmeasure",
                        verbose_name="unidad",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="parameters",
                        to="recipes.recipeversion",
                        verbose_name="versión",
                    ),
                ),
            ],
            options={
                "verbose_name": "parámetro de proceso",
                "verbose_name_plural": "parámetros de proceso",
                "ordering": ["version", "code"],
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="ApprovalDecision",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "decision",
                    models.CharField(
                        choices=[
                            ("submit", "Enviada a revisión"),
                            ("approve", "Aprobada"),
                            ("reject", "Rechazada"),
                            ("obsolete", "Obsoleta"),
                        ],
                        max_length=20,
                        verbose_name="decisión",
                    ),
                ),
                (
                    "comment",
                    models.TextField(blank=True, max_length=2000, verbose_name="comentario"),
                ),
                (
                    "content_hash",
                    models.CharField(blank=True, max_length=64, verbose_name="hash de contenido"),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="fecha")),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="usuario",
                    ),
                ),
                (
                    "company",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="organization.company",
                        verbose_name="empresa",
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="decisions",
                        to="recipes.recipeversion",
                        verbose_name="versión",
                    ),
                ),
            ],
            options={
                "verbose_name": "decisión de aprobación",
                "verbose_name_plural": "decisiones de aprobación",
                "ordering": ["version", "created_at"],
                "default_permissions": (),
            },
        ),
        migrations.AddIndex(
            model_name="recipetype",
            index=models.Index(fields=["company", "is_active"], name="rcp_type_company_idx"),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.UniqueConstraint(
                models.F("company"),
                django.db.models.functions.text.Lower("code"),
                name="rcp_type_code_ci_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="rcp_type_id_company_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[[:alnum:]_./-]{1,50}$")),
                name="rcp_type_code_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.CheckConstraint(
                condition=models.Q(("name__regex", "^[^\\s](.{0,198}[^\\s])?$")),
                name="rcp_type_name_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.CheckConstraint(
                condition=models.Q(("sum_rule__in", ["none", "equal_base"])),
                name="rcp_type_sum_rule_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipetype",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("sum_tolerance_percent__gte", 0), ("sum_tolerance_percent__lte", 100)
                ),
                name="rcp_type_sum_tolerance_range",
            ),
        ),
        migrations.AddIndex(
            model_name="recipe",
            index=models.Index(fields=["company", "is_active"], name="rcp_recipe_company_idx"),
        ),
        migrations.AddIndex(
            model_name="recipe",
            index=models.Index(fields=["product", "is_active"], name="rcp_recipe_product_idx"),
        ),
        migrations.AddIndex(
            model_name="recipe",
            index=models.Index(fields=["recipe_type"], name="rcp_recipe_type_idx"),
        ),
        migrations.AddConstraint(
            model_name="recipe",
            constraint=models.UniqueConstraint(
                models.F("company"),
                django.db.models.functions.text.Lower("code"),
                name="rcp_recipe_code_ci_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipe",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="rcp_recipe_id_company_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipe",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[[:alnum:]_./-]{1,50}$")),
                name="rcp_recipe_code_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipe",
            constraint=models.CheckConstraint(
                condition=models.Q(("name__regex", "^[^\\s](.{0,198}[^\\s])?$")),
                name="rcp_recipe_name_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="recipeversion",
            index=models.Index(fields=["company", "status"], name="rcp_ver_company_status_idx"),
        ),
        migrations.AddIndex(
            model_name="recipeversion",
            index=models.Index(fields=["recipe", "status"], name="rcp_ver_recipe_status_idx"),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.UniqueConstraint(
                fields=("recipe", "version_no"), name="rcp_ver_no_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.UniqueConstraint(
                fields=("id", "company"), name="rcp_ver_id_company_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["draft", "in_review", "approved", "rejected", "obsolete"])
                ),
                name="rcp_ver_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("version_no__gte", 1)), name="rcp_ver_no_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(("base_quantity__gt", 0)), name="rcp_ver_base_quantity_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expected_yield_percent__isnull", True),
                    models.Q(
                        ("expected_yield_percent__gt", 0), ("expected_yield_percent__lte", 100)
                    ),
                    _connector="OR",
                ),
                name="rcp_ver_yield_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min_scale_quantity__isnull", True),
                    ("min_scale_quantity__gt", 0),
                    _connector="OR",
                ),
                name="rcp_ver_min_scale_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min_scale_quantity__isnull", True),
                    ("max_scale_quantity__isnull", True),
                    ("min_scale_quantity__lte", models.F("max_scale_quantity")),
                    _connector="OR",
                ),
                name="rcp_ver_scale_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("effective_to__isnull", True),
                    ("effective_to__gte", models.F("effective_from")),
                    _connector="OR",
                ),
                name="rcp_ver_effective_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status__in", ["approved", "obsolete"]), _negated=True),
                    models.Q(
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("content_hash__regex", "^[0-9a-f]{64}$"),
                        ("hash_schema__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="rcp_ver_approved_has_hash",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "obsolete"), _negated=True),
                    models.Q(("obsoleted_at__isnull", False), ("obsoleted_by__isnull", False)),
                    _connector="OR",
                ),
                name="rcp_ver_obsolete_has_actor",
            ),
        ),
        migrations.AddIndex(
            model_name="recipecomponent",
            index=models.Index(fields=["material"], name="rcp_comp_material_idx"),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.UniqueConstraint(
                fields=("version", "line_no"), name="rcp_comp_line_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_balance", True)),
                fields=("version",),
                name="rcp_comp_one_balance",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.UniqueConstraint(
                fields=("version", "material", "phase", "sequence"), name="rcp_comp_distinguishable"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(("line_no__gte", 1)), name="rcp_comp_line_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(("sequence__gte", 1)), name="rcp_comp_seq_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gt", 0)), name="rcp_comp_qty_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(("tolerance_mode__in", ["percentage", "absolute"])),
                name="rcp_comp_tol_mode_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(("lower_tolerance__gte", 0), ("upper_tolerance__gte", 0)),
                name="rcp_comp_tol_non_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("tolerance_mode", "percentage"), _negated=True),
                    models.Q(("lower_tolerance__lte", 100), ("upper_tolerance__lte", 100)),
                    _connector="OR",
                ),
                name="rcp_comp_tol_pct_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("tolerance_mode", "absolute"), _negated=True),
                    ("lower_tolerance__lte", models.F("quantity")),
                    _connector="OR",
                ),
                name="rcp_comp_tol_abs_lower",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipecomponent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("phase", ""), ("phase__regex", "^[^\\s](.{0,48}[^\\s])?$"), _connector="OR"
                ),
                name="rcp_comp_phase_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "document_type__in",
                        ["specification", "procedure", "safety", "quality", "other"],
                    )
                ),
                name="rcp_att_doc_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("sha256__regex", "^[0-9a-f]{64}$")), name="rcp_att_sha"
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("size__gt", 0), ("size__lte", 10485760)),
                name="rcp_att_size_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="recipeattachment",
            constraint=models.UniqueConstraint(
                fields=("version", "sha256"), name="rcp_att_sha_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="processparameter",
            constraint=models.UniqueConstraint(
                models.F("version"),
                django.db.models.functions.text.Lower("code"),
                name="rcp_param_code_ci_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="processparameter",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[[:alnum:]_./-]{1,50}$")),
                name="rcp_param_code_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="processparameter",
            constraint=models.CheckConstraint(
                condition=models.Q(("name__regex", "^[^\\s](.{0,198}[^\\s])?$")),
                name="rcp_param_name_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="processparameter",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min_value__lte", models.F("target")), ("target__lte", models.F("max_value"))
                ),
                name="rcp_param_range",
            ),
        ),
        migrations.AddIndex(
            model_name="approvaldecision",
            index=models.Index(fields=["version", "created_at"], name="rcp_dec_version_idx"),
        ),
        migrations.AddConstraint(
            model_name="approvaldecision",
            constraint=models.CheckConstraint(
                condition=models.Q(("decision__in", ["submit", "approve", "reject", "obsolete"])),
                name="rcp_dec_decision_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="approvaldecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decision__in", ["reject", "obsolete"]), _negated=True),
                    models.Q(("comment", ""), _negated=True),
                    _connector="OR",
                ),
                name="rcp_dec_reason_required",
            ),
        ),
    ]
