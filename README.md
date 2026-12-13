# InduGestor MES

Plataforma MES web, multiempresa y multisede para plantas industriales. La solución separa la gestión de manufactura del acceso a los PLC:

- `backend/`: servidor central Django y API.
- `frontend/`: interfaz React + TypeScript + Tailwind CSS.
- `hmi-lite/`: servicio edge Python para PLC, tags, alarmas y operación local.
- `infra/`: servicios de desarrollo y despliegue.
- `docs/`: decisiones de arquitectura y especificaciones.
- `Documentos/`, `Style_Guide/`, `Logos/`: material funcional y de marca. Los volcados SQL de la versión anterior se conservan solo en local (no se versionan porque contienen datos reales).

## Principios

1. El navegador nunca se conecta directamente a PostgreSQL ni a un PLC.
2. Django concentra autenticación, permisos, reglas MES y auditoría.
3. HMI Lite es el único componente autorizado para comunicarse con PLC.
4. El PLC conserva interlocks, control determinístico y seguridad funcional.
5. HMI Lite continúa capturando datos durante una desconexión y sincroniza posteriormente.
6. Los protocolos industriales se implementan como adaptadores intercambiables.

## Estado

Base arquitectónica, identidad visual v2, interfaz base (tema claro/oscuro, formularios responsive) e inicio de sesión con recuperación de contraseña y auditoría. El modelo de dominio MES empieza en el Sprint 01.

## Desarrollo local

```bash
cp .env.example .env                     # completa POSTGRES_PASSWORD y DJANGO_SECRET_KEY
docker compose --env-file .env -f infra/compose.yaml up -d   # PostgreSQL y Redis en 127.0.0.1
cd backend && python manage.py migrate && python manage.py createsuperuser && python manage.py runserver
cd frontend && npm install && npm run dev  # /api se reenvía a Django en :8000
```

## Plan 2027

- [Plan maestro](docs/PROJECT-PLAN-2027.md)
- [Cronograma de sesiones](docs/SCHEDULE-2027.md)
- [Sistema visual](docs/DESIGN-SYSTEM.md)
- [Arquitectura](docs/ARCHITECTURE.md) y [API de acceso](docs/API-AUTH.md)
- [Sprints](docs/sprints/)

El calendario contempla trabajo los martes, jueves y sábados desde el 5 de enero hasta el 11 de septiembre de 2027. No excluye festivos; cualquier cambio se registra en el cronograma y en el sprint afectado.
