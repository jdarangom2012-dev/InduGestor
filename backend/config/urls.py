from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.common.urls")),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.organization.urls")),
]

# Errores de /api/ en JSON con code, message, fields y correlation_id.
handler404 = "apps.common.errors.handler404"
handler500 = "apps.common.errors.handler500"
