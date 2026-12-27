# Sprint 15: Integraciones ERP, SCADA y archivos

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Intercambiar maestros, órdenes, consumos y resultados con sistemas externos mediante adaptadores versionados y observables.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Administrador configura una integración sin dar acceso a tablas internas.
- ERP envía órdenes y recibe consumos/resultados.
- SCADA existente entrega valores o eventos sin ser reemplazado.
- Soporte reintenta mensajes fallidos y consulta trazabilidad.

## Pantallas y experiencia

- Catálogo de integraciones y estado.
- Configuración de endpoint, autenticación por secret_ref y mapeo.
- Monitor de mensajes, errores, reintentos y dead-letter.
- Importación/exportación JSON/CSV con previsualización.
- Historial de webhooks y correlation_id.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- IntegrationDefinition: type, direction, version, endpoint, auth_ref, active.
- MappingProfile versionado: external/internal fields, transforms permitidos.
- IntegrationMessage: external_id, idempotency_key, type, payload_ref/redacted summary, status.
- DeliveryAttempt y DeadLetter.
- WebhookSubscription y signature secret_ref.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- /api/v1/integrations/ CRUD, test, enable/disable.
- POST /api/v1/inbound/v1/orders/ y masters según contrato.
- GET /api/v1/outbound/v1/production-results/.
- POST /api/v1/webhooks/{integration}/receiver con firma.
- /api/v1/integration-messages/ retry/cancel controlado.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- Nunca acceso directo de tercero a tablas internas.
- Contratos versionados y retrocompatibilidad documentada.
- Idempotencia por sistema+external_id+tipo.
- Mapeos son declarativos; no ejecutar código arbitrario.
- Credenciales en secret store y payload sensible redactado/cifrado.
- Reintento con backoff; errores permanentes van a dead-letter.
- Cambios de mapeo no alteran mensajes históricos.

## Permisos y auditoría

- integrations.view/manage/test/retry y view_payload_sensitive.
- Separar administrador de integración de usuario de negocio.
- Acceso a payload completo excepcional y auditado.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- Firmas, credenciales inválidas y replay.
- Idempotencia y orden.
- Mapeos, unidades, fechas y códigos desconocidos.
- Reintentos/dead-letter.
- Archivos grandes, columnas inesperadas y CSV malicioso.
- Contrato con ejemplos golden files.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Importar orden ERP ficticia.
- Enviar resultado y simular fallo/reintento.
- Recibir evento SCADA ficticio.
- Mostrar trazabilidad de extremo a extremo por correlation_id.

## Ajustes de la matriz funcional (ADR-0005)

- **Recetas por perfiles**: el motor de perfiles, staging, vista previa y confirmación del Sprint 06 se reutiliza para importar recetas. Cada formato es un adaptador: CSV o Excel, archivos de software de formulación y fórmulas en PDF.
- **Archivos planos ERP**: órdenes entrantes y consumos o producción salientes en archivos de encabezado y detalle se resuelven con perfiles y la bandeja de salida, con conciliación entre lo enviado y lo confirmado por el ERP.
- **Alarmas de un SCADA existente**: se reciben como eventos del adaptador, no como tablas compartidas.

## Decisiones de producto (aprobadas por Juan, 2026-12-27)

1. **Tipos prioritarios.** Entran del ERP órdenes de producción y maestros de materiales y productos; salen al ERP resultados de producción y consumos; del SCADA existente entran eventos de estado de equipo y alarmas. La importación de recetas desde PDF o software de formulación pasa al backlog.
2. **Órdenes por API = borrador**, como la importación del Sprint 06; nunca se liberan solas. La misma orden se actualiza solo mientras esté en borrador; si no, el mensaje queda rechazado con motivo.
3. **Seguridad de entrada.** Llave por integración (se muestra una vez, se guarda su hash) y firma HMAC-SHA256 sobre hora y cuerpo, con ventana de 5 minutos y anti-replay. El secreto de firma se guarda solo como `env:NOMBRE`.
4. **Salida.** El ERP consulta con cursor (`GET /outbound/v1/production-results/`) o el MES envía webhooks firmados a una URL https (http solo en 127.0.0.1).
5. **Reintentos.** Hasta 8 intentos, de 1 minuto a 6 horas; errores permanentes (datos inválidos o 4xx salvo 408/429) a dead-letter; reintentar o cancelar a mano con motivo y auditoría. Los envíos los hace el comando `run_integrations`; sin Celery.
6. **Idempotencia y orden.** Clave sistema + external_id + tipo; duplicado exacto devuelve el mismo resultado; mismo id con otro contenido = conflicto; mensajes de una misma orden en orden.
7. **Mapeos declarativos versionados** con transformaciones de lista cerrada (recortar, mayúsculas, equivalencias de códigos del Sprint 06, unidades del catálogo, formato de fecha, separador decimal). Un mapeo publicado no se edita; cada mensaje guarda su versión. No se ejecuta código.
8. **Datos sensibles.** Resumen redactado y contenido completo cifrado (mismo cifrado del Sprint 06). Ver el completo pide permiso especial, motivo y queda auditado. Retención de 90 días.
9. **Permisos.** Rol nuevo «Administrador de integraciones» con alcance de empresa (configura, prueba, reintenta, ve contenido sensible). Supervisor y Auditor solo consultan el monitor.
10. **Archivos y trazabilidad.** JSON/CSV con vista previa hasta 10 MB y 10.000 filas; columnas inesperadas avisadas e ignoradas; celdas que empiezan con `= + - @` neutralizadas; `correlation_id` propagado de la entrada a la orden, la ejecución y el resultado; página «Integraciones» con catálogo, configuración, monitor, dead-letter y traza.

## Fuera de alcance

- Conectores certificados para cada ERP comercial.
- ETL generalista.
- Acceso directo a bases de terceros sin adaptador.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar contratos, seguridad y tipos prioritarios.
2. **Sesión 2:** Implementar framework de adaptadores/mensajes.
3. **Sesión 3:** Implementar REST/webhooks y firma.
4. **Sesión 4:** Implementar archivos y mapeos declarativos.
5. **Sesión 5:** Construir monitor y pruebas de contrato/fallos.
6. **Sesión 6:** Demostración ERP/SCADA ficticia y aceptación.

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

