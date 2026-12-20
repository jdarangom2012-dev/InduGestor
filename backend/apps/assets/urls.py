from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("equipment-types", views.EquipmentTypeViewSet, basename="assets-type")
router.register("equipment", views.EquipmentViewSet, basename="assets-equipment")
router.register("edge-nodes", views.EdgeNodeViewSet, basename="assets-node")
router.register("device-definitions", views.DeviceViewSet, basename="assets-device")
router.register("logical-signals", views.LogicalSignalViewSet, basename="assets-signal")

DETAIL = {"get": "retrieve", "patch": "partial_update"}
CAPABILITY = views.TypeCapabilityViewSet
ASSOCIATION = views.AssociationViewSet
MAPPING = views.StateMappingViewSet
PLANT = views.PlantConfigurationViewSet
VERSION = views.ConfigurationVersionViewSet

urlpatterns = [
    path("state-definitions/", views.StateDefinitionViewSet.as_view({"get": "list"})),
    path("type-capabilities/<str:pk>/", CAPABILITY.as_view(DETAIL)),
    path("type-capabilities/<str:pk>/activate/", CAPABILITY.as_view({"post": "activate"})),
    path("type-capabilities/<str:pk>/deactivate/", CAPABILITY.as_view({"post": "deactivate"})),
    path("equipment-device-associations/", ASSOCIATION.as_view({"get": "list"})),
    path("equipment-device-associations/<str:pk>/", ASSOCIATION.as_view(DETAIL)),
    path(
        "equipment-device-associations/<str:pk>/deactivate/",
        ASSOCIATION.as_view({"post": "deactivate"}),
    ),
    path("signal-state-mappings/<str:pk>/", MAPPING.as_view(DETAIL)),
    path("signal-state-mappings/<str:pk>/deactivate/", MAPPING.as_view({"post": "deactivate"})),
    path("plants/<str:pk>/configuration/draft/", PLANT.as_view({"get": "draft"})),
    path("plants/<str:pk>/configuration/validate/", PLANT.as_view({"post": "validate_draft"})),
    path("plants/<str:pk>/configuration/publish/", PLANT.as_view({"post": "publish"})),
    path("plants/<str:pk>/configuration/versions/", PLANT.as_view({"get": "versions"})),
    path("plants/<str:pk>/diagnostics/", PLANT.as_view({"get": "diagnostics"})),
    path("configuration-versions/<str:pk>/", VERSION.as_view({"get": "retrieve"})),
    path("configuration-versions/<str:pk>/compare/", VERSION.as_view({"get": "compare"})),
    *router.urls,
]
