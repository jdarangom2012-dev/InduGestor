# Arquitectura oficial

## Contexto

InduGestor es un MES web centralizado. Varios usuarios acceden al mismo servidor mediante la red de la empresa. La base de datos no se instala en cada cliente y nunca se expone directamente a los navegadores.

```text
Usuarios -> React -> Django API -> SQL Server
                         |
                         +-> Adaptador de ejecucion -> SCADA existente -> PLC
                         |
                         +-> HMI Lite Python --------------------------> PLC
```

## Componentes

### InduGestor MES

- Django: autenticación, autorización, reglas MES, auditoría y API.
- React + TypeScript: interfaz web adaptable.
- Tailwind CSS: sistema visual y componentes.
- SQL Server: fuente central de verdad y única base transaccional, en una base propia de InduGestor ([ADR-0014](ADR/0014-sql-server-como-base-de-indugestor.md)). El conector con SQL Server se configura por empresa en Jazzmin ([ADR-0013](ADR/0013-conector-sql-server-solo-lectura.md), [guía](SQLSERVER.md)). ERP, SCADA y otros motores (SQL Server, Oracle, SAP) son sistemas externos.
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

### Integracion con SCADA existente

Aplica [ADR-0004](ADR/0004-postgresql-unica-base-transaccional.md).

- Cuando la planta ya dispone de SCADA (por ejemplo, InTouch), el SCADA conserva la propiedad de la comunicacion con el PLC. HMI Lite no se instala para duplicar esa funcion.
- InduGestor recibe y normaliza las ordenes procedentes del ERP, aplica las reglas MES y publica comandos de produccion mediante un adaptador versionado.
- El adaptador admite, segun la infraestructura del cliente, intercambio por base de datos, API o mensajeria. En instalaciones heredadas puede existir una base de integracion SQL Server aunque PostgreSQL siga siendo la fuente de verdad del MES.
- Para integracion por base de datos se exponen tablas y vistas de contrato en un esquema o base dedicados. El SCADA nunca consulta ni modifica tablas internas de InduGestor.
- El SCADA confirma la recepcion y devuelve estados, consumos, cantidades, lotes, tiempos y errores por contratos de entrada controlados. Un worker valida e incorpora esos eventos al MES; no se escriben directamente en el nucleo.
- Todo mensaje lleva identificador idempotente, version de contrato, fecha UTC, empresa, planta y correlacion. Los reintentos no duplican ordenes ni eventos.
- Una orden no se considera ejecutada solo porque fue publicada. Los estados `publicada`, `aceptada`, `iniciada`, `terminada` y `rechazada` se confirman explicitamente por el sistema de ejecucion y llegan con el adaptador; mientras no exista, el mensaje queda pendiente de integracion, sin transmitir.

### PLC

El PLC conserva secuencias, PID, interlocks, paradas de emergencia y cualquier función determinística o de seguridad. HMI Lite solicita acciones; el PLC decide si las condiciones permiten ejecutarlas.

## Acceso y auditoría

- Sesión de Django con cookie HttpOnly y token CSRF ([ADR-0003](ADR/0003-autenticacion-sesion-csrf.md)); contrato en [API-AUTH.md](API-AUTH.md).
- Usuario propio `accounts.User`; roles base como grupos (Administrador, Supervisor, Operario, Calidad).
- Auditoría inmutable de acciones sensibles en `apps.audit`.
- Administración web con Jazzmin en `/admin/`, solo para usuarios de personal.

## Fronteras obligatorias

- React no accede directamente a la base de datos.
- React no accede directamente al PLC.
- Django no ejecuta ciclos de lectura PLC dentro de peticiones HTTP.
- HMI Lite no escribe directamente en tablas internas del MES.
- Ningun SCADA, ERP, adaptador o base externa escribe directamente en tablas internas del MES.
- HMI Lite no se conecta al ERP.
- Las conexiones SQL a fuentes externas (ERP u otras bases del cliente) son de solo lectura, a vistas o procedimientos permitidos, y corren en workers, nunca dentro de peticiones HTTP. Hacia el SCADA solo se escribe en la base o esquema dedicado de integracion ([ADR-0004](ADR/0004-postgresql-unica-base-transaccional.md)).
- Las vistas de integracion son contratos de compatibilidad y no sustituyen la API ni convierten las tablas internas en una interfaz publica.
- Las escrituras PLC están deshabilitadas por defecto y requieren lista blanca, permisos y auditoría.
- Agregar un tag de un protocolo existente es configuración; agregar un protocolo nuevo requiere un adaptador.

## Despliegues previstos

1. Servidor local: Django, React, SQL Server y servicios centrales en la empresa.
2. Híbrido: servidor local por planta y consolidación corporativa.
3. Central: servidor corporativo y nodos HMI Lite en cada planta.

El cliente puede usar un navegador o una ventana de escritorio ligera que únicamente carga la URL del servidor.
