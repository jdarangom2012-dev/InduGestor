from django.urls import path

from . import views

urlpatterns = [
    path("meta/release/", views.MetaViewSet.as_view({"get": "release"})),
    path("meta/compatibility/", views.MetaViewSet.as_view({"get": "compatibility"})),
    path("operations/backups/", views.BackupViewSet.as_view({"get": "list"})),
    path("operations/diagnostics/", views.DiagnosticsViewSet.as_view({"get": "retrieve"})),
]
