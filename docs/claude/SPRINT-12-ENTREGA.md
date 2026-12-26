# Sprint 12: entrega de Claude

Drivers industriales Modbus TCP y OPC UA en HMI Lite. La rama es `claude/sprint-12`, creada desde `main` (`f642260`). Sigue `docs/sprints/SPRINT-12.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-26, y el nuevo [ADR-0007](../ADR/0007-hmi-lite-contrato-de-drivers.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Por la decisión 1, este sprint agrega drivers reales solo dentro de `hmi-lite/`, **de solo lectura**: no existe ninguna función de escritura en equipos.
- Pruebas, CI y demostración usan servidores simulados que corren en el propio equipo (`127.0.0.1`). No me conecté a ningún equipo productivo ni a ninguna red de planta.
- IP, puerto, endpoint, direcciones y NodeId viven solo en la base local del nodo, nunca en el MES. Contraseñas, certificados y claves solo se aceptan como `env:NOMBRE` y siempre se muestran como `***`.
- El MES no cambia: ni el backend, ni el frontend, ni el logo, ni el login, ni el modelo de usuario, ni el Sprint 06, ni la bandeja de salida. Fuera de `hmi-lite/` solo cambia la documentación.
- Datos ficticios en pruebas, seeds y demostración. Las contraseñas de prueba se generan en cada ejecución.

## 1. Resumen funcional

**Contrato común de drivers** (`drivers/base.py`, `drivers/__init__.py`)
- `connect`, `disconnect`, `read_batch`, `health` y `test`, más una ficha (`DriverInfo`) con versión, librería, capacidades, tipos, campos del perfil, contra qué se probó y límites.
- Un registro `PLUGINS` asocia a cada driver su ficha, sus validadores y su constructor. Agregar un protocolo no toca el motor, la base ni la API.
- El simulador del Sprint 11 se adaptó al mismo contrato.

**Modbus TCP** (`drivers/modbus.py`, pymodbus 3.17)
- Direcciones `área:posición[:tipo[:registros]][:orden]`: áreas `co`, `di`, `ir`, `hr`; tipos `bool`, `int16`, `uint16`, `int32`, `uint32`, `float32`, `float64` y `string:N`.
- Orden de bytes y de palabras por dispositivo, con anulación por tag (`ABCD`, `BADC`, `CDAB`, `DCBA`).
- Planificador de bloques: une direcciones cercanas en una sola petición, hasta 125 registros o 2.000 bits, con un hueco máximo configurable (10 por defecto). El plan se calcula una vez por conjunto de tags.
- Una excepción Modbus o una dirección fuera del mapa marca solo esos tags; un timeout o una conexión perdida pasan al dispositivo a reintento.

**OPC UA** (`drivers/opcua.py`, asyncua 3.0)
- Seguridad None, Sign o SignAndEncrypt con Basic256Sha256, Aes128_Sha256_RsaOaep y Aes256_Sha256_RsaPss. Acceso anónimo o usuario con contraseña por `env:NOMBRE`.
- El certificado del servidor se acepta una vez: la prueba de conexión muestra su huella SHA-256, Ingeniería la acepta y queda guardada. Si el servidor presenta otro certificado, la conexión se bloquea.
- Suscripción por defecto, con una lectura directa inicial; lectura periódica como opción. Los nodos que fallan no se suscriben y se reintentan cada 30 s.
- NodeId con índice (`ns=2;s=…`) o con URI del espacio de nombres (`nsu=urn:…;s=…`), que se resuelve al conectar.
- Exploración de un nivel por vez, hasta 500 nodos y 10 s, con tipo sugerido para cada variable.

**Motor de lectura** (`engine.py`)
- Reintento con espera de 1 a 60 s y ±20 % de variación aleatoria.
- Por dispositivo guarda los últimos 50 eventos (conectó, reconectó, falló) y 200 latencias para el diagnóstico.

**API local** (`api.py`, `services.py`)
- Nuevas rutas: `GET /drivers`, `GET /drivers/{id}`, `POST /devices/test-connection`, `POST /devices/{id}/browse`, `POST /devices/{id}/trust-certificate`, `GET /devices/{id}/diagnostics`, `POST /tags/validate-address` y `POST /tags/import`.
- La importación acepta CSV o JSON de hasta 1.000 filas. Primero valida sin guardar y reporta errores por fila, códigos existentes y repetidos; luego importa todo o nada en una transacción.
- Consulta ve dispositivos, diagnóstico y auditoría con `host`, `endpoint` y `username` ocultos.

**Consola**
- Asistente de dispositivo: elegir protocolo, campos según la ficha del driver, **Probar conexión** y aceptar el certificado OPC UA.
- Lista de dispositivos con protocolo y equipo, y filtro por protocolo.
- Exploración OPC UA con ruta de navegación, selección de variables y creación de tags.
- Pantalla **Importar tags**: archivo o texto, ejemplo por protocolo, **Validar** con errores por fila e **Importar**.
- Diagnóstico por dispositivo: estado, latencia p50 y p95, peticiones, plan de lectura, calidades, reconexiones y eventos.
- Pantalla **Compatibilidad** con la matriz de capacidades y lo probado.
- La ayuda de direcciones del tag cambia según el protocolo del dispositivo.

**Servidores simulados** (`simservers.py`, `python -m indugestor_hmi sim-servers`)
- Modbus TCP propio (funciones 1 a 4) con un mapa fijo de todos los tipos y órdenes, un registro dinámico y opciones para demorar o corromper respuestas.
- OPC UA con asyncua: variables de todos los tipos, una carpeta de carga opcional, certificado y usuarios opcionales.
- `seed-demo --drivers` crea PLC-SIM (Modbus, 7 tags) y OPC-SIM (OPC UA, 5 tags).

**Omitido a propósito:** escritura en equipos, Profinet, EtherNet/IP, drivers propietarios y certificación de modelos físicos (fuera de alcance).

## 2. Evidencia por prueba obligatoria

| Prueba obligatoria | Dónde |
| --- | --- |
| Servidores simulados Modbus y OPC UA | `simservers.py`; las pruebas los levantan en un puerto libre (`tests/simthread.py`) |
| Tipos bool, enteros, flotantes, cadenas y orden de bytes | `test_modbus.py::test_lee_todos_los_tipos`, `test_decodifica_float_en_los_cuatro_ordenes` (4 casos), `test_orden_equivocado_da_otro_valor_y_nan_es_invalido`; `test_opcua.py::test_lee_tipos_calidad_y_espacio_de_nombres` (suscripción y lectura periódica) |
| Lecturas agrupadas y reducción de solicitudes | `test_lecturas_agrupadas_reducen_peticiones`: 500 registros en **4 peticiones** en lugar de 500; `test_agrupa_contiguas_respeta_hueco_y_limite`, `test_bits_hasta_2000_por_peticion` |
| Desconexión, timeout, datos inválidos y reconexión | `test_equipo_apagado_timeout_y_respuesta_invalida`, `test_direccion_fuera_del_mapa_da_error_por_tag_sin_tumbar_el_resto`, `test_reconecta_cuando_el_servidor_vuelve`; `test_opcua.py::test_servidor_apagado_y_reconexion` |
| Aislamiento de dispositivo fallido | `test_drivers_engine.py::test_un_equipo_caido_no_detiene_al_otro_y_luego_reconecta` (Modbus caído, OPC UA sigue bueno, luego reconecta) y la demostración en navegador |
| Espera creciente con variación | `test_espera_creciente_con_variacion_aleatoria`: 1, 2, 4, 8, 16, 32, 60, 60 s dentro de ±20 % |
| Prueba sostenida y presupuesto | `test_load_drivers.py`: 5.000 tags (2.500 Modbus y 2.500 OPC UA) a 1 s; ver sección 7 |
| Seguridad OPC UA | `test_usuario_y_contrasena_por_referencia`, `test_seguridad_certificado_aceptado_una_vez` (sin aceptar se bloquea, aceptado conecta con SignAndEncrypt, certificado cambiado se bloquea) |
| API, permisos negativos y redacción | `test_api_drivers.py` (9 pruebas): Consulta recibe 403 auditado al probar, explorar, aceptar certificado o importar, y no ve IP, endpoint ni usuario |
| Importación todo o nada | `test_importar_valida_primero_y_luego_todo_o_nada`, `test_importar_opcua_en_csv_con_punto_y_coma_y_coma` |
| Migración de la base local | `test_recovery.py::test_migra_una_base_del_sprint_11`: una base v1 pasa a v3 sin perder dispositivos, tags ni muestras |
| Contrato | `test_contract.py`: `docs/openapi/hmi-lite-local-v1.json` coincide con la API (32 rutas) |
| Consola | `console.test.tsx` (9 pruebas): asistente Modbus con prueba de conexión, errores de importación por fila y matriz de compatibilidad |

## 3. Decisiones e interpretaciones para revisar

- **Errores por tag frente a errores del equipo.** Una excepción Modbus, un NodeId desconocido o un tipo que no coincide marcan solo ese tag como «Malo». Timeout, conexión perdida o certificado rechazado pasan el dispositivo completo a reintento.
- **Tipos del tag.** El MES y HMI Lite siguen con cuatro tipos de tag (bool, int, float, string). El tipo Modbus va en la dirección; la API rechaza combinaciones que no encajan (por ejemplo `bool` en un holding register).
- **Fechas y arreglos OPC UA** se rechazan con «el tipo del dato no coincide con el tag» porque no hay tipo de tag para ellos.
- **CSV.** El separador sale del encabezado (`;` o `,`). Con `;`, una dirección OPC UA va entre comillas porque lleva `;`.
- **Tags de solo lectura.** Los drivers reales rechazan `read_write`, aunque el acceso exista en el modelo del Sprint 11 para el simulador.
- **Prueba de conexión de un equipo guardado** usa los secretos guardados (referencias `env:`), así que no hace falta volver a escribirlos.
- **Versión.** HMI Lite pasa a la 0.3.0 y el esquema de su base a la versión 3.

## 4. Archivos

- Drivers: `hmi-lite/src/indugestor_hmi/drivers/base.py`, `modbus.py`, `opcua.py`, y cambios en `simulator.py` y `__init__.py`.
- Servicio: `engine.py`, `store.py` (migraciones v1 a v2 y v2 a v3), `services.py`, `api.py`, `cli.py`, `seed.py`, `domain.py` y el nuevo `simservers.py`.
- Consola: `console/src/api.ts`, `App.tsx`, `pages/Devices.tsx`, `pages/Diagnostics.tsx`, `pages/Tags.tsx` y las nuevas `pages/Import.tsx` y `pages/Compatibility.tsx`.
- Pruebas: `test_modbus.py`, `test_opcua.py`, `test_api_drivers.py`, `test_drivers_engine.py`, `test_load_drivers.py`, `simthread.py`, y ajustes en `test_engine.py`, `test_simulator.py` y `test_recovery.py`.
- Dependencias: `pymodbus>=3.17,<4` y `asyncua>=3.0,<4`; `psutil` solo para pruebas.
- Documentación: `docs/ADR/0007-hmi-lite-contrato-de-drivers.md`, `docs/HMI-LITE-COMPATIBILIDAD.md`, `docs/HMI-LITE-API.md`, `hmi-lite/README.md`, las decisiones en `docs/sprints/SPRINT-12.md` y el contrato `docs/openapi/hmi-lite-local-v1.json`.

## 5. Integridad y migración de la base local

- La restricción `CHECK` de `device.driver` ahora admite `simulator`, `modbus_tcp` y `opcua`.
- SQLite no permite cambiar un `CHECK`, así que la migración v1 a v2 reconstruye la tabla de dispositivos: desactiva las FK, copia las filas, renombra, recrea el índice del código, corre `foreign_key_check` y sube `schema_version` a 2, todo en una transacción. Las tablas de tags, muestras, cola y auditoría no se tocan.
- La importación escribe los tags, la auditoría `tag.imported` y el evento `config.changed` en una sola transacción.
- **v2 a v3:** las muestras se indexan por una clave entera del tag (`sample_key`, que nunca se reutiliza aunque se borre el tag) en lugar del UUID en texto. Como `tag_sample` es de solo inserción, la tabla se reconstruye con sus filas, sus `id` y su disparador. La base usa además 32 MB de caché. Sin esto, guardar 5.000 muestras por segundo pasaba de 13 % a 38 % de un núcleo a medida que crecía la tabla (medido aparte); con el cambio se estabiliza cerca de 20 %.
- `test_migra_una_base_del_sprint_11` parte de una base v1 con muestras y comprueba dispositivos, tags, muestras, claves, el disparador de solo inserción y el índice nuevo.
- Las reglas de dirección se validan en la API; la base garantiza el driver, los códigos únicos y las FK.

## 6. Permisos

| Acción | Consulta | Ingeniería |
| --- | --- | --- |
| Ver dispositivos, diagnóstico por equipo, drivers y compatibilidad | Sí, con IP, endpoint y usuario ocultos | Sí |
| Probar conexión, explorar nodos, aceptar certificado, validar direcciones e importar tags | No (403, auditado) | Sí, auditado |

Consulta cubre Operación y Soporte (decisión 9).

## 7. Comandos y resultados

HMI Lite (Python 3.12, igual que la CI):

- `ruff check .` y `ruff format --check .`: sin observaciones.
- `pytest`: **98 pasaron**. En la CI la prueba sostenida corre en un proceso aparte, porque mide la memoria del proceso y las demás pruebas la inflaban (319 MB en la primera corrida de GitHub frente a 136 MB sola).

Consola:

- `tsc` sin errores y `vite build` correcto.
- Vitest: **9 pasaron**.

**Prueba sostenida** (5 servidores Modbus y 5 OPC UA simulados en procesos aparte; 10 dispositivos de 500 tags a 1 s):

| Ejecución | Tags buenos | p95 del ciclo | p50 Modbus / OPC UA | CPU (de un núcleo) | Memoria | Retrasos |
| --- | --- | --- | --- | --- | --- | --- |
| 60 s, mi equipo | 5.000 | 109 ms | 62 / 15 ms | 20 % | 136 MB | 0 |
| 60 s, CI de GitHub | 5.000 | 38 ms | 32 / 4 ms | 11 % | ver nota | 0 |
| 10 min, mi equipo | 5.000 | 125 ms | 78 / 15 ms | 34 % | 138 MB | 0 |
| Presupuesto | 5.000 | < 200 ms | — | < 50 % | < 300 MB | 0 |

Todas con la versión final (clave entera y 32 MB de caché). En los 10 min se leyeron 6.030 ciclos y se hicieron 12.220 peticiones Modbus (unas 4 por equipo y segundo para 500 tags). Todos los tags terminaron en «Bueno».

Cómo llegué ahí:
- El primer intento de 60 s dio p95 de 187 ms y 47 % de CPU. Lo bajé a 156 ms y 43 % con fechas memorizadas, una ruta rápida para valores simples, claves `NodeId` en lugar de texto y servidores simulados en procesos separados.
- La primera prueba de 10 min **falló**: p95 de 219 ms y 66 % de CPU. El costo de guardar muestras crecía con la tabla porque el índice por UUID en texto ya no cabía en la caché. Con la clave entera y 32 MB de caché (migración v3, sección 5) la prueba de 10 min pasó.
- Nota de memoria: la primera corrida en GitHub midió 319 MB porque la prueba compartía proceso con las otras 97 y sumaba su memoria. Ahora corre sola en la CI y pasa.
- Una corrida local de 10 min se invalidó porque el equipo entró en suspensión (9.731 retrasos con el reloj detenido); la repetí con el equipo despierto.

**Demostración en navegador real** (Chrome, servidores simulados en `127.0.0.1`):

- PLC-SIM leyó sus 7 tags en «Bueno»: entero, texto `LOTE-01`, bobina, pi en float64, el registro dinámico y la misma temperatura de 21,5 °C con orden `ABCD` y con `CDAB`.
- OPC-SIM conectó por suscripción; la exploración mostró Linea1 con sus 7 variables y tipos.
- El asistente probó una conexión Modbus nueva antes de guardarla.
- La importación de 3 filas marcó 2 errores (bool en un holding register y un código existente) y no importó nada.
- Al apagar solo el servidor OPC UA, OPC-SIM pasó a «Reintentando» con esperas de 1, 2,3, 3,4, 6,8 y 16,6 s, mientras PLC-SIM siguió «Conectado».

MES: este PR no cambia el backend ni el frontend del MES. La CI corre su regresión completa.

## 8. Riesgos y deuda

- **Margen de la prueba de carga.** El p95 queda en 125 ms en 10 min (presupuesto 200 ms) y el de Modbus solo en 156 ms. En GitHub la prueba de 60 s dio 38 ms. Si la CI falla por rendimiento lo investigo sin cambiar el presupuesto aprobado.
- **Un solo bucle de eventos.** Modbus y OPC UA comparten el bucle: la decodificación de OPC UA sube la latencia de Modbus (p50 Modbus 63 ms frente a 15 ms de OPC UA). Para más de 5.000 tags convendrá un proceso por protocolo (backlog).
- **Sin certificación física.** La matriz declara solo servidores simulados. Certificar un PLC exige una prueba en planta.
- **LGPL de asyncua.** Se usa sin modificar y como dependencia reemplazable. Un cambio de licencia exigiría revisar el ADR-0007.
- **Volumen de muestras.** La prueba guarda 5.000 muestras por segundo (todo cambia cada segundo). Con la caché de 32 MB el proceso usa unos 140 MB en 60 s. Un nodo más grande necesitará banda muerta o un límite por volumen (ya en backlog desde el Sprint 11).
- **Modbus sin seguridad.** El protocolo no cifra ni autentica: la red del nodo debe estar aislada del resto (lo recomienda la matriz).
- **Siguiente paso:** Sprint 13 (diseñador HMI, alarmas y tendencias configurables) sobre este contrato de drivers.

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Extensibilidad.** El motor solo conoce el contrato `PlcDriver` y llama a `read_batch` una vez por grupo. Modbus y OPC UA se agregaron sin cambiar la planificación, la calidad, la cola ni la API de valores. La consola arma el asistente con la ficha del driver.
- **Fronteras.** Todo vive en `hmi-lite/`. El MES no guarda ni ve direcciones, IP, endpoints ni secretos. Ningún driver tiene escritura.
- **Fallas.** Las fallas por tag y por equipo están separadas. Un equipo caído no bloquea a los demás (prueba y demostración). Las esperas tienen variación para que varios nodos no reintenten a la vez.
- **Seguridad.** Secretos por referencia y redactados, confianza explícita en el certificado del servidor con bloqueo si cambia, diagnóstico redactado para Consulta y auditoría de prueba, exploración, aceptación e importación.
- **Rendimiento.** Dentro del presupuesto con margen en local. El riesgo del bucle compartido queda medido y documentado.
- **Migración.** Una base del Sprint 11 se actualiza sola al arrancar (v1 a v2 a v3) y hay prueba.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.

## 10. Guion de demostración

1. Instalar dependencias y crear el usuario: `python -m indugestor_hmi createuser ingenieria --role engineering`.
2. Levantar los servidores simulados: `python -m indugestor_hmi sim-servers` (Modbus en `127.0.0.1:5020`, OPC UA en `opc.tcp://127.0.0.1:4840/indugestor/sim`).
3. Crear los datos: `python -m indugestor_hmi seed-demo --drivers` y arrancar `python -m indugestor_hmi serve`.
4. **Leer de ambos simuladores.** En Valores, filtrar PLC-SIM y OPC-SIM: todos los tags en «Bueno».
5. **Orden de bytes.** PLC-TEMP (`hr:4:float32`) y PLC-TEMP-CDAB (`hr:6:float32:CDAB`) muestran 21,5 °C. Editar PLC-TEMP-CDAB y quitar `:CDAB`: el valor deja de tener sentido. Escribir `hr:6:float32:XYZ` o `hr:1:bool`: la API lo rechaza con el motivo.
6. **Explorar OPC UA.** En Dispositivos, Explorar OPC-SIM, abrir Linea1, elegir variables, Validar y Crear tags.
7. **Importar.** En Importar tags, elegir PLC-SIM, usar el ejemplo, agregar una fila con error y Validar: se ve el error por fila y no se importa nada. Corregir, Validar e Importar.
8. **Aislamiento.** Detener `sim-servers` y arrancar solo Modbus (`sim-servers --only modbus`). En Diagnóstico, OPC-SIM pasa a «Reintentando» con esperas crecientes y PLC-SIM sigue «Conectado». Al volver el servidor OPC UA, reconecta.
9. **Compatibilidad.** Abrir Compatibilidad: capacidades por protocolo, lo probado y escritura deshabilitada.
