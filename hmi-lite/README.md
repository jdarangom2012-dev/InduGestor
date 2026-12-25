# InduGestor HMI Lite

Servicio edge en Python que se instala cerca de los equipos: lee tags en ciclos, conserva el último valor y una cola local aunque el MES esté desconectado, y ofrece una consola local. Arquitectura en [ADR-0006](../docs/ADR/0006-hmi-lite-almacenamiento-local.md); alcance en [SPRINT-11](../docs/sprints/SPRINT-11.md).

En el Sprint 11 solo existe el driver **simulador**: no hay drivers de PLC, OPC UA ni Modbus, no se escribe en ningún equipo y nada se envía al MES.

## Instalación local

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd console; npm ci; npm run build; cd ..
```

## Uso

```powershell
$env:HMI_DB_PATH = "data\hmi-lite.db"
.venv\Scripts\python.exe -m indugestor_hmi createuser ingenieria --role engineering   # pide la contraseña
.venv\Scripts\python.exe -m indugestor_hmi seed-demo      # escenario DEMO, SIM-01 y 100 tags ficticios
.venv\Scripts\python.exe -m indugestor_hmi serve          # http://127.0.0.1:8765
```

- La contraseña se pide en consola o se toma de `HMI_NEW_PASSWORD`; nunca va como argumento ni en Git.
- Roles locales: `engineering` (configura) y `viewer` (consulta).
- `HMI_ALLOWED_NETWORKS` agrega redes (CIDR) además del propio equipo; desde otras redes todo responde 403.
- `HMI_RETENTION_DAYS` (7 por defecto) fija cuántos días se guardan las muestras.

## Servicio con reinicio automático

- Linux: `deploy/indugestor-hmi.service` (systemd, `Restart=always`).
- Windows: `deploy/install-windows-task.ps1` registra una tarea que arranca con el equipo y se reinicia cada minuto si se detiene.

## Patrones del simulador

La dirección del tag es el patrón: `const(value=5)`, `ramp(min=0, max=100, period=60)`, `sine(offset=50, amplitude=10, period=30, phase=0)`, `pulse(low=0, high=1, period=10, width=2)`, `random(min=0, max=10, step=1)` y `fault(every=60, duration=10, value=0)`. Un escenario fija la semilla, la época y las fallas programadas del equipo o de un tag.

## Pruebas

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m pytest
cd console; npm test; npm run build
```

El contrato de la API local está en `docs/openapi/hmi-lite-local-v1.json` (se regenera con `python scripts/export_openapi.py`).
