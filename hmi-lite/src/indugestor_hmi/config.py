"""Configuración del servicio por variables de entorno. Nunca contiene secretos."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
LOOPBACK: tuple[Network, ...] = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)


def parse_networks(raw: str) -> tuple[Network, ...]:
    """Redes permitidas además del propio equipo, separadas por comas (CIDR)."""
    extra = tuple(
        ipaddress.ip_network(part.strip(), strict=False) for part in raw.split(",") if part.strip()
    )
    return LOOPBACK + extra


@dataclass(frozen=True)
class Settings:
    db_path: Path
    allowed_networks: tuple[Network, ...] = LOOPBACK
    retention_days: int = 7
    session_hours: int = 12
    console_dir: Path | None = None
    version: str = __version__
    flush_seconds: float = 1.0
    secure_cookie: bool = False
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Settings:
        console = os.environ.get("HMI_CONSOLE_DIR")
        default_console = Path(__file__).resolve().parents[2] / "console" / "dist"
        return cls(
            db_path=Path(os.environ.get("HMI_DB_PATH", "data/hmi-lite.db")),
            allowed_networks=parse_networks(os.environ.get("HMI_ALLOWED_NETWORKS", "")),
            retention_days=int(os.environ.get("HMI_RETENTION_DAYS", "7")),
            session_hours=int(os.environ.get("HMI_SESSION_HOURS", "12")),
            console_dir=Path(console) if console else default_console,
            secure_cookie=os.environ.get("HMI_SECURE_COOKIE", "0") == "1",
        )
