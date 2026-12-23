# Sprint 04: Recursos, equipos y configuración industrial

## 1. Mandato para Claude

Implementar exactamente el alcance de este documento sobre una rama creada desde el main aceptado después del Sprint 03.

Reglas obligatorias:

- No cambiar logo, identidad visual, login, modelo de usuario ni arquitectura Django/React/PostgreSQL.
- No modificar HMI Lite en este sprint.
- No conectar con PLC, OPC UA, Modbus, simuladores industriales ni dispositivos físicos.
- Django no prueba conexiones, no realiza polling y no ejecuta lecturas o escrituras industriales.
- React nunca accede a PostgreSQL, HMI Lite, PLC o dispositivos edge.
- No almacenar direcciones PLC, offsets, registros, nodos OPC UA, IP, puertos, cadenas de conexión, certificados, usuarios, contraseñas, tokens ni secretos.
- No implementar mantenimiento, repuestos, OEE, alarmas, tendencias, recetas, órdenes o inventarios.
- No crear otro sistema de permisos. Usar Role, RoleAssignment, alcance y vigencia entregados.
- Reutilizar errores, X-Request-ID, paginación, auditoría, contexto, unidades y componentes existentes.
- No usar JSON arbitrario para sustituir relaciones que PostgreSQL pueda garantizar.
- No inventar reglas productivas. Una contradicción se registra y bloquea solamente esa parte.
- No fusionar el PR. Entregar PR abierto, CI verde, informe y demostración reproducible.

Un cambio de frontera MES/HMI, alcance o modelo estructural requiere ADR aprobado por arquitecto y orquestador.

## 2. Objetivo y resultado de negocio

Crear el maestro de recursos industriales de cada planta y preparar una configuración lógica, segura y publicable que pueda consumir HMI Lite en sprints posteriores.

Al terminar, ingeniería podrá:

1. Definir tipos de equipo corporativos y capacidades tipadas.
2. Crear un árbol de equipos dentro de planta, área y línea.
3. Registrar capacidades y ficha técnica sin depender de una industria.
4. Definir nodos edge y dispositivos lógicos previstos, sin conexión real.
5. Crear señales lógicas independientes de marca, protocolo y dirección PLC.
6. Asociar equipos, dispositivos y señales lógicas con integridad.
7. Validar estructuralmente la configuración de una planta.
8. Publicar un snapshot inmutable, consultar su historial y comparar cambios.

Sprint 04 modela intención y configuración aprobada. No crea el runtime edge.

## 3. Dependencias y contratos vigentes

- Sprints 00 a 03 aceptados y migrados.
- Sesión Django HttpOnly y CSRF; no introducir JWT.
- Error API: code, message, fields, correlation_id.
- X-Request-ID en todas las respuestas.
- Paginación: count, page, page_size, total_pages, results; 25 por defecto y máximo 100.
- UUID público, fechas UTC y Decimal.
- Contexto empresa/planta y aislamiento de Sprint 01.
- RoleAssignment, alcance y auditoría inmutable de Sprint 02.
- Unidades globales y dimensiones de Sprint 03.
- Sistema visual y OpenAPI vigentes.

Las migraciones deben aplicar en base vacía y al actualizar desde Sprint 03 sin borrar ni reescribir datos existentes.

## 4. Frontera MES, configuración publicada y HMI Lite

### 4.1 Responsabilidad del MES en Sprint 04

Django almacena:

- Identidad y jerarquía de equipos.
- Tipos y capacidades.
- Definiciones lógicas de nodos edge y dispositivos.
- Señales lógicas y su intención.
- Asociaciones lógicas.
- Validaciones estructurales.
- Versiones publicadas como snapshots históricos.

Django no almacena ni ejecuta:

- Dirección de memoria del PLC.
- Dirección Modbus, registro, área o endianness.
- NodeId OPC UA, namespace o browse path.
- Host, IP, puerto o endpoint.
- Credenciales, certificados o contenido de secretos.
- Ciclos de polling, muestras, valores actuales o calidad.
- Comandos de escritura.

### 4.2 Responsabilidad futura de HMI Lite

HMI Lite, desde el Sprint 11, mantendrá configuración local, dispositivos reales, tags, direcciones, polling, calidad y diagnóstico. Los drivers reales pertenecen al Sprint 12.

La vinculación futura usará UUID públicos y contratos versionados. HMI Lite nunca escribirá directamente en tablas internas de Django.

### 4.3 Significado de publicar

- Publicar crea un snapshot inmutable de la configuración lógica de una planta.
- Publicar no envía nada a HMI Lite, no activa un dispositivo y no establece conexión.
- El snapshot es la línea base aprobada para una sincronización futura.
- Las ediciones posteriores modifican el borrador actual y no alteran versiones publicadas.
- No hay rollback operativo en este sprint. Una publicación anterior puede consultarse y compararse; para recuperar una configuración se edita el borrador y se publica una versión nueva.

## 5. Decisiones funcionales cerradas

### 5.1 Alcance organizacional

- EquipmentType y sus definiciones de capacidad pertenecen a empresa.
- Equipment, EdgeNodeDefinition, DeviceDefinition, LogicalSignal y asociaciones pertenecen a planta.
- Área y línea deben pertenecer a la planta del equipo.
- Si se informa línea, su área debe ser el área seleccionada.
- Padres e hijos de equipo pertenecen a la misma planta.
- Un recurso fuera de alcance responde 404.
- Un recurso visible sin permiso para una acción responde 403.
- Una empresa, planta u otra FK ajena enviada dentro del cuerpo de creación/edición responde 400 con el mismo mensaje neutral que una referencia inexistente; no revela nombre, estado ni existencia. Esta es la convención aceptada al cerrar Sprint 03.
- Una planta inactiva no acepta nuevos recursos, ediciones de configuración ni publicación.
- El contexto seleccionado filtra la interfaz, pero nunca concede permisos.

### 5.2 Tipo de equipo

- Es corporativo y reutilizable en todas las plantas de su empresa.
- Código obligatorio y único case-insensitive por empresa.
- No se elimina físicamente.
- Un tipo inactivo continúa en históricos y equipos existentes, pero no se asigna a equipos nuevos.
- No se puede desactivar si existen equipos activos de ese tipo.
- Las capacidades del tipo son definiciones relacionales, no JSON Schema arbitrario.

Tipos iniciales de demostración, no obligatorios para producción:

- mixer: mezclador.
- conveyor: transportador.
- tank: tanque.
- packer: empacadora.
- motor: motor.
- pump: bomba.
- generic: equipo genérico.

### 5.3 Definiciones y valores de capacidad

EquipmentTypeCapability define qué puede capturarse:

- code: identificador estable dentro del tipo.
- name.
- data_type: decimal, integer, boolean o text.
- unit_dimension: obligatoria solo para decimal/integer medible.
- required.
- minimum_value y maximum_value opcionales.
- sort_order.
- is_active.

EquipmentCapabilityValue contiene el valor para un equipo:

- exactamente una definición del tipo de ese equipo;
- valor del tipo correcto;
- unidad obligatoria cuando la definición tiene dimensión;
- unidad activa y de la dimensión declarada;
- mínimo y máximo respetados;
- una sola instancia por equipo y definición.

No usar float. Valores numéricos usan Decimal. No efectuar conversiones automáticas al guardar; validar compatibilidad y conservar valor/unidad escrita.

### 5.4 Equipo y jerarquía

- Código único case-insensitive por planta.
- Nombre obligatorio.
- Pertenece a planta y área; línea opcional.
- Padre opcional en la misma planta.
- Profundidad máxima del árbol: 10.
- No se permiten ciclos directos, indirectos ni concurrentes.
- Un equipo padre puede estar en otra área/línea de la misma planta solo si representa una agrupación física; la interfaz mostrará las ubicaciones de ambos. No se infiere ubicación desde el padre.
- criticality: low, medium, high, critical.
- lifecycle_status: draft, active, out_of_service, retired.
- El estado es administrativo, no representa valor vivo del PLC.
- Un equipo retired no se reactiva; para reemplazo se crea otro registro y se puede referenciar replaced_by.
- draft puede editarse y activarse.
- active puede pasar a out_of_service o retired.
- out_of_service puede volver a active o pasar a retired.
- Toda transición requiere motivo de 10 a 500 caracteres, salvo draft a active, que también exige configuración válida.
- No hay DELETE físico.

### 5.5 Ficha técnica

Campos neutrales:

- manufacturer opcional, máximo 120.
- model opcional, máximo 120.
- serial_number opcional, máximo 120.
- asset_tag opcional, máximo 80.
- installation_date opcional.
- description opcional, máximo 2.000.

serial_number y asset_tag son únicos case-insensitive dentro de la planta cuando tienen valor. No incluir documentación binaria ni mantenimiento.

### 5.6 Estado normalizado de equipo

EquipmentStateDefinition es un catálogo global inicial de estados semánticos, no el estado actual:

- unknown: desconocido, categoría unknown.
- idle: detenido disponible, categoría available.
- running: en operación, categoría productive.
- stopped: detenido, categoría unavailable.
- fault: falla, categoría fault.
- maintenance: mantenimiento, categoría unavailable.
- cleaning: limpieza, categoría planned.

Este catálogo sirve para describir el significado esperado de una señal. No almacena eventos ni cambia automáticamente el lifecycle_status.

### 5.7 Nodo edge lógico

EdgeNodeDefinition representa el lugar lógico donde se instalará HMI Lite:

- Pertenece a planta.
- Código único por planta.
- Nombre y descripción.
- installation_key público y aleatorio, único globalmente; no es secreto ni token de autenticación.
- location_description opcional.
- lifecycle_status: planned, installed, suspended, retired.
- last_reported_at y software_version quedan fuera porque no existe conexión.

No almacenar hostname, IP, puerto o credenciales. installed significa aprobado administrativamente, no conectado.

### 5.8 Dispositivo lógico

DeviceDefinition representa un dispositivo previsto bajo un nodo edge:

- Planta y nodo edge coherentes.
- Código único por planta.
- Nombre y descripción.
- planned_driver: unassigned, simulator, modbus_tcp u opcua.
- connection_profile_ref opcional y opaco, máximo 120.
- enabled_requested boolean, false por defecto.
- lifecycle_status: draft, active, suspended, retired.

Reglas del connection_profile_ref:

- Es un identificador lógico para un perfil que existirá en el almacén local de HMI Lite.
- Solo letras, números, punto, guion, guion bajo y barra.
- No puede comenzar por barra ni contener dos puntos, arroba, barra invertida, espacios o secuencias punto-punto.
- Nunca contiene host, puerto, usuario, contraseña, token, certificado o ruta del sistema.
- La API de lectura devuelve configured true/false y una versión redactada; no devuelve el valor completo a roles de consulta.
- Auditoría y logs nunca guardan el valor.

planned_driver solo expresa intención. No confirma compatibilidad ni instala drivers.

### 5.9 Asociación equipo-dispositivo

EquipmentDeviceAssociation es una relación explícita:

- equipment y device pertenecen a la misma planta.
- role: primary, secondary, monitoring.
- Una sola asociación por equipo, dispositivo y role.
- Máximo un dispositivo primary activo por equipo.
- Asociaciones a recursos retired no pueden crearse.
- Desactivar conserva historial.

No implica conexión ni crea tags.

### 5.10 Señal lógica

LogicalSignal describe intención industrial sin dirección:

- Pertenece a un equipo.
- Código único case-insensitive dentro del equipo.
- Nombre y descripción.
- purpose: measurement, state, counter, setpoint, command_request, alarm_source, quality o other.
- data_type: boolean, integer, decimal, string o datetime.
- uom opcional; obligatoria para measurement, counter y setpoint numéricos, salvo justificación de magnitud adimensional.
- device_definition opcional, de la misma planta y asociado al equipo.
- writable_requested false por defecto.
- is_required_for_operation boolean.
- is_active.

Reglas:

- No hay address, tag path, register, node id o protocolo.
- writable_requested solo documenta una necesidad futura.
- En todo snapshot de Sprint 04, effective_writable siempre es false.
- command_request exige writable_requested true, pero no habilita escritura.
- state requiere data_type boolean, integer o string y al menos un SignalStateMapping activo.
- Una señal inactiva permanece en históricos y no se publica como activa.
- No DELETE físico; estado con motivo.

SignalStateMapping traduce un valor lógico futuro a un estado normalizado:

- logical_signal con purpose state.
- raw_value guardado como texto canónico y validado según data_type.
- state_definition global.
- label opcional para presentación.
- is_active.
- raw_value único por señal sin distinguir mayúsculas cuando sea string.

Ejemplo: una señal integer puede mapear 0 a idle, 1 a running y 2 a fault. Este mapeo no lee el PLC ni define su dirección.

### 5.11 Diagnóstico no sensible

El diagnóstico de Sprint 04 es únicamente estático:

- referencias incompletas;
- dispositivo sin nodo;
- señal requerida sin dispositivo;
- unidad incompatible;
- recurso inactivo referenciado;
- connection_profile_ref ausente cuando el driver previsto no es unassigned;
- writable_requested advertido como no habilitado;
- diferencia entre borrador y última publicación.

No mostrar conectado/desconectado, latencia, último valor, errores PLC o calidad; esos datos aún no existen.

## 6. Versionado y publicación

### 6.1 PlantConfiguration

Una fila por planta:

- plant.
- draft_revision entero creciente al cambiar configuración publicable.
- dirty boolean.
- last_published_version opcional.
- timestamps y actores.

Los servicios de escritura marcan dirty dentro de la misma transacción. Cambios puramente descriptivos deben documentar si afectan el snapshot; por defecto todo campo funcional y de ficha técnica lo afecta.

### 6.2 PlantConfigurationVersion

- UUID.
- plant.
- version_number entero consecutivo por planta.
- schema_version, inicial 1.
- status: published o superseded.
- snapshot JSON canónico.
- sha256 del snapshot canónico.
- change_summary obligatorio, 10 a 1.000 caracteres.
- published_by y published_at.
- source_draft_revision.
- correlation_id.

Reglas:

- Solo append-only; no UPDATE ni DELETE desde aplicación.
- Una sola versión published actual por planta.
- Publicar bloquea PlantConfiguration y asigna el siguiente número transaccionalmente.
- Si el borrador no cambió o el hash coincide con la última versión, responder 409 no_changes.
- Si existen errores de validación, responder 409 configuration_invalid.
- Las advertencias no bloquean, pero se devuelven y quedan en el evento de publicación.
- Al publicar, la anterior pasa a superseded; su snapshot no cambia.
- El snapshot se genera en servidor; React no envía JSON de configuración.

### 6.3 Contenido del snapshot

Incluir solo datos necesarios y no sensibles:

- metadata: schema_version, plant public_id, version, generated_at.
- equipment types usados y definiciones de capacidad.
- equipos activos/out_of_service relevantes, ubicación, jerarquía y capacidades.
- nodos edge no retired.
- dispositivos activos/suspended con planned_driver, configured boolean y referencia redactada.
- asociaciones activas.
- señales activas con UUID, código, propósito, tipo, unidad y effective_writable false.
- catálogo de estados utilizado.

Excluir:

- connection_profile_ref completo.
- actores y datos personales.
- secretos y direcciones.
- eventos de auditoría.
- valores PLC o diagnósticos vivos.

El orden de listas y claves será determinista para producir el mismo hash con los mismos datos.

## 7. Modelo de datos requerido

Crear app Django assets o nombre equivalente coherente.

Modelos mínimos:

1. EquipmentType.
2. EquipmentTypeCapability.
3. Equipment.
4. EquipmentCapabilityValue.
5. EquipmentStateDefinition.
6. EdgeNodeDefinition.
7. DeviceDefinition.
8. EquipmentDeviceAssociation.
9. LogicalSignal.
10. SignalStateMapping.
11. PlantConfiguration.
12. PlantConfigurationVersion.

Todos los modelos públicos usan UUID, UTC, created_at/updated_at y created_by/updated_by donde aplique. Usar PROTECT en relaciones maestras.

Restricciones mínimas en PostgreSQL:

- Códigos case-insensitive en su ámbito.
- Relaciones de empresa/planta coherentes mediante FK compuestas cuando sea posible.
- Área/línea coherentes con planta.
- Padre de equipo en misma planta.
- Check de criticality, lifecycle_status, roles, purposes y data types.
- Profundidad/ciclos de equipo protegidos incluso ante SQL directo y concurrencia.
- Valores de capacidad tipados y únicos.
- Unidad y dimensión coherentes mediante servicio y estructura relacional; documentar lo que PostgreSQL no pueda comparar directamente.
- Serial/asset tag únicos condicionales.
- Un primary activo por equipo.
- Dispositivo de señal asociado al equipo y misma planta.
- Mapeo de estado perteneciente a señal purpose state y valor compatible con su data_type.
- Version number único por planta.
- Un snapshot current/published por planta.
- Snapshot, hash y versión inmutables.

No usar GenericForeignKey.

## 8. Permisos y roles

Permisos:

| Permiso | Alcance efectivo | Uso |
|---|---|---|
| assets.view_resources | empresa/planta | Consultar equipos, tipos usados, dispositivos y señales visibles. |
| assets.manage_equipment_types | corporativo | Administrar tipos y definiciones de capacidad. |
| assets.manage_equipment | planta | Administrar equipos y capacidades. |
| assets.manage_devices | planta | Administrar nodos, dispositivos y asociaciones. |
| assets.manage_signals | planta | Administrar señales lógicas. |
| assets.validate_configuration | planta | Ejecutar validación estructural. |
| assets.publish_configuration | planta | Publicar snapshots. |
| assets.view_configuration_history | empresa/planta | Consultar versiones e historial. |
| assets.view_diagnostics | planta | Consultar diagnóstico estático redactado. |

Agregar solamente manage_equipment_types a COMPANY_LEVEL_PERMS. Los demás pueden aplicarse con alcance de planta o corporativo.

Crear comando explícito e idempotente seed_assets_roles:

- Administrador corporativo: todos los permisos dentro de sus empresas.
- Ingeniero de automatización: todos salvo manage_equipment_types, con alcance de planta; el comando crea o actualiza este rol del sistema de manera explícita.
- Administrador de planta: view_resources, manage_equipment, validate_configuration, view_history.
- Supervisor, Calidad y Operario: view_resources.
- Auditor: view_resources y view_history.

No asignar roles a usuarios ni modificar permisos mediante migración. Documentar que publicar requiere una asignación vigente del rol autorizado.

## 9. API REST v1

Todas las rutas bajo /api/v1/assets/.

### 9.1 Tipos y capacidades

- GET/POST /equipment-types/.
- GET/PATCH /equipment-types/{id}/.
- POST /equipment-types/{id}/activate/ y deactivate/.
- GET /equipment-types/{id}/capabilities/.
- POST /equipment-types/{id}/capabilities/.
- GET/PATCH /type-capabilities/{id}/.
- POST /type-capabilities/{id}/activate/ y deactivate/.
- GET /equipment-types/{id}/history/.

### 9.2 Equipos

- GET/POST /equipment/.
- GET/PATCH /equipment/{id}/.
- POST /equipment/{id}/transition/ con target_status y reason.
- GET /equipment/tree/?plant=&include_inactive=false.
- GET/PUT /equipment/{id}/capabilities/; reemplazo transaccional validado.
- GET /equipment/{id}/history/.

### 9.3 Nodos y dispositivos

- CRUD sin DELETE para /edge-nodes/ y /device-definitions/.
- Acciones transition, activate/deactivate cuando correspondan e history.
- GET/POST /equipment/{id}/devices/.
- PATCH y deactivate para /equipment-device-associations/{id}/.
- POST /device-definitions/{id}/validate-config/.

validate-config valida forma y referencias; nunca abre socket ni llama HMI Lite.

### 9.4 Señales

- GET/POST /logical-signals/.
- GET/PATCH /logical-signals/{id}/.
- POST /logical-signals/{id}/activate/ y deactivate/.
- GET /logical-signals/{id}/history/.
- GET /equipment/{id}/signals/.
- GET/POST /logical-signals/{id}/state-mappings/.
- PATCH y deactivate para /signal-state-mappings/{id}/.

### 9.5 Configuración y publicación

- GET /plants/{plant_id}/configuration/draft/.
- POST /plants/{plant_id}/configuration/validate/.
- POST /plants/{plant_id}/configuration/publish/ con change_summary.
- GET /plants/{plant_id}/configuration/versions/.
- GET /configuration-versions/{id}/.
- GET /configuration-versions/{id}/compare/?other={uuid}.
- GET /plants/{plant_id}/diagnostics/.

No exponer un endpoint para editar snapshot.

### 9.6 Filtros y ordenamiento

Según recurso:

- company, plant, area, line, parent, type.
- lifecycle_status, criticality, is_active.
- planned_driver, edge_node, equipment.
- purpose, data_type, writable_requested.
- search, ordering, page y page_size.

Ordenamiento permitido mediante lista blanca. Parámetros desconocidos o inválidos responden 400. Listas siempre paginadas salvo árboles y catálogos globales pequeños documentados.

### 9.7 Contratos HTTP

- 401 sin sesión.
- 403 visible sin permiso.
- 404 fuera de alcance.
- 400 neutral para una referencia ajena o inexistente enviada como campo del cuerpo.
- 409 para ciclo, transición, duplicado, dependencia, no_changes o configuración inválida.
- 400 para validación de campos.
- 413 solo si posteriormente se aceptan archivos; este sprint no los acepta.
- Operaciones compuestas transaction.atomic.
- Publicación concurrente no duplica version_number.
- OpenAPI documenta todas las rutas, filtros, estados, permisos, errores y ejemplos.
- Una prueba falla si existe ruta implementada no documentada.

## 10. Validación de configuración

Respuesta:

- valid boolean.
- errors: lista con code, entity_type, entity_id, field, message.
- warnings con la misma forma.
- summary con conteos.
- draft_revision.
- compared_to_version.

Errores bloqueantes mínimos:

- ciclo o profundidad inválida.
- referencia de otra planta/empresa.
- equipo active sin tipo activo.
- capacidad requerida ausente o inválida.
- línea que no pertenece al área.
- señal requerida sin dispositivo.
- señal con dispositivo no asociado al equipo.
- señal state sin mapeos activos o con valores duplicados/incompatibles.
- unidad inactiva o dimensión incompatible.
- dispositivo activo sin nodo activo.
- código duplicado.

Advertencias mínimas:

- dispositivo planned_driver unassigned.
- perfil lógico ausente.
- equipo active sin señales.
- writable_requested; escritura continúa deshabilitada.
- recurso out_of_service incluido.

La validación debe ser determinista y reutilizada por publicación. No duplicar reglas en vista.

## 11. Auditoría e historial

Acciones mínimas:

- assets.equipment_type_created/updated/activated/deactivated.
- assets.type_capability_created/updated/activated/deactivated.
- assets.equipment_created/updated/transitioned.
- assets.capabilities_replaced.
- assets.edge_node_created/updated/transitioned.
- assets.device_created/updated/transitioned.
- assets.device_association_created/updated/deactivated.
- assets.signal_created/updated/activated/deactivated.
- assets.configuration_validated.
- assets.configuration_published.
- assets.denied.

Cada evento guarda actor, fecha, empresa, planta, entidad, resultado, correlation_id, motivo y cambios redactados.

Nunca registrar:

- connection_profile_ref completo.
- contenido de secretos.
- direcciones, credenciales o payloads industriales.

El historial de versiones usa snapshots inmutables; el historial de cada maestro usa auditoría. No crear restauración automática.

## 12. Interfaz React

Agregar sección Recursos industriales, visible según capacidades:

1. Tipos de equipo y definiciones de capacidad.
2. Árbol de equipos por planta.
3. Lista/ficha de equipos y capacidades.
4. Nodos edge lógicos.
5. Dispositivos lógicos.
6. Señales lógicas por equipo.
7. Mapa de asociaciones.
8. Validación, borrador y publicación.
9. Historial/comparación de versiones.
10. Diagnóstico estático redactado.

Requisitos:

- Contexto de empresa/planta visible.
- Filtros, búsqueda, página, orden y vista persistentes en URL.
- Paginación servidor.
- Estados carga, vacío, error, sin permiso, sin conexión web y conflicto.
- Árbol accesible por teclado, foco visible y sin depender del color.
- Formularios adaptables con validación en línea.
- Motivo obligatorio en transiciones.
- Vista previa antes de publicar con errores y advertencias.
- Confirmación de publicación mostrando siguiente versión y resumen.
- writable_requested debe mostrar aviso: No habilita escritura PLC.
- Dispositivos mostrarán Estado administrativo, nunca Conectado si no existe telemetría.
- Referencia de perfil siempre redactada en lectura y auditoría.
- Backend autoriza; ocultar botones no es seguridad.

Jazzmin será solo lectura para configuración industrial salvo que use los mismos servicios, permisos, alcance y auditoría.

## 13. Seguridad

- No aceptar campos address, host, ip, port, endpoint, username, password, token, certificate o equivalentes en serializers.
- Parámetros desconocidos en entrada deben rechazarse; no ignorarlos.
- connection_profile_ref se valida y redacta.
- Snapshots se inspeccionan automáticamente para impedir claves sensibles y patrones de secretos.
- Auditoría aplica redacción defensiva.
- No permitir HTML, scripts o expresiones ejecutables en capacidades o señales.
- No permitir JSON Schema entregado por usuario.
- No ejecutar comandos, plugins o imports dinámicos desde planned_driver.
- planned_driver se valida contra enumeración aprobada.
- Respuestas no filtran traceback, SQL, rutas locales o configuración interna.
- Añadir amenazas y mitigaciones al documento de seguridad.

## 14. Pruebas obligatorias

### 14.1 Integridad PostgreSQL

- Unicidad case-insensitive por empresa/planta/equipo.
- FK compuestas impiden cruces de empresa y planta mediante ORM, bulk, update y SQL directo.
- Ciclos, autociclo, profundidad y concurrencia.
- Línea/área/planta coherentes.
- Serial y asset tag condicionalmente únicos.
- Solo un primary activo por equipo.
- Versiones consecutivas y una actual.
- Snapshot inmutable.

### 14.2 Capacidades y unidades

- Tipos decimal, integer, boolean y text.
- Campos requeridos.
- Mínimo/máximo.
- Unidad activa y dimensión compatible.
- Decimal sin float.
- Reemplazo transaccional; un valor inválido revierte todos.
- Tipo de equipo cambiado obliga a revalidar capacidades.

### 14.3 Estados y jerarquía

- Todas las transiciones válidas.
- Transiciones inválidas 409.
- Retired irreversible.
- Padre inactivo/retired según regla.
- Árbol con profundidad 10 y rechazo de 11.
- Árbol aislado por planta.

### 14.4 Dispositivos, señales y seguridad

- Sin dirección/IP/puerto/credenciales en modelos, API, snapshot, auditoría o logs.
- Campos desconocidos sensibles rechazados.
- Referencia de perfil válida, inválida y redactada.
- planned_driver no ejecuta código.
- Asociación misma planta.
- Dispositivo de señal asociado al equipo.
- Mapeos boolean/integer/string válidos y sin duplicados.
- writable_requested conserva effective_writable false.
- validate-config no abre sockets; prueba que bloquee/mockee cualquier intento de red.

### 14.5 Publicación

- Validación con errores y advertencias.
- Publicación válida y hash determinista.
- Snapshot no cambia al editar borrador.
- Segunda publicación marca anterior superseded.
- Sin cambios responde 409.
- Dos publicaciones concurrentes crean una sola siguiente versión.
- Comparador detecta altas, bajas y cambios sin exponer secretos.
- Planta inactiva no publica.

### 14.6 Autorización y auditoría

- 401, 403 y 404.
- Matriz corporativo/ingeniería/admin planta/supervisor/operador/auditor.
- Aislamiento lista, detalle, árbol, historial, versión y diagnóstico.
- Intentos sensibles denegados auditados.
- Eventos con actor, empresa, planta, changes y correlation_id.
- Secret refs redactadas.

### 14.7 React y E2E

- Menús por capacidades.
- Filtros en URL.
- Formularios y errores del servidor.
- Teclado y foco.
- Estados completos.
- E2E de la demostración sin reintentos ocultos.
- Página en reposo sin solicitudes repetitivas.

### 14.8 Calidad y regresión

- Backend/frontend completos.
- Ruff, formato, typecheck y build.
- OpenAPI.
- Compose y escaneo de secretos.
- Migraciones base vacía y actualización desde Sprint 03.
- Sin regresión de login, organización, roles, catálogo, importación y auditoría.
- Pruebas independientes de orden, zona horaria y reloj real.

## 15. Rendimiento verificable

Datos sintéticos mínimos:

- 2.000 equipos en varias áreas/líneas.
- 100 tipos de equipo.
- 500 dispositivos.
- 10.000 señales.
- 20 versiones publicadas de una planta.

Verificar:

- Listas paginadas y sin N+1.
- Árbol con número estable de consultas.
- Validación y snapshot sin consulta por elemento.
- Comparación de versiones dentro de memoria razonable.
- Número de consultas documentado.
- Sin polling del navegador.

Registrar tiempos locales como evidencia, no como promesa contractual dependiente del CI.

## 16. Demostración de aceptación

Crear seed_assets_demo idempotente, prohibido en producción y sin secretos.

Guion:

1. Ejecutar seed_assets_roles y asignar rol de Ingeniería mediante flujo existente.
2. Entrar como ingeniero de automatización con alcance de planta.
3. Crear tipos mezclador, transportador, tanque y empacadora.
4. Definir capacidades de volumen, masa por lote y velocidad.
5. Crear árbol de equipos dentro de una línea.
6. Intentar un ciclo y mostrar 409.
7. Intentar unidad incompatible y mostrar rechazo.
8. Crear nodo edge lógico sin IP ni credenciales.
9. Crear dispositivo previsto y confirmar que el perfil aparece redactado.
10. Asociar dispositivo a equipo.
11. Crear señales de medición, estado y solicitud de comando sin dirección PLC.
12. Mostrar que writable_requested no habilita escritura.
13. Validar configuración con un error, corregir y revalidar.
14. Publicar versión 1 con resumen y consultar snapshot.
15. Editar el borrador y demostrar que versión 1 no cambia.
16. Publicar versión 2 y comparar altas/cambios/bajas.
17. Entrar como operador y demostrar solo lectura.
18. Intentar acceder a otra planta y demostrar 404.
19. Consultar auditoría con actor, planta, cambios y correlation_id.
20. Mostrar que no existe conexión, lectura ni dirección PLC.

La demostración debe ejecutarse con datos ficticios y pruebas automatizadas equivalentes.

## Ajustes de la matriz funcional (ADR-0005)

El Sprint 04 ya está entregado. La capacidad por ciclo y el modo de ejecución de la línea se implementan dentro del Sprint 07; los recipientes de almacenamiento, dentro del Sprint 08. Ambos amplían las apps ya entregadas con migraciones nuevas.

- **Capacidad por ciclo**: un equipo de proceso por lotes (mezcladora, reactor, marmita) puede declarar su capacidad nominal por ciclo con cantidad y unidad. La usa el Sprint 07 para calcular los baches planeados.
- **Modo de ejecución de la línea**: `continuous` (por omisión) o `cycles` (por baches). Una línea por baches exige que su equipo principal tenga capacidad por ciclo.
- **Recipientes de almacenamiento**: tolvas, silos y tanques se modelan como equipos de tipo recipiente con capacidad máxima y unidad. El Sprint 08 los usa como ubicaciones de proceso.
- No se agregan tags, bits ni direcciones de PLC; siguen fuera de Django.

## 17. Fuera de alcance

- Modificación de HMI Lite.
- Registro real de nodo edge.
- Sincronización MES-edge.
- PLC, tags físicos, direcciones y polling.
- Prueba de conexión real o simulada.
- Drivers Modbus, OPC UA o propietarios.
- Valores actuales, calidad, alarmas, tendencias y WebSocket.
- Escrituras y comandos.
- SCADA o diseñador HMI.
- Mantenimiento, repuestos, órdenes de trabajo y condición.
- OEE, tiempos de paro y producción.
- Recetas y parámetros de proceso.
- Archivos adjuntos, manuales y planos.
- Importación/exportación masiva de equipos.
- Rollback automático de configuración.

Registrar propuestas en backlog.

## 18. Plan por sesión

### Sesión 1 — martes 2 de marzo de 2027

Línea base, diseño técnico, permisos, estados, tipos, capacidades y migraciones.

### Sesión 2 — jueves 4 de marzo de 2027

Equipos, ficha, ubicación, jerarquía, integridad y árbol.

### Sesión 3 — sábado 6 de marzo de 2027

Nodos, dispositivos, referencias redactadas, asociaciones y seguridad.

### Sesión 4 — martes 9 de marzo de 2027

Señales lógicas, estados normalizados, validación y snapshot canónico.

### Sesión 5 — jueves 11 de marzo de 2027

Publicación, comparación, React, permisos, volumen, OpenAPI y E2E.

### Sesión 6 — sábado 13 de marzo de 2027

Regresión, migraciones, CI, seed, demostración, informe y PR sin fusionar.

Las fechas son el plan original. Si se ejecuta antes, conservar el orden sin falsificar fechas reales.

## 19. Criterios de terminado

- Historias, reglas y 20 pasos demostrados.
- Sin funcionalidad de sprints posteriores.
- Ningún dato real, secreto, dirección o credencial.
- Migraciones en base vacía y desde Sprint 03.
- Integridad crítica en PostgreSQL y API.
- Permisos con alcance aplicados a todas las rutas.
- Publicaciones inmutables, deterministas y concurrentemente seguras.
- OpenAPI coincide con implementación.
- Auditoría redactada.
- Backend, frontend, E2E, Ruff, typecheck, build, Compose y seguridad pasan localmente y en seis jobs de CI.
- Documentación reproducible.
- PR sin cambios de logo, login, usuario o HMI Lite.
- Revisión sin bloqueantes y aceptación expresa del orquestador.

## 20. Entrega obligatoria de Claude

Crear docs/claude/SPRINT-04-ENTREGA.md con:

1. Resumen funcional y resultado.
2. Evidencia por historia y criterio.
3. Decisiones y desviaciones.
4. Archivos y módulos.
5. Modelos, restricciones, índices y migraciones.
6. Matriz de permisos y seeds.
7. API, filtros, errores y OpenAPI.
8. Pantallas y accesibilidad.
9. Jerarquía, capacidades y unidades.
10. Frontera MES/HMI y evidencia de ausencia de conexión.
11. Seguridad y redacción.
12. Versionado, snapshot, hash y publicación.
13. Pruebas con comandos y cantidades.
14. Rendimiento y consultas.
15. Instalación, migración y seed.
16. Resultado de los 20 pasos.
17. Riesgos, deuda y trabajo no realizado.
18. Commit final y enlace al PR.

Antes de revisión, Claude debe declarar:

- que no fusionó;
- que no cambió logo, login, usuario o arquitectura;
- que no modificó HMI Lite;
- que no implementó PLC, direcciones, polling, valores o escrituras;
- estado de cada job de CI;
- preguntas abiertas que puedan alterar datos o contratos.
