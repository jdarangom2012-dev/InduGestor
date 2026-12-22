# Sprint 04: entrega de Claude

Recursos, equipos y configuración industrial. Rama `claude/sprint-04-recursos-1797723405`, creada desde `main` (`e60dcd7`, sprints 00 a 03 aceptados).

**Declaraciones.**

- El PR no se fusionó; espera la revisión arquitectónica.
- No cambian el logo, el login, el modelo de usuario ni la arquitectura.
- No se modificó HMI Lite.
- No se implementaron PLC, direcciones, polling, valores actuales ni escrituras.
- Los permisos usan `RoleAssignment` y el alcance del Sprint 02; las unidades son las del Sprint 03.
- El estado de los seis jobs de CI se consulta en las verificaciones del PR (sección 18).
- No quedan preguntas abiertas; las decisiones están en la sección 3.

## 1. Resumen funcional y resultado

- **Tipos de equipo** por empresa, con definiciones de capacidad (tipo de dato, dimensión, límites y obligatoriedad).
- **Equipos** por planta, ubicados en área y línea, en un árbol de hasta 10 niveles, con ficha, capacidades, dispositivos, señales e historial.
- **Nodos edge y dispositivos lógicos**: describen lo previsto, sin dirección de red ni credenciales. La referencia de perfil se guarda y nunca se devuelve completa.
- **Señales lógicas** con propósito, tipo de dato y unidad, y mapeos de valores a 7 estados normalizados.
- **Configuración de planta**: un borrador con revisión, validación con errores y advertencias, publicación de versiones inmutables con SHA-256, y comparación entre versiones.
- **Diagnóstico estático** del borrador, sin datos en vivo.
- **Diez secciones de React** en Recursos industriales, según las capacidades del usuario.

Los 20 pasos de la demostración pasan en un navegador real (sección 16).

## 2. Evidencia por historia y criterio

| Criterio (SPRINT-04) | Evidencia |
| --- | --- |
| Tipos y capacidades con dimensión, límites y tipo de dato | `test_assets_api.py` (tipos y definiciones), `test_assets_integrity.py` (valores rechazados por SQL directo) |
| Equipos con ubicación coherente | `test_line_belongs_to_the_selected_area`, `test_equipment_crud_and_location` |
| Árbol sin ciclos ni exceso de profundidad | `test_cycles_and_depth`, `test_concurrent_moves_cannot_form_a_cycle` (hilos), `test_hierarchy` (409) y E2E |
| Estados administrativos y retiro definitivo | `test_transitions`, `test_retired_is_final`, `test_node_lifecycle` |
| Retiro de un borrador | `test_draft_can_be_retired_with_reason` (API), `test_service_requires_the_reason_to_retire_a_draft`, `test_draft_can_be_retired_and_is_final` (PostgreSQL), `test_who_can_retire_a_draft` (7 roles), `test_draft_of_another_plant_is_not_found` y E2E |
| Velocidad de rotación | `test_migrations_rotational_speed.py` (actualización, repetición, conflicto y reversión), `test_rotational_speed_capability`, `test_rotational_speed_is_enforced` y conversiones en `test_catalog_data.py` |
| Administración de tipos de equipo | `test_assets_type_delete.py` (14 pruebas: borrado atómico, rollback, referencias, permisos, auditoría, PostgreSQL y concurrencia), 5 pruebas en `assets.test.tsx` y 2 E2E |
| Referencia de perfil redactada | `test_device_profile_is_never_returned`, `test_sensitive_content_never_reaches_a_snapshot` y E2E |
| Sin red, direcciones ni valores | `test_validate_config_never_opens_a_socket`, `test_assets_code_has_no_network_or_dynamic_imports`, `test_unknown_and_sensitive_fields_are_rejected` |
| Asociaciones, señales y mapeos | `test_assets_devices_signals.py`, `test_primary_association_and_signals`, `test_signal_rules_and_mappings` |
| Validación, snapshot, hash y versiones | `test_assets_configuration.py` (13 pruebas), incluida la publicación concurrente y la edición durante una publicación |
| Permisos y aislamiento | `test_role_matrix`, `test_isolation_between_plants_and_companies`, `test_denied_writes_are_audited` |
| Referencias ajenas 400 neutral; recursos directos 404 | `test_foreign_references_are_neutral`, `test_isolation_between_plants_and_companies` y E2E |
| Auditoría con actor, empresa, planta, cambios y correlación | `test_events_have_scope_actor_and_correlation` y E2E |
| OpenAPI igual a la implementación | `test_openapi.py` |
| Migración en base vacía y desde el Sprint 03 | Suite completa con `--create-db`; `test_upgrade_from_sprint03_and_reversal` |
| Sin consultas por elemento | `test_validation_uses_a_constant_number_of_queries`, `test_assets_volume.py` (sección 14) |
| Pantallas, teclado y filtros en la URL | `assets.test.tsx` (19 pruebas) y `e2e/assets.spec.ts` |

## 3. Decisiones y desviaciones

### Segunda revisión arquitectónica (2026-12-20)

Sin bloqueantes; aprobada con dos cambios, que ya están aplicados:

1. **Velocidad de rotación.** El catálogo tiene la dimensión `rotational_speed`, con `rpm` como unidad base y `rps`. La conversión es exacta: 1 rps = 60 rpm. La migración `catalog.0005_rotational_speed` es idempotente. Se detiene si ya existe una unidad `rpm` o `rps` con otra dimensión o conversión, y su reversión se detiene si hay registros que la usan. El seed y el E2E usan esta dimensión.
2. **Retiro de borradores.** Un equipo puede pasar de `draft` a `retired` con un motivo de al menos 10 caracteres, que exigen la API y el servicio. Queda auditado y `retired` sigue siendo final. Un borrador con hijos sin retirar no se retira.

**Error corregido durante estos cambios.** Los límites de una capacidad se comparaban con el número escrito, sin convertir la unidad, aunque este informe decía lo contrario. Con un máximo de 3.000 rpm se aceptaban 50,01 rps, que son 3.000,6 rpm. Ahora los límites se expresan en la unidad base y el valor se convierte antes de comparar, en el servicio y en PostgreSQL (`assets.0004_limits_in_base_unit`). La pantalla indica en qué unidad están los límites.

Las otras 9 decisiones se mantienen como estaban:

1. Los tipos de equipo los administra quien tiene alcance de empresa, no el ingeniero de planta.
2. El SHA-256 excluye `version` y `generated_at`.
3. «Nodo activo» equivale a `installed`. Nodos: previsto, instalado y suspendido. Dispositivos: borrador, activo y suspendido. El retiro es definitivo.
4. Un padre retirado no acepta hijos, un equipo con hijos sin retirar no se retira, y activar un hijo exige que el padre esté activo o fuera de servicio.
5. El tipo de un equipo solo cambia en borrador y sin valores de capacidad.
6. Una línea con equipos no cambia de área (409).
7. La unicidad de asociaciones y mapeos aplica solo entre registros activos.
8. `dimensionless_reason` justifica una medición sin unidad.
9. Nadie lee la referencia de perfil completa; solo se reemplaza.

### Administración completa de tipos de equipo (2026-12-20)

Solicitada por Juan después de la segunda revisión. Juan ajustó después la regla de las capacidades y confirmó las otras dos.

- **Acciones.** Quien tiene alcance de empresa ve Modificar, Desactivar o Reactivar y Eliminar. La planta solo consulta: no ve las acciones y un aviso indica que la administración es corporativa. La API responde 403 y lo audita.
- **Modificar** reúne nombre, descripción y capacidades. «Ver» ahora es solo de consulta. El código sigue sin cambiar, y una capacidad con valores no cambia de tipo de dato ni de dimensión.
- **Eliminar** borra físicamente, con confirmación y auditoría. Solo se permite si el tipo nunca se usó. Sus capacidades se borran con él, en la misma transacción: se elimina todo o nada.
- **Auditoría del borrado.** Un evento por capacidad (`assets.type_capability_deleted`) y uno por el tipo (`assets.equipment_type_deleted`), con los datos que tenían y la misma correlación. Si el borrado falla, los eventos también se revierten.
- **Con referencias** responde 409 `has_dependents`. El mensaje dice qué lo impide, por ejemplo «1 equipo, 2 valores de capacidad y 1 versión publicada», y la pantalla ofrece Desactivar. Si tiene equipos activos, tampoco se desactiva: se mantiene la regla `type_has_active_equipment`.
- **Sin cascada.** Las llaves foráneas son `PROTECT`, y las capacidades se borran de forma explícita antes que el tipo. Dos disparadores impiden el borrado por SQL: `assets.0005_type_delete_guard`, si el tipo tiene equipos, capacidades o versiones publicadas, y `assets.0006_capability_delete_guard`, si la capacidad tiene valores o su tipo tiene equipos o versiones publicadas. Un bloqueo del tipo serializa el borrado con la asignación a equipos y con la creación de capacidades.

**Cómo se interpretó «referencias históricas»:**

1. Cuenta que un equipo haya tenido el tipo alguna vez, aunque después cambiara a otro; eso se busca en la auditoría de equipos. Esta parte la comprueba solo la API, no los disparadores.
2. Los eventos del propio tipo (creado, modificado, desactivado) no cuentan, porque siempre existen. Se conservan después del borrado.
3. Definir capacidades, activas o inactivas, no es usar el tipo. Impiden el borrado sus valores en equipos y las referencias del tipo. No hay una operación para borrar una sola capacidad: se desactiva.

**Ajuste en un componente compartido.** `Modal.tsx` heredaba de la fila de la tabla el «sin salto de línea», y los mensajes largos salían cortados. Ahora todos los diálogos ajustan el texto.

### Reglas aplicadas

1. **Serialización por planta.** Toda escritura bloquea la fila `PlantConfiguration` de la planta, aumenta `draft_revision` y marca el borrador como modificado. Así una edición simultánea con una publicación no se pierde.
2. **Cambios externos.** Modificar un área, una línea, una unidad o un tipo en uso marca como modificados los borradores de las plantas afectadas.
3. **Planta o ancestro inactivo.** Ninguna escritura se acepta (409 `inactive_plant`).
4. **Campos y parámetros desconocidos** responden 400. Por eso un cuerpo con `plc_address` o `node_id` se rechaza en lugar de ignorarse.
5. **Filtro de contenido sensible.** Los textos libres rechazan IP, URL, NodeId, credenciales, PEM y HTML. El snapshot se inspecciona otra vez antes de publicar.
6. **Ruta adicional.** `GET /assets/state-definitions/` lista los 7 estados que necesita el formulario de mapeos.
7. **Rol de ingeniería.** También recibe la consulta de organización y `catalog.view_catalog`, porque necesita ver áreas, líneas y unidades.
8. **Filtro por planta ajena.** Una lista filtrada por una planta fuera del alcance devuelve 0 resultados; las rutas directas responden 404.
9. **Dispositivo suspendido.** No exige un nodo instalado. Los borradores no bloquean la publicación ni entran en el snapshot.
10. **Interfaz.** Publicar se habilita solo con una validación sin errores de la misma revisión del borrador. El servidor vuelve a validar siempre.
11. **Planta activa.** Elegir otra planta en estas pantallas cambia también la planta activa del menú, para que no muestren dos distintas.
12. **Usuario `ingenieria.a`.** El seed lo crea como Operario de la Planta Norte. Un administrador corporativo no ve usuarios sin asignaciones, así que sin ese rol no podría asignarle el de ingeniería en el paso 1.

**Desviación:** en el paso 3, los tipos los crea el administrador corporativo, no el ingeniero (decisión 1).

## 4. Archivos y módulos

- **Backend, aplicación nueva `backend/apps/assets/`:**
  - Reglas: `models.py`, `validators.py`, `access.py`, `services.py`, `configuration.py`, `integration.py`, `audit.py`.
  - API: `serializers.py`, `views.py`, `urls.py`. Administración de solo lectura: `admin.py`.
  - Comandos: `seed_assets_roles` y `seed_assets_demo`.
- **Backend modificado:**
  - `config/settings.py` y `config/urls.py`: registro de la aplicación y sus rutas.
  - `apps/security/authz.py` y `apps/accounts/serializers.py`: permisos y capacidades de recursos.
  - `apps/audit/`: 33 acciones nuevas y redacción.
  - `apps/organization/`: llave línea y área, y 409 al mover una línea con equipos.
  - `apps/catalog/`: unidades en uso por recursos y migración de velocidad de rotación.
  - `apps/common/errors.py`: traducción de restricciones de PostgreSQL.
- **Pruebas del backend:** `assets_support.py`, ocho archivos `test_assets_*.py`, `test_migrations_sprint04.py` y `test_migrations_rotational_speed.py`.
- **Frontend:**
  - Nuevos: `src/api/assets.ts`, `src/pages/assets/` y `e2e/assets.spec.ts`.
  - Modificados: `router.ts`, `App.tsx`, `Sidebar.tsx`, `AuthProvider.tsx`, `api/security.ts`, `components/Modal.tsx` y `pages/security/common.tsx`.
- **CI y documentos:** `ci.yml` (seed de recursos en el job e2e), `openapi-v1.yaml`, `INSTALL.md`, `SECURITY.md` y `API-AUTH.md`.

## 5. Modelos, restricciones, índices y migraciones

Los 12 modelos son `EquipmentType`, `EquipmentTypeCapability`, `Equipment`, `EquipmentCapabilityValue`, `EquipmentStateDefinition`, `EdgeNodeDefinition`, `DeviceDefinition`, `EquipmentDeviceAssociation`, `LogicalSignal`, `SignalStateMapping`, `PlantConfiguration` y `PlantConfigurationVersion`.

PostgreSQL garantiza, aunque se escriba sin pasar por la API:

- **Pertenencia.** Las llaves foráneas compuestas impiden cruzar empresa, planta, área, línea, tipo, equipo o dispositivo.
- **Unicidad sin distinguir mayúsculas** de los códigos en su empresa, planta, tipo o equipo, y de serie y código de activo.
- **Árbol.** Un disparador impide ciclos y más de 10 niveles, también con movimientos concurrentes.
- **Retiro definitivo** de equipos, nodos y dispositivos.
- **Capacidades.** Exactamente un valor, del tipo de dato, la dimensión y los límites de su definición, convertido a la unidad base; una definición en uso no cambia de tipo de dato ni de dimensión.
- **Tipos.** No se usa un tipo inactivo ni se desactiva uno con equipos activos. No se elimina uno con equipos, capacidades o versiones publicadas, ni una capacidad en uso; la API borra antes las capacidades sin uso.
- **Asociaciones.** Una sola principal activa por equipo; no se desactiva si la usan señales activas.
- **Señales.** Unidad obligatoria en mediciones decimales, o un motivo si no tiene dimensión; dispositivo asociado al equipo; los mapeos solo en señales de estado.
- **Versiones.** Consecutivas, una sola publicada por planta e inmutables ante `UPDATE` y `DELETE`.

**Migraciones:** `assets.0001_initial`, `0002_integrity`, `0003_initial_states` (7 estados), `0004_limits_in_base_unit`, `0005_type_delete_guard`, `0006_capability_delete_guard`, `catalog.0005_rotational_speed`, `organization.0006_line_area_key`, `audit.0005_assets_actions`, `audit.0006_equipment_type_deleted` y `audit.0007_type_capability_deleted`. Se probaron en una base vacía y como actualización desde el Sprint 03, que conserva los datos y los roles. La reversión también se probó.

## 6. Matriz de permisos y seeds

| Permiso (`assets.*`) | Corp. | Ingeniería | Adm. planta | Auditor | Sup./Cal./Op. |
| --- | --- | --- | --- | --- | --- |
| `view_resources` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `manage_equipment_types` (alcance de empresa) | ✓ | — | — | — | — |
| `manage_equipment` | ✓ | ✓ | ✓ | — | — |
| `manage_devices` | ✓ | ✓ | — | — | — |
| `manage_signals` | ✓ | ✓ | — | — | — |
| `validate_configuration` | ✓ | ✓ | ✓ | — | — |
| `publish_configuration` | ✓ | ✓ | — | — | — |
| `view_configuration_history` | ✓ | ✓ | ✓ | ✓ | — |
| `view_diagnostics` | ✓ | ✓ | — | — | — |

- `seed_assets_roles` crea el rol del sistema «Ingeniero de automatización» y agrega los permisos. No quita permisos ni asigna roles a usuarios. Las migraciones no tocan roles.
- `seed_assets_demo` ejecuta el anterior y crea datos ficticios en DEMO-A y un equipo en DEMO-B. Es idempotente, se niega en producción y no contiene contraseñas. No publica ninguna versión.

## 7. API, filtros, errores y OpenAPI

Base `/api/v1/assets/`, con 45 rutas documentadas en OpenAPI 0.5.0:

| Recurso | Operaciones |
| --- | --- |
| `equipment-types/`, `type-capabilities/` | Lista, crear, detalle, editar, activar, desactivar; eliminar e historial del tipo |
| `equipment/` | Lista, árbol, crear, detalle, editar, transición, historial, capacidades, dispositivos y señales |
| `edge-nodes/`, `device-definitions/` | Lista, crear, detalle, editar, transición, historial; `validate-config/` estático en dispositivos |
| `equipment-device-associations/` | Lista, crear, detalle, editar, desactivar |
| `logical-signals/`, `signal-state-mappings/` | Lista, crear, detalle, editar, activar, desactivar, historial y mapeos |
| `state-definitions/` | Lista |
| `plants/{id}/configuration/` | `draft/`, `validate/`, `publish/`, `versions/` |
| `plants/{id}/diagnostics/` | Consulta estática |
| `configuration-versions/{id}/` | Detalle con snapshot y `compare/?other=` |

- Las listas son paginadas por el servidor (máximo 100) y admiten búsqueda, filtros y orden.
- **400:** datos inválidos, campos desconocidos, contenido sensible y referencias ajenas, con el mensaje neutral «No existe o no tienes acceso».
- **403:** visible sin permiso, auditado como `assets.denied`.
- **404:** fuera del alcance o inexistente.
- **409:** conflicto de estado, por ejemplo ciclo, `configuration_invalid`, `no_changes`, `inactive_plant`, `retired_is_final`, `type_locked` o `has_dependents`.

## 8. Pantallas y accesibilidad

- Secciones: equipos (lista, árbol y ficha), tipos, nodos, dispositivos, señales, asociaciones, configuración, versiones con comparador, e historial y diagnóstico.
- Los filtros, la planta y el registro abierto están en la URL.
- El árbol usa `role="tree"`, `aria-level` y `aria-expanded`, y se recorre con flechas, Inicio, Fin e Intro.
- Los diálogos atrapan el foco y lo devuelven. Los estados usan ícono y texto, no solo color.
- Hay estados de carga, vacío, error y sin permiso.
- En 390 px las páginas revisadas (configuración, árbol y diagnóstico) no desbordan el ancho.
- Los nombres dicen «Estado administrativo»; ninguna pantalla afirma que un equipo esté conectado.

## 9. Jerarquía, capacidades y unidades

- El padre y el hijo son de la misma planta. Un equipo retirado no recibe hijos, y uno con hijos sin retirar no se retira.
- Las unidades son las del catálogo. Cada valor usa una unidad de la dimensión definida. Los límites están en la unidad base y el valor se convierte con `Decimal` antes de compararlo.
- Las capacidades de un equipo se reemplazan en una sola transacción.
- Una unidad en uso por un equipo o una señal queda protegida por el registro de dependencias del catálogo.
- Cambiar el tipo solo es posible en borrador y sin valores de capacidad.

## 10. Frontera MES/HMI y evidencia de ausencia de conexión

- No cambió ningún archivo de HMI Lite.
- El MES guarda qué se prevé conectar, no cómo ni el resultado de hacerlo.
- `test_assets_code_has_no_network_or_dynamic_imports` revisa que la aplicación no importe módulos de red.
- `test_validate_config_never_opens_a_socket` falla si la validación intenta abrir un socket.
- `effective_writable` es siempre `false` y no se puede enviar. `writable_requested` solo registra la solicitud, y la interfaz muestra «No habilita escritura PLC.».
- El E2E observa la pantalla de configuración en reposo durante 3 segundos y no registra ninguna solicitud a la API.
- El diagnóstico responde `kind: "static"` y `live_data: false`.

## 11. Seguridad y redacción

- `connection_profile_ref` solo se escribe. La API, la auditoría y el snapshot muestran una versión redactada y `profile_revision`, que indica que cambió.
- Los campos de red no existen en el modelo, y la API rechaza los nombres desconocidos.
- La administración de Django es de solo lectura para estos modelos.
- Los rechazos sensibles quedan auditados con empresa y planta.
- Las amenazas T23 a T26 están en `docs/SECURITY.md`.

## 12. Versionado, snapshot, hash y publicación

1. Publicar exige un resumen de cambios, cambios respecto de la versión anterior y una validación sin errores, que se repite dentro de la misma transacción.
2. El snapshot incluye tipos, equipos activos o fuera de servicio, nodos no retirados, dispositivos activos o suspendidos, asociaciones, señales y estados usados. Se ordena de forma estable.
3. El SHA-256 se calcula sobre el contenido, el esquema y la planta, sin `version` ni `generated_at`: el mismo contenido da el mismo hash.
4. La versión anterior pasa a «Reemplazada»; su contenido no cambia.
5. Dos publicaciones simultáneas crean una sola versión siguiente. La otra responde 409.
6. Publicar solo guarda el snapshot. No envía nada ni activa dispositivos.

## 13. Pruebas con comandos y cantidades

| Comprobación | Comando | Resultado |
| --- | --- | --- |
| Backend completo | `python -m pytest -q` | 479 pasan, 3 omitidas (volumen) |
| Volumen de recursos | `ASSETS_VOLUME=1 python -m pytest -q -s tests/test_assets_volume.py` | 1 pasa |
| Formato y estilo | `ruff check .` y `ruff format --check .` | Sin hallazgos |
| Migraciones al día | `python manage.py makemigrations --check` | Sin cambios |
| Tipos del frontend | `npm run typecheck` | Sin errores |
| Frontend | `npx vitest run` | 81 pasan |
| Compilación | `npm run build` | Correcta |
| E2E de recursos | `npm run e2e:local -- assets` | 7 pasan sin reintentos |
| E2E anteriores | `npm run e2e:local -- catalog organization security` | 6 pasan sin reintentos |

**Base de datos de las E2E.** `npm run e2e:local` crea la base `indugestor_e2e`, la llena con los datos de demostración y la elimina al terminar, también si una prueba falla. Fuera de CI, Playwright se detiene si la base no es desechable. Antes, cada ejecución local dejaba plantas, tipos y versiones en la base de desarrollo, y las versiones publicadas no se pueden borrar.

De las pruebas del backend, 85 funciones de prueba son de este sprint, incluida la de volumen. La suite completa se ejecutó en 6 grupos paralelos, cada uno con su base de datos.

## 14. Rendimiento y consultas

Datos: 2.000 equipos, 100 tipos, 500 dispositivos, 10.000 señales, 2.000 asociaciones y 20 versiones.

| Operación | Consultas | Tiempo local |
| --- | --- | --- |
| Lista de equipos (100 por página) | 10 | 345 ms |
| Lista de tipos | 10 | 63 ms |
| Lista de dispositivos | 10 | 96 ms |
| Lista de señales | 10 | 177 ms |
| Lista de asociaciones | 10 | 143 ms |
| Equipos con búsqueda, filtro y orden | 10 | 113 ms |
| Árbol de 2.000 equipos | 10 | 409 ms |
| Validación de la planta | 21 | 3.232 ms |
| Publicación | 28 | 2.502 ms |
| Lista de 20 versiones | 12 | 31 ms |
| Comparación de la versión 20 con la 1 | 10 | 2.187 ms |
| Diagnóstico | 19 | 1.668 ms |

La prueba de volumen se repitió tras la segunda revisión, junto con otras tareas: las consultas son las mismas y los tiempos, mayores (validación 4.508 ms, publicación 6.213 ms). El snapshot ocupa 5,5 MiB y la comparación usa como máximo 76 MiB de memoria. Los tiempos son de un equipo de desarrollo y no son una promesa.

## 15. Instalación, migración y seed

```
python manage.py migrate
python manage.py seed_assets_roles                       # permisos y rol de ingeniería
DEMO_USER_PASSWORD=... python manage.py seed_organization_demo
python manage.py seed_catalog_demo
DEMO_USER_PASSWORD=... python manage.py seed_assets_demo # opcional, datos ficticios
```

No hay variables de entorno ni dependencias nuevas.

## 16. Resultado de los 20 pasos

`frontend/e2e/assets.spec.ts` recorre el guion en Chrome y en una planta nueva en cada ejecución.

| # | Paso | Resultado del E2E |
| --- | --- | --- |
| 1 | Asignar el rol de Ingeniería | `corporativo.a` lo asigna desde Seguridad, con alcance de la planta |
| 2 | Entrar como ingeniero | `ingenieria.a` entra; no ve «Nuevo tipo» y la API le responde 403 |
| 3 | Crear los cuatro tipos | Los crea `corporativo.a` por la interfaz (decisión 1 de la sección 3) |
| 4 | Capacidades | Volumen, masa por lote y velocidad |
| 5 | Árbol en una línea | Cuatro equipos; el tanque dentro del mezclador, recorrido con el teclado |
| 6 | Ciclo | 409 y mensaje en el formulario |
| 7 | Unidad incompatible | Kilogramos en volumen se rechaza; litros se guarda, y la velocidad se guarda en rpm |
| 8 | Nodo sin IP | Una IP en la ubicación se rechaza; el nodo se guarda sin ella |
| 9 | Dispositivo con perfil redactado | La respuesta de la API y la lista no contienen la referencia |
| 10 | Asociar dispositivo | Desde la ficha; aparece como principal en Asociaciones |
| 11 | Tres señales | Medición, estado y solicitud de comando; un campo de dirección responde 400 |
| 12 | Escritura solicitada | Muestra el aviso; `effective_writable` es `false` y no se puede enviar |
| 13 | Validar con error y corregir | El equipo sin mapeos no se activa; la planta con el nodo sin instalar no valida ni publica; corregidos, valida |
| 14 | Publicar la versión 1 | Con resumen; se consulta el snapshot |
| 15 | Editar el borrador | El snapshot y el hash de la versión 1 son iguales |
| 16 | Versión 2 y comparación | Un alta, un cambio y una baja. Publicar otra vez sin cambios responde 409 |
| 17 | Operador | Consulta sin botones de edición; la API responde 403 |
| 18 | Otra planta | 404 en árbol, borrador, versiones y diagnóstico |
| 19 | Auditoría | Actor, planta, cambios antes y después, y `correlation_id` |
| 20 | Sin conexión | Diagnóstico estático, sin solicitudes en reposo y sin claves de red en el snapshot |

## 17. Riesgos, deuda y trabajo no realizado

**Preguntas abiertas:** ninguna. La segunda revisión resolvió las 11 que tenía esta sección (ver la sección 3).

**Riesgos y deuda:**

- Validar y publicar una planta de 10.000 señales tarda unos segundos y es síncrono. Las escrituras de esa planta esperan mientras se publica.
- Cada versión guarda su snapshot completo. Con 5,5 MiB por versión conviene definir una política de retención.
- El filtro de textos sensibles usa patrones: reduce el riesgo, pero no reconoce cualquier secreto escrito a mano.
- El paquete del frontend pesa 578 kB (160 kB comprimido) y Vite sugiere dividirlo.
- Las pruebas de volumen no corren en CI; se activan con `ASSETS_VOLUME=1`.

- La capacidad `VEL-MMIN` del seed (velocidad lineal de un transportador) sigue sin dimensión. La revisión solo pidió velocidad de rotación.
- Una base que ya cargó la versión anterior de `seed_assets_demo` conserva la capacidad `VEL-RPM` sin dimensión, porque el seed no modifica datos existentes.

**Propuestas para el backlog, sin implementar:** registro real de nodos y sincronización MES-edge, importación masiva de equipos, adjuntos, restauración de versiones y todo lo listado en SPRINT-04 §17.

## 18. Commit final y enlace al PR

El commit final, el enlace y el estado de los seis jobs están en el PR hacia `main`, que no se fusiona sin la revisión arquitectónica.
