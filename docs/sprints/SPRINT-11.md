# Sprint 11: Núcleo de HMI Lite y simulador

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Construir el servicio edge Python independiente con ciclo de lectura, calidad de dato, caché, diagnóstico y simulador determinista.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Integrador registra dispositivos y tags sin código nuevo.
- Operador ve valores locales aun si MES está desconectado.
- Desarrollador prueba pantallas sin PLC físico.
- Soporte diagnostica conexión y ciclo sin acceder a secretos.

## Pantallas y experiencia

- Consola local HMI: salud, dispositivos, tags y latencia.
- Editor de dispositivo y tags con validación.
- Simulador: patrones constante, rampa, seno, pulso, aleatorio acotado y fallo.
- Diagnóstico y eventos locales.
- Vista de cola pendiente de sincronización.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- EdgeNode identity, installation_id y versión.
- Device: code, driver, endpoint profile, polling groups, enabled.
- Tag: code, address, data_type, access read_only default, scale, offset, unit, poll interval, deadband.
- TagSample: tag, value, quality, source_timestamp, received_timestamp, sequence.
- LocalEvent/Outbox: idempotency_id, type, payload, state, retries.
- DriverHealth y PollCycle metrics.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- GET /health, /ready, /metrics locales.
- /api/local/v1/devices y tags CRUD.
- POST /devices/{id}/test y enable/disable.
- GET /values/latest y stream local.
- /api/local/v1/simulator/scenarios/.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Servicio funciona sin navegador y reinicia automáticamente.
- Configuración se carga a memoria; no consultar base por cada lectura.
- Poll groups agrupan intervalos; scheduler evita superposición.
- Calidad: good, uncertain, bad, stale con motivo.
- Read_only predeterminado; este sprint no ejecuta escrituras reales.
- Simulador usa semilla y reloj controlable para pruebas.
- Secretos se referencian y redactan.

## Permisos y auditoría

- Administración local autenticada; lectura puede limitarse a loopback/red industrial.
- Cambios de configuración requieren rol de ingeniería y auditoría local.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Scheduler determinista y cancelación.
- Reinicio y recuperación de configuración.
- Simulador por patrón y fallos.
- Calidad stale, reconexión y backoff.
- Carga de miles de tags simulados dentro de presupuesto acordado.
- API local y redacción de secretos.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Crear nodo, dispositivo simulado y 100 tags.
- Mostrar tendencias cambiantes y fallo/reconexión.
- Reiniciar servicio y recuperar estado.
- Desconectar MES y demostrar operación y outbox local.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Fuera de alcance

- Drivers PLC reales.
- Diseñador HMI completo.
- Escrituras y sincronización final.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar arquitectura del proceso edge y almacenamiento local.
2. **Sesión 2:** Implementar dominio, repositorio y API local.
3. **Sesión 3:** Implementar scheduler, cache y calidad.
4. **Sesión 4:** Implementar simulador y métricas.
5. **Sesión 5:** Construir consola, pruebas de carga y recuperación.
6. **Sesión 6:** Demostración offline y aceptación.

## Criterio de terminado

- Historias, reglas, permisos y errores demostrados.
- Migraciones verificadas desde base limpia.
- Pruebas y CI aprobados.
- API/OpenAPI y documentación actualizados.
- Sin secretos ni datos reales.
- Sin hallazgos críticos de arquitectura, seguridad o accesibilidad.
- Aceptación expresa del orquestador.

## Formato de entrega de Claude

1. Resumen y alcance completado.
2. Archivos, migraciones y endpoints.
3. Supuestos y decisiones.
4. Pruebas ejecutadas con resultados.
5. Guion y evidencia de demostración.
6. Riesgos, deuda y fuera de alcance.

