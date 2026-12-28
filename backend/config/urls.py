from django.contrib import admin
from django.urls import include, path

from apps.security.urls import me_urlpatterns

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.common.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.organization.urls")),
    path("api/v1/me/", include((me_urlpatterns, "me"))),
    path("api/v1/security/", include("apps.security.urls")),
    path("api/v1/audit/", include("apps.audit.urls")),
    # Sprint 05: antes del catálogo para resolver /catalog/products/{id}/eligible-recipe-versions/.
    path("api/v1/", include("apps.recipes.urls")),
    path("api/v1/", include("apps.orders.urls")),
    path("api/v1/", include("apps.imports.urls")),
    path("api/v1/", include("apps.execution.urls")),
    path("api/v1/", include("apps.inventory.urls")),
    path("api/v1/", include("apps.quality.urls")),
    path("api/v1/", include("apps.downtime.urls")),
    path("api/v1/", include("apps.oee.urls")),
    path("api/v1/", include("apps.edge.urls")),
    path("api/v1/", include("apps.integrations.urls")),
    path("api/v1/", include("apps.dashboards.urls")),
    path("api/v1/", include("apps.reports.urls")),
    path("api/v1/", include("apps.operations.urls")),
    path("api/v1/", include("apps.release.urls")),
    path("api/v1/", include("apps.pilot.urls")),
    path("api/v1/catalog/", include("apps.catalog.urls")),
    path("api/v1/assets/", include("apps.assets.urls")),
]

# Errores de /api/ en JSON con code, message, fields y correlation_id.
handler404 = "apps.common.errors.handler404"
handler500 = "apps.common.errors.handler500"
