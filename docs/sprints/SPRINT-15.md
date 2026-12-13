# Sprint 15: Integraciones ERP, SCADA y archivos

## Calendario

- Inicio: martes, 03 de agosto de 2027.
- Cierre: sábado, 14 de agosto de 2027.
- Sesiones: martes, 03 de agosto de 2027; jueves, 05 de agosto de 2027; sábado, 07 de agosto de 2027; martes, 10 de agosto de 2027; jueves, 12 de agosto de 2027; sábado, 14 de agosto de 2027.

## Objetivo

Conectar sistemas externos mediante adaptadores y contratos estables.

## Entregables

- API versionada, webhooks, JSON/CSV, importaciones, exportaciones, conector de referencia y monitoreo..

## Criterios de aceptación

- Errores son reintentables.
- cargas son idempotentes.
- contratos tienen ejemplos.
- ninguna integración escribe tablas internas directamente..

## Calidad obligatoria

- Pruebas automatizadas proporcionales al riesgo.
- Revisión arquitectónica antes de integrar.
- Migraciones reversibles o con plan explícito de recuperación.
- Accesibilidad básica y estados de carga, vacío, error y sin conexión.
- Documentación de API, configuración y decisiones relevantes.
- Sin secretos, direcciones PLC reales ni datos sensibles en el repositorio.

## Plan por sesión

| Sesión | Fecha | Resultado esperado |
| ---: | --- | --- |
| 1 | martes, 03 de agosto de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 05 de agosto de 2027 | Implementación vertical inicial |
| 3 | sábado, 07 de agosto de 2027 | Integración y demostración parcial |
| 4 | martes, 10 de agosto de 2027 | Segunda parte y correcciones |
| 5 | jueves, 12 de agosto de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 14 de agosto de 2027 | Demostración, aceptación y retrospectiva |

## Riesgos a revisar

- Dependencias externas o equipos físicos no disponibles.
- Cambios que afecten contratos entre MES y HMI Lite.
- Rendimiento, concurrencia y recuperación ante fallos.
- Seguridad de permisos, datos y escrituras industriales.

## Evidencia de cierre

- Enlace al pull request o commit aceptado.
- Resultado de pruebas.
- Capturas o demostración del flujo.
- Riesgos pendientes y decisión del orquestador.

