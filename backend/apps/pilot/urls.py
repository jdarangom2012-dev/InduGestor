from django.urls import path

from . import views

runs = views.RunViewSet
incidents = views.IncidentViewSet
acceptance = views.AcceptanceViewSet
known = views.KnownIssueViewSet

urlpatterns = [
    path("pilot/scenarios/", views.ScenarioViewSet.as_view({"get": "list"})),
    path("pilot/runs/", runs.as_view({"get": "list", "post": "create"})),
    path("pilot/runs/<str:pk>/", runs.as_view({"get": "retrieve"})),
    path("pilot/runs/<str:pk>/results/", runs.as_view({"get": "results"})),
    path(
        "pilot/runs/<str:pk>/incidents/",
        incidents.as_view({"get": "run_list", "post": "run_create"}),
    ),
    path(
        "pilot/runs/<str:pk>/acceptance/",
        acceptance.as_view({"get": "run_list", "post": "run_create"}),
    ),
    path("pilot/results/", views.ResultViewSet.as_view({"post": "create"})),
    path("pilot/incidents/<str:pk>/", incidents.as_view({"get": "retrieve"})),
    path("pilot/incidents/<str:pk>/events/", incidents.as_view({"post": "event"})),
    path("pilot/known-issues/", known.as_view({"get": "list", "post": "create"})),
    path("pilot/known-issues/<str:pk>/", known.as_view({"patch": "partial_update"})),
]
