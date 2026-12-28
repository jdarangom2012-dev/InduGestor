# Sprint 17: Endurecimiento, piloto y liberación

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Probar recuperación, seguridad, rendimiento y uso real para decidir responsablemente la primera liberación.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Administrador instala y actualiza siguiendo un procedimiento probado.
- Operación completa flujos prioritarios en piloto.
- Soporte detecta y diagnostica fallos.
- Dirección recibe evidencia para decidir lanzamiento o aplazamiento.

## Pantallas y experiencia

- Asistente/configuración de despliegue donde aplique.
- Página de versión y diagnóstico.
- Checklist de piloto y captura de incidencias.
- Panel de monitoreo y alertas operativas.
- Documentación de usuario integrada.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- ReleaseManifest: versions, migrations, checksums, compatibility.
- PilotScenario/Result y AcceptanceRecord.
- Incident: severity, component, timeline, resolution.
- BackupRecord/RestoreTest.
- KnownIssue and rollback decision.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- GET /api/v1/meta/release y compatibility.
- GET /api/v1/operations/diagnostics redactado.
- POST /api/v1/pilot/results/ controlado.
- Endpoints existentes congelados salvo corrección aprobada.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- No nuevas funciones salvo bloqueantes aprobadas.
- Backup no cuenta hasta restauración demostrada.
- Migraciones tienen ventana, respaldo y rollback/forward-fix.
- Cero vulnerabilidades críticas/altas sin aceptación explícita.
- Pruebas de carga usan datos sintéticos.
- Piloto tiene criterios go/no-go, responsables y soporte.
- Logs, métricas y alertas cubren servicios centrales y edge.

## Permisos y auditoría

- release.view/manage, diagnostics.view, pilot.record/approve.
- Solo orquestador o delegado registra aceptación final.
- Diagnóstico nunca expone secretos.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- E2E de flujos críticos completos.
- Carga, concurrencia, soak y límites.
- Seguridad: autorización, sesiones, dependencias, headers y secretos.
- Backup/restauración y pérdida simulada.
- Actualización desde versión anterior y rollback/forward-fix.
- Caos: caída DB, red, HMI, reinicio y disco limitado.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Instalar en ambiente limpio.
- Restaurar backup en servidor alterno.
- Ejecutar escenarios de piloto por rol.
- Simular desconexión y recuperación.
- Presentar matriz go/no-go con evidencia.

## Decisiones de producto (aprobadas por Juan, 2026-12-28)

1. **Instalación de producción (ADR-0012).** Docker Compose de producción para Linux (Ubuntu 24.04): PostgreSQL 18, Redis, Django con Gunicorn, un contenedor «programador» que corre los comandos periódicos (reportes, operación e integraciones cada minuto; purga de edge diaria) y Caddy como proxy con HTTPS que sirve la interfaz compilada. HMI Lite se sigue instalando aparte (Sprint 14).
2. **Endurecimiento.** HSTS, CSP estricta, Referrer-Policy y Permissions-Policy; cookies seguras; `manage.py check --deploy` sin advertencias; errores sin trazas ni rutas. Auditoría de dependencias (pip-audit y npm audit) en el CI: cero críticas o altas salvo aceptación escrita de Juan.
3. **Versión 1.0.0-rc.1.** Comando que genera el `ReleaseManifest` (versiones, migraciones con huella, checksums de la interfaz compilada, compatibilidad: API v1, PostgreSQL 18, versión mínima de HMI Lite). `GET /api/v1/meta/release/` y `GET /api/v1/meta/compatibility/`. La 1.0.0 se marca solo después del go.
4. **Versión y diagnóstico.** `GET /api/v1/operations/diagnostics/` redactado (versión, migraciones, configuración en sí/no, latidos, colas, nodos edge, últimos errores) y descargable en JSON para soporte, nunca con secretos; página en la interfaz.
5. **Piloto en el sistema.** Escenarios por rol con pasos y resultado esperado; resultados (`POST /api/v1/pilot/results/` idempotente: aprobado, fallido o bloqueado, con evidencia); incidencias S1–S4 con componente, línea de tiempo de solo inserción y resolución; problemas conocidos; registro de aceptación (go, no-go o aplazar) inmutable.
6. **Permisos.** `release.view`, `release.manage`, `diagnostics.view`, `pilot.record`, `pilot.approve`. Solo el administrador corporativo (el orquestador) aprueba el go/no-go; Supervisor, Calidad y Jefe de producción registran resultados e incidencias.
7. **Respaldo y restauración.** `pg_dump` en formato custom con checksum, retención de 7 diarios y 4 semanales; `IMPORT_FILES_KEY` custodiada aparte. Un respaldo cuenta solo cuando su restauración en un servidor alterno se verifica (migraciones, conteos y checksums), registrado como `BackupRecord` y `RestoreTest`; «Operación» muestra el último respaldo verificado.
8. **Actualizaciones.** Se prueba la actualización desde v0.15 (Sprint 15) con datos. Política de corrección hacia adelante; el retroceso es restaurar el respaldo previo, con ventana de mantenimiento documentada.
9. **Carga, soak y caos** con datos sintéticos sobre una pila de producción aparte: 50 usuarios concurrentes, soak de 2 h, caída de base de datos, red y HMI Lite, reinicio y disco lleno.
10. **Piloto y go/no-go.** Escenarios por rol con 10 empresas ficticias de segmentos distintos (concentrados, alimentos, bebidas, lácteos, panificación, químicos, plásticos, farmacéutico, cosméticos, pinturas), matriz go/no-go con evidencia y plan de soporte. El piloto con usuarios reales en planta lo programa Juan.

Fuera de alcance: funciones nuevas no bloqueantes, certificaciones externas, la tabla de agregados para el rango de 366 días y el manual completo con gráficos (se incluye una ayuda corta por módulo en la aplicación).

## Fuera de alcance

- Funciones nuevas no bloqueantes.
- Protocolos o ERP no pilotados.
- Certificaciones externas no contratadas.

## Trabajo exacto por sesión

1. **Sesión 1:** Congelar alcance y preparar plan/matriz de liberación.
2. **Sesión 2:** Ejecutar seguridad, dependencias y hardening.
3. **Sesión 3:** Ejecutar carga, caos, backup y restauración.
4. **Sesión 4:** Instalar piloto, capacitar y ejecutar escenarios.
5. **Sesión 5:** Corregir bloqueantes y repetir regresión.
6. **Sesión 6:** Revisión go/no-go, aceptación y plan de soporte.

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

