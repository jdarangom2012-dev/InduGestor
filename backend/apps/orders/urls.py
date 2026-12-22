from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("production-orders", views.ProductionOrderViewSet, basename="orders-order")
router.register("order-number-sequences", views.SequenceViewSet, basename="orders-sequence")
router.register("execution-routes", views.RouteViewSet, basename="orders-route")
router.register("planning/constraints", views.ConstraintViewSet, basename="orders-constraint")

urlpatterns = [
    path(
        "production-lines/<str:pk>/queue/",
        views.LineQueueViewSet.as_view({"get": "queue"}),
    ),
    path("planning/conflicts/", views.ConflictsViewSet.as_view({"get": "conflicts"})),
    *router.urls,
]
