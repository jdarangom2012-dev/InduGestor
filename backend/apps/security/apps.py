from django.apps import AppConfig


class SecurityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.security"
    verbose_name = "Seguridad"

    def ready(self) -> None:
        from . import checks, signals  # noqa: F401  (receptores de sesión y comprobaciones)
