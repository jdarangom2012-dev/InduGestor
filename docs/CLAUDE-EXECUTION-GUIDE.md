# Guía obligatoria de ejecución para Claude

## Autoridad y responsabilidades

- Juan es el orquestador, Product Owner y responsable de aceptar alcance y prioridades.
- Claude es el arquitecto y el desarrollador desde el 22 de diciembre de 2026: define fronteras, contratos y estándares, implementa el sprint vigente y deja en cada PR una revisión arquitectónica escrita, sin inventar decisiones de producto.
- Ningún PR se fusiona sin la autorización expresa de Juan («autorizo fusionar el PR N») y sin que terminen en verde todos los jobs de CI.

Cuando exista contradicción, detener la parte afectada y documentar la pregunta. No resolver ambigüedades modificando silenciosamente arquitectura, reglas industriales o permisos.

## Orden de lectura antes de programar

1. `README.md`.
2. `docs/ARCHITECTURE.md`.
3. `docs/TECHNOLOGY.md`.
4. `docs/DESIGN-SYSTEM.md`.
5. Todos los ADR aceptados.
6. Documento del sprint vigente.
7. Código y pruebas de los módulos que serán modificados.

## Fronteras que no se negocian dentro de un sprint

- React no consulta directamente PostgreSQL ni PLC.
- Django no ejecuta ciclos de lectura PLC en solicitudes HTTP.
- HMI Lite Python es el único componente que se comunica directamente con PLC.
- El PLC conserva PID, secuencias, interlocks, protecciones y parada de emergencia.
- HMI Lite no escribe directamente en tablas privadas del MES.
- Las escrituras PLC están deshabilitadas por defecto.
- El logo aprobado no se rediseña ni se reemplaza sin orden expresa del orquestador.
- No se almacenan secretos, contraseñas o direcciones reales de clientes en Git.

## Flujo de implementación

1. Confirmar dependencias y criterios del sprint.
2. Presentar un plan corto por capas: datos, dominio, API, interfaz y pruebas.
3. Implementar una historia vertical pequeña que funcione de extremo a extremo.
4. Agregar pruebas con cada regla, no al final.
5. Mantener migraciones pequeñas y revisables.
6. Ejecutar lint, type-check, pruebas y build antes de solicitar revisión.
7. Actualizar OpenAPI, documentación y datos semilla.
8. Entregar evidencia contra cada criterio de aceptación.

## Normas de datos y API

- UUID para identificadores públicos.
- UTC en almacenamiento; convertir según zona horaria de planta al presentar.
- `Decimal` para cantidades, pesos, porcentajes y conversiones; no usar float para reglas productivas.
- Restricciones críticas también en PostgreSQL.
- Operaciones compuestas dentro de transacciones.
- Eventos históricos importantes son append-only; corregir mediante eventos compensatorios.
- Errores API incluyen `code`, `message`, `fields` y `correlation_id`.
- Listados grandes usan paginación, filtros e índices.
- Toda API pública vive bajo `/api/v1/` y se documenta.

## Seguridad

- Autorizar en backend cada operación y cada alcance organizacional.
- Probar casos 401, 403 y aislamiento entre empresas/plantas.
- Ocultar un botón no equivale a autorización.
- Redactar secretos y datos sensibles en logs y auditoría.
- Validar tamaño, extensión y contenido de archivos.
- Acciones sensibles requieren motivo, actor y auditoría.
- Nunca ejecutar código, SQL o expresiones arbitrarias proporcionadas desde la interfaz.

## Interfaz

- Utilizar los tokens y fuentes del sistema visual.
- Componentes táctiles de al menos 48 px en terminales de operación.
- No depender solo del color para estados.
- Incluir carga, vacío, error, sin permiso, sin conexión y datos obsoletos.
- Mantener filtros en URL cuando el usuario deba compartir o recuperar una consulta.
- No colocar datos ficticios dentro de componentes productivos; usar fixtures o API simulada claramente identificada.

## Pruebas y evidencia

La entrega mínima incluye:

- Pruebas unitarias de reglas.
- Pruebas de API y permisos.
- Pruebas de integración con PostgreSQL.
- Build y type-check de React.
- Pruebas E2E de flujos críticos cuando exista interfaz.
- Evidencia de concurrencia, rendimiento, desconexión o recuperación cuando el sprint lo exija.
- Comandos exactos ejecutados y resultado resumido.

No se permite marcar una prueba como aprobada si no se ejecutó.

## Formato de entrega

Claude debe responder con:

1. Resultado logrado.
2. Historias y criterios completados.
3. Archivos y migraciones modificados.
4. Pruebas ejecutadas y resultados.
5. Evidencia o pasos de demostración.
6. Supuestos y decisiones tomadas.
7. Riesgos, deuda y elementos no realizados.

## Bloqueadores

Detener y escalar cuando falte una decisión que cambie reglas de negocio, se requiera acceso a un sistema externo, exista riesgo de pérdida de datos, se necesite un protocolo no aprobado o la solución propuesta contradiga una frontera arquitectónica.
