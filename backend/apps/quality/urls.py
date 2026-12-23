from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("quality-plans", views.PlanViewSet, basename="quality-plan")
router.register("quality-plan-versions", views.VersionViewSet, basename="quality-plan-version")
router.register("inspections", views.InspectionViewSet, basename="quality-inspection")
router.register("non-conformances", views.NonConformanceViewSet, basename="quality-nc")
router.register("sequence-rules", views.SequenceRuleViewSet, basename="quality-sequence-rule")
router.register("cleaning-records", views.CleaningViewSet, basename="quality-cleaning")

urlpatterns = [
    path(
        "quality-policies/<str:pk>/",
        views.PolicyViewSet.as_view({"get": "retrieve", "put": "update"}),
    ),
    path("quality/pending/", views.PendingViewSet.as_view({"get": "pending"})),
    path(
        "inspection-evidences/<str:pk>/download/",
        views.EvidenceViewSet.as_view({"get": "download"}),
    ),
    path("batches/<str:pk>/quality/", views.BatchQualityViewSet.as_view({"get": "retrieve"})),
    path(
        "batches/<str:pk>/quality-decision/",
        views.BatchQualityViewSet.as_view({"post": "decide"}),
    ),
    *router.urls,
]
