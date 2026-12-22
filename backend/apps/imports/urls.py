from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("import-profiles", views.ProfileViewSet, basename="imports-profile")
router.register("import-profile-versions", views.VersionViewSet, basename="imports-profile-version")
router.register("code-mappings", views.MappingViewSet, basename="imports-mapping")
router.register("imports", views.BatchViewSet, basename="imports-batch")

urlpatterns = [
    path(
        "import-policies/<str:pk>/",
        views.PolicyViewSet.as_view({"get": "retrieve", "patch": "partial_update"}),
    ),
    # Descarga con la extensión en la ruta, sin barra final.
    path("imports/<str:pk>/report.csv", views.BatchViewSet.as_view({"get": "report"})),
    *router.urls,
]
