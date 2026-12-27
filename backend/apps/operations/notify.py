"""Notificaciones (Sprint 16, decisión 7).

``notify`` crea una notificación si el usuario la quiere en la aplicación (por defecto sí) y la
deja por enviar por correo si se suscribió (por defecto no). La clave de unicidad evita repetir
el mismo aviso (un dead-letter, una desconexión de nodo).

``scan`` busca eventos nuevos desde el último barrido: mensajes en dead-letter (a quien puede
reintentarlos), nodos edge desconectados (a quien vigila la operación o la sincronización de esa
planta) y no conformidades críticas (a quien decide calidad en esa planta). ``send_emails``
envía lo pendiente con la configuración de correo del servidor.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.security.models import RoleAssignment

from .models import (
    NOTIFICATION_RETENTION_DAYS,
    EmailStatus,
    JobHeartbeat,
    Notification,
    NotificationKind,
    NotificationSubscription,
    Severity,
)

logger = logging.getLogger(__name__)
SCAN_LOOKBACK = timedelta(minutes=15)
EMAIL_BATCH = 200


def subscription(user: Any, kind: str) -> tuple[bool, bool]:
    found = NotificationSubscription.objects.filter(user=user, kind=kind).first()
    if found is None:
        return True, False
    return found.in_app, found.email


def notify(
    user: Any,
    kind: str,
    *,
    title: str,
    body: str = "",
    link: str = "",
    company_id: Any = None,
    dedupe: str = "",
    severity: str = Severity.INFO,
) -> Notification | None:
    if user is None or not getattr(user, "is_active", False):
        return None
    in_app, email = subscription(user, kind)
    if not in_app and not email:
        return None
    try:
        with transaction.atomic():
            return Notification.objects.create(
                recipient=user,
                company_id=company_id,
                kind=kind,
                severity=severity,
                title=title[:200],
                body=body[:500],
                link=link[:200],
                dedupe_key=dedupe[:120],
                # Solo por correo: queda leída en la campana para no duplicar el aviso.
                read_at=None if in_app else timezone.now(),
                email_status=EmailStatus.PENDING if email else EmailStatus.NONE,
            )
    except IntegrityError:
        return None


def recipients(perm: str, company_id: Any, plant_id: Any = None) -> list[Any]:
    """Usuarios activos con ``perm`` vigente en la empresa (o en la planta, si se indica)."""
    app_label, codename = perm.split(".", 1)
    now = timezone.now()
    scope = Q(scope_type=RoleAssignment.ScopeType.COMPANY, company_id=company_id)
    if plant_id is not None:
        scope |= Q(scope_type=RoleAssignment.ScopeType.PLANT, plant_id=plant_id)
    user_ids = (
        RoleAssignment.objects.filter(
            scope,
            status=RoleAssignment.Status.ACTIVE,
            user__status="active",
            role__is_active=True,
            valid_from__lte=now,
            role__group__permissions__content_type__app_label=app_label,
            role__group__permissions__codename=codename,
        )
        .filter(Q(valid_until__isnull=True) | Q(valid_until__gt=now))
        .values_list("user_id", flat=True)
        .distinct()
    )
    return list(get_user_model().objects.filter(pk__in=list(user_ids), is_active=True))


def _since(name: str, now: datetime) -> datetime:
    beat = JobHeartbeat.objects.filter(name=name).first()
    if beat and beat.last_finished_at:
        return min(beat.last_finished_at, now) - timedelta(minutes=1)
    return now - SCAN_LOOKBACK


def scan(now: datetime | None = None) -> dict[str, int]:
    from apps.dashboards.sources import edge_nodes
    from apps.integrations.models import DeadLetter
    from apps.organization.models import Plant
    from apps.quality.models import NonConformance, NonConformanceStatus
    from apps.quality.models import Severity as NcSeverity

    now = now or timezone.now()
    since = _since("run_operations", now)
    created = {"dead_letter": 0, "edge": 0, "nonconformance": 0}

    for dead in DeadLetter.objects.filter(
        created_at__gte=since, resolved_at__isnull=True
    ).select_related("message__integration"):
        message = dead.message
        for user in recipients("integrations.retry", dead.company_id):
            if notify(
                user,
                NotificationKind.INTEGRATION_DEAD_LETTER,
                title=f"Dead-letter en {message.integration.code}",
                body=f"{message.get_message_type_display()}: {dead.reason}"[:500],
                link=f"/integraciones?view=dead-letter&id={message.integration_id}",
                company_id=dead.company_id,
                dedupe=f"dl:{dead.pk}",
                severity=Severity.WARNING,
            ):
                created["dead_letter"] += 1

    plants = {p.pk: p for p in Plant.objects.filter(is_active=True)}
    for node in edge_nodes(list(plants), now):
        if node["status"] != "disconnected":
            continue
        plant = next((p for p in plants.values() if p.code == node["plant"]), None)
        if plant is None:
            continue
        users = {
            u.pk: u
            for perm in ("operations.view", "edge.view_sync")
            for u in recipients(perm, plant.company_id, plant.pk)
        }
        for user in users.values():
            if notify(
                user,
                NotificationKind.EDGE_DISCONNECTED,
                title=f"Nodo edge {node['code']} desconectado",
                body=f"Planta {node['plant']}: sin enviar desde "
                f"{node['last_seen'] or 'su instalación'}.",
                link="/recursos/sincronizacion",
                company_id=plant.company_id,
                dedupe=f"edge:{node['id']}:{node['last_seen'] or 'never'}",
                severity=Severity.WARNING,
            ):
                created["edge"] += 1

    for nc in (
        NonConformance.objects.filter(created_at__gte=since, severity=NcSeverity.CRITICAL)
        .exclude(status=NonConformanceStatus.CLOSED)
        .select_related("plant")
    ):
        for user in recipients("quality.decide", nc.company_id, nc.plant_id):
            if notify(
                user,
                NotificationKind.NONCONFORMANCE_CRITICAL,
                title=f"No conformidad crítica {nc.code}",
                body=f"Planta {nc.plant.code}: {nc.description}"[:500],
                link="/calidad",
                company_id=nc.company_id,
                dedupe=f"nc:{nc.pk}",
                severity=Severity.CRITICAL,
            ):
                created["nonconformance"] += 1
    return created


def send_emails(limit: int = EMAIL_BATCH) -> dict[str, int]:
    sent = failed = 0
    for item in Notification.objects.filter(email_status=EmailStatus.PENDING).select_related(
        "recipient"
    )[:limit]:
        address = getattr(item.recipient, "email", "")
        if not address:
            Notification.objects.filter(pk=item.pk).update(email_status=EmailStatus.FAILED)
            failed += 1
            continue
        try:
            send_mail(
                f"InduGestor: {item.title}",
                f"{item.body}\n\n{item.get_kind_display()}. Abre InduGestor para ver el detalle.",
                settings.DEFAULT_FROM_EMAIL,
                [address],
                fail_silently=False,
            )
        except Exception:  # noqa: BLE001 - un correo fallido no detiene la ronda
            logger.warning("No se pudo enviar la notificación %s por correo", item.pk)
            Notification.objects.filter(pk=item.pk).update(email_status=EmailStatus.FAILED)
            failed += 1
            continue
        Notification.objects.filter(pk=item.pk).update(
            email_status=EmailStatus.SENT, emailed_at=timezone.now()
        )
        sent += 1
    return {"sent": sent, "failed": failed}


def purge(now: datetime | None = None) -> int:
    before = (now or timezone.now()) - timedelta(days=NOTIFICATION_RETENTION_DAYS)
    deleted, _ = Notification.objects.filter(created_at__lt=before).delete()
    return deleted
