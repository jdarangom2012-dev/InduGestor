"""Conexión de Django con SQL Server (motor ``apps.common.db.sqlserver``).

Extiende ``mssql-django`` con lo que InduGestor necesita y ese paquete no trae:

- Las restricciones únicas sobre ``Lower(campo)`` se crean sobre la columna: la base usa una
  intercalación que no distingue mayúsculas, así que el efecto es el mismo.
- Varios ``NULL`` no chocan en una restricción única, salvo que el modelo pida lo contrario.
- Las validaciones con ``__regex`` se traducen a ``LIKE`` (ver ``patterns``), sin instalar
  ensamblados CLR en el servidor del cliente.
- Los errores traen el nombre de la restricción en ``error.__cause__.diag.constraint_name``, y
  las reglas de los disparadores llegan como ``IntegrityError`` (ver ``guards``).
"""
