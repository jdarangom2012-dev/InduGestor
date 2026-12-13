# Sprint 04: Recursos, equipos y configuración industrial

## Calendario

- Inicio: martes, 02 de marzo de 2027.
- Cierre: sábado, 13 de marzo de 2027.
- Sesiones: martes, 02 de marzo de 2027; jueves, 04 de marzo de 2027; sábado, 06 de marzo de 2027; martes, 09 de marzo de 2027; jueves, 11 de marzo de 2027; sábado, 13 de marzo de 2027.

## Objetivo

Modelar los activos donde ocurre el proceso y preparar la integración de datos.

## Entregables

- Equipos, capacidades, estados, jerarquías, dispositivos edge y asociación lógica con tags..

## Criterios de aceptación

- Cada equipo pertenece a una ubicación.
- configuración se versiona.
- credenciales industriales no aparecen en respuestas ni logs..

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
| 1 | martes, 02 de marzo de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 04 de marzo de 2027 | Implementación vertical inicial |
| 3 | sábado, 06 de marzo de 2027 | Integración y demostración parcial |
| 4 | martes, 09 de marzo de 2027 | Segunda parte y correcciones |
| 5 | jueves, 11 de marzo de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 13 de marzo de 2027 | Demostración, aceptación y retrospectiva |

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

