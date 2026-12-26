# Sprint 13: HMI configurable, alarmas y tendencias

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Permitir que ingeniería construya pantallas operativas sin desarrollar código por planta, manteniendo legibilidad y seguridad.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Ingeniero crea una pantalla con cuadrícula y widgets.
- Operador observa equipos, variables, alarmas y tendencias.
- Supervisor reconoce alarmas con comentario.
- Administrador publica una versión y puede regresar a la anterior.

## Pantallas y experiencia

- Biblioteca y editor de pantallas por cuadrícula.
- Lienzo con propiedades, alineación, capas simples y vista previa.
- Widgets: texto, valor, indicador, estado, barra, tanque, motor, bomba, válvula, imagen aprobada, tendencia y alarma.
- Gestión de versiones borrador/publicada/retirada.
- Centro de alarmas activas e histórico.
- Tendencias con rango y muestreo.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- HmiScreen y HmiScreenVersion con layout JSON versionado.
- WidgetDefinition: type, position, style tokens, bindings y visibility rule limitada.
- AlarmRule: tag, condition, thresholds, delay, hysteresis, severity, message.
- AlarmEvent append-only: activation, acknowledgment, return-to-normal.
- TrendDefinition y retention/downsampling policy.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- /api/local/v1/screens/ CRUD, clone, validate, publish, rollback.
- /api/local/v1/widget-types/ schema.
- /api/local/v1/alarms/rules y events; acknowledge.
- GET /api/local/v1/trends/?tags=&from=&to=&resolution=.
- WebSocket/SSE local para valores y alarmas.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- Editor usa cuadrícula; no permite código JavaScript personalizado.
- Pantalla publicada es inmutable; cambios crean versión.
- Bindings solo a tags existentes y compatibles con widget.
- Alarmas implementan histéresis y delay para evitar chatter.
- Reconocer no borra alarma; retorno a normal es evento independiente.
- Color nunca es único indicador; usar texto/icono/forma.
- Widgets de escritura no se habilitan hasta Sprint 14.

## Permisos y auditoría

- hmi.design, publish, operate, acknowledge_alarm y view_history.
- Publicar/rollback requiere ingeniería autorizada.
- Operador no modifica layout.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- Validación JSON y compatibilidad widget-tag.
- Publicación y rollback.
- Alarmas alta/baja/digital, delay, histéresis y chatter.
- Streaming y reconexión del navegador.
- Tendencias con downsampling.
- Responsive 1366x768, táctil y contraste.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Diseñar pantalla de tanque, mezclador y motor.
- Publicar y abrir en modo operador.
- Activar alarmas simuladas, reconocer y normalizar.
- Cambiar versión y hacer rollback.

## Decisiones de producto (aprobadas por Juan, 2026-12-26)

1. **Alcance.** Pantallas, alarmas y tendencias viven en el nodo HMI Lite y se ven en su consola local. Nada se envía al MES todavía (Sprint 14). No hay widgets de escritura.
2. **Roles locales.** Se agrega el rol Supervisor. Ingeniería diseña, publica, vuelve a una versión anterior y reconoce alarmas. Supervisor opera, reconoce alarmas y ve el histórico. Consulta opera y ve el histórico.
3. **Cuadrícula.** 24 columnas pensadas para 1366×768; cada widget con posición y tamaño en celdas y un orden de capas simple; máximo 200 widgets por pantalla. Sin código ni JavaScript del usuario.
4. **Widgets y estilo.** Texto, valor, indicador, estado, barra, tanque, motor, bomba, válvula, imagen, tendencia y alarma. Colores solo del sistema visual aprobado. La imagen se elige de una biblioteca fija de pictogramas incluida en el producto; no se suben archivos. Cada widget acepta solo tags de tipo compatible.
5. **Versiones.** Un borrador y versiones numeradas por pantalla. La versión publicada es inmutable; cambiarla crea un borrador. Volver atrás publica una copia de una versión anterior como versión nueva. Una sola versión publicada por pantalla; todo auditado.
6. **Visibilidad limitada.** Un widget se muestra u oculta solo según un tag sí/no; sin fórmulas.
7. **Alarmas.** Alta, baja y digital; retardo de 0 a 3.600 s; histéresis contra alarmas intermitentes; severidades crítica, alta, media y baja con icono y texto. Estados: activa sin reconocer, activa reconocida, normalizada sin reconocer y normal. Reconocer exige comentario y no borra la alarma; volver a la normalidad es un evento aparte. Con calidad mala la alarma no se evalúa y lo indica. Eventos inmutables, retenidos 90 días.
8. **Tendencias.** Desde las muestras del nodo, hasta 8 tags y hasta los 7 días de retención; máximo 1.000 puntos por tag conservando mínimo, máximo y promedio de cada tramo.
9. **Tiempo real.** Valores y alarmas por el canal en vivo (SSE) del Sprint 11. Si se corta, el navegador reintenta solo, muestra «Desconectado» y marca los valores como viejos hasta reconectar.
10. **Calidad y rendimiento.** Teclado y táctil, objetivos de al menos 44 px, contraste AA. Una pantalla de 100 widgets se actualiza cada segundo. 2.000 reglas de alarma con 5.000 tags dentro del presupuesto del Sprint 12.

## Fuera de alcance

- Editor vectorial libre o SCADA completo.
- Scripts de usuario.
- Control crítico o secuencias.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar widgets, tokens y esquema de layout.
2. **Sesión 2:** Implementar modelo/versiones/editor base.
3. **Sesión 3:** Implementar runtime y streaming.
4. **Sesión 4:** Implementar alarmas y reconocimiento.
5. **Sesión 5:** Implementar tendencias, accesibilidad y pruebas.
6. **Sesión 6:** Construir pantalla demostrativa y aceptar.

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

