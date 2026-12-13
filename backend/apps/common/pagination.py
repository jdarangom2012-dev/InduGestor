"""Paginación estándar de listados de la API v1.

Respuesta: ``{"count", "page", "page_size", "total_pages", "results"}``. Una página fuera
de rango responde 404 con el formato de error común.
"""

import math
from typing import Any

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class StandardPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data: Any) -> Response:
        page = self.page
        assert page is not None
        size = page.paginator.per_page
        count = page.paginator.count
        return Response(
            {
                "count": count,
                "page": page.number,
                "page_size": size,
                "total_pages": max(1, math.ceil(count / size)) if size else 1,
                "results": data,
            }
        )
