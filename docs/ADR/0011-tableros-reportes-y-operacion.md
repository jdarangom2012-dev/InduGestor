# ADR-0011: Tableros, reportes y operación del sistema

- Estado: Aceptada
- Fecha: 2026-12-27
- Decide: Juan (dueño del producto) con la revisión arquitectónica
- Relacionado: ADR-0005 (matriz funcional), ADR-0010 (integraciones, de donde sale la llave de BI)

## Contexto

El Sprint 16 convierte lo que el MES ya registra (producción, consumos, calidad, paros, OEE, inventario, edge e integraciones) en indicadores para decidir, reportes descargables y una vista de la salud del sistema. Las 10 decisiones de producto están en `docs/sprints/SPRINT-16.md` («Decisiones de producto»). Este ADR fija cómo se construye sin cambiar la arquitectura (Django, PostgreSQL y React; sin Celery ni almacén analítico).

## Decisión

### Consultas y alcance

1. **Tres apps nuevas.** `apps.dashboards` (alcance, KPIs, tableros y preferencias), `apps.reports` (catálogo, trabajos, render y BI) y `apps.operations` (notificaciones, salud, mantenimiento y latidos). Ninguna escribe en tablas de otros módulos, salvo el mantenimiento, que llama a los servicios de retención y de OEE que ya existían.
2. **Consultas en vivo** sobre las tablas existentes, con los índices que ya tenían, y caché de 60 s por usuario, plantas visibles y filtros (`boards.cache_key`). Dos usuarios con alcances distintos nunca comparten una respuesta. `refresh=true` salta la caché.
3. **Ventanas por planta.** `scope.resolve` convierte el periodo pedido (turno, hoy, ayer, 7 o 30 días, mes en curso o rango de hasta 366 días) en una ventana UTC por planta, con la zona horaria de esa planta. Todas las consultas filtran con `Scope.q`, un OR de ventanas por planta: el filtro de alcance está **dentro** de cada consulta y exportación, no después. Un filtro de empresa, planta o línea fuera del alcance responde 404.
4. **Una fórmula por KPI** (`kpis.DEFINITIONS`), que el tablero y el reporte devuelven junto al valor, con el periodo, las zonas horarias y la unidad. El OEE es el del motor `oee-v1` del Sprint 10, sin recalcular por otra vía. El consumo teórico es la conciliación del Sprint 08.

### Reportes

5. **Catálogo cerrado y versionado.** Ocho reportes en código (`registry.REPORTS`) con parámetros tipados; no hay SQL ni expresiones del usuario. Cada versión se guarda como `ReportDefinition` inmutable (disparador en PostgreSQL) y un trabajo apunta a la versión con la que se generó.
6. **Trabajos asíncronos sin Celery.** El comando `run_report_jobs` (cada minuto) toma los trabajos en cola con `SELECT … FOR UPDATE SKIP LOCKED`, así que puede correr en paralelo. Al pedir el reporte se congelan las ventanas de tiempo; al generarlo se vuelve a cruzar con las plantas que el solicitante ve **en ese momento**. Un trabajo trabado más de 30 minutos falla con `timeout`.
7. **Archivo cifrado y personal.** La salida se guarda con el almacenamiento cifrado del Sprint 06 (`StoredFile`) con retención de 7 días. Solo el solicitante la ve; al descargar se revalida `reports.export` en todas las plantas del reporte (403 auditado). Vencido: 410. Límites: 3 trabajos en curso por usuario y 200.000 filas por archivo.
8. **CSV y Excel.** CSV UTF-8 con BOM y `;`, decimales con coma; Excel con `openpyxl` en modo de solo escritura (hoja «Datos» y hoja «Información» con filtros, periodo, zonas horarias y versión). Todo texto que empiece por `=`, `+`, `-`, `@`, tabulador o retorno se neutraliza en ambos formatos.

### BI

9. **Nuevo tipo de integración «BI».** Reutiliza la llave `igk_` del Sprint 15 (hash, una empresa, rotación y revocación), sin secreto, URL ni tipos de salida (restricción en PostgreSQL). `GET /bi/v1/{conjunto}/` devuelve los mismos 8 conjuntos que los reportes, solo de la empresa de la llave, con cursor opaco atado a los filtros y límite de 5.000 filas por página. Cada lectura queda auditada como `reports.bi_read`. Una llave de BI no sirve para enviar mensajes al MES, y una llave de ERP no sirve para BI.

### Operación

10. **Latidos.** `run_integrations`, `run_report_jobs`, `run_operations` y `purge_edge_events` guardan su último inicio, fin, duración, estado y conteos (`JobHeartbeat`). Un comando que no termina en más de tres veces su intervalo se marca atrasado.
11. **Salud sin secretos.** `health.collect` mide base de datos, migraciones pendientes, almacenamiento por uso, colas, nodos edge, latidos y versión. Las colas y los nodos se filtran por las plantas con `operations.view`. Cada 5 minutos se guarda una instantánea global (30 días).
12. **Notificaciones.** `run_operations` busca dead-letters nuevos, nodos desconectados y no conformidades críticas desde su última corrida, y los reportes avisan al terminar. Cada aviso tiene una clave única por destinatario para no repetirse. El correo es opcional por tipo y usa la configuración de correo del servidor. Se conservan 90 días.
13. **Mantenimiento seguro.** Seis acciones de una lista blanca, cada una con vista previa (conteos), motivo, confirmación escribiendo su código y un registro inmutable (`MaintenanceAction`, solo inserción en PostgreSQL) más la auditoría. Las purgas son las mismas retenciones que ya corrían; recalcular OEE usa el servicio del Sprint 10 y su permiso. `operations.manage` es un permiso de empresa (`COMPANY_LEVEL_PERMS`): solo el administrador corporativo lo ejerce.

### Permisos

14. Permisos nuevos: `dashboards.view`, `reports.run`, `reports.export`, `operations.view` y `operations.manage`. Rol nuevo «Gerente» (código `manager`) con los tres primeros. Supervisor, Calidad, Jefe de calidad, Analista de producción y Auditor ven tableros y reportes de su alcance; el administrador de planta además la salud; el corporativo además el mantenimiento. Se asignan con `seed_reporting_roles` y `RoleAssignment`.

## Consecuencias

- Rendimiento medido con 1,5 M declaraciones (ver `docs/claude/SPRINT-16-ENTREGA.md`):
  - Los tableros de uso diario cumplen p95 < 2 s, y un reporte de 100.000 filas se escribe en menos de 2 minutos.
  - Para lograrlo, el motor OEE del Sprint 10 ganó un modo resumido (`engine.compute(detail=False)`). Suma cantidades y tiempo ideal en PostgreSQL por producto, unidad y tramo de velocidad, con las mismas cifras; una prueba compara ambos modos. Los snapshots siguen usando el modo detallado.
  - El rango máximo de 366 días tarda unos 4 s. Por eso **no** se creó todavía la tabla de agregados diarios: se agregaría como decisión nueva, alimentada por el comando de operación, sin cambiar la API.
- La caché es local al proceso salvo que haya `REDIS_URL`: con varios procesos, cada uno calcula su copia durante 60 s.
- Los comandos periódicos deben programarse en el servidor: `run_report_jobs` y `run_operations` cada minuto, además de los existentes.
- Fuera de alcance (backlog): indicadores de molienda, peletizado y extrusión; horómetros; reportes programados por correo.
