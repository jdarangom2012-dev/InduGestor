from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("downtime-reasons", views.ReasonViewSet, basename="downtime-reason")
router.register("downtime-events", views.EventViewSet, basename="downtime-event")
router.register("production-calendars", views.CalendarViewSet, basename="production-calendar")

urlpatterns = [
    path(
        "pause-reason-links/",
        views.PauseLinkViewSet.as_view({"get": "list", "post": "create"}),
    ),
    path("equipment-state-events/", views.StateEventViewSet.as_view({"get": "list"})),
    path(
        "calendar-breaks/<str:pk>/remove/",
        views.BreakRowViewSet.as_view({"post": "remove"}),
    ),
    path(
        "calendar-exceptions/<str:pk>/remove/",
        views.ExceptionRowViewSet.as_view({"post": "remove"}),
    ),
    *router.urls,
]
