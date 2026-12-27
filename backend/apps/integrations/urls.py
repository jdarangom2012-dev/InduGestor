from django.urls import path

from . import views

defs = views.DefinitionViewSet
maps = views.MappingViewSet
msgs = views.MessageViewSet
files = views.FilesViewSet

urlpatterns = [
    # Sistemas externos (llave + firma).
    path("inbound/v1/orders/", views.OrdersInbound.as_view()),
    path("inbound/v1/materials/", views.MaterialsInbound.as_view()),
    path("inbound/v1/products/", views.ProductsInbound.as_view()),
    path("webhooks/<str:pk>/receiver/", views.ScadaReceiver.as_view()),
    path("outbound/v1/production-results/", views.ResultsPull.as_view()),
    path("outbound/v1/consumptions/", views.ConsumptionsPull.as_view()),
    path("outbound/v1/acks/", views.AcksView.as_view()),
    # Personas (sesión).
    path("integrations/", defs.as_view({"get": "list", "post": "create"})),
    path("integrations/<str:pk>/", defs.as_view({"get": "retrieve", "patch": "partial_update"})),
    path("integrations/<str:pk>/enable/", defs.as_view({"post": "enable"})),
    path("integrations/<str:pk>/disable/", defs.as_view({"post": "disable"})),
    path("integrations/<str:pk>/test/", defs.as_view({"post": "test"})),
    path("integrations/<str:pk>/key/", defs.as_view({"post": "key"})),
    path("integrations/<str:pk>/key/revoke/", defs.as_view({"post": "revoke_key"})),
    path(
        "integrations/<str:pk>/mappings/",
        maps.as_view({"get": "list", "post": "create"}),
    ),
    path("mapping-profiles/<str:pk>/publish/", maps.as_view({"post": "publish"})),
    path("mapping-profiles/<str:pk>/retire/", maps.as_view({"post": "retire"})),
    path("mapping-profiles/<str:pk>/discard/", maps.as_view({"post": "discard"})),
    path("integrations/<str:pk>/files/preview/", files.as_view({"post": "preview"})),
    path("integration-files/<str:pk>/", files.as_view({"get": "retrieve"})),
    path("integration-files/<str:pk>/import/", files.as_view({"post": "import_file"})),
    path(
        "integrations/<str:pk>/export/",
        views.ExportViewSet.as_view({"get": "export"}),
    ),
    path("integration-messages/", msgs.as_view({"get": "list"})),
    path("integration-messages/<str:pk>/", msgs.as_view({"get": "retrieve"})),
    path("integration-messages/<str:pk>/retry/", msgs.as_view({"post": "retry"})),
    path("integration-messages/<str:pk>/cancel/", msgs.as_view({"post": "cancel"})),
    path("integration-messages/<str:pk>/payload/", msgs.as_view({"post": "payload"})),
    path("integration-trace/", views.TraceViewSet.as_view({"get": "list"})),
]
