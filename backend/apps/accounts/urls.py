from django.urls import path

from . import views

app_name = "auth"

urlpatterns = [
    path("csrf/", views.CsrfView.as_view(), name="csrf"),
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("refresh/", views.RefreshView.as_view(), name="refresh"),
    path("me/", views.MeView.as_view(), name="me"),
    path("password/change/", views.PasswordChangeView.as_view(), name="password-change"),
    path("password/reset/", views.PasswordResetRequestView.as_view(), name="password-reset"),
    path(
        "password/reset/confirm/",
        views.PasswordResetConfirmView.as_view(),
        name="password-reset-confirm",
    ),
    # Rutas del contrato del Sprint 02 (las anteriores se conservan por compatibilidad).
    path("password-reset/", views.PasswordResetRequestView.as_view(), name="password-reset-v2"),
    path(
        "password-reset/confirm/",
        views.PasswordResetConfirmView.as_view(),
        name="password-reset-confirm-v2",
    ),
    path("invitation/accept/", views.InvitationAcceptView.as_view(), name="invitation-accept"),
]
