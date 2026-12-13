from django.urls import path

from . import views

app_name = "audit"

# Solo lectura: no existen rutas de edición ni borrado de eventos.
urlpatterns = [
    path("events/", views.AuditEventListView.as_view(), name="events"),
    path("events/export/", views.AuditEventExportView.as_view(), name="events-export"),
    path("events/<str:public_id>/", views.AuditEventDetailView.as_view(), name="event"),
]
