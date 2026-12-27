from django.urls import path

from . import views

dashboards = views.DashboardViewSet

urlpatterns = [
    path("dashboards/", dashboards.as_view({"get": "list"})),
    path("dashboards/<str:pk>/", dashboards.as_view({"get": "retrieve"})),
    path(
        "dashboards/<str:pk>/preferences/",
        dashboards.as_view({"get": "preferences", "put": "preferences"}),
    ),
]
