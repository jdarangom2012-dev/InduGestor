# Conectar el SQL Server de una empresa

InduGestor sigue guardando todo en PostgreSQL y **solo lee** el SQL Server del cliente: órdenes, componentes, materiales y productos. Decisiones y límites en [ADR-0013](ADR/0013-conector-sql-server-solo-lectura.md).

## 1. En SQL Server (lo hace quien administra la base del cliente)

1. Habilita **TCP/IP** en el Administrador de configuración de SQL Server, con un puerto fijo (normalmente 1433), y reinicia el servicio.
2. Permite en el firewall la conexión desde el servidor de InduGestor.
3. Habilita la autenticación mixta (usuarios de SQL Server y de Windows).
4. Crea las vistas y un usuario que solo pueda leerlas. Ejemplo; cambia tablas, columnas y contraseña:

```sql
USE ERP;
GO
CREATE VIEW dbo.vw_IG_Ordenes AS
  SELECT NumOrden, CodProducto, Cantidad, Unidad, Inicio, Fin
  FROM dbo.Ordenes WHERE Estado = 'Abierta';
GO
CREATE VIEW dbo.vw_IG_Componentes AS
  SELECT d.NumOrden, d.Posicion, d.CodMaterial, d.Cantidad, d.Unidad
  FROM dbo.OrdenDetalle d JOIN dbo.Ordenes o ON o.NumOrden = d.NumOrden
  WHERE o.Estado = 'Abierta';
GO
CREATE VIEW dbo.vw_IG_Materiales AS
  SELECT Codigo, Nombre, Unidad, Activo FROM dbo.Articulos WHERE Clase = 'MP';
GO
CREATE VIEW dbo.vw_IG_Productos AS
  SELECT Codigo, Nombre, Unidad, Activo FROM dbo.Articulos WHERE Clase = 'PT';
GO
CREATE LOGIN indugestor_lectura WITH PASSWORD = 'CAMBIA-ESTA-CONTRASEÑA';
CREATE USER indugestor_lectura FOR LOGIN indugestor_lectura;
GRANT SELECT ON dbo.vw_IG_Ordenes TO indugestor_lectura;
GRANT SELECT ON dbo.vw_IG_Componentes TO indugestor_lectura;
GRANT SELECT ON dbo.vw_IG_Materiales TO indugestor_lectura;
GRANT SELECT ON dbo.vw_IG_Productos TO indugestor_lectura;
```

No uses `sa` ni un usuario con permiso de escritura: InduGestor lo rechaza.

## 2. En Jazzmin

1. Abre **Integraciones › Conexiones SQL Server** y elige **Añadir**.
2. En **Conexión** elige la empresa y la planta por defecto, y escribe el servidor, el puerto, la base, el usuario y la contraseña. Si SQL Server está en el mismo equipo que Docker, el servidor es `host.docker.internal`.
3. En **Órdenes**, **Componentes**, **Materiales** y **Productos** escribe la vista y qué columna es cada dato. Para un valor que siempre es igual, escribe `=` y el valor: `=KG`. Deja vacía la vista que no uses.
4. Elige **Probar conexión**. Guarda y muestra qué está bien y qué falta.
5. Marca **Activa** y graba. La primera lectura empieza en menos de un minuto.

## 3. Qué pasa después

- Las órdenes llegan **en borrador**. Alguien las revisa, planifica y libera en InduGestor.
- Los códigos de planta, línea, unidad y tipo de orden usan las equivalencias de **Órdenes › Equivalencias** para el mismo sistema externo.
- La pestaña **Lecturas** muestra las últimas 20. El detalle de cada registro está en la aplicación, en **Integraciones › Monitor de mensajes**.
- Si una orden cambia en el ERP mientras está en borrador, se actualiza. Si ya no está en borrador, no se toca y el mensaje queda rechazado.
- Si un registro deja de aparecer en la vista, InduGestor lo conserva.
- Los materiales nuevos llegan sin control de lote ni de vencimiento; se marca en InduGestor.

## Problemas frecuentes

| Mensaje | Qué revisar |
| --- | --- |
| No hay respuesta del servidor | Nombre, puerto, TCP/IP habilitado y firewall. |
| SQL Server rechazó el usuario, la contraseña o la base de datos | Los tres datos y la autenticación mixta. |
| La vista no existe o el usuario no tiene permiso | El nombre (`esquema.vista`) y el `GRANT SELECT`. |
| El usuario puede modificar la base de datos | Quítale los roles de escritura o crea uno solo de lectura. |
| La vista devuelve más de N filas | Filtra la vista (solo lo abierto) o sube el máximo. |
| La contraseña guardada no se puede descifrar | Cambió `IMPORT_FILES_KEY`; escribe la contraseña otra vez. |
| La próxima lectura ya pasó y no lee | El servicio `scheduler` no está corriendo. |

## Pruebas con un SQL Server de verdad

Las pruebas normales usan un lector simulado. Con un contenedor desechable también corren las reales (crean y borran su propia base):

```bash
IG_TEST_SQLSERVER='127.0.0.1:1433:<contraseña de sa>' python -m pytest tests/test_sqlserver.py
```
