# Línea tecnológica

## Selección inicial - diciembre de 2026

- Python 3.14 para nuevos servicios, sujeto a compatibilidad de drivers industriales.
- Django 6.1 para el inicio; evaluar migración a Django 6.2 LTS cuando esté disponible y validado.
- Django REST Framework para la API HTTP.
- Jazzmin 4 para la administración de Django (tema de la marca, claro/oscuro automático).
- PostgreSQL 18 como base estable de despliegue inicial.
- React 19 + TypeScript.
- Vite para compilación del frontend.
- Tailwind CSS 4, siempre compilado localmente y sin CDN.
- Redis y un worker de tareas para trabajo asíncrono.
- Contenedores para desarrollo y despliegue de servidor; HMI Lite podrá instalarse como servicio nativo.

Las versiones exactas se fijarán mediante archivos de bloqueo antes de cada entrega. En producción se usarán versiones de parche soportadas y probadas, no actualizaciones automáticas de versiones mayores.
