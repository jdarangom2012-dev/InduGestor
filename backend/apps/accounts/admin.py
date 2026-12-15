from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "full_name", "status", "is_staff", "last_login")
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
