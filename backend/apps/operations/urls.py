from django.urls import path

from . import views

notes = views.NotificationViewSet
ops = views.OperationsViewSet

urlpatterns = [
    path("notifications/", notes.as_view({"get": "list"})),
    path("notifications/read-all/", notes.as_view({"post": "read_all"})),
    path(
        "notifications/subscriptions/",
        notes.as_view({"get": "subscriptions", "put": "subscriptions"}),
    ),
    path("notifications/<str:pk>/read/", notes.as_view({"post": "read"})),
    path("operations/health/", ops.as_view({"get": "health"})),
    path("operations/health/history/", ops.as_view({"get": "history"})),
    path("operations/maintenance/", ops.as_view({"get": "maintenance"})),
    path("operations/maintenance/<str:pk>/preview/", ops.as_view({"post": "preview"})),
    path("operations/maintenance/<str:pk>/execute/", ops.as_view({"post": "execute"})),
]
