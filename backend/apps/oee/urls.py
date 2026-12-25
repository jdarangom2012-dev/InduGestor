from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("ideal-rates", views.RateViewSet, basename="ideal-rate")
router.register("oee-snapshots", views.SnapshotViewSet, basename="oee-snapshot")

urlpatterns = [
    path("oee/", views.OeeViewSet.as_view({"get": "report"})),
    path("oee/recalculate/", views.OeeViewSet.as_view({"post": "recalculate"})),
    *router.urls,
]
