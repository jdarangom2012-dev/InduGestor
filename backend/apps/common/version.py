import tomllib
from functools import cache
from pathlib import Path

SERVICE = "indugestor-mes"
API_VERSION = "v1"
_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


@cache
def app_version() -> str:
    """Versión del backend tomada de ``pyproject.toml`` (única fuente)."""
    try:
        with _PYPROJECT.open("rb") as handle:
            return str(tomllib.load(handle)["project"]["version"])
    except OSError, KeyError, tomllib.TOMLDecodeError:
        return "0.0.0"
