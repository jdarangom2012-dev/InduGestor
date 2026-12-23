from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.db.models import Prefetch, QuerySet
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from apps.security.admin import (
    NewUserAssignmentForm,
    NewUserAssignmentInline,
    UserAssignmentsInline,
    save_new_assignments,
)
from apps.security.models import RoleAssignment

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = (
        "username",
        "email",
        "full_name",
        "status",
        "companies",
        "is_staff",
        "assignment_link",
        "last_login",
    )
    list_filter = ("status", "is_staff", "is_superuser")
    search_fields = ("username", "email", "full_name")
    ordering = ("username",)
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        (
            "Datos personales",
            {
                "fields": (
                    "public_id",
                    "first_name",
                    "last_name",
                    "email",
                    "preferred_language",
                    "timezone",
                )
            },
        ),
        (
            "Acceso",
            {
                "fields": (
                    "status",
                    "block_reason",
                    "must_change_password",
                    "is_staff",
                    "is_superuser",
                ),
                "description": (
                    "La empresa o planta del usuario y sus permisos salen solo de sus "
                    "asignaciones de rol vigentes: agrégalas en la pestaña «Asignar empresa y "
                    "rol». Grupos y permisos directos no otorgan nada. "
                    "«Es staff» solo da entrada a este panel, no a la aplicación."
                ),
            },
        ),
        ("Fechas", {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("public_id",)
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "email", "full_name", "password1", "password2"),
            },
        ),
    )

    inlines = (UserAssignmentsInline, NewUserAssignmentInline)

    def get_inlines(self, request: HttpRequest, obj: User | None) -> tuple[type, ...]:
        # Al crear el usuario, Django abre su ficha y ahí se asignan empresa y rol.
        return self.inlines if obj is not None else ()

    def get_queryset(self, request: HttpRequest) -> QuerySet[User]:
        active = RoleAssignment.objects.filter(
            status=RoleAssignment.Status.ACTIVE, valid_from__lte=timezone.now()
        ).select_related("company", "plant")
        return (
            super()
            .get_queryset(request)
            .prefetch_related(Prefetch("role_assignments", queryset=active, to_attr="_active"))
        )

    @admin.display(description="Empresas")
    def companies(self, obj: User) -> str:
        now = timezone.now()
        rows = getattr(obj, "_active", [])
        names = sorted(
            {
                row.plant.name if row.plant_id else row.company.trade_name
                for row in rows
                if row.valid_until is None or row.valid_until > now
            }
        )
        if not names:
            return "Sin empresa"
        return format_html_join(", ", "{}", ((name,) for name in names))

    def save_formset(
        self, request: HttpRequest, form: object, formset: object, change: bool
    ) -> None:
        if issubclass(formset.form, NewUserAssignmentForm):  # type: ignore[attr-defined]
            save_new_assignments(request, formset)
            return
        super().save_formset(request, form, formset, change)  # type: ignore[arg-type]

    @admin.display(description="Asignaciones")
    def assignment_link(self, obj: User) -> str:
        url = reverse("admin:security_roleassignment_changelist")
        return format_html('<a href="{}?user__id__exact={}">Ver asignaciones</a>', url, obj.pk)

    def save_model(self, request: HttpRequest, obj: User, form: object, change: bool) -> None:
        if not change and obj.invited_by_id is None:
            obj.invited_by = request.user
        super().save_model(request, obj, form, change)
