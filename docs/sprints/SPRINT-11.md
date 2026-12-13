# Sprint 11: Núcleo de HMI Lite y simulador

## Calendario

- Inicio: martes, 08 de junio de 2027.
- Cierre: sábado, 19 de junio de 2027.
- Sesiones: martes, 08 de junio de 2027; jueves, 10 de junio de 2027; sábado, 12 de junio de 2027; martes, 15 de junio de 2027; jueves, 17 de junio de 2027; sábado, 19 de junio de 2027.

## Objetivo

Crear el servicio edge independiente y probarlo sin PLC físico.

## Entregables

- Dispositivos, tags, scheduler, calidad, reconexión, caché local, simulador, diagnóstico y API local..

## Criterios de aceptación

- El servicio continúa sin interfaz.
- reinicia recuperando configuración.
- simulador permite pruebas deterministas.
- lectura no bloquea el servidor MES..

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
| 1 | martes, 08 de junio de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 10 de junio de 2027 | Implementación vertical inicial |
| 3 | sábado, 12 de junio de 2027 | Integración y demostración parcial |
| 4 | martes, 15 de junio de 2027 | Segunda parte y correcciones |
| 5 | jueves, 17 de junio de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 19 de junio de 2027 | Demostración, aceptación y retrospectiva |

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

