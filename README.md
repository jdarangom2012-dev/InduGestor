# InduGestor MES

Plataforma MES web, multiempresa y multisede para plantas industriales. La solución separa la gestión de manufactura del acceso a los PLC:

- `backend/`: servidor central Django y API.
- `frontend/`: interfaz React + TypeScript + Tailwind CSS.
- `hmi-lite/`: servicio edge Python para PLC, tags, alarmas y operación local.
- `infra/`: servicios de desarrollo y despliegue.
- `docs/`: decisiones de arquitectura y especificaciones.
- `Documentos/`, `Style_Guide/`, `Logos/`: material funcional y de marca. Los volcados SQL de la versión anterior se conservan solo en local (no se versionan porque contienen datos reales).

## Principios

1. El navegador nunca se conecta directamente a la base de datos ni a un PLC.
2. Django concentra autenticación, permisos, reglas MES y auditoría.
3. HMI Lite es el único componente autorizado para comunicarse con PLC.
4. El PLC conserva interlocks, control determinístico y seguridad funcional.
5. HMI Lite continúa capturando datos durante una desconexión y sincroniza posteriormente.
6. Los protocolos industriales se implementan como adaptadores intercambiables.

## Estado

Base arquitectónica, identidad visual v2, interfaz base (tema claro/oscuro, formularios responsive) e inicio de sesión con recuperación de contraseña y auditoría (Sprint 00).

Sprint 01 (en revisión): maestros organizacionales **Empresa › Sede › Planta › Área › Línea de producción** y **Turnos** por planta, con alcance por empresa y planta, selector global de contexto, vista jerárquica, borrado lógico y auditoría. Entrega: [docs/claude/SPRINT-01-ENTREGA.md](docs/claude/SPRINT-01-ENTREGA.md).

## Desarrollo local

Procedimiento completo, variables y verificaciones: [docs/INSTALL.md](docs/INSTALL.md).

```bash
cp .env.example .env    # completa DJANGO_SECRET_KEY y DB_PASSWORD
# La base vive en SQL Server; créala la primera vez con prepare_database (docs/INSTALL.md).
# La aplicación en contenedores (Redis, Django y React):
docker compose --env-file .env -f infra/compose.yaml --profile app up -d --build --wait
docker compose --env-file .env -f infra/compose.yaml --profile app exec backend python manage.py create_demo_user
# Frontend en http://localhost:5173 · API en http://localhost:8000/api/v1/health/
```

Endpoints técnicos: `/api/v1/health/`, `/api/v1/ready/` y `/api/v1/meta/` ([OpenAPI](docs/openapi/openapi-v1.yaml)).

## Plan 2027

- [Plan maestro](docs/PROJECT-PLAN-2027.md)
- [Cronograma de sesiones](docs/SCHEDULE-2027.md)
- [Sistema visual](docs/DESIGN-SYSTEM.md)
- [Arquitectura](docs/ARCHITECTURE.md) y [API de acceso](docs/API-AUTH.md)
- [Sprints](docs/sprints/)
- [Guía de ejecución para Claude](docs/CLAUDE-EXECUTION-GUIDE.md)

El calendario contempla trabajo los martes, jueves y sábados desde el 5 de enero hasta el 11 de septiembre de 2027. No excluye festivos; cualquier cambio se registra en el cronograma y en el sprint afectado.
