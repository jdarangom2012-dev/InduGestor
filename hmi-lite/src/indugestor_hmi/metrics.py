"""Métricas del ciclo de lectura y de los drivers, también en formato Prometheus."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


@dataclass
class GroupMetrics:
    cycles: int = 0
    overruns: int = 0
    errors: int = 0
    last_ms: float | None = None
    durations: deque[float] = field(default_factory=lambda: deque(maxlen=1000))

    def record(self, ms: float) -> None:
        self.cycles += 1
        self.last_ms = ms
        self.durations.append(ms)

    def summary(self) -> dict[str, float | int | None]:
        values = list(self.durations)
        p50 = percentile(values, 0.5)
        p95 = percentile(values, 0.95)
        return {
            "cycles": self.cycles,
            "overruns": self.overruns,
            "errors": self.errors,
            "last_ms": round(self.last_ms, 3) if self.last_ms is not None else None,
            "p50_ms": round(p50, 3) if p50 is not None else None,
            "p95_ms": round(p95, 3) if p95 is not None else None,
        }


@dataclass
class Metrics:
    reads_total: int = 0
    read_errors_total: int = 0
    samples_written_total: int = 0
    events_written_total: int = 0
    flushes_total: int = 0
    last_flush_ms: float | None = None


def _line(name: str, value: float | None, labels: dict[str, str] | None = None) -> str:
    if value is None:
        return ""
    text = ""
    if labels:
        inner = ",".join(f'{key}="{_escape(val)}"' for key, val in labels.items())
        text = "{" + inner + "}"
    return f"{name}{text} {value}\n"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render_prometheus(snapshot: dict) -> str:
    """Texto de exposición de Prometheus a partir del diagnóstico del runtime."""
    out = [
        "# HELP hmi_up El servicio está en marcha.\n# TYPE hmi_up gauge\n",
        _line("hmi_up", 1 if snapshot["running"] else 0),
        "# TYPE hmi_uptime_seconds gauge\n",
        _line("hmi_uptime_seconds", round(snapshot["uptime_s"], 3)),
        "# TYPE hmi_reads_total counter\n",
        _line("hmi_reads_total", snapshot["totals"]["reads_total"]),
        "# TYPE hmi_read_errors_total counter\n",
        _line("hmi_read_errors_total", snapshot["totals"]["read_errors_total"]),
        "# TYPE hmi_samples_written_total counter\n",
        _line("hmi_samples_written_total", snapshot["totals"]["samples_written_total"]),
        "# TYPE hmi_outbox_pending gauge\n",
        _line("hmi_outbox_pending", snapshot["outbox_pending"]),
        "# TYPE hmi_tags gauge\n",
    ]
    for quality, count in snapshot["tags_by_quality"].items():
        out.append(_line("hmi_tags", count, {"quality": quality}))
    out.append("# TYPE hmi_device_up gauge\n")
    for device in snapshot["devices"]:
        out.append(
            _line(
                "hmi_device_up",
                1 if device["state"] == "connected" else 0,
                {"device": device["code"]},
            )
        )
    out.append("# TYPE hmi_poll_cycles_total counter\n# TYPE hmi_poll_overruns_total counter\n")
    out.append("# TYPE hmi_poll_cycle_p95_ms gauge\n")
    for group in snapshot["groups"]:
        labels = {"device": group["device_code"], "interval_ms": str(group["interval_ms"])}
        out.append(_line("hmi_poll_cycles_total", group["cycles"], labels))
        out.append(_line("hmi_poll_overruns_total", group["overruns"], labels))
        out.append(_line("hmi_poll_cycle_p95_ms", group["p95_ms"], labels))
    return "".join(out)
