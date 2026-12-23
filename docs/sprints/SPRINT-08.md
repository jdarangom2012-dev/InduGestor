# Sprint 08: Consumos, inventario operativo y trazabilidad

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Registrar movimientos de materiales y construir genealogía bidireccional entre lotes consumidos y lotes producidos.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Operador registra consumo por lote contra una ejecución.
- Almacén entrega, devuelve y ajusta materiales con trazabilidad.
- Supervisor concilia consumo teórico y real.
- Calidad rastrea productos afectados por un lote de materia prima.

## Pantallas y experiencia

- Inventario por ubicación, material y lote.
- Entrega de materiales a línea.
- Consumo manual/automático pendiente de validación.
- Devolución y ajuste mediante contramovimiento.
- Conciliación teórico-real y tolerancias.
- Explorador de genealogía hacia atrás y adelante.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- StorageLocation: plant, code, type, active.
- InventoryLot: material/product, lot_code, expiry, quality_status.
- InventoryBalance: location, item, lot, quantity/uom.
- InventoryMovement append-only: type, from/to, qty, reference, actor/source.
- MaterialConsumption: run, component snapshot, lot, actual_qty, theoretical_qty.
- GenealogyLink: source_lot, target_batch, quantity, event.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- /api/v1/inventory/balances/ y movements/.
- POST /inventory/issue, return, transfer, adjust.
- POST /production-runs/{id}/consumptions/.
- GET /production-runs/{id}/reconciliation/.
- GET /traceability/backward/?batch= y /forward/?lot=.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Movimientos nunca se editan ni borran; corrección es contramovimiento.
- Cantidad y unidad se normalizan a unidad base con precisión Decimal.
- No permitir saldo negativo salvo política explícita y auditada.
- Lote bloqueado o vencido no se consume sin excepción autorizada.
- Consumo se asocia a componente de snapshot, no a receta mutable.
- Genealogía conserva cantidades y referencias incluso si maestros se desactivan.

## Permisos y auditoría

- inventory.view/move/adjust, consumption.record/approve_exception y traceability.view/export.
- Ajustes y consumo excepcional requieren motivo y supervisor.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Balance transaccional y concurrencia.
- Transferencias, devoluciones y contramovimientos.
- Unidades y redondeo.
- Bloqueo por calidad/vencimiento.
- Genealogía profunda sin ciclos inválidos.
- Rastreo multiempresa y exportación autorizada.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Recibir lote, entregarlo a línea y consumirlo.
- Comparar teórico vs real.
- Corregir consumo mediante contramovimiento.
- Rastrear lote de materia prima hasta productos afectados.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Ajustes de la matriz funcional (ADR-0005)

- **Ubicaciones de proceso**: una `StorageLocation` puede enlazar un recipiente del Sprint 04 y declarar un material asignado opcional, con una marca que obliga a recibir solo ese material. El nivel es el saldo de la ubicación; no se guarda aparte.
- La capacidad del recipiente limita el saldo. Superarla responde `409 location_over_capacity`, salvo ajuste supervisado con motivo.
- **Rutas lógicas**: `TransferRoute` con ubicación de origen, de destino y estado habilitado. Un traslado solo usa rutas habilitadas cuando la planta lo exige. Las rutas no guardan tags ni bits; su ejecución física es de HMI Lite o del SCADA.
- **Componente sin ubicación**: al liberar una orden en una línea que dosifica desde ubicaciones, se avisa cada componente sin ubicación de proceso con su material. Es aviso, no bloqueo, salvo que la política de la empresa lo exija.
- **Vaciado forzado y cortes**: son ajustes con motivo y supervisor, mediante contramovimiento.
- **Propietario del material (maquila)**: `InventoryLot` y `InventoryBalance` admiten un tercero propietario opcional del Sprint 03. Un consumo no mezcla materiales de distintos propietarios salvo excepción autorizada.
- **Estaciones de dosificación**: el consumo puede indicar el tipo de estación configurable por empresa (por ejemplo macros, micros o líquidos) para conciliar por estación.
- **Consumo por bache**: en líneas por baches, el consumo puede llevar el `cycle_no` del Sprint 07 y la conciliación teórico-real se muestra por bache y por lote.
- **Códigos de barras**: la recepción, el consumo y la terminal aceptan escanear la etiqueta del lote como alternativa a escribir el código. Un código desconocido responde `400` neutral.
- Pruebas: capacidad excedida, ruta deshabilitada, aviso de componente sin ubicación, propietario mezclado, conciliación por bache y escaneo de lote válido, desconocido y de otra empresa.

## Ajustes de importación de órdenes (decisión de Juan, 2026-12-22)

El motor de perfiles del Sprint 06 se amplía con **destinos opcionales**. Cada empresa decide en la versión de su perfil si los asigna y desde qué columna, campo JSON o nodo XML; un destino no asignado se ignora. No se agrega código específico de un ERP ni de un cliente: las mismas columnas pueden significar otra cosa en otra empresa.

- **Encabezado**:
  - `erp_batch_code`: código del lote del producto terminado que asigna el ERP.
  - `planned_cycles`: baches planificados por el ERP.
  - `recipe`: código de receta del ERP.
  - `storage_location`: ubicación de destino del producto.
- **Detalle**:
  - `lot`: lote de material previsto para el componente.
  - `phase`: fase u operación del componente, como texto.
  - `storage_location`: ubicación de origen del componente.
- `recipe` y `storage_location` se resuelven con tablas de equivalencia por empresa: nuevos tipos de `CodeMapping` `recipe` y `storage_location`. Un código sin equivalencia es error en la vista previa; la importación no crea maestros.
- `recipe` elige la receta cuya versión aprobada y vigente se usa para comparar la orden. Si no hay versión elegible para el producto, es error. Sin `recipe` se conserva el comportamiento del Sprint 06.
- `erp_batch_code` se usa como código del lote al iniciar la ejecución (Sprint 07), con la unicidad por planta. Un código repetido es error en la vista previa y otra vez al iniciar (`409 batch_code_taken`).
- `planned_cycles` se guarda como referencia. Los baches siguen calculándose con la capacidad del equipo (ADR-0005); si difieren, la vista previa y la terminal muestran un aviso, no un bloqueo.
- `lot` es el lote **previsto**, no una reserva. La terminal lo propone al consumir. Consumir otro lote se permite si cumple las reglas de calidad, vencimiento y propietario, y la conciliación muestra la diferencia entre lote previsto y lote real. Un lote previsto que aún no existe en inventario se conserva como texto y se avisa.
- Una misma posición con varios lotes, como dos renglones del mismo material, se conserva como varias líneas de requerimiento con la misma posición. La conciliación las agrupa por posición.
- Los valores importados quedan en el snapshot de la orden y de sus requerimientos. Cambiar el perfil o las equivalencias no altera órdenes ya importadas.
- Pruebas:
  - Un perfil del Sprint 06 sin los destinos nuevos sigue funcionando igual.
  - Dos empresas con columnas distintas para el mismo dato.
  - Receta o ubicación sin equivalencia.
  - Lote ERP repetido.
  - Baches distintos a los calculados.
  - Lote previsto inexistente.
  - Consumo de un lote distinto al previsto.
  - Posición repetida con dos lotes.
  - Todo con archivos ficticios con la forma de encabezado y detalle; nunca archivos reales de clientes.

## Origen de los consumos (decisión de Juan, 2026-12-23)

En planta los consumos reales llegan del PLC o del SCADA, según lo que tenga cada empresa. El Sprint 08 deja el modelo listo para eso sin conectarse a nada:

- Cada consumo guarda su `source`: `manual`, `hmi_lite` o `existing_scada`. El origen esperado es el destino de ejecución de la línea (`ExecutionRoute`, Sprint 07).
- En una línea `manual_terminal` el operador registra los consumos en la terminal.
- En una línea `hmi_lite` o `existing_scada` los consumos son del sistema externo. La terminal no los registra (`409 execution_owned_externally`). Solo se corrigen con contramovimiento supervisado y con motivo.
- Los consumos automáticos pueden quedar `pending_validation` hasta que el supervisor los valide, según la política de la planta. Validar no cambia el consumo: agrega un evento.
- El servicio interno de consumo es el mismo para todos los orígenes. Las pruebas lo invocan con orígenes ficticios.
- En este sprint no hay endpoint de ingreso para máquinas ni lectura de PLC, OPC UA, Modbus o SCADA. HMI Lite los envía desde el Sprint 11 (PLC) y el SCADA desde el Sprint 15, con autenticación de servicio y la idempotencia de este sprint.
- Pruebas: consumo manual rechazado en línea externa, corrección supervisada en línea externa, validación de consumo pendiente y consumo con origen ficticio `existing_scada` por el servicio interno.

## Fuera de alcance

- Valoración contable y costeo.
- Compras, ventas y logística completa.
- Integración automática con ERP.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar tipos de movimiento y política de saldo.
2. **Sesión 2:** Implementar ubicaciones, lotes, balances y movimientos.
3. **Sesión 3:** Implementar consumos ligados a ejecución.
4. **Sesión 4:** Implementar conciliación y excepciones.
5. **Sesión 5:** Implementar genealogía, UI y pruebas de concurrencia.
6. **Sesión 6:** Demostración de trazabilidad completa y aceptación.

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

