from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("station-types", views.StationTypeViewSet, basename="inventory-station-type")
router.register("storage-locations", views.LocationViewSet, basename="inventory-location")
router.register("transfer-routes", views.RouteViewSet, basename="inventory-route")
router.register("inventory-lots", views.LotViewSet, basename="inventory-lot")
router.register("inventory-balances", views.BalanceViewSet, basename="inventory-balance")
router.register("inventory-movements", views.MovementViewSet, basename="inventory-movement")
router.register("material-consumptions", views.ConsumptionViewSet, basename="inventory-consumption")
router.register("traceability", views.TraceabilityViewSet, basename="inventory-traceability")

urlpatterns = [
    path(
        "inventory-policies/<str:pk>/",
        views.PolicyViewSet.as_view({"get": "retrieve", "put": "update"}),
    ),
    path(
        "production-runs/<str:pk>/consumptions/",
        views.RunInventoryViewSet.as_view({"get": "consumptions", "post": "consumptions"}),
    ),
    path(
        "production-runs/<str:pk>/reconciliation/",
        views.RunInventoryViewSet.as_view({"get": "reconciliation"}),
    ),
    *router.urls,
]
