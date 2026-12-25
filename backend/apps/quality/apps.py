from django.apps import AppConfig


class QualityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.quality"
    verbose_name = "Calidad en proceso y liberación"

    def ready(self) -> None:
        # Reglas de secuencia y contaminación cruzada en el inicio de ejecución (ADR-0005).
        from apps.execution.services import register_start_restriction

        from .services import sequence_restriction

        register_start_restriction(sequence_restriction)
