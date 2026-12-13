# Sprint 17: Endurecimiento, piloto y liberación

## Calendario

- Inicio: martes, 31 de agosto de 2027.
- Cierre: sábado, 11 de septiembre de 2027.
- Sesiones: martes, 31 de agosto de 2027; jueves, 02 de septiembre de 2027; sábado, 04 de septiembre de 2027; martes, 07 de septiembre de 2027; jueves, 09 de septiembre de 2027; sábado, 11 de septiembre de 2027.

## Objetivo

Validar seguridad, recuperación, rendimiento y uso real antes del lanzamiento.

## Entregables

- Pruebas E2E, carga, seguridad, backups, restauración, instaladores, monitoreo, manuales, capacitación y piloto..

## Criterios de aceptación

- Restauración demostrada.
- vulnerabilidades críticas en cero.
- piloto acepta flujos prioritarios.
- existe plan de reversión y soporte..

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
| 1 | martes, 31 de agosto de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 02 de septiembre de 2027 | Implementación vertical inicial |
| 3 | sábado, 04 de septiembre de 2027 | Integración y demostración parcial |
| 4 | martes, 07 de septiembre de 2027 | Segunda parte y correcciones |
| 5 | jueves, 09 de septiembre de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 11 de septiembre de 2027 | Demostración, aceptación y retrospectiva |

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

