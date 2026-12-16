"""Rutas de importación CSV: validar, consultar, ver filas, ejecutar y descargar errores."""

import csv
import io
import uuid
from typing import Any

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.views import safe_cell
from apps.common.errors import error_response
from apps.common.pagination import StandardPagination
from apps.organization.models import Company

from . import access as perms
from .imports import service
from .imports.parser import MAX_BYTES, FileRejected, sanitize_filename
from .models import CatalogImport, ImportRowResult
from .serializers import DecimalJSONParser, ImportRowSerializer, ImportSerializer
from .services import CatalogDenied
from .views import CatalogViewMixin, parse_uuid

KINDS = {"materials": perms.MANAGE_MATERIALS, "products": perms.MANAGE_PRODUCTS}


def can_import(view: Any, company_id: uuid.UUID, kind: str) -> bool:
    access = view.access
    return access.can(perms.IMPORT, company_id) and access.can(KINDS[kind], company_id)


class ImportValidateView(CatalogViewMixin, APIView):
    """POST /catalog/imports/validate/ (multipart: ``file``, ``company``, ``catalog_type``)."""

    entity_type = "catalog_import"
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request: Request) -> Response:
        kind = str(request.data.get("catalog_type", "")).strip()
        if kind not in KINDS:
            raise ValidationError({"catalog_type": ["Usa materials o products."]})
        raw_company = str(request.data.get("company", "")).strip()
        if not raw_company:
            raise ValidationError({"company": ["Indica la empresa."]})
        company_id = parse_uuid("company", raw_company)
        if not self.access.can_view_company(company_id):
            raise ValidationError({"company": ["No existe o no tienes acceso."]})
        if not can_import(self, company_id, kind):
            raise CatalogDenied("catalog_import", "validate", company_id)
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Adjunta el archivo CSV."]})
        company = get_object_or_404(Company, pk=company_id)
        if not company.is_active:
            raise ValidationError({"company": ["La empresa está inactiva."]})
        name = sanitize_filename(upload.name or "")
        if upload.size is not None and upload.size > MAX_BYTES:
            error = FileRejected(413, "file_too_large", "El archivo supera 5 MiB.")
            service.audit_rejected_file(request._request, company, kind, error, name)
            return error_response(request, error.status, error.code, error.message, error.fields)
        content = upload.read(MAX_BYTES + 1)
        try:
            imported = service.validate_upload(
                request._request, company, kind, content, name, str(upload.content_type or "")
            )
        except FileRejected as error:
            service.audit_rejected_file(request._request, company, kind, error, name)
            return error_response(request, error.status, error.code, error.message, error.fields)
        return Response(ImportSerializer(imported).data, status=status.HTTP_201_CREATED)


class ImportMixin(CatalogViewMixin):
    entity_type = "catalog_import"

    def get_import(self, pk: str) -> CatalogImport:
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        imported = get_object_or_404(
            CatalogImport.objects.select_related("company", "created_by", "executed_by"), pk=pk
        )
        if not (
            self.access.can_view_company(imported.company_id)
            and can_import(self, imported.company_id, imported.catalog_type)
        ):
            raise Http404
        return service.expire_if_needed(imported)


class ImportDetailView(ImportMixin, APIView):
    def get(self, request: Request, pk: str) -> Response:
        return Response(ImportSerializer(self.get_import(pk)).data)


class ImportRowsView(ImportMixin, APIView):
    def get(self, request: Request, pk: str) -> Response:
        imported = self.get_import(pk)
        params = request.query_params
        unknown = sorted(set(params) - {"status", "page", "page_size"})
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        rows = imported.rows.order_by("row_number", "id")
        if params.get("status"):
            value = params["status"].strip()
            if value not in ImportRowResult.Status.values:
                raise ValidationError({"status": ["Estado no válido."]})
            rows = rows.filter(status=value)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(ImportRowSerializer(page, many=True).data)


class ImportExecuteView(ImportMixin, APIView):
    parser_classes = [DecimalJSONParser]

    def post(self, request: Request, pk: str) -> Response:
        imported = self.get_import(pk)
        try:
            imported, replay = service.execute(request._request, imported.pk)
        except service.ExecutionAborted as error:
            return error_response(request, error.status, error.code, error.message)
        imported.refresh_from_db()
        return Response(
            {**ImportSerializer(imported).data, "replayed": replay},
            status=status.HTTP_200_OK,
        )


class ImportErrorsCsvView(ImportMixin, APIView):
    def get(self, request: Request, pk: str) -> HttpResponse:
        imported = self.get_import(pk)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(["row", "code", "field", "error_code", "message"])
        for row in imported.rows.filter(status=ImportRowResult.Status.INVALID).order_by(
            "row_number"
        ):
            for error in row.errors:
                writer.writerow(
                    [
                        row.row_number,
                        safe_cell(row.identifier),
                        safe_cell(error.get("field", "")),
                        safe_cell(error.get("code", "")),
                        safe_cell(error.get("message", "")),
                    ]
                )
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        filename = f"errores-importacion-{str(imported.pk)[:8]}-{stamp}.csv"
        response = HttpResponse("﻿" + buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response
