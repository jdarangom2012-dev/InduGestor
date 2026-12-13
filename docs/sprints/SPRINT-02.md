# Sprint 02: Identidad, acceso, permisos y auditoría

## Calendario

- Inicio: martes, 02 de febrero de 2027.
- Cierre: sábado, 13 de febrero de 2027.
- Sesiones: martes, 02 de febrero de 2027; jueves, 04 de febrero de 2027; sábado, 06 de febrero de 2027; martes, 09 de febrero de 2027; jueves, 11 de febrero de 2027; sábado, 13 de febrero de 2027.

## Objetivo

Proteger el sistema y registrar las acciones relevantes.

## Entregables

- Inicio de sesión.
- Recuperación.
- Roles y permisos por alcance.
- Sesiones.
- Auditoría inmutable.
- Política de contraseñas.

## Criterios de aceptación

- Un usuario solo accede a plantas autorizadas.
- Cambios sensibles quedan auditados.
- Pruebas de autorización cubren casos negativos.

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
| 1 | martes, 02 de febrero de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 04 de febrero de 2027 | Implementación vertical inicial |
| 3 | sábado, 06 de febrero de 2027 | Integración y demostración parcial |
| 4 | martes, 09 de febrero de 2027 | Segunda parte y correcciones |
| 5 | jueves, 11 de febrero de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 13 de febrero de 2027 | Demostración, aceptación y retrospectiva |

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

## Avance adelantado (13 de diciembre de 2026)

Entregado antes del sprint, con pruebas automatizadas:

- Inicio y cierre de sesión con usuario o correo.
- Recuperación de contraseña por correo y cambio de contraseña.
- Política de contraseñas, bloqueo por intentos fallidos y cambio obligatorio de clave temporal.
- Sesiones con vencimiento y protección CSRF.
- Auditoría inmutable de eventos de acceso.
- Roles base como grupos de Django.

Pendiente para el sprint: permisos por alcance (empresa, planta, línea), que dependen del modelo organizacional del Sprint 01, y auditoría de cambios de datos sensibles.
