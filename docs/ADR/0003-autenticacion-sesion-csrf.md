# ADR-0003: Autenticación por sesión y CSRF

- Estado: Aceptada
- Fecha: 2026-12-13

## Decisión

El frontend React se autentica contra Django con **sesiones de servidor** (cookie HttpOnly) y **protección CSRF**, no con tokens JWT guardados en el navegador. Django y React se sirven desde el mismo origen (en desarrollo, Vite reenvía `/api`, `/admin` y `/static` a Django).

El modelo de usuario es propio (`accounts.User`) desde la primera migración, con inicio de sesión por usuario o correo.

## Motivos

- La cookie HttpOnly no es accesible desde JavaScript: un XSS no puede robar la sesión.
- Cerrar sesión, desactivar un usuario o cambiar su contraseña invalida el acceso al instante en el servidor.
- Es el mecanismo nativo de Django y de la administración (Jazzmin); no se mantienen dos sistemas.
- Cambiar el modelo de usuario después de la primera migración es costoso; se hace ahora.

## Consecuencias

- Toda petición que modifica datos envía `X-CSRFToken`.
- Con varios procesos de Django, el bloqueo por intentos fallidos necesita una caché compartida (`REDIS_URL`).
- HMI Lite y las integraciones (Sprint 15) usarán credenciales de servicio propias, no sesiones de usuario.
