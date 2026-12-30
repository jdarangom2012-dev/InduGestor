# ADR-0013: Conector de solo lectura con el SQL Server del cliente

- Estado: Aceptada
- Fecha: 2026-12-30
- Decide: Juan (dueño del producto), que pidió implementar la opción «InduGestor con PostgreSQL, conectado al SQL Server del cliente», configurable por empresa en Jazzmin
- Relacionado: ADR-0004 (PostgreSQL como única base transaccional), ADR-0010 (integraciones)

## Contexto

Muchas empresas tienen su ERP en SQL Server y no pueden publicar una API ni generar archivos. El ADR-0004 mantiene PostgreSQL como única base del MES y permite leer bases externas con condiciones. Falta el conector que las cumpla.

Esta es la etapa 1: **solo lectura** de órdenes, componentes, materiales y productos. Devolver producción y consumos (etapa 2) escribe en una base externa, así que necesita otro ADR y una aprobación aparte.

## Decisión

1. **Un tipo más de integración.** `IntegrationDefinition` tiene el tipo `sqlserver` (siempre de entrada, sin URL, secreto ni datos de salida; lo garantiza PostgreSQL). `SqlServerConnection` guarda el servidor, las vistas y qué columna es cada dato. Cada fila nueva o distinta entra por el mismo `services.receive` que la API y los archivos: misma idempotencia, validación, monitor, contenido cifrado, retención y traza.
2. **Se configura en Jazzmin, por empresa**, con el permiso `integrations.manage`. La API muestra el estado de las lecturas, permite probar, activar y desactivar, y nunca expone servidor, usuario ni vistas.
3. **Nunca hay SQL escrito por un usuario.** Se guardan nombres de vistas y columnas. El conector los valida, los pone entre corchetes y arma `SELECT TOP (n) [columnas] FROM [esquema].[vista]`. Solo acepta **vistas**: una tabla, otra base u otro servidor se rechazan.
4. **Usuario de solo lectura, comprobado.** Al probar, al activar y en cada lectura se verifica que el usuario no pueda insertar, cambiar ni borrar. Si puede, no se activa o se deja de leer.
5. **Contraseña cifrada en la base** con AES-256-GCM y `IMPORT_FILES_KEY`, atada a la conexión, el servidor, el puerto y el usuario. No se vuelve a mostrar y cambiar cualquiera de esos datos obliga a escribirla otra vez; así nadie puede apuntar la conexión a un servidor propio para obtenerla. Se aparta de `env:NOMBRE` (ADR-0010) porque la configuración es por empresa y sin tocar el servidor.
6. **Conexión siempre cifrada** (`encryption=require`), con límites: 8 s para conectar, 30 s por consulta, 5000 filas por vista (hasta 20.000), 4000 caracteres por celda y 40 s de proceso por vuelta; lo que falte sigue al minuto siguiente. Si una vista trae más filas que el límite, no se procesa un pedazo: la lectura falla y lo dice.
7. **Corre en el programador** (`run_integrations`), nunca en una petición HTTP. «Leer ahora» solo adelanta el turno. La excepción es **«Probar conexión»**, que corre en la petición porque el usuario espera la respuesta: usa 5 s por consulta, 15 s como tope para empezar otra y no trae datos.
8. **Solo se procesa lo que cambia.** `SqlServerRecord` guarda la huella del último contenido de cada registro. Lo que desaparece de la vista no se borra ni se cancela en el MES. Un rechazo por un código que no existía se reintenta solo, como máximo una vez por hora y hasta 8 veces.
9. **Las órdenes llegan en borrador.** Una orden que ya no está en borrador no cambia; el intento queda rechazado y visible en el monitor.
10. **Auditoría.** Cada lectura queda en `SqlServerRun` (origen, quién la pidió, conteos, resultado y `correlation_id`; 90 días). Las que traen cambios, cambian de resultado o fueron pedidas a mano quedan además en la auditoría como `integrations.sql_read`; así una lectura sin novedad cada 5 minutos no la llena.
11. **Fallos aislados.** Un servidor caído alarga su propio intervalo (hasta 1 hora). La lectura va después de las entregas de salida de esa vuelta.

### Controlador

`pymssql` 2.4.8 (LGPL): un solo paquete con binarios para Linux y Windows, sin instalar un controlador ODBC en la imagen. Se descartaron `mssql-python` (arrastra unas diez dependencias de Azure), `pyodbc` (necesita el controlador del sistema) y `python-tds` (no cifra sin una autoridad certificadora configurada).

## Consecuencias

- El cliente crea las vistas y el usuario. El MES no depende de las tablas del ERP y un cambio interno del ERP se resuelve en la vista.
- **Limitación aceptada:** la conexión va cifrada, pero no se comprueba la identidad del servidor con su certificado. Un atacante dentro de la red podría suplantarlo. Se mitiga con la red de planta y el usuario de solo lectura; comprobar el certificado queda pendiente.
- **Limitación:** una instancia con nombre (`SERVIDOR\INSTANCIA`) se usa por su puerto fijo.
- Cambiar `IMPORT_FILES_KEY` obliga a escribir de nuevo las contraseñas.
- La instalación de desarrollo con Docker suma el servicio `scheduler`, igual que producción.
