from mssql.features import DatabaseFeatures as MssqlFeatures


class DatabaseFeatures(MssqlFeatures):
    has_native_uuid_field = True
    # ``WITH (UPDLOCK)`` se aplica a la tabla principal: es lo que significa ``of=("self",)``.
    has_select_for_update_of = True
    # El editor de esquema solo acepta ``Lower``/``Upper`` (ver ``schema``).
    supports_expression_indexes = True
    supports_nulls_distinct_unique_constraints = True
