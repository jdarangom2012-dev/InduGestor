# Sprint 16: entrega de Claude

Tableros, reportes y operación del sistema. La rama es `claude/sprint-16`, creada desde `main` (`cedfd56`). Sigue `docs/sprints/SPRINT-16.md`, incluida la sección «Decisiones de producto» que Juan aprobó el 2026-12-27, y el nuevo [ADR-0011](../ADR/0011-tableros-reportes-y-operacion.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica y espera la autorización de Juan.
- No se agregan Celery, Redis obligatorio ni un almacén analítico: Django, PostgreSQL y React. Los trabajos asíncronos son comandos periódicos, como en los sprints 14 y 15.
- No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de ejecución. No se conecta ningún PLC ni simulador.
- El único cambio en un módulo anterior con efecto en cálculos es un **modo resumido del motor OEE** (sección 5). Da las mismas cifras que el recorrido detallado; una prueba lo compara.
- La demostración usó una base aparte, `indugestor_demo_s16`, en el PostgreSQL de Docker del proyecto. La medición de volumen usó otra base de prueba temporal. La base `indugestor` de Juan no se tocó ni se migró.
- Datos ficticios en pruebas y demostración. Las contraseñas de la demostración están en el scratchpad y no en Git.

## 1. Resumen funcional

- **«Resumen» con datos reales.** La portada muestra los indicadores de hoy de la planta activa, ya sin datos de ejemplo, y enlaza a Tableros y Reportes.
- **Tableros:**
  - Ejecutivo, Planta, Turno y línea, Calidad y Operación.
  - Filtros de empresa, planta, línea y periodo: turno, hoy, ayer, 7 o 30 días, mes o rango de hasta 366 días.
  - Cada KPI trae su fórmula (icono de información), periodo, zona horaria y unidad.
  - Barra de fuentes con hora de corte, aviso de «Datos obsoletos», nodos edge desconectados e integraciones degradadas.
  - Se refrescan cada minuto.
- **KPIs:** producción buena en kg, rechazo %, OEE (`oee-v1`), primera calidad, cumplimiento de cantidad y de fecha, consumo real contra teórico (conciliación del S08) y paros por motivo, equipo y turno.
- **Reportes:**
  - Ocho reportes predefinidos y versionados, en CSV (`;`, UTF-8) o Excel.
  - Se generan en segundo plano y se avisa al terminar.
  - El archivo queda cifrado 7 días y solo lo descarga quien lo pidió, revalidando `reports.export`.
- **BI de solo lectura:** el nuevo tipo de integración «BI» genera una llave que lee los mismos 8 conjuntos por `GET /api/v1/bi/v1/{conjunto}/` con cursor, solo de su empresa.
- **Notificaciones:**
  - Campana en el encabezado y preferencias por tipo (aplicación y correo).
  - Tipos: reporte listo o fallido, dead-letter de integración, nodo edge desconectado y no conformidad crítica.
- **Operación del sistema:**
  - Salud de base de datos, migraciones, almacenamiento cifrado, colas, comandos periódicos (latidos), nodos edge y versión, sin secretos ni rutas.
  - Historial de instantáneas.
  - Mantenimiento seguro: seis acciones de lista blanca con vista previa, motivo y confirmación escribiendo el código.
- **Rol «Gerente»** con tableros, reportes y exportación.

**Omitido a propósito (backlog):** indicadores de molienda, peletizado y extrusión; horómetros; reportes programados por correo.

## 2. Evidencia por prueba obligatoria

Todas están en `backend/tests/test_reporting.py` (20 pruebas) salvo donde se indica.

| Prueba del sprint | Dónde |
| --- | --- |
| KPIs contra datasets conocidos | `test_executive_kpis_match_known_day`: el día conocido del S10 da 450 kg buenos, rechazo 10 % y OEE 0,642857, igual que `oee-v1`. En `test_oee.py`, `test_summary_mode_matches_detail` cubre cambio de velocidad, reproceso y corrección del día siguiente. |
| Filtros multiempresa y zona horaria | `test_scope_filters_company_and_plant` cubre otra empresa (404), otra planta, la línea y la empresa. `test_day_boundary_uses_plant_timezone` cubre la medianoche de Bogotá frente a UTC. `test_preferences_store_only_filters_and_layout` también. |
| Exportación autorizada y expiración | `test_report_lifecycle_csv_download_and_expiry`: cola, CSV, descarga auditada y 410 a los 8 días con el archivo purgado. `test_report_rechecks_export_permission`: 403 auditado al quitar `reports.export`. `test_report_scope_and_limits`: tercera planta 404, 3 en curso 409 y cancelar. `test_report_too_many_rows_fails_cleanly`. `test_xlsx_report_has_info_sheet_and_no_formulas`. `test_csv_neutralizes_formula_prefixes`. |
| Rendimiento con volumen objetivo | `tests/test_reporting_volume.py` con 1,5 M declaraciones (sección 6). |
| Estado stale/desconectado | `test_disconnected_edge_node_marks_sources_partial`. En el frontend, `reporting.test.tsx` marca «Datos obsoletos» con más de 2× el refresco. |
| Acciones de mantenimiento seguras | `test_safe_maintenance_preview_execute_and_audit`: vista previa, código mal escrito, motivo, ejecución, auditoría e inmutabilidad. `test_recalculate_oee_needs_plant_in_scope`. |

Además:

- BI de punta a punta (`test_bi_key_reads_company_rows_with_cursor`): llave equivocada, otra empresa, cursor y auditoría.
- Notificaciones y correo (`test_notifications_and_email_subscription`, `test_critical_nonconformance_and_dead_letter_scan`).
- Permisos de salud (`test_health_summary_requires_operations_view`).
- Disparadores (`test_report_rows_are_immutable`).
- Capacidades en `/auth/me/` (`test_capabilities_exposed_in_me`).
- Frontend: `frontend/src/pages/reporting/reporting.test.tsx` (10 pruebas) y `Dashboard.test.tsx`, reescrita para datos reales.

## 3. Decisiones e interpretaciones para revisar

1. **Cumplimiento de cantidad:** el promedio, por orden terminada en el periodo, de `min(producido ÷ planeado, 1)`. Una orden que se pasa no compensa a otra que se queda corta. Si se prefiere `Σ producido ÷ Σ planeado`, es un cambio de una línea.
2. **Cumplimiento de fecha:** órdenes terminadas a más tardar en su fin planeado, sobre las órdenes no canceladas cuyo fin planeado cae en el periodo (hasta ahora). Una orden vencida y sin terminar cuenta como incumplida.
3. **Producción en kg:** las cantidades en unidades de masa se convierten a kg. Las de otras dimensiones (unidades, litros) se reportan aparte en el detalle del KPI y no se suman.
4. **Primera calidad:** lotes decididos en el periodo que no tuvieron ninguna no conformidad, sobre los lotes decididos. Sin decisiones da «N/A», no 100 %.
5. **Datos obsoletos:** la interfaz marca obsoleto un tablero con más de 2× el intervalo de refresco (120 s) desde su corte. La API devuelve `as_of`, `refresh_seconds` y `stale_after_seconds`.
6. **Reporte «Inventario por ubicación»:** es una foto al momento de generarlo (`snapshot: true`). El periodo no aplica.
7. **Mantenimiento:** las purgas «de todo el sistema» (reportes, mensajes, edge, importaciones, sesiones) son las mismas retenciones que ya corrían. Las ofrece solo el administrador corporativo, con aviso de que aplican a todas las empresas. Recalcular OEE exige además el permiso del S10 en esa planta.
8. **Correo:** usa `EMAIL_*` del servidor. Sin configuración, los correos quedan como `failed` y la aplicación sigue funcionando.

## 4. Archivos, migraciones, endpoints y configuración

**Apps nuevas**

- `apps/dashboards/`: `access`, `scope`, `kpis`, `sources`, `boards`, `views`, el modelo `DashboardPreference` y el comando `seed_reporting_roles`.
- `apps/reports/`: `registry` (8 reportes), `render` (CSV y Excel), `services`, `views` (incluye BI) y el comando `run_report_jobs`.
- `apps/operations/`: notificaciones, salud, mantenimiento, latidos y el comando `run_operations`.

**Cambios en módulos anteriores**

- `oee/engine.py`: modo `detail=False`.
- `integrations`: tipo BI y `authenticate_bi`.
- Latidos en `run_integrations` y `purge_edge_events`.
- `audit`: acciones nuevas.
- `security/authz`: `operations.manage` pasa a ser permiso de empresa.
- `accounts/serializers`: cinco capacidades nuevas.

**Migraciones**

- `audit 0017`.
- `dashboards 0001`.
- `integrations 0003_bi_type` (constraints BI).
- `operations 0001` y `0002_integrity`.
- `reports 0001` y `0002_integrity`.

**Endpoints** (todos en `docs/openapi/openapi-v1.yaml`)

- `GET /dashboards/`, `GET /dashboards/{tipo}/`, `GET|PUT /dashboards/{tipo}/preferences/`
- `GET /reports/`, `POST /reports/{código}/jobs/` (con `Idempotency-Key`)
- `GET /report-jobs/`, `GET /report-jobs/{id}/`, `GET /report-jobs/{id}/download/`, `POST /report-jobs/{id}/cancel/`
- `GET /bi/v1/`, `GET /bi/v1/{conjunto}/` (llave de integración BI)
- `GET /notifications/`, `POST /notifications/{id}/read/`, `POST /notifications/read-all/`, `GET|PUT /notifications/subscriptions/`
- `GET /operations/health/`, `GET /operations/health/history/`, `GET /operations/maintenance/`, `POST /operations/maintenance/{código}/preview/`, `POST /operations/maintenance/{código}/execute/`

**Frontend**

- `api/reporting.ts`
- `pages/reporting/` (Tableros, Reportes, Operación, Notificaciones)
- `components/NotificationBell.tsx`
- «Resumen» reescrito
- Menú, rutas y tipo BI en Integraciones

**Configuración y despliegue**

- Dependencia nueva: `openpyxl` 3.1.5 (y `et_xmlfile`), en `pyproject.toml` y en los dos locks.
- Variable opcional `BI_THROTTLE_RATE`, por defecto `120/min` por llave.
- Después de `migrate`, correr una vez `python manage.py seed_reporting_roles`.
- Programar cada minuto `run_report_jobs` y `run_operations`, además de `run_integrations` y del diario `purge_edge_events`. «Operación» muestra «Atrasado» si alguno deja de correr.

## 5. Integridad en PostgreSQL

- `ReportDefinition` es inmutable salvo para desactivarse y no se borra.
- `ReportJob`:
  - Su identidad (solicitante, empresa, planta, versión, formato y parámetros) no cambia.
  - Transiciones válidas: `queued→running|cancelled`, `running→succeeded|failed` y `succeeded→expired`.
  - Fuera de eso, solo suben los contadores de descarga de un trabajo listo.
  - No se borra.
  - FK compuesta planta-empresa.
- `MaintenanceAction` y `SystemHealthSnapshot` son solo inserción.
- `Notification` solo cambia `read_at` (una vez) y el estado del correo. La clave de deduplicación es única por destinatario.
- Integración BI: no lleva secreto, URL ni tipos de salida, y su dirección es `outbound` (constraint).

## 6. Rendimiento (1,5 M declaraciones)

`REPORTING_VOLUME=1 python -m pytest -q -s tests/test_reporting_volume.py` carga 1.500.000 declaraciones repartidas en un año (pasando por los disparadores de ejecución), mide 5 consultas por tablero sin caché y genera reportes.

**Primer resultado:** el ejecutivo de 30 días tardaba 50 a 83 s. El motor OEE del S10 recorría en Python cada declaración del periodo (unas 123.000) para armar sus entradas detalladas.

**Corrección:** un modo resumido del motor (`detail=False`) suma cantidades y tiempo ideal en PostgreSQL por producto, unidad y tramo de velocidad vigente. El tiempo ideal es lineal en la cantidad, así que las cifras son idénticas; `test_summary_mode_matches_detail` lo verifica. Los snapshots y el reporte del S10 siguen con el modo detallado, que lista cada declaración. No hizo falta la tabla de agregados diarios de la decisión 10.

**Resultado final** (5 consultas por tablero sin caché; con 5 muestras, el p95 es la más lenta). La suite completa del backend corría al mismo tiempo en el mismo equipo, así que los tiempos son conservadores.

| Medición | p50 | p95 | Presupuesto |
| --- | --- | --- | --- |
| Ejecutivo, últimos 30 días | 1,23 s | 1,40 s | < 2 s ✔ |
| Planta, hoy | 1,13 s | 1,44 s | < 2 s ✔ |
| Planta, últimos 30 días | 1,02 s | 1,38 s | < 2 s ✔ |
| Turno y línea, turno actual | 1,03 s | 1,57 s | < 2 s ✔ |
| Calidad, últimos 30 días | 1,54 s | 1,86 s | < 2 s ✔ |
| Ejecutivo, 366 días (rango máximo) | 3,98 s | 4,65 s | **no cumple 2 s** |
| Reporte «Producción por orden», 365 días sobre 1,5 M, de la cola al archivo | 2,7 s | | < 2 min ✔ |
| Reporte de 100.000 filas en CSV | 5,8 s (10,2 MB) | | < 2 min ✔ |
| Reporte de 100.000 filas en Excel | 58,3 s (4,6 MB) | | < 2 min ✔ |

La carga de 1,5 M declaraciones tomó entre 66 y 108 s.

**El rango de 366 días no cumple los 2 s.** Recorre todo el año en cada consulta (unos 4 s); en uso normal la caché de 60 s lo amortiza. La prueba lo deja con un límite propio de 6 s. Si Juan quiere ese rango también bajo 2 s, el camino es la tabla de agregados diarios de la decisión 10, como siguiente paso.

## 7. Comandos y resultados

```powershell
cd backend; .venv\Scripts\python.exe -m ruff check .; .venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe manage.py check; .venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_reporting.py tests/test_oee.py tests/test_integrations.py tests/test_openapi.py tests/test_downtime_api.py tests/test_downtime_concurrency.py   # 75 aprobadas
# La suite completa del backend corre en CI (ver el PR).
cd frontend; npx tsc --noEmit -p .; npm run lint; npx vitest run     # 157 aprobadas
```

## 8. Riesgos y deuda

- **Caché por proceso.** Sin `REDIS_URL`, cada proceso de Gunicorn guarda su propia copia de 60 s. No hay error, solo trabajo repetido.
- **Reportes de un año muy grandes.** El límite de 200.000 filas corta el archivo con error claro (`too_many_rows`). El reporte de paros o de consumo por bache de un año entero puede tocarlo; hay que acotar el periodo o la planta.
- **Correo síncrono dentro de `run_operations`.** Un servidor SMTP lento retrasa ese minuto, no la aplicación.
- **Notificación de no conformidad crítica:** llega a quien tiene `quality.decide` en la planta. Si nadie lo tiene, no llega a nadie (queda en la vista de Calidad).
- **Backlog propuesto:**
  - Indicadores de transformación (molienda, peletizado, extrusión).
  - Horómetros.
  - Reportes programados por correo.
  - Tabla de agregados diarios solo si el volumen real supera lo medido.

## 9. Revisión arquitectónica (Claude)

Ver el cuerpo del PR.

## 10. Guion de demostración

Base `indugestor_demo_s16` con el día conocido de las pruebas (2027-03-01, Bogotá), un nodo edge `EDGE-DEMO` que dejó de enviar y un reporte de paros ya generado. Para que «hoy» sea ese día, el servidor de demostración corre con el reloj adelantado a 2027-03-01 17:30 (solo en la demostración). Por eso el encabezado de la interfaz muestra la fecha real del equipo. Usuarios ficticios: `r.ger` (Gerente de la empresa), `r.ger1` (Gerente de P1), `x.sup` (Supervisor de P1) y `x.corp` (Administrador corporativo).

1. **Ejecutivo frente a supervisor.**
   - `r.ger` abre Tableros › Ejecutivo, «Hoy»: 450 kg, rechazo 10 %, OEE 64,3 %, paros 90 min. Por planta aparecen P1 y P2.
   - `x.sup` abre «Turno y línea»: solo P1, con la ejecución abierta, las desviaciones de consumo y la producción por hora.
   - El Resumen de `x.sup` muestra lo mismo para su planta.
2. **Reporte asíncrono.**
   - `r.ger1` pide «Paros» en Excel. `run_report_jobs` lo genera.
   - La campana avisa «Reporte listo: Paros», y en «Mis reportes» aparece Listo con 2 filas y 5,8 KB.
   - La descarga queda auditada.
3. **Edge desconectado.** Todos los tableros de P1 muestran «Fuentes parciales» y «Nodo edge desconectado: EDGE-DEMO…». En Operación, el nodo aparece «Desconectado» y la salud «Degradado».
4. **Mantenimiento seguro.**
   - `x.corp` abre Operación › Purgar reportes vencidos › Preparar › Ver vista previa: «Reportes vencidos: 1. Aplica a todo el sistema».
   - «Ejecutar» queda deshabilitado hasta escribir el motivo y `purge_report_files`.

Capturas en el hilo del proyecto: ejecutivo, planta con edge desconectado, turno del supervisor, resumen, centro de reportes, campana, salud y vista previa de mantenimiento.
