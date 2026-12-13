"""El contrato OpenAPI documenta cada ruta y método de los maestros organizacionales."""

import re
from pathlib import Path

from apps.organization import urls as organization_urls

SPEC = Path(__file__).resolve().parents[2] / "docs" / "openapi" / "openapi-v1.yaml"


def documented() -> dict[str, set[str]]:
    """Rutas y métodos del YAML (sin dependencias: lee la sección `paths` por indentación)."""
    result: dict[str, set[str]] = {}
    current = None
    in_paths = False
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        if line == "paths:":
            in_paths = True
            continue
        if in_paths and line and not line.startswith(" ") and not line.startswith("#"):
            break
        if not in_paths:
            continue
        match = re.match(r"^  (/\S*):\s*$", line)
        if match:
            current = match.group(1)
            result[current] = set()
            continue
        method = re.match(r"^    (get|post|put|patch|delete):\s*$", line)
        if current and method:
            result[current].add(method.group(1))
    return result


def implemented() -> dict[str, set[str]]:
    """Rutas del módulo con {id} en lugar del patrón del router y sus métodos permitidos."""
    result: dict[str, set[str]] = {}
    for pattern in organization_urls.urlpatterns:
        route = str(pattern.pattern)
        if "(?P<format>" in route:
            continue
        path = "/" + route.lstrip("^").rstrip("$").replace("(?P<pk>[^/.]+)", "{id}")
        callback = pattern.callback
        view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
        actions = getattr(callback, "actions", None)
        if actions:
            # DRF añade "head" al atender un GET; no se documenta aparte.
            methods = set(actions) & {"get", "post", "put", "patch", "delete"}
        else:
            methods = {
                m for m in ("get", "post", "put", "patch", "delete") if hasattr(view_class, m)
            }
        result.setdefault(path, set()).update(methods)
    return result


def test_spec_is_present_and_versioned():
    text = SPEC.read_text(encoding="utf-8")
    assert text.startswith("openapi: 3.1.0")
    assert "servers:\n  - url: /api/v1" in text


def test_every_organization_route_and_method_is_documented():
    spec = documented()
    routes = implemented()
    assert routes, "no se encontraron rutas del módulo"
    missing = {
        path: sorted(methods - spec.get(path, set()))
        for path, methods in routes.items()
        if methods - spec.get(path, set())
    }
    assert not missing, f"Rutas sin documentar en OpenAPI: {missing}"


def test_no_documented_organization_route_is_missing_in_code():
    routes = implemented()
    prefixes = (
        "/companies/",
        "/sites/",
        "/plants/",
        "/areas/",
        "/lines/",
        "/shifts/",
        "/organization/",
        "/me/",
    )
    stale = sorted(p for p in documented() if p.startswith(prefixes) and p not in routes)
    assert not stale, f"Rutas documentadas que no existen: {stale}"
