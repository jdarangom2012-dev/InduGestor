# Sprint 08: Consumos, inventario y trazabilidad

## Calendario

- Inicio: martes, 27 de abril de 2027.
- Cierre: sábado, 08 de mayo de 2027.
- Sesiones: martes, 27 de abril de 2027; jueves, 29 de abril de 2027; sábado, 01 de mayo de 2027; martes, 04 de mayo de 2027; jueves, 06 de mayo de 2027; sábado, 08 de mayo de 2027.

## Objetivo

Relacionar materiales consumidos con producto terminado y lotes de origen.

## Entregables

- Consumos manuales y automáticos, devoluciones, ajustes, genealogía, inventario operativo y conciliación..

## Criterios de aceptación

- Se puede rastrear hacia atrás y adelante.
- movimientos balancean.
- correcciones crean contramovimientos y auditoría..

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
| 1 | martes, 27 de abril de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 29 de abril de 2027 | Implementación vertical inicial |
| 3 | sábado, 01 de mayo de 2027 | Integración y demostración parcial |
| 4 | martes, 04 de mayo de 2027 | Segunda parte y correcciones |
| 5 | jueves, 06 de mayo de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 08 de mayo de 2027 | Demostración, aceptación y retrospectiva |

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

