"""Búsqueda unificada por código, nombre o código alterno vigente (con alcance y empresa)."""

from typing import Any
from uuid import UUID

from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AlternateCode, Material, Product
from .serializers import unit_ref
from .views import CatalogViewMixin, parse_bool, parse_uuid

SEARCH_LIMIT = 50
TYPES = {"material", "product", "all"}


def current_codes(now: Any) -> Q:
    """Códigos alternos activos y vigentes en ``now``."""
    return (
        Q(is_active=True)
        & (Q(valid_from__lte=now) | Q(valid_from__isnull=True, created_at__lte=now))
        & (Q(valid_until__isnull=True) | Q(valid_until__gt=now))
    )


def _match(item: Any, term: str, alternate: str | None) -> dict[str, str]:
    lowered = term.lower()
    if item.code.lower() == lowered:
        return {"field": "code", "value": item.code}
    if alternate is not None:
        return {"field": "alternate_code", "value": alternate}
    if lowered in item.code.lower():
        return {"field": "code", "value": item.code}
    return {"field": "name", "value": item.name}


def search_items(
    model: type[Material | Product],
    owner_field: str,
    company_id: UUID,
    term: str,
    include_inactive: bool,
    visible: Q,
    limit: int,
) -> list[dict[str, Any]]:
    now = timezone.now()
    codes = AlternateCode.objects.filter(
        current_codes(now), **{owner_field: OuterRef("pk")}
    ).filter(code__icontains=term)
    queryset = (
        model.objects.filter(visible, company_id=company_id)
        .annotate(alt=Exists(codes))
        .filter(Q(code__icontains=term) | Q(name__icontains=term) | Q(alt=True))
        .select_related("base_uom")
    )
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    items = list(queryset.order_by("code", "id")[:limit])
    matched_codes: dict[UUID, str] = {}
    if items:
        for owner_id, code in (
            AlternateCode.objects.filter(
                current_codes(now), code__icontains=term, **{f"{owner_field}__in": items}
            )
            .order_by("code")
            .values_list(f"{owner_field}_id", "code")
        ):
            matched_codes.setdefault(owner_id, code)
    kind = model.catalog_type
    return [
        {
            "type": kind,
            "id": str(item.pk),
            "code": item.code,
            "name": item.name,
            "base_uom": unit_ref(item.base_uom),
            "is_active": item.is_active,
            "match": _match(item, term, matched_codes.get(item.pk)),
        }
        for item in items
    ]


class SearchView(CatalogViewMixin, APIView):
    """GET /catalog/search/?company=&q=&type=material|product|all&include_inactive=false

    Hasta 50 resultados (materiales primero, luego productos, cada grupo por código). No
    reemplaza la exportación: ``truncated`` indica que hay más coincidencias.
    """

    def get(self, request: Request) -> Response:
        params = request.query_params
        unknown = sorted(set(params) - {"company", "q", "type", "include_inactive"})
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        if not params.get("company"):
            raise ValidationError({"company": ["Indica la empresa."]})
        company_id = parse_uuid("company", params["company"])
        term = params.get("q", "").strip()
        if not 2 <= len(term) <= 100:
            raise ValidationError({"q": ["Escribe de 2 a 100 caracteres."]})
        kind = params.get("type", "all").strip() or "all"
        if kind not in TYPES:
            raise ValidationError({"type": ["Usa material, product o all."]})
        include_inactive = parse_bool(
            "include_inactive", params.get("include_inactive", "false") or "false"
        )
        access = self.access
        if not access.can_view_company(company_id):
            raise Http404
        visible = access.visible_q()
        results: list[dict[str, Any]] = []
        for model, owner_field in ((Material, "material"), (Product, "product")):
            if kind not in ("all", model.catalog_type):
                continue
            remaining = SEARCH_LIMIT + 1 - len(results)
            if remaining <= 0:
                break
            results += search_items(
                model, owner_field, company_id, term, include_inactive, visible, remaining
            )
        truncated = len(results) > SEARCH_LIMIT
        return Response(
            {
                "company": str(company_id),
                "q": term,
                "limit": SEARCH_LIMIT,
                "truncated": truncated,
                "results": results[:SEARCH_LIMIT],
            }
        )
