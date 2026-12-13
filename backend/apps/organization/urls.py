from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter(trailing_slash=True)
router.register("companies", views.CompanyViewSet, basename="company")
router.register("sites", views.SiteViewSet, basename="site")
router.register("plants", views.PlantViewSet, basename="plant")
router.register("areas", views.AreaViewSet, basename="area")
router.register("lines", views.ProductionLineViewSet, basename="line")
router.register("shifts", views.ShiftViewSet, basename="shift")

urlpatterns = [
    path("organization/tree/", views.TreeView.as_view(), name="organization-tree"),
    path("organization/catalogs/", views.CatalogsView.as_view(), name="organization-catalogs"),
    path("me/context/", views.ContextView.as_view(), name="me-context"),
    *router.urls,
]
