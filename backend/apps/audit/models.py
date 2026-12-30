import uuid

from django.conf import settings
from django.db import models


class AuditEventQuerySet(models.QuerySet["AuditEvent"]):
    def update(self, **kwargs: object) -> int:
        raise PermissionError("Los eventos de auditoría son inmutables.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")


class AuditEvent(models.Model):
    """Registro inmutable de acciones relevantes (solo inserción)."""

    class Action(models.TextChoices):
        LOGIN_SUCCESS = "auth.login", "Inicio de sesión"
        LOGIN_FAILED = "auth.login_failed", "Intento de inicio de sesión fallido"
        LOGIN_LOCKED = "auth.login_locked", "Cuenta bloqueada temporalmente"
        LOGOUT = "auth.logout", "Cierre de sesión"
        PASSWORD_CHANGED = "auth.password_changed", "Cambio de contraseña"
        PASSWORD_RESET_REQUESTED = "auth.password_reset_requested", "Solicitud de recuperación"
        PASSWORD_RESET_DONE = "auth.password_reset_done", "Contraseña restablecida"
        ORG_CREATED = "organization.created", "Creación de maestro organizacional"
        ORG_UPDATED = "organization.updated", "Modificación de maestro organizacional"
        ORG_ACTIVATED = "organization.activated", "Activación de maestro organizacional"
        ORG_DEACTIVATED = "organization.deactivated", "Desactivación de maestro organizacional"
        ORG_DELETED = "organization.deleted", "Eliminación de maestro organizacional sin uso"
        ORG_DENIED = "organization.denied", "Operación organizacional rechazada"
        CONTEXT_CHANGED = "organization.context_changed", "Cambio de contexto organizacional"
        ACCESS_GRANTED = "organization.access_granted", "Acceso organizacional otorgado"
        ACCESS_REVOKED = "organization.access_revoked", "Acceso organizacional retirado"
        # Sprint 02: identidad, roles, sesiones y auditoría.
        LOGOUT_FAILED = "auth.logout_failed", "Cierre de sesión rechazado"
        SESSION_REFRESHED = "auth.session_refreshed", "Sesión renovada"
        PASSWORD_CHANGE_FAILED = "auth.password_change_failed", "Cambio de contraseña rechazado"
        PASSWORD_RESET_FAILED = "auth.password_reset_failed", "Restablecimiento rechazado"
        INVITATION_ACCEPTED = "auth.invitation_accepted", "Invitación aceptada"
        INVITATION_FAILED = "auth.invitation_failed", "Activación de invitación rechazada"
        PROFILE_UPDATED = "auth.profile_updated", "Perfil propio modificado"
        SESSION_REVOKED = "security.session_revoked", "Sesión revocada"
        USER_INVITED = "security.user_invited", "Usuario invitado"
        USER_UPDATED = "security.user_updated", "Usuario modificado"
        USER_BLOCKED = "security.user_blocked", "Usuario bloqueado"
        USER_UNBLOCKED = "security.user_unblocked", "Usuario desbloqueado"
        ROLE_CREATED = "security.role_created", "Rol creado"
        ROLE_UPDATED = "security.role_updated", "Rol modificado"
        ROLE_DELETED = "security.role_deleted", "Rol eliminado"
        ROLE_PERMISSIONS_CHANGED = "security.role_permissions_changed", "Permisos de rol cambiados"
        ASSIGNMENT_CREATED = "security.assignment_created", "Rol asignado"
        ASSIGNMENT_UPDATED = "security.assignment_updated", "Asignación de rol modificada"
        ASSIGNMENT_REVOKED = "security.assignment_revoked", "Asignación de rol retirada"
        AUDIT_VIEWED = "audit.viewed", "Consulta de auditoría"
        AUDIT_EXPORTED = "audit.exported", "Exportación de auditoría"
        # Sprint 03: catálogos.
        UNIT_CREATED = "catalog.unit_created", "Unidad creada"
        UNIT_UPDATED = "catalog.unit_updated", "Unidad modificada"
        UNIT_ACTIVATED = "catalog.unit_activated", "Unidad activada"
        UNIT_DEACTIVATED = "catalog.unit_deactivated", "Unidad desactivada"
        CATEGORY_CREATED = "catalog.category_created", "Categoría creada"
        CATEGORY_UPDATED = "catalog.category_updated", "Categoría modificada"
        CATEGORY_ACTIVATED = "catalog.category_activated", "Categoría activada"
        CATEGORY_DEACTIVATED = "catalog.category_deactivated", "Categoría desactivada"
        MATERIAL_CREATED = "catalog.material_created", "Material creado"
        MATERIAL_UPDATED = "catalog.material_updated", "Material modificado"
        MATERIAL_ACTIVATED = "catalog.material_activated", "Material activado"
        MATERIAL_DEACTIVATED = "catalog.material_deactivated", "Material desactivado"
        PRODUCT_CREATED = "catalog.product_created", "Producto creado"
        PRODUCT_UPDATED = "catalog.product_updated", "Producto modificado"
        PRODUCT_ACTIVATED = "catalog.product_activated", "Producto activado"
        PRODUCT_DEACTIVATED = "catalog.product_deactivated", "Producto desactivado"
        ALTERNATE_CODE_CREATED = "catalog.alternate_code_created", "Código alterno creado"
        ALTERNATE_CODE_UPDATED = "catalog.alternate_code_updated", "Código alterno modificado"
        ALTERNATE_CODE_DEACTIVATED = (
            "catalog.alternate_code_deactivated",
            "Código alterno desactivado",
        )
        IMPORT_VALIDATED = "catalog.import_validated", "Importación validada"
        IMPORT_EXECUTED = "catalog.import_executed", "Importación ejecutada"
        IMPORT_FAILED = "catalog.import_failed", "Importación fallida"
        CATALOG_EXPORTED = "catalog.exported", "Exportación de catálogo"
        CATALOG_DENIED = "catalog.denied", "Operación de catálogo rechazada"
        # Sprint 04: recursos industriales.
        EQUIPMENT_TYPE_CREATED = "assets.equipment_type_created", "Tipo de equipo creado"
        EQUIPMENT_TYPE_UPDATED = "assets.equipment_type_updated", "Tipo de equipo modificado"
        EQUIPMENT_TYPE_ACTIVATED = "assets.equipment_type_activated", "Tipo de equipo activado"
        EQUIPMENT_TYPE_DEACTIVATED = (
            "assets.equipment_type_deactivated",
            "Tipo de equipo desactivado",
        )
        EQUIPMENT_TYPE_DELETED = "assets.equipment_type_deleted", "Tipo de equipo eliminado"
        TYPE_CAPABILITY_CREATED = "assets.type_capability_created", "Definición de capacidad creada"
        TYPE_CAPABILITY_UPDATED = (
            "assets.type_capability_updated",
            "Definición de capacidad modificada",
        )
        TYPE_CAPABILITY_ACTIVATED = (
            "assets.type_capability_activated",
            "Definición de capacidad activada",
        )
        TYPE_CAPABILITY_DEACTIVATED = (
            "assets.type_capability_deactivated",
            "Definición de capacidad desactivada",
        )
        TYPE_CAPABILITY_DELETED = (
            "assets.type_capability_deleted",
            "Definición de capacidad eliminada",
        )
        EQUIPMENT_CREATED = "assets.equipment_created", "Equipo creado"
        EQUIPMENT_UPDATED = "assets.equipment_updated", "Equipo modificado"
        EQUIPMENT_TRANSITIONED = "assets.equipment_transitioned", "Cambio de estado de equipo"
        EDGE_NODE_CREATED = "assets.edge_node_created", "Nodo edge creado"
        EDGE_NODE_UPDATED = "assets.edge_node_updated", "Nodo edge modificado"
        EDGE_NODE_TRANSITIONED = "assets.edge_node_transitioned", "Cambio de estado de nodo edge"
        DEVICE_CREATED = "assets.device_created", "Dispositivo lógico creado"
        DEVICE_UPDATED = "assets.device_updated", "Dispositivo lógico modificado"
        DEVICE_TRANSITIONED = "assets.device_transitioned", "Cambio de estado de dispositivo lógico"
        CAPABILITIES_REPLACED = "assets.capabilities_replaced", "Capacidades de equipo reemplazadas"
        DEVICE_ASSOCIATION_CREATED = (
            "assets.device_association_created",
            "Asociación de dispositivo creada",
        )
        DEVICE_ASSOCIATION_UPDATED = (
            "assets.device_association_updated",
            "Asociación de dispositivo modificada",
        )
        DEVICE_ASSOCIATION_DEACTIVATED = (
            "assets.device_association_deactivated",
            "Asociación de dispositivo desactivada",
        )
        SIGNAL_CREATED = "assets.signal_created", "Señal lógica creada"
        SIGNAL_UPDATED = "assets.signal_updated", "Señal lógica modificada"
        SIGNAL_ACTIVATED = "assets.signal_activated", "Señal lógica activada"
        SIGNAL_DEACTIVATED = "assets.signal_deactivated", "Señal lógica desactivada"
        STATE_MAPPING_CREATED = "assets.state_mapping_created", "Mapeo de estado creado"
        STATE_MAPPING_UPDATED = "assets.state_mapping_updated", "Mapeo de estado modificado"
        STATE_MAPPING_DEACTIVATED = (
            "assets.state_mapping_deactivated",
            "Mapeo de estado desactivado",
        )
        CONFIGURATION_VALIDATED = (
            "assets.configuration_validated",
            "Configuración de planta validada",
        )
        CONFIGURATION_PUBLISHED = (
            "assets.configuration_published",
            "Configuración de planta publicada",
        )
        ASSETS_DENIED = "assets.denied", "Operación de recursos rechazada"
        # Sprint 05: recetas, versiones y aprobación.
        RECIPE_TYPE_CREATED = "recipes.type_created", "Tipo de receta creado"
        RECIPE_TYPE_UPDATED = "recipes.type_updated", "Tipo de receta modificado"
        RECIPE_TYPE_ACTIVATED = "recipes.type_activated", "Tipo de receta activado"
        RECIPE_TYPE_DEACTIVATED = "recipes.type_deactivated", "Tipo de receta desactivado"
        RECIPE_CREATED = "recipes.recipe_created", "Receta creada"
        RECIPE_UPDATED = "recipes.recipe_updated", "Receta modificada"
        RECIPE_ACTIVATED = "recipes.recipe_activated", "Receta activada"
        RECIPE_DEACTIVATED = "recipes.recipe_deactivated", "Receta desactivada"
        RECIPE_VERSION_CREATED = "recipes.version_created", "Versión de receta creada"
        RECIPE_VERSION_CLONED = "recipes.version_cloned", "Versión de receta clonada"
        RECIPE_VERSION_UPDATED = "recipes.version_updated", "Versión de receta modificada"
        RECIPE_COMPONENTS_REPLACED = (
            "recipes.components_replaced",
            "Componentes de receta reemplazados",
        )
        RECIPE_PARAMETERS_REPLACED = (
            "recipes.parameters_replaced",
            "Parámetros de proceso reemplazados",
        )
        RECIPE_ATTACHMENT_ADDED = "recipes.attachment_added", "Adjunto de receta cargado"
        RECIPE_ATTACHMENT_REMOVED = "recipes.attachment_removed", "Adjunto de receta eliminado"
        RECIPE_VERSION_SUBMITTED = "recipes.version_submitted", "Versión enviada a revisión"
        RECIPE_VERSION_APPROVED = "recipes.version_approved", "Versión de receta aprobada"
        RECIPE_VERSION_RETURNED = "recipes.version_returned", "Versión devuelta a borrador"
        RECIPE_VERSION_REJECTED = "recipes.version_rejected", "Versión de receta rechazada"
        RECIPE_POLICY_UPDATED = "recipes.policy_updated", "Política de recetas modificada"
        RECIPE_VERSION_OBSOLETED = "recipes.version_obsoleted", "Versión de receta obsoleta"
        RECIPES_DENIED = "recipes.denied", "Operación de recetas rechazada"
        # Sprint 06: órdenes de producción, secuencias, planeación e importación.
        ORDER_CREATED = "orders.order_created", "Orden de producción creada"
        ORDER_UPDATED = "orders.order_updated", "Orden de producción modificada"
        ORDER_PLANNED = "orders.order_planned", "Orden validada y planeada"
        ORDER_RELEASED = "orders.order_released", "Orden liberada"
        ORDER_HELD = "orders.order_held", "Orden retenida"
        ORDER_RESUMED = "orders.order_resumed", "Orden reanudada"
        ORDER_CANCELLED = "orders.order_cancelled", "Orden cancelada"
        ORDER_RESCHEDULED = "orders.order_rescheduled", "Orden reprogramada"
        ORDER_SPLIT = "orders.order_split", "Orden dividida"
        ORDER_DEVIATION_ACCEPTED = "orders.deviation_accepted", "Desviación contra receta aceptada"
        SEQUENCE_CREATED = "orders.sequence_created", "Secuencia de órdenes creada"
        SEQUENCE_UPDATED = "orders.sequence_updated", "Secuencia de órdenes modificada"
        SEQUENCE_ACTIVATED = "orders.sequence_activated", "Secuencia de órdenes activada"
        SEQUENCE_RETIRED = "orders.sequence_retired", "Secuencia de órdenes retirada"
        PLANNING_CHANGED = "orders.planning_changed", "Configuración de planeación modificada"
        ORDERS_DENIED = "orders.denied", "Operación de órdenes rechazada"
        ORDER_IMPORT_UPLOADED = (
            "imports.batch_uploaded",
            "Archivos de órdenes cargados y analizados",
        )
        ORDER_IMPORT_CONFIRMED = "imports.batch_confirmed", "Importación de órdenes confirmada"
        ORDER_IMPORT_FAILED = "imports.batch_failed", "Importación de órdenes fallida"
        ORDER_IMPORT_CANCELLED = "imports.batch_cancelled", "Importación de órdenes cancelada"
        ORDER_IMPORT_EXPIRED = "imports.batch_expired", "Vista previa de importación vencida"
        IMPORT_PROFILE_CHANGED = "imports.profile_changed", "Perfil de importación modificado"
        IMPORT_PROFILE_APPROVED = "imports.profile_approved", "Versión de perfil aprobada"
        IMPORT_PROFILE_RETIRED = "imports.profile_retired", "Versión de perfil retirada"
        CODE_MAPPING_CHANGED = "imports.mapping_changed", "Equivalencia de código modificada"
        IMPORT_POLICY_UPDATED = "imports.policy_updated", "Política de importación modificada"
        IMPORT_FILE_PURGED = "imports.file_purged", "Original de importación eliminado al vencer"
        IMPORTS_DENIED = "imports.denied", "Operación de importación rechazada"
        # Sprint 07: ejecución manual, lotes y terminal de planta.
        RUN_STARTED = "execution.run_started", "Ejecución iniciada"
        RUN_PAUSED = "execution.run_paused", "Ejecución pausada"
        RUN_RESUMED = "execution.run_resumed", "Ejecución reanudada"
        RUN_DECLARED = "execution.quantity_declared", "Cantidades declaradas"
        RUN_CORRECTED = "execution.declaration_corrected", "Declaración corregida"
        RUN_COMPLETED = "execution.run_completed", "Ejecución terminada"
        RUN_ABORTED = "execution.run_aborted", "Ejecución abortada"
        RUN_OPERATORS_CHANGED = "execution.operators_changed", "Operadores de ejecución modificados"
        RUN_HANDOVER = "execution.handover_completed", "Relevo de turno confirmado"
        EXECUTION_CONFIG_CHANGED = (
            "execution.config_changed",
            "Configuración de ejecución modificada",
        )
        EXECUTION_DENIED = "execution.denied", "Operación de ejecución rechazada"
        # Sprint 08: terceros, inventario operativo, consumos y trazabilidad.
        THIRD_PARTY_CREATED = "catalog.third_party_created", "Tercero creado"
        THIRD_PARTY_UPDATED = "catalog.third_party_updated", "Tercero modificado"
        THIRD_PARTY_ACTIVATED = "catalog.third_party_activated", "Tercero activado"
        THIRD_PARTY_DEACTIVATED = "catalog.third_party_deactivated", "Tercero desactivado"
        INVENTORY_CONFIG_CHANGED = (
            "inventory.config_changed",
            "Configuración de inventario modificada",
        )
        LOT_CREATED = "inventory.lot_created", "Lote de inventario creado"
        LOT_STATUS_CHANGED = "inventory.lot_status_changed", "Estado de lote modificado"
        MOVEMENT_RECORDED = "inventory.movement_recorded", "Movimiento de inventario registrado"
        MOVEMENT_REVERSED = "inventory.movement_reversed", "Movimiento de inventario revertido"
        ADJUSTMENT_RECORDED = "inventory.adjustment_recorded", "Ajuste de inventario registrado"
        CONSUMPTION_RECORDED = "inventory.consumption_recorded", "Consumo registrado"
        CONSUMPTION_REVERSED = "inventory.consumption_reversed", "Consumo revertido"
        CONSUMPTION_VALIDATED = "inventory.consumption_validated", "Consumo validado"
        TRACEABILITY_EXPORTED = "inventory.traceability_exported", "Trazabilidad exportada"
        INVENTORY_DENIED = "inventory.denied", "Operación de inventario rechazada"
        # Sprint 09: calidad en proceso, liberación y reglas de secuencia.
        QUALITY_CONFIG_CHANGED = "quality.config_changed", "Configuración de calidad modificada"
        QUALITY_PLAN_CREATED = "quality.plan_created", "Plan de calidad creado"
        QUALITY_PLAN_UPDATED = "quality.plan_updated", "Plan de calidad modificado"
        QUALITY_VERSION_SAVED = "quality.version_saved", "Versión de plan de calidad guardada"
        QUALITY_VERSION_SUBMITTED = "quality.version_submitted", "Plan de calidad enviado"
        QUALITY_VERSION_APPROVED = "quality.version_approved", "Plan de calidad aprobado"
        QUALITY_VERSION_RETURNED = "quality.version_returned", "Plan de calidad devuelto"
        QUALITY_VERSION_OBSOLETED = "quality.version_obsoleted", "Plan de calidad obsoleto"
        INSPECTION_CREATED = "quality.inspection_created", "Inspección creada"
        INSPECTION_RESULTS_RECORDED = (
            "quality.results_recorded",
            "Resultados de inspección registrados",
        )
        INSPECTION_EVIDENCE_ADDED = "quality.evidence_added", "Evidencia de inspección cargada"
        INSPECTION_COMPLETED = "quality.inspection_completed", "Inspección completada"
        QUALITY_DECISION_RECORDED = "quality.decision_recorded", "Decisión de calidad registrada"
        NONCONFORMANCE_OPENED = "quality.nc_opened", "No conformidad abierta"
        NONCONFORMANCE_TREATED = "quality.nc_treated", "No conformidad en tratamiento"
        NONCONFORMANCE_CLOSED = "quality.nc_closed", "No conformidad cerrada"
        SEQUENCE_RULE_CREATED = "quality.rule_created", "Regla de secuencia creada"
        SEQUENCE_RULE_DEACTIVATED = "quality.rule_deactivated", "Regla de secuencia desactivada"
        CLEANING_RECORDED = "quality.cleaning_recorded", "Limpieza de línea registrada"
        QUALITY_DENIED = "quality.denied", "Operación de calidad rechazada"
        DOWNTIME_REASON_CREATED = "downtime.reason_created", "Causa de paro creada"
        DOWNTIME_REASON_UPDATED = "downtime.reason_updated", "Causa de paro modificada"
        DOWNTIME_PAUSE_LINKED = "downtime.pause_linked", "Causa de pausa enlazada"
        DOWNTIME_RECORDED = "downtime.recorded", "Paro registrado"
        DOWNTIME_ENDED = "downtime.ended", "Paro terminado"
        DOWNTIME_CLASSIFIED = "downtime.classified", "Paro clasificado"
        DOWNTIME_CORRECTED = "downtime.corrected", "Paro corregido"
        STATE_EVENT_RECEIVED = "downtime.state_received", "Estado de equipo recibido"
        CALENDAR_CHANGED = "downtime.calendar_changed", "Calendario productivo modificado"
        DOWNTIME_DENIED = "downtime.denied", "Operación de paros rechazada"
        IDEAL_RATE_CHANGED = "oee.rate_changed", "Velocidad ideal modificada"
        OEE_RECALCULATED = "oee.recalculated", "OEE recalculado"
        OEE_DENIED = "oee.denied", "Operación de OEE rechazada"
        EDGE_TOKEN_ISSUED = "edge.token_issued", "Token de nodo edge generado"
        EDGE_TOKEN_REVOKED = "edge.token_revoked", "Token de nodo edge revocado"
        EDGE_AUTH_FAILED = "edge.auth_failed", "Token de nodo edge rechazado"
        EDGE_CONFLICT_RESOLVED = "edge.conflict_resolved", "Conflicto de sincronización resuelto"
        EDGE_EVENTS_PURGED = "edge.events_purged", "Eventos edge purgados por retención"
        EDGE_DENIED = "edge.denied", "Operación de sincronización edge rechazada"
        INTEGRATION_CREATED = "integrations.created", "Integración creada"
        INTEGRATION_UPDATED = "integrations.updated", "Integración modificada"
        INTEGRATION_ENABLED = "integrations.enabled", "Integración activada"
        INTEGRATION_DISABLED = "integrations.disabled", "Integración desactivada"
        INTEGRATION_TESTED = "integrations.tested", "Integración probada"
        INTEGRATION_KEY_ISSUED = "integrations.key_issued", "Llave de integración generada"
        INTEGRATION_KEY_REVOKED = "integrations.key_revoked", "Llave de integración revocada"
        INTEGRATION_AUTH_FAILED = "integrations.auth_failed", "Solicitud de integración rechazada"
        INTEGRATION_MAPPING_CHANGED = (
            "integrations.mapping_changed",
            "Mapeo de integración modificado",
        )
        INTEGRATION_MAPPING_PUBLISHED = (
            "integrations.mapping_published",
            "Mapeo de integración publicado",
        )
        INTEGRATION_MAPPING_RETIRED = (
            "integrations.mapping_retired",
            "Mapeo de integración retirado",
        )
        INTEGRATION_MESSAGE_RECEIVED = (
            "integrations.message_received",
            "Mensaje de integración recibido",
        )
        INTEGRATION_MESSAGE_DEAD = "integrations.message_dead", "Mensaje enviado a dead-letter"
        INTEGRATION_MESSAGE_RETRIED = "integrations.message_retried", "Mensaje reintentado a mano"
        INTEGRATION_MESSAGE_CANCELLED = "integrations.message_cancelled", "Mensaje cancelado"
        INTEGRATION_PAYLOAD_VIEWED = "integrations.payload_viewed", "Contenido completo consultado"
        INTEGRATION_FILE_IMPORTED = "integrations.file_imported", "Archivo de integración importado"
        INTEGRATION_SQL_READ = "integrations.sql_read", "Lectura de SQL Server"
        INTEGRATION_PURGED = "integrations.purged", "Mensajes de integración purgados"
        INTEGRATION_DENIED = "integrations.denied", "Operación de integración rechazada"
        # Sprint 16: tableros, reportes, BI, notificaciones y operación del sistema.
        REPORTING_DENIED = "reporting.denied", "Consulta de tableros o reportes rechazada"
        REPORT_REQUESTED = "reports.requested", "Reporte solicitado"
        REPORT_GENERATED = "reports.generated", "Reporte generado"
        REPORT_FAILED = "reports.failed", "Reporte fallido"
        REPORT_CANCELLED = "reports.cancelled", "Reporte cancelado"
        REPORT_DOWNLOADED = "reports.downloaded", "Reporte descargado"
        REPORTS_EXPIRED = "reports.expired", "Reportes vencidos"
        BI_READ = "reports.bi_read", "Conjunto de datos leído por BI"
        NOTIFICATION_SUBSCRIPTIONS_CHANGED = (
            "operations.subscriptions_changed",
            "Suscripciones de notificación modificadas",
        )
        MAINTENANCE_EXECUTED = "operations.maintenance_executed", "Mantenimiento ejecutado"
        MAINTENANCE_FAILED = "operations.maintenance_failed", "Mantenimiento fallido"
        OPERATIONS_DENIED = "operations.denied", "Operación del sistema rechazada"
        # Sprint 17: liberación, respaldos, diagnóstico y piloto.
        RELEASE_MANIFEST_CREATED = "release.manifest_created", "Manifiesto de liberación generado"
        RELEASE_DENIED = "release.denied", "Consulta de liberación o diagnóstico rechazada"
        BACKUP_CREATED = "release.backup_created", "Respaldo creado"
        BACKUP_FAILED = "release.backup_failed", "Respaldo fallido"
        RESTORE_VERIFIED = "release.restore_verified", "Restauración verificada"
        RESTORE_FAILED = "release.restore_failed", "Restauración fallida"
        DIAGNOSTICS_DOWNLOADED = "release.diagnostics_downloaded", "Diagnóstico descargado"
        PILOT_RUN_CREATED = "pilot.run_created", "Ronda de piloto creada"
        PILOT_RESULT_RECORDED = "pilot.result_recorded", "Resultado de piloto registrado"
        INCIDENT_OPENED = "pilot.incident_opened", "Incidencia abierta"
        INCIDENT_UPDATED = "pilot.incident_updated", "Incidencia actualizada"
        INCIDENT_RESOLVED = "pilot.incident_resolved", "Incidencia resuelta"
        KNOWN_ISSUE_SAVED = "pilot.known_issue_saved", "Problema conocido guardado"
        ACCEPTANCE_RECORDED = "pilot.acceptance_recorded", "Acta de aceptación firmada"
        PILOT_DENIED = "pilot.denied", "Operación del piloto rechazada"

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Éxito"
        DENIED = "denied", "Rechazado"
        FAILURE = "failure", "Fallido"

    public_id = models.UUIDField(
        "identificador público", default=uuid.uuid4, unique=True, editable=False
    )
    created_at = models.DateTimeField("fecha", auto_now_add=True, db_index=True)
    outcome = models.CharField(
        "resultado", max_length=10, choices=Outcome.choices, default=Outcome.SUCCESS
    )
    correlation_id = models.CharField("id de correlación", max_length=64, blank=True)
    action = models.CharField("acción", max_length=64, choices=Action.choices, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    # Usuario tal como se escribió (útil en intentos fallidos sin usuario válido).
    username = models.CharField("usuario escrito", max_length=254, blank=True)
    ip_address = models.GenericIPAddressField("IP", null=True, blank=True)
    user_agent = models.CharField("navegador", max_length=300, blank=True)
    details = models.JSONField("detalles", default=dict, blank=True)
    # Cambios redactados: {"campo": {"before": ..., "after": ...}}.
    changes = models.JSONField("cambios", default=dict, blank=True)
    # Entidad y organización responsables (sin FK: el evento sobrevive a cualquier cambio).
    entity_type = models.CharField("tipo de entidad", max_length=40, blank=True)
    entity_id = models.CharField("id de entidad", max_length=64, blank=True)
    company_id = models.UUIDField("empresa", null=True, blank=True)
    plant_id = models.UUIDField("planta", null=True, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"], name="audit_entity_idx"),
            models.Index(fields=["company_id", "created_at"], name="audit_company_idx"),
            models.Index(fields=["plant_id", "created_at"], name="audit_plant_idx"),
            models.Index(fields=["correlation_id"], name="audit_correlation_idx"),
            models.Index(fields=["action", "created_at"], name="audit_action_idx"),
            models.Index(fields=["actor", "created_at"], name="audit_actor_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=["success", "denied", "failure"]),
                name="audit_outcome_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.get_action_display()} · {self.username}"

    def save(self, *args: object, **kwargs: object) -> None:
        if self.pk is not None:
            raise PermissionError("Los eventos de auditoría son inmutables.")
        super().save(*args, **kwargs)  # type: ignore[arg-type]

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise PermissionError("Los eventos de auditoría son inmutables.")
