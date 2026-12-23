# Sprint 16: Dashboards, reportes y operación del sistema

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Entregar información accionable por rol y herramientas para operar, mantener y diagnosticar InduGestor.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Gerente consulta producción, OEE, calidad y cumplimiento.
- Supervisor ve desviaciones y prioridades del turno.
- Calidad consulta bloqueos y no conformidades.
- Administrador vigila salud, colas, almacenamiento y trabajos.

## Pantallas y experiencia

- Dashboard ejecutivo y de planta con filtros comunes.
- Panel de turno y línea.
- Calidad y trazabilidad.
- Constructor limitado de reportes predefinidos, no SQL libre.
- Exportaciones y centro de trabajos.
- Salud del sistema, servicios edge, colas y almacenamiento.
- Mantenimiento: retención, limpieza segura y versión.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- DashboardPreference por usuario/rol.
- ReportDefinition versionada y parámetros tipados.
- ReportJob: requester, filters snapshot, status, output metadata, expiry.
- Notification: type, recipient, status, link.
- SystemHealthSnapshot y MaintenanceAction auditada.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- GET /api/v1/dashboards/{type}/?filters.
- POST /api/v1/reports/{code}/jobs/ y GET/download.
- /api/v1/notifications/.
- GET /api/v1/operations/health-summary/.
- POST /api/v1/maintenance/actions/{safe-action}/.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- Todos los KPIs declaran fórmula, periodo, zona horaria y unidad.
- Filtros de permiso se aplican dentro de consultas y exportaciones.
- Reportes grandes son asíncronos, expiran y usan descarga autorizada.
- No permitir SQL libre desde UI.
- Acciones de mantenimiento usan lista blanca, vista previa y auditoría.
- Dashboard indica datos obsoletos o fuentes desconectadas.

## Permisos y auditoría

- dashboards por alcance; reports.run/export; operations.view/manage.
- Exportar no amplía permisos.
- Mantenimiento destructivo requiere confirmación y rol.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- KPIs contra datasets conocidos.
- Filtros multiempresa y zona horaria.
- Exportación autorizada y expiración.
- Rendimiento con volumen objetivo.
- Estado stale/desconectado.
- Acciones de mantenimiento seguras.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Comparar dashboard ejecutivo y supervisor.
- Generar reporte asíncrono y descargarlo.
- Desconectar edge y mostrar stale.
- Ejecutar mantenimiento seguro con vista previa.

## Ajustes de la matriz funcional (ADR-0005)

- **Procesos de transformación (opcional)**: indicadores de rendimiento y variación de molienda, peletizado y extrusión, calculados con datos entregados por HMI Lite o el SCADA.
- **Tableros que reemplazan los reportes anteriores**: consumo real vs teórico por orden, fecha, ingrediente y bache; necesidades de materiales por órdenes; inventario por ubicación; paros; horómetros cuando existan.
- **BI externo**: exportación o API de solo lectura para herramientas de BI, sin acceso a tablas internas.
- **Notificaciones**: errores operativos por correo o en la aplicación, según suscripción del usuario.

## Fuera de alcance

- BI de autoservicio completo.
- Power BI embebido obligatorio.
- Predicción con IA.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar KPIs, fórmulas y presupuestos de rendimiento.
2. **Sesión 2:** Implementar capa de consultas y dashboards.
3. **Sesión 3:** Implementar jobs y exportaciones.
4. **Sesión 4:** Implementar notificaciones y operación.
5. **Sesión 5:** Optimizar, probar permisos/rendimiento y documentar.
6. **Sesión 6:** Demostración por roles y aceptación.

## Criterio de terminado

- Alcance, reglas y errores demostrados.
- Configuración/migraciones reproducibles.
- Pruebas y CI aprobados.
- Documentación técnica, operativa y de usuario actualizada.
- Sin secretos ni datos reales.
- Riesgos residuales explícitos.
- Revisión del arquitecto y aceptación del orquestador.

## Entrega obligatoria de Claude

1. Resumen de lo construido y lo omitido.
2. Lista de archivos, migraciones, endpoints y configuración.
3. Supuestos y ADR relacionados.
4. Comandos y resultados de pruebas.
5. Evidencia de rendimiento, seguridad o recuperación aplicable.
6. Guion de demostración.
7. Riesgos, deuda y propuesta del siguiente paso.

