"""Reloj inyectable: el del sistema en producción y uno manual en pruebas."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(max(0.0, seconds))


class ManualClock:
    """Reloj que solo avanza cuando la prueba lo pide; los ``sleep`` esperan ese avance."""

    def __init__(self, start: datetime | None = None) -> None:
        self._start = start or datetime(2027, 6, 8, 12, 0, tzinfo=UTC)
        self._elapsed = 0.0
        self._sleepers: list[tuple[float, asyncio.Future[None]]] = []

    def now(self) -> datetime:
        return self._start + timedelta(seconds=self._elapsed)

    def monotonic(self) -> float:
        return self._elapsed

    async def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._sleepers.append((self._elapsed + seconds, future))
        await future

    async def settle(self, rounds: int = 20) -> None:
        for _ in range(rounds):
            await asyncio.sleep(0)

    async def advance(self, seconds: float, step: float = 0.1) -> None:
        """Avanza en pasos pequeños y deja correr las tareas que despiertan en cada paso."""
        target = self._elapsed + seconds
        while self._elapsed < target - 1e-9:
            self._elapsed = min(target, self._elapsed + step)
            due = [item for item in self._sleepers if item[0] <= self._elapsed + 1e-9]
            self._sleepers = [item for item in self._sleepers if item not in due]
            for _, future in due:
                if not future.done():
                    future.set_result(None)
            await self.settle()
