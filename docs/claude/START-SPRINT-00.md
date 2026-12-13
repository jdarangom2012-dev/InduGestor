# Orden de inicio para Claude: Sprint 00

## Instrucción

Comienza el Sprint 00 de InduGestor MES. Lee, en este orden:

1. `README.md`.
2. `docs/CLAUDE-EXECUTION-GUIDE.md`.
3. `docs/ARCHITECTURE.md`.
4. `docs/TECHNOLOGY.md`.
5. `docs/DESIGN-SYSTEM.md`.
6. `docs/ADR/0001-python-django-react.md`.
7. `docs/ADR/0002-logo-monograma-ig.md`.
8. `docs/sprints/SPRINT-00.md`.

No modifiques el logo aprobado. Trabaja únicamente dentro de la arquitectura Django, React, PostgreSQL y HMI Lite Python ya definida.

## Resultado esperado de la primera entrega

- Backend Django instalable y ejecutable.
- Configuración completa y segura mediante `.env`.
- PostgreSQL conectado.
- Endpoints `health`, `ready` y metadatos versionados.
- Frontend React consumiendo el estado del backend sin datos sensibles.
- Dashboard existente conservado y con estados conectado/desconectado.
- Dockerfiles y Compose para desarrollo reproducible.
- Pruebas mínimas de backend y build frontend.
- CI que ejecute calidad, pruebas y compilación.
- Procedimiento de instalación y ejecución actualizado.

## Antes de editar

Entrega un plan breve que identifique:

- Archivos actuales que reutilizarás.
- Archivos nuevos.
- Migraciones previstas.
- Pruebas que crearás.
- Riesgos o contradicciones encontradas.

No pidas confirmación si el trabajo está expresamente cubierto por Sprint 00. Escala únicamente decisiones que cambien arquitectura, seguridad, alcance o identidad.

## Comandos de verificación mínimos

```powershell
python -m compileall backend hmi-lite/src
python backend/manage.py check
python backend/manage.py test
npm --prefix frontend ci
npm --prefix frontend run build
docker compose -f infra/compose.yaml config
```

Si un comando no puede ejecutarse por una dependencia ausente, documenta el bloqueo y valida todo lo demás. No declares una prueba como aprobada sin haberla ejecutado.

## Formato de cierre

Usa exactamente estas secciones:

1. Resultado.
2. Historias y criterios completados.
3. Archivos modificados.
4. Migraciones y contratos.
5. Pruebas ejecutadas y resultados.
6. Demostración.
7. Riesgos y trabajo pendiente.
