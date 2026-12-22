from django.apps import AppConfig


class AssetsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.assets"
    verbose_name = "Recursos industriales"

    def ready(self) -> None:
        from . import integration

        integration.connect()
