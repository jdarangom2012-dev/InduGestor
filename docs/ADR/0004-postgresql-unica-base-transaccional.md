# ADR-0004: PostgreSQL como única base transaccional; ERP, SCADA y otros motores son sistemas externos

- Estado: Reemplazada en su punto 1 por el [ADR-0014](0014-sql-server-como-base-de-indugestor.md); lo demás sigue vigente
- Fecha: 2026-12-22
- Decide: Juan (orquestador) con la revisión arquitectónica

## Contexto

Los clientes de InduGestor tienen ERP y bases de datos propias (SAP, SQL Server, Oracle y otros), y algunas plantas ya operan con un SCADA (por ejemplo, InTouch) que se comunica con el PLC. El Sprint 06 importará órdenes desde archivos del ERP y el Sprint 15 agregará conectores automáticos. Hace falta fijar dónde vive la verdad transaccional del MES y cómo se habla con esos sistemas, antes de escribir código de integración.

## Decisión

1. **PostgreSQL es la única base transaccional de InduGestor.** Todas las entidades del MES, su integridad (FK, restricciones, disparadores) y su auditoría viven en PostgreSQL. No se soportan otros motores como base del MES.
2. **SQL Server, Oracle, SAP y cualquier otro motor o ERP son sistemas externos.** InduGestor no les delega datos propios ni comparte transacciones con ellos.
3. **Un solo pipeline de entrada.** El Sprint 06 implementa la importación por archivos con *staging* (perfil versionado, análisis, vista previa, validación y confirmación). El Sprint 15 reutiliza ese mismo pipeline para conectores API, ODBC, SFTP o middleware: el conector solo obtiene los datos; el staging, los mapeos, la validación, la idempotencia y la auditoría son los mismos.
4. **Conexiones SQL a fuentes externas (ERP u otras bases del cliente), cuando existan (Sprint 15):**
   - Solo lectura, contra vistas o procedimientos almacenados expresamente permitidos por el cliente; nunca tablas libres ni SQL arbitrario configurado por usuarios.
   - Secretos fuera de Git, referenciados (`secret_ref`) y cifrados; conexión cifrada (TLS).
   - Límites de filas, tamaño y frecuencia, y *timeouts* de conexión y de consulta.
   - Idempotencia por sistema, identificador externo y tipo, igual que la importación por archivos.
   - Auditoría de cada ejecución (fuente, actor o tarea, conteos, resultado, `correlation_id`), sin datos sensibles en claro.
   - Se ejecutan en *workers*, nunca dentro de una solicitud HTTP.
5. **Ejecución en planta: un solo propietario por planta o línea.**
   - Con SCADA existente: `ERP/SAP → InduGestor → outbox/adaptador → SCADA/InTouch → PLC`. El SCADA conserva la comunicación con el PLC.
   - Sin SCADA: `ERP/orden manual → InduGestor → HMI Lite → PLC`.
   - El SCADA nunca accede a las tablas internas del MES ni recibe sus credenciales. Si necesita SQL Server, se usa una base o esquema exclusivo de integración alimentado por el adaptador (la única escritura hacia SQL Server, y solo en esa base o esquema); PostgreSQL sigue siendo la fuente de verdad. Sus acuses y resultados entran por un worker que los valida, nunca escribiendo en el núcleo.
   - El Sprint 06 crea el contrato canónico y la outbox transaccional, sin conector productivo con InTouch, SQL Server ni PLC.
6. **HMI Lite no se conecta al ERP** ni asume esta responsabilidad. Sigue limitado a PLC y a los contratos versionados con el MES.

## Motivos

- Una sola fuente de verdad simplifica integridad, auditoría, copias y recuperación.
- Las garantías ya construidas (exclusión de vigencias, inmutabilidad por disparadores, bloqueos de fila) dependen de PostgreSQL.
- Reutilizar el staging del Sprint 06 evita dos caminos de validación distintos para el mismo dato.
- Solo lectura con vistas permitidas reduce el riesgo sobre los sistemas del cliente y deja el contrato bajo su control.
- Los *workers* aíslan la latencia y las fallas externas de la experiencia del usuario.

## Consecuencias

- Este ADR registra la decisión. La aplican, sin repetirla: `docs/ARCHITECTURE.md` (componentes y fronteras), `docs/sprints/SPRINT-06.md` (decisiones cerradas y alcance) y `docs/design/SPRINT-06-IMPORTACION-ERP.md` (pipeline de importación y sección 9, integración con SCADA).
- El Sprint 06 no agrega drivers ODBC, SQL Server ni otros motores; solo archivos, el contrato canónico y la outbox.
- El Sprint 15 agrega los conectores como adaptadores sobre el pipeline, con su propio ADR si cambia algo de esta decisión.
- Escribir hacia un ERP (resultados, consumos) se hace por API, archivos o middleware del cliente; nunca escribiendo en sus tablas.
- Cualquier excepción (otro motor como base del MES, o cualquier escritura en una base externa fuera del contrato de integración) requiere un ADR nuevo y aprobación. No aplica al adaptador autorizado que escribe exclusivamente en la base o esquema de integración del SCADA (punto 5).
