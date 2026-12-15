"""Administración de seguridad en Jazzmin con alcance y auditoría."""

from typing import Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import User
from apps.organization.models import Company, Plant

from . import authz as rules
from . import services
from .models import Role, RoleAssignment, UserSession


class ReadOnlyAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False


@admin.register(Role)
class RoleAdmin(ReadOnlyAdmin):
    list_display = ("code", "group", "system_role", "is_active")
    search_fields = ("code", "group__name")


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
        queryset = super().get_queryset(request)
        authorization = rules.Authorization.for_user(request.user)
        if authorization.is_superuser:
            return queryset
        return queryset.filter(
            authorization.scope_q(
                rules.PERM_MANAGE_USERS,
                company_path="company_id",
                plant_path="plant_id",
            )
        )

    def has_module_permission(self, request: HttpRequest) -> bool:
        authorization = rules.Authorization.for_user(request.user)
        return authorization.is_superuser or authorization.has_perm(rules.PERM_MANAGE_USERS)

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
        if db_field.name == "company" and not authorization.is_superuser:
            company_ids = {
                grant.company_id
                for grant in authorization.grants
                if rules.PERM_MANAGE_USERS in grant.perms
            }
            kwargs["queryset"] = Company.objects.filter(pk__in=company_ids)
        elif db_field.name == "plant" and not authorization.is_superuser:
            kwargs["queryset"] = Plant.objects.filter(
                Q(company_id__in=authorization.companies_with(rules.PERM_MANAGE_USERS))
                | Q(pk__in=authorization.plants_with(rules.PERM_MANAGE_USERS))
            )
        elif db_field.name == "role":
            kwargs["queryset"] = Role.objects.filter(is_active=True).select_related("group")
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
