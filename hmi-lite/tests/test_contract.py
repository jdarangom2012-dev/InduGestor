"""El contrato publicado en docs/openapi coincide con la API real."""

import json
from pathlib import Path

from indugestor_hmi.main import create_app

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "openapi" / "hmi-lite-local-v1.json"


def test_contrato_publicado_al_dia(settings):
    app = create_app(settings, autostart=False)
    live = app.openapi()
    app.state.hmi.store.close()
    published = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert sorted(live["paths"]) == sorted(published["paths"])
    for path, methods in live["paths"].items():
        assert sorted(methods) == sorted(published["paths"][path]), path
    assert published["info"]["version"] == live["info"]["version"]
