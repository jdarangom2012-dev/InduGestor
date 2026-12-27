from django.urls import path

from . import views

reports = views.ReportViewSet
jobs = views.JobViewSet

urlpatterns = [
    path("reports/", reports.as_view({"get": "list"})),
    path("reports/<str:pk>/jobs/", reports.as_view({"post": "create_job"})),
    path("report-jobs/", jobs.as_view({"get": "list"})),
    path("report-jobs/<str:pk>/", jobs.as_view({"get": "retrieve"})),
    path("report-jobs/<str:pk>/download/", jobs.as_view({"get": "download"})),
    path("report-jobs/<str:pk>/cancel/", jobs.as_view({"post": "cancel"})),
    path("bi/v1/", views.BiView.as_view()),
    path("bi/v1/<str:pk>/", views.BiView.as_view()),
]
