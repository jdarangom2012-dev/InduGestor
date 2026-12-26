# Sprint 13: entrega de Claude

HMI configurable, alarmas y tendencias en HMI Lite. La rama es `claude/sprint-13`, creada desde `main` (`38a64be`). Sigue `docs/sprints/SPRINT-13.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-26, y el nuevo [ADR-0008](../ADR/0008-hmi-lite-pantallas-y-alarmas.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Por la decisión 1, todo vive en el nodo HMI Lite y su consola. Nada se envía al MES (eso es el Sprint 14) y ningún widget escribe en equipos.
- Pruebas, CI y demostración usan el simulador y los servidores simulados en `127.0.0.1`. No me conecté a ningún equipo ni red de planta.
- El MES no cambia: ni el backend, ni el frontend, ni el logo, ni el login, ni el modelo de usuario, ni el Sprint 06, ni la bandeja de salida. Fuera de `hmi-lite/` solo cambia la documentación.
- Datos ficticios en pruebas, seeds y demostración. Las contraseñas de prueba se generan en cada ejecución.

## 1. Resumen funcional

**Pantallas versionadas** (`screens.py`, `hmi_services.py`)
- Layout JSON declarativo (`schema: 1`) sobre una cuadrícula de 24 columnas para 1366×768, hasta 60 filas y 200 widgets. Posición y tamaño en celdas; capa `z` de 0 a 99; los widgets pueden superponerse.
- 12 widgets: texto, valor, indicador, estado, barra, tanque, motor, bomba, válvula, imagen, tendencia y alarmas. Cada enlace acepta solo tipos compatibles (por ejemplo, el tanque acepta int o float; el motor, un bool «en marcha» y un bool opcional de falla; la tendencia, de 1 a 8 tags numéricos).
- Sin código: el servidor rechaza propiedades desconocidas (no hay `script`, `html`, `url` ni color libre). Los tonos son los del sistema de diseño y la imagen sale de una biblioteca fija de 12 pictogramas dibujados para el producto.
- Visibilidad solo por un tag sí/no (`{tag, equals}`).
- Flujo: borrador → publicar (la anterior queda retirada) → nuevo borrador desde la publicada → volver a una versión anterior, que publica una **copia** con número nuevo. Clonar, retirar y eliminar (solo si nunca se publicó).
- Un tag usado por una pantalla o una regla no se borra ni cambia de tipo (`409 tag_in_use`).

**Alarmas** (`alarms.py`)
- Reglas alta, baja y digital, con umbral, histéresis de salida, retardo de 0 a 3.600 s y severidad crítica, alta, media o baja (siempre con icono y texto).
- Se evalúan con cada lectura, solo para los tags con reglas. El retardo usa reloj monotónico y vence aunque no llegue otra lectura.
- Estados `active_unack`, `active_ack`, `returned_unack` y `normal`. Reconocer exige comentario y no borra la alarma; volver a normal es un evento aparte.
- Con calidad mala o vieja la regla no se evalúa (ni activa ni normaliza) y la consola muestra «Sin dato confiable».
- Eventos inmutables, guardados en lote con las muestras y purgados a los 90 días. Cambiar, deshabilitar o borrar una regla con alarma viva deja un evento `disabled`. Al reiniciar, cada regla retoma el estado de su último evento.
- Máximo 2.000 reglas por nodo.

**Tendencias** (`GET /trends`)
- Hasta 8 tags numéricos y hasta la retención del nodo (7 días). Cada tramo trae mínimo, máximo, promedio, último, cantidad y cuántas muestras malas; como máximo 1.000 tramos por tag. Incluye el último valor anterior al rango.

**Canal en vivo** (`GET /live`)
- Server-Sent Events con los valores de los tags de la pantalla y la foto de alarmas: primero todo, luego solo cambios cada segundo, con `retry: 3000`. La consola reconecta sola, muestra «Desconectado» y marca los valores como viejos.

**Rol Supervisor**
- Nuevo rol local: opera, reconoce alarmas y ve el historial. `GET /auth/me` agrega `can_acknowledge`.

**Consola**
- **Pantallas:** biblioteca y editor con barra de widgets, lienzo de cuadrícula (arrastrar con mouse o dedo; flechas para mover, Mayús + flechas para cambiar el tamaño, Supr para quitar), panel de propiedades armado desde el catálogo, buscador de tags que solo ofrece tipos compatibles, capas, vista previa con datos en vivo, validación con el widget marcado en rojo, versiones con publicar, descartar, retirar y volver.
- **Operación:** la pantalla publicada a pantalla completa, con aviso de alarmas y banner «Desconectado».
- **Alarmas:** activas (reconocer con comentario), historial con filtros y reglas.
- **Tendencias:** hasta 8 tags y rangos de 15 min a 7 días, con banda de mínimo y máximo.

**Demostración** (`seed-demo`): pantalla `PLANTA-01` publicada (tanque, mezclador, motor, bomba, válvula visible solo con el mezclador en marcha, valores, barra de peso, tendencia y lista de alarmas) y 4 reglas sobre los tags ficticios.

**Omitido (fuera de alcance):** escritura en equipos, envío al MES, notificaciones externas, expresiones de visibilidad, subida de imágenes.

## 2. Evidencia por prueba obligatoria

| Prueba obligatoria | Dónde |
| --- | --- |
| Validación JSON y compatibilidad widget-tag | `test_screens.py` (4 pruebas): los 12 widgets válidos; tipos incompatibles, tags inexistentes, `script`, color libre, URL de imagen, visibilidad no bool, mín ≥ máx; cuadrícula, tamaño mínimo, ids repetidos, capas y 201 widgets. `test_hmi_api.py::test_layout_invalido_no_se_guarda_y_validar_no_guarda` |
| Publicación y rollback | `test_flujo_borrador_publicar_editar_y_rollback` (el operador sigue viendo la publicada mientras se edita el borrador; rollback publica la copia 3 de la versión 1); `test_versiones_publicadas_son_inmutables_en_la_base` (triggers e índice único en SQLite) |
| Alarmas alta, baja, digital, retardo, histéresis y oscilación | `test_alarms.py` (6 pruebas): oscilación dentro de la histéresis sin eventos, retardo que se cae antes de cumplirse, vencimiento sin lectura nueva, reconocer y volver como eventos distintos, calidad mala sin evaluar, restauración del estado. API: `test_ciclo_de_alarma_con_reconocimiento`, `test_deshabilitar_regla_activa_deja_evento`, `test_estado_de_alarma_sobrevive_al_reinicio_y_purga_de_90_dias` |
| Streaming y reconexión del navegador | `test_canal_en_vivo_envia_valores_y_alarmas` (servidor: `retry`, valores y alarmas); `hmi.test.tsx`: al caer el canal aparece «Desconectado» y los valores pasan a «Viejo» |
| Tendencias con reducción | `test_tendencia_reduce_a_tramos_con_minimo_maximo_y_promedio`: 3.600 muestras en 2 h → tramos de 8 s (≤ 1.000), mín/máx/promedio correctos, resolución fija de 600 s, último valor previo al rango, tag no numérico, 9 tags y más de 7 días rechazados |
| Permisos negativos | `test_clonar_y_permisos_de_pantallas`: Consulta y Supervisor reciben 403 auditado (`role_viewer`, `role_supervisor`) al diseñar o publicar y solo ven publicadas; Consulta no reconoce (`test_ciclo_de_alarma_con_reconocimiento`); consola: Consulta no ve el botón Reconocer |
| Integridad de tags | `test_tag_en_uso_no_se_borra_ni_cambia_de_tipo`, `test_reglas_validan_tipo_de_tag` |
| Migración | `test_recovery.py::test_migra_una_base_del_sprint_11`: una base v1 pasa a v4, conserva usuarios y admite el rol Supervisor |
| Contrato | `test_contract.py`: `docs/openapi/hmi-lite-local-v1.json` coincide con la API |
| Responsive 1366×768, táctil y contraste | Capturas a 1366×768 (sección 7); controles de 44 px (`min-h-11`), arrastre con eventos de puntero (mouse y dedo) y alternativa por teclado; colores solo de los tokens del sistema de diseño ya revisados AA; estados siempre con icono y texto |
| Rendimiento | `test_load_drivers.py`: 5.000 tags y 2.000 reglas; ver sección 7 |

## 3. Decisiones e interpretaciones para revisar

- **Borrador siempre válido.** Guardar un borrador inválido se rechaza con los errores por ruta; la consola permite validar sin guardar.
- **Publicar revalida.** Si un tag cambió después de guardar el borrador, publicar responde 400 con el widget afectado. Una pantalla vacía no se publica.
- **Retirar.** Agregué «retirar la publicada» para que una pantalla publicada pueda dejar de verse sin borrar su historial.
- **Rollback con tags cambiados.** Si la versión vieja usa un tag que ya no existe o cambió de tipo, el rollback se rechaza.
- **Histéresis solo para salir.** Una alarma alta activa a `> umbral` y normaliza a `≤ umbral − histéresis` (baja, al revés).
- **Retardo solo para activar.** Volver a normal es inmediato, como en la mayoría de HMI.
- **Alarma digital** usa `true`/`false` como umbral y no admite histéresis.
- **Quién ve qué.** Supervisor y Consulta ven solo pantallas publicadas; el editor y el borrador son de Ingeniería.
- **Esquema y versión.** La base local pasa a la versión 4. La versión del producto queda en 0.3.0.

## 4. Archivos, migraciones, endpoints y configuración

- Nuevos módulos: `hmi-lite/src/indugestor_hmi/screens.py`, `alarms.py`, `hmi_services.py`, `hmi_api.py`.
- Cambios: `store.py` (esquema v4 y migración v3→v4), `engine.py` (gancho del evaluador), `runtime.py` (recarga, ciclo de retardo y purga de alarmas), `api.py` (dependencia de reconocimiento, `can_acknowledge`), `security.py` y `cli.py` (rol Supervisor), `services.py` (`tag_in_use`), `main.py`, `seed.py`.
- Consola: `console/src/api.ts`, `App.tsx`, nuevos `hmi/widgets.tsx`, `hmi/pictograms.tsx`, `hmi/live.ts`, `hmi/TagPicker.tsx`, `pages/Screens.tsx`, `pages/Operate.tsx`, `pages/Alarms.tsx`, `pages/Trends.tsx`.
- Pruebas: `test_screens.py`, `test_alarms.py`, `test_hmi_api.py`, `console/src/hmi.test.tsx`, y ajustes en `conftest.py`, `test_recovery.py` y `test_load_drivers.py`.
- Endpoints nuevos: `/widget-types`, `/screens` (CRUD, `validate`, `draft`, `draft/discard`, `publish`, `rollback`, `retire`, `clone`, `published`), `/alarms/rules`, `/alarms/active`, `/alarms/{id}/acknowledge`, `/alarms/events`, `/trends`, `/live`. Detalle en `docs/HMI-LITE-API.md`.
- Configuración: ninguna variable nueva. La retención de eventos de alarma es fija (90 días).
- Documentación: `docs/ADR/0008-hmi-lite-pantallas-y-alarmas.md`, `docs/HMI-LITE-API.md`, `hmi-lite/README.md`, decisiones en `docs/sprints/SPRINT-13.md` y el contrato OpenAPI.

## 5. Integridad y migración de la base local

- `hmi_screen` (código único sin distinguir mayúsculas) y `hmi_screen_version`: `UNIQUE(screen_id, number)`, índices parciales únicos para un borrador y una publicada por pantalla, `CHECK` de que una versión no borrador tiene fecha y autor de publicación, layout JSON objeto.
- Trigger `screen_version_immutable`: una versión publicada o retirada solo puede pasar de publicada a retirada, sin otro cambio. Trigger `screen_version_no_delete`: no se borra una versión no borrador mientras exista la pantalla.
- `alarm_rule`: FK `RESTRICT` al tag, tipos, severidades, retardo 0–3.600, histéresis ≥ 0, y para las digitales umbral `true`/`false` e histéresis 0.
- `alarm_event`: `CHECK` de que un reconocimiento tiene actor y comentario de 3 caracteres o más; trigger que impide modificarlo; se permite borrar solo para la purga.
- Migración v3→v4: reconstruye `local_user` para ampliar el `CHECK` de roles (FK desactivadas, copia, renombre, índice, `foreign_key_check`) y crea las tablas nuevas, en una transacción, al arrancar.

## 6. Permisos

| Acción | Consulta | Supervisor | Ingeniería |
| --- | --- | --- | --- |
| Operar pantallas publicadas, ver alarmas, historial, reglas y tendencias | Sí | Sí | Sí |
| Reconocer alarmas (con comentario) | No (403, auditado) | Sí, auditado | Sí, auditado |
| Diseñar, publicar, volver atrás, retirar, clonar y borrar pantallas | No (403, auditado) | No (403, auditado) | Sí, auditado |
| Crear, cambiar y borrar reglas de alarma | No (403, auditado) | No (403, auditado) | Sí, auditado |

## 7. Comandos y resultados

HMI Lite (Python 3.12, igual que la CI):

- `ruff check .` y `ruff format --check .`: sin observaciones.
- `pytest --ignore=tests/test_load_drivers.py`: **119 pasaron**; la prueba sostenida corre aparte, como en la CI. El contrato OpenAPI tiene 50 rutas.

Consola:

- `tsc` sin errores y `vite build` correcto.
- Vitest: **12 pasaron** (9 anteriores y 3 nuevas de HMI).

**Prueba sostenida** (5 servidores Modbus y 5 OPC UA simulados; 5.000 tags a 1 s; 2.000 reglas de alarma: 1.000 altas sobre Modbus y 1.000 bajas con retardo sobre OPC UA; cada segundo se arma lo que el canal en vivo envía a una pantalla de 100 widgets):

| Ejecución | Tags buenos | p95 del ciclo | CPU (de un núcleo) | Memoria | Retrasos | Alarmas activas / eventos | Pantalla de 100 widgets (p95) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 60 s, mi equipo | 5.000 | 94 ms | 26 % | 142 MB | 0 | 548 / 800 | 12 ms |
| 10 min, mi equipo | 5.000 | 140 ms | 38 % | 145 MB | 0 | 547 / 2.899 | 16 ms |
| Presupuesto | 5.000 | < 200 ms | < 50 % | < 300 MB | 0 | — | < 1 s |

En los 10 min el p95 de Modbus fue 157 ms y el de OPC UA 16 ms, con 12.340 peticiones Modbus y todas las reglas evaluables. Frente al Sprint 12 (125 ms y 34 % en 10 min, sin reglas), las 2.000 reglas suman unos 15 ms al p95 y 4 puntos de CPU.

**Demostración en navegador real** (Chrome a 1366×768, nodo con `seed-demo`):

- Operación mostró `PLANTA-01` con el tanque al 77 %, temperatura, presión, peso, motor y bomba con su estado, la tendencia de 3 temperaturas y la lista de alarmas. La válvula se ocultó mientras el mezclador estaba detenido.
- En el editor, se creó el borrador 2 desde la publicada, se eligió el tanque y se movió con la flecha derecha; el panel mostró sus enlaces y propiedades.
- Las reglas activaron alarmas reales del simulador (nivel bajo, temperatura alta, mezclador detenido). El usuario Supervisor reconoció con comentario; el historial muestra activación, reconocimiento con actor y comentario y vuelta a normal.
- **Versiones:** se cambió el título en un borrador y se publicó la versión 2; luego «Volver a esta» en la 1 publicó la copia 3 con el título original, y las versiones 1 y 2 quedaron retiradas. Operación mostró la versión 3.

MES: este PR no cambia el backend ni el frontend del MES. La CI corre su regresión completa.

## 8. Riesgos y deuda

- **Tendencias en rangos largos.** La consulta agrupa en SQL; con 7 días y 8 tags de cambio rápido recorre muchas muestras. Funciona por el índice `(tag_key, source_ts)`, pero conviene una tabla de resúmenes por minuto si los nodos guardan mucho más (backlog).
- **Valores en el canal en vivo.** Se envía el cambio de cada tag cada segundo; con 500 tags por pantalla es el límite que fijé. Más tags exigirían agrupar.
- **Pictogramas.** Son 12 dibujos simples propios; más símbolos (por ejemplo ISA-5.1) serían un trabajo de diseño aparte.
- **Contraste.** Usé solo tokens del sistema de diseño ya revisados; no corrí una auditoría automática de accesibilidad en el editor.
- **Siguiente paso:** Sprint 14, envío de valores, alarmas y eventos del nodo al MES por la cola local.

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Fronteras.** Todo vive en `hmi-lite/`; el MES no cambia. Ningún widget escribe en equipos y no hay campo para código.
- **Integridad.** Las reglas críticas están en SQLite además de la API: un borrador y una publicada por pantalla, versiones publicadas inmutables, eventos de alarma inmutables, comentario obligatorio al reconocer y tags en uso protegidos.
- **Rendimiento.** El evaluador solo trabaja para tags con reglas y escribe en el mismo lote que las muestras. Con 2.000 reglas la prueba sostenida queda dentro del presupuesto del Sprint 12.
- **Recuperación.** El estado de las alarmas se reconstruye de los eventos al reiniciar; el navegador reconecta solo y avisa que está desconectado.
- **Seguridad.** Permisos por rol con denegaciones auditadas; el layout se valida contra un catálogo cerrado.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.

## 10. Guion de demostración

1. Crear usuarios: `python -m indugestor_hmi createuser ingenieria --role engineering` y `createuser supervisor --role supervisor`.
2. `python -m indugestor_hmi seed-demo` y `python -m indugestor_hmi serve`.
3. **Diseñar.** En Pantallas, Nueva pantalla; agregar Tanque, Imagen (Mezclador) y Motor; enlazar el tanque a `NIVEL-001` y el motor a `MOTOR-001` (el buscador solo ofrece tipos compatibles). Probar un enlace incompatible con Validar: el widget queda marcado en rojo.
4. **Publicar y operar.** Publicar y abrir Operar: valores en vivo, estado del motor y alarmas.
5. **Alarmas.** Esperar a que `NIVEL-001` pase de 90 % o baje de 10 % (rampa de 5 min). Entrar como Supervisor, Reconocer con comentario; al normalizar, el historial muestra los tres eventos.
6. **Desconexión.** Detener el servicio: Operación muestra «Desconectado» y valores viejos; al arrancarlo vuelve sola.
7. **Versiones.** En Diseñar `PLANTA-01`, Crear borrador, cambiar una etiqueta y Publicar (versión 2). En Versiones, «Volver a esta» en la 1: se publica la copia 3 con la etiqueta original.
8. **Tendencias.** Elegir `TEMP-001`, `TEMP-002` y `TEMP-003` y el rango de 1 hora.
