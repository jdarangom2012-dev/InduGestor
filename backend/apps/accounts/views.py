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

from . import lockout
from .models import User
from .serializers import (
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    UserSerializer,
)

INVALID_CREDENTIALS = "Usuario o contraseña incorrectos."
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

        if lockout.is_locked(username):
            record(request._request, AuditEvent.Action.LOGIN_LOCKED, username=username)
            return error_response(
                request, status.HTTP_429_TOO_MANY_REQUESTS, "locked", LOCKED.format(minutes=minutes)
            )

        user = authenticate(request._request, username=username, password=password)
        if user is None:
            attempts = lockout.register_failure(username)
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

        lockout.reset(username)
        login(request._request, user)
        record(request._request, AuditEvent.Action.LOGIN_SUCCESS, actor=user)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        record(request._request, AuditEvent.Action.LOGOUT, actor=request.user)
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(UserSerializer(request.user).data)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        data = PasswordChangeSerializer(data=request.data, context={"request": request})
        data.is_valid(raise_exception=True)
        user: User = request.user  # type: ignore[assignment]
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        update_session_auth_hash(request._request, user)
        record(request._request, AuditEvent.Action.PASSWORD_CHANGED, actor=user)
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
            uid = urlsafe_base64_encode(force_bytes(user.pk))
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
        invalid = error_response(
            request,
            status.HTTP_400_BAD_REQUEST,
            "invalid_token",
            "El enlace no es válido o ya venció. Solicita uno nuevo.",
        )
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(data.validated_data["uid"])))
        except User.DoesNotExist, ValueError, TypeError, OverflowError:
            return invalid
        if not default_token_generator.check_token(user, data.validated_data["token"]):
            return invalid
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
        user.set_password(data.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        lockout.reset(user.username)
        lockout.reset(user.email)
        record(request._request, AuditEvent.Action.PASSWORD_RESET_DONE, actor=user)
        return Response({"detail": "Contraseña actualizada. Ya puedes iniciar sesión."})
