from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class AccessMode(StrEnum):
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"


@dataclass(frozen=True, slots=True)
class TagDefinition:
    id: str
    name: str
    address: str
    data_type: str
    access: AccessMode = AccessMode.READ_ONLY
    scale: float = 1.0
    unit: str | None = None


@dataclass(frozen=True, slots=True)
class TagValue:
    tag_id: str
    value: object
    quality: str
    timestamp_utc: str


class PlcDriver(Protocol):
    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def read_tags(self, tags: list[TagDefinition]) -> list[TagValue]: ...

    async def write_tag(self, tag: TagDefinition, value: object) -> None: ...

    async def health_check(self) -> bool: ...
