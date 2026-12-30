"""Conexiones con el SQL Server del cliente en Jazzmin, por empresa (ADR-0013).

Solo quien puede configurar integraciones de la empresa ve y cambia sus conexiones. Todo se
guarda con los servicios, que validan y auditan; la contraseña se escribe pero nunca se muestra.
"""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from apps.common.errors import Conflict
from apps.organization.models import Company, Plant, available_timezones
from apps.security.admin import PlantByCompanySelect

from . import access as perms
from . import services, sqlsync
from .models import CODE_RE, SQL_HOST_RE, SYSTEM_RE, SqlServerConnection

LABELS = {
    "external_no": "Número de orden",
    "plant_code": "Planta",
    "product_code": "Producto",
    "quantity": "Cantidad",
    "uom": "Unidad",
    "line_code": "Línea",
    "planned_start": "Inicio planeado",
    "planned_end": "Fin planeado",
    "priority": "Prioridad",
    "external_type": "Tipo de orden",
    "material_code": "Material",
    "position": "Posición",
    "code": "Código",
    "name": "Nombre",
    "base_uom": "Unidad base",
    "material_type": "Tipo de material",
    "description": "Descripción",
    "active": "Activo",
}
HELP = {
    "external_no": "Columna con el número de la orden. Ejemplo: NumOrden.",
    "plant_code": "Columna con el código de la planta. Vacía: se usa la planta por defecto.",
    "product_code": "Columna con el código del producto. Ejemplo: CodProducto.",
    "quantity": "Columna con la cantidad.",
    "uom": "Columna con la unidad, o =KG si siempre es la misma.",
    "line_code": "Opcional.",
    "planned_start": "Opcional. Columna de fecha y hora.",
    "planned_end": "Opcional. Columna de fecha y hora.",
    "priority": "Opcional.",
    "external_type": "Opcional.",
    "material_code": "Columna con el código del material. Ejemplo: CodMaterial.",
    "position": "Opcional. Orden de los componentes.",
    "code": "Columna con el código.",
    "name": "Columna con el nombre.",
    "base_uom": "Columna con la unidad base, o =KG si siempre es la misma.",
    "material_type": (
        "Columna, o un valor fijo: =Materia prima, =Empaque, =Consumible, =Semielaborado, =Otro."
    ),
    "description": "Opcional.",
    "active": "Opcional. Columna con 1/0, S/N o sí/no.",
}
OVERRIDES = {
    (sqlsync.COMPONENT, "external_no"): "Columna que une el componente con su orden.",
}
COLUMN_FIELDS = {
    f"{section}__{name}": (section, name, required)
    for section, (_, contract) in sqlsync.SECTIONS.items()
    for name, required in contract.items()
}
VIEW_HELP = {
    "orders_view": "Vista autorizada, como dbo.vw_IG_Ordenes. Vacía: no se leen órdenes.",
    "components_view": (
        "Una fila por material de cada orden, como dbo.vw_IG_Componentes. Puede ser la misma "
        "vista de órdenes. Vacía: las órdenes llegan sin materiales."
    ),
    "materials_view": "Como dbo.vw_IG_Materiales. Vacía: no se leen materiales.",
    "products_view": "Como dbo.vw_IG_Productos. Vacía: no se leen productos.",
}
# Avisos de la app en los campos de la integración que comparte el formulario.
IDENTITY = ("company", "plant", "code", "name", "system", "notes")
COUNT_LABELS = {
    "read_material": "materiales leídos",
    "read_product": "productos leídos",
    "read_order": "órdenes leídas",
    "read_component": "componentes leídos",
    "processed": "aplicados",
    "unchanged": "sin cambios",
    "rejected": "rechazados",
    "skipped": "omitidos",
    "pending": "para la siguiente vuelta",
}


class ConnectionForm(forms.ModelForm):  # type: ignore[type-arg]
    company = forms.ModelChoiceField(
        queryset=Company.objects.none(), label="Empresa", help_text="No cambia después de crear."
    )
    plant = forms.ModelChoiceField(
        queryset=Plant.objects.none(),
        required=False,
        label="Planta por defecto",
        help_text="Para las órdenes cuya vista no trae la planta.",
        widget=PlantByCompanySelect,
    )
    code = forms.RegexField(
        CODE_RE,
        max_length=40,
        label="Código",
        help_text="Mayúsculas, números y guiones. Ejemplo: SQL-ERP. No cambia después de crear.",
        error_messages={"invalid": "Usa mayúsculas, números, guion o guion bajo."},
    )
    name = forms.CharField(
        max_length=200, label="Nombre", help_text="Ejemplo: ERP de la planta norte."
    )
    system = forms.RegexField(
        SYSTEM_RE,
        max_length=50,
        label="Sistema externo",
        help_text=(
            "Nombre corto del ERP, sin espacios. Es el mismo «Sistema» de Órdenes › "
            "Equivalencias. No cambia después de crear."
        ),
        error_messages={"invalid": "Usa letras, números, punto, guion o guion bajo."},
    )
    notes = forms.CharField(
        max_length=500,
        required=False,
        label="Notas",
        help_text="No escribas contraseñas aquí.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    is_active = forms.BooleanField(
        required=False,
        label="Activa",
        help_text="Al activarla se prueba la conexión; si algo falla, queda inactiva.",
    )
    host = forms.RegexField(
        SQL_HOST_RE,
        max_length=253,
        label="Servidor",
        help_text="Nombre o dirección IP, sin instancia. Ejemplo: 192.168.10.5.",
        error_messages={
            "invalid": "Escribe solo el nombre o la IP. Una instancia con nombre se usa por su puerto."
        },
    )
    port = forms.IntegerField(
        min_value=1, max_value=65535, initial=1433, label="Puerto", help_text="Normalmente 1433."
    )
    password = forms.CharField(
        max_length=128,
        required=False,
        strip=False,
        label="Contraseña",
        help_text="Se guarda cifrada y no se vuelve a mostrar. Déjala vacía para no cambiarla.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    timezone = forms.ChoiceField(
        label="Zona horaria de las fechas",
        help_text="SQL Server guarda fechas sin zona: esta dice a qué hora local corresponden.",
    )
    interval_minutes = forms.IntegerField(
        min_value=1,
        max_value=1440,
        initial=5,
        label="Leer cada (minutos)",
        help_text="De 1 a 1440. Recomendado: 5.",
    )
    max_rows = forms.IntegerField(
        min_value=1,
        max_value=20000,
        initial=5000,
        label="Máximo de filas por vista",
        help_text="Si una vista trae más, no se lee: es mejor filtrarla en SQL Server.",
    )

    class Meta:
        model = SqlServerConnection
        fields = (
            "host",
            "port",
            "database",
            "username",
            "timezone",
            "interval_minutes",
            "max_rows",
            *VIEW_HELP,
        )
        help_texts = {
            "database": "Nombre de la base de datos del ERP.",
            "username": "Usuario de SQL Server con permiso de lectura solo sobre las vistas.",
            **VIEW_HELP,
        }

    def __init__(self, *args: Any, companies: Any = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        editing = not self.instance._state.adding
        self.fields["timezone"].choices = [(z, z) for z in sorted(available_timezones())]
        if editing:
            integration = self.instance.integration
            companies = Company.objects.filter(pk=integration.company_id)
            for name in ("plant", "code", "name", "system", "notes", "is_active"):
                self.fields[name].initial = getattr(integration, name)
            for name in ("company", "code", "system"):
                self.fields[name].disabled = True
            self.fields["company"].initial = integration.company_id
        else:
            self.fields["password"].required = True
            self.fields["password"].help_text = "Se guarda cifrada y no se vuelve a mostrar."
            self.fields["timezone"].initial = "America/Bogota"
        companies = companies if companies is not None else Company.objects.none()
        self.fields["company"].queryset = companies
        self.fields["plant"].queryset = Plant.objects.filter(company__in=companies)
        for path, (section, name, _) in COLUMN_FIELDS.items():
            self.fields[path].initial = self.instance.columns.get(section, {}).get(name, "")

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        company, plant = data.get("company"), data.get("plant")
        if plant is not None and company is not None and plant.company_id != company.pk:
            self.add_error("plant", "La planta no es de la empresa elegida.")
        before = self.instance
        if (
            not before._state.adding
            and not data.get("password")
            and {"host", "port", "username"} & set(self.changed_data)
        ):
            self.add_error(
                "password", "Escríbela otra vez: cambió el servidor, el puerto o el usuario."
            )
        return data

    def _post_clean(self) -> None:
        super()._post_clean()
        data = self.cleaned_data
        columns: dict[str, dict[str, str]] = {}
        for path, (section, name, _) in COLUMN_FIELDS.items():
            value = data.get(path, "")
            if value:
                columns.setdefault(section, {})[name] = value
        self.instance.columns = columns
        plant = data.get("plant")
        for path, problems in sqlsync.validate_config(
            self.instance, has_plant=plant is not None
        ).items():
            if path not in self.errors:
                self.add_error(path, problems)

    def identity(self) -> dict[str, Any]:
        names = ("plant", "name", "notes") if self.instance.integration_id else IDENTITY
        return {name: self.cleaned_data[name] for name in names}


# Un campo por dato del contrato: «qué columna es cada dato».
for _path, (_section, _name, _required) in COLUMN_FIELDS.items():
    ConnectionForm.declared_fields[_path] = ConnectionForm.base_fields[_path] = forms.CharField(
        max_length=128,
        required=False,
        label=LABELS[_name] + (" *" if _required else ""),
        help_text=OVERRIDES.get((_section, _name), HELP[_name]),
    )


def _section(section: str) -> tuple[str, ...]:
    return (
        sqlsync.SECTIONS[section][0],
        *(path for path, (owner, _, _) in COLUMN_FIELDS.items() if owner == section),
    )


COLUMNS_NOTE = (
    "Escribe el nombre exacto de la columna de la vista. Para un valor que siempre es igual, "
    "escribe = y el valor: =KG. Los datos con * son obligatorios si llenas la vista."
)


@admin.register(SqlServerConnection)
class SqlServerConnectionAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    form = ConnectionForm
    change_form_template = "admin/integrations/sqlserverconnection/change_form.html"
    list_display = (
        "code",
        "company",
        "server",
        "active",
        "last_status",
        "last_run_at",
        "next_run_at",
    )
    list_filter = ("last_status", "company")
    search_fields = ("integration__code", "integration__name", "host")
    list_select_related = ("integration", "company")
    readonly_fields = ("state", "history")
    fieldsets = (
        (
            "Conexión",
            {
                "fields": (
                    "company",
                    "plant",
                    "code",
                    "name",
                    "system",
                    "host",
                    "port",
                    "database",
                    "username",
                    "password",
                    "timezone",
                    "interval_minutes",
                    "max_rows",
                    "is_active",
                    "notes",
                ),
                "description": (
                    "InduGestor solo lee. Nunca escribe, cambia ni borra nada en este SQL Server."
                ),
            },
        ),
        ("Órdenes", {"fields": _section("order"), "description": COLUMNS_NOTE}),
        ("Componentes", {"fields": _section(sqlsync.COMPONENT), "description": COLUMNS_NOTE}),
        ("Materiales", {"fields": _section("material"), "description": COLUMNS_NOTE}),
        ("Productos", {"fields": _section("product"), "description": COLUMNS_NOTE}),
        ("Lecturas", {"fields": ("state", "history")}),
    )

    # Alcance -------------------------------------------------------------------------------

    @staticmethod
    def _companies(request: HttpRequest) -> QuerySet[Company]:
        access = perms.IntegrationsAccess.for_user(request.user)
        if access.is_superuser:
            return Company.objects.all()
        return Company.objects.filter(pk__in=access.authz.companies_with(perms.MANAGE))

    def get_queryset(self, request: HttpRequest) -> QuerySet[SqlServerConnection]:
        return super().get_queryset(request).filter(company__in=self._companies(request))

    def has_module_permission(self, request: HttpRequest) -> bool:
        return request.user.is_active and self._companies(request).exists()

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        if obj is None:
            return self.has_module_permission(request)
        return self._companies(request).filter(pk=obj.company_id).exists()

    def has_add_permission(self, request: HttpRequest) -> bool:
        return self.has_module_permission(request)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return self.has_view_permission(request, obj)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        # Se desactiva: sus mensajes y órdenes quedan con su origen.
        return False

    # Formulario ----------------------------------------------------------------------------

    def get_form(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> Any:
        kwargs["fields"] = None
        base = super().get_form(request, obj, **kwargs)
        companies = self._companies(request)

        class RequestForm(base):  # type: ignore[valid-type,misc]
            def __init__(self, *args: Any, **form_kwargs: Any) -> None:
                super().__init__(*args, companies=companies, **form_kwargs)

        return RequestForm

    def get_fieldsets(self, request: HttpRequest, obj: Any = None) -> Any:
        if obj is not None:
            return self.fieldsets
        name, options = self.fieldsets[0]
        fields = tuple(item for item in options["fields"] if item != "is_active")
        return ((name, {**options, "fields": fields}), *self.fieldsets[1:-1])

    def save_model(
        self, request: HttpRequest, obj: SqlServerConnection, form: Any, change: bool
    ) -> None:
        password = form.cleaned_data["password"]
        if not change:
            sqlsync.create(request, obj, form.identity(), password)
            return
        sqlsync.update(request, obj, form.identity(), password)
        wanted = form.cleaned_data["is_active"]
        if wanted == obj.integration.is_active:
            return
        try:
            obj.integration = services.set_active(
                request, obj.integration, wanted, "Cambio desde Jazzmin."
            )
        except Conflict as exc:
            self.message_user(
                request,
                f"Los datos se guardaron, pero la conexión sigue inactiva. {exc.detail}",
                messages.ERROR,
            )

    def changeform_view(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        try:
            return super().changeform_view(request, *args, **kwargs)  # type: ignore[return-value]
        except Conflict as exc:
            self.message_user(request, str(exc.detail), messages.ERROR)
            return HttpResponseRedirect(request.get_full_path())

    def log_addition(self, *args: Any) -> None:
        """La auditoría la escriben los servicios."""

    def log_change(self, *args: Any) -> None:
        """La auditoría la escriben los servicios."""

    # Botones -------------------------------------------------------------------------------

    def response_add(self, request: HttpRequest, obj: Any, *args: Any, **kwargs: Any) -> Any:
        if "_test" in request.POST:
            return self._test(request, obj)
        return super().response_add(request, obj, *args, **kwargs)

    def response_change(self, request: HttpRequest, obj: Any) -> Any:
        if "_test" in request.POST:
            return self._test(request, obj)
        if "_read" in request.POST:
            try:
                sqlsync.request_run(request, obj)
                self.message_user(
                    request, "Lectura pedida. Empieza en menos de un minuto; mira «Lecturas»."
                )
            except Conflict as exc:
                self.message_user(request, str(exc.detail), messages.ERROR)
            return self._stay(obj)
        return super().response_change(request, obj)

    def _test(self, request: HttpRequest, obj: SqlServerConnection) -> HttpResponse:
        result = services.test_integration(request, obj.integration)
        for item in result["checks"]:
            level = messages.SUCCESS if item["ok"] else messages.ERROR
            self.message_user(request, item["detail"], level)
        return self._stay(obj)

    @staticmethod
    def _stay(obj: SqlServerConnection) -> HttpResponse:
        from django.urls import reverse

        return HttpResponseRedirect(
            reverse("admin:integrations_sqlserverconnection_change", args=[obj.pk])
        )

    # Columnas y lecturas -------------------------------------------------------------------

    @admin.display(description="código", ordering="integration__code")
    def code(self, obj: SqlServerConnection) -> str:
        return obj.integration.code

    @admin.display(description="servidor", ordering="host")
    def server(self, obj: SqlServerConnection) -> str:
        return f"{obj.host}:{obj.port} / {obj.database}"

    @admin.display(description="activa", boolean=True, ordering="integration__is_active")
    def active(self, obj: SqlServerConnection) -> bool:
        return obj.integration.is_active

    @admin.display(description="Estado")
    def state(self, obj: SqlServerConnection) -> str:
        if not obj.integration.is_active:
            return "Inactiva: no se lee."
        parts = []
        if obj.last_status:
            parts.append(f"Último resultado: {obj.get_last_status_display()}.")
        if obj.last_error:
            parts.append(obj.last_error)
        if obj.next_run_at:
            local = timezone.localtime(obj.next_run_at)
            parts.append(f"Próxima lectura: {local:%d/%m/%Y %H:%M}.")
        return " ".join(parts)

    @admin.display(description="Últimas 20 lecturas")
    def history(self, obj: SqlServerConnection) -> str:
        rows = []
        for run in obj.runs.select_related("actor")[:20]:
            counts = ", ".join(
                f"{run.counts[key]} {label}"
                for key, label in COUNT_LABELS.items()
                if run.counts.get(key)
            )
            rows.append(
                (
                    f"{timezone.localtime(run.started_at):%d/%m/%Y %H:%M:%S}",
                    f"{run.get_trigger_display()}{f' ({run.actor})' if run.actor else ''}",
                    run.get_status_display(),
                    counts or "Nada",
                    " ".join(run.problems[:5]),
                )
            )
        if not rows:
            return "Todavía no hay lecturas."
        return format_html(
            '<div class="table-responsive"><table class="table table-sm"><thead><tr>'
            "<th>Fecha</th><th>Origen</th><th>Resultado</th><th>Registros</th>"
            "<th>Observaciones</th></tr></thead><tbody>{}</tbody></table></div>",
            format_html_join(
                "", "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>", rows
            ),
        )
