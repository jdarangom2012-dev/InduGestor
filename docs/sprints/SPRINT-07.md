# Sprint 07: Ejecución, lotes y terminal de planta

## Calendario

- Inicio: martes, 13 de abril de 2027.
- Cierre: sábado, 24 de abril de 2027.
- Sesiones: martes, 13 de abril de 2027; jueves, 15 de abril de 2027; sábado, 17 de abril de 2027; martes, 20 de abril de 2027; jueves, 22 de abril de 2027; sábado, 24 de abril de 2027.

## Objetivo

Registrar la ejecución real de una orden desde una interfaz apta para operación.

## Entregables

- Inicio, pausa, reanudación, cierre, lote, turno, operador, cantidades buenas y rechazadas.
- terminal responsiva..

## Criterios de aceptación

- La interfaz funciona con teclado y táctil.
- cada evento tiene hora y actor.
- una orden no se ejecuta simultáneamente sin autorización..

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
| 1 | martes, 13 de abril de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 15 de abril de 2027 | Implementación vertical inicial |
| 3 | sábado, 17 de abril de 2027 | Integración y demostración parcial |
| 4 | martes, 20 de abril de 2027 | Segunda parte y correcciones |
| 5 | jueves, 22 de abril de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 24 de abril de 2027 | Demostración, aceptación y retrospectiva |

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

