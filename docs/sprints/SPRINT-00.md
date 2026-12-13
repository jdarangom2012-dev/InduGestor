# Sprint 00: Fundación, marca y experiencia base

## Calendario

- Inicio: martes, 05 de enero de 2027.
- Cierre: sábado, 16 de enero de 2027.
- Sesiones: martes, 05 de enero de 2027; jueves, 07 de enero de 2027; sábado, 09 de enero de 2027; martes, 12 de enero de 2027; jueves, 14 de enero de 2027; sábado, 16 de enero de 2027.

## Objetivo

Aprobar la identidad del producto, las reglas de trabajo y el entorno reproducible.

## Entregables

- Arquitectura validada.
- Identidad visual v1.
- Repositorio y CI.
- Entornos de desarrollo.
- Definición de terminado.

## Criterios de aceptación

- La solución inicia localmente.
- Frontend y APIs responden.
- Decisiones quedan registradas.
- No existen secretos en Git.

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
| 1 | martes, 05 de enero de 2027 | Planeación, contratos y riesgos |
| 2 | jueves, 07 de enero de 2027 | Implementación vertical inicial |
| 3 | sábado, 09 de enero de 2027 | Integración y demostración parcial |
| 4 | martes, 12 de enero de 2027 | Segunda parte y correcciones |
| 5 | jueves, 14 de enero de 2027 | Pruebas, seguridad y documentación |
| 6 | sábado, 16 de enero de 2027 | Demostración, aceptación y retrospectiva |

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

## Decisiones tomadas

- 2026-12-12: nombre provisional confirmado como `InduGestor MES`.
- 2026-12-12: seleccionada la propuesta 3, monograma geométrico `IG`, como dirección oficial del logo.
- 2026-12-13: logo reconstruido en vector (v2) con variantes, favicon e iconos de aplicación; aprobado.
- 2026-12-13: interfaz con tema claro, oscuro y automático; formularios responsive como norma.
- 2026-12-13: indicador «Batches del turno»; «batch habilitado» significa batch en ejecución.
- 2026-12-13: la administración de Django usa Jazzmin.
- 2026-12-13: repositorio en GitHub con CI (lint, pruebas y build).
- 2026-12-13: se adelanta el inicio de sesión del Sprint 02 (ver [ADR-0003](../ADR/0003-autenticacion-sesion-csrf.md)).
