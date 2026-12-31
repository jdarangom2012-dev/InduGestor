from django.db import NotSupportedError
from django.db.models import F, Model
from django.db.models.expressions import ExpressionList, Func, OrderBy
from django.db.models.functions import Lower, Upper
from django.db.models.indexes import IndexExpression
from mssql.schema import DatabaseSchemaEditor as MssqlSchemaEditor


def _field_name(expression) -> str:  # type: ignore[no-untyped-def]
    """Campo de ``Lower("campo")``: con intercalación CI, la columna basta."""
    if isinstance(expression, F):
        return expression.name
    # Func y OrderBy son los envoltorios con los que Django arma el índice.
    if isinstance(expression, Lower | Upper | OrderBy) or type(expression) is Func:
        return _field_name(expression.get_source_expressions()[0])
    if isinstance(expression, IndexExpression):
        return _field_name(expression.get_source_expressions()[0])
    if hasattr(expression, "target"):  # Col ya resuelta.
        return expression.target.name
    raise NotSupportedError(f"SQL Server no permite indexar la expresión {expression!r}.")


def _expression_fields(model: type[Model], expressions) -> list:  # type: ignore[no-untyped-def, type-arg]
    items = (
        expressions.get_source_expressions()
        if isinstance(expressions, ExpressionList)
        else expressions
    )
    return [model._meta.get_field(_field_name(item)) for item in items]


class DatabaseSchemaEditor(MssqlSchemaEditor):
    def _create_unique_sql(  # type: ignore[no-untyped-def]
        self,
        model,
        fields,
        name=None,
        condition=None,
        deferrable=None,
        include=None,
        opclasses=None,
        expressions=None,
        nulls_distinct=None,
    ):
        if expressions:
            fields = _expression_fields(model, expressions)
        if condition and condition.startswith("NOT (") and " = " in condition:
            # Un índice filtrado no admite NOT: NOT ([a] = 'x') es [a] <> 'x'.
            inner = condition[5:-1]
            if " AND " not in inner and " OR " not in inner:
                condition = inner.replace(" = ", " <> ", 1)
        if nulls_distinct is not False:
            # PostgreSQL deja repetir filas con NULL; SQL Server no, salvo con un filtro.
            filters = [f"{self.quote_name(f.column)} IS NOT NULL" for f in fields if f.null]
            if filters:
                condition = " AND ".join(([f"({condition})"] if condition else []) + filters)
        return super()._create_unique_sql(
            model,
            fields,
            name=name,
            condition=condition,
            deferrable=deferrable,
            include=include,
            opclasses=opclasses,
        )

    def _create_index_sql(self, model, fields=None, *, expressions=None, **kwargs):  # type: ignore[no-untyped-def]
        if expressions:
            fields, expressions = _expression_fields(model, expressions), None
            kwargs.pop("col_suffixes", None)
        return super()._create_index_sql(model, fields or [], expressions=expressions, **kwargs)
