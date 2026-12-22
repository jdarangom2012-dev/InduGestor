from django.urls import path

from . import views

app_name = "security"

urlpatterns = [
    path("users/", views.UserListView.as_view(), name="users"),
    path("users/<str:public_id>/", views.UserDetailView.as_view(), name="user"),
    path(
        "users/<str:public_id>/block/",
        views.UserActionView.as_view(action="block"),
        name="user-block",
    ),
    path(
        "users/<str:public_id>/unblock/",
        views.UserActionView.as_view(action="unblock"),
        name="user-unblock",
    ),
    path(
        "users/<str:public_id>/resend-invitation/",
        views.UserActionView.as_view(action="resend"),
        name="user-resend-invitation",
    ),
    path(
        "users/<str:public_id>/sessions/",
        views.UserSessionsView.as_view(),
        name="user-sessions",
    ),
    path("roles/", views.RoleListView.as_view(), name="roles"),
    path("roles/<str:pk>/", views.RoleDetailView.as_view(), name="role"),
    path("permissions/", views.PermissionCatalogView.as_view(), name="permissions"),
    path("assignments/", views.AssignmentListView.as_view(), name="assignments"),
    path("assignments/<str:pk>/", views.AssignmentDetailView.as_view(), name="assignment"),
    path(
        "assignments/<str:pk>/change-role/",
        views.AssignmentRoleView.as_view(),
        name="assignment-change-role",
    ),
    path(
        "assignments/<str:pk>/revoke/",
        views.AssignmentRevokeView.as_view(),
        name="assignment-revoke",
    ),
    path("sessions/", views.AdminSessionListView.as_view(), name="sessions"),
    path(
        "sessions/<str:pk>/revoke/",
        views.AdminSessionRevokeView.as_view(),
        name="session-revoke",
    ),
]

me_urlpatterns = [
    path("", views.MeView.as_view(), name="me"),
    path("sessions/", views.MySessionsView.as_view(), name="me-sessions"),
    path(
        "sessions/revoke-others/",
        views.MyOtherSessionsRevokeView.as_view(),
        name="me-sessions-revoke-others",
    ),
    path("sessions/<str:pk>/", views.MySessionDetailView.as_view(), name="me-session"),
]
