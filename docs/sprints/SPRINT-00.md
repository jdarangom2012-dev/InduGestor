# Sprint 00: Fundación, arquitectura y experiencia base

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Dejar una solución reproducible, segura y verificable que conecte React, Django y PostgreSQL, con reglas de trabajo suficientes para que todos los módulos posteriores mantengan la misma arquitectura.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como desarrollador, puedo preparar el entorno con un solo procedimiento documentado.
- Como revisor, puedo ejecutar análisis, pruebas y compilación antes de aceptar cambios.
- Como usuario, veo una aplicación coherente con la identidad aprobada en escritorio y móvil.
- Como administrador técnico, puedo comprobar por endpoints separados si el proceso y la base de datos están disponibles.

## Funcionalidad y pantallas

- Shell principal: menú lateral, encabezado, selector de planta, perfil y área de contenido.
- Dashboard demostrativo: KPIs, estado de líneas, órdenes recientes y estado de HMI Lite.
- Página técnica de error y estados visuales: cargando, vacío, sin conexión, sin permiso y error inesperado.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- Sin entidades de negocio definitivas. Solo configuración, metadatos de versión y convenciones de identificadores UUID.
- Variables de entorno para PostgreSQL, Django, CORS, CSRF, URL de API y modo de ejecución.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- GET /api/v1/health/: confirma que Django está vivo; público; no consulta dependencias.
- GET /api/v1/ready/: confirma acceso a PostgreSQL; protegido para red interna en producción.
- GET /api/v1/meta/: versión, entorno, zona horaria y hash de compilación; nunca devuelve secretos.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- React nunca consulta PostgreSQL ni PLC directamente.
- Toda API funcional vive bajo /api/v1/.
- Configuración sensible solo mediante variables de entorno o almacén de secretos.
- El logo aprobado permanece congelado; se utilizan los SVG existentes sin reinterpretación.
- Zona horaria predeterminada America/Bogota y almacenamiento temporal en UTC.
- Frontend debe funcionar a 390 px, 1366x768 y 1920x1080 sin desbordamiento horizontal.

## Permisos y auditoría

- Health puede ser público; readiness y metadatos detallados se limitan por ambiente.
- Ningún usuario anónimo accede a funciones MES, salvo login y recuperación futura.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Django system check y migraciones en limpio.
- Prueba de health sin autenticación y readiness con PostgreSQL.
- Build TypeScript/Tailwind sin errores.
- Prueba responsive del shell y navegación por teclado.
- Escaneo de secretos y verificación de que .env no está versionado.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Levantar PostgreSQL, backend y frontend desde equipo limpio.
- Abrir dashboard en escritorio y móvil.
- Desconectar backend y demostrar estado visual degradado.
- Mostrar CI pasando y documentación de instalación.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- Autenticación completa, maestros industriales y lógica real de producción.
- Conexión PLC o HMI funcional.
- Datos reales de clientes.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Cerrar estructura del repositorio, convenciones y ADR pendientes.
2. **Sesión 2:** Completar Django, API de salud, PostgreSQL y variables de entorno.
3. **Sesión 3:** Completar shell React, componentes base y conexión controlada con API.
4. **Sesión 4:** Crear contenedores, scripts de desarrollo y datos demostrativos estáticos.
5. **Sesión 5:** Agregar CI, pruebas, seguridad básica y documentación operativa.
6. **Sesión 6:** Demostración completa, correcciones, retrospectiva y aceptación.

## Criterio de terminado

- Todas las historias y reglas demostradas.
- Migraciones aplican en base vacía y actualización.
- API y UI usan permisos de backend.
- Pruebas pasan localmente y en CI.
- Documentación, OpenAPI y decisiones actualizadas.
- Revisión arquitectónica sin hallazgos críticos.
- Aceptación expresa del orquestador.

## Entrega de Claude

1. Resumen funcional.
2. Archivos y migraciones modificados.
3. Decisiones y supuestos.
4. Comandos ejecutados y resultados.
5. Evidencia de criterios de aceptación.
6. Riesgos, deuda y trabajo no realizado.

