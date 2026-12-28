"""Administración de seguridad en Jazzmin con alcance y auditoría."""

from typing import Any

from django import forms
from django.apps import apps
from django.contrib import admin
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import User
from apps.organization.models import Company, Plant

from . import authz as rules
from . import grants, services
from .models import Role, RoleAssignment, UserSession


class ReadOnlyAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


def _can_manage_users(request: HttpRequest) -> bool:
    authorization = rules.Authorization.for_user(request.user)
    return authorization.is_superuser or authorization.has_perm(rules.PERM_MANAGE_USERS)


def _assignments_in_scope(
    request: HttpRequest, queryset: QuerySet[RoleAssignment]
) -> QuerySet[RoleAssignment]:
    authorization = rules.Authorization.for_user(request.user)
    if authorization.is_superuser:
        return queryset
    return queryset.filter(
        authorization.scope_q(
            rules.PERM_MANAGE_USERS, company_path="company_id", plant_path="plant_id"
        )
    )


class PlantByCompanySelect(forms.Select):
    """Lista de plantas que muestra solo las de la empresa elegida en el mismo formulario.

    Cada opción lleva la empresa de su planta; ``plant-by-company.js`` oculta las demás al
    cambiar la empresa. La validación del formulario y PostgreSQL siguen rechazando una
    planta de otra empresa.
    """

    class Media:
        js = ("admin/plant-by-company.js",)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.attrs["data-plant-by-company"] = "1"

    def create_option(self, name: str, value: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        option = super().create_option(name, value, *args, **kwargs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-company"] = str(instance.company_id)
        return option


def _limit_scope_choices(
    field: str, authorization: rules.Authorization, kwargs: dict[str, Any]
) -> None:
    """Empresas, plantas y roles que quien administra puede ofrecer en una asignación."""
    if field == "plant":
        kwargs["widget"] = PlantByCompanySelect
        kwargs.setdefault("queryset", Plant.objects.all())
    if field == "role":
        kwargs["queryset"] = Role.objects.filter(is_active=True).select_related("group")
    elif authorization.is_superuser:
        return
    elif field == "company":
        company_ids = {
            grant.company_id
            for grant in authorization.grants
            if rules.PERM_MANAGE_USERS in grant.perms
        }
        kwargs["queryset"] = Company.objects.filter(pk__in=company_ids)
    elif field == "plant":
        kwargs["queryset"] = Plant.objects.filter(
            Q(company_id__in=authorization.companies_with(rules.PERM_MANAGE_USERS))
            | Q(pk__in=authorization.plants_with(rules.PERM_MANAGE_USERS))
        )


class RoleAdminForm(forms.ModelForm):
    permissions = forms.ModelMultipleChoiceField(
        queryset=Permission.objects.none(),
        required=False,
        label="Permisos",
        help_text=(
            "Desmarca un permiso para quitarlo. El cambio vale para todos los usuarios con "
            "este rol."
        ),
        widget=forms.CheckboxSelectMultiple,
    )
    reason = forms.CharField(
        max_length=500,
        label="Motivo del cambio",
        help_text="Queda en la auditoría.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    class Meta:
        model = Role
        fields = ("description", "is_active")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        current = self.instance.group.permissions.filter(
            content_type__app_label__in=rules.ASSIGNABLE_APPS
        )
        offered = {permission.pk for permission in grants.functional_permissions()}
        # Lo que el rol ya tenga se ofrece siempre, para que guardar no lo quite sin querer.
        offered |= set(current.values_list("pk", flat=True))
        field = self.fields["permissions"]
        field.queryset = (
            Permission.objects.filter(pk__in=offered)
            .select_related("content_type")
            .order_by("content_type__app_label", "name")
        )
        field.initial = current
        modules: dict[str, list[tuple[int, str]]] = {}
        for permission in field.queryset:
            module = apps.get_app_config(permission.content_type.app_label).verbose_name
            name = permission.name.replace("Can view", "Consultar", 1)
            modules.setdefault(str(module), []).append((permission.pk, name))
        field.choices = sorted(modules.items())


@admin.register(Role)
class RoleAdmin(ReadOnlyAdmin):
    """Permisos de cada rol. Solo el superusuario los cambia; se guardan con el servicio."""

    form = RoleAdminForm
    list_display = ("group", "code", "system_role", "is_active")
    search_fields = ("code", "group__name")
    readonly_fields = ("group", "code", "system_role")
    fields = ("group", "code", "system_role", "description", "is_active", "permissions", "reason")

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return bool(request.user.is_active and request.user.is_superuser)

    def save_model(self, request: HttpRequest, obj: Role, form: Any, change: bool) -> None:
        data = form.cleaned_data
        labels = [grants.label(permission) for permission in data["permissions"]]
        services.update_role(
            request,
            request.user,
            obj,
            {"description": data["description"], "is_active": data["is_active"]},
            labels,
            data["reason"],
        )


class RoleAssignmentAdminForm(forms.ModelForm):
    revoke = forms.BooleanField(
        required=False,
        label="Retirar asignación",
        help_text="Queda en el historial y deja de otorgar acceso.",
    )
    reason = forms.CharField(
        required=False,
        max_length=500,
        label="Motivo del retiro",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    class Meta:
        model = RoleAssignment
        fields = ("user", "role", "company", "plant", "valid_from", "valid_until")

    def __init__(self, *args: Any, request: HttpRequest | None = None, **kwargs: Any) -> None:
        self.request = request
        super().__init__(*args, **kwargs)
        if (
            not self.instance._state.adding
            and self.instance.status == RoleAssignment.Status.REVOKED
        ):
            self.fields["revoke"].disabled = True
            self.fields["reason"].disabled = True

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        if self.request is None or not data.get("user") or not data.get("role"):
            return data
        company = data.get("company")
        plant = data.get("plant")
        if plant is not None:
            if company is not None and plant.company_id != company.pk:
                self.add_error("plant", "La planta no pertenece a la empresa seleccionada.")
            company = plant.company
            data["company"] = company
        if company is None:
            self.add_error("company", "Selecciona una empresa.")
            return data
        valid_from = data.get("valid_from") or timezone.now()
        valid_until = data.get("valid_until")
        if valid_until is not None and valid_until <= valid_from:
            self.add_error("valid_until", "Debe ser posterior al inicio de la vigencia.")
        if (
            self.instance._state.adding
            and RoleAssignment.objects.filter(
                user=data["user"],
                role=data["role"],
                company=company,
                plant=plant,
                status=RoleAssignment.Status.ACTIVE,
            ).exists()
        ):
            raise ValidationError("El usuario ya tiene ese rol activo en ese alcance.")
        try:
            authorization = services.fresh_authz(self.request.user)
            if not self.instance._state.adding:
                rules.check_assignment_change(authorization, self.instance)
            else:
                rules.check_assignment(
                    authorization,
                    data["user"],
                    data["role"],
                    company.pk,
                    plant.pk if plant else None,
                )
        except rules.Denied as error:
            raise ValidationError(error.message) from error
        if data.get("revoke") and not data.get("reason", "").strip():
            self.add_error("reason", "Indica el motivo del retiro.")
        return data


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    form = RoleAssignmentAdminForm
    list_display = (
        "user",
        "role",
        "scope_type",
        "company",
        "plant",
        "valid_from",
        "valid_until",
        "status",
    )
    list_filter = ("status", "scope_type", "company", "plant")
    search_fields = ("user__username", "user__email", "role__code", "role__group__name")
    list_select_related = ("user", "role__group", "company", "plant")

    def get_form(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> Any:
        base = super().get_form(request, obj, **kwargs)

        class RequestForm(base):  # type: ignore[valid-type,misc]
            def __init__(self, *args: Any, **form_kwargs: Any) -> None:
                form_kwargs["request"] = request
                super().__init__(*args, **form_kwargs)

        return RequestForm

    def get_queryset(self, request: HttpRequest) -> QuerySet[RoleAssignment]:
        return _assignments_in_scope(request, super().get_queryset(request))

    def has_module_permission(self, request: HttpRequest) -> bool:
        return _can_manage_users(request)

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        if not self.has_module_permission(request):
            return False
        return obj is None or self.get_queryset(request).filter(pk=obj.pk).exists()

    def has_add_permission(self, request: HttpRequest) -> bool:
        return self.has_module_permission(request)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        if not self.has_module_permission(request):
            return False
        if obj is None:
            return True
        if obj.status != RoleAssignment.Status.ACTIVE:
            return False
        try:
            rules.check_assignment_change(services.fresh_authz(request.user), obj)
        except rules.Denied:
            return False
        return True

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def get_readonly_fields(self, request: HttpRequest, obj: Any = None) -> tuple[str, ...]:
        audit = (
            "scope_type",
            "status",
            "created_at",
            "created_by",
            "updated_at",
            "updated_by",
            "revoked_at",
            "revoked_by",
            "revoke_reason",
        )
        return (("user", "role", "company", "plant", "valid_from") if obj else ()) + audit

    def get_fields(self, request: HttpRequest, obj: Any = None) -> tuple[str, ...]:
        fields = ["user", "role", "company", "plant", "valid_from", "valid_until"]
        if obj is not None:
            fields.extend(["status", "revoke", "reason"])
        fields.extend(
            [
                "scope_type",
                "created_at",
                "created_by",
                "updated_at",
                "updated_by",
                "revoked_at",
                "revoked_by",
                "revoke_reason",
            ]
        )
        return tuple(fields)

    def formfield_for_foreignkey(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        authorization = rules.Authorization.for_user(request.user)
        if db_field.name in ("company", "plant", "role"):
            _limit_scope_choices(db_field.name, authorization, kwargs)
        elif db_field.name == "user" and not authorization.is_superuser:
            kwargs["queryset"] = (
                User.objects.filter(
                    rules.users_in_scope_q(authorization, rules.PERM_MANAGE_USERS)
                    | Q(role_assignments__isnull=True, invited_by=request.user)
                )
                .exclude(pk=request.user.pk)
                .distinct()
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(
        self, request: HttpRequest, obj: RoleAssignment, form: RoleAssignmentAdminForm, change: bool
    ) -> None:
        if not change:
            saved = services.create_assignment(
                request,
                request.user,
                form.cleaned_data["user"],
                form.cleaned_data["role"],
                company_id=form.cleaned_data["company"].pk,
                plant_id=(
                    form.cleaned_data["plant"].pk if form.cleaned_data.get("plant") else None
                ),
                valid_from=form.cleaned_data.get("valid_from"),
                valid_until=form.cleaned_data.get("valid_until"),
            )
        elif form.cleaned_data.get("revoke"):
            saved = services.revoke_assignment(
                request,
                request.user,
                obj,
                reason=form.cleaned_data["reason"].strip(),
            )
        else:
            saved = services.update_assignment(
                request,
                request.user,
                obj,
                valid_until=form.cleaned_data.get("valid_until"),
            )
        obj.__dict__.update(saved.__dict__)


@admin.register(UserSession)
class UserSessionAdmin(ReadOnlyAdmin):
    list_display = ("user", "created_at", "last_seen_at", "ip_address", "revoked_at")
    exclude = ("key_hash",)
    search_fields = ("user__username",)


# --- Empresas y roles desde la ficha del usuario ----------------------------------------------
#
# En InduGestor un usuario no tiene un campo "empresa": su empresa (o planta) es el alcance de
# sus asignaciones de rol vigentes. Estas dos secciones las muestran y permiten agregarlas en la
# ficha del usuario con las mismas reglas, servicios y auditoría que Seguridad > Asignaciones.


class UserAssignmentsInline(admin.TabularInline):  # type: ignore[type-arg]
    """Asignaciones del usuario (consulta). Se modifican o retiran en su propia ficha."""

    model = RoleAssignment
    fk_name = "user"
    verbose_name = "empresa y rol asignado"
    verbose_name_plural = "Empresas y roles asignados"
    fields = ("role", "company", "plant", "valid_until", "status")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True
    ordering = ("status", "-valid_from")

    def get_queryset(self, request: HttpRequest) -> QuerySet[RoleAssignment]:
        queryset = super().get_queryset(request).select_related("role__group", "company", "plant")
        return _assignments_in_scope(request, queryset)

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return _can_manage_users(request)

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


class NewUserAssignmentForm(forms.ModelForm):
    """Nueva asignación desde la ficha del usuario (el usuario es el de la ficha)."""

    class Meta:
        model = RoleAssignment
        fields = ("role", "company", "plant", "valid_from", "valid_until")

    def __init__(self, *args: Any, request: HttpRequest | None = None, **kwargs: Any) -> None:
        self.request = request
        super().__init__(*args, **kwargs)
        self.fields["company"].required = False
        self.fields["company"].help_text = "Con una planta, se toma la empresa de la planta."
        self.fields["plant"].help_text = "Vacío: toda la empresa (alcance corporativo)."
        self.fields["valid_from"].required = False
        self.fields["valid_from"].help_text = "Vacío: desde ahora."

    def clean(self) -> dict[str, Any]:
        data = super().clean()
        role = data.get("role")
        if role is None:
            return data
        company = data.get("company")
        plant = data.get("plant")
        if plant is not None:
            if company is not None and plant.company_id != company.pk:
                self.add_error("plant", "La planta no pertenece a la empresa seleccionada.")
            company = plant.company
            data["company"] = company
        if company is None:
            self.add_error("company", "Selecciona una empresa o una planta.")
            return data
        valid_from = data.get("valid_from") or timezone.now()
        valid_until = data.get("valid_until")
        if valid_until is not None and valid_until <= valid_from:
            self.add_error("valid_until", "Debe ser posterior al inicio de la vigencia.")
        target = self.instance.user
        duplicate = RoleAssignment.objects.filter(
            user=target,
            role=role,
            company=company,
            plant=plant,
            status=RoleAssignment.Status.ACTIVE,
        )
        if target.pk and duplicate.exists():
            raise ValidationError("El usuario ya tiene ese rol activo en ese alcance.")
        if self.request is not None:
            try:
                rules.check_assignment(
                    services.fresh_authz(self.request.user),
                    target,
                    role,
                    company.pk,
                    plant.pk if plant else None,
                )
            except rules.Denied as error:
                raise ValidationError(error.message) from error
        return data


class NewUserAssignmentInline(admin.StackedInline):  # type: ignore[type-arg]
    """Agrega empresas (o plantas) con su rol al usuario. Se guarda con ``create_assignment``."""

    model = RoleAssignment
    fk_name = "user"
    form = NewUserAssignmentForm
    verbose_name = "nueva empresa y rol"
    verbose_name_plural = "Asignar empresa y rol"
    fields = ("role", "company", "plant", "valid_from", "valid_until")
    extra = 1
    can_delete = False

    def get_queryset(self, request: HttpRequest) -> QuerySet[RoleAssignment]:
        return super().get_queryset(request).none()

    def get_formset(self, request: HttpRequest, obj: Any = None, **kwargs: Any) -> Any:
        formset = super().get_formset(request, obj, **kwargs)
        base_form = formset.form

        class RequestForm(base_form):  # type: ignore[valid-type,misc]
            def __init__(self, *args: Any, **form_kwargs: Any) -> None:
                form_kwargs["request"] = request
                super().__init__(*args, **form_kwargs)

        formset.form = RequestForm
        return formset

    def formfield_for_foreignkey(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        if db_field.name in ("company", "plant", "role"):
            _limit_scope_choices(db_field.name, rules.Authorization.for_user(request.user), kwargs)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_dbfield(self, db_field: Any, request: HttpRequest, **kwargs: Any) -> Any:
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        # Empresas, plantas y roles se crean en sus propias pantallas, no desde aquí.
        widget = getattr(field, "widget", None)
        for flag in ("can_add_related", "can_change_related", "can_delete_related"):
            if hasattr(widget, flag):
                setattr(widget, flag, False)
        if hasattr(widget, "can_view_related"):
            widget.can_view_related = False
        return field

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return _can_manage_users(request)

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return _can_manage_users(request) and not (obj is not None and obj.pk == request.user.pk)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


def save_new_assignments(request: HttpRequest, formset: Any) -> None:
    """Crea las asignaciones del formulario con el servicio (reglas, bloqueo y auditoría)."""
    created = []
    for form in formset.forms:
        if not form.has_changed() or not getattr(form, "cleaned_data", None):
            continue
        data = form.cleaned_data
        created.append(
            services.create_assignment(
                request,
                request.user,
                formset.instance,
                data["role"],
                company_id=data["company"].pk,
                plant_id=data["plant"].pk if data.get("plant") else None,
                valid_from=data.get("valid_from"),
                valid_until=data.get("valid_until"),
            )
        )
    # Lo que el admin de Django usa para el mensaje del historial.
    formset.new_objects = created
    formset.changed_objects = []
    formset.deleted_objects = []
