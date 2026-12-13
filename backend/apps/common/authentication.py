"""Autenticación por sesión que responde 401 cuando no hay sesión.

``SessionAuthentication`` de DRF no declara un esquema en ``WWW-Authenticate`` y por eso
DRF convierte la falta de sesión en 403. Esta variante declara el esquema ``Session`` para
distinguir «sin sesión» (401) de «sin permiso» (403). Sigue exigiendo CSRF en escrituras.
"""

from rest_framework.authentication import SessionAuthentication
from rest_framework.request import Request


class SessionAuthentication401(SessionAuthentication):
    def authenticate_header(self, request: Request) -> str:
        return 'Session realm="api"'
