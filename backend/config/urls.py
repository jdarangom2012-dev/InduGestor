from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import include, path


def health(_: HttpRequest) -> JsonResponse:
    return JsonResponse({"service": "indugestor-mes", "status": "ok"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", health, name="health"),
    path("api/v1/auth/", include("apps.accounts.urls")),
]
