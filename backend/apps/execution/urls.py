from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("terminals", views.TerminalViewSet, basename="execution-terminal")
router.register("production-runs", views.ProductionRunViewSet, basename="execution-run")
router.register("batches", views.BatchViewSet, basename="execution-batch")
router.register("execution-reasons", views.ReasonViewSet, basename="execution-reason")

urlpatterns = [
    path(
        "production-orders/<str:pk>/start-run/",
        views.OrderRunsViewSet.as_view({"post": "start"}),
    ),
    path(
        "production-orders/<str:pk>/runs/",
        views.OrderRunsViewSet.as_view({"get": "runs"}),
    ),
    path(
        "execution-policies/<str:pk>/",
        views.PolicyViewSet.as_view({"get": "retrieve", "put": "update"}),
    ),
    path(
        "production-lines/<str:pk>/execution-config/",
        views.LineConfigViewSet.as_view({"get": "retrieve", "put": "update"}),
    ),
    *router.urls,
]
