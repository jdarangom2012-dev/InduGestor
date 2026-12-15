import uuid

from django.conf import settings
from django.contrib.auth import (
    authenticate,
    login,
    logout,
    password_validation,
    update_session_auth_hash,
)
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.common.errors import MESSAGES, error_response
from apps.security import sessions
from apps.security.models import UserSession

from . import invitations, lockout
from .models import User
from .serializers import (
    InvitationAcceptSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    UserSerializer,
)

INVALID_CREDENTIALS = "Usuario o contraseña incorrectos."
NOT_AUTHENTICATED = "No has iniciado sesión o tu sesión terminó."
INVALID_LINK = "El enlace no es válido o ya venció. Solicita uno nuevo."


def not_authenticated(request: Request, action: str) -> Response:
    """401 auditado para operaciones que exigen sesión (cierre o renovación)."""
    record(request._request, action, outcome=AuditEvent.Outcome.DENIED, reason_code="no_session")
    return error_response(
        request, status.HTTP_401_UNAUTHORIZED, "not_authenticated", NOT_AUTHENTICATED
    )


def encode_uid(user: User) -> str:
    """Identificador del enlace de recuperación: el ``public_id`` (nunca el PK entero)."""
    return urlsafe_base64_encode(force_bytes(str(user.public_id)))


def decode_uid(uid: str) -> User | None:
    try:
        raw = force_str(urlsafe_base64_decode(uid))
    except ValueError, TypeError, OverflowError:
        return None
    try:
        return User.objects.filter(public_id=uuid.UUID(raw)).first()
    except ValueError:
        pass
    # Enlaces emitidos antes del Sprint 02 (vencen en 2 horas): PK entero.
    return User.objects.filter(pk=int(raw)).first() if raw.isdigit() else None


LOCKED = "Demasiados intentos fallidos. Espera {minutes} minutos o recupera tu contraseña."


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Entrega la cookie csrftoken que el frontend envía en la cabecera X-CSRFToken."""

    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request: Request) -> Response:
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        username = data.validated_data["username"]
        password = data.validated_data["password"]
        minutes = settings.AUTH_LOCKOUT_MINUTES
        # Contador canónico: por cuenta (usuario y correo comparten bloqueo) o, si no existe,
        # por identificador normalizado. La respuesta es la misma en ambos casos.
        lock_key = lockout.key_for(username)

        if lockout.is_locked(lock_key):
            record(request._request, AuditEvent.Action.LOGIN_LOCKED, username=username)
            return error_response(
                request, status.HTTP_429_TOO_MANY_REQUESTS, "locked", LOCKED.format(minutes=minutes)
            )

        user = authenticate(request._request, username=username, password=password)
        if user is None:
            attempts = lockout.register_failure(lock_key)
            record(
                request._request,
                AuditEvent.Action.LOGIN_FAILED,
                username=username,
                attempts=attempts,
            )
            if attempts >= settings.AUTH_LOCKOUT_ATTEMPTS:
                return error_response(
                    request,
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "locked",
                    LOCKED.format(minutes=minutes),
                )
            return error_response(
                request, status.HTTP_400_BAD_REQUEST, "invalid_credentials", INVALID_CREDENTIALS
            )

        lockout.reset_account(user)
        login(request._request, user)  # Rota la clave de sesión y registra la sesión (HMAC).
        record(request._request, AuditEvent.Action.LOGIN_SUCCESS, actor=user)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        if not request.user.is_authenticated:
            return not_authenticated(request, AuditEvent.Action.LOGOUT_FAILED)
        record(request._request, AuditEvent.Action.LOGOUT, actor=request.user)
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RefreshView(APIView):
    """Renueva la sesión: nueva clave (``cycle_key``), mismos datos. No emite tokens."""

    permission_classes = [AllowAny]

    def post(self, request: Request) -> Response:
        if not request.user.is_authenticated:
            return not_authenticated(request, AuditEvent.Action.SESSION_REFRESHED)
        sessions.rotate(request._request)
        record(request._request, AuditEvent.Action.SESSION_REFRESHED, actor=request.user)
        return Response(UserSerializer(request.user).data)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(UserSerializer(request.user).data)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        data = PasswordChangeSerializer(data=request.data, context={"request": request})
        if not data.is_valid():
            record(
                request._request,
                AuditEvent.Action.PASSWORD_CHANGE_FAILED,
                actor=request.user,
                outcome=AuditEvent.Outcome.FAILURE,
                fields=sorted(data.errors),
            )
            data.is_valid(raise_exception=True)
        user: User = request.user  # type: ignore[assignment]
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        current = sessions.current_session(request._request)
        old_key = request.session.session_key
        # Rota la clave de esta sesión; las demás quedan inválidas para Django (hash distinto).
        update_session_auth_hash(request._request, user)
        sessions.rekey(request._request, old_key)
        revoked = sessions.revoke_all(
            user,
            actor=user,
            reason="Cambio de contraseña",
            except_id=current.pk if current else None,
        )
        record(
            request._request,
            AuditEvent.Action.PASSWORD_CHANGED,
            actor=user,
            other_sessions_revoked=revoked,
        )
        return Response(UserSerializer(user).data)


@method_decorator(csrf_protect, name="dispatch")
class PasswordResetRequestView(APIView):
    """Siempre responde 202 para no revelar qué correos existen."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request: Request) -> Response:
        data = PasswordResetRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        email = data.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        record(
            request._request,
            AuditEvent.Action.PASSWORD_RESET_REQUESTED,
            username=email,
            found=user is not None,
        )
        if user is not None and user.has_usable_password():
            uid = encode_uid(user)
            token = default_token_generator.make_token(user)
            link = f"{settings.FRONTEND_URL}/#/restablecer?uid={uid}&token={token}"
            send_mail(
                subject="Recupera tu contraseña de InduGestor",
                message=(
                    f"Hola {user.display_name}:\n\n"
                    "Recibimos una solicitud para restablecer tu contraseña de InduGestor MES.\n"
                    f"Abre este enlace para crear una nueva (vence en "
                    f"{settings.PASSWORD_RESET_TIMEOUT // 3600} horas):\n\n{link}\n\n"
                    "Si no la pediste, ignora este correo; tu contraseña no cambia.\n"
                ),
                from_email=None,
                recipient_list=[user.email],
            )
        return Response(
            {
                "detail": "Si el correo está registrado, te enviamos un enlace para restablecer la contraseña."
            },
            status=status.HTTP_202_ACCEPTED,
        )


@method_decorator(csrf_protect, name="dispatch")
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request: Request) -> Response:
        data = PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = decode_uid(data.validated_data["uid"])
        if (
            user is None
            or not user.is_active
            or not default_token_generator.check_token(user, data.validated_data["token"])
        ):
            record(
                request._request,
                AuditEvent.Action.PASSWORD_RESET_FAILED,
                outcome=AuditEvent.Outcome.FAILURE,
                reason_code="invalid_token",
            )
            return error_response(
                request, status.HTTP_400_BAD_REQUEST, "invalid_token", INVALID_LINK
            )
        try:
            password_validation.validate_password(data.validated_data["new_password"], user)
        except DjangoValidationError as error:
            record(
                request._request,
                AuditEvent.Action.PASSWORD_RESET_FAILED,
                actor=user,
                outcome=AuditEvent.Outcome.FAILURE,
                reason_code="weak_password",
            )
            return error_response(
                request,
                status.HTTP_400_BAD_REQUEST,
                "validation_error",
                MESSAGES["validation_error"],
                {"new_password": list(error.messages)},
            )
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        lockout.reset_account(user)
        revoked = sessions.revoke(
            UserSession.objects.filter(user=user),
            actor=user,
            reason="Restablecimiento de contraseña",
        )
        record(
            request._request,
            AuditEvent.Action.PASSWORD_RESET_DONE,
            actor=user,
            sessions_revoked=revoked,
        )
        return Response({"detail": "Contraseña actualizada. Ya puedes iniciar sesión."})


@method_decorator(csrf_protect, name="dispatch")
class InvitationAcceptView(APIView):
    """Activa una cuenta invitada: define la contraseña con el enlace (un solo uso)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "invitation"

    def post(self, request: Request) -> Response:
        data = InvitationAcceptSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = invitations.check_token(data.validated_data["token"])
        if user is None:
            record(
                request._request,
                AuditEvent.Action.INVITATION_FAILED,
                outcome=AuditEvent.Outcome.FAILURE,
                reason_code="invalid_token",
            )
            return error_response(
                request, status.HTTP_400_BAD_REQUEST, "invalid_token", INVALID_LINK
            )
        try:
            password_validation.validate_password(data.validated_data["new_password"], user)
        except DjangoValidationError as error:
            return error_response(
                request,
                status.HTTP_400_BAD_REQUEST,
                "validation_error",
                MESSAGES["validation_error"],
                {"new_password": list(error.messages)},
            )
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user.pk)
            if user.status != User.Status.INVITED:
                return error_response(
                    request, status.HTTP_400_BAD_REQUEST, "invalid_token", INVALID_LINK
                )
            user.set_password(data.validated_data["new_password"])
            user.status = User.Status.ACTIVE
            user.activated_at = timezone.now()
            user.must_change_password = False
            user.save()
            record(
                request._request,
                AuditEvent.Action.INVITATION_ACCEPTED,
                actor=user,
                entity_type="user",
                entity_id=user.public_id,
            )
        return Response(
            {"detail": "Cuenta activada. Ya puedes iniciar sesión.", "username": user.username}
        )
