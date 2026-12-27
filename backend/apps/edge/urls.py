from django.urls import path

from . import views

sync = views.SyncViewSet
conflicts = views.ConflictViewSet

urlpatterns = [
    path("edge/events/batch/", views.EventBatchView.as_view()),
    path("edge/ack/", views.AckView.as_view()),
    path("edge/sync/", sync.as_view({"get": "list"})),
    path("edge/nodes/<str:pk>/token/", sync.as_view({"post": "token"})),
    path("edge/nodes/<str:pk>/token/revoke/", sync.as_view({"post": "revoke"})),
    path("edge/events/", views.EventViewSet.as_view({"get": "list"})),
    path("edge/conflicts/", conflicts.as_view({"get": "list"})),
    path("edge/conflicts/<str:pk>/", conflicts.as_view({"get": "retrieve"})),
    path("edge/conflicts/<str:pk>/resolve/", conflicts.as_view({"post": "resolve"})),
]
