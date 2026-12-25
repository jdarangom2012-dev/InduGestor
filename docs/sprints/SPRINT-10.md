# Sprint 10: Paros, estados y cálculo OEE

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Capturar pérdidas operativas y calcular OEE reproducible con fórmulas, calendarios y fuentes transparentes.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Operador clasifica un paro detectado o manual.
- Supervisor corrige causa y duración con auditoría.
- Gerente consulta disponibilidad, rendimiento y calidad.
- Analista reproduce el cálculo para un periodo.

## Pantallas y experiencia

- Catálogo jerárquico de causas.
- Línea de tiempo de estados y paros.
- Bandeja de eventos sin clasificar.
- Editor de calendario productivo y paradas planificadas.
- Dashboard OEE con desglose, fórmula y fuente.
- Corrección con comparación antes/después.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- DowntimeReason: hierarchy, planned, category, equipment applicability.
- EquipmentStateEvent append-only: state, start/end, source, confidence.
- DowntimeEvent: line/equipment, reason, duration, classification status.
- ProductionCalendar: shifts, planned breaks, holidays, exceptions.
- OeeSnapshot: period, planned_time, run_time, ideal_output, total/good, A/P/Q/OEE, input hashes.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- /api/v1/downtime-reasons/ CRUD.
- /api/v1/downtime-events/ list, classify, correct.
- /api/v1/production-calendars/ CRUD y exceptions.
- GET /api/v1/oee/?scope=&from=&to=&granularity=.
- POST /api/v1/oee/recalculate/ controlado.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Intervalos no se solapan para la misma fuente y equipo; conflicto se marca.
- Paro planificado se excluye según calendario versionado.
- Disponibilidad=run/planned; rendimiento=(ideal cycle*total)/run; calidad=good/total.
- Divisiones por cero producen N/A, no valores engañosos.
- Corrección crea evento y motivo; no reescribe fuente.
- Snapshot registra versión de fórmula y entradas.

## Permisos y auditoría

- downtime.view/classify/correct, calendar.manage, oee.view/recalculate.
- Operador clasifica; supervisor corrige; analista recalcula.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Intervalos, zonas horarias y cambio de turno.
- Solapamientos y eventos abiertos.
- Fórmulas con casos conocidos.
- Periodos sin producción.
- Corrección y reproducibilidad.
- Rendimiento de agregación.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Crear calendario y eventos de un turno.
- Clasificar paros y mostrar impacto en OEE.
- Corregir causa/duración con auditoría.
- Recalcular y comparar con cálculo manual conocido.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Decisiones de producto (aprobadas por Juan, 2026-12-25)

1. **Catálogo de causas.** Por empresa, hasta 3 niveles (grupo, causa y subcausa). Cada causa es planificada o no planificada y tiene una categoría de pérdida: avería, cambio o ajuste, falta de material, personal, calidad, microparo u otra. Puede limitarse a ciertos tipos de equipo. Se clasifica con la causa más específica (sin subcausas activas). La administra el Administrador corporativo.
2. **Origen de los paros.** Sin PLC. Un paro llega de una pausa de ejecución en la terminal (PostgreSQL lo crea al pausar y lo cierra al reanudar), de un registro manual (puede quedar sin clasificar y va a la bandeja) o de un evento de estado de HMI (solo el contrato; sin adaptador). Las causas de pausa del Sprint 07 se enlazan a una causa del catálogo.
3. **Nivel y solapes.** El paro es de la línea, con equipo opcional. Dos paros manuales de la misma línea no se solapan (se rechaza, también en PostgreSQL). Un solape entre fuentes distintas se marca como conflicto y no se borra nada; para el OEE los paros se unen y no se cuentan dos veces.
4. **Calendario.** Versionado por planta sobre los turnos existentes: descansos planificados por turno, festivos y excepciones por fecha (sin producción en el día o en un turno, o turno extra). Tiempo planificado = horas de turno − descansos − festivos − paros planificados. Cada cambio sube la versión y las versiones anteriores se conservan.
5. **Fórmulas (`oee-v1`).** Marcha = planificado − paros no planificados (los sin clasificar cuentan como no planificados). D = marcha ÷ planificado; R = (cantidad total ÷ velocidad ideal) ÷ marcha; C = buena ÷ total de las declaraciones de las ejecuciones (el reproceso no es bueno); OEE = D × R × C. Una división por cero da N/A. R mayor a 100 % se señala y no se recorta.
6. **Velocidad ideal.** Tabla por línea y producto en unidades por hora, con vigencia e historial. Si falta, se usa la capacidad nominal de la línea cuando su unidad coincide con la de la declaración; si no, R = N/A. Las decisiones de calidad del Sprint 09 no cambian C.
7. **Consultas y recálculo.** OEE por línea o planta, por turno, día, semana o mes. La planta suma tiempos y cantidades de sus líneas; no promedia porcentajes. Un paro abierto cuenta hasta ahora y deja el resultado provisional. Las declaraciones cuentan a la hora en que se registraron; una corrección, a la hora de la declaración que corrige. Recalcular guarda un snapshot inmutable con versión de fórmula y de calendario, entradas y hash; se conservan el anterior y el nuevo.
8. **Permisos.** Operario: consulta y clasifica. Supervisor: además corrige causa y duración con motivo (la corrección es un registro nuevo que no reescribe el original) y consulta OEE. Administrador de planta: calendario y velocidades ideales. Consultan OEE: Supervisor, Administrador de planta, Administrador corporativo, Auditor y Analista de producción. Recalculan: el nuevo rol «Analista de producción» y el Administrador corporativo.

## Fuera de alcance

- Analítica predictiva.
- Mantenimiento y MTBF/MTTR completos.
- Datos automáticos PLC, que llegan con HMI.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar taxonomía, calendario y fórmulas.
2. **Sesión 2:** Implementar causas, estados y eventos.
3. **Sesión 3:** Implementar calendario y normalización temporal.
4. **Sesión 4:** Implementar motor OEE y snapshots.
5. **Sesión 5:** Construir timeline/dashboard y pruebas conocidas.
6. **Sesión 6:** Demostración reproducible y aceptación.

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

