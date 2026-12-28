"""Gunicorn de producción (Sprint 17, ADR-0012). Valores ajustables por variables de entorno."""

import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("GUNICORN_WORKERS", "3"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"
# La importación síncrona de archivos grandes (Sprint 15) puede tardar minutos: el límite debe
# ser mayor que el del proxy para que Caddy, y no Gunicorn, corte una solicitud colgada.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "600"))
graceful_timeout = 30
keepalive = 5
# Recicla procesos para acotar el crecimiento de memoria en semanas de uso continuo.
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "2000"))
max_requests_jitter = 200
accesslog = "-"
errorlog = "-"
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms id=%({x-request-id}o)s'
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "*")
