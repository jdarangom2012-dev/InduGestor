from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.http import HttpRequest
from django.urls import reverse
from django.utils.html import format_html

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = (
        "username",
        "email",
        "full_name",
        "status",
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
                    "Los permisos se otorgan solo con asignaciones de rol con alcance "
                    "(Seguridad > Asignaciones). Grupos y permisos directos no otorgan nada."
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

    @admin.display(description="Asignaciones")
    def assignment_link(self, obj: User) -> str:
        url = reverse("admin:security_roleassignment_changelist")
        return format_html('<a href="{}?user__id__exact={}">Ver asignaciones</a>', url, obj.pk)

    def save_model(self, request: HttpRequest, obj: User, form: object, change: bool) -> None:
        if not change and obj.invited_by_id is None:
            obj.invited_by = request.user
        super().save_model(request, obj, form, change)
