# Sprint 12: Drivers industriales Modbus TCP y OPC UA

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Conectar HMI Lite con protocolos iniciales mediante adaptadores aislados, lecturas agrupadas, reconexión segura y matriz de compatibilidad comprobada.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Integrador configura Modbus TCP u OPC UA desde la interfaz.
- Operador recibe valores con calidad y tiempo de actualización.
- Soporte identifica errores por dispositivo sin detener otros.
- Arquitecto agrega futuros drivers sin modificar motor de tags.

## Pantallas y experiencia

- Asistente de dispositivo Modbus TCP.
- Asistente OPC UA con endpoint, seguridad y exploración controlada.
- Mapa/importador de tags.
- Prueba de conexión y previsualización de lecturas.
- Diagnóstico: latencia, errores, reconexiones y última lectura.
- Matriz de compatibilidad y capacidades.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- DriverPlugin metadata: id, version, capabilities, supported data types.
- ModbusProfile: host, port, unit_id, timeout, byte/word order.
- OpcUaProfile: endpoint, security policy/mode, auth secret refs, namespace mapping.
- AddressDefinition: protocol-specific validated structure.
- ReadBlockPlan y DriverDiagnosticEvent.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- /api/local/v1/drivers/ y capabilities.
- POST /devices/test-connection.
- POST /devices/{id}/browse para OPC UA con límites.
- POST /tags/validate-address y import.
- GET /devices/{id}/diagnostics.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- Contrato PlcDriver común: connect, disconnect, read_batch, health; write queda deshabilitado.
- Modbus agrupa direcciones contiguas sin cruzar límites configurados.
- OPC UA usa suscripción cuando sea apropiado y polling como alternativa explícita.
- Reconexión con backoff y jitter; un dispositivo fallido no bloquea scheduler.
- Timeouts, límites y certificados configurables sin secretos en logs.
- Compatibilidad se declara por protocolo/modelo probado, no por afirmaciones generales.

## Permisos y auditoría

- Solo ingeniería crea dispositivos, navega nodos e importa tags.
- Operación consulta estado; soporte consulta diagnóstico redactado.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- Servidores simulados Modbus y OPC UA.
- Tipos boolean, enteros, flotantes, cadenas permitidas y endianness.
- Lecturas agrupadas y reducción de solicitudes.
- Desconexión, timeout, datos inválidos y reconexión.
- Aislamiento de dispositivo fallido.
- Prueba sostenida y presupuesto de CPU/memoria.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Leer tags desde ambos simuladores.
- Cambiar endianness y demostrar validación.
- Apagar un simulador y mantener el otro operativo.
- Importar tags validados y mostrar diagnóstico.

## Decisiones de producto (aprobadas por Juan, 2026-12-26)

1. **Excepción acotada a HMI Lite.** Se permiten drivers reales Modbus TCP y OPC UA en solo lectura; no existe función de escritura. IP, puerto, endpoint y direcciones viven solo en la base local del nodo, nunca en el MES. Pruebas y demostración usan servidores simulados locales; nunca se conecta a equipos productivos.
2. **Librerías.** pymodbus (BSD) para Modbus y asyncua (LGPL, sin modificar) para OPC UA.
3. **Contrato común.** connect, disconnect, read_batch y health, más ficha del driver (versión, capacidades, tipos). Un driver nuevo no modifica el motor de lectura.
4. **Direcciones Modbus.** Área (coil, discrete input, input register, holding register), posición desde 0 y tipo: bool, int16/uint16, int32/uint32, float32/float64, texto de largo fijo. Orden de bytes y palabras por equipo, con anulación por tag.
5. **Agrupación Modbus.** Direcciones cercanas en una petición, hasta 125 registros o 2.000 bits; hueco máximo configurable por equipo (10 por defecto).
6. **Seguridad OPC UA.** Sin seguridad, o Sign/SignAndEncrypt con Basic256Sha256 y Aes; acceso anónimo o con usuario y contraseña por referencia `env:NOMBRE`. El certificado del servidor se acepta una vez desde la consola y se guarda su huella; si cambia, la conexión se bloquea.
7. **Lectura OPC UA.** Suscripción por defecto y lectura periódica como opción del equipo. Exploración de un nivel por vez, máximo 500 nodos y 10 s por consulta, auditada.
8. **Importación de tags.** CSV o JSON, hasta 1.000 por archivo; primero validación sin guardar con errores por fila, luego todo o nada.
9. **Reconexión y roles.** Espera de 1 a 60 s con variación aleatoria del 20 %. Se mantienen dos roles locales: Consulta cubre Operación y Soporte y ve el diagnóstico con IP, endpoint y usuario ocultos.
10. **Compatibilidad y rendimiento.** La matriz declara solo lo probado; ningún modelo físico queda certificado. Meta: 5.000 tags entre ambos protocolos a 1 s, p95 del ciclo < 200 ms, memoria < 300 MB y CPU < 50 % de un núcleo; 10 min en local y 1 min en CI.

## Fuera de alcance

- Profinet nativo, EtherNet/IP y drivers propietarios.
- Escritura PLC.
- Certificación de modelos físicos no disponibles.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar contrato de plugin y matriz inicial.
2. **Sesión 2:** Implementar Modbus TCP y pruebas.
3. **Sesión 3:** Implementar OPC UA y seguridad básica.
4. **Sesión 4:** Implementar planificación de bloques, importación y diagnóstico.
5. **Sesión 5:** Pruebas de fallos, carga y documentación de compatibilidad.
6. **Sesión 6:** Demostración con simuladores y aceptación.

## Criterio de terminado

- Alcance, reglas y errores demostrados.
- Configuración/migraciones reproducibles.
- Pruebas y CI aprobados.
- Documentación técnica, operativa y de usuario actualizada.
- Sin secretos ni datos reales.
- Riesgos residuales explícitos.
- Revisión del arquitecto y aceptación del orquestador.

## Entrega obligatoria de Claude

1. Resumen de lo construido y lo omitido.
2. Lista de archivos, migraciones, endpoints y configuración.
3. Supuestos y ADR relacionados.
4. Comandos y resultados de pruebas.
5. Evidencia de rendimiento, seguridad o recuperación aplicable.
6. Guion de demostración.
7. Riesgos, deuda y propuesta del siguiente paso.

