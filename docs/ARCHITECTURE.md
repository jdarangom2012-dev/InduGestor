# Arquitectura oficial

## Contexto

InduGestor es un MES web centralizado. Varios usuarios acceden al mismo servidor mediante la red de la empresa. La base de datos no se instala en cada cliente y nunca se expone directamente a los navegadores.

```text
Usuarios -> React -> Django API -> PostgreSQL
                         ^
                         |
                    HMI Lite Python -> PLC
```

## Componentes

### InduGestor MES

- Django: autenticación, autorización, reglas MES, auditoría y API.
- React + TypeScript: interfaz web adaptable.
- Tailwind CSS: sistema visual y componentes.
- PostgreSQL: fuente central de verdad y única base transaccional ([ADR-0004](ADR/0004-postgresql-unica-base-transaccional.md)). SQL Server, Oracle, SAP y otros motores son sistemas externos.
- Redis: caché, coordinación y trabajos asíncronos; no es fuente de verdad.
- Worker asíncrono: reportes, importaciones, notificaciones y tareas prolongadas.
- WebSocket/SSE: actualización de paneles en tiempo real cuando sea necesario.

### InduGestor HMI Lite

- Servicio independiente escrito en Python.
- Se instala cerca de los PLC, no en cada puesto administrativo.
- Mantiene dispositivos, tags, ciclos de lectura, escrituras autorizadas, alarmas y cola local.
- Expone valores normalizados al MES mediante contratos versionados.
- Usa adaptadores para protocolos y marcas distintas.
- Ningún fallo del MES o de la interfaz debe detener la lectura local o el PLC.

### PLC

El PLC conserva secuencias, PID, interlocks, paradas de emergencia y cualquier función determinística o de seguridad. HMI Lite solicita acciones; el PLC decide si las condiciones permiten ejecutarlas.

## Acceso y auditoría

- Sesión de Django con cookie HttpOnly y token CSRF ([ADR-0003](ADR/0003-autenticacion-sesion-csrf.md)); contrato en [API-AUTH.md](API-AUTH.md).
- Usuario propio `accounts.User`; roles base como grupos (Administrador, Supervisor, Operario, Calidad).
- Auditoría inmutable de acciones sensibles en `apps.audit`.
- Administración web con Jazzmin en `/admin/`, solo para usuarios de personal.

## Fronteras obligatorias

- React no accede directamente a PostgreSQL.
- React no accede directamente al PLC.
- Django no ejecuta ciclos de lectura PLC dentro de peticiones HTTP.
- HMI Lite no escribe directamente en tablas internas del MES.
- HMI Lite no se conecta al ERP.
- Los sistemas externos entran por el pipeline de importación con staging (archivos en el Sprint 06; API, ODBC, SFTP o middleware en el Sprint 15). Las conexiones SQL externas son de solo lectura, a vistas o procedimientos permitidos, y corren en workers, nunca dentro de una solicitud HTTP ([ADR-0004](ADR/0004-postgresql-unica-base-transaccional.md)).
- Las escrituras PLC están deshabilitadas por defecto y requieren lista blanca, permisos y auditoría.
- Agregar un tag de un protocolo existente es configuración; agregar un protocolo nuevo requiere un adaptador.

## Despliegues previstos

1. Servidor local: Django, React, PostgreSQL y servicios centrales en la empresa.
2. Híbrido: servidor local por planta y consolidación corporativa.
3. Central: servidor corporativo y nodos HMI Lite en cada planta.

El cliente puede usar un navegador o una ventana de escritorio ligera que únicamente carga la URL del servidor.
