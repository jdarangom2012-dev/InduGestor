# ADR-0014: SQL Server como única base de InduGestor

- Estado: Aceptada
- Fecha: 2026-12-30
- Decide: Juan (dueño del producto): «la idea es no tener dos bases de datos, que todo quede en una sola»
- Reemplaza: punto 1 del ADR-0004 (PostgreSQL como única base transaccional). Lo demás del ADR-0004 sigue vigente: ERP y SCADA son sistemas externos y no comparten la base del MES.

## Contexto

La mayoría de los clientes ya tiene SQL Server: su gente lo conoce, lo respalda y lo licencia. Pedirles además PostgreSQL en Docker agrega un motor que nadie en la planta administra. Todavía no hay datos reales, así que el cambio no exige migrar información.

## Decisión

1. **SQL Server 2019 o posterior es la única base de InduGestor.** No se mantienen dos motores.
2. **Base y usuario propios** dentro del servidor del cliente. Nunca se comparten tablas con el ERP ni se usa `sa`. Los crea `manage.py prepare_database`, que no borra nada.
3. **Se arranca desde cero.** Las migraciones anteriores se reemplazan por un conjunto nuevo. No se convierten datos de PostgreSQL.
4. **Motor propio `apps.common.db.sqlserver`** sobre `mssql-django`, con lo que ese paquete no resuelve:
   - Intercalación `Latin1_General_100_CI_AS_SC`: los únicos sobre `Lower(campo)` se crean sobre la columna.
   - `READ_COMMITTED_SNAPSHOT`: quien lee no espera a quien escribe.
   - Los `NULL` no chocan en una restricción única, salvo que el modelo lo pida.
   - Las validaciones con `__regex` se traducen a `LIKE`. No se instala código CLR en el servidor del cliente. Una expresión sin traducción detiene la migración.
   - Identificadores `uniqueidentifier`.
5. **Las reglas siguen en la base**, en disparadores que rechazan con `dbo.ig_reject`. Para cualquier otro programa se deshace toda la transacción. Para la aplicación se deshace hasta el punto de guardado, y la conexión queda marcada para que el cambio rechazado no se pueda confirmar.
6. **Candados con nombre** con `sp_getapplock`, por `apps.common.db.locks`.
7. **La auditoría queda protegida también en la base** (`aud_event_insert_only`); antes solo la protegía la aplicación.

## Consecuencias

- Si SQL Server deshace la transacción completa (interbloqueo), la aplicación nunca confirma el resto a medias: Django marca la transacción externa.
- SQL Server comprueba las claves foráneas en cada orden, no al final de la transacción.
- La edición Developer no se permite en producción. Cada cliente usa su licencia o Express, con sus límites.
- El conector con el SQL Server del cliente (ADR-0013) sigue igual: es otra base, de solo lectura.

## Etapas

| Etapa | Contenido |
| --- | --- |
| 1 | Conexión, tablas, estructura, usuarios, roles y auditoría |
| 2 | Reglas de catálogo, recursos, recetas, órdenes e importación |
| 3 | Reglas de ejecución, inventario y calidad |
| 4 | Paros, OEE, PLC, integraciones, tableros, reportes y piloto |
| 5 | Respaldos, instalación de producción, manual y ayuda |
| 6 | Cambio en el equipo de Juan |

Hasta terminar la etapa 5 esta rama no se fusiona: a las reglas de las etapas pendientes les falta su disparador.
