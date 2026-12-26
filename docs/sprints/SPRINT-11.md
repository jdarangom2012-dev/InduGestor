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

## Decisiones de producto (aprobadas por Juan, 2026-12-25)

1. **Reglas permanentes dentro de HMI Lite.** Solo en `hmi-lite/` se permite modificar HMI Lite, crear el simulador y guardar direcciones de tags y perfiles de conexión (nunca en Django, ADR-0005). Siguen prohibidos los drivers reales de PLC, OPC UA o Modbus, las escrituras al PLC y el envío al MES. Las credenciales nunca se guardan: el perfil referencia el nombre de una variable de entorno y se redacta en API, consola, registros y auditoría.
2. **Base local.** SQLite en el nodo ([ADR-0006](../ADR/0006-hmi-lite-almacenamiento-local.md)). PostgreSQL sigue siendo la única base del MES.
3. **Proceso.** Un servicio FastAPI con el ciclo de lectura en segundo plano; funciona sin navegador; instalación como servicio de Windows y Linux con reinicio automático. La configuración se carga en memoria al arrancar.
4. **Usuarios.** Cuentas locales con roles Ingeniería (configura) y Consulta (solo ve), independientes del MES. El primer usuario se crea con un comando y su contraseña no va a Git. Salud, preparación y métricas responden sin sesión solo desde el propio equipo o las redes configuradas.
5. **Consola.** Aplicación web pequeña servida por el propio HMI Lite, con los colores y componentes del MES y el logo sin cambios.
6. **Calidad del dato.** Bueno: lectura correcta. Incierto: primer valor tras reconectar o valor fuera del rango del tag. Malo: falla de lectura, con motivo. Viejo: más de 3 ciclos sin lectura correcta. Reintento del dispositivo con espera creciente de 1 a 60 segundos.
7. **Ciclo de lectura.** Grupos por dispositivo e intervalo (100 ms a 1 h). Si una lectura no termina, el ciclo siguiente se salta y se cuenta como retraso; nunca se encima. Meta de carga: 5.000 tags simulados a 1 s en 10 dispositivos con el 95 % de los ciclos por debajo de 200 ms.
8. **Muestras.** El último valor vive en memoria. Se guarda una muestra cuando el valor cambia más que la banda muerta o cambia su calidad. Retención de 7 días.
9. **Cola local.** Eventos de cambio de calidad, salud de dispositivos y configuración con identificador idempotente, en estado pendiente y visibles en la consola. El envío al MES es del Sprint 14.
10. **Simulador.** Constante, rampa, seno, pulso, aleatorio acotado y falla, con semilla y reloj controlable: la misma configuración da la misma secuencia.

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

