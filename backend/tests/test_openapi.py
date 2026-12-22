"""El contrato OpenAPI documenta cada ruta y método de la API (maestros, acceso y seguridad)."""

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


def api_routes() -> dict[str, set[str]]:
    """Todas las rutas bajo /api/v1/ (resolutor raíz) con sus métodos."""
    from django.urls import URLPattern, URLResolver, get_resolver

    result: dict[str, set[str]] = {}

    def walk(patterns: list, prefix: str) -> None:  # type: ignore[type-arg]
        for pattern in patterns:
            route = str(pattern.pattern)
            if "(?P<format>" in route:
                continue
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, prefix + route)
                continue
            assert isinstance(pattern, URLPattern)
            full = prefix + route
            if not full.startswith("api/v1/"):
                continue
            path = "/" + full.removeprefix("api/v1/").lstrip("^").rstrip("$")
            path = re.sub(r"\(\?P<pk>\[\^/\.\]\+\)", "{id}", path)
            path = re.sub(r"<(?:str:)?(?:pk|public_id)>", "{id}", path)
            # Un router incluido bajo un prefijo deja sus anclas (^, $) a mitad de la ruta.
            path = path.replace("^", "").replace("$", "")
            if path == "/":
                continue
            callback = pattern.callback
            view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
            actions = getattr(callback, "actions", None)
            if actions:
                methods = set(actions) & {"get", "post", "put", "patch", "delete"}
            else:
                methods = {
                    m for m in ("get", "post", "put", "patch", "delete") if hasattr(view_class, m)
                }
            result.setdefault(path, set()).update(methods)

    walk(get_resolver().url_patterns, "")
    return result


def test_every_api_route_and_method_is_documented():
    spec = documented()
    routes = api_routes()
    assert "/security/users/{id}/block/" in routes and "/auth/refresh/" in routes
    missing = {
        path: sorted(methods - spec.get(path, set()))
        for path, methods in routes.items()
        if methods - spec.get(path, set())
    }
    assert not missing, f"Rutas sin documentar en OpenAPI: {missing}"


def test_no_documented_route_is_missing_in_code():
    routes = api_routes()
    stale = sorted(p for p in documented() if p not in routes)
    assert not stale, f"Rutas documentadas que no existen: {stale}"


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
