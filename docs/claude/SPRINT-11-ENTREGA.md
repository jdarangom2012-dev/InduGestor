# Sprint 11: entrega de Claude

Núcleo de HMI Lite y simulador. La rama es `claude/sprint-11`, creada desde `main` (`fb34704`). Sigue `docs/sprints/SPRINT-11.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-25, y el [ADR-0006](../ADR/0006-hmi-lite-almacenamiento-local.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Por la decisión 1, este sprint modifica HMI Lite y crea el simulador, solo dentro de `hmi-lite/`. No hay drivers de PLC, OPC UA ni Modbus. No se escribe en ningún equipo y nada se envía al MES.
- Las direcciones de tags y los perfiles de conexión viven solo en la base local del nodo, nunca en Django. Las credenciales no se guardan: el perfil admite solo `env:NOMBRE` en claves de secreto y siempre las muestra como `***`.
- El MES no cambia: ni el backend, ni el frontend, ni el logo, ni el login, ni el modelo de usuario, ni el Sprint 06, ni la bandeja de salida. Fuera de `hmi-lite/` solo cambian la CI, `.gitignore` y la documentación.
- Pruebas, seeds y demostración usan datos ficticios. Las contraseñas de prueba se generan en cada ejecución.

## 1. Resumen funcional

**Proceso edge** (`hmi-lite/src/indugestor_hmi`)
- Servicio FastAPI con el ciclo de lectura en segundo plano. Funciona sin navegador. Arranque: `python -m indugestor_hmi serve`.
- Al arrancar registra el inicio del nodo (identidad, `installation_id`, versión, número de arranques), carga la configuración en memoria y recupera el último valor de cada tag como «viejo» hasta la próxima lectura.
- Se instala como servicio con reinicio automático: systemd (`deploy/indugestor-hmi.service`) o tarea de Windows (`deploy/install-windows-task.ps1`).

**Base local SQLite** (`store.py`)
- Tablas: nodo, escenarios, dispositivos, tags, muestras, cola local, usuarios, sesiones y auditoría.
- Restricciones `CHECK` y `UNIQUE` sobre códigos (sin distinguir mayúsculas), tipos, intervalos (100 ms a 1 h), escala distinta de cero, banda muerta no negativa, mínimo menor que máximo y JSON válido. Las FK están activas.
- Disparadores: muestras de solo inserción; auditoría sin cambios ni borrado; cola local sin borrado y sin cambios en el evento (solo el estado y los reintentos).

**Ciclo de lectura** (`engine.py`)
- Grupos por dispositivo e intervalo. Un grupo nunca se encima consigo mismo: si sigue leyendo cuando toca, el ciclo se salta y cuenta como retraso.
- Tiempo máximo de lectura de 10 s. Cancelación limpia al detener: cancela las lecturas en curso y desconecta los drivers.
- Si el dispositivo falla, espera 1, 2, 4… hasta 60 s antes de reintentar. Emite un evento al pasar a espera y otro al reconectar, no uno por reintento.
- Calidad:
  - Buena: lectura correcta.
  - Incierta: primer valor tras reconectar, o valor fuera del rango del tag.
  - Mala: falla de lectura, con motivo y conservando el último valor.
  - Vieja: más de 3 ciclos sin lectura, tag deshabilitado o valor restaurado tras un reinicio.
- Escala y desplazamiento con `Decimal`.
- Muestras: se guardan solo cuando el valor cambia más que la banda muerta o cambia la calidad. Se escriben por lotes cada segundo en un hilo aparte y se retienen 7 días.
- Secuencia global que continúa después de un reinicio.

**Simulador** (`drivers/simulator.py`)
- La dirección del tag es el patrón: `const`, `ramp`, `sine`, `pulse`, `random` (acotado) y `fault`.
- Un escenario fija la semilla, la época y las fallas programadas del equipo o de un tag, únicas o repetidas.
- El valor depende solo de la semilla, el código del tag y los segundos desde la época, así que la misma configuración repite la misma secuencia. Usa el reloj inyectable: las pruebas controlan el tiempo con `ManualClock`.
- La latencia simulada permite probar los retrasos.

**API local** (`api.py`, documentada en [HMI-LITE-API.md](../HMI-LITE-API.md))
- Salud, preparación y métricas de Prometheus.
- Sesión con cookie HttpOnly y CSRF; bloqueo temporal tras 5 intentos fallidos.
- CRUD de dispositivos y tags con versión de fila. Alta masiva transaccional de hasta 1.000 tags.
- Habilitar y deshabilitar idempotente. Prueba de conexión.
- Últimos valores con filtros. Flujo local por Server-Sent Events. Muestras para tendencias.
- Escenarios y vista previa de patrones. Cola local, auditoría y diagnóstico.

**Consola local** (`hmi-lite/console`, servida por el propio servicio)
- Pantallas: Salud, Dispositivos, Tags, Valores en vivo con tendencia, Simulador, Diagnóstico con auditoría local, y Cola local.
- Mismos colores y logo que el MES. Filtros en la URL y paginación del servidor.
- Estados de carga, vacío, error, sin conexión y sin permiso. Confirmación de las acciones críticas.
- Controles táctiles de 48 px. Consulta no ve las acciones de configuración.

## 2. Evidencia por prueba obligatoria

| Prueba obligatoria | Dónde |
| --- | --- |
| Planificador determinista y cancelación | `test_engine.py::test_grupos_por_dispositivo_e_intervalo_y_secuencia_determinista` (dos ejecuciones dan la misma secuencia), `test_no_se_encima_y_cuenta_retrasos`, `test_cancelacion_limpia_con_lectura_en_curso`, `test_lectura_que_no_termina_se_cancela_por_tiempo` |
| Reinicio y recuperación de configuración | `test_recovery.py::test_reinicio_recupera_configuracion_valores_y_secuencia`, `test_el_ciclo_no_consulta_la_base_en_cada_lectura`, `test_retencion_de_siete_dias` |
| Simulador por patrón y fallos | `test_simulator.py` (11 pruebas: patrones, aleatorio determinista y acotado, fallas del equipo y del tag, direcciones no válidas, latencia, vista previa) |
| Calidad vieja, reconexión y espera creciente | `test_falla_del_equipo_espera_creciente_reconexion_e_incierto` (espera 1, 2, 4, 8 s y tres eventos de salud), `test_primer_valor_tras_reconectar_es_incierto`, `test_calidad_buena_incierta_por_rango_y_mala_por_tag`, `test_reconfigurar_en_marcha_y_deshabilitar` |
| Carga de miles de tags | `test_load.py`: 5.000 tags en 10 dispositivos a 1 s con el reloj real. p95 del ciclo de 32 ms (presupuesto: 200 ms), sin retrasos, 30.000 muestras guardadas en 6 s |
| API local y redacción de secretos | `test_api.py` (17 pruebas), incluida `test_secretos_solo_por_referencia_y_siempre_redactados` |
| Permisos negativos | `test_consulta_ve_pero_no_configura_y_queda_auditado`, `test_red_no_permitida_recibe_403_neutral`, CSRF y sesión en `test_sesion_login_me_logout` |
| Integridad de la base local | `test_auditoria_y_cola_son_inmutables` (disparadores, FK y driver no permitido) |
| Contrato | `test_contract.py`: `docs/openapi/hmi-lite-local-v1.json` coincide con la API real |
| Consola | `console/src/console.test.tsx` (6 pruebas) |

## 3. Decisiones e interpretaciones para revisar

- **El código no cambia.** El código de un dispositivo, tag o escenario no se edita, igual que en el MES. El código del tag es único en todo el nodo, no solo en su dispositivo.
- **Eventos sin valores.** Los eventos de la cola no llevan valores industriales: solo el tag, la calidad anterior y la nueva, y el motivo.
- **Eventos del dispositivo.** Una falla del dispositivo completo genera un evento del dispositivo, no uno por cada tag.
- **Consulta y vista previa.** Consulta también puede usar la vista previa del simulador, porque no guarda nada.
- **Toda la API detrás de la red permitida.** La lista de redes protege todo el servicio, no solo salud y métricas: la consola también exige una red permitida además de la sesión.
- **Usuarios por comando.** Los usuarios locales se gestionan por comando (`createuser`, `setpassword`). No hay pantalla de usuarios en este sprint.

## 4. Archivos

- Servicio: `hmi-lite/src/indugestor_hmi/`: `clock.py`, `config.py`, `domain.py`, `store.py`, `engine.py`, `runtime.py`, `metrics.py`, `security.py`, `services.py`, `api.py`, `errors.py`, `main.py`, `cli.py`, `seed.py` y `drivers/`.
- Consola: `hmi-lite/console/` (Vite, React, Tailwind). Usa una copia de los tokens de diseño del MES y los SVG del logo sin cambios.
- Despliegue: `hmi-lite/deploy/`. Contrato: `docs/openapi/hmi-lite-local-v1.json`, generado con `hmi-lite/scripts/export_openapi.py`.
- Documentación: `docs/ADR/0006-hmi-lite-almacenamiento-local.md`, `docs/HMI-LITE-API.md`, `hmi-lite/README.md`, y las decisiones en `docs/sprints/SPRINT-11.md`.
- CI: el job «HMI Lite» ahora también instala, prueba y compila la consola.

## 5. Integridad en la base local

En SQLite no hay migraciones de Django: el esquema se crea en el primer arranque con `CREATE … IF NOT EXISTS` y lleva una versión (`schema_version`).

**Restricciones**
- `CHECK` sobre tipos, intervalos, rangos, escala, banda muerta, JSON y roles.
- `UNIQUE` sin distinguir mayúsculas en los códigos y en el usuario.
- FK del tag a su dispositivo con `RESTRICT`.

**Disparadores**
- Muestras de solo inserción.
- Auditoría sin cambios ni borrado.
- Cola local sin borrado; el evento no cambia, solo su estado y sus reintentos.

**Transacciones**
- Cada caso de uso escribe el cambio, la auditoría y el evento `config.changed` en una sola transacción `BEGIN IMMEDIATE`.

## 6. Permisos

| Acción | Consulta | Ingeniería |
| --- | --- | --- |
| Ver salud, dispositivos, tags, valores, tendencias, cola, diagnóstico y auditoría | Sí | Sí |
| Vista previa del simulador | Sí | Sí |
| Crear, editar o eliminar dispositivos, tags y escenarios; habilitar y deshabilitar; probar la conexión; renombrar el nodo | No (403, auditado) | Sí |

Fuera de las redes permitidas, cualquier ruta responde 403 neutral.

## 7. Comandos y resultados

HMI Lite (Python 3.12, igual que la CI):

- `ruff check .` y `ruff format --check .`: sin observaciones.
- `pytest`: **51 pasaron**, incluida la carga de 5.000 tags.

Consola:

- `tsc` sin errores y `vite build` correcto.
- Vitest: **6 pasaron**.

Prueba manual en navegador real (Chrome):

- `seed-demo` creó el escenario DEMO, el dispositivo SIM-01 y 100 tags.
- Inicié sesión con un usuario local de prueba y recorrí las pantallas:
  - Salud: falla programada visible, dispositivo en reintento.
  - Valores: tendencia en vivo de TEMP-001.
  - Simulador: vista previa del seno.
  - Cola local: eventos pendientes.
- `/ready` respondió `ready` y `/metrics` expuso las métricas.

MES: este PR no cambia el backend ni el frontend del MES, así que no corrí su regresión completa en local. La CI la corre completa: backend, frontend, E2E y contenedores.

## 8. Riesgos y deuda

- **Volumen de muestras.** Con 5.000 tags que cambian cada segundo y banda muerta 0 se guardan 5.000 muestras por segundo: 7 días serían miles de millones de filas. Para instalaciones grandes hay que usar banda muerta o intervalos mayores, o agregar un límite por volumen (backlog).
- **Reintentos atados al intervalo.** Los reintentos de un dispositivo ocurren en los ciclos de sus grupos. Con intervalos largos (por ejemplo 1 h), el reintento espera al siguiente ciclo.
- **Un solo proceso.** La base local la usa un único proceso. Un segundo proceso sobre el mismo archivo no está soportado (ADR-0006).
- **Usuarios por comando.** No hay pantalla de gestión de usuarios locales; se gestionan por comando.
- **Fuera de alcance:** drivers reales (Sprint 12), diseñador HMI, alarmas y tendencias configurables (Sprint 13), escrituras y sincronización con el MES (Sprint 14).

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Fronteras.** HMI Lite es un proceso aparte, con su propia base. No importa nada de Django ni escribe en PostgreSQL. React del MES no lo toca. Django no lee equipos dentro de peticiones HTTP. Se cumplen las fronteras de `docs/ARCHITECTURE.md`.
- **Capas.** Dominio puro (`domain.py`), drivers detrás de un protocolo, motor de lectura independiente de la API, y casos de uso que validan, guardan, auditan y recargan en una transacción. La API es una capa delgada.
- **Determinismo.** El reloj es inyectable en todo el sistema (motor, simulador, sesiones), por eso las pruebas de planificador, fallas y espera creciente son exactas y repetibles.
- **Rendimiento.** La configuración vive en memoria, sin consultas por lectura (hay prueba). Las muestras se escriben por lotes fuera del bucle de eventos. Con 5.000 tags el p95 queda muy por debajo del presupuesto.
- **Seguridad.** Red permitida, sesión del lado del servidor con hash del token, CSRF, scrypt, bloqueo por intentos, secretos solo por referencia y redactados, auditoría inmutable, cabeceras de seguridad y CSP en la consola.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.

## 10. Guion de demostración

1. Instalar y crear el usuario de Ingeniería: `python -m indugestor_hmi createuser ingenieria --role engineering`. La contraseña se pide en consola.
2. Crear los datos de demostración: `python -m indugestor_hmi seed-demo`. Crea el escenario DEMO (semilla 42; el equipo falla 20 s cada 5 min), el dispositivo SIM-01 y 100 tags: temperatura, nivel, motor, peso y presión.
3. Arrancar el servicio (`python -m indugestor_hmi serve`) y abrir `http://127.0.0.1:8765`. La pantalla Salud muestra 100 tags activos y la latencia del ciclo.
4. En Valores, abrir la tendencia de un tag y ver los valores cambiar. Cuando llega la falla programada, los tags pasan a «Malo» y el dispositivo a «Reintentando». Al terminar la falla, el primer valor llega «Incierto» y luego «Bueno».
5. Detener el servicio y volver a arrancarlo. El nodo cuenta un arranque más, la configuración sigue ahí y los valores vuelven primero como «viejos» y enseguida como «buenos».
6. Con el MES apagado, el nodo sigue leyendo, y la Cola local muestra los eventos pendientes de sincronización.
