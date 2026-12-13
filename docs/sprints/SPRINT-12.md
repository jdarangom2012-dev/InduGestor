# Sprint 12: Drivers industriales iniciales

## Calendario

- Inicio: martes, 22 de junio de 2027.
- Cierre: sábado, 03 de julio de 2027.
- Sesiones: martes, 22 de junio de 2027; jueves, 24 de junio de 2027; sábado, 26 de junio de 2027; martes, 29 de junio de 2027; jueves, 01 de julio de 2027; sábado, 03 de julio de 2027.

## Objetivo

Implementar protocolos prioritarios con una interfaz común.

## Entregables

- Modbus TCP y OPC UA.
- lecturas agrupadas.
- tipos de datos.
- escalado.
- reconexión.
- matriz de compatibilidad..

## Criterios de aceptación

- Pruebas con simuladores pasan.
- un fallo de dispositivo queda aislado.
- no se consulta la base por cada lectura..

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
| 1 | martes, 22 de junio de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 24 de junio de 2027 | Implementación vertical inicial |
| 3 | sábado, 26 de junio de 2027 | Integración y demostración parcial |
| 4 | martes, 29 de junio de 2027 | Segunda parte y correcciones |
| 5 | jueves, 01 de julio de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 03 de julio de 2027 | Demostración, aceptación y retrospectiva |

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

