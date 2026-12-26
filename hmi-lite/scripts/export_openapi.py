"""Exporta el contrato OpenAPI de la API local a docs/openapi/hmi-lite-local-v1.json."""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from indugestor_hmi.config import Settings
from indugestor_hmi.main import create_app

with tempfile.TemporaryDirectory() as tmp:
    app = create_app(Settings(db_path=Path(tmp) / "x.db", console_dir=None), autostart=False)
    spec = app.openapi()
    app.state.hmi.store.close()
target = ROOT.parent / "docs" / "openapi" / "hmi-lite-local-v1.json"
target.write_text(
    json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
)
print(f"{target} ({len(spec['paths'])} rutas)")
